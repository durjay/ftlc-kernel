"""Replay: runs a cell once as a trial and writes down every step, that is every statement that changed a variable.

C++ cells get a call after each such statement (`instrument`), in the same line, so that lines keep their numbers. Python cells are traced
by the interpreter, see pycell.py. The reader decides by the shape of the code, like split.py. If FTLC does not take one of the calls, that
line goes without.
"""
from __future__ import annotations
import math, re, struct
from dataclasses import dataclass, field
from . import languages, libraries, names as short
from .split import OPEN, SPEC, Incomplete, Item, lex, split

STEPS, ROOM = 50_000, 1 << 25
ASSIGN = {"=", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<="}
WORDS = set("if else for while do switch case default return break continue goto throw try catch using typedef static_assert co_return co_yield co_await new delete "
            "sizeof decltype requires noexcept alignas operator const constexpr auto true false nullptr".split())
CONDITION = re.compile(r"\s*(.+?)\s*(?:(==|!=|<=|>=|=|<|>)\s*(.+?)\s*)?", re.S)     # as in the search field of JupyterLab, see lab.js
STREAMS = {"cout", "cerr", "cin", "clog", "std"}


@dataclass
class Site:
    """A place that records: the line, and what of it."""
    line: int
    names: list


@dataclass
class Replay:
    sites: list = field(default_factory=list)
    steps: list = field(default_factory=list)         # (site, values)
    full: bool = False
    status: str = "ok"
    error: str = ""
    result: object = None                             # of the run

    def lines(self) -> list[dict]:
        """By line and names: at which steps, and the values then. The front end draws this."""
        out: dict = {}
        for k, (site, values) in enumerate(self.steps):
            s = self.sites[site]
            row = out.setdefault((s.line, *s.names), dict(line=s.line, names=s.names, at=[], values=[[] for _ in s.names]))
            row["at"].append(k)
            for to, v in zip(row["values"], [*values, *[None] * (len(s.names) - len(values))]): to.append(v)
        return sorted(out.values(), key=lambda r: (r["line"], r["at"][0]))

    def as_dict(self) -> dict:
        def plain(v): return str(v) if isinstance(v, float) and not math.isfinite(v) or isinstance(v, int) and abs(v) > 1 << 53 else v
        return dict(steps=len(self.steps), full=self.full, status=self.status, error=self.error,
                    lines=[dict(r, values=[[plain(v) for v in vs] for vs in r["values"]]) for r in self.lines()])

    def after(self, k: int) -> dict:
        """The last value of every variable up to step k, counted from 0. Variables of one name count as one."""
        out: dict = {}
        for site, values in self.steps[:k + 1]: out.update(zip(self.sites[site].names, values))
        return out

    def find(self, what: str) -> tuple[str, list[int], list[int]]:
        """what: a variable, or a condition such as n > 1000. The variable, the steps that changed it, and those of them where it holds."""
        name, op, right = CONDITION.fullmatch(what).groups() if what.strip() else ("", None, None)
        at = [(k, v) for k, (site, values) in enumerate(self.steps) for n, v in zip(self.sites[site].names, values) if n == name]
        if not at: raise ValueError(f"no step changes {name or 'that'}. These change: " + ", ".join(dict.fromkeys(n for site, _ in self.steps for n in self.sites[site].names)))
        number = None
        for kind in (float, int):                            # an int if it is one: a double would round large ones
            try: number = kind(right or "")
            except ValueError: pass
        if op in ("<", "<=", ">", ">=") and number is None: raise ValueError(f"{right} is not a number")
        def bare(x): return re.sub(r"""^(["'])(.*)\1$""", r"\2", str(x), flags=re.S)      # a char has quotes
        def holds(v):
            counts = number is not None and isinstance(v, (int, float))
            if op in ("=", "=="): return v == number if counts else bare(v) == bare(right)
            if op == "!=": return v != number if counts else bare(v) != bare(right)
            return op is None or counts and {"<": v < number, "<=": v <= number, ">": v > number, ">=": v >= number}[op]
        return name, [k for k, _ in at], [k for k, v in at if holds(v)]

    def text(self, code: str, most: int = 40, find: str = "", first: int | None = None, last: int | None = None) -> str:
        """For an agent: what each line did, then the steps in order. Or only the steps that `find` names, from `first` to `last`; these count
        from 1, or with a minus from the end."""
        def say(v): return f"{v:.6g}" if isinstance(v, float) else str(v)
        def listed(which):
            half = most // 2 if len(which) > most else len(which)
            for i, k in enumerate(which):
                if half <= i < len(which) - half: continue
                if i and i == len(which) - half: yield f"  ... {i - half} {'more' if find else 'steps'} ..."
                site, values = self.steps[k]
                yield f"  {k + 1}. line {self.sites[site].line}: " + ", ".join(f"{a} = {say(v)}" for a, v in zip(self.sites[site].names, values))
        source, out = code.split("\n"), [f"{len(self.steps)} steps" + (" (stopped there: the limit)" if self.full else "") + (f"; then {self.error}" if self.error else "")]
        n = len(self.steps)
        if find or first is not None or last is not None:
            def place(x, other): return other if x is None else max(0, n + x if x < 0 else x - 1)
            a, b = place(first, 0), place(last, n - 1)
            if a > b or a >= n: raise ValueError(f"there are no steps from {first if first is not None else 1} to {last if last is not None else n}: the run has {n}")
            which = range(a, min(b + 1, n))
            if find:
                name, changes, hits = self.find(find)
                inside, which = [k for k in changes if k in which], [k for k in hits if k in which]
                where = "" if first is None and last is None else f" in steps {a + 1} to {min(b + 1, n)}"
                out.append(f"{name} changes {len(inside)}x{where}" + ("" if find.strip() == name else f"; {find.strip()} holds after {len(which) or 'none'} of these changes"))
            out += listed(which)
            if which: out.append(f"after step {which[-1] + 1}: " + ", ".join(f"{k} = {say(v)}" for k, v in self.after(which[-1]).items()))
            return "\n".join(out)
        for r in self.lines():
            for n, vs in zip(r["names"], r["values"]):
                numbers = [v for v in vs if isinstance(v, (int, float)) and v == v]
                span = f", from {say(min(numbers))} to {say(max(numbers))}" if len(numbers) > 2 else ""
                out.append(f"line {r['line']}: {n} {len(vs)}x{span}, last {say(vs[-1])}    | {source[r['line'] - 1].strip()[:80] if r['line'] <= len(source) else ''}")
        return "\n".join([*out, *listed(range(len(self.steps)))])


class Reader:
    def __init__(self, code: str, skip: set, shown: set = frozenset()):
        self.code, self.skip, self.shown = code, skip, shown
        self.t, self.edits, self.sites, self.keys = lex(code), [], [], []
        self.pair, stack = {}, []
        for i, x in enumerate(self.t):
            if x.kind != "op": continue
            if x.s in OPEN: stack.append(i)
            elif x.s in (")", "]", "}") and stack:
                a = stack.pop()
                self.pair[a], self.pair[i] = i, a
        if stack: raise Incomplete(self.t[stack[-1]].s)

    def s(self, i): return self.t[i].s if 0 <= i < len(self.t) else ""
    def kind(self, i): return self.t[i].kind if 0 <= i < len(self.t) else ""
    def line(self, i): return self.code.count("\n", 0, self.t[i].at) + 1
    def name(self, i): return self.kind(i) == "id" and self.s(i) not in WORDS and self.s(i) not in SPEC

    def calls(self, at: int, names: list) -> str:
        """at: the token that says which line it is."""
        names = list(dict.fromkeys(names))[:6]
        # `v[0] = 9` also changes v. Where v is shown at all, it must not keep its old value.
        whole = [m.group(1) for m in (re.match(r"(\w+)\s*[.\[]", n) for n in names) if m]
        names += [w for w in dict.fromkeys(whole) if w in self.shown and w not in names]
        names = [n for n in names if (self.t[at].at, n) not in self.skip]
        if not names or len(self.sites) >= 60_000: return ""
        line = self.line(at)
        self.keys.append([(self.t[at].at, n) for n in names])
        self.sites.append(Site(line, names))
        return "".join(f" jup_rec({len(self.sites) - 1}, {k}, {n});" for k, n in enumerate(names))

    def edit(self, at: int, text: str):
        if text: self.edits.append((at, len(self.edits), text))

    # ---- statements. Each takes the place of its first token and returns the one after its last
    def block(self, i: int, end: int):
        while i < end: i = max(self.statement(i, end), i + 1)

    def body(self, i: int, end: int, before: str = "") -> int:
        """A statement under if, for and the like: it gets braces."""
        if self.s(i) == "{":
            self.edit(self.t[i].end, before)
            self.block(i + 1, self.pair[i])
            return self.pair[i] + 1
        if i >= end: return i
        self.edit(self.t[i].at, "{" + before + " ")
        k = self.statement(i, end)
        self.edit(self.t[k - 1].end, " }")
        return k

    def statement(self, i: int, end: int) -> int:
        w = self.s(i)
        if w == "{": return self.body(i, end)
        if w == "#" and self.s(i + 1) in ("if", "ifdef", "ifndef"):                 # stays as it is: which part counts is not known here
            depth = 0
            for k in range(i, end):
                if self.s(k) == "#": depth += (self.s(k + 1) in ("if", "ifdef", "ifndef")) - (self.s(k + 1) == "endif")
                if not depth: return self.statement(k, end)
            return end
        if w == "#": return next((k for k in range(i, end) if self.t[k].at > self._line_end(self.t[i].at)), end)
        if w in ("if", "while", "switch", "for"):
            k = next((k for k in range(i, end) if self.s(k) == "("), None)
            if k is None: return end
            close = self.pair[k]
            self.inside(k + 1, close)
            before = self.calls(i, self.loop(k + 1, close) if w == "for" else [] if w == "switch" else self.changed(k + 1, close))
            if w == "switch": self.block(close + 2, self.pair.get(close + 1, close + 1)); return self.pair.get(close + 1, close) + 1
            n = self.body(close + 1, end, before)
            return self.body(n + 1, end) if w == "if" and self.s(n) == "else" else n
        if w == "do":
            n = self.body(i + 1, end)
            return self.until(n, end)
        if w == "try":
            n = self.body(i + 1, end)
            while self.s(n) == "catch": n = self.body(self.pair[n + 1] + 1, end)
            return n
        if w in ("case", "default") or self.name(i) and self.s(i + 1) == ":":
            return next((k + 1 for k in range(i, end) if self.s(k) == ":"), end)
        if w in ("return", "throw", "break", "continue", "goto", "using", "typedef", "static_assert", "co_return", "co_yield", "co_await", "delete"):
            n = self.until(i, end)
            self.inside(i, n)
            return n
        if w in ("struct", "class", "union", "enum", "namespace", "template", "extern", "inline", "static", "export", "concept", "constexpr", "consteval"): return self.declaration(i, end)
        return self.declaration(i, end)

    def _line_end(self, at: int) -> int:
        while (n := self.code.find("\n", at)) > 0 and self.code[n - 1] == "\\": at = n + 1
        return n if n >= 0 else len(self.code)

    def until(self, i: int, end: int) -> int:
        while i < end and self.s(i) != ";": i = self.pair[i] + 1 if self.s(i) in OPEN else i + 1
        return min(i + 1, end)

    def declaration(self, i: int, end: int) -> int:
        """A declaration, a function, or an expression."""
        k, fixed, aggregate = i, False, False
        while k < end:
            w = self.s(k)
            if w == ";": break
            if w in ("constexpr", "consteval"): fixed = True
            if w == "{":
                close = self.pair[k]
                what = self.opens(k)
                if what == "function":
                    if not fixed: self.function(k)
                    return close + 1
                heads = {self.s(j) for j in range(i, k)}
                if what != "lambda" and heads & {"namespace", "extern"} and "=" not in heads: self.members(k + 1, close); return close + 1
                if what != "lambda" and heads & {"struct", "class", "union"} and not heads & {"=", "("}: self.members(k + 1, close); aggregate = True
                elif what == "lambda" and not fixed: self.function(k)
                elif what != "lambda": self.inside(k + 1, close)
                k = close + 1
                continue
            if w in OPEN: self.inside(k + 1, self.pair[k]); k = self.pair[k] + 1; continue
            k += 1
        if k >= end or fixed and "=" not in {self.s(j) for j in range(i, k)}: return k + 1
        self.edit(self.t[k].end, "" if aggregate and self.s(k - 1) == "}" or self.s(i) in ("template", "concept", "friend", "extern") else self.calls(i, self.changed(i, k) if (new := self.declared(i, k)) is None else new))
        return k + 1

    def members(self, i: int, end: int):
        while i < end:
            if self.s(i) == "{":
                if self.opens(i) == "function" and not {"constexpr", "consteval"} & {self.s(j) for j in range(self.start(i), i)}: self.function(i)
                i = self.pair[i]
            i += 1

    def start(self, i: int) -> int:
        while i > 0 and self.s(i - 1) not in (";", "{", "}"): i = self.pair[i - 1] if self.s(i - 1) in (")", "]") and i - 1 in self.pair else i - 1
        return i

    def inside(self, i: int, end: int):
        """Lambdas in an expression."""
        while i < end:
            if self.s(i) == "{" and self.opens(i) == "lambda": self.function(i); i = self.pair[i]
            i += 1

    def head(self, i: int) -> int:
        """The token before a `{` that is not part of `const noexcept -> type`."""
        k = i - 1
        back = k
        while back > max(k - 40, 0):
            if self.s(back) == "->": k = back - 1; break
            if self.s(back) in (")", "]") and back in self.pair: back = self.pair[back] - 1; continue
            if self.s(back) in (";", "{", "}", "="): break
            back -= 1
        while self.s(k) in ("const", "noexcept", "mutable", "override", "final", "constexpr", "&", "&&", "static"): k -= 1
        if self.s(k) == ")" and self.s(self.pair.get(k, 0) - 1) == "noexcept": k = self.head(self.pair[k] - 1 + 1)
        return k

    def opens(self, i: int) -> str:
        """What a `{` starts: the body of a function or lambda, or something else."""
        k = self.head(i)
        if self.s(k) == ")" and k in self.pair:
            b = self.pair[k] - 1
            if self.s(b) == "]" and not self.operand(self.pair[b] - 1): return "lambda"
            if self.s(b) == ">":                                            # [](template <class T>)
                while b >= 0 and self.s(b) != "<": b -= 1
                if self.s(b - 1) == "]": return "lambda"
            return "function" if self.kind(b) == "id" and self.s(b) not in WORDS or self.s(b - 1) == "operator" or self.s(b - 2) == "operator" or self.s(b) == ")" and self.s(self.pair[b] - 1) == "operator" else ""
        return "lambda" if self.s(k) == "]" and k in self.pair and not self.operand(self.pair[k] - 1) else ""

    def operand(self, i: int) -> bool: return i >= 0 and (self.kind(i) in ("id", "num", "str", "lit") and self.s(i) not in WORDS or self.s(i) in (")", "]"))

    def function(self, i: int):
        k, names = self.head(i), []
        if self.s(k) == ")":
            part = [self.pair[k]]
            for j in self.flat(self.pair[k] + 1, k):
                if self.s(j) == ",": names.append(part); part = [j]
                else: part.append(j)
            names = [n for p in [*names, part] if (n := self.parameter(p[1:]))]
        self.edit(self.t[i].end, self.calls(self.pair[k] if self.s(k) == ")" else i, names))
        self.block(i + 1, self.pair[i])

    def flat(self, i: int, end: int):
        """The tokens outside of inner brackets, also of <>."""
        angle = 0
        while i < end:
            if self.s(i) in OPEN and i in self.pair: i = self.pair[i] + 1; continue
            if self.s(i) == "<": angle += 1
            elif self.s(i) == ">": angle -= 1
            elif not angle: yield i
            if self.s(i) == ">" and not angle: yield i
            i += 1

    def parameter(self, p: list) -> str:
        eq = next((k for k, j in enumerate(p) if self.s(j) == "="), len(p))
        p = p[:eq]
        if len(p) < 2 or not self.name(p[-1]): return ""
        b = self.s(p[-2])
        return self.s(p[-1]) if b in ("&", "*", ">", "&&", "auto") or self.kind(p[-2]) == "id" and b not in ("const", "volatile", "struct", "class", "typename", "unsigned", "signed") or b in ("unsigned", "signed") and self.s(p[-1]) not in ("int", "char", "long", "short") else ""

    def declared(self, i: int, end: int) -> list | None:
        """Names that a declaration gives a value, or None if it is an expression."""
        text = self.code[self.t[i].at:self.t[end].end]
        try: items = split(text)
        except (Incomplete, IndexError, KeyError): return None
        if not items or any(x.kind not in ("var", "bind") for x in items): return None
        return [n for x in items for n in x.var.get("names", [x.name]) if not re.match(r"\s*\[.*\{", str(x.var.get("init") or ""), re.S) and (x.kind == "bind" or x.var.get("init") or not self._bare(x))]

    @staticmethod
    def _bare(x: Item) -> bool:
        """A number without a value, which must not be read; or a pointer."""
        t = set(x.var.get("type", "").replace("const", "").split())
        return bool(x.var.get("ptr") or x.var.get("dims") or t <= set("unsigned signed int long short char bool float double size_t std :: static int64_t int32_t uint8_t uint32_t uint64_t".split()) or not t)

    def loop(self, i: int, end: int) -> list:
        semi = next((k for k in range(i, end) if self.s(k) == ";"), None)
        if semi is not None: return (self.changed(i, semi) if (new := self.declared(i, semi)) is None else new) or self.changed(semi, end)
        colon = next((k for k in self.flat(i, end) if self.s(k) == ":"), None)
        if colon is None: return []
        if self.s(colon - 1) == "]": return [self.s(k) for k in range(self.pair[colon - 1] + 1, colon - 1) if self.name(k)]
        return [self.s(colon - 1)] if self.name(colon - 1) else []

    # ---- what an expression changes
    def before(self, e: int) -> tuple[int, int] | None:
        """The `a.b[i]` that ends at token e."""
        k = e
        while True:
            while self.s(k) == "]" and k in self.pair: k = self.pair[k] - 1
            if not (self.name(k) or self.s(k) == "this"): return None
            if self.s(k - 1) in (".", "->", "::"):
                if self.s(k - 1) == "." and not self.operand(k - 2) and self.s(k - 2) != "this": return None         # {.x = 1}
                k -= 2
                continue
            break
        if self.s(k - 1) == "*" and not self.operand(k - 2): k -= 1
        return k, e

    def after(self, i: int) -> tuple[int, int] | None:
        k = i + (self.s(i) == "*")
        if not (self.name(k) or self.s(k) == "this"): return None
        while True:
            if self.s(k + 1) in (".", "->", "::") and self.name(k + 2): k += 2
            elif self.s(k + 1) == "[": k = self.pair[k + 1]
            else: return i, k

    def changed(self, i: int, end: int) -> list:
        out, k = [], i
        inner = []                                                           # bodies and captures of lambdas
        for j in range(i, end):
            if self.s(j) == "{" and self.opens(j) == "lambda":
                h = self.head(j)
                b = self.pair[h] - 1 if self.s(h) == ")" else h
                inner.append((self.pair.get(b, b), self.pair[j]))
        def add(place):
            if not place: return
            a, b = place
            text = " ".join(self.code[self.t[a].at:self.t[b].end].split())
            if any(self.s(j) in ("(", "++", "--", "=") for j in range(a, b + 1)): a = next(j for j in range(a, b + 1) if self.name(j)); text = self.s(a)
            if text.removeprefix("std::") not in STREAMS: out.append(text)
        starts = [i, *(j + 1 for j in self.flat(i, end) if self.s(j) == ",")]
        for a in starts:                                                     # v.push_back(x), a.b[i].insert(x)
            _, b = self.after(a) or (a, a)
            if self.s(b + 1) == "(" and self.s(b - 1) == "." and b - 2 >= a and self.s(a) != "*": add((a, b - 2))
        while k < end:
            if skip := next((b for a, b in inner if a <= k <= b), None): k = skip + 1; continue
            w = self.s(k)
            if w in ASSIGN: add(self.before(k - 1))
            elif w == ">=" and self.s(k - 1) == ">" and self.t[k - 1].end == self.t[k].at: add(self.before(k - 2))
            elif w in ("++", "--"): add(self.before(k - 1) if self.operand(k - 1) else self.after(k + 1))
            elif w == "swap" and self.s(k + 1) == "(": out += [self.s(j) for j in range(k + 2, self.pair[k + 1]) if self.name(j) and self.s(j + 1) in (",", ")", "[") and self.s(j - 1) in (",", "(")]
            k += 1
        text = self.code[self.t[i].at:self.t[end].end if end < len(self.t) else None]
        if not out and (n := short.written(text, {self.s(j) for j in range(i, end) if self.name(j) and self.s(j + 1) == "."})): out.append(n)
        return out


def instrument(code: str, skip: set = frozenset(), first: str = "") -> tuple[str, list[Site], list]:
    shown: set = set()
    for _ in range(2):                           # first to learn which variables it will show
        r = Reader(code, skip, shown)
        i = 0
        while r.s(i) == "#": i = r.statement(i, len(r.t))
        if i < len(r.t): r.edit(r.t[i].at, first)
        r.block(i, len(r.t))
        shown = {n for x in r.sites for n in x.names}
    out, at = "", 0
    for pos, _, text in sorted(r.edits): out, at = out + code[at:pos] + text, pos
    return out + code[at:], r.sites, r.keys


def read(data: bytes, sites: list) -> tuple[list, bool]:
    used, steps, full = struct.unpack_from("=QQQ", data)
    at, end, out = 24, min(24 + used, len(data)), []
    while at + 8 <= end and data[at]:
        kind, site, n, part = chr(data[at]), *struct.unpack_from("=HHB", data, at + 2)
        raw = data[at + 8:at + 8 + n]
        v = struct.unpack("=d", raw)[0] if kind == "d" else struct.unpack("=q", raw)[0] if kind == "i" else raw.decode(errors="replace")
        if not part: out.append((site, [v]))
        elif out and out[-1][0] == site: out[-1][1].append(v)
        at += 8 + (n + 7) // 8 * 8
    return out[:STEPS], bool(full)


def record(s, code: str, cell_id: str = "", inputs: dict | None = None) -> Replay:
    """Runs the cell as a trial. ValueError if there is nothing to replay."""
    code = libraries.take(code)[0]
    quiet = dict(on_output=lambda n, t: None, on_display=lambda m, d: None, on_rich=lambda x: None)
    if m := languages.MAGIC.match(code):
        if languages.NAMES.get(m.group(1)) != "py": raise ValueError("only C++ and Python cells can be replayed")
        got: list = []
        r = s.execute(code, trial=True, inputs=inputs, trace=got, cell_id=cell_id, **quiet)
        out = Replay(status=r.status, result=r)
        known: dict = {}
        first = m.group().count("\n")
        for line, names, values in got[:STEPS]:
            line += first
            key = (line, tuple(names))
            if key not in known: known[key] = len(out.sites); out.sites.append(Site(line, list(names)))
            out.steps.append((known[key], values))
        out.full = bool(r.error) and r.error["name"] == "TooManySteps"
    else:
        path, skip, quick = s.dir / "replay.bin", set(), s.quick
        s.quick = True
        try:
            while True:
                try: made, sites, keys = instrument(code, skip, f'__jrec::open("{path}", {ROOM}ul, {STEPS}ul); ')
                except Incomplete as x: raise ValueError(f"the cell ends inside a {x}")
                with open(path, "wb") as f: f.truncate(ROOM)
                r = s.execute(made, trial=True, inputs=inputs, cell_id=cell_id, **quiet)
                bad, lines = set(), made.split("\n")
                for d in r.diagnostics if r.status == "compile_error" else ():
                    if d["severity"] != "error" or d.get("file") != r.cell or not 0 < d["line"] <= len(lines): continue
                    at = lines[d["line"] - 1].encode()[:d["col"] + 40].decode(errors="replace")
                    if m := re.findall(r"jup_rec\((\d+), (\d+),", at): bad.add(keys[int(m[-1][0])][int(m[-1][1])])
                if not bad - skip or len(skip) > 40: break
                skip |= bad
            if r.status == "compile_error":                                  # the cell itself is wrong: its own errors say more
                r = s.execute(code, trial=True, inputs=inputs, cell_id=cell_id, **quiet)
                raise ValueError(r.error["message"] if r.error else "FTLC does not compile this cell with the calls that record its steps")
        finally: s.quick = quick
        out = Replay(sites, status=r.status, result=r)
        with open(path, "rb") as f:
            head = f.read(24)
            f.seek(0)
            out.steps, out.full = read(f.read(24 + min(struct.unpack_from("=Q", head)[0], ROOM)), sites)
    if out.status != "ok" and not out.full and r.error: out.error = f"{r.error['name']}: {r.error['message']}"
    if out.full: out.status = "ok"
    if not out.steps and not out.error: raise ValueError("no statement of this cell changes a variable")
    return out
