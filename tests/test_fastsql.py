"""Queries whose scan runs in C++ (fastsql.py, sql.hpp) give exactly what SQLite gives for a copy of the data."""
import os, random
import sqlite3
import pytest
from ftlc_kernel import fastsql
from ftlc_kernel.engine import Session

pytestmark = pytest.mark.skipif(sqlite3.sqlite_version_info < (3, 43), reason="older versions add up in another way and always get a copy")

DATA = """#include <limits>
#include <map>
struct Row { int a; double x; std::string s; std::optional<int> n; float f; bool b; long long big; std::optional<double> y; char c; std::optional<std::string> t; };
std::vector<Row> rows; std::vector<Row> none; std::vector<int> v{3, 1, 2, 3, -1}; std::map<int, double> m{{2, .5}, {1, 1.5}, {7, 1.5}};
struct Cased { int A; int b; }; std::vector<Cased> cased{{1, 2}, {3, 4}}; struct Twice : Cased { int a; }; std::vector<Twice> twice{{{1, 2}, 3}};
std::map<std::string, Cased> named{{"z", {1, 2}}, {"b", {3, 4}}};
int k = 3; double half = .5; std::string name = "ab"; std::optional<int> nothing;
unsigned seed = 7; auto rnd = [](int n) { seed = seed * 1103515245 + 12345; return int(seed >> 16) % n; };
const char* words[] = {"a", "ab", "Ab", "b%", "\\xc3\\xa9t\\xc3\\xa9", "", "zebra", "it's"};
for (int i = 0; i < 700; ++i) {
  Row r{rnd(9) - 4, (rnd(2000) - 1000) / 8.0, words[rnd(8)], {}, rnd(50) / 10.f, rnd(2) == 1, 1LL << rnd(50), {}, char('a' + rnd(4)), {}};
  if (rnd(4)) r.n = rnd(6);
  if (rnd(3)) r.y = rnd(100) * 0.1;
  if (rnd(3)) r.t = words[rnd(8)];
  if (rnd(60) == 0) r.x = std::numeric_limits<double>::quiet_NaN();
  if (rnd(90) == 0) r.x = std::numeric_limits<double>::infinity();
  rows.push_back(r);
}"""


@pytest.fixture(scope="module")
def s():
    s = Session()
    r = s.execute(DATA)
    assert r.status == "ok", (r.error, r.diagnostics)
    yield s
    s.close()


def run(s, sql):
    got = []
    r = s.execute("%%sql\n" + sql, lambda n, t: got.append(t), on_rich=lambda x: got.append((x.columns, x.rows, x.count)))
    return repr((r.status, r.error, got))


def both(s, sql):
    """Runs a cell in both ways. Was its scan done in C++?"""
    s.not_fast.discard(sql)
    fast = run(s, sql)
    used = bool(fastsql.translate(sql, {"rows", "none", "v", "m", "cased", "twice", "named", "k", "half", "name", "nothing"})) and sql not in s.not_fast
    s.not_fast.add(sql)
    slow = run(s, sql)
    assert fast == slow, sql
    return used


FAST = '''select case when f = 1 then y else x end as k1, count(*) from rows group by k1
select -y as k0, count(*) from rows group by 1
select a, avg(x) as m from rows where a >= 0 group by a
select count(*), count(n), sum(n), avg(n), total(n), min(x), max(x), sum(x), avg(y), max(s), min(t) from rows
select count(*), sum(a), min(a), avg(a) from none
select a, count(*) from none group by a
select s, count(*) many, round(avg(y), 2) from rows where s like 'A%' and n is not null group by s having many > 3 order by 3 desc, s limit 5
select * from rows order by x desc, a limit 5
select a, s from rows where a = :k and x > :half * 10
select a, x from rows where s = :name or n = :nothing
select distinct a from rows
select distinct s, b from rows where x > 0 order by s desc, b
select a / 2 as q, count(distinct s), sum(case when x > 3 then 1 else 0 end) from rows group by q
select sum(case when a > 1 then x else 0 end), sum(case when a > 100 then x else 0 end), avg(case when a > 1 then 1 end) from rows
select a % 3, b, max(f), count(*) from rows group by 1, 2 order by count(*), 1, 2
select n, t, count(*) from rows group by n, t
select f, count(*) from rows where f > 0.1 and f <= 4.9 group by f
select a from rows limit 3 offset 2
select upper(s), length(s), a + 1 from rows where length(s) = 3 and not b
select * from rows
select x, x / a, a / 0 from rows where a / 2 = 1 or x / 0 is not null or -a > 2
select c, sum(big), avg(big) from rows group by c
select cast(x as int) as i, count(*) from rows group by i having count(*) > 1
select a from rows where s in ('a', 'ab', null) and a not in (1, 2) and x between -50 and 50.5
select value, count(*) from v group by value
select key, value from m where value > 1 order by key desc limit 1
select key, A from named where b > 2
select avg(value) from v where value > 0 -- the end
select R.a, r.s from rows as r where r.a > 2 order by r.x limit 4
select a as z, -a as a from rows order by a limit 3
create table made as select a, max(x) as x from rows group by a; select * from made; drop table made
select a, 'x;y' as "q ""r""" from rows where b order by random limit 2
select a from rows where s like '_b' or s like '%\u00e9' or s like '\u00c9%' or t like '%''%'
select max(a, 0), min(a, n) from rows where abs(x) < 9 order by x, a, s, big limit 7
select a, count(*) from rows group by a order by a + 0 desc'''.split("\n")
SLOW = """select -1 as k, count(*) from rows group by -1
select a from rows order by -1 limit 2
select key, a from named where b > 2
select s, count(*) c from rows group by s having c > 3
select a, group_concat(s) from rows group by a
select a, s, max(x) from rows group by a
select r.a, v.value from rows r, v where r.a = v.value limit 5
select a, row_number() over (order by x, big, s) from rows limit 5
select a from rows where x > (select avg(x) from rows) limit 3
select B, a from cased where A > 1
select a from twice
select s as a, count(*) from rows group by a
select a from rows union select value from v
select sum(big * 1000000000000) from rows
select nope from rows
select a from rows where s > 3 limit 3
select a from rows order by x nulls last, big, s limit 3
with r as (select a from rows) select count(*) from r
select sum(distinct a) from rows
select a, count(*) from rows where s glob 'a*' group by a""".split("\n")


@pytest.mark.parametrize("sql", FAST)
def test_same_and_fast(s, sql):
    if "random" in sql: sql = sql.replace("random", "x, big")
    assert both(s, sql), s.dir.joinpath("cell.cpp").read_text()[-900:]


@pytest.mark.parametrize("sql", SLOW)
def test_same_the_slow_way(s, sql): both(s, sql)


def expression(r, depth, kind):
    """A random expression: num, cond or text."""
    go = lambda k: expression(r, depth - 1, k)
    if kind == "text": return r.choice(["s", "t", "c", "'ab'", "'it''s'", ":name"])
    if kind == "cond":
        c = r.randrange(9) if depth else r.randrange(2)
        return [lambda: f"{r.choice(['a', 'n', 'x', 'y', 'f'])} {r.choice(['<', '>=', '=', '<>'])} {r.choice(['0', '1', '2.5', '-3', ':k', ':half'])}", lambda: f"{go('text') if depth else 's'} {r.choice(['=', '<', '>', 'like'])} {r.choice(['s', repr('a'), repr('%b%'), 't'])}",
                lambda: f"({go('cond')} and {go('cond')})", lambda: f"({go('cond')} or {go('cond')})", lambda: f"not {go('cond')}", lambda: f"{go('num')} is {r.choice(['', 'not '])}null",
                lambda: f"{go('num')} between {go('num')} and {go('num')}", lambda: f"{go('num')} in (1, {go('num')}, 0.5)", lambda: f"{go('num')} {r.choice(['<', '<=', '!=', '=='])} {go('num')}"][c]()
    c = r.randrange(7) if depth else 0
    return [lambda: r.choice(["a", "x", "n", "y", "f", "b", "1", "2", "0.5", "big", ":k", ":half", "null"]), lambda: f"({go('num')} {r.choice('+-*/')} {go('num')})", lambda: f"(a % {go('num')})" if r.random() < .5 else "(a % n)",
            lambda: f"-{go('num')}".replace("--", "- -"), lambda: f"case when {go('cond')} then {go('num')} else {go('num')} end", lambda: f"abs({go('num')})", lambda: f"cast({go('num')} as {r.choice(['int', 'real'])})"][c]()


def query(r):
    e = lambda k="num", d=2: expression(r, r.randrange(d + 1), k)
    where = f" where {e('cond')}" if r.random() < .7 else ""
    if r.random() < .6:
        keys = [r.choice([e(d=1), e("text")]) for _ in range(r.randrange(3))]
        sums = [r.choice(["count(*)", f"count({e()})", f"sum({e()})", f"avg({e()})", f"min({e()})", f"max({e('text')})", f"total({e()})", f"count(distinct {e(d=1)})", f"round(sum({e()}), 2)"]) for _ in range(r.randrange(1, 4))]
        items = [f"{k} as k{i}" for i, k in enumerate(keys)] + sums
        tail = " group by " + ", ".join(r.choice([k, f"k{i}", str(i + 1)]) if not k[0].isdigit() and k not in ("null",) else f"k{i}" for i, k in enumerate(keys)) if keys else ""
        if keys and r.random() < .4: tail += f" having {r.choice(['count(*)', sums[0]])} > {r.randrange(5)}"
        if r.random() < .5: tail += " order by " + ", ".join(f"{i + 1}{r.choice(['', ' desc'])}" for i in range(len(items)))
    else:
        items = [r.choice([e(), e("text")]) for _ in range(r.randrange(1, 4))] if r.random() < .8 else ["*"]
        tail = f" order by {e(d=1)}{r.choice(['', ' desc'])}, {e('text')}" if r.random() < .6 else ""
        if r.random() < .7: tail += f" limit {r.randrange(9)}" + (f" offset {r.randrange(4)}" if r.random() < .3 else "")
    return f"select {'distinct ' if r.random() < .1 and '*' not in items else ''}{', '.join(items)} from rows{where}{tail}"


def test_random_queries(s):
    seed, n = int(os.environ.get("SQL_SEED", 1)), int(os.environ.get("SQL_RANDOM", 60))
    r = random.Random(seed)
    used = sum(both(s, query(r)) for _ in range(n))
    print(f"{used} of {n} in C++")
    assert used > n / 3


def test_small_data_is_compiled_quickly_whatever_its_layout():
    """A map with number keys is laid out in another way at -O0 (see Session._execute)."""
    s = Session()
    try:
        assert s.execute("#include <map>\nstd::map<int, double> m{{2, .5}, {1, 1.5}}; std::vector<int> v{1, 2};").status == "ok"
        for _ in range(3):
            s.small = {"m", "v"}                     # as after a short scan; how long one takes here is not the point
            assert "1.5" in run(s, "select key, value from m where value > 1") and "3" in run(s, "select sum(value) from v")
        assert s.bound == {"m"} and not s.not_fast and not s.quick
    finally: s.close()


def test_a_change_of_type_gives_the_fast_way_another_chance():
    s = Session()
    try:
        s.execute("std::vector<long long> v{9223372036854775807, 1};")
        assert "integer overflow" in run(s, "select sum(value) from v") and s.not_fast
        s.execute("std::vector<long long> v{3, 1};")
        assert "4" in run(s, "select sum(value) from v") and not s.not_fast
    finally: s.close()


def test_tables_of_sql_go_first(s):
    assert "'ok'" in run(s, "create table v (value); insert into v values (100)")
    for _ in range(2): assert both(s, "select sum(value) from v") and "100" in run(s, "select sum(value) from v") and "SQL table here" in run(s, "select value from v")
    run(s, "drop table v")
    assert "(8,)" in run(s, "select sum(value) from v")


def test_several_statements_and_a_stored_result():
    s, got = Session(), []
    try:
        s.execute("struct P { int a; double x; }; std::vector<P> p{{1, .5}, {2, 1.5}, {1, 2.5}}; std::vector<int> w{1, 2}; int k = 1;")
        r = s.execute("%%sql means\ncreate table t as select a, sum(x) as s from p group by a;\nselect p.a, w.value from p, w where p.a = w.value;\nselect a, s from t where a = :k;", on_rich=got.append)
        assert r.status == "ok" and not s.not_fast, r.error
        r = s.execute("means[0].s", on_display=lambda m, d: got.append(d.decode()))
        assert got[-1] == "3"
        assert "'line 3'" not in run(s, "\n\nselect * from\nnowhere") and "line 3" in run(s, "select a, max(x) from p\ngroup by a;\nselect * from nowhere")
        assert "__fast" not in run(s, "select name from sqlite_master union all select name from sqlite_temp_master")
        before = run(s, "select count(*) from t")
        assert s.execute("%%sql\ninsert into t select a, x from p where x > 1", trial=True, on_rich=got.append).status == "ok"
        assert run(s, "select count(*) from t") == before
    finally: s.close()
