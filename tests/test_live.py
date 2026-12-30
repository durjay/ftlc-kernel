"""Runs nobody asked for, sliders, bars and the names that need no std::."""
import pytest
from ftlc_kernel.engine import Session


class Cells:
    def __init__(self, s): self.s = s

    def __call__(self, id, code, **k):
        self.rich, self.text = [], []
        r = self.s.execute(code, lambda n, t: self.text.append(t), lambda m, d: self.text.append(d.decode()), on_rich=self.rich.append, cell_id=id, **k)
        self.out = "".join(self.text) + "\n".join(x.text() for x in self.rich)
        return r


@pytest.fixture
def cells():
    s = Session(flags=["-O0"])
    yield Cells(s)
    s.close()


def ok(r):
    assert r.status == "ok", (r.error, r.diagnostics)
    return r


def test_who_uses_what(cells):
    ok(cells("a", "int x = 1;"))
    ok(cells("b", "int y = x + 1; y"))
    ok(cells("c", "y * 10"))
    assert ok(cells("a", "int x = 5;", auto=True)).stale == ["b"]
    assert ok(cells("b", "int y = x + 1; y", auto=True)).stale == ["c"]
    assert not ok(cells("c", "y * 10", auto=True)).stale and cells.out == "60"
    assert not ok(cells("a", "int x = 7;", trial=True)).stale


@pytest.mark.parametrize("code, changes", [
    ("v.push_back(2);", "v"), ("bump();", "n"), ("for (auto& x : v) x++;", "v"), ("n = 4;", "n"), ("int m = 0; m += n; bump(); m", "n"),
    ("twice() + v.size()", ""), ("for (auto x : v) std::cout << x;", ""), ("int m = n; m++; m", ""), ("auto w = v; w.push_back(3); w", ""), ("std::sort(v.begin(), v.end());", "v"),
    ("srt();", "v"), ("vector<int> w; std::copy(v.begin(), v.end(), back_inserter(w)); w", ""), ("int w[] = {5}; std::copy(w, w + 1, v.begin());", "v")])
def test_automatic_runs_leave_other_cells_alone(cells, code, changes):
    ok(cells("v", "std::vector<int> v{1}; int n = 0; void bump() { n++; } int twice() { return n * 2; } void srt() { std::reverse(v.begin(), v.end()); }"))
    r = ok(cells("new", code, auto=True))
    assert bool(r.held) == bool(changes) and f"'{changes}'" in (r.held or "''")
    ok(cells("see", "v.size() * 10 + n"))
    assert cells.out == "10"


def test_a_change_is_made_once_for_each_run_of_the_other_cell(cells):
    ok(cells("v", "std::vector<int> v{1};"))
    ok(cells("p", "v.push_back(2); v"))
    assert ok(cells("p", "v.push_back(3); v", auto=True)).held and cells.out == "[1, 2, 3]"
    assert "p" in ok(cells("v", "std::vector<int> v{9};", auto=True)).stale
    assert not ok(cells("p", "v.push_back(3); v", auto=True)).held and cells.out == "[9, 3]"
    assert ok(cells("p", "v.push_back(4); v", auto=True)).held
    ok(cells("see", "v"))
    assert cells.out == "[9, 3]"


def test_slider(cells):
    code = 'auto n = slider("How \\"many\\"", 1, 20); auto d = slider("d", 0.5, 1.5, 1); stat("Sum", n + d);'
    ok(cells("s", code))
    assert "Sum: 2" in cells.out
    ok(cells("s", code, inputs={'How "many"': 7}, trial=True))
    assert "Sum: 8" in cells.out
    ok(cells("s", code))
    assert "Sum: 2" in cells.out                                  # a trial is forgotten
    ok(cells("s", code, inputs={'How "many"': 99}))
    ok(cells("s", code))
    assert "Sum: 21" in cells.out                                 # kept, and never outside its range
    ok(cells("t", "n"))
    assert cells.out == "20"


def test_figures(cells):
    ok(cells("b", 'bars(vector<string>{"a<b", "c"}, vector{3, -1}).title("T & U").xlabel("x").ylabel("y").height(200)'))
    svg = cells.rich[0].bundle()["image/svg+xml"]
    assert "a&lt;b" in svg and "T &amp; U" in svg and 'height="200"' in svg and "a<b: 3, c: -1" in cells.out
    ok(cells("p", 'auto p = plot(vector{1, 2, 4}, "Savings"); p.xlabel("years"); 1'))
    assert not cells.rich                                         # a variable is drawn when it is shown
    ok(cells("q", "p"))
    assert len(cells.rich) == 1 and "years" in cells.rich[0].svg() and "Savings" in cells.rich[0].svg()
    r = cells("e", "plot(vector{1, 2}, vector{1})")
    assert r.status == "runtime_error" and not cells.rich
    ok(cells("t", "struct P { int a; string b; }; vector<P> ps(1000, P{1, \"x\"}); ps"))
    assert "1,000" in cells.rich[0].bundle()["text/html"] and cells.rich[0].text().startswith("a")


def test_names_without_std(cells):
    ok(cells("a", 'vector<string> v{"b", "a"}; map<string, int> m; sort(v.begin(), v.end()); for (auto& s : v) cout << s << endl;'))
    assert cells.out == "a\nb\n"
    ok(cells("b", "struct A { vector<int> v; optional<int> o; }; auto p = make_unique<A>(); p->v.push_back(cos(0)); p->v"))
    ok(cells("c", "int count = 3; int max = 4; count + max"))
    assert cells.out == "7"
    ok(cells("d", 'string group = "mine"; double slider(int x) { return x; } group + to_string(int(slider(2)))'))
    assert cells.out == '"mine2"'
    r = cells("e", "no_such_name")
    assert r.status == "compile_error" and "no_such_name" in r.error["message"]
    ok(cells("f", "int vector = 3; int endl = 1; vector"))         # cell b goes on meaning std::vector
    assert cells.out == "3"
    ok(cells("g", "A{}.v.size() + p->v.size() + vector"))
    assert cells.out == "4"


def test_c(cells):
    ok(cells("a", '%%c\n// C, not C++\nint sq(int x) { return x * x; }\nint *p = malloc(4), class = 2;\n*p = sq(7);\nprintf("%d\\n", *p);\n*p + class // the sum'))
    assert cells.out == "49\n51\n"
    ok(cells("a", '%%c\n#include <stdio.h>\nint main(void) { puts("main"); return 0; }'))
    assert cells.out == "main\n"
    r = cells("a", "%%c\nint x = 1;\nx = y;")
    assert r.status == "compile_error" and r.diagnostics[0]["line"] == 3
    r = cells("a", "%%c\nint *p = 0;\n*p = 1;")
    assert r.status == "crash"
    assert cells("a", "%%c\nint f( {").status in ("compile_error", "incomplete")
    ok(cells("b", "int still = 1; still"))


def test_sql_tables_in_javascript_and_lua(cells):
    pytest.importorskip("quickjs"), pytest.importorskip("lupa")
    ok(cells("d", "struct R { int h; double t; }; std::vector<R> rs{{1, 2}, {1, 4}, {2, 5}};"))
    ok(cells("q", "%%sql\ncreate table by_h as select h, avg(t) as t from rs group by h"))
    ok(cells("j", "%%js\nbars(by_h.map(r => r.h), by_h.map(r => r.t))"))
    assert cells.rich[0].points == [(1, 3), (2, 5)]
    ok(cells("l", "%%lua\n#by_h"))
    assert cells.out == "2"
    assert ok(cells("d", "struct R { int h; double t; }; std::vector<R> rs{{3, 2}};")).stale == ["q"]
    assert sorted(ok(cells("q", "%%sql\ncreate table by_h as select h, avg(t) as t from rs group by h", auto=True)).stale) == ["j", "l"]
    assert ok(cells("i", "%%sql\ninsert into by_h values (9, 9)", auto=True)).held
    ok(cells("l", "%%lua\n#by_h"))
    assert cells.out == "1"


@pytest.mark.parametrize("type", ["std::map<int, double>", "std::set<long>", "std::multimap<char, std::string>"])
def test_a_quick_trial_reads_data_with_another_layout(type):
    """FTLC lays out maps and sets with number keys in another way at -O0, where trials compile."""
    s, text = Session(), []
    try:
        assert s.execute(f"#include <map>\n#include <set>\n{type} m; int n = 1;").status == "ok"
        s.quick = True
        for i in range(2):
            r = s.execute(f"n = {i + 5}; std::cout << m.size() + n;", lambda n, t: text.append(t), trial=True)
            assert r.status == "ok", r.error
        assert "".join(text) == "56" and s.bound == {"m"} and s.quick
        r = s.execute("n", on_display=lambda m, d: text.append(d.decode()), trial=True)
        assert text[-1] == "1" and s.level[-1] == "-O0"        # cells without it stay quick
    finally: s.close()
