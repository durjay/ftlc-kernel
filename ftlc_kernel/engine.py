"""The session: turns cells into FTLC programs, loads them into the runner and keeps the session's source.

Front ends (Jupyter, the agent interface) only call Session.execute().
"""
from __future__ import annotations
import codecs, hashlib, json, os, re, select, shlex, shutil, signal, socket, sqlite3, subprocess, sys, tempfile, threading, time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable
from . import fastsql, languages, libraries, names as short, native, plot, scene
from .complete import NOT_MEMBERS, STD, place, receiver
from .split import Incomplete, Item, idents, split

HERE = Path(__file__).parent
REPLACE_KINDS = ("decl", "func", "pre")
INPUT = {"cin", "stdin", "scanf", "vscanf", "getchar", "getchar_unlocked", "STDIN_FILENO"}     # names that say a cell may read its standard input
READ = re.compile(r"\bread\s*\(\s*0\s*,")
INSTEAD = {"scanf", "fscanf", "vscanf", "vfscanf", "getchar", "fgetc", "getc", "fgets", "fread", "getdelim", "getline", "read"}     # what input.h replaces


def reading(used: set, own: set, texts, header: str) -> list[str]:
    """The lines that let a cell ask for input, if it may read any."""
    if not INPUT & (used - own) and not ("read" in used - own and any(READ.search(t) for t in texts)): return []
    return [*(f"#define JUP_OWN_{n}" for n in sorted(INSTEAD & own) if n != "getline" or header == "input.h"), f'#include <{header}>']      # C++ can have several getline
RESULT = 100_000                               # characters of a value that are shown


def c_text(s: str) -> str: return '"' + "".join(f"\\{ord(c):03o}" if ord(c) < 32 or c in '"\\' else c for c in s) + '"'


@dataclass
class Entry:
    """A declaration or variable that later cells can use."""
    item: Item
    seq: float
    cell: str            # name shown in diagnostics: In[3]
    line: int
    col: int
    owner: str           # the front end's cell id; running that cell again replaces what it declared
    id: int = -1         # variables: slot number; statements: a number of their own
    src: str = ""        # the whole cell, for positions
    since: float = 0     # seq of the first definition of this name; anything older cannot mean this entry by it


@dataclass
class Result:
    status: str = "ok"                  # ok | compile_error | runtime_error | crash | interrupted | incomplete | internal
    error: dict | None = None           # {name, message}
    diagnostics: list = field(default_factory=list)
    fixed_code: str | None = None       # the cell with FTLC's certain fixes applied
    defined: list = field(default_factory=list)
    not_kept: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    cell: str = ""                      # the name diagnostics use for this cell
    timing_ms: dict = field(default_factory=dict)
    rolled_back: bool = False
    held: str = ""                      # why an automatic run was only a trial
    stale: list = field(default_factory=list)      # ids of cells that use what this one defined

    def as_dict(self): return {k: v for k, v in self.__dict__.items()}


def once(text: str) -> Callable[[], str | None] | None:
    """An `ask` for Session.execute that gives this text and then ends."""
    it = iter([text] if text else [])
    return lambda: next(it, None)


def cache_dir() -> Path:
    return Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "ftlc-kernel"


def build_runner() -> Path:
    """The runner is compiled once per version of runner.c, with the system compiler (it needs dlsym)."""
    u = os.uname()
    if (u.sysname, u.machine) not in (("Darwin", "arm64"), ("Linux", "x86_64"), ("Linux", "aarch64")):
        raise RuntimeError(f"ftlc-kernel runs on Apple silicon macOS and on Linux (x86-64, arm64), not {u.sysname} {u.machine} (see docs/design.md)")
    src = HERE / "runner.c"
    exe = cache_dir() / ("runner-" + hashlib.sha256(b"".join(p.read_bytes() for p in sorted(HERE.glob("runner*")))).hexdigest()[:16])
    if not exe.exists():
        if not shutil.which("cc"): raise RuntimeError(f"there is no C compiler (cc), which is needed once. Install it with: {'xcode-select --install' if u.sysname == 'Darwin' else 'sudo apt install gcc, or what your system has for it'}")
        exe.parent.mkdir(parents=True, exist_ok=True)
        tmp = exe.with_suffix(f".{os.getpid()}")
        subprocess.run(["cc", "-O2", "-fno-stack-protector", "-o", str(tmp), str(src)], check=True, capture_output=True)
        os.replace(tmp, exe)
    return exe


class Session:
    def __init__(self, ftlc: str | None = None, flags: list[str] | None = None):
        self.ftlc = ftlc or os.environ.get("FTLC") or shutil.which("ftlc") or str(Path.home() / ".ftlc/bin/ftlc")
        if not shutil.which(self.ftlc):
            raise RuntimeError(f"there is no FTLC at {self.ftlc}. Install it with: curl -fsSL https://ftlc.sh | bash   If it is somewhere else, name it: ftlc-kernel install --ftlc <path>, or the variable FTLC")
        self.flags = flags if flags is not None else ["-O1"]
        self.dir = Path(tempfile.mkdtemp(prefix="ftlc-kernel-"))
        self.runner = build_runner()
        self.numbers = self.dir / "numbers.txt"
        self.stable = self._has_number_file()
        self.proc = None
        self.compiler = None
        self.worker: languages.Worker | None = None      # where SQL, JavaScript and Lua run; started when needed
        self.python: languages.Worker | None = None      # where Python runs
        self.interrupted = False
        self.wake_r, self.wake_w = os.pipe()
        os.set_blocking(self.wake_r, False), os.set_blocking(self.wake_w, False)
        self.count = 0
        self.at: dict[str, float] = {}
        self.auto = False
        self.trace: list | None = None      # takes the steps of a Python cell, see replay.py
        self.quick = False           # compile at -O0, for cells that run briefly
        self.level = self.flags      # the flags of the cell being compiled
        self.libs: dict[str, libraries.Library] = {}     # what %use brought in
        self.ask: Callable[[], str | None] | None = None  # gives a line for std::cin
        self.unasked = False
        self.typed = open(self.dir / "input", "a+b", buffering=0)      # standard input of the cells
        self.reset()

    def _has_number_file(self) -> bool:
        """Does this ftlc have -fnumber-file, which keeps class and function numbers the same across builds?"""
        probe, out = self.dir / "probe.cpp", self.dir / "probe.txt"
        probe.write_text('#include <prelude.hpp>\nint main() { return __jup::failed; }\n')
        p = subprocess.run([self.ftlc, *self.flags, "-I", str(HERE), f"-fnumber-file={out}", str(probe), "-o", str(self.dir / "probe")], capture_output=True)
        if p.returncode or not out.exists(): return False
        # What every cell has. Only other names mean that a cell made something callable of its own.
        self.common = {line.split(" ", 1)[1] for line in out.read_text().splitlines()}
        return True

    # ---- the runner process
    def reset(self):
        self._stop()
        self.entries: list[Entry] = []
        self.seq = 0
        self.slots = 0
        self.forgotten: dict[str, str] = {}
        self.kept_code: list[Entry] = []   # statements and initializers that live values may still call into
        self.stale_classes: list[str] = []
        self.plots: dict[str, list[plot.Plot]] = {}    # the last plots of each notebook cell
        self.inputs: dict[str, dict[str, float]] = {}  # where the sliders of each cell stand
        self.uses: dict[str, set] = {}                 # the names each cell needs from others
        self.ran: dict[str, int] = {}                  # when each cell last ran for good
        self.runs = 0
        self.bound: set[str] = set()                   # variables that only code of the session's -O level can read, see _execute
        self.small: set[str] = set()                   # variables that are quick to scan
        self.not_fast: set[str] = set()                # SQL that C++ could not scan for
        self.epoch = getattr(self, "epoch", 0) + 1       # changes when the session may have, see explore.seek
        self.maker: dict[str, str] = {}                # which cell made an SQL table
        self.known = {**short.HELPERS, **short.INT}               # names that need no std:: or include, see names.py
        self.numbers.unlink(missing_ok=True)
        ours, theirs = socket.socketpair()
        self.out_r, out_w = os.pipe()
        self.err_r, err_w = os.pipe()
        self.proc = subprocess.Popen([str(self.runner), str(theirs.fileno())], stdin=self.typed, stdout=out_w,
                                     stderr=err_w, pass_fds=[theirs.fileno()], start_new_session=True,
                                     env={**os.environ, "OBJC_DISABLE_INITIALIZE_FORK_SAFETY": "YES"})      # %%objc in a process that forks before each cell
        os.close(out_w), os.close(err_w), theirs.close()
        os.set_blocking(self.out_r, False), os.set_blocking(self.err_r, False)
        self.ctl, self.buf, self.pid, self.snapshot = ours, bytearray(), self.proc.pid, True

    def _stop(self):
        for w in (self.worker, self.python):
            if w: w.close()
        self.worker = self.python = None
        if self.proc is None: return
        self.ctl.close()
        for p in {self.pid, self.proc.pid}:
            try: os.kill(p, signal.SIGKILL)
            except ProcessLookupError: pass
        self.proc.wait()
        os.close(self.out_r), os.close(self.err_r)
        self.proc = None

    def close(self):
        self._stop()
        self.typed.close()
        if self.wake_r >= 0: os.close(self.wake_r), os.close(self.wake_w)
        self.wake_r = -1
        shutil.rmtree(self.dir, ignore_errors=True)

    # ---- source
    def _visible(self, entries: list[Entry], body: list[Entry], kept: list[Entry] = ()) -> list[Entry]:
        """What this cell needs: every declaration, but of the variables only those that something names."""
        words = set()
        for e in [*body, *kept]: words |= e.item.ids
        vars_ = {}
        for e in entries:
            if e.item.kind in ("var", "bind"):
                for n in e.item.var.get("names", [e.item.name]): vars_[n] = e
            else: words |= e.item.ids
        use, todo = set(), [n for n in vars_ if n in words]
        while todo:
            e = vars_[todo.pop()]
            if id(e) in use: continue
            use.add(id(e))
            todo += [n for n in e.item.ids if n in vars_]
        return [e for e in entries if e.item.kind not in ("var", "bind") or id(e) in use]

    @staticmethod
    def _order(entries: list[Entry]) -> list[Entry]:
        """Session order, except that a redefined item moves after what it now uses (users follow it)."""
        entries = sorted(entries, key=lambda e: (e.item.kind != "pre", e.seq))
        by_name: dict[str, list[Entry]] = {}
        for e in entries:
            for n in e.item.var.get("names", [e.item.name]):
                if n and e.item.kind != "pre": by_name.setdefault(n, []).append(e)
        out, state = [], {}

        def visit(e):
            if id(e) in state: return
            state[id(e)] = 1
            for d in sorted((d for n in e.item.needs for d in by_name.get(n, ()) if d.item.key != e.item.key and d.since < e.seq), key=lambda d: d.seq): visit(d)
            out.append(e)
        for e in entries: visit(e)
        return out

    @staticmethod
    def _place(old: list[Entry], body: list[Entry], past: bool = False) -> tuple[list[Entry], list[Entry]]:
        """Where a cell redefines a name, what the session has that uses the name moves to just after the new definition."""
        at = {}
        for k, e in enumerate(body):
            for n in e.item.var.get("names", [e.item.name]):
                if n and e.item.kind != "pre": at[n] = (k, e.since)
        spot: dict[int, int] = {}
        moved = True
        while moved:
            moved = False
            for o in old:
                if o.item.kind == "pre": continue
                mine = set(o.item.var.get("names", [o.item.name])) - {""}
                # Not past what uses it, as in f() { int c; } with a new c = f(): one of the two shared names is a local one.
                # Names do not tell which, so if the cell does not compile, the other order (`past`) is tried.
                user = len(body) if past else next((k for k, e in enumerate(body) if mine & e.item.needs), len(body))
                k = max((at[n][0] for n in o.item.needs if n in at and at[n][0] < user and at[n][1] < o.seq and n not in mine), default=-1)
                if k > spot.get(id(o), -1):
                    spot[id(o)] = k
                    moved = True
                    for n in o.item.var.get("names", [o.item.name]):
                        if n and k > at.get(n, (-1, 0))[0]: at[n] = (k, o.since)
        out = []
        for k, e in enumerate(body):
            out.append(e)
            out += [o for o in old if spot.get(id(o)) == k]
        return [o for o in old if id(o) not in spot], out

    def _program(self, old: list[Entry], body: list[Entry], new: set, kept: list[Entry] = (), frozen=lambda e: False):
        """The C++ for one cell, and a map from its lines to cell lines (FTLC's fix-its give physical lines)."""
        lines, where = ['#include <prelude.hpp>'], {}      # in < >, as a notebook may have a plot.hpp or an input.h of its own beside it
        every = [*old, *body, *kept]
        used, own = {n for e in every for n in e.item.ids}, {n for e in every for n in e.item.var.get("names", [e.item.name])}
        lines += (extra := short.lines(self.known, used, own))
        if '#include <plot.hpp>' in extra:
            at = "".join(f'{{{c_text(k)}, {v!r}}}, ' for k, v in self.at.items())
            lines.append(f"namespace __jup {{ const Input inputs[] = {{{at}{{nullptr, 0}}}}; }}")
        lines += reading(used, own, (e.item.text for e in every), "input.hpp")
        if any("jup_native" in e.item.ids for e in [*old, *body]): lines.append('#include <native.hpp>')
        if any("__jrec" in e.item.ids for e in body): lines.append('#include <replay.hpp>')
        if any("__jup" in e.item.ids for e in body): lines.append('#include <sql.hpp>')
        if any(e.item.ids & {"jup_share", "jup_load"} or e.item.kind == "expr" for e in body): lines.append('#include <share.hpp>')

        # FTLC names a lambda after the tokens of the declaration around it and the file name where that declaration
        # starts. So generated lines always say "session", and code compiled again later keeps its names. Their line
        # numbers are free: for kept code they say which piece an error is in.
        mark = [1]

        def raw(s): lines.extend(s.split("\n"))

        def user(e: Entry, text: str, at: int, before="", after=""):
            line, col = e.line, e.col
            if at != e.item.at:
                line, col = self._pos(e, at)
            if before: raw(f'#line {mark[0]} "session"\n' + before)
            lines.append(f'#line {line} "{e.cell if mark[0] == 1 else f"kept {e.seq}"}"')
            for k, s in enumerate(text.split("\n")):
                lines.append(" " * col + s if k == 0 else s)
                where[len(lines)] = (e.cell, line + k)
            raw(f'#line {mark[0]} "session"\n' + (after or ";"))

        def type_of(e: Entry):
            v, i = e.item.var, e.id
            ref = "&" in v["ptr"]
            if e.item.kind == "bind" or v["auto"] or ref:
                how = "decltype(auto)" if ref else "auto" + ("*" if "*" in v["ptr"] and v["auto"] else "")
                text, at = v["init"], v["init_at"]
                if v.get("form") in ("{", "(") : text = text[1:-1]; at += 1
                user(e, text, at, f"static {how} __jmk_{i}() {{ return {'(' if ref or not text.startswith('{') else ''}",
                     f"{')' if ref or not text.startswith('{') else ''}; }}")
                raw(f"using __jty_{i} = decltype(__jmk_{i}());")
            elif v["ctad"] or v["dims"].startswith("[]"):
                decl = f"{v['type']} {v['ptr']} {v.get('raw') or e.item.name + v['dims']} {'=' if v['form'] == '=' else ''} "
                user(e, v["init"], v["init_at"], f"static auto __jtf_{i}() {{ {decl}", f"; return std::type_identity<std::remove_cv_t<decltype({e.item.name})>>{{}}; }}")
                raw(f"using __jty_{i} = typename decltype(__jtf_{i}())::type;")
            else:
                user(e, f"{v['type']} {v['ptr']}{v['dims']}", e.item.at, f"using __jty_{i} =")

        used = {id(e) for e in self._visible(old + [e for e in body if id(e) not in new], [e for e in body if id(e) in new])}

        def name_it(e: Entry):
            v, i = e.item.var, e.id
            const = "const" in v["type"].split() and "*" not in v["ptr"] or re.search(r"\*\s*const\s*$", v["ptr"]) or frozen(e)
            if e.item.kind == "bind":
                raw(f"static auto& __jsb_{i} = __jup::get<__jty_{i}>({i}); static {'const ' if const else ''}auto& {v['list']} = __jsb_{i};")
            else:
                raw(f"static {'const ' if const else ''}std::remove_reference_t<__jty_{i}>& {e.item.name} = __jup::get<__jty_{i}>({i});")

        def construct(e: Entry):
            v, i = e.item.var, e.id
            if e.item.kind == "bind" or v["auto"] or "&" in v["ptr"]:
                raw(f"static int __js_{i} = __jup::step([] {{ __jup::make<__jty_{i}>({i}, __jmk_{i}); }});")
            elif v["dims"]:
                user(e, v["init"] or "{}", v["init_at"], f"static int __js_{i} = __jup::step([] {{ __jty_{i} __a {'=' if v['form'] == '=' else ''}",
                     f"; __jup::move_in(*static_cast<__jup::Stored<__jty_{i}>*>(__jup::room<__jty_{i}>({i})), __a); __jup::born<__jty_{i}>({i}); }});")
            elif v["form"] == "=":
                user(e, v["init"], v["init_at"], f"static int __js_{i} = __jup::step([] {{ __jup::make<__jty_{i}>({i}, []() -> std::remove_const_t<__jty_{i}> {{ return", "; }); });")
            else:
                user(e, v["init"] or "()", v["init_at"] if v["init"] else e.item.at,
                     f"static int __js_{i} = __jup::step([] {{ using T = std::remove_const_t<__jty_{i}>; ::new (__jup::room<T>({i})) T", f"; __jup::born<T>({i}); }});")

        def held(e: Entry):
            if e.item.kind not in ("var", "bind"): return user(e, e.item.text, e.item.at)
            type_of(e)
            if id(e) in used: raw(f"static int __jck_{e.id} = __jup::step([] {{ __jup::check<__jty_{e.id}>({e.id}, \"{e.item.name}\"); }});")
            name_it(e)

        def statement(e: Entry):
            if e.item.kind == "stmt": user(e, e.item.text, e.item.at, f"static int __jst_{e.id} = __jup::step([] {{", "; });")
            else: user(e, e.item.text, e.item.at, f"static int __jst_{e.id} = __jup::step([] {{ __jup::share::Shown{{}}, (", "); });")

        for e in old: held(e)
        for e in body:
            if id(e) not in new: held(e)
            elif e.item.kind in ("var", "bind"): type_of(e), construct(e), name_it(e)
            elif e.item.kind in ("stmt", "expr"): statement(e)
            else: user(e, e.item.text, e.item.at)
        # Code of earlier cells that live values may call: a lambda in a std::function, the deleter of a shared_ptr.
        # Compiled again word for word, so FTLC gives it the same numbers, but switched off.
        if kept: raw("static int __jidle = __jup::idle = 1;")
        there = {id(e) for e in old} | {id(e) for e in body}
        for e in kept:
            mark[0] = e.seq * 100 + 100
            if e.item.kind in ("var", "bind"):
                if id(e) not in there: type_of(e)
                construct(e)
            else: statement(e)
        raw("int main() { return __jup::failed; }")
        return "\n".join(lines) + "\n", where

    def _pos(self, e: Entry, at: int):
        """Line and column (from 0, in bytes) of a character offset in the cell the entry came from."""
        head = e.src[:at]
        return head.count("\n") + 1, len(head[head.rfind("\n") + 1:].encode())

    # ---- running a cell
    def interrupt(self, *_):
        """Stop the cell that is compiling or running. Safe from a signal handler or another thread."""
        self.interrupted = True
        if (c := self.compiler) is not None: c.kill()
        try: os.write(self.wake_w, b"x")
        except BlockingIOError: pass

    def execute(self, code: str, on_output: Callable[[str, str], None] = lambda s, t: None,
                on_display: Callable[[str, bytes], None] = lambda m, d: None, cell_id: str = "", keep: bool = True,
                on_rich: Callable[[plot.Plot | languages.Table], None] | None = None, trial: bool = False,
                inputs: dict | None = None, auto: bool = False, trace: list | None = None, ask: Callable[[], str | None] | None = None) -> Result:
        """Run one cell. SIGINT stops it, when called on the main thread; interrupt() does from anywhere.
        A plot or table goes to on_rich, or as SVG or HTML to on_display. A trial runs the cell and then puts the session back as it was.
        `inputs` are positions of sliders, by label. `auto` marks a run nobody asked for: it may change a variable of another cell only if
        that cell ran since this one did, so once. Otherwise it becomes a trial. `ask` gives the next line for std::cin, or None at the end."""
        main = threading.current_thread() is threading.main_thread()
        self.interrupted = False
        try: os.read(self.wake_r, 4096)
        except BlockingIOError: pass
        before, drawn = signal.signal(signal.SIGINT, self.interrupt) if main else None, 0

        def rich(x):
            if on_rich: return on_rich(x)
            mime, data = next((m, d) for m, d in x.bundle().items() if isinstance(d, str))
            on_display(mime, data.encode())

        def show(mime, data):
            nonlocal drawn
            if mime == "application/x-jup-input": return self._feed()
            if mime == "application/x-jup-stat": return rich(plot.Stat(data))
            if mime == "application/x-jup-slider": return rich(plot.Slider(data))
            if mime.startswith("application/x-jup-surface"): return rich(scene.Surface(mime, data))
            if mime.startswith("application/x-jup-animation"): return rich(scene.Animation(mime, data))
            if mime.startswith("application/x-jup-rows"):
                t = json.loads(data.decode(errors="replace"))
                return rich(languages.Table(t["columns"], t["rows"], int(mime.split(";")[1])))
            if mime == "text/plain;result" and len(data) > RESULT: data = data[:RESULT] + f" ... ({len(data):,} characters in all)".encode()
            if not mime.startswith(plot.MIME): return on_display(mime, data)
            past = (self.plots.get(cell_id, []) if trial else self.plots.setdefault(cell_id, [])) if cell_id else []
            p = plot.Plot(mime, data, past[drawn] if drawn < len(past) else None)
            if not trial: past[drawn:drawn + 1] = [p]
            drawn += 1
            rich(p)
        was = self.count, self.seq, self.slots, self.numbers.read_bytes() if trial and self.numbers.exists() else None
        self.at = {**self.inputs.get(cell_id, {}), **{str(k): float(v) for k, v in (inputs or {}).items()}}
        if cell_id and self.at and not trial: self.inputs[cell_id] = self.at
        self.auto, self.trace = auto, trace
        self.epoch += not trial
        self.ask, self.unasked = None if trial or auto else ask, False
        self.typed.truncate(0), self.typed.seek(0)       # shared with the cells: what the last one left unread is gone
        whole, (code, wanted) = code, libraries.take(code)
        try:
            for spec in wanted:
                if bad := self._use(spec, on_output, download=not trial and not auto): return bad
            if wanted and not code.strip(): return Result(cell=f"In[{self.count}]")
            if m := languages.MAGIC.match(code): r = self._other_language(m, code[m.end():], on_output, show, rich, cell_id, trial)
            else: r = self._execute(code, on_output, show, cell_id, keep, trial)
            if cell_id and keep and not trial and not r.held and r.status in ("ok", "runtime_error"): self._note_uses("" if m and native.find(m.group(1)) else code, cell_id, r)      # those use nothing of others
            if self.unasked and not trial: r.warnings.append("the cell wanted to read, but there was no more input")
            if wanted and r.fixed_code: r.fixed_code = "\n".join(a if libraries.LINE.fullmatch(a) else b for a, b in zip(whole.split("\n"), r.fixed_code.split("\n")))
            return r
        finally:
            if trial:
                self.count, self.seq, self.slots, numbers = was
                if numbers is not None: self.numbers.write_bytes(numbers)
            if main: signal.signal(signal.SIGINT, before if before is not None else signal.default_int_handler)

    # ---- libraries and input
    def _search(self) -> list[str]:
        """Where headers are found: ours, those beside the notebook, those of libraries."""
        return ["-I", str(HERE), "-iquote", os.getcwd(), *(a for l in self.libs.values() for a in l.headers())]

    def _use(self, spec: str, on_output, download: bool) -> Result | None:
        """One %use line. Returns what went wrong, if anything did; then the session has the libraries it had."""
        def failed(name, message, status="runtime_error"): return Result(cell=f"In[{self.count}]", status=status, error=dict(name=name, message=message))

        def run(command):
            p = self.compiler = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, errors="replace")
            if self.interrupted: p.kill()
            _, said = p.communicate()
            self.compiler = None
            return p.returncode, said

        say = lambda text: on_output("stdout", text)
        if not spec:
            say("".join(f"{l}\n" for l in self.libs.values()) or "no libraries in use\n")
            say(f"%use ./folder, %use owner/repository@version, or one of: {', '.join(libraries.KNOWN)}\n")
            return None
        try: lib = libraries.find(spec, Path.cwd(), cache_dir() / "libraries", run, say, download)
        except (libraries.LibraryError, OSError) as e:
            if self.interrupted: return failed("Interrupted", "stopped; the library is not in use", "interrupted")
            return failed("LibraryError", str(e))
        had = self.libs.get(lib.name)
        if had and (had.root, had.version, had.sources, had.defines) == (lib.root, lib.version, lib.sources, lib.defines): return None
        before, self.libs = self.libs, {**self.libs, lib.name: libraries.prepared(lib, self.dir / "headers" / re.sub(r"\W", "_", f"{lib.name} {len(self.libs)}"))}
        if lib.files():
            # Found out now, as otherwise every later cell would fail.
            path = self.dir / "use.cpp"
            path.write_text("int main() {}\n")
            code, said = run([self.ftlc, *self.flags, *self._search(), "-w", str(path), *map(str, lib.files()), "-o", str(self.dir / "use")])
            if code:
                self.libs = before
                if self.interrupted: return failed("Interrupted", "stopped; the library is not in use", "interrupted")
                said = "\n".join(l for l in said.splitlines() if not l.startswith("experimental:"))
                return failed("LibraryError", f"{lib.name} does not compile with FTLC, so it is not in use:\n{said[:3000]}")
        say(f"{lib}\n")
        return None

    def _feed(self):
        """A cell waits for std::cin: puts the next line into its standard input, or nothing at the end."""
        line = self.ask() if self.ask else None
        if line is None: self.unasked = True
        else:
            at = os.lseek(self.typed.fileno(), 0, os.SEEK_CUR)          # the cell reads through the same position
            self.typed.write((line if line.endswith("\n") else line + "\n").encode())
            os.lseek(self.typed.fileno(), at, os.SEEK_SET)

    def _other_language(self, magic, code, on_output, on_display, on_rich, cell_id, trial) -> Result:
        """A cell that starts with %%sql, %%js, %%lua or %%py."""
        if magic.group(1) == "c" and not magic.group(2).strip(): return self._c("\n" * magic.group(0).count("\n") + code, on_output, on_display, trial)
        if native.find(magic.group(1)): return self._native(magic.group(1), magic.group(2), "\n" * magic.group(0).count("\n") + code, on_output, on_display, cell_id, trial)
        t0 = time.perf_counter()
        self.count += 1
        res = Result(cell=f"In[{self.count}]")

        def failed(name, message, status="runtime_error"):
            res.status, res.error = status, dict(name=name, message=message)
            return res
        language, target = languages.NAMES.get(magic.group(1)), magic.group(2).strip()
        if not language: return failed("UnknownLanguage", f"unknown language %%{magic.group(1)}; there are %%c, %%sql, %%js, %%lua, %%py, {', '.join('%%' + n for n in native.LANGUAGES)}, and cells without one are C++")
        if target and (not re.fullmatch(r"[A-Za-z_]\w*", target) or target in languages.KEYWORDS):
            return failed("BadName", f"'{target}' cannot be the name of a C++ variable; after %%{magic.group(1)} comes the variable that takes the result, or nothing")
        live = {n for e in self.entries if e.item.kind in ("var", "bind") for n in e.item.var.get("names", [e.item.name])}
        # Variables go to SQL as tables, and also as values where the query says :name.
        params = set(re.findall(r":([A-Za-z_]\w*)", code)) & live if language == "sql" else set()
        tables, values, count = {}, {}, self.count
        names = languages.words(re.sub(r":[A-Za-z_]\w*", "", code) if language == "sql" else code) & live
        fast = fastsql.translate(code, live, bool(target)) if language == "sql" and names and code not in self.not_fast and sqlite3.sqlite_version_info >= (3, 43) else []       # older ones sum in another way
        while True:
            rest = code
            for f in fast: rest = rest[:f.at] + " " * (f.end - f.at) + rest[f.end:]
            if fast: names = languages.words(re.sub(r":[A-Za-z_]\w*", "", rest)) & live
            ask = [("table" if language == "sql" else "value", n) for n in sorted(names)] + [("value", n) for n in sorted(params)]
            if not ask and not fast: break
            tables, values, got = {}, {}, None

            def take(mime, data): (tables if mime.split(";")[1] == "table" else values).__setitem__(mime.split(";")[2], data.decode(errors="replace"))
            self.count -= 1                  # the C++ parts have the name of this cell
            quick, self.quick = self.quick, all(f.source in self.small for f in fast) if fast else self.quick
            try: got = self._execute("\n".join([f'jup_share("{k}", "{n}", {n});' for k, n in ask] + [f.code for f in fast]), on_output, take, "", False, False)
            finally: self.count, self.quick = count, quick
            if fast and got.status == "ok":  # -O0 compiles 10 ms faster and scans ten times slower, which pays for small data
                (self.small.difference_update if got.timing_ms.get("run", 0) > (10 if self.small.issuperset(f.source for f in fast) else 0.8) else self.small.update)({f.source for f in fast})
            if not fast or got.status not in ("compile_error", "runtime_error"): break
            if got.error["name"] != "StaleVariable": self.not_fast.add(code)        # something in it that only SQLite does the same way
            fast, names = [], languages.words(re.sub(r":[A-Za-z_]\w*", "", code)) & live
        if ask or fast:
            if got.status != "ok":
                got.cell, got.diagnostics = res.cell, []
                return got
        python = language == "py"
        if python and not self.python: self.python = languages.Worker(direct=True)
        if not python and not self.worker: self.worker = languages.Worker()
        worker = self.python if python else self.worker

        def message(kind, *a):
            if kind == "out": on_output(*a)
            elif kind == "trace": self.trace += a[0]
            elif kind == "result": on_display("text/plain;result", a[0].encode(errors="replace"))
            elif kind == "table": on_rich(languages.Table(*a))
            elif kind == "bundle": on_rich(languages.Bundle(*a))
            else: on_display(*a)
        request = dict(language=language, code=code, tables=tables, values=values, wanted=bool(target), names=sorted(languages.words(code)), cell=cell_id, trial=trial, trace=50_000 if self.trace is not None else 0, fast=[(f.source, f.at, f.end, f.text) for f in fast])
        try:
            if python and self.worker:                   # the tables of SQL, by name; C++ variables go first
                got = self.worker.run(dict(language="tables", names=[n for n in request["names"] if n not in values]), self.wake_r, lambda: False, message)
                self.worker.end(True)
                if got[0] == "done": request["values"] = got[2] | values
            end = worker.run(request, self.wake_r, lambda: self.interrupted, message)
        except (EOFError, OSError):
            worker.close()
            if python: self.python = None
            else: self.worker = None
            if self.interrupted: return failed("Interrupted", f"the cell did not stop when asked, so its process was ended; the variables of {languages.TITLE[language]} are lost", "interrupted")
            return failed("Crash", f"the process for {languages.TITLE[language]} ended; its variables are lost, those of C++ are not", "crash")
        if end[0] == "gone":
            res.rolled_back = True
            if self.interrupted: return failed("Interrupted", "the cell was stopped; the session is as it was before it", "interrupted")
            if python: return failed("NoTrial", "a library in this session does not work in a trial run; run the cell to see its result", "crash")
            return failed("Crash", f"the {languages.TITLE[language]} cell ended the process ({f"signal {-end[1]}" if end[1] < 0 else f"exit code {end[1]}"}); the session is as it was before it", "crash")
        keep = False
        try:
            if end[0] == "error":
                keep = not trial                 # like C++: what ran before the error stays
                if self.interrupted: failed("Interrupted", "the cell was stopped; what it did before stays", "interrupted")
                else: failed(end[1], end[2])
            else:
                res.timing_ms["run"] = round(end[1], 2)
                res.made = end[3]
                if self.auto and end[4] and self.maker.get(end[4].lower()) not in self._fresh(cell_id): res.held, trial = f"it changes the table '{end[4]}' of another cell", True
                if target:
                    value = [dict(zip(languages.distinct(end[2][0]), r)) for r in end[2][1]] if language == "sql" else end[2]
                    if value is None: return failed("NoValue", f"the cell has no value to store in '{target}'; end it with an expression")
                    if value == []: res.warnings.append(f"{res.cell}: the result is empty, so its types are unknown and '{target}' holds text")
                    if value == [] and language == "sql": value, columns = [{c: None for c in languages.distinct(end[2][0])}], True
                    else: columns = False
                    decl, data = languages.as_cpp(target, value)
                    if columns: decl, data = decl.replace("std::optional<std::string>", "std::string"), b"\0" * 8
                    path = self.dir / "result.bin"
                    path.write_bytes(data)
                    self.count -= 1
                    got = self._execute(f'{decl}\njup_load({target}, "{path}");', on_output, on_display, cell_id, True, trial)
                    self.count = count
                    if got.status != "ok":
                        got.cell, got.diagnostics = res.cell, []
                        return got
                    res.defined, res.warnings = got.defined, res.warnings + got.warnings
                keep = not trial
        except ValueError as e: failed("NoCppType", str(e))
        finally: worker.end(keep)
        res.timing_ms["total"] = round((time.perf_counter() - t0) * 1e3, 2)
        return res

    def _note_uses(self, code: str, cell_id: str, r: Result):
        """Remembers what the cell needs, and finds the cells that need what it made."""
        made = set(r.defined) | set(r.not_kept) | set(getattr(r, "made", ()))
        self.runs += 1
        self.ran[cell_id] = self.runs
        self.maker.update({n.lower(): cell_id for n in getattr(r, "made", ())})
        self.uses[cell_id] = languages.words(code) - made
        r.stale = [c for c, uses in self.uses.items() if c != cell_id and uses & made]

    def _fresh(self, cell_id: str) -> set:
        """The cells that ran since this one did."""
        return {c for c, n in self.ran.items() if n > self.ran.get(cell_id, self.runs)}

    def _changes_others(self, seen, body, new, where_cell: str, cell_id: str) -> str:
        """A variable or function through which the cell changes variables of other cells, or "". FTLC tells: with those variables const,
        such a cell does not compile. A change through a pointer is not seen."""
        fresh = self._fresh(cell_id)
        reach, todo = set(), [n for e in body for n in e.item.ids]
        by_name = {n: e for e in seen for n in e.item.var.get("names", [e.item.name]) if n}
        while todo:
            n = todo.pop()
            if n in reach: continue
            reach.add(n)
            if n in by_name: todo += by_name[n].item.ids
        theirs = {n for n in reach if n in by_name and by_name[n].item.kind in ("var", "bind") and id(by_name[n]) not in new and by_name[n].owner not in fresh}
        if not theirs: return ""
        for text in [e.item.text for e in body] + [by_name[n].item.text for n in reach if n in by_name and by_name[n].item.kind == "func"]:
            if w := short.written(text, theirs): return w
        old, steps = self._place(seen, body)
        src, _ = self._program(old, steps, new, (), lambda e: id(e) not in new and e.owner not in fresh)
        path = self.dir / "const.cpp"
        path.write_text(src)
        p = subprocess.run([self.ftlc, *self.flags, *self._search(), "-fsyntax-only", "-w", "-ferror-limit=0", "--diagnostics-format=json", str(path)],
                           capture_output=True, text=True, errors="replace", timeout=5)
        if not p.returncode: return ""
        for line in p.stderr.splitlines():
            try: d = json.loads(line)
            except ValueError: continue
            if not isinstance(d, dict) or d.get("severity") != "error": continue
            if d.get("file") == where_cell: return next((n for e in body for n in sorted(e.item.ids) if n in theirs), None) or min(theirs)
            for e in seen:
                if e.cell != d.get("file") or e.item.name not in reach or not e.item.text: continue
                last = e.item.text.rsplit("\n", 1)
                end = (e.line + e.item.text.count("\n"), len(last[-1]) + (e.col if len(last) == 1 else 1))
                if (e.line, e.col) <= (d["line"], d["col"]) <= end: return next((n for n in sorted(e.item.ids) if n in theirs), e.item.name)
        return ""

    def _c(self, code: str, on_output, on_display, trial: bool) -> Result:
        """A cell in C is a program of its own. Without a main, its statements become one."""
        t0 = time.perf_counter()
        self.count += 1
        res = Result()
        cell = res.cell = f"In[{self.count}]"
        try: items = split(code, set())
        except Incomplete as x:
            res.status, res.error = "incomplete", dict(name="IncompleteCode", message=f"the cell ends inside a {x}" if str(x) != ";" else "expected ';' at the end of the cell")
            return res
        asks = reading({n for i in items for n in i.ids}, {i.name for i in items}, [code], "input.h")
        lines, where = [*(f"#include <{h}.h>" for h in ("stdio", "stdlib", "string", "math", "stdint", "stdbool")), *asks], {}

        def add(it, before="", after=""):
            line = code[:it.at].count("\n") + 1
            lines.append(f'#line {line} "{cell}"')
            col = it.at - code.rfind("\n", 0, it.at) - 1
            for k, s in enumerate(it.text.split("\n")):
                lines.append((before + " " * max(0, col - len(before)) if k == 0 else "") + s)
                where[len(lines)] = (cell, line + k)
            if after: lines.append(after)
        if any(i.name == "main" for i in items): lines, where = [*asks, f'#line 1 "{cell}"', *code.split("\n")], {len(asks) + k + 2: (cell, k + 1) for k in range(code.count("\n") + 1)}
        else:
            lines.append('#define JUP_SHOW(x) printf(_Generic((x), char: "%c\\n", char*: "%s\\n", const char*: "%s\\n", float: "%g\\n", double: "%.15g\\n", '
                         'unsigned: "%u\\n", long: "%ld\\n", unsigned long: "%lu\\n", long long: "%lld\\n", unsigned long long: "%llu\\n", default: "%d\\n"), (x))')
            inside = ("var", "stmt", "expr", "bind")
            for it in items:
                if it.kind not in inside: add(it, after=";" if it.kind == "decl" else "")
            lines.append("int main(void) {")
            body = [i for i in items if i.kind in inside]
            for k, it in enumerate(body):
                if it.kind in ("var", "bind"):                # several names of one declaration start at the same place; take it whole
                    if k and body[k - 1].at == it.at: continue
                    it = replace(it, text=code[it.at:next((i.at for i in items if i.at > it.at), len(code))].rstrip())
                add(it, "JUP_SHOW((" if it.kind == "expr" else "", "\n));" if it.kind == "expr" else "")
            lines.append("return 0; }")
        ok = self._compile("\n".join(lines) + "\n", where, cell, code, res, "cell.c")
        res.timing_ms = dict(compile=round((time.perf_counter() - t0) * 1e3, 2))
        if self.interrupted: res.status, res.error, res.diagnostics = "interrupted", dict(name="Interrupted", message="stopped while compiling; the cell did not run"), []
        elif ok: self._run(res, on_output, on_display, trial)
        res.timing_ms["total"] = round((time.perf_counter() - t0) * 1e3, 2)
        return res

    def _native(self, name, options, code, on_output, on_display, cell_id, trial) -> Result:
        """A cell for another compiler, see native.py."""
        t0 = time.perf_counter()
        self.count += 1
        res = Result(cell=f"In[{self.count}]")

        def end(status="ok", name="", message=""):
            res.status, res.error = status, dict(name=name, message=message) if name else None
            res.timing_ms["total"] = round((time.perf_counter() - t0) * 1e3, 2)
            return res
        name = native.ALSO.get(name, name)
        language = native.find(name)
        try: options = shlex.split(options)
        except ValueError as x: return end("compile_error", "BadOptions", f"the options after %%{name}: {x}")
        if not (compiler := native.tool(language.compilers)):
            return end("compile_error", "NoCompiler", f"no compiler for {language.title} found ({' or '.join(language.compilers)}); it comes with {language.get}")
        if not code.strip(): return end()
        unit = native.read(name, code, res.cell)
        if unit.library:
            if sys.platform == "linux": return end("compile_error", "NoLibrary", f"on Linux, C++ cells cannot call {language.title} yet; give the cell a main to run it as a program")
            if not unit.functions:
                why = f"{', '.join(unit.skipped)}: parameters and result must be numbers or pointers to them" if unit.skipped else \
                      "say its type in a comment, such as // int add(int, int);" if name == "asm" else 'in C++, it must be extern "C"' if name.endswith("++") else "there is none"
                return end("compile_error", "NoFunction", f"the cell has neither a main nor a function that C++ can call: {why}")
            for f in unit.skipped: res.warnings.append(f"{res.cell}: C++ cannot call '{f}'; parameters and result must be numbers or pointers to them")
        place, made = self.dir / "native", native.key(name, compiler, unit, options, res.cell)
        place.mkdir(exist_ok=True)
        out = place / (made or f"new{time.monotonic_ns()}") / "cell"      # a program may show its own name
        if not out.exists():
            source = place / f"cell{language.ext}"
            source.write_text(unit.text)
            with tempfile.TemporaryDirectory(dir=place) as work:      # compilers leave files beside the result
                new = Path(work) / "cell"
                p = self.compiler = subprocess.Popen(native.command(name, compiler, unit, options, str(source), str(new)), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                                     text=True, errors="replace", cwd=work if name == "ada" else None)
                if self.interrupted: p.kill()
                said, _ = p.communicate()
                self.compiler = None
                res.timing_ms["compile"] = round((time.perf_counter() - t0) * 1e3, 2)
                if self.interrupted: return end("interrupted", "Interrupted", "stopped while compiling; the cell did not run")
                said = native.tidy(said, source, res.cell)
                if p.returncode or not new.exists():
                    return end("compile_error", "CompileError", said or f"{os.path.basename(compiler)} ended with exit code {p.returncode}")
                if said: on_output("stderr", said + "\n")
                out.parent.mkdir(exist_ok=True)
                new.rename(out)
        if unit.library:
            self.count -= 1
            made = self._execute(native.wrappers(str(out), unit.functions), on_output, on_display, cell_id, True, trial)
            made.timing_ms["compile"], made.warnings = round(made.timing_ms.get("compile", 0) + res.timing_ms.get("compile", 0), 2), res.warnings
            return made
        t1 = time.perf_counter()
        code = native.run(str(out), on_output, self.wake_r, lambda: self.interrupted)
        res.timing_ms["run"] = round((time.perf_counter() - t1) * 1e3, 2)
        if self.interrupted: return end("interrupted", "Interrupted", "the program was stopped")
        if code < 0: return end("crash", "Crash", f"the program ended with signal {-code} ({signal.strsignal(-code)}); the session is not affected")
        return end("runtime_error", "ExitCode", f"the program ended with exit code {code}") if code else end()

    def _read(self, code: str, cell: str, owner: str) -> list[Entry]:
        """The items of a cell, numbered."""
        templates = {e.item.name for e in self.entries if e.item.text.startswith("template")}
        body, called = [], False
        for it in split(code, templates, self._variables()):
            e = Entry(it, 0, cell, 0, 0, owner)
            e.src = code
            e.line, e.col = self._pos(e, it.at)
            if it.kind == "func" and it.name == "main":     # a pasted whole program: run it, keep the rest
                it.text = re.sub(r"\bmain\b", "jup_main", it.text, count=1)
                it.kind, it.key, called = "main", "", "()" in it.key.replace(" ", "").replace("(void)", "()")
            self.seq += 1
            e.seq = e.since = self.seq
            if it.kind in ("var", "bind"): e.id, self.slots = self.slots, self.slots + 1
            else: e.id = self.seq
            body.append(e)
        if any(e.item.kind == "main" for e in body):
            args = "()" if called else "(1, __jargv)"
            it = Item("stmt", "", 0)
            self.seq += 1
            e = Entry(it, self.seq, "session", 1, 0, "", self.seq)
            e.src = ""
            it.text = f'static char __ja[] = "a.out"; static char* __jargv[] = {{__ja, nullptr}}; if (int r = jup_main{args}) throw std::runtime_error("main returned " + std::to_string(r));'
            body.append(e)
        return body

    def _keep_meaning(self, body: list[Entry]):
        """The cell defines a name that older cells use for the one of std, as in `int max = 3;`. They go on meaning std's."""
        def own(entries): return {n for e in entries for n in e.item.var.get("names", [e.item.name])}
        for name in own(body) - own(self.entries):
            _, space = self.known.get(name, ("", ""))
            if not space: continue
            for e in self.entries:
                if name not in e.item.ids: continue
                e.item.text = short.qualify(e.item.text, name, space)
                if "type" in e.item.var: e.item.var["type"] = short.qualify(e.item.var["type"], name, space)
                if name in short.INT and e.item.var.get("init"): e.item.var["init"] = short.qualify(e.item.var["init"], name, space)      # a lambda would go on with the one for int

    def _others(self, body: list[Entry], owner: str) -> list[Entry]:
        """What stays of the session once this cell's definitions replace older ones."""
        keys, names = {}, {}
        for e in body:
            if e.item.key and e.item.kind != "bind": keys[e.item.key] = e
            for n in e.item.var.get("names", [e.item.name]):
                if n: names[n] = e
        old = []
        for o in self.entries:
            mine = o.owner == owner and o.item.kind in REPLACE_KINDS
            shadow = keys.get(o.item.key)
            on = o.item.var.get("names", [o.item.name])
            for e in body:
                if any(n and n in on for n in e.item.var.get("names", [e.item.name])): e.since = min(e.since, o.since)
            # A namespace may be continued in another cell. One that defines all of an older one again replaces it.
            again = o.item.var.get("inner") and any(e.item.name == o.item.name and o.item.var["inner"] <= e.item.var.get("inner", frozenset()) for e in body)
            if shadow or mine or again or any(n in names and (o.item.kind in ("var", "bind") or names[n].item.kind in ("var", "bind")) for n in on if n):
                continue
            old.append(o)
        return old

    def _execute(self, code, on_output, on_display, cell_id, keep, trial) -> Result:
        t0, was = time.perf_counter(), (self.count, self.seq, self.slots)
        res = Result()
        self.count += 1
        cell = res.cell = f"In[{self.count}]"
        try:
            body = self._read(code, cell, cell_id or cell)
            self._keep_meaning(body)
        except Incomplete as x:
            res.status, res.error = "incomplete", dict(name="IncompleteCode", message=f"the cell ends inside a {x}" if str(x) != ";" else "expected ';' at the end of the cell")
            return res
        owner = cell_id or cell
        old = self._others(body, owner)
        # Duplicate declarations inside one cell stay: the compiler reports them.
        t1, kept = time.perf_counter(), self.kept_code
        numbers = self.numbers.read_text() if self.stable and self.numbers.exists() else ""
        while True:
            seen, new = self._order(self._visible(old, body, kept)), {id(e) for e in body}
            quick = self.quick and not any(self.bound & {e.item.name, *e.item.var.get("names", ())} for e in seen)
            self.level = [f for f in self.flags if not f.startswith("-O")] + ["-O0"] if quick else self.flags
            src, where = self._program(*self._place(seen, body), new, kept)
            ok = self._compile(src, where, cell, code, res)
            if not ok and not self.interrupted:
                src2, where2 = self._program(*self._place(seen, body, past=True), new, kept)
                other = Result(cell=cell)
                if src2 != src and self._compile(src2, where2, cell, code, other): ok, res = True, other
            if ok or self.interrupted: break
            more = {n[0]: n[1:] for d in res.diagnostics if d["severity"] == "error" and (n := short.unknown(d["message"])) and n[0] not in self.known}
            if more:
                self.known.update(more)
                res.status, res.error, res.diagnostics, res.fixed_code = "ok", None, [], None
                continue
            # Kept code may no longer compile after a redefinition. It goes; a value that still needs it cannot be called.
            errors = [d for d in res.diagnostics if d["severity"] == "error"]
            bad = {d["line"] // 100 - 1 for d in errors if d["file"] == "session"} | {int(d["file"][5:]) for d in errors if (d["file"] or "").startswith("kept ")}
            fits = [e for e in kept if e.seq not in bad]
            if len(fits) == len(kept): break
            kept, res.status, res.error, res.diagnostics, res.fixed_code = fits, "ok", None, [], None
        t2 = time.perf_counter()
        res.timing_ms = dict(prepare=round((t1 - t0) * 1e3, 2), compile=round((t2 - t1) * 1e3, 2))
        if self.interrupted:
            res.status, res.error, res.diagnostics = "interrupted", dict(name="Interrupted", message="stopped while compiling; the cell did not run"), []
            return res
        if not ok:
            for d in res.diagnostics:
                m = re.search(r"undeclared identifier '(\w+)'", d["message"])
                if m and m.group(1) in self.forgotten: d["help"] = self.forgotten[m.group(1)]
            return res
        if self.auto and not trial and keep and (other := self._changes_others(seen, body, new, cell, owner)):
            res.held, trial = f"it changes '{other}', which belongs to another cell", True
        live = self._run(res, on_output, on_display, trial)
        if quick and res.error and res.error["name"] == "StaleVariable":
            # FTLC lays out a map or set with numbers as keys in another way at -O0. The cell has not begun: variables are checked first.
            self.bound.add(res.error["message"].split("'")[1])
            self.count, self.seq, self.slots = was
            self.quick = False
            try: return self._execute(code, on_output, on_display, cell_id, keep, trial)
            finally: self.quick = True
        res.timing_ms["total"] = round((time.perf_counter() - t0) * 1e3, 2)
        if live is None or trial: return res      # crash, interrupt or trial: the session is as before the cell
        if lost := sorted({e.cell for e in self.kept_code if e not in kept}):
            res.warnings.append(f"{res.cell}: code from {', '.join(lost)} no longer compiles after this change; a std::function or pointer to a lambda made there cannot be called any more")
        self.kept_code = kept
        if not keep: return res
        if self.stable: self._warn_stale_classes(numbers, self.numbers.read_text(), body, res)
        if self.stable and self._needs_code(numbers, self.numbers.read_text(), body):
            ours = not any(set(short.HELPERS) & set(e.item.var.get("names", [e.item.name])) for e in [*old, *body])       # these keep nothing of what they are given
            self.kept_code = kept + [e for e in body if (e.item.kind in ("var", "bind", "stmt") or e.item.kind == "expr" and not re.fullmatch(r"[\w.:\s]+", e.item.text))
                                     and not (ours and re.match(r"(jup\s*::\s*)?(plot|bars|stat|surface|animate)\s*\(", e.item.text))]
        for e in body:
            if e.item.kind in ("var", "bind"):
                state = live[e.id] if e.id < len(live) else "0"
                e_names = e.item.var.get("names", [e.item.name])
                if state == "1":
                    old.append(e)
                    res.defined += e_names
                    for n in e_names: self.forgotten.pop(n, None)
                elif state == "2":
                    res.not_kept += e_names
                    for n in e_names:
                        self.forgotten[n] = (f"'{n}' from {cell} lived only in that cell: its type holds a virtual function table, function pointer or "
                                             "type-erased callable (std::function, std::shared_ptr, std::any), and FTLC numbers those per build")
            elif e.item.kind in REPLACE_KINDS:
                old.append(e)
                if re.search(r"\{.*\bstatic\b(?!\s+(?:inline\s+)?(?:constexpr|const|consteval)\b)[^(){};]*[={;]", e.item.text, re.S):
                    res.warnings.append(f"{cell}:{e.line}: a 'static' variable inside '{e.item.name or 'this declaration'}' starts over in every cell; use a variable of the notebook to keep its value")
                if e.item.name: res.defined.append(e.item.name)
        # A declaration that names a variable which was not kept would break every later cell: it goes too.
        have = {n for e in old for n in e.item.var.get("names", [e.item.name])}
        gone = {n for e in body if e.item.kind in ("var", "bind") for n in e.item.var.get("names", [e.item.name])} - have
        while gone:
            lost = [e for e in old if e.owner == owner and e.item.kind != "pre" and gone & (e.item.ids - {e.item.name})]
            if not lost: break
            old = [e for e in old if e not in lost]
            for e in lost:
                for n in e.item.var.get("names", [e.item.name]):
                    if n:
                        self.forgotten[n] = f"'{n}' from {cell} was dropped because it uses {', '.join(sorted(gone & e.item.ids))}, which was not kept"
                        res.not_kept.append(n)
                        if n in res.defined: res.defined.remove(n)
            gone = {n for e in lost for n in e.item.var.get("names", [e.item.name]) if n}
        self.entries = old
        self.bound -= set(res.defined)
        if res.defined: self.not_fast.clear()
        return res

    def _warn_stale_classes(self, before: str, after: str, body: list[Entry], res: Result):
        """A class with virtual functions whose layout changed has a new number. Objects of the old one may live on behind
        a base pointer, where no type check sees them. Using one, or deleting it, makes ftlc stop the program."""
        def named(text):
            out = {}
            for line in text.splitlines():
                n, kind, *rest = line.split(" ", 4)
                if kind == "class" and len(rest) == 3: out.setdefault((rest[1], rest[2]), set()).add(n)
            return out
        old, new = named(before), named(after)
        mine = {e.item.name for e in body if e.item.kind == "decl"}
        for key, numbers in new.items():
            if key in old and numbers > old[key] and re.sub(r"<.*", "", key[0]) in mine:
                self.stale_classes.append(key[0])
                res.warnings.append(f"{res.cell}: '{key[0]}' changed and has virtual functions: old '{key[0]}' objects held through a base pointer cannot be used or deleted any more; run the cell that defines the variable holding them again")

    def _needs_code(self, before: str, after: str, body: list[Entry]) -> bool:
        """Did this cell's statements create something callable that its declarations do not contain?"""
        named = {e.item.name for e in body} | {"main.statics", "__ftl_fflush_all"}
        known = set(before.splitlines())
        for line in after.splitlines():
            if line in known or line.split(" ", 1)[1] in self.common: continue
            kind, name = line.split(" ", 2)[1], line.split(" ", 3)[2:]
            name = " ".join(name)
            if kind == "callable": return True
            if kind == "class" and (" of " in name or "<" in name): return True
            if kind == "function" and name.split("(")[0].split("::")[-1] not in named: return True
        return False

    def _compile(self, src, where, cell, code, res: Result, name="cell.cpp") -> bool:
        path, self.exe = self.dir / name, self.dir / "cell"
        path.write_text(src)
        pie = ["-pie"] if sys.platform == "linux" else []        # the Linux loader needs it; macOS programs always are
        same = [f"-fnumber-file={self.numbers}", "-DJUP_STABLE_NUMBERS"] if self.stable and name == "cell.cpp" else []
        p = self.compiler = subprocess.Popen([self.ftlc, *self.level, *pie, *same, *self._search(), "--diagnostics-format=json", str(path), *(str(f) for l in self.libs.values() for f in l.files()), "-o", str(self.exe)],
                                             stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, errors="replace")
        if self.interrupted: p.kill()                             # it came before there was a process to stop
        _, stderr = p.communicate()
        self.compiler = None
        other, edits = [], []
        for line in stderr.splitlines():
            try: d = json.loads(line)
            except ValueError: d = None
            if not isinstance(d, dict) or "message" not in d:
                if not line.startswith("experimental:"): other.append(line)
                continue
            mine = d.get("file") == cell
            if d["severity"] != "error" and not mine: continue
            for f in d.get("fixits", []):
                if "line" not in f: continue                     # one about the whole file
                spot = where.get(f["line"]) if f.get("file") == str(path) else None
                f["file"], f["line"] = spot if spot else (f.get("file"), f["line"])
                if spot and spot[0] == cell and f.get("applies") and f.get("edit") == "replace-span": edits.append(f)
            res.diagnostics.append(d)
        if edits: res.fixed_code = apply_fixits(code, edits)
        if p.returncode == 0: return True
        errors = [d for d in res.diagnostics if d["severity"] == "error"]
        if p.returncode == 1 and errors:
            res.status, res.error = "compile_error", dict(name="CompileError", message=errors[0]["message"])
        else:
            res.status = "internal"
            res.error = dict(name="FTLCInternalError" if p.returncode == 4 else "FTLCError", message=f"ftlc exit code {p.returncode}\n" + "\n".join(other[-20:]))
        return False

    def _drain(self, on_output):
        for fd, name in ((self.out_r, "stdout"), (self.err_r, "stderr")):
            while True:
                try: data = os.read(fd, 1 << 16)
                except BlockingIOError: break
                if not data: break
                on_output(name, self._decode(name, data))

    def _decode(self, name, data: bytes) -> str:
        if not hasattr(self, "_dec"): self._dec = {n: codecs.getincrementaldecoder("utf-8")("replace") for n in ("stdout", "stderr")}
        return self._dec[name].decode(data)

    def _frames(self):
        while (n := self.buf.find(b"\n")) >= 0:
            ev, a, b = self.buf[:n].split()
            end = n + 1 + int(a) + int(b)
            if len(self.buf) < end: return
            x, y = bytes(self.buf[n + 1:n + 1 + int(a)]), bytes(self.buf[n + 1 + int(a):end])
            del self.buf[:end]
            yield ev.decode(), x, y

    def _run(self, res: Result, on_output, on_display, trial=False) -> str | None:
        """Load and run the compiled cell. Returns the slot states, or None if the session was rolled back."""
        self.ctl.sendall(f"{'?' if trial else ''}{self.slots} {self.exe}\n".encode())
        started, ended = False, None
        while True:
            if self.interrupted and started:
                os.kill(self.pid, signal.SIGKILL)
                started = False
            ready, _, _ = select.select([self.ctl, self.out_r, self.err_r] + ([] if self.interrupted else [self.wake_r]), [], [])
            if self.out_r in ready or self.err_r in ready: self._drain(on_output)
            if self.ctl not in ready: continue
            data = self.ctl.recv(1 << 20)
            if not data:                          # no snapshot to return to (the session had threads)
                self._drain(on_output)
                res.status = "interrupted" if self.interrupted else "crash"
                res.error = dict(name="Interrupted" if self.interrupted else "Crash", message="the session had running threads, so no snapshot existed: all state was lost")
                self.reset()
                return None
            self.buf += data
            for ev, a, b in self._frames():
                if ev == "start":
                    pid, snap = a.split()
                    self.pid, started, trial = int(pid), True, trial and snap == b"1"
                elif ev == "display":
                    self._drain(on_output)
                    try: on_display(a.decode(), b)
                    finally:
                        if self.interrupted and started: os.kill(self.pid, signal.SIGKILL); started = False       # not one more step
                        else: self.ctl.sendall(b"k")
                elif ev == "error":
                    res.status, res.error = "runtime_error", dict(name=a.decode(errors="replace"), message=b.decode(errors="replace"))
                elif ev == "crash":
                    self._drain(on_output)
                    if ended is not None: return ended         # the process of a trial is gone
                    sig = int(a)
                    res.rolled_back = True
                    if self.interrupted: res.status, res.error = "interrupted", dict(name="Interrupted", message="the cell was stopped; the session is as it was before it")
                    else:
                        what = signal.Signals(sig).name if sig > 0 else f"exit {-sig}"
                        hint = ""
                        if what == "SIGABRT" and self.stale_classes:
                            hint = f". If it used or deleted an old object of a changed class ({', '.join(dict.fromkeys(self.stale_classes))}), run the cell that defines the variable holding it again"
                        elif self.stable and self.kept_code:
                            hint = ". If it called a kept std::function, pointer or shared_ptr, the code behind it may have been redefined since"
                        res.status, res.error = "crash", dict(name=what, message="the cell crashed; the session is as it was before it" + hint)
                    return None
                elif ev == "done":
                    self._drain(on_output)
                    code, load, run, _ = a.split()
                    res.timing_ms.update(load=float(load), run=float(run))
                    if int(code) and res.status == "ok": res.status, res.error = "runtime_error", dict(name="Exit", message=f"the cell exited with code {int(code)}")
                    if not trial: return b.decode()
                    started, ended = False, b.decode()

    # ---- for front ends
    def names(self) -> list[str]:
        return sorted({n for e in self.entries for n in e.item.var.get("names", [e.item.name]) if n})

    def members(self, code: str, pos: int) -> tuple[int, list[str]] | None:
        """Completions after `expr.` or `expr->` at the cursor: where the name starts, and the members FTLC accepts there.
        None if the cursor is not after one; an empty list if FTLC cannot tell. Runs nothing and changes nothing."""
        found = None if languages.MAGIC.match(code) else receiver(code, pos)
        if not found: return None
        before, expr, dot, at = found
        head, tail = place(code, before)
        words = set(STD) | idents(code[:at] + "\n" + code[pos:])
        for e in self.entries: words |= e.item.ids
        includes = "\n".join(e.item.text for e in self.entries if e.item.kind == "pre") + "\n" + "\n".join(re.findall(r"^[ \t]*#[ \t]*include.*", code, re.M))
        path = self.dir / "complete.cpp"

        def ftlc(src, *args):
            path.write_text(src)
            return subprocess.run([self.ftlc, *self.flags, *args, *self._search(), str(path)], capture_output=True, text=True, errors="replace", timeout=2)
        seq, slots = self.seq, self.slots
        try:
            if re.search(r'#\s*include\s*(?:"|<[^>]*[./])', includes): words |= idents(ftlc(includes, "-E", "-P").stdout)
            # A macro would be replaced before FTLC sees the question.
            skip = NOT_MEMBERS | set(re.findall(r"#[ \t]*define[ \t]+(\w+)", "\n".join([code, *(e.item.text for e in self.entries if e.item.kind == "pre")])))
            names = sorted(w for w in words if w.startswith(code[at:pos]) and w not in skip and not w.startswith("__"))
            # The last question must be refused. If it is not, FTLC stopped early or the type is not known yet (T in a template).
            asked = [*names, "jup_no_such_member"]
            first = head.count("\n") + 2
            cell = "completion"
            # A reference of its own: after an error, FTLC says nothing more about names it could not look up.
            body = self._read(head + f"{{ auto&& jup_r = {expr};\n" + "\n".join(f"jup_r{dot}{n}();" for n in asked) + "\n}" + tail, cell, cell)
            old = self._others(body, cell)
            before, steps = self._place(self._order(self._visible(old, body)), body)
            src, _ = self._program(before, steps, {id(e) for e in body})
            out = ftlc(src, "-fsyntax-only", "-w", "-ferror-limit=0", "--diagnostics-format=json").stderr
        except (Incomplete, subprocess.TimeoutExpired): return at, []
        finally: self.seq, self.slots = seq, slots
        refused, own = set(), ""
        for line in out.splitlines():
            try: d = json.loads(line)
            except ValueError: continue
            if not isinstance(d, dict) or d.get("file") != cell or not 0 <= d.get("line", 0) - first < len(asked): continue
            n = asked[d["line"] - first]
            if re.match(rf"no member (function )?named '{n}' in |'{n}' is a (private|protected) member ", d["message"]): refused.add(n)
            if n == asked[-1] and (m := re.search(r" in '([\w:]+)", d["message"])): own = m.group(1).split("::")[-1]    # the constructor
        return at, [n for n in names if n not in refused and n != own] if asked[-1] in refused else []

    def inspect_state(self) -> dict[str, str]:
        """Every live variable's value, as ftl::debug prints it."""
        out: dict[str, str] = {}
        names = [n for e in self.entries if e.item.kind in ("var", "bind") for n in e.item.var.get("names", [e.item.name])]
        while names:
            code = "\n".join(f'jup::display("{n}", ftl::debug_string({n}));' for n in names)
            r = self.execute(code, on_display=lambda m, d: out.__setitem__(m, d.decode(errors="replace")), keep=False)
            self.count -= 1
            stale = re.match(r"'(\w+)' was created", r.error["message"]) if r.error else None
            if not stale: break
            out[stale.group(1)] = "<stale: its type was redefined>"
            names.remove(stale.group(1))
        return out

    def _variables(self) -> set: return {n for e in self.entries if e.item.kind in ("var", "bind") for n in e.item.var.get("names", [e.item.name])}

    def is_complete(self, code: str) -> str:
        if languages.MAGIC.match(code): return "complete"
        code = libraries.take(code)[0]
        try: split(code, (), self._variables())
        except Incomplete: return "incomplete"
        return "complete"


def apply_fixits(code: str, edits: list[dict]) -> str:
    lines = [l.encode() for l in code.split("\n")]
    done = set()
    for f in sorted(edits, key=lambda f: (f["line"], f["col"]), reverse=True):
        k = (f["line"], f["col"])
        if k in done or not 0 < f["line"] <= len(lines): continue
        done.add(k)
        l, c = lines[f["line"] - 1], f["col"] - 1
        lines[f["line"] - 1] = l[:c] + f["text"].encode() + l[c + f["len"]:]
    return "\n".join(l.decode(errors="replace") for l in lines)
