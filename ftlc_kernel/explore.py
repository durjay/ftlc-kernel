"""Many trial runs of one cell: `sweep` tries a range of values for a number in it, `seek` finds the value that gives a wanted result.

An input is a number written in the cell, or a slider(). Every run is a program of its own, compiled and run like any other trial, so
the session stays as it is.
"""
from __future__ import annotations
import math, re, threading, time
from dataclasses import dataclass, field
from . import plot

NUMBER = r"(?:\d[\d']*\.?\d*|\.\d+)(?:[eE][+-]?\d+)?"
SHOWN = re.compile(r"-?\d[\d,]*\.?\d*(?:[eE][+-]?\d+)?|-?\.\d+")
SLOW = 1.0                                     # seconds for one run
RUNS = 33


@dataclass
class Literal:
    """A number in the text of the cell."""
    name: str
    at: int
    end: int
    text: str

    def __post_init__(self):
        m = re.fullmatch(rf"(-?\s*{NUMBER})(\w*)", self.text)
        if not m or re.match(r"0\d|0[xXbB]", self.text.lstrip("- ")): raise ValueError(f"'{self.text}' is not a number that can be changed")
        plain, self.suffix = m.group(1).replace("'", "").replace(" ", ""), m.group(2)
        self.value, self.whole = float(plain), not re.search(r"[.eE]", plain)
        self.places = len(plain.partition(".")[2]) if not re.search("[eE]", plain) else 0
        self.scientific = bool(re.search("[eE]", plain))

    def range(self): return (0.0, 2 * self.value) if self.value > 0 else (2 * self.value, 0.0) if self.value else (-10.0, 10.0)

    def write(self, v: float, step: float) -> str:
        if self.whole: s = str(round(v))
        elif self.scientific: s = f"{v:.4g}" if re.search("[.e]", f"{v:.4g}") else f"{v:.4g}.0"
        else:
            least = max(0, math.ceil(-math.log10(step) - 1e-9)) if step > 0 else 0       # digits that tell two steps apart, or up to two more to be exact
            exact = next((d for d in range(least, least + 3) if abs(round(step, d) - step) < step * 1e-9), least + 1)
            s = f"{v:.{min(17, max(self.places, 1, exact))}f}"
        if float(s) == 0: s = s.lstrip("-")
        if re.search("u", self.suffix, re.I): s = s.lstrip("-")
        return s + self.suffix

    def put(self, code: str, text: str) -> tuple[str, dict]:
        glue = " " if text[0] == "-" and self.at and code[self.at - 1] in "-+" else ""       # never turn x-1 into x--1
        return code[:self.at] + glue + text + code[self.end:], {}


@dataclass
class Knob:
    """A slider() of the cell."""
    name: str
    lo: float
    hi: float
    value: float
    whole: bool

    def range(self): return self.lo, self.hi
    def write(self, v: float, step: float) -> str: return str(round(v)) if self.whole else f"{v:.10g}"
    def put(self, code: str, text: str) -> tuple[str, dict]: return code, {self.name: float(text)}


@dataclass
class Outcome:
    status: str
    error: str = ""
    plots: list = field(default_factory=list)
    numbers: list = field(default_factory=list)      # (label, value, text) of each stat() and of the value of the cell
    knobs: list = field(default_factory=list)


def number(text: str) -> float | None:
    m = SHOWN.search(text)
    return float(m.group().replace(",", "")) if m else None


def attempt(s, code: str, inputs: dict, cell_id: str, seconds: float = SLOW) -> Outcome:
    out, late = Outcome("ok"), threading.Event()

    def rich(x):
        if isinstance(x, plot.Plot): out.plots.append(x)
        elif isinstance(x, plot.Slider): out.knobs.append(Knob(x.label, x.data["lo"], x.data["hi"], x.data["value"], x.data["whole"]))
        elif isinstance(x, plot.Stat) and (v := number(x.value)) is not None: out.numbers.append((x.label, v, x.value))

    def display(mime, data):
        text = data.decode(errors="replace").strip()
        if mime == "text/plain;result" and re.fullmatch(SHOWN, text): out.numbers.append(("value", float(text), text))
    timer = threading.Timer(seconds, lambda: (late.set(), s.interrupt()))
    timer.start()
    try: r = s.execute(code, lambda n, t: None, display, cell_id, on_rich=rich, trial=True, inputs=inputs)
    finally: timer.cancel()
    out.status = "slow" if r.status == "interrupted" and late.is_set() else r.status
    if r.error: out.error = f"stopped after {seconds:g} s" if out.status == "slow" else f"{r.error['name']}: {r.error['message']}"
    return out


# ---- which number
def literals(code: str) -> list[Literal]:
    """The numbers that start a variable, as in `double angle = 45;`, not those of for loops."""
    def blank(m): return re.sub(r"[^\n]", " ", m.group())
    bare = re.sub(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\\n])*"', blank, code, flags=re.S)
    bare = re.sub(r"^[ \t]*%use\b.*", blank, bare, flags=re.M)
    out = []
    for m in re.finditer(rf"\b([A-Za-z_]\w*)\s*(?:=\s*|\{{\s*)(-?{NUMBER}\w*)(?=\s*(?:[;,}}\n#]|$))", bare):
        if re.search(r"\bfor\s*\([^;]*$", bare[:m.start()]): continue
        try: out.append(Literal(m.group(1), m.start(2), m.end(2), code[m.start(2):m.end(2)]))
        except ValueError: pass
    return out


def name_at(code: str, at: int) -> str:
    m = re.search(r"\b([A-Za-z_]\w*)\s*(?:=|\{)\s*$", code[:at])
    return m.group(1) if m else "value"


def find(code: str, name: str, first: Outcome):
    """An input by the name of its variable, or by the label of a slider."""
    label = re.search(rf'\b{re.escape(name)}\s*=\s*slider\s*\(\s*"((?:\\.|[^"\\])*)"', code)
    for k in first.knobs:
        if k.name == name or label and label.group(1) == k.name: return k
    for l in literals(code):
        if l.name == name: return l
    known = [k.name for k in first.knobs] + [l.name for l in literals(code)]
    raise ValueError(f"the code gives '{name}' no number to change; " + (f"it does for: {', '.join(known)}" if known else "write it as in `double angle = 45;` or with slider()"))


# ---- a range of values
@dataclass
class Sweep:
    name: str
    lo: float
    hi: float
    tried: list = field(default_factory=list)        # (text, value, Outcome)
    ms: float = 0
    planned: int = 0

    @property
    def good(self): return [t for t in self.tried if t[2].status == "ok"]

    def pictures(self) -> list:
        """One picture for each plot of the cell with a curve for each value; and one curve for each number the cell shows."""
        out, good = [], self.good
        if not good: return out
        for k in range(min(4, max(len(o.plots) for *_, o in good))):
            some = [(text, v, o.plots[k]) for text, v, o in good if len(o.plots) > k]
            out.append(plot.Family(self.name, some))
        if len(good) > 1:
            for k in range(min(4, min(len(o.numbers) for *_, o in good))):
                label = good[0][2].numbers[k][0]
                out.append(plot.against(self.name, label if label != "value" else "result", [(text, v, o.numbers[k][1]) for text, v, o in good]))
        return out

    def text(self) -> str:
        rows = [[self.name]]
        for text, _, o in self.tried:
            if len(rows[0]) == 1 and o.status == "ok":
                rows[0] += [label for label, *_ in o.numbers] + [f"{p.title or 'plot'}: {w}" for p in o.plots for w in ("lowest", "highest", "last x", "last y")]
            row = [text]
            if o.status != "ok": row.append(o.error.split("\n")[0])
            else:
                row += [t for *_, t in o.numbers]
                for p in o.plots: row += [f"{v:.5g}" for v in (min(y for _, y in p.good), max(y for _, y in p.good), *p.good[-1])] if p.good else ["-"] * 4
            rows.append(row)
        return "\n".join(" | ".join(r) for r in rows)


def sweep(s, code: str, where, lo=None, hi=None, count: int = RUNS, cell_id: str = "", seconds: float = 5, each: float = SLOW, on_step=lambda sw: None) -> Sweep:
    a, b = where.range()
    lo, hi = float(a if lo is None else lo), float(b if hi is None else hi)
    if not (math.isfinite(lo) and math.isfinite(hi)): raise ValueError("the range needs two finite ends")
    if lo > hi: lo, hi = hi, lo
    step = (hi - lo) / max(1, count - 1)
    texts = list(dict.fromkeys(where.write(lo + step * i, step) for i in range(count)))
    sw, t0, slow = Sweep(where.name, lo, hi, planned=len(texts)), time.perf_counter(), 0
    for text in texts:
        o = attempt(s, *where.put(code, text), cell_id, each)
        if o.status == "interrupted": break
        sw.tried.append((text, float(re.match(rf"-?{NUMBER}", text).group()), o))
        slow += o.status == "slow"
        sw.ms = (time.perf_counter() - t0) * 1e3
        if sw.ms > seconds * 1e3 or slow == 3: break
        on_step(sw)
    return sw


# ---- a wanted result
@dataclass
class Found:
    where: object
    text: str                    # the value to write or to set
    got: float
    reached: bool                # as close as the steps of the input allow
    runs: int


def seek(s, code: str, target: float, which: int = 0, where=None, cell_id: str = "", inputs: dict | None = None, seconds: float = 3, each: float = SLOW) -> Found:
    """The value of an input for which the number `which` of the cell comes closest to `target`."""
    t0, runs = time.perf_counter(), 0
    key = (code, cell_id, which, s.epoch, tuple(sorted((inputs or {}).items())))
    if getattr(s, "sought", (None,))[0] != key: s.sought = key, {}                     # one drag asks many times
    memo = s.sought[1]

    def value(place, text):
        nonlocal runs
        k = (place.name, getattr(place, "at", -1), text)
        if k not in memo:
            changed, set_to = place.put(code, text)
            o, runs = attempt(s, changed, {**(inputs or {}), **set_to}, cell_id, each), runs + 1
            if o.status == "interrupted": raise ValueError("stopped")
            memo[k] = o.numbers[which][1] if o.status == "ok" and which < len(o.numbers) else None
        return memo[k]
    if "first" not in memo:
        memo["first"] = attempt(s, code, inputs or {}, cell_id, each)
        runs += 1
    first = memo["first"]
    if first.status != "ok": raise ValueError(first.error)
    if which >= len(first.numbers): raise ValueError("the code shows no number to aim at; end it with an expression, or use stat()")
    now = first.numbers[which][1]
    if not where:
        places = [*first.knobs, *literals(code)]
        def matters(p):
            lo, hi = p.range()
            by = max((hi - lo) / 7, 1 if p.whole else 0)
            other = p.write(p.value + by if p.value + by <= hi else p.value - by, (hi - lo) / 1000)
            return value(p, other) not in (now, None)
        where = memo.get("where") or next((p for p in places if matters(p)), None)
        if not where: raise ValueError("no slider and no number like `double x = 1;` in the code changes this result")
        memo["where"] = where
    lo, hi = where.range()
    knob = isinstance(where, Knob)
    grid = 1.0 if where.whole else (hi - lo) / 1000 if knob else min(10.0 ** (math.floor(math.log10(hi - lo)) - 3), 10.0 ** -where.places if where.places else 1)
    base = lo if knob else 0.0
    def at(k): return where.write(base + k * grid, grid)
    def f(k):
        y = value(where, at(k))
        return None if y is None or not math.isfinite(y) else y - target
    seen = {}
    def look(k):
        if k not in seen: seen[k] = f(k)
        return seen[k]
    def spent(): return time.perf_counter() - t0 > seconds or runs > 60
    def pair():
        """Two neighbors with the target between them, the ones closest to where the input is now."""
        ks = sorted(k for k, y in seen.items() if y is not None)
        good = [(a, b) for a, b in zip(ks, ks[1:]) if seen[a] * seen[b] <= 0]
        return min(good, key=lambda p: abs((p[0] + p[1]) / 2 - k0), default=None)
    k0, a, b = round((where.value - base) / grid), math.ceil((lo - base) / grid - 1e-9), math.floor((hi - base) / grid + 1e-9)
    for k in (k0, a, b): look(k)
    if not pair():
        for i in range(1, 6): look(a + (b - a) * i // 6)
    wide = b - a
    while not pair() and not knob and not spent() and wide < (b - a) * 5000:
        wide *= 4
        for k in ([k0 + wide] if where.value > 0 else [k0 - wide] if where.value < 0 else [k0 - wide, k0 + wide]): look(k)
        if where.value and not pair(): look(-(k0 + wide) if where.value > 0 else -(k0 - wide))
    turn = 0
    while (p := pair()) and p[1] - p[0] > 1 and seen[p[0]] and seen[p[1]] and not spent():
        (a, b), turn = p, turn + 1
        ya, yb = seen[a], seen[b]
        k = (a + b) // 2 if turn % 3 == 0 else round(a - ya * (b - a) / (yb - ya))       # a line through both; now and then the middle
        k = min(b - 1, max(a + 1, k))
        if look(k) is None:
            others = [q for q in (k + 1, k - 1, (a + b) // 2) if a < q < b and q not in seen]
            if not others or look(others[0]) is None: break
        # The line lands beside the answer: its neighbor on the other side usually ends the search.
        elif seen[k] and turn > 1:
            q = k + (1 if seen[k] * yb < 0 else -1)
            if a < q < b: look(q)
    known = {k: y for k, y in seen.items() if y is not None}
    if not known: raise ValueError("no value of the input that was tried gives a result")
    best = min(known, key=lambda k: (abs(known[k]), abs(k - k0)))
    p = pair()
    text = at(best)
    if isinstance(where, Literal) and not where.whole and not where.scientific:          # 3.5, not 3.500
        kept = max(1, where.places)
        text = re.sub(rf"(\.\d{{{kept}}}\d*?)0+(?=\D|$)", r"\1", text)
    return Found(where, text, known[best] + target, bool(p and (p[1] - p[0] <= 1 or not known[best])), runs)
