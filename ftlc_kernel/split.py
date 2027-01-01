"""Split a cell into top-level C++ items.

FTLC accepts whole programs, so the kernel has to know which parts of a cell are declarations (kept as text and
compiled again with later cells), which are variables (kept as live objects) and which are statements (run once).
This is a token-level reader, not a parser: it decides by the shape C++ gives each item and leaves every real check
to the compiler.
"""
from __future__ import annotations
import re
from dataclasses import dataclass, field

TOKEN = re.compile(r'''
    (?P<ws>\s+|\\\n)
  | (?P<com>//[^\n]*|/\*.*?(?:\*/|\Z))
  | (?P<raw>(?:u8|[uUL])?R"(?P<d>[^()\\\s]{0,16})\(.*?(?:\)(?P=d)"|\Z))
  | (?P<str>(?:u8|[uUL])?"(?:\\.|[^"\\\n])*"?)
  | (?P<chr>(?:u8|[uUL])?'(?:\\.|[^'\\\n])*'?)
  | (?P<lit>[A-Za-z_]\w*`[^`]*`?)
  | (?P<num>\.?\d(?:[eEpP][+-]|'(?=\w)|[\w.])*)
  | (?P<id>[^\W\d]\w*)
  | (?P<op>::|->\*?|\+\+|--|<<=|<=>|&&|\|\||<<|[-+*/%&|^!=<>]=|\.\.\.|.)
''', re.X | re.S)

TEST = re.compile(r"(?:TYPED_|TEMPLATE_)?(?:TEST|SCENARIO)(?:_[A-Z_]+)?$")        # of doctest, Catch2 and GoogleTest
OPEN, CLOSE = {"(": ")", "[": "]", "{": "}"}, {")", "]", "}"}
BUILTIN = set("void bool char short int long float double signed unsigned wchar_t char8_t char16_t char32_t "
              "__int128 _Float16 _Bool size_t".split())
SPEC = set("static inline constexpr constinit consteval const volatile thread_local extern mutable register virtual "
           "explicit friend typename".split())
CONTROL = set("if for while do switch try return throw delete new goto break continue co_await co_return co_yield "
              "this sizeof not asm else case default true false nullptr static_cast const_cast dynamic_cast "
              "reinterpret_cast".split())
CTAD = set("vector pair tuple array optional span set map multiset multimap unordered_set unordered_map deque list "
           "forward_list function unique_lock lock_guard scoped_lock shared_lock complex mdspan queue stack "
           "priority_queue valarray basic_string basic_string_view expected".split())


@dataclass
class Tok:
    kind: str
    s: str
    at: int
    end: int


@dataclass
class Item:
    kind: str            # pre | decl | func | var | bind | stmt | expr
    text: str
    at: int              # byte-free character offset in the cell
    name: str = ""
    key: str = ""        # items with equal keys replace each other
    var: dict = field(default_factory=dict)
    ids: frozenset = frozenset()
    local: frozenset = frozenset()    # of those, names a function declares for itself: no reason to come after another item

    @property
    def needs(self): return self.ids - self.local


class Incomplete(Exception):
    pass


def lex(src: str) -> list[Tok]:
    out = []
    for m in TOKEN.finditer(src):
        k = m.lastgroup
        if m.group("raw") is not None:
            k = "str"
        if k in ("ws", "com"):
            if m.group().startswith("/*") and not m.group().endswith("*/"):
                raise Incomplete("comment")
            continue
        out.append(Tok(k, m.group(), m.start(), m.end()))
    return out


def idents(src: str) -> frozenset:
    try:
        return frozenset(t.s for t in lex(src) if t.kind == "id")
    except Incomplete:
        return frozenset()


class Splitter:
    def __init__(self, src: str, templates=(), variables=()):
        self.src, self.t, self.i, self.items = src, [], 0, []
        self.templates = set(templates)
        self.variables = set(variables)              # of earlier cells
        self.pre, self.branches = [], []
        self.t = lex(self._cut_preprocessor(src))

    # Preprocessor lines come out first (blanked in place, so offsets stay valid); #if ... #endif is one item.
    # Inside brackets they belong to the item around them: its text has them, and of an #if its first branch is read.
    def _cut_preprocessor(self, src: str) -> str:
        out, nest, start, seen, open_ = list(src), [], 0, 0, 0

        def blank(a, b):
            for k in range(a, b):
                if out[k] != "\n": out[k] = " "
        spans = [(m.start(), m.end()) for m in TOKEN.finditer(src) if m.lastgroup in ("com", "str", "raw", "d") and "\n" in m.group()]
        for m in re.finditer(r'^[ \t]*#(?:[^\n\\]|\\.|\\\n)*', src, re.M):
            if any(a < m.start() < b for a, b in spans):
                continue
            word = re.match(r'\s*#\s*(\w*)', m.group()).group(1)
            if not nest:
                for t in lex("".join(out[seen:m.start()])):
                    if t.kind == "op": open_ += (t.s in OPEN) - (t.s in CLOSE)
                seen = m.end()
            inside = open_ > 0
            if word in ("if", "ifdef", "ifndef"):
                if not nest: start = m.start()
                nest.append(None)                    # later: where its second branch starts
            elif word in ("else", "elif", "elifdef", "elifndef") and nest:
                if nest[-1] is None: nest[-1] = m.start()
            elif word == "endif" and nest:
                second = nest.pop()
                if inside and second is not None: blank(second, m.start())
                if not nest and inside:
                    for t in lex("".join(out[start:m.start()])):     # what its first branch opens stays open
                        if t.kind == "op": open_ += (t.s in OPEN) - (t.s in CLOSE)
                    seen = m.end()
                elif not nest:
                    self._region(src, start, m.end(), second)
                    blank(start, m.end())
                    seen = m.end()
            elif not nest and not inside:
                text = src[m.start():m.end()]
                d = re.match(r'\s*#\s*define\s+(\w+)', text)
                self.pre.append(Item("pre", text, m.start(), d.group(1) if d else "", "#" + (d.group(1) if d else " ".join(text.split()))))
            if inside or not nest: blank(m.start(), m.end())
        if nest:
            raise Incomplete("#if")
        return "".join(out)

    def _region(self, src, a, b, second):
        """A top-level #if ... #endif: a declaration, unless its first branch has only statements."""
        first = re.sub(r'^[ \t]*#(?:[^\n\\]|\\.|\\\n)*', "", src[a:b if second is None else second], flags=re.M)
        try: kinds = {i.kind for i in Splitter(first, self.templates).run()}
        except Incomplete: kinds = set()
        if kinds and kinds <= {"stmt", "expr"}: self.branches.append(Item("stmt", src[a:b], a, ids=idents(src[a:b])))
        else: self.pre.append(Item("pre", src[a:b], a, "", "#" + " ".join(src[a:b].split())))

    def s(self, i): return self.t[i].s if i < len(self.t) else ""
    def k(self, i): return self.t[i].kind if i < len(self.t) else ""

    def close(self, i: int) -> int:
        """Index after the bracket that matches the one at i."""
        stack = []
        while i < len(self.t):
            x = self.t[i]
            if x.kind == "op":
                if x.s in OPEN:
                    stack.append(OPEN[x.s])
                elif x.s in CLOSE:
                    if not stack or stack.pop() != x.s:
                        return i + 1       # unbalanced: let the compiler explain
                    if not stack:
                        return i + 1
            i += 1
        raise Incomplete("bracket")

    def angle(self, i: int) -> int:
        """Index after a template argument list that starts at i, or -1 if '<' is a comparison."""
        depth = 0
        while i < len(self.t):
            s = self.s(i)
            if self.k(i) == "op":
                if s == "<": depth += 1
                elif s == ">":
                    depth -= 1
                    if not depth: return i + 1
                elif s in ("(", "[", "{"):
                    i = self.close(i)
                    continue
                elif s in (";", "&&", "||", ")", "]", "}", "<<", "=") or s.endswith("=") and s != "==": return -1
            i += 1
        return -1

    def until(self, i: int, stop=(";",)) -> int:
        """Index of the next top-level token in `stop` (len if none)."""
        while i < len(self.t):
            if self.k(i) == "op":
                if self.s(i) in stop: return i
                if self.s(i) in OPEN:
                    i = self.close(i)
                    continue
            i += 1
        return i

    def statement(self, i: int) -> int:
        """Index after one statement, with its else/while/catch parts."""
        s = self.s(i)
        if s == "{": return self.close(i)
        if s in ("if", "for", "while", "switch"):
            i += 1
            if self.s(i) in ("constexpr", "co_await"): i += 1
            if self.s(i) != "(": return self.semi(i)
            i = self.close(i)
            if i >= len(self.t): raise Incomplete("statement")
            i = self.statement(i)
            return self.statement(i + 1) if s == "if" and self.s(i) == "else" else i
        if s == "do":
            return self.semi(self.statement(i + 1))
        if s == "try":
            i = self.close(i + 1)
            while self.s(i) == "catch": i = self.close(self.close(i + 1))
            return i
        return self.semi(i)

    def semi(self, i: int) -> int:
        i = self.until(i)
        if i >= len(self.t): raise Incomplete(";")
        return i + 1

    def cut(self, a: int, b: int) -> str:
        return self.src[self.t[a].at:self.t[b - 1].end] if b > a else ""

    def add(self, kind, a, b, **kw):
        text = self.cut(a, b)
        ids = idents(text) if "#" in text else frozenset(t.s for t in self.t[a:b] if t.kind == "id")
        local = frozenset(self.s(k) for k in range(a + 1, b) if self._declares(k)) if kind == "func" else frozenset()
        self.items.append(Item(kind, text, self.t[a].at, ids=ids, local=local, **kw))

    def _declares(self, k: int) -> bool:
        """Is token k the name in `int x`, `T x` or `auto& x`?"""
        if self.k(k) != "id" or self.s(k + 1) not in ("=", ";", "{", "(", ",", ")", ":", "["): return False
        p = k - 1
        while self.s(p) in ("&", "*", "&&", "const"): p -= 1
        type_ = self.s(p) in BUILTIN or self.s(p) == "auto"
        return type_ or p == k - 1 and self.k(p) == "id" and self.s(p) not in CONTROL | SPEC

    def run(self) -> list[Item]:
        for p in self.pre:
            p.ids = idents(p.text)
        while self.i < len(self.t):
            if self.s(self.i) == ";":
                self.i += 1
                continue
            self.i = self.item(self.i)
        return self.pre + sorted(self.items + self.branches, key=lambda i: i.at)

    def item(self, i: int) -> int:
        a, s = i, self.s(i)
        while s == "[" and self.s(i + 1) == "[":
            i = self.close(i)
            s = self.s(i)
        if s == "inline" and self.s(i + 1) == "namespace": i, s = i + 1, "namespace"
        if s in ("using", "static_assert", "typedef", "concept", "import"):
            e = self.semi(i)
            name = self.s(i + 1) if s == "using" and self.s(i + 2) == "=" else ""
            if s == "typedef":
                name = next((t.s for t in reversed(self.t[i:e]) if t.kind == "id"), "")
            if s == "using" and not name and self.s(i + 1) != "namespace" and self.k(e - 2) == "id":     # using a::b;
                self.add("decl", a, e, name=self.s(e - 2), key=" ".join(self.cut(a, e).split()))
                return e
            self.add("decl", a, e, name=name, key="type " + name if name else " ".join(self.cut(a, e).split()))
            return e
        if s == "namespace":
            b = self.until(i, ("{", ";"))
            e = b + 1 if self.s(b) == ";" else self.close(b)
            inner = own = frozenset()
            if self.s(b) == "{" and b == i + 2:
                try: parts = Splitter(self.src[self.t[b].end:self.t[e - 1].at], self.templates).run()
                except Incomplete: parts = []
                inner, own = frozenset(x.key or x.text for x in parts), frozenset(x.name for x in parts)
            self.add("decl", a, e, name=self.s(i + 1) if self.k(i + 1) == "id" else "", key=" ".join(self.cut(a, e).split()), var=dict(inner=inner))
            self.items[-1].ids -= own                    # it does not depend on what it defines
            return e
        if s == "extern" and self.k(i + 1) == "str":
            e = self.close(i + 2) if self.s(i + 2) == "{" else self.semi(i)
            self.add("decl", a, e, key=" ".join(self.cut(a, e).split()))
            return e
        if s == "template": return self.template(a, i)
        if s in ("struct", "class", "union", "enum"):
            h = i + 1
            while self.s(h) in ("class", "struct", "alignas", "[") or self.s(h) == "(" and self.s(h - 1) == "alignas":
                h = self.close(h) if self.s(h) in ("[", "(") else h + 1
            b = self.until(h, ("{", ";", "=", "("))
            if self.s(b) == "{" or self.s(b) == ";" and b - i <= 3:
                j = i + 1
                while self.s(j) in ("class", "struct", "alignas", "[", "("):
                    j = self.close(j) if self.s(j) in "[(" else j + 1
                name = self.s(j) if self.k(j) == "id" else ""
                e = self.semi(self.close(b) if self.s(b) == "{" else b)
                fwd = self.s(b) == ";"
                self.add("decl", a, e, name="" if fwd else name, key=("forward " if fwd else "type ") + (name or self.cut(a, e)))
                return e
            return self.declaration(a, i + 1) or self.plain(a)
        if TEST.match(s) and self.s(i + 1) == "(" and self.s(b := self.close(i + 1)) == "{":       # TEST_CASE("...") { ... }
            e = self.close(b)
            self.add("decl", a, e, key=" ".join(self.cut(a, b).split()))
            return e
        if s in CONTROL or s == "{":
            if s in ("if", "for", "while", "do", "switch", "try", "{", "return", "throw", "delete", "goto"):
                e = self.statement(i)
                self.add("stmt", a, e)
                return e
            return self.plain(a)
        # `x * x` multiplies if x is a variable, and declares a pointer if it is a type.
        if self.s(i + 1) in ("*", "&", "&&") and self.k(i) == "id" and self._variable(s): return self.plain(a)
        return self.structor(a, i) or self.declaration(a, i) or self.plain(a)

    def _variable(self, name):
        for it in reversed(self.items):
            if name in it.var.get("names", [it.name]): return it.kind in ("var", "bind")
        return name in self.variables

    def structor(self, a, i):
        """S::S(...) or S::~S() defined outside the class."""
        j, last = i, ""
        while self.k(j) == "id":
            name, j = self.s(j), j + 1
            if self.s(j) == "<": j = self.angle(j)
            if j < 0: return 0
            if name == last and self.s(j) == "(": break
            if self.s(j) != "::": return 0
            last, j = name, j + 1
            if self.s(j) == "~": j += 2; break
        if self.s(j) != "(" or not last: return 0
        b = self.close(j)
        while b < len(self.t) and not (self.s(b) in ("{", ";") and (self.s(b - 1) in (")", "}", "noexcept", "default"))):
            b = self.close(b) if self.s(b) in OPEN else b + 1
        if self.s(b) != "{" and self.s(b - 1) != "default": return 0   # a call: ns::f(x);
        return self.function(a, i, j, self.cut(i, j), self.close(b) if self.s(b) == "{" else b + 1)

    def template(self, a, i):
        j = i + 1
        while self.s(j) == "<" or self.s(j) == "template":
            j = j + 1 if self.s(j) == "template" else self.parameters(j)
            if j < 0: return self.plain(a)
        b = self.until(j, ("{", ";"))
        # `requires requires { ... }` bodies come before the real one
        while self.s(b) == "{" and self.s(b - 1) in ("requires", ")") and self._requires_before(j, b):
            b = self.until(self.close(b), ("{", ";"))
        words = [self.s(k) for k in range(j, b)]
        e = b + 1 if self.s(b) == ";" else self.close(b)
        cls = next((k for k in range(j, b) if self.s(k) in ("struct", "class", "union", "concept", "using")), None)
        eq = self.until(j, ("=", "{", ";"))
        if cls is not None and cls < self.until(j, ("(", "{", ";")):
            if self.s(b) == "{": e = self.semi(e)
            name = self.s(cls + 1)
            special = self.s(cls + 2) == "<"
            self.templates.add(name)
            head = " ".join(self.cut(a, b).split())
            self.add("decl", a, e, name=name, key=head if special else ("type " + name))
            return e
        if self.s(eq) == "=": e = self.semi(eq)
        par = self.until(j, ("(",))
        name = self.s(par - 1) if par <= b else ""
        sig = " ".join(self.cut(a, b).split())
        self.add("func", a, e, name=name, key="template " + sig)
        return e

    def parameters(self, i: int) -> int:
        """Index after the parameter list of a template that starts at i, or -1. Unlike in angle(), '=' may stand there."""
        depth = 0
        while i < len(self.t):
            s = self.s(i)
            if self.k(i) == "op":
                if s in OPEN:
                    i = self.close(i)
                    continue
                if s in (";", "}"): return -1
                depth += (s == "<") - s.count(">") * (s in (">", ">=", ">>="))
                if depth <= 0: return i + 1
            i += 1
        return -1

    def _requires_before(self, j, b):
        return self.s(b - 1) == "requires" or any(self.s(k) == "requires" and self.s(k + 1) == "(" and self.close(k + 1) == b for k in range(j, b))

    def plain(self, a: int) -> int:
        e = self.until(a)
        if e >= len(self.t):
            self.add("expr", a, len(self.t))       # no ';': show the value
            return e
        self.add("stmt", a, e + 1)
        return e + 1

    def type_end(self, i: int):
        """Read decl-specifiers and a type name. Returns (index after, is auto, unqualified name, has <>) or None."""
        auto = builtin = False
        name, args = "", False
        while i < len(self.t):
            s = self.s(i)
            if s in SPEC: i += 1
            elif s == "[" and self.s(i + 1) == "[" or s == "alignas": i = self.close(i if s == "[" else i + 1)
            elif s in BUILTIN and not name: builtin, i = True, i + 1
            elif s == "auto" and not name: auto, i = True, i + 1
            elif s == "decltype" and not name:
                i, name, args = self.close(i + 1), "decltype", True
            elif not (builtin or auto or name) and (self.k(i) == "id" and s not in CONTROL or s == "::"):
                if s == "::": i += 1
                while True:
                    if self.k(i) != "id": return None
                    name, args, i = self.s(i), False, i + 1
                    if self.s(i) == "<":
                        i, args = self.angle(i), True
                        if i < 0: return None
                    if self.s(i) != "::": break
                    i += 1
                if self.s(i) == "auto": auto, i = True, i + 1       # a constrained auto
            else: break
        return (i, auto, name, args or builtin) if auto or builtin or name else None

    def declaration(self, a: int, i: int) -> int:
        got = self.type_end(i)
        if not got: return 0
        type_to, auto, tname, args = got
        words = {self.s(k) for k in range(a, type_to)}
        i = type_to
        while self.s(i) in ("*", "&", "&&", "const", "volatile"): i += 1
        # auto [x, y] = ...
        if auto and self.s(i) == "[":
            b = self.close(i)
            e = self.semi(b)
            names = [self.s(k) for k in range(i + 1, b - 1) if self.k(k) == "id"]
            eq = b + 1 if self.s(b) == "=" else b
            self.add("bind", a, e, name=names[0] if names else "", var=dict(
                names=names, type=self.strip(a, type_to), ptr=self.cut(type_to, i), init=self.cut(eq, e - 1),
                init_at=self.t[eq].at, list=self.cut(i, b)))
            return e
        # T (*name)(...) = ... : pointers to functions and arrays
        if self.s(i) == "(" and self.s(i + 1) in ("*", "&") and self.k(i + 2) == "id" and self.s(i + 3) == ")" and self.s(i + 4) in ("(", "["):
            q = self.close(i + 4)
            if self.s(q) == "=" or self.s(q) == "{" or args and self.s(q) == ";":
                e = self.semi(q)
                b = q + 1 if self.s(q) == "=" else q
                self.add("var", a, e, name=self.s(i + 2), key="var " + self.s(i + 2), var=dict(
                    type=self.strip(a, type_to), ptr="", dims="", raw=self.cut(i, q), form=self.s(q) if self.s(q) != ";" else "",
                    init=self.cut(b, e - 1), init_at=self.t[b].at, auto=False, ctad=True))
                return e
        if self.s(i) == "operator" or self.k(i) == "id" and self.s(i) not in CONTROL:
            j = i
            while self.k(j) == "id" and self.s(j) != "operator":        # S::f, S<T>::f
                j += 1
                if self.s(j) == "<" and (g := self.angle(j)) > 0 and self.s(g) == "::": j = g
                if self.s(j) != "::": break
                j += 1
            qualified = j > i + 1
            if self.s(j) == "operator":
                j += 1
                while self.s(j) != "(" or self.s(j + 1) == ")" and self.s(j + 2) == "(":
                    if j >= len(self.t): return 0
                    j += 1
                return self.function(a, i, j, self.cut(i, j))
            if self.s(j) == "(" and (qualified or self.is_function(j, auto)):
                return self.function(a, i, j, self.cut(i, j))
            if qualified or self.s(j) not in ("=", "{", "(", "[", ";", ",", ":"): 
                return 0 if j < len(self.t) or not (self.s(i) and i > a) else self._need_semi()
        else:
            return 0
        if "extern" in words and self.s(j) == ";" or "constexpr" in words or "constinit" in words:
            e = self.semi(i)
            self.add("decl", a, e, name=self.s(i), key="var " + self.s(i))
            return e
        # one item per declarator
        typ = self.strip(a, type_to)
        i = type_to
        while True:
            p = i
            while self.s(i) in ("*", "&", "&&", "const", "volatile"): i += 1
            if self.k(i) != "id": return 0 if p == type_to else self.semi(i)
            name, q = i, i + 1
            while self.s(q) == "[": q = self.close(q)
            e = self.comma(q)
            if e >= len(self.t): raise Incomplete(";")
            form = self.s(q) if self.s(q) in ("=", "(", "{") else ""
            b = q + 1 if form == "=" else q
            if ("const" in words and args and not self.s(p) in ("*", "&") and form and q == name + 1
                    and all(self.k(k) in ("num", "chr") or self.s(k) in "=(){}+-*/%~<<>>" for k in range(q, e)) and self.s(e) == ";" and p == type_to
                    and words <= BUILTIN | SPEC):
                self.add("decl", a, e + 1, name=self.s(name), key="var " + self.s(name))   # usable in constant expressions
                return e + 1
            ctad = not auto and not args and form in ("=", "{", "(") and (tname in CTAD or tname in self.templates)
            self.items.append(Item(
                "var", self.cut(p, e), self.t[a if p == type_to else p].at, self.s(name), "var " + self.s(name),
                dict(type=typ, ptr=self.cut(p, name), dims=self.cut(name + 1, q), form=form, init=self.cut(b, e),
                     init_at=self.t[b].at, auto=auto, ctad=ctad),
                frozenset(t.s for t in self.t[a:type_to] + self.t[p:e] if t.kind == "id")))
            i = e + 1
            if self.s(e) == ";": return i

    def _need_semi(self): raise Incomplete(";")

    def comma(self, i: int) -> int:
        while i < len(self.t) and self.s(i) not in (",", ";"):
            if self.s(i) in OPEN: i = self.close(i)
            elif self.s(i) == "<" and self.k(i - 1) == "id" and (g := self.angle(i)) > 0: i = g
            else: i += 1
        return i

    def strip(self, a, b):
        """The type's text without storage words."""
        drop = {"static", "inline", "thread_local", "extern", "register", "mutable"}
        return " ".join(self.s(k) for k in range(a, b) if self.s(k) not in drop)

    def is_function(self, p: int, auto: bool) -> bool:
        """`T name(` : a function, or a variable built from arguments?"""
        e = self.close(p)
        if self.s(e) in ("{", "->", "const", "noexcept", "requires", "try"): return True
        if e == p + 2: return True                                    # T f();
        if self.s(e) != ";": return False
        i = p + 1
        got = self.type_end(i) if self.s(i) not in CONTROL else None
        if not got: return False
        j = got[0]
        if self.s(i) in BUILTIN or self.s(i) in SPEC or self.s(i) == "auto": return self.s(j) not in ("(", "{")
        while self.s(j) in ("*", "&", "&&", "const"): j += 1
        return self.k(j) == "id" and self.s(j + 1) in (",", ")", "=")

    def function(self, a, i, p, name, end=0) -> int:
        e = self.close(p)
        params = " ".join(self.s(k) for k in range(p, e))
        b = self.until(e, ("{", ";", "="))
        end = end or (self.close(b) if self.s(b) == "{" else self.semi(b))
        tail = " const" if "const" in [self.s(k) for k in range(e, b)] else ""
        proto = "" if self.s(b) == "{" else "proto "
        self.add("func", a, end, name=name.split("::")[0].strip() if "::" not in name else "", key=proto + "func " + name + params + tail)
        return end


def split(src: str, templates=(), variables=()) -> list[Item]:
    return Splitter(src, templates, variables).run()
