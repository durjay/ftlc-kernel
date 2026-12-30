"""Cells in Python, for worker.py: a namespace of their own that lasts, the value of the last expression, plots and data frames."""
from __future__ import annotations
import ast, asyncio, builtins, dataclasses, datetime, inspect, io, json, math, pathlib, reprlib, sys, types, warnings
from . import frame
from .worker import Failed, Pictures, real_keys

KINDS = ("_repr_html_", "text/html"), ("_repr_svg_", "image/svg+xml"), ("_repr_markdown_", "text/markdown"), ("_repr_latex_", "text/latex")


class Row(dict):
    """A C++ struct: row["x"] or row.x."""
    __slots__ = ()

    def __getattr__(self, name):
        try: return self[name]
        except KeyError: raise AttributeError(f"no field '{name}'; there are {', '.join(map(str, self))}") from None


class Stream(io.TextIOBase):
    """sys.stdout of the cell. Whole lines go out at once, so they are not lost in a crash."""
    encoding = "utf-8"

    def __init__(self, name, cell): self.name, self.cell, self.waiting = name, cell, ""
    def writable(self): return True

    def write(self, s):
        if not isinstance(s, str): raise TypeError(f"write() argument must be str, not {type(s).__name__}")
        self.waiting += s
        if "\n" in s or len(self.waiting) > 8192: self.flush()
        return len(s)

    def flush(self):
        s, self.waiting = self.waiting, ""
        if s: self.cell.send("out", self.name, s)


def data(v, depth=0):
    """A value made of the types that can become C++ (languages.infer)."""
    if depth > 100: raise Failed("ValueError", "the value contains itself or is nested too deeply")
    go = lambda x: data(x, depth + 1)
    if v is None or type(v) in (bool, int, float, str, bytes): return v
    if hasattr(v, "to_dict") and hasattr(v, "columns"):                       # a data frame; its missing values are nan or NA
        return [{str(k): None if missing(x) else go(x) for k, x in r.items()} for r in v.to_dict("records")]
    if hasattr(v, "tolist"): return go(v.tolist())                            # numpy arrays and numbers, series
    if dataclasses.is_dataclass(v) and not isinstance(v, type): return {f.name: go(getattr(v, f.name)) for f in dataclasses.fields(v)}
    if hasattr(v, "_asdict"): return {k: go(x) for k, x in v._asdict().items()}
    if isinstance(v, dict): return {str(k): go(x) for k, x in v.items()}
    if isinstance(v, (list, tuple, set, frozenset, range, types.GeneratorType)) or type(v).__name__ in ("dict_keys", "dict_values", "deque", "map", "filter", "zip"): return [go(x) for x in v]
    for kind in (int, float, str):
        if isinstance(v, kind): return kind(v)
    if isinstance(v, (datetime.date, datetime.time, pathlib.PurePath)): return str(v)
    raise Failed("NoCppType", f"a {type(v).__name__} has no C++ type; convert it to numbers, text, lists or dicts")


def missing(x):
    try: return x is None or bool(x != x)
    except (TypeError, ValueError): return type(x).__name__ == "NAType"


class Trace:
    """For replay.py: which line changed which variables to what."""
    def __init__(self, name, own, send, most):
        self.name, self.own, self.send, self.most = name, own, send, most
        self.steps, self.count, self.short = [], 0, reprlib.Repr()
        self.short.maxlist = self.short.maxtuple = self.short.maxdict = self.short.maxset = self.short.maxdeque = self.short.maxarray = 8
        self.short.maxstring = self.short.maxother = 120

    def say(self, v):
        if type(v) is bool: return str(v)
        if isinstance(v, int): return int(v) if abs(v) < 1 << 63 else str(v)
        if isinstance(v, float): return float(v)
        try: s = v if isinstance(v, str) else self.short.repr(v)
        except Exception: s = f"<{type(v).__name__}>"
        s = s if len(s) <= 160 else s[:157] + "..."
        try: return f"{s} ({len(v)} values)" if not isinstance(v, str) and len(v) > 8 else s
        except Exception: return s

    def flush(self):
        if self.steps: self.send("trace", self.steps)
        self.steps = []

    def __call__(self, frame, event, arg):
        code = frame.f_code
        if code.co_filename != self.name: return None
        top = frame.f_globals is frame.f_locals
        seen, last = {}, code.co_firstlineno
        if top: seen = {n: self.say(v) for n, v in frame.f_globals.items() if n in self.own}

        def look(frame, event, arg):
            nonlocal last
            if event in ("line", "return"):
                here, names, values = frame.f_locals, [], []
                for n in (self.own if top else [*code.co_varnames, *code.co_cellvars, *code.co_freevars]):
                    if n not in here or n[0] == "." or isinstance(v := here[n], (types.ModuleType, types.FunctionType, type)): continue
                    s = self.say(v)
                    if n not in seen or type(seen[n]) is not type(s) or seen[n] != s and (s == s or seen[n] == seen[n]): seen[n] = s; names.append(n); values.append(s)
                if names:
                    self.steps.append((last, names, values))
                    self.count += 1
                    if len(self.steps) >= 500: self.flush()
                    if self.count > self.most: self.flush(); raise Failed("TooManySteps", "")
                last = frame.f_lineno
            return look
        return look


class Py(Pictures):
    def __init__(self, send):
        self.send = send
        self.module = types.ModuleType("__main__")
        self.vars = self.module.__dict__
        sys.modules["__main__"] = self.module                                 # so that pickle and dataclasses find what cells define
        sys.argv = [""]
        extra = dict(plot=self._plot, bars=lambda a, b=None: self._then(self.bars, a if b is not None else None, b if b is not None else a), display=self.display, input=self._input,
                     surface=self._surface, animate=self._animate, hue=frame.hue)
        self.vars["__builtins__"] = {**vars(builtins), **extra}               # a name of your own hides them
        self.out, self.err = Stream("stdout", self), Stream("stderr", self)
        warnings.filterwarnings("ignore", message=".*non-interactive, and thus cannot be shown")

    def _input(self, prompt=""): raise EOFError("a cell cannot ask for input; put the value in the code")

    def _then(self, draw, *a):
        self.out.flush(), self.err.flush()
        draw(*[None if x is None else list(x) for x in a])

    def _plot(self, a, b=None, c=None):
        if callable(a):
            lo, hi = 0 if b is None else b, 10 if c is None else c
            xs = [lo + (hi - lo) * i / 1000 for i in range(1001)]
            def at(x):
                try: return float(a(x))
                except (ZeroDivisionError, ValueError, OverflowError): return math.nan
            return self._then(lambda x, y: self.plot("curve", x, y), xs, map(at, xs))
        if b is None: return self._then(lambda y: self.plot("list", None, y), a)
        self._then(lambda x, y: self.plot("data", x, y), a, b)

    def _surface(self, z, *a, **options):
        self.out.flush(), self.err.flush()
        frame.surface(self.send, z, *a, **options)

    def _animate(self, seconds, draw=None, rate=30):
        """animate(4, draw), or @animate(4) before `def draw(f):`"""
        if draw is None: return lambda draw: self._animate(seconds, draw, rate)
        self.out.flush(), self.err.flush()
        frame.animate(self.send, seconds, draw, rate)

    def display(self, *values):
        """display(value, ...) or, like in the other languages, display(mime, data)."""
        self.out.flush(), self.err.flush()
        if len(values) == 2 and isinstance(values[0], str) and "/" in values[0] and isinstance(values[1], (str, bytes)):
            mime, v = values
            return self.send("display", mime, v.encode() if isinstance(v, str) else v)
        for v in values: self._show(v)

    def _show(self, v):
        if not isinstance(v, type):
            png = getattr(v, "_repr_png_", None)
            if png and (b := png()): return self.send("display", "image/png", b)
            rich = {mime: s for name, mime in KINDS if callable(f := getattr(v, name, None)) and isinstance(s := f(), str)}
            if rich: return self.send("bundle", {**rich, "text/plain": repr(v)})
        if type(v).__module__ == "matplotlib.figure" and type(v).__name__ == "Figure": return self._figure(v)
        self.send("result", repr(v))

    def _figure(self, f):
        b = io.BytesIO()
        f.savefig(b, format="png", bbox_inches="tight")
        self.send("display", "image/png", b.getvalue())

    def _figures(self):
        """matplotlib: what is still open at the end of the cell."""
        plt = sys.modules.get("matplotlib.pyplot")
        if not plt: return
        for n in plt.get_fignums(): self._figure(plt.figure(n))
        plt.close("all")

    def _fail(self, e, name):
        if isinstance(e, SyntaxError) and e.filename == name: return Failed(type(e).__name__, f"{e.msg} (line {e.lineno})")
        frames, t = [], e.__traceback__
        while t:
            if t.tb_frame.f_code.co_filename.startswith("<cell"): frames.append((t.tb_frame.f_code, t.tb_lineno))
            t = t.tb_next
        here = [n for code, n in frames if code.co_filename == name]
        where = [f"line {here[-1]}"] if here else []
        if frames and frames[-1][0].co_filename != name: where.append(f"in {frames[-1][0].co_name}() of another cell, line {frames[-1][1]}")
        elif len(here) > 1: where.append(f"called from line {here[0]}")
        text = str(e) + "".join(f"\n{n}" for n in getattr(e, "__notes__", ()))
        if isinstance(e, SystemExit): text = f"the cell called exit({text})"
        return Failed(type(e).__name__, (text or type(e).__name__) + (f" ({', '.join(where)})" if where else ""))

    def run(self, code, tables, values, wanted, q):
        self.count = getattr(self, "count", 0) + 1
        name, g = f"<cell {self.count}>", self.vars
        given = {n: json.loads(t, object_hook=lambda d: v if "\x01map" in d and (v := real_keys(d)) is not d else Row(d)) for n, t in values.items() if n not in g}
        g.update(given)
        before, last, trace = dict(g), None, None
        sys.stdout, sys.stderr = self.out, self.err
        try:
            tree = ast.parse(code, name)
            own = dict.fromkeys(n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id not in vars(builtins))
            trace = Trace(name, own, self.send, q["trace"]) if q.get("trace") else None
            tail = ast.Expression(tree.body.pop().value) if tree.body and isinstance(tree.body[-1], ast.Expr) and not code.rstrip().endswith(";") else None
            for part, mode in ((tree, "exec"), (tail, "eval")):
                if not part: continue
                c = compile(part, name, mode, ast.PyCF_ALLOW_TOP_LEVEL_AWAIT, dont_inherit=True)
                if trace: sys.settrace(trace)
                try: last = eval(c, g)
                finally: sys.settrace(None)
                if c.co_flags & inspect.CO_COROUTINE: last = asyncio.run(last)
            self.out.flush(), self.err.flush()
            if last is not None and not type(last).__module__.startswith("matplotlib") and not (isinstance(last, list) and last and type(last[0]).__module__.startswith("matplotlib")):
                self._show(last)
            self._figures()
            value = data(last) if wanted else None
            return value
        except Failed: raise
        except BaseException as e: raise self._fail(e, name) from None
        finally:
            if trace: trace.flush()
            self.out.flush(), self.err.flush()
            self.names = {n for n, v in g.items() if not n.startswith("__") and before.get(n, g) is not v}
            for n, v in given.items():
                if g.get(n, g) is v: del g[n]                                 # a copy of a C++ variable; one the cell assigned is its own

    def finish(self): pass
