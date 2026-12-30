import json, subprocess, threading, time
import pytest
from ftlc_kernel.engine import Session
from ftlc_kernel.languages import Table, as_cpp, words
from ftlc_kernel.worker import as_vars

pytest.importorskip("quickjs"), pytest.importorskip("lupa")
DATA = """#include <map>
#include <optional>
#include <limits>
struct Base { int id; };
struct Point : Base { std::string label; double x; std::optional<int> n; };
std::vector<Point> points{{{1}, "a", 1.5, 1}, {{2}, "b\\n\\"", 2.5, {}}, {{3}, "a", 3.5, 3}};
double k = 2; std::vector<int> v{3, 1, 2}; std::map<int, std::string> m{{7, "seven"}, {8, "eight"}};
std::vector<double> odd{std::numeric_limits<double>::infinity(), -1e-300}; long long big = 9007199254740993;
std::vector<bool> bits{true, false}; std::vector<Point> nobody; std::pair<int, std::string> pr{1, "p"}; auto up = std::make_unique<int>(4);"""


@pytest.fixture(scope="module")
def shared():
    s = Session()
    assert s.execute(DATA).status == "ok"
    yield s
    s.close()


@pytest.fixture
def x(shared):
    def go(code, status="ok", **kw):
        out, rich = [], []
        r = go.r = shared.execute(code, lambda n, t: out.append(t), lambda m, d: out.append(d.decode()), on_rich=rich.append, **kw)
        assert r.status == status, (r.status, r.error, r.diagnostics)
        go.rich, go.out = rich, "".join(out)
        return rich[-1].rows if rich and isinstance(rich[-1], Table) else go.out
    go.s = shared
    return go


def test_sql_reads_cpp(x):
    assert x("%%sql\nselect label, sum(x), count(n) from points where label = 'a' group by 1") == [("a", 5.0, 2)]
    assert x("%%sql\nselect * from points where x > :k") == [(2, 'b\n"', 2.5, None), (3, "a", 3.5, 3)]
    assert x("%%sql\nselect key, value from m where key in (select value + 5 from v)") == [(7, "seven"), (8, "eight")]
    assert x("%%sql\nselect sum(value) from bits") == [(1,)] and x("%%sql\nselect id, label from nobody") == []
    assert x("%%sql\nselect value from big") == [(9007199254740993,)]
    x("v.push_back(9);")
    assert x("%%sql\nselect max(value) from v") == [(9,)]
    x("v.pop_back();")


def test_values_of_many_kinds(x):
    x("""#include <atomic>
#include <chrono>
#include <filesystem>
#include <variant>
struct Node { int v; std::vector<Node> kids; }; enum class Color { red, green };""")
    for name, (cpp, js) in {"path": ('std::filesystem::path path = "/a/b";', '"/a/b"'), "ms": ("std::chrono::milliseconds ms{5};", "5"), "at": ("std::atomic<int> at{3};", "3"),
                            "fl": ("float fl = 0.1f;", "0.1"), "alt": ('std::variant<int, std::string> alt = "s";', '"s"'), "col": ("Color col = Color::green;", "1"),
                            "node": ("Node node{1, {{2, {}}}};", "{v: 1, kids: [{v: 2, kids: []}]}"), "grid": ("int grid[2][2] = {{1, 2}, {3, 4}};", "[[1, 2], [3, 4]]"),
                            "text": ('const char* text = "hey";', '"hey"'), "tup": ("std::tuple<int, char, bool> tup{1, 'c', true};", '[1, "c", true]')}.items():
        x(cpp)
        assert x(f"%%js\n{name}") == js, name
        x(f"%%sql\nselect * from {name}")


def test_sql_keeps_its_own_tables(x):
    x("%%sql\ncreate table t(a, b);\ninsert into t values (1, 'x;y'), (2, null); -- ; no end\ncreate table copy as select * from points")
    assert "2 rows changed" in x.out
    assert x("%%sql\nselect (select count(*) from t), (select count(*) from copy)") == [(2, 3)]
    x("%%sql\nselect 1;\n\nselect nope from t", "runtime_error")
    assert "no such column: nope (statement in line 3)" == x.r.error["message"]
    for change in ("update points set x = 0", "delete from points", "drop table points"):
        x("%%sql\n" + change, "runtime_error")
        assert "'points' is a C++ variable" in x.r.error["message"]
    x("%%sql\ndrop table t; drop table copy")


def test_sql_into_cpp(x):
    x("%%sql best\nselect label, x as \"the x\", n, count(*) over () from points order by x desc")
    assert x.r.defined == ["best_row", "best"]
    assert x("std::string s; for (auto& b : best) s += b.label[0] + std::to_string(b.the_x + b.n.value_or(-1) + b.count_over); s") == '"a9.500000b4.500000a5.500000"'
    x("%%sql best\nselect 1 as x where 0")                       # defined again, with other fields
    assert "empty" in x.r.warnings[0] and x("best.size()") == "0"


def test_js(x):
    assert x("%%js\nlet total = points.reduce((s, p) => s + p.x, 0);\nconsole.log('hi', m[7], odd, up, pr);\ntotal") == 'hi seven [Infinity, -1e-300] 4 [1, "p"]\n7.5'
    assert x("%%js\nlet total = 1; const f = a => a / 2 / 1; class A { b() { return `${total}`; } }\n[new A().b(), f(3)]") == '["1", 1.5]'
    assert x("%%js\nclass A {}\nnew A()") == "A {}"               # let, const and class again
    assert x("%%js\nlet z = 1") == "" and x("%%js\n2n ** 70n") == "1180591620717411303424n"
    assert x("%%js\nPromise.resolve(7).then(a => a + 1)") == "8"
    for code, message in {"v.push(1)": "not extensible", "k = 5": "k is a C++ variable", "1;\nnull.a": "(line 2)", "let = 3 3": "(line 1)", "throw new RangeError('no')": "no"}.items():
        x("%%js\n" + code, "runtime_error")
        assert message in x.r.error["message"], x.r.error
    x("int mine = 2;")
    assert x("%%js\nlet mine = 'own'; mine") == '"own"' and x("mine") == "2"      # a name of its own


def test_lua(x):
    assert x("%%lua\nlocal s = 0\nfor _, p in ipairs(points) do s = s + p.x end\ncount = (count or 0) + 1\nprint(m[7], 'k'..k)\ns") == "seven\tk2.0\n7.5"
    assert x("%%lua\ncount") == "1" and x("%%lua\n{1, 'a', b = {2}}") == '{1, "a", b = {2}}'
    for code, message in {"k = 3": "k is a C++ variable", "x = 1\nerror('no')": "no (line 2)", "x = = 1": "(line 1)", "local t = {} t = t.a.b": "attempt to index"}.items():
        x("%%lua\n" + code, "runtime_error")
        assert message in x.r.error["message"], x.r.error


def test_results_into_cpp(x):
    x("%%js sq\nv.map(a => ({ a, half: a / 2, tag: a > 1 ? 'é' : null, xs: [a, [a]].flat() }))")
    assert x("sq[0].half + sq[0].xs.size() + sq[1].a + (sq[1].tag ? 100 : 0) + sq[0].tag->size()") == "6.5"
    x("%%lua cfg\nreturn {name = 'net', class = true, layers = {64, 32}, opt = {lr = 0.5}}")
    assert x("cfg.layers[1] * cfg.opt.lr + cfg.class_ + cfg.name.size()") == "20"
    x("%%js n\n6 * 7")
    assert x("n + 1") == "43" and x("%%lua\nn + 1") == "43"
    x("%%js bad\n[1, 'a']", "runtime_error")
    assert "mixes numbers and text" in x.r.error["message"]
    x("%%js bad\nlet q = 1", "runtime_error"), x("%%js class\n1", "runtime_error"), x("%%kotlin\n1", "runtime_error")


def test_plots_from_every_language(x):
    x("%%js\nplot(a => a * k, 0, 5)")
    assert x.rich[0].points[-1] == (5, 10)
    x("%%lua\nplot(function(a) return a * k end, 0, 5)")
    assert x.rich[0].points[-1] == (5, 10)
    x("%%lua\nplot(v)")
    assert x.rich[0].points == [(0, 3), (1, 1), (2, 2)]


def test_trial_crash_and_stop(x):
    x("%%lua\nn2 = 1"), x("%%sql\ncreate table keep(a)"), x("%%js\nvar j = 1")
    x("%%lua\nn2 = 2", trial=True), x("%%sql\ninsert into keep values (1)", trial=True), x("%%js j2\nj = 2", trial=True)
    x("%%lua\nn2 = 3; os.exit(3)", "crash")
    threading.Timer(0.3, x.s.interrupt).start()
    x("%%js\nj = 3; for (;;);", "interrupted")
    threading.Timer(0.3, x.s.interrupt).start()
    x("%%sql\ninsert into keep values (1);\nwith recursive c(n) as (select 1 union all select n + 1 from c) select count(*) from c", "interrupted")
    assert (x("%%lua\nn2"), x("%%js\nj"), x("%%sql\nselect count(*) from keep")) == ("1", "1", [(0,)])
    x("j2", "compile_error")
    x("%%sql\ndrop table keep")


def test_reset_ends_the_process():
    s = Session()
    s.execute("%%js\nvar a = 1")
    pid = s.worker.pid
    s.reset()
    assert s.execute("%%js\ntypeof a", on_display=lambda m, d: None).status == "ok"
    s.close()
    time.sleep(0.2)
    assert subprocess.run(["kill", "-0", str(pid)], capture_output=True).returncode


def test_many_rows(x):
    x("struct Row { int i; double d; std::string s; }; std::vector<Row> many; for (int i = 0; i < 100000; ++i) many.push_back({i, i * .5, std::to_string(i)});")
    x("%%sql all\nselect i, d, s from many order by i desc")
    assert x.rich[0].count == 100000 and len(x.rich[0].rows) == 100
    assert x("all.size() + all[0].i + all.back().d") == "199999"


def test_js_declarations():
    def same(a, b, own=()): assert as_vars(a) == (b, set(own))
    same("let a = 1, b = 2; { let c = 3; }", "var a = 1, b = 2; { let c = 3; }", ["a", "b"])
    same("for (let i = 0; i < 2; ++i) { const x = i; }", "for (let i = 0; i < 2; ++i) { const x = i; }")
    same("class A { b() {} }\nlet c = class B {}", "var A = class A { b() {} };\nvar c = class B {}", ["A", "c"])
    same("let s = 'let x'; // let y\n`let ${`a ${1}`} z`", "var s = 'let x'; // let y\n`let ${`a ${1}`} z`", ["s"])
    same("let r = /[/'] let/g, d = a / b / c", "var r = /[/'] let/g, d = a / b / c", ["r", "d"])
    same("o.let; o.class", "o.let; o.class")


def test_words_and_tables():
    assert words("a.b + [...c] 'x'..d") == {"a", "c", "x", "d"}
    t = Table(["<b>", "n"], [("<i>", None)], 1)
    assert "<i>" not in t.html() and "&lt;i&gt;" in t.html() and "NULL" in t.text() and "(1 row)" in t.text()
    assert as_cpp("a", [{"int": 1, "x y": None}, {"int": 2.5}])[0].startswith("struct a_row { double int_{}; std::optional<std::string> x_y; };")
