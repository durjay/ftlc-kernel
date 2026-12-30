"""The process where cells in SQL, JavaScript, Lua and Python run: python -m ftlc_kernel.worker <socket> <pid of the engine>

It works like runner.c. Each cell runs in a fork. The parent keeps the state from before the cell; if the cell crashes, is killed, or
was a trial, the parent goes on. Otherwise the child becomes the session and the parent leaves.

Python cells have a second process (`direct`) that forks only for trials: on macOS numpy and urllib crash in a fork, and threads end with it.
"""
from __future__ import annotations
import json, os, re, select, signal, sqlite3, sys, threading, time, traceback
from array import array
from multiprocessing.connection import Connection
from pathlib import Path

from . import frame

HERE = Path(__file__).parent
SHOWN = 100                                    # rows of a table that are displayed


class Failed(Exception):
    def __init__(self, name, message): self.name, self.message = name, message


def missing(language, package):
    return Failed("NotInstalled", f"{language} cells need the Python package '{package}': pip install 'ftlc-kernel[languages]'")


def real_keys(v):
    """share.hpp writes a map whose keys are not text as a list of pairs."""
    return dict((tuple(k) if isinstance(k, list) else k, x) for k, x in v["\x01map"]) if "\x01map" in v else v


class Sql:
    def __init__(self, send):
        self.send, self.ours, self.made = send, set(), {}      # made: tables and views by the id of the cell that made them
        self.new, self.changed = set(), ""
        self.db = sqlite3.connect(":memory:", isolation_level=None, check_same_thread=False)

    def _allow(self, action, a, b, where, trigger):
        changes = (sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE, sqlite3.SQLITE_ALTER_TABLE, sqlite3.SQLITE_DROP_TABLE)
        name = b if action == sqlite3.SQLITE_ALTER_TABLE else a
        if action in changes and where != "temp" and not (name or "sqlite_").startswith("sqlite_") and name.lower() not in self.new and name.lower() in self.before: self.changed = name
        if action in changes and where == "temp" and (name or "").lower() in self.ours:
            self.refused = name
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    def _has(self, name):
        return self.db.execute("select 1 from sqlite_master where name = ? collate nocase union all select 1 from sqlite_temp_master where name = ? collate nocase", (name, name)).fetchone()

    def _ours(self, name): self.send("out", "stderr", f"note: '{name}' is the SQL table here, not the C++ variable\n")

    def _table(self, name, text):
        q = '"' + name.replace('"', '""') + '"'
        if self._has(name): return self._ours(name)
        t, seen, columns = json.loads(text), set(), []
        for c in t["columns"]:
            unique, k = c, 2
            while unique.lower() in seen: unique, k = f"{c}_{k}", k + 1
            seen.add(unique.lower()), columns.append('"' + unique + '"')
        self.db.execute(f"create temp table {q} ({', '.join(columns)})")
        rows = t["rows"]
        if any(type(v) in (list, dict) for r in rows for v in r):             # SQL sees nested values as JSON text
            rows = [[json.dumps(real_keys(v) if isinstance(v, dict) else v, default=str) if isinstance(v, (list, dict)) else v for v in r] for r in rows]
        self.db.execute("begin")
        self.db.executemany(f"insert into {q} values ({', '.join('?' * len(columns))})", rows)
        self.db.execute("commit")
        self.ours.add(name.lower())

    def _names(self): return {n.lower(): (n, kind) for n, kind in self.db.execute("select name, type from sqlite_master where type in ('table', 'view') and name not like 'sqlite_%'")}

    def rows(self, name):
        """A table of its own, for the other languages."""
        if name.lower() not in self._names(): return None
        c = self.db.execute(f'select * from "{name}"')
        keys = [d[0] for d in c.description]
        return [dict(zip(keys, r)) for r in c]

    def run(self, code, tables, values, wanted, q):
        self.db.set_authorizer(None)
        for n in self.made.pop(q["cell"], ()) if q["cell"] else ():        # the cell runs again: what it made goes
            if n in (have := self._names()): self.db.execute(f'drop {have[n][1]} "{have[n][0]}"')
        self.before, self.new, self.changed = set(self._names()), set(), ""
        own = set()
        for i, (source, at, end, text) in reversed(list(enumerate(q.get("fast", ())))):      # statements whose scan C++ has done, see fastsql.py
            if self._has(source): own.add(source), tables.pop(f"__fast{i}")
            else: code = code[:at] + text + "\n" * code.count("\n", at, end) + code[end:]
        for name in sorted(own - set(tables)): self._ours(name)
        for name, text in tables.items(): self._table(name, text)
        self.db.set_authorizer(self._allow)
        params = {k: json.loads(v) for k, v in values.items()}
        out, line, last = "", 1, None
        pieces = re.split(r"(?<=;)", code)
        for k, piece in enumerate(pieces):
            out += piece
            if k < len(pieces) - 1 and not sqlite3.complete_statement(out): continue        # a ; in a text, comment or trigger
            blank = re.match(r"(\s|;|--[^\n]*(\n|$)|/\*.*?\*/)*", out, re.S).group()
            line, out = line + blank.count("\n"), out[len(blank):]
            if not out: continue
            self.refused, before = None, self.db.total_changes
            try:
                c = self.db.execute(out, params)
                if c.description:
                    names = [d[0] for d in c.description]
                    if wanted: last = [names, c.fetchall()]
                    rows = last[1][:SHOWN + 1] if wanted else c.fetchmany(SHOWN + 1)
                    self.send("table", names, rows[:SHOWN], len(last[1]) if wanted else None if len(rows) > SHOWN else len(rows))
                    c.close()
                elif (n := self.db.total_changes - before): self.send("out", "stdout", f"{n} row{'s' * (n != 1)} changed\n")
            except (sqlite3.Error, sqlite3.Warning, OverflowError) as e:
                why = f"'{self.refused}' is a C++ variable, which SQL can only read; '%%sql {self.refused}' stores the result of a query in it" if self.refused else str(e)
                raise Failed("SQLError", f"{why} (statement in line {line})")
            line, out = line + out.count("\n"), ""
            if self.ours and (taken := self.ours & set(self._names())):        # the cell made a table of that name: from here on it is meant
                self.db.set_authorizer(None)
                for name in taken: self.db.execute(f'drop table temp."{name}"')
                self.ours -= taken
                self.db.set_authorizer(self._allow)
        self.db.set_authorizer(None)
        self.new = set(self._names()) - self.before
        if q["cell"]: self.made[q["cell"]] = self.new
        self.names = {n for k, (n, _) in self._names().items() if k in self.new}
        if wanted and last is None: raise Failed("SQLError", "no statement in the cell returns rows to store")
        return last

    def finish(self):
        self.db.set_authorizer(None)
        if self.db.in_transaction and self.ours: return              # the user's own `begin`: the copies stay until it ends
        for name in self.ours: self.db.execute(f'drop table if exists temp."{name}"')
        self.ours = set()


class Pictures:
    """plot() and display() of JavaScript and Lua."""
    def plot(self, kind, xs, ys):
        ys = [float("nan") if y is None else float(y) for y in ys]
        xs = range(len(ys)) if xs is None else xs
        if len(xs) != len(ys): raise ValueError("plot: there must be as many x values as y values")
        flat = array("d", [v for p in zip(xs, ys) for v in p])
        self.send("display", f"application/x-jup-plot;{kind};{len(ys)}", flat.tobytes())

    def bars(self, xs, ys):
        if xs is None or not any(isinstance(x, str) for x in xs): return self.plot("bars", xs, ys)
        if len(xs) != len(ys): raise ValueError("bars: there must be as many names as values")
        options = json.dumps(dict(names=[str(x) for x in xs])).encode()
        flat = array("d", [v for i, y in enumerate(ys) for v in (i, float("nan") if y is None else float(y))])
        self.send("display", f"application/x-jup-plot;bars;{len(ys)};{len(options)}", options + flat.tobytes())

    def surface(self, rows, at, options):
        """Rows of numbers, or 121 x 121 values of a function between the numbers of `at`."""
        if not at: return frame.surface(self.send, rows, **options)
        flat = iter([float("nan") if v is None else v for v in rows])
        frame.surface(self.send, lambda x, y: next(flat), *at, **options)

    def animation(self, seconds, rate, pictures):
        """Pictures as commands, see frame.replay. There are fewer than planned if drawing one failed."""
        def draw(f):
            if f.number >= len(pictures): raise StopIteration
            drawn(f)
        drawn = frame.replay(pictures)
        try: frame.animate(self.send, seconds, draw, rate)
        except StopIteration: pass


def told(f):
    """f, which returns the message of an error instead of raising it."""
    def g(*a):
        try: f(*a)
        except Exception as e: return str(e) or type(e).__name__
    return g


class Js(Pictures):
    def __init__(self, send):
        try: import quickjs
        except ImportError: raise missing("JavaScript", "quickjs")
        self.send, self.error = send, quickjs.JSException
        self.js = quickjs.Context()
        self.js.set_max_stack_size(4 << 20)
        self.js.add_callable("__out", lambda name, text: send("out", name, text))
        self.js.add_callable("__plot", told(lambda kind, xs, ys: self.plot(kind, json.loads(xs), json.loads(ys))))
        self.js.add_callable("__bars", told(lambda xs, ys: self.bars(json.loads(xs), json.loads(ys))))
        self.js.add_callable("__surface", told(lambda rows, at, options: self.surface(json.loads(rows), json.loads(at), json.loads(options))))
        self.js.add_callable("__animate", told(lambda seconds, rate, pictures: self.animation(seconds, rate, json.loads(pictures))))
        self.js.add_callable("__hue", lambda h, light: frame.hue(h, light))
        self.js.add_callable("__display", lambda mime, text: send("display", mime, text.encode()))
        api = self.js.eval((HERE / "prelude.js").read_text())
        self.js.set("__api", api)
        self.api = {k: self.js.eval(f"__api.{k}") for k in ("share", "forget", "settle", "big", "how", "shown", "failed", "value")}
        self.js.eval("delete globalThis.__api")

    def _fail(self, text):
        first, _, stack = str(text).partition("\n")
        name, _, message = first.partition(": ")
        at = re.search(r"<input>:(\d+)", stack)
        if not re.fullmatch(r"[\w$]+", name): name, message = "Error", first
        return Failed(name, message + (f" (line {at.group(1)})" if at else ""))

    def run(self, code, tables, values, wanted, q):
        code, own = as_vars(code)
        self.names = own
        try:
            for name, text in values.items():
                if name not in own: self.api["share"](name, json.dumps(json.loads(text, object_hook=real_keys)) if "\\u0001map" in text else text)
            v = self.js.eval(code)
            if type(v) is int and abs(v) >= 1 << 31: self.api["big"](str(v))       # a BigInt; a number of this size comes as float
            else: self.api["settle"](*([] if v is None else [v]))
            while self.js.execute_pending_job(): pass
            how = self.api["how"]()
            if how == "waiting": raise Failed("Error", "the cell ends with a promise that nothing will settle")
            if how == "error": raise self._fail(self.api["failed"]())
            if shown := self.api["shown"](): self.send("result", shown)
            return json.loads(self.api["value"]()) if wanted else None
        except self.error as e: raise self._fail(e)

    def finish(self): self.api["forget"]()


REGEX = re.compile(r"/(?![*/])(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\n\[])+/[a-z]*")
TOKEN = re.compile(r"""//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|[A-Za-z_$][\w$]*|\d[\w.]*|\s+|.""", re.S)


def as_vars(code: str) -> tuple[str, set]:
    """JavaScript whose outermost let, const and class are var, so that a cell can run again; and the names it declares."""
    out, own, i, depth, last, declares, body = [], set(), 0, 0, "", False, False

    def template(i):                           # past a `...${...}...`
        i += 1
        while i < len(code) and code[i] != "`":
            if code[i] == "\\": i += 2
            elif code.startswith("${", i):
                i, d = i + 2, 1
                while i < len(code) and d:
                    if code[i] == "`": i = template(i); continue
                    d += (code[i] == "{") - (code[i] == "}")
                    i += 1
            else: i += 1
        return i + 1
    while i < len(code):
        if code[i] == "`": t = code[i:template(i)]
        elif code[i] == "/" and not re.search(r"[\w$)\]}`\"']$", last) or last in ("return", "typeof", "case"): t = (REGEX.match(code, i) or TOKEN.match(code, i)).group()
        else: t = TOKEN.match(code, i).group()
        i += len(t)
        if t.isspace() or t.startswith(("//", "/*")):
            if "\n" in t and last != ",": declares = False
            out.append(t)
            continue
        word = re.match(r"\s*([A-Za-z_$][\w$]*)", code[i:])
        if depth == 0 and last not in (".", "?."):
            if t in ("let", "const", "var") and re.match(r"\s*[A-Za-z_$\[{]", code[i:]):
                declares, t = True, "var"
                if word: own.add(word.group(1))
            elif t == "function" and (f := re.match(r"\s*\*?\s*([A-Za-z_$][\w$]*)", code[i:])): own.add(f.group(1))
            elif t == "class" and word and last not in ("=", ",", ":", "?", "|", "&", ">", "return", "new"):       # not an expression
                own.add(word.group(1))
                t, body = f"var {word.group(1)} = class", True
            elif t == "," and declares and word: own.add(word.group(1))
            elif t == ";": declares = False
        if t in ("(", "[", "{"): depth += 1
        elif t in (")", "]", "}"):
            depth -= 1
            if body and depth == 0 and t == "}": body, t = False, "};"
        out.append(t)
        last = t.rstrip(";") or ";"
    return "".join(out), own


class Lua(Pictures):
    def __init__(self, send):
        try: from lupa import lua54
        except ImportError: raise missing("Lua", "lupa")
        self.send, self.error = send, lua54.LuaError
        self.lua = lua54.LuaRuntime(register_builtins=False, unpack_returned_tuples=True)
        self.kind = lua54.lua_type
        api = self.lua.execute((HERE / "prelude.lua").read_text(), lambda name, text: send("out", name, text),
                               lambda kind, xs, ys: self.plot(kind, xs and self.python(xs), self.python(ys)),
                               lambda mime, text: send("display", mime, text if isinstance(text, bytes) else text.encode()),
                               lambda xs, ys: self.bars(xs and self.python(xs), self.python(ys)),
                               lambda rows, at, options: self.surface(self.python(rows), at and self.python(at), self.python(options) or {}),
                               lambda seconds, rate, pictures: self.animation(seconds, rate, self.python(pictures)), frame.hue)
        self.lua.globals()["python"] = None
        self.share, self.forget, self.show, self.go = api["share"], api["forget"], api["show"], api["run"]

    def python(self, v, depth=0):
        if depth > 100: raise Failed("LuaError", "the value contains itself or is nested too deeply")
        if self.kind(v) != "table": return None if self.kind(v) else v
        d = {k: self.python(x, depth + 1) for k, x in v.items()}
        n = len(d)
        return [d[i] for i in range(1, n + 1)] if all(type(k) is int and 1 <= k <= n for k in d) else {str(k): x for k, x in d.items()}

    def run(self, code, tables, values, wanted, q):
        self.names = set(re.findall(r"^\s*(?:function\s+)?([A-Za-z_]\w*)\s*(?:=(?!=)|\()", code, re.M))
        try:
            for name, text in values.items():
                v = json.loads(text, object_hook=real_keys)
                self.share(name, self.lua.table_from(v, recursive=True) if isinstance(v, (list, dict)) else v)
            got = self.go(code)
        except self.error as e: raise Failed("LuaError", str(e))
        how, v = got if isinstance(got, tuple) else (got, None)
        if how != "ok": raise Failed(how, re.sub(r"^cell:(\d+): (.*)", r"\2 (line \1)", str(v), flags=re.S))
        if v is not None: self.send("result", self.show(v))
        return self.python(v) if wanted else None

    def finish(self): self.forget()


def start(language, send):
    return dict(sql=Sql, js=Js, lua=Lua)[language](send)


def cell(conn: Connection, engines: dict, q: dict):
    def send(*m): conn.send(m)
    t0 = time.perf_counter()
    try:
        if q["language"] == "tables":                                       # for Python, which is another process
            rows = {n: engines["sql"].rows(n) for n in q["names"]} if "sql" in engines else {}
            return send("done", 0, {n: json.dumps(r, default=lambda b: b.decode(errors="replace")) for n, r in rows.items() if r is not None}, [], "")
        if q["language"] not in engines: engines[q["language"]] = start(q["language"], send)
        e = engines[q["language"]]
        e.send = send
        if q["language"] != "sql" and (sql := engines.get("sql")):         # its tables, by name; C++ variables go first
            for n in q["names"]:
                if n not in q["values"] and (rows := sql.rows(n)) is not None: q["values"][n] = json.dumps(rows, default=lambda b: b.decode(errors="replace"))
        try: value = e.run(q["code"], q["tables"], q["values"], q["wanted"], q)
        finally: e.finish()
        send("done", (time.perf_counter() - t0) * 1e3, value, sorted(e.names), getattr(e, "changed", ""))
    except Failed as x: send("error", x.name, x.message)
    except RecursionError: send("error", "RecursionError", "the value is nested too deeply")
    except (ValueError, TypeError, OverflowError) as x: send("error", type(x).__name__, str(x))
    except Exception: send("error", "InternalError", traceback.format_exc(limit=-3))


def main():
    conn, engine, engines = Connection(int(sys.argv[1])), int(sys.argv[2]), {}

    def alive():
        try: os.kill(engine, 0)
        except ProcessLookupError: return False
        return True
    direct = sys.argv[3:] == ["direct"]
    if direct:
        from ftlc_kernel.pycell import Py
        engines["py"], busy = Py(None), False

        def stop(*_):
            if busy: raise KeyboardInterrupt
        signal.signal(signal.SIGINT, stop)

        def watch():
            while alive(): time.sleep(1)
            os._exit(0)
        threading.Thread(target=watch, daemon=True).start()
    while True:
        try: q = conn.recv()
        except (EOFError, OSError): os._exit(0)
        if direct and not q["trial"]:
            try:
                conn.send(("start", os.getpid()))
                busy = True
                try: cell(conn, engines, q)
                except KeyboardInterrupt: conn.send(("error", "KeyboardInterrupt", ""))
                finally: busy = False
                if not conn.recv(): conn.send(("gone", 0))
            except (EOFError, OSError): os._exit(0)
            continue
        good_r, good_w = os.pipe()
        if child := os.fork():
            os.close(good_w)
            while not select.select([good_r], [], [], 1)[0]:
                if not alive():                          # nobody can stop an endless cell any more
                    os.kill(child, 9)
                    os._exit(0)
            if os.read(good_r, 1): os._exit(0)           # the child is the session now
            os.close(good_r)
            _, status = os.waitpid(child, 0)
            conn.send(("gone", os.waitstatus_to_exitcode(status)))
            continue
        os.close(good_r)
        try:
            conn.send(("start", os.getpid()))
            cell(conn, engines, q)
            keep = conn.recv()
        except (EOFError, OSError): os._exit(0)
        if not keep: os._exit(0)
        os.write(good_w, b"1")
        os.close(good_w)


if __name__ == "__main__":
    from ftlc_kernel.worker import main as run             # under its own name, so that pycell.py finds the same classes and __main__ is free
    run()
