"""Moves the scan of a query over a C++ container from SQLite into C++, see sql.hpp.

SQLite stays in charge. `select hour, round(avg(tip), 2) from rides where hour > 5 group by hour order by 2` becomes a C++ loop that makes a
small table of keys and averages, and `select "__k0" as "hour", round("__a0", 2) ... from "__fast0" order by 2` over that. Only the condition,
the keys and what is added up have to be said in C++. Whatever is not understood here raises No, and the table is copied as a whole.
"""
from __future__ import annotations
import re
from dataclasses import dataclass, field

SHOWN = 101                                    # rows that worker.py reads of a result nobody stores
TOP = 10_000                                   # up to here, `order by ... limit` keeps the best rows in C++
TOKEN = re.compile(r"""(?P<space>\s+|--[^\n]*(?:\n|$)|/\*.*?(?:\*/|$))|(?P<num>(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?(?![\w.]))|(?P<str>'(?:[^']|'')*')
|(?P<name>"(?:[^"]|"")+"|\[[^\]]+\]|`[^`]+`)|(?P<word>[A-Za-z_]\w*)|(?P<param>:[A-Za-z_]\w*)|(?P<op>\|\||<=|>=|<>|!=|==|<<|>>|[-+*/%=<>(),.;&|~])""", re.S | re.X)
RESERVED = set("""select from where group by having order limit offset distinct all as and or not null is in between like case when then else end union
except intersect join on using natural left right full inner cross outer exists escape glob match regexp collate cast over filter window isnull
notnull values with recursive asc desc nulls into create insert table temp temporary if set default current_date current_time current_timestamp raise""".split())
AGGREGATES = {"count", "sum", "total", "avg", "min", "max"}
# Only functions that give the same for the same row. An unknown one could be an aggregate.
SCALAR = set("""abs round length lower upper substr substring coalesce ifnull nullif iif printf format trim ltrim rtrim replace instr hex typeof unicode char
quote sqrt pow power exp ln log log10 log2 sin cos tan asin acos atan atan2 floor ceil ceiling trunc sign mod pi radians degrees date time datetime
strftime julianday unixepoch min max""".split())
CPP = {"+": "add", "-": "sub", "*": "mul", "/": "div", "%": "mod", "=": "eq", "==": "eq", "!=": "ne", "<>": "ne", "<": "lt", "<=": "le", ">": "gt", ">=": "ge"}
LEVELS = [("or",), ("and",), ("not",), ("=", "==", "!=", "<>", "is", "in", "like", "between", "isnull", "notnull", "not"), ("<", "<=", ">", ">="), ("&", "|", "<<", ">>"), ("+", "-"), ("*", "/", "%"), ("||",)]


class No(Exception): pass


@dataclass
class Tok:
    kind: str
    text: str
    at: int
    end: int


@dataclass
class Node:
    kind: str                    # num str null col param un bin func case cast in isnull star
    at: int
    end: int
    kids: list = field(default_factory=list)
    value: str = ""
    extra: object = None

    def same(self, o) -> bool:
        """Do both compute the same?"""
        a, b = (self.value.lower(), o.value.lower()) if self.kind not in ("str",) else (self.value, o.value)
        return self.kind == o.kind and a == b and self.extra == o.extra and len(self.kids) == len(o.kids) and all(x.same(y) for x, y in zip(self.kids, o.kids))

    def walk(self):
        yield self
        for k in self.kids: yield from k.walk()


@dataclass
class Fast:
    source: str                  # the C++ variable
    at: int                      # the statement in the cell
    end: int
    text: str                    # what SQLite runs in its place
    code: str                    # the C++ that makes its table


def tokens(sql: str) -> list[Tok]:
    out, i = [], 0
    while i < len(sql):
        m = TOKEN.match(sql, i)
        if not m: out.append(Tok("other", sql[i], i, i + 1)); i += 1; continue
        if m.lastgroup != "space": out.append(Tok(m.lastgroup, m.group(), i, m.end()))
        i = m.end()
    return out


class Parser:
    def __init__(self, sql, t): self.sql, self.t, self.i = sql, t, 0
    def now(self): return self.t[self.i] if self.i < len(self.t) else Tok("end", "", len(self.sql), len(self.sql))
    def ahead(self, *words, by=0):
        got = [x.text.lower() if x.kind in ("word", "op") else None for x in self.t[self.i + by:self.i + by + len(words)]]
        return got == list(words)

    def take(self, *words):
        if not self.ahead(*words): return False
        self.i += len(words)
        return True

    def need(self, *words):
        if not self.take(*words): raise No(f"expected {' '.join(words)}")

    def name(self):
        x = self.now()
        if x.kind == "word" and x.text.lower() not in RESERVED: name = x.text
        elif x.kind == "name": name = x.text[1:-1].replace('""', '"')
        else: raise No("a name")
        self.i += 1
        return name

    def last(self): return self.t[self.i - 1].end

    def expr(self, level=0):
        if level == len(LEVELS): return self.unary()
        ops, at = LEVELS[level], self.now().at
        if ops == ("not",):
            if not self.take("not"): return self.expr(level + 1)
            x = self.expr(level)
            return Node("un", at, x.end, [x], "not")
        a = self.expr(level + 1)
        while True:
            x = self.now()
            op = x.text.lower() if x.kind in ("op", "word") else ""
            if op not in ops: return a
            if op == "not" and not (self.ahead("not", "in") or self.ahead("not", "like") or self.ahead("not", "between") or self.ahead("not", "null")): return a
            self.i += 1
            if op in ("isnull", "notnull") or op == "not" and self.take("null"):
                a = Node("isnull", at, self.last(), [a], "" if op == "isnull" else "not")
                continue
            if op == "is":
                no = "not" if self.take("not") else ""
                self.need("null")
                a = Node("isnull", at, self.last(), [a], no)
                continue
            no = op == "not"
            if no: op = self.now().text.lower(); self.i += 1
            if op == "in":
                self.need("(")
                if self.ahead("select") or self.ahead(")"): raise No("in")
                kids = [a, *self.list()]
                a = Node("in", at, self.last(), kids)
            elif op == "between":
                lo = self.expr(level + 1)
                self.need("and")
                hi = self.expr(level + 1)
                a = Node("between", at, hi.end, [a, lo, hi])
            else:
                b = self.expr(level + 1)
                a = Node("bin", at, b.end, [a, b], op)
                if op == "like" and self.ahead("escape"): raise No("escape")
            if no: a = Node("un", at, a.end, [a], "not")

    def list(self):
        """Expressions up to the closing parenthesis."""
        out = [self.expr()]
        while self.take(","): out.append(self.expr())
        self.need(")")
        return out

    def unary(self):
        x, at = self.now(), self.now().at
        if x.kind == "op" and x.text in "+-~":
            self.i += 1
            k = self.unary()
            return Node("un", at, k.end, [k], x.text)
        self.i += 1
        if x.kind == "num": return Node("num", at, x.end, value=x.text)
        if x.kind == "str": return Node("str", at, x.end, value=x.text[1:-1].replace("''", "'"))
        if x.kind == "param": return Node("param", at, x.end, value=x.text[1:])
        word = x.text.lower()
        if x.kind == "op" and word == "(":
            if self.ahead("select") or self.ahead("with") or self.ahead("values"): raise No("a query in the query")
            k = self.expr()
            self.need(")")
            return Node(k.kind, at, self.last(), k.kids, k.value, k.extra)
        if x.kind == "word" and word == "null": return Node("null", at, x.end)
        if x.kind == "word" and word in ("true", "false"): return Node("num", at, x.end, value=str(int(word == "true")))
        if x.kind == "word" and word == "case":
            base = None if self.ahead("when") else self.expr()
            kids = []
            while self.take("when"):
                c = self.expr()
                self.need("then")
                kids += [Node("bin", c.at, c.end, [base, c], "=") if base else c, self.expr()]
            if not kids: raise No("case")
            kids.append(self.expr() if self.take("else") else Node("null", at, at))
            self.need("end")
            return Node("case", at, self.last(), kids, extra=bool(base))
        if x.kind == "word" and word == "cast":
            self.need("(")
            k = self.expr()
            self.need("as")
            kind = []
            while not self.take(")"):
                if self.now().kind != "word": raise No("cast")
                kind.append(self.now().text.lower()); self.i += 1
            return Node("cast", at, self.last(), [k], " ".join(kind))
        self.i -= 1
        name = self.name()
        if x.kind == "word" and self.take("("):
            if word not in AGGREGATES | SCALAR: raise No(name)
            if self.take("*"): self.need(")"); kids, extra = [], "*"
            elif self.take(")"): kids, extra = [], None
            else: extra = "distinct" if self.take("distinct") else None; kids = self.list()
            if self.ahead("over") or self.ahead("filter"): raise No("a window")
            aggregate = word in AGGREGATES and not (word in ("min", "max") and len(kids) != 1)
            if word == "count" and not kids: extra = "*"
            elif aggregate and len(kids) != 1 or extra and not aggregate or extra == "*" and word != "count": raise No(name)
            return Node("agg" if aggregate else "func", at, self.last(), kids, word, extra)
        if self.take("."):
            if self.take("*"): return Node("star", at, self.last(), extra=name.lower())
            return Node("col", at, self.now().end, value=self.name(), extra=name.lower())
        return Node("col", at, x.end, value=name)


class Query:
    def __init__(self, sql, t, live, wanted):
        """t: the tokens of one statement."""
        self.sql, self.live = sql, live
        p = self.p = Parser(sql, t)
        self.store = not p.ahead("select")
        if p.ahead("insert", "into"):
            p.i = 2
            p.name()
            if p.take("("):
                while not p.take(")"): p.i += 1
        elif p.take("create"):
            p.take("temp") or p.take("temporary")
            p.need("table"), p.take("if", "not", "exists"), p.name(), p.need("as")
        self.start = p.now().at
        p.need("select")
        self.distinct = p.take("distinct")
        p.take("all")
        self.items = [self.item()]
        while p.take(","): self.items.append(self.item())
        p.need("from")
        self.from_at = p.now().at
        self.table = p.name()
        if self.table not in live: raise No("not a C++ variable")
        self.alias = p.name() if p.take("as") or p.now().kind in ("word", "name") and p.now().text.lower() not in RESERVED else self.table
        self.from_end = p.last()
        self.where = self.group = self.having = self.order = None
        self.limit = self.offset = None
        self.where_at = self.where_end = self.from_end
        if p.take("where"): self.where = p.expr(); self.where_end = p.last()
        if p.take("group", "by"):
            self.group = [p.expr()]
            while p.take(","): self.group.append(p.expr())
        if p.take("having"): self.having = p.expr()
        self.tail = p.now().at
        if p.take("order", "by"):
            self.order = [self.term()]
            while p.take(","): self.order.append(self.term())
        if p.take("limit"):
            self.limit = p.expr()
            if p.take("offset"): self.offset = p.expr()
        if p.i != len(p.t): raise No("the rest of the statement")
        for e in [*(self.group or []), *(e for e, _ in self.order or [])]:
            if e.kind == "un" and e.value in "+-" and all(n.kind in ("un", "num") for n in e.walk()): raise No("a position with a sign")
        self.cap = None if wanted or self.store else SHOWN
        for parts in [e for e, _ in self.items] + [self.where, self.having] + (self.group or []) + [e for e, _ in self.order or []]:
            for n in parts.walk() if parts else ():
                if n.kind in ("col", "star") and n.extra not in (None, self.alias.lower()): raise No("a table that is not there")
        self.aliases = {a.lower(): e for e, a in self.items if a}
        self.absent = set()                    # names that must not be columns

    def item(self):
        p = self.p
        if p.take("*"): return Node("star", p.last() - 1, p.last()), None
        e = p.expr()
        alias = p.name() if p.take("as") else p.name() if p.now().kind in ("word", "name") and p.now().text.lower() not in RESERVED else None
        return e, alias

    def term(self):
        e = self.p.expr()
        down = self.p.take("desc")
        if not down: self.p.take("asc")
        if self.p.ahead("nulls") or self.p.ahead("collate"): raise No("nulls")
        return e, down

    # ---- C++
    def cpp(self, n: Node) -> str:
        go, ns = self.cpp, "__jup::sql::"
        if n.kind == "num":
            if re.fullmatch(r"\d+", n.value) and int(n.value) < 1 << 63: return f"{ns}Int{{{int(n.value)}LL}}"
            v = float(n.value)
            if v == float("inf"): raise No("a number")
            return f"{ns}Real{{{v!r}}}"
        if n.kind == "str":
            if "\0" in n.value: raise No("a zero byte")
            return f"{ns}Text{{{quoted(n.value)}}}"
        if n.kind == "null": return f"{ns}Null{{}}"
        if n.kind == "param":
            if n.value not in self.live: raise No(n.value)
            return f"{ns}val({n.value})"
        if n.kind == "col": return f"JUP_COL({self.column(n)})"
        if n.kind == "un" and n.value == "-" and n.kids[0].kind == "num" and not float(n.kids[0].value): raise No("-0")
        if n.kind == "un": return f"{ns}{ {'not': 'not_', '-': 'neg', '+': 'same'}.get(n.value) or no(n.value)}({go(n.kids[0])})"
        if n.kind == "isnull": return f"{ns}is_null({go(n.kids[0])})" if not n.value else f"{ns}not_({ns}is_null({go(n.kids[0])}))"
        if n.kind == "bin":
            a, b = map(go, n.kids)
            if n.value in ("and", "or"): return f"{ns}{n.value}_({a}, [&] {{ return {b}; }})"
            if n.value == "like": return f"{ns}like({a}, {b})"
            return f"{ns}{CPP.get(n.value) or no(n.value)}({a}, {b})"
        if n.kind == "between":
            a, lo, hi = map(go, n.kids)
            return f"{ns}and_({ns}ge({a}, {lo}), [&] {{ return {ns}le({a}, {hi}); }})"
        if n.kind == "in":
            a, *some = map(go, n.kids)
            out = f"{ns}eq({a}, {some[-1]})"
            for b in reversed(some[:-1]): out = f"{ns}or_({ns}eq({a}, {b}), [&] {{ return {out}; }})"
            return out
        if n.kind == "case":
            out = go(n.kids[-1])
            for c, v in reversed(list(zip(n.kids[:-1:2], n.kids[1:-1:2]))): out = f"{ns}choose({go(c)}, [&] {{ return {go(v)}; }}, [&] {{ return {out}; }})"
            return out
        if n.kind == "cast": return f"{ns}{ {'int': 'to_int', 'integer': 'to_int', 'real': 'to_real', 'double': 'to_real', 'float': 'to_real'}.get(n.value) or no(n.value)}({go(n.kids[0])})"
        if n.kind == "func" and n.value in ("abs", "length") and len(n.kids) == 1: return f"{ns}{n.value}({go(n.kids[0])})"
        raise No(n.value or n.kind)

    def column(self, n: Node) -> str:
        if not re.fullmatch(r"[A-Za-z_]\w*", n.value) or n.value.startswith("__"): raise No("a name that C++ does not have")
        return f"{str(n.value == 'key').lower()}, {str(n.value == 'value').lower()}, {n.value}"

    def outside(self, n: Node):
        """Text of the new query that SQLite resolves by itself: a name of a result in it must not be a column too."""
        if n.value.lower() in ("key", "value"): raise No("key, value")
        self.absent.add(n.value.lower())

    def filter(self):
        if self.where and any(n.kind == "agg" for n in self.where.walk()): raise No("an aggregate in where")
        return f"[&](const auto& __r) {{ return {self.cpp(self.where) if self.where else '__jup::sql::Int{1}'}; }}"

    def edit(self, changes: list) -> str:
        """The statement with some spans replaced."""
        out, at, end = "", self.p.t[0].at, self.p.t[-1].end
        for a, b, text in sorted(changes, key=lambda c: c[:2]):
            if a < at: raise No("overlapping changes")
            out, at = out + self.sql[at:a] + text, b
        return out + self.sql[at:end]

    def fast(self, name: str) -> tuple[str, str]:
        everything = [e for e, _ in self.items] + [self.having] + [e for e, _ in self.order or []]
        sums = self.group or any(n.kind == "agg" for e in everything if e for n in e.walk())
        if self.having and not self.group: raise No("having")
        text, call = self.grouped(name) if sums else self.plain(name)
        absent = "".join(f'"{a}",' for a in sorted(self.absent) if re.fullmatch(r"\w+", a) or no("a name"))
        return text, f"__jup::sql::check(__jup::sql::columns<std::remove_cvref_t<decltype({self.table})>>(), {quoted(absent)}); {call}"

    def grouped(self, name):
        keys, sums, changes = [], [], []
        for g in self.group or []:
            if g.kind == "num":
                if not g.value.isdigit() or not 1 <= int(g.value) <= len(self.items): raise No("group by")
                g = self.items[int(g.value) - 1][0]
            elif g.kind == "col" and not g.extra and g.value.lower() in self.aliases:
                e = self.aliases[g.value.lower()]
                if not e.same(g): self.outside(g); g = e
            if any(n.kind in ("agg", "star") for n in g.walk()): raise No("group by")
            keys.append(g)

        def rewrite(n, bare_alias=False, alias=False):
            if bare_alias and n.kind == "col" and not n.extra and n.value.lower() in self.aliases: return            # order by goes to results first
            for k, key in enumerate(keys):
                if n.same(key) or n.kind == "col" == key.kind and n.value.lower() == key.value.lower(): return changes.append((n.at, n.end, f'"__k{k}"'))
            if n.kind == "agg":
                if any(m.kind in ("agg", "star") for k in n.kids for m in k.walk()): raise No("an aggregate in an aggregate")
                k = next((k for k, s in enumerate(sums) if s.same(n)), len(sums))
                if k == len(sums): sums.append(n)
                return changes.append((n.at, n.end, f'"__a{k}"'))
            if n.kind == "col" and alias and not n.extra and n.value.lower() in self.aliases: return self.outside(n)
            if n.kind in ("col", "star"): raise No("a column outside of the groups")
            for k in n.kids: rewrite(k, alias=alias)
        for e, alias in self.items:
            rewrite(e)
            if alias is None: changes.append((e.end, e.end, ' as "' + (e.value if e.kind == "col" else self.sql[e.at:e.end]).replace('"', '""') + '"'))
        changes.append((self.from_at, self.from_end, f'"{name}"'))
        if self.where or self.group:                      # what was having filters the finished groups
            h = ""
            if self.having:
                rewrite(self.having, alias=True)
                inner, at = "", self.having.at
                for a, b, s in sorted(c for c in changes if c[0] >= self.having.at and c[1] <= self.having.end): inner, at = inner + self.sql[at:a] + s, b
                changes = [c for c in changes if not (c[0] >= self.having.at and c[1] <= self.having.end)]
                h = " where " + inner + self.sql[at:self.having.end]
            changes.append((self.from_end, self.having.end if self.having else self.group[-1].end if self.group else self.where_end, h + " "))
        for e, _ in self.order or []:
            if e.kind != "num": rewrite(e, bare_alias=True, alias=True)
        args, makers = [], []
        for s in sums:
            arg = self.cpp(s.kids[0]) if s.kids else "__jup::sql::Int{1}"
            args.append(arg)
            makers.append("distinct" if s.extra == "distinct" and s.value == "count" else s.value if s.extra != "distinct" or s.value in ("min", "max") else no("distinct"))
        names = "".join(f'"__k{k}",' for k in range(len(keys))) + "".join(f'"__a{k}",' for k in range(len(sums)))
        if not names: raise No("no columns")
        # The aggregates start from the types of what they add up. The first argument is never evaluated.
        row = f"*std::begin({self.table})"
        fresh = "".join(f", decltype([&](const auto& __r) {{ return __jup::sql::{m}({a}); }}({row})){{}}" for m, a in zip(makers, args))
        call = (f"__jup::sql::group({quoted(name)}, {self.table}, {quoted(names)}, true, {self.filter()}, [&](const auto& __r) {{ return std::tuple({', '.join(map(self.cpp, keys))}); }}, "
                f"[&](const auto& __r) {{ return std::tuple({', '.join(args)}); }}{fresh});")
        return self.edit(changes), call

    def plain(self, name):
        changes = [(self.from_at, self.from_end, f'"{name}" as "{self.alias.replace(chr(34), chr(34) * 2)}"')]
        try: where, pushed = self.filter(), True
        except No:
            if any(n.kind == "agg" for n in self.where.walk()): raise
            where, pushed = "[&](const auto&) { return __jup::sql::Int{1}; }", False
        if self.where and pushed: changes.append((self.from_end, self.where_end, " "))
        everything = [e for e, _ in self.items] + ([] if pushed else [self.where])
        for e, _ in self.order or []:
            if not (e.kind == "num" or e.kind == "col" and not e.extra and e.value.lower() in self.aliases): everything.append(e)
        used, star = {}, False
        for e in everything:
            for n in e.walk():
                star |= n.kind == "star"
                if n.kind == "col":
                    if e not in [x for x, _ in self.items] and n.value.lower() in self.aliases and not self.aliases[n.value.lower()].same(n): raise No("a result or a column")
                    used.setdefault(n.value.lower(), n)
        if len({n.value for n in used.values()}) != len(used): raise No("one column")
        most, keys, signs = -1, [], []
        number = lambda n, other: other if n is None else int(n.value) if n.kind == "num" and n.value.isdigit() else None
        limit, offset = number(self.limit, -1), number(self.offset, 0)
        if limit is not None and offset is not None and pushed:
            top = min(x for x in (limit, self.cap) if x is not None and x >= 0) if limit >= 0 or self.cap else -1
            most = top + offset if top >= 0 else -1
        if self.distinct:
            if star or not used: raise No("distinct")
            names = "".join(f'"{n.value}",' for n in used.values())
            return self.edit(changes), (f"__jup::sql::group({quoted(name)}, {self.table}, {quoted(names)}, false, {where}, "
                                        f"[&](const auto& __r) {{ return std::tuple({', '.join(map(self.cpp, used.values()))}); }}, [&](const auto&) {{ return std::tuple<>(); }});")
        if self.order and most >= 0:
            try:
                if most > TOP: raise No("too many")
                for e, down in self.order:
                    if e.kind == "num": e = self.items[int(e.value) - 1][0] if e.value.isdigit() and 1 <= int(e.value) <= len(self.items) else no("order by")
                    elif e.kind == "col" and not e.extra: e = self.aliases.get(e.value.lower(), e)
                    if e.kind == "star" or any(x.kind == "star" for x, _ in self.items) and e is not None and self.order and any(o.kind == "num" for o, _ in self.order): raise No("order by")
                    keys.append(self.cpp(e)), signs.append("-1" if down else "1")
            except No: most, keys, signs = -1, [], []
        if star: names, write = "", "[&](std::string& out, const auto& __r) { __jup::sql::whole(out, __r); }"
        else:
            if not used: raise No("no columns")
            names = "".join(f'"{n.value}",' for n in used.values())
            write = "[&](std::string& out, const auto& __r) { " + " ".join(f"__jup::sql::cell(out, JUP_RAW({self.column(n)}));" for n in used.values()) + " }"
        call = (f"__jup::sql::rows({quoted(name)}, {self.table}, {quoted(names)}, {most}, {where}, {write}, "
                f"[&](const auto& __r) {{ return std::tuple({', '.join(keys)}); }}, {{{', '.join(signs)}}});")
        return self.edit(changes), call


def no(what): raise No(what)


def quoted(s: str) -> str: return '"' + "".join(f"\\{ord(c):03o}" if ord(c) < 32 or c in '"\\?' else c for c in s) + '"'


def translate(sql: str, live: set, wanted: bool = False) -> list[Fast]:
    """The statements of a cell whose scan can move to C++. `live`: the C++ variables."""
    t, out, statement = tokens(sql), [], []
    if any(x.text.lower() in ("trigger", "begin", "attach", "alter") for x in t if x.kind == "word"): return []
    made = {b.text.strip('"[]`').lower() for a, b in zip(t, t[1:]) if a.text.lower() in ("table", "exists", "view") and b.kind in ("word", "name")}
    for x in [*t, Tok("op", ";", len(sql), len(sql))]:
        if x.kind != "op" or x.text != ";": statement.append(x); continue
        if statement:
            try:
                q = Query(sql, statement, live, wanted)
                if q.table.lower() in made: raise No("a table of this cell")
                text, code = q.fast(f"__fast{len(out)}")
                out.append(Fast(q.table, statement[0].at, statement[-1].end, text, code))
            except (No, RecursionError): pass
        statement = []
    return out
