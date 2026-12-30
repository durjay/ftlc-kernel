import base64, re, zlib
from xml.dom import minidom
import pytest
from ftlc_kernel.engine import Session


@pytest.fixture(scope="module")
def s():
    s = Session()
    yield s
    s.close()


def shown(s, code, status="ok"):
    got = []
    r = s.execute(code, on_rich=got.append)
    assert r.status == status, r.error
    for g in got: minidom.parseString(g.bundle()["image/svg+xml"])
    return got


def test_surface_of_a_function(s):
    p, = shown(s, "surface([](double x, double y) { return x * x + y; }, 0, 2, -1, 1)")
    assert (p.nx, p.ny, p.lo, p.hi) == (121, 121, -1, 5)
    assert "lowest z -1 at (0, -1), highest z 5 at (2, 1)" in p.text()


def test_surface_of_rows(s):
    p, = shown(s, 'surface(vector<vector<int>>{{1, 2, 3}, {4, 5, 6}}).title("a < b").zlabel("height");')
    assert list(p.z) == [1, 2, 3, 4, 5, 6] and p.options == {"title": "a < b", "zlabel": "height"}
    assert p.bundle()["application/vnd.ftlc.surface+json"]["nx"] == 3


@pytest.mark.parametrize("code, message", [("surface(vector<vector<int>>{{1, 2}, {3}})", "different lengths"), ("surface(vector<vector<int>>{{1, 2}})", "at least 2 rows"),
                                           ("animate(0, [](Frame&) {});", "0 to 600"), ("animate(1, [](Frame& f) { f.view(1, 0, 0, 1); });", "x1 must be more")])
def test_mistakes(s, code, message):
    r = s.execute(code)
    assert r.status == "runtime_error" and message in r.error["message"]


def test_surface_with_gaps_and_without_height(s):
    p, = shown(s, "surface([](double x, double y) { return sqrt(x); })")
    assert p.lo == 0 and "no" not in p.text(0)
    p, = shown(s, "surface([](double, double) { return 2; })")
    assert p.lo == p.hi == 2
    p, = shown(s, "surface([](double, double) { return NAN; })")
    assert p.text() == "surface without a finite value"


def test_large_data_is_thinned(s):
    p, = shown(s, "vector<vector<float>> big(500, vector<float>(700)); big[499][699] = 9; surface(big)")
    d = p.bundle()["application/vnd.ftlc.surface+json"]
    assert (d["nx"], d["ny"]) == (121, 121) and p.hi == 9 and len(base64.b64decode(d["z"])) == 4 * 121 * 121


ALL = """struct P { double x, y; }; vector<P> ps{{0, 0}, {1, 1}, {2, 0}}; vector<pair<int, int>> qs{{0, 0}, {1, 2}};
animate(1, [&](Frame& f) {
  f.view(0, 4, 0, 2);
  f.field(3, 2, [&](long i, long j) { return i + j; }, 0, 3);
  f.circle(1, 1, .5), f.ring(1, 1, .5, "red"), f.rect(0, 0, 1, 1, Color("green") % .5), f.line(0, 0, 1, 1), f.arrow(0, 0, 1, 1, "#ff8800");
  f.path(ps), f.area(qs, hue(.3)), f.dots(ps), f.text(1, 1, "t < é"), f.trail(f.t, 1);
}, 10);"""


def test_every_shape(s):
    a, = shown(s, ALL)
    assert (a.count, a.rate, a.view, a.high) == (10, 10, (0, 4, 0, 2), 320)
    assert [op for op, _ in a.shapes(9)] == [10, 1, 2, 3, 4, 5, 4, 6, 7, 8, 9]
    assert "circle at (1, 1) r 0.5" in a.text() and '"t < é" at (1, 1)' not in a.text().split("\n")[0]
    d = a.bundle()["application/vnd.ftlc.animation+json"]
    assert zlib.decompress(base64.b64decode(d["data"])) == a.words


def test_state_goes_on_from_picture_to_picture(s):
    a, = shown(s, "int n = 0; animate(1, [&](Frame& f) { f.circle(++n, 0, 1); }, 5); n")
    assert re.findall(r"circle at \((\d)", a.text()) == ["1", "2", "3", "4", "5"]


def test_what_was_drawn_before_an_error_is_there(s):
    a, = shown(s, 'animate(2, [](Frame& f) { if (f.t >= 1) throw runtime_error("here"); f.circle(0, 0, 1); });', "runtime_error")
    assert a.count == 30 and "it stops there, 2 s were asked for" in a.text()


def test_too_many_dots(s):
    a, = shown(s, "vector<pair<float, float>> many(50000); animate(3, [&](Frame& f) { f.dots(many); });")
    assert len(a.words) <= 12 << 20 and a.left_out == 2 and a.rate == 15 and (a.count, a.planned) == (45, 45)
    assert "one picture in 2" in a.text() and "stops" not in a.text() and [op for op, _ in a.shapes(44)] == [7]


def test_own_names_win(s):
    r = s.execute("struct Color { int r; }; Color c{3}; int hue = 4; if (c.r + hue != 7) throw 1;")
    assert r.status == "ok", r.error
