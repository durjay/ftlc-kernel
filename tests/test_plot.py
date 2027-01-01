import math, re
import xml.etree.ElementTree as ET
from array import array
import pytest
from ftlc_kernel.engine import Session
from ftlc_kernel.plot import Plot, labels, ticks


@pytest.fixture
def run():
    s = Session()

    def go(code, cell_id="", status="ok"):
        got = []
        r = s.execute(code, cell_id=cell_id, on_rich=got.append)
        assert r.status == status, (r.status, r.error, r.diagnostics)
        for p in got: ET.fromstring(p.svg())
        return got if len(got) != 1 else got[0]
    go.session = s
    yield go
    s.close()


def of(points, kind="data", before=None):
    return Plot(f"application/x-jup-plot;{kind};{len(points)}", array("d", [v for p in points for v in p]).tobytes(), before)


def test_curves(run):
    p = run("plot([](double x) { return sin(x * 5.9) * exp(-x / 3); })")
    assert p.count == 1001 and p.points[0] == (0, 0) and p.points[-1][0] == 10
    assert p.points[100][1] == pytest.approx(math.sin(5.9) * math.exp(-1 / 3))
    assert run("plot(sin, 0, 1)").points[-1] == (1, math.sin(1))
    assert run("plot([](double x) { return std::sqrt(x); }, -5, 5)")._x() == (-5, 5)
    assert len(run("void wave(int k) { plot([=](double x) { return x * k; }); }\nwave(1); wave(2);")) == 2
    assert run("wave(3)").points[-1] == (10, 30)              # from a later cell


def test_data(run):
    assert run("std::vector<int> v{3, 1, 4}; plot(v);").points == [(0, 3), (1, 1), (2, 4)]
    assert run("float a[] = {1, 2}; plot(a, v | std::views::take(2))".replace("float", "#include <ranges>\nfloat")).points == [(1, 3), (2, 1)]
    run("plot(a, v)", status="runtime_error")
    run("plot(std::vector<std::string>{})", status="compile_error")
    assert not run("plot(std::vector<double>{})").good
    p = run("std::vector<double> big(1000000); big[500000] = 7; big[3] = -7; plot(big)")
    assert p.count == 1000000 and len(p.points) == 2000 and (500000, 7) in p.points and (3, -7) in p.points


def test_plots_do_not_pile_up(run):
    for k in range(4): run(f"plot(sin, 0, {k + 1}); plot([](double x) {{ return x * {k}; }});")
    assert not run.session.kept_code


def test_a_name_of_the_session_wins(run):
    run("int plot = 4; plot += 1;")
    assert run("jup::plot(std::vector{plot})").points == [(0, 5)]


def test_the_curve_before(run):
    a = run("plot([](double x) { return x; })", "c")
    b = run("plot([](double x) { return x * 2; })", "c")
    assert a.before is None and b.before is a and ">before<" in b.svg()
    assert run("plot([](double x) { return x * 2; })", "c").before is a       # nothing changed
    assert run("plot([](double x) { return x * 2; }, 0, 5)", "c").before is None
    assert run("plot([](double x) { return x; }, 0, 5)", "other").before is None
    trials = []
    for k in (3, 4): run.session.execute(f"plot([](double x) {{ return x * {k}; }}, 0, 5)", cell_id="c", on_rich=trials.append, trial=True)
    assert [p.before.points[-1] for p in trials] == [(5, 10)] * 2             # both against the last real run
    run.session.reset()
    assert run("plot([](double x) { return x; }, 0, 5)", "c").before is None


def test_axes():
    assert labels(ticks(-0.8, 1.02, 5)) == ["-0.5", "0", "0.5", "1.0"]
    assert labels(ticks(0, 1e9, 2)) == ["0", "5.0e8", "1.0e9"]
    assert ticks(0, 2, 10, whole=True) == [0, 1, 2]


@pytest.mark.parametrize("points", [[], [(0, 0)], [(5, 7)], [(0, math.nan)], [(0, 1), (1, math.inf), (2, 1)], [(0, 1e308), (1, -1e308)], [(0, 7e307), (1, -7e307)],
                                    [(0, 5e-324), (1, 0)], [(1e15, 1), (1e15 + 1, 1 + 1e-15)], [(3, 1), (1, 2), (2, 0)]])
@pytest.mark.parametrize("kind", ["data", "curve", "list"])
def test_odd_values(points, kind):
    p = of(points, kind)
    ET.fromstring(p.svg())
    assert not re.search(r'="[^"]*\b(nan|inf)\b', p.svg()) and p.text()


def test_no_background_of_others():
    """VS Code would paint it white, also in a dark theme."""
    s, got = Session(), []
    try: s.execute("plot({1, 2}); surface([](double x, double y) { return x * y; }); animate(1, [](Frame& f) { f.circle(0, 0, 1); });", on_rich=got.append)
    finally: s.close()
    assert len(got) == 3 and all('style="background:none"' in x.bundle()["image/svg+xml"].split(">")[0] for x in got)


def test_values_in_braces(run):
    assert "Oslo: 12, Rome: 19.5" in run('bars({"Oslo", "Rome"}, {12, 19.5})').text()
    assert "Oslo: 1, Rome: 2" in run('vector<int> n{1, 2}; bars({"Oslo", "Rome"}, n)').text()
    assert run("bars({3, 1, 2})").count == 3 and run("plot({3, 1, 2})").points == [(0, 3), (1, 1), (2, 2)]
    assert run("plot({0, 1, 5}, {3, 1, 2.5})").points == [(0, 3), (1, 1), (5, 2.5)]


def test_what_is_drawn_says_how_much():
    """A veil only down to a zero that can be seen, and values above the bars only where all have room."""
    def svg(kind, ys): return Plot(f"x;{kind};{len(ys)};0", array("d", [v for p in enumerate(ys) for v in p]).tobytes()).svg()
    assert "url(#veil" in svg("curve", [-1, 2, 1]) and "url(#veil" not in svg("curve", [5, 6, 5.5]) and "url(#veil" not in svg("data", [-1, 2, 1])
    few, many = svg("bars", [12, 1234.5, -7]), svg("bars", [100 + k for k in range(60)])
    assert ">1,234<" in few or ">1,235<" in few or ">1,234.5<" in few
    assert ">-7<" in few and few.count("H624") == 1 and ">117<" not in many and many.count("H624") > 3
    for s in (few, many, svg("curve", [-1, 2, 1])): ET.fromstring(s)
