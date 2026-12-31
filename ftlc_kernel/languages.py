"""Cells in SQL, JavaScript, Lua and Python: `%%sql`, `%%js`, `%%lua`, `%%py`, each with an optional C++ variable that takes the result.

C++ is the hub. A cell reads the C++ variables it names (share.hpp sends them as JSON), runs in worker.py, and its result can become
a C++ variable whose type follows from the values.
"""
from __future__ import annotations
import html, os, re, select, signal, socket, struct, subprocess, sys, time
from dataclasses import dataclass
from multiprocessing.connection import Connection

MAGIC = re.compile(r"\s*%%([\w+-]+)[ \t]*([^\n]*)(\n|$)")
NAMES = {"sql": "sql", "js": "js", "javascript": "js", "lua": "lua", "py": "py", "python": "py"}
TITLE = {"sql": "SQL", "js": "JavaScript", "lua": "Lua", "py": "Python"}
MIME = "application/x-jup-share"
KEYWORDS = set("""alignas alignof and and_eq asm auto bitand bitor bool break case catch char char8_t char16_t char32_t class compl concept const
consteval constexpr constinit const_cast continue co_await co_return co_yield decltype default delete do double dynamic_cast else enum explicit
export extern false float for friend goto if inline int long mutable namespace new noexcept not not_eq nullptr operator or or_eq private
protected public register reinterpret_cast requires return short signed sizeof static static_assert static_cast struct switch template this
thread_local throw true try typedef typeid typename union unsigned using virtual void volatile wchar_t while xor xor_eq""".split())


def words(code: str) -> set[str]:
    """Names the code uses, not counting members (`a.name`), but counting `...name` and Lua's `..name`."""
    return set(re.findall(r"(?:(?<=\.\.)|(?<![\w.$]))[A-Za-z_]\w*", code))


class Table:
    """Rows to look at. count is None if there are more than were read."""
    def __init__(self, columns, rows, count): self.columns, self.rows, self.count = columns, rows, count

    @staticmethod
    def _cell(v):
        s = "NULL" if v is None else f"<{len(v)} bytes>" if isinstance(v, bytes) else str(v)
        return s if len(s) <= 200 else s[:200] + "..."

    def _rest(self, shown):
        if self.count is None: return f"the first {shown} rows"
        return f"{self.count:,} row{'s' * (self.count != 1)}" + (f", the first {shown} shown" if self.count > shown else "")

    def _numbers(self): return [all(isinstance(r[k], (int, float, type(None))) for r in self.rows) for k in range(len(self.columns))]

    def html(self) -> str:
        def td(v): return f'<td style="text-align: {"right" if isinstance(v, (int, float)) else "left"}{"; opacity: 0.5" if v is None else ""}">{html.escape(self._cell(v))}</td>'
        return ("<table><thead><tr>" + "".join(f'<th style="text-align: {"right" if n else "left"}">{html.escape(c)}</th>' for c, n in zip(self.columns, self._numbers())) + "</tr></thead><tbody>"
                + "".join("<tr>" + "".join(map(td, r)) + "</tr>" for r in self.rows) + f"</tbody></table><small>{self._rest(len(self.rows))}</small>")

    def text(self, most: int = 40) -> str:
        rows = [[self._cell(v).replace("\n", "\\n") for v in r] for r in self.rows[:most]]
        wide = [max(len(r[k]) for r in [self.columns, *rows]) for k in range(len(self.columns))]
        right = self._numbers()
        def line(r): return "  ".join(v.rjust(w) if a else v.ljust(w) for v, w, a in zip(r, wide, right)).rstrip()
        return "\n".join([line(self.columns), "  ".join("-" * w for w in wide), *map(line, rows), f"({self._rest(len(rows))})"])

    def bundle(self) -> dict: return {"text/html": self.html(), "text/plain": self.text()}


class Bundle:
    """A value of Python that knows how to show itself, such as a data frame."""
    def __init__(self, kinds: dict): self.kinds = kinds
    def text(self) -> str: return self.kinds["text/plain"]
    def bundle(self) -> dict: return self.kinds


# ---- values as C++
@dataclass
class Type:
    cpp: str
    code: str = ""              # for struct.pack; "" if made of parts
    parts: tuple = ()           # vector: the element; struct: (key, type) of each field
    maybe: bool = False

    def __str__(self): return f"std::optional<{self.cpp}>" if self.maybe else self.cpp


def distinct(names: list[str]) -> list[str]:
    """SQL allows two columns of one name."""
    out: list[str] = []
    for n in names:
        k, unique = 2, n
        while unique in out: unique, k = f"{n}_{k}", k + 1
        out.append(unique)
    return out


def identifier(name: str, taken: set) -> str:
    s = re.sub(r"\W+", "_", str(name), flags=re.A).strip("_") or "column"
    if s[0].isdigit(): s = "_" + s
    if s in KEYWORDS: s += "_"
    unique, k = s, 2
    while unique in taken: unique, k = f"{s}_{k}", k + 1
    taken.add(unique)
    return unique


def infer(values: list, name: str, structs: list, taken: set, where: str = "the result") -> Type:
    """The C++ type that can hold all the values. Structs it needs are added to `structs` as C++."""
    some = [v for v in values if v is not None]
    maybe = len(some) < len(values)
    kinds = {type(v) for v in some}
    if not kinds: t = Type("std::string")
    elif kinds == {bool}: t = Type("bool", "?")
    elif kinds == {int}:
        t = Type("long long", "q") if all(-1 << 63 <= v < 1 << 63 for v in some) else Type("double", "d")
    elif kinds <= {int, float}: t = Type("double", "d")
    elif kinds <= {str, bytes}: t = Type("std::string")
    elif kinds == {list}:
        inner = infer([x for v in some for x in v], name, structs, taken, where)
        t = Type(f"std::vector<{inner}>", parts=(inner,))
    elif kinds == {dict}:
        keys, own = list(dict.fromkeys(k for v in some for k in v)), set()
        if not keys: raise ValueError(f"{where} has an object without fields, which has no C++ type")
        title = identifier(name, taken)
        fields = [(k, identifier(k, own)) for k in keys]
        types = [infer([v.get(k) for v in some], f"{name}_{cpp}", structs, taken, f"{where}.{k}") for k, cpp in fields]
        structs.append(f"struct {title} {{ " + " ".join(f"{ty} {cpp}{'{}' * (bool(ty.code) and not ty.maybe)};" for (_, cpp), ty in zip(fields, types)) + " };")
        t = Type(title, parts=tuple(zip(keys, types)))
    else:
        what = {bool: "true/false", int: "numbers", float: "numbers", str: "text", bytes: "text", list: "lists", dict: "objects"}
        raise ValueError(f"{where} mixes {' and '.join(sorted({what[k] for k in kinds}))}, which has no C++ type")
    t.maybe = maybe
    return t


def pack(t: Type, v, out: list):
    """The bytes that share.hpp reads back."""
    if t.maybe:
        out.append(b"\0" if v is None else b"\1")
        if v is None: return
    if t.code: out.append(struct.pack("=" + t.code, v))
    elif t.cpp == "std::string":
        b = v if isinstance(v, bytes) else v.encode("utf-8", "surrogatepass")
        out.append(struct.pack("=Q", len(b)) + b)
    elif t.cpp.startswith("std::vector"):
        out.append(struct.pack("=Q", len(v)))
        for x in v: pack(t.parts[0], x, out)
    else:
        for k, ty in t.parts: pack(ty, v.get(k), out)


def as_cpp(name: str, value) -> tuple[str, bytes]:
    """The declaration of a C++ variable that can hold the value, and its bytes."""
    structs, out = [], []
    t = infer([value], name + ("_row" if isinstance(value, list) else "_t"), structs, {name})
    pack(t, value, out)
    return "\n".join([*structs, f"{t} {name};"]), b"".join(out)


# ---- the process
class Worker:
    """The engine's end of worker.py."""
    def __init__(self, direct: bool = False):
        self.direct = direct                       # for Python: no fork, except for trials
        ours, theirs = socket.socketpair()
        self.proc = subprocess.Popen([sys.executable, "-m", "ftlc_kernel.worker", str(theirs.fileno()), str(os.getpid()), *["direct"] * direct], pass_fds=[theirs.fileno()],
                                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, start_new_session=True,
                                     # Python cells: figures become pictures; macOS lets libraries that were loaded before a fork go on after it
                                     env=dict(os.environ, MPLBACKEND="Agg", OBJC_DISABLE_INITIALIZE_FORK_SAFETY="YES"))
        theirs.close()
        self.conn, self.pid = Connection(ours.detach()), self.proc.pid

    def run(self, request: dict, wake: int, stopped, on_message):
        """Runs a cell up to its end. Returns (time, value), or a pair of name and message; then the caller ends it with keep()."""
        self.conn.send(request)
        started, asked = False, None
        while True:
            if stopped() and started:
                gentle = self.direct and not request["trial"] and not asked          # KeyboardInterrupt first, and two seconds to obey
                if gentle: asked = time.monotonic()
                if gentle or not asked or time.monotonic() > asked + 2:
                    os.kill(self.pid, signal.SIGINT if gentle else signal.SIGKILL)
                    started = gentle
            ready = select.select([self.conn] + ([] if stopped() else [wake]), [], [], 0.2 if asked and started else None)[0]
            if self.conn not in ready: continue
            m = self.conn.recv()
            if m[0] == "start": self.pid, started = m[1], True
            elif m[0] == "gone": return "gone", m[1]
            elif m[0] in ("done", "error"): return m
            else: on_message(*m)

    def end(self, keep: bool):
        """After a cell that came to its end: is it part of the session?"""
        self.conn.send(keep)
        while not keep and self.conn.recv()[0] != "gone": pass

    def close(self):
        self.conn.close()
        for p in {self.pid, self.proc.pid}:
            try: os.kill(p, signal.SIGKILL)
            except ProcessLookupError: pass
        self.proc.wait()
