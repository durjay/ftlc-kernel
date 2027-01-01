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


def test_own_names_win():
    s = Session()
    r = s.execute("struct Color { int r; }; Color c{3}; int hue = 4; if (c.r + hue != 7) throw 1;")
    s.close()
    assert r.status == "ok", r.error


# The same picture in each language gives the same drawing as in C++.
SAME = {
    "py": """class P:
    def __init__(self, x, y): self.x, self.y = x, y
ps = [P(0, 0), P(1, 1), P(2, 0)]
@animate(1, rate=10)
def draw(f):
    f.view(0, 4, 0, 2)
    f.field(3, 2, lambda i, j: i + j, 0, 3)
    f.circle(1, 1, .5); f.ring(1, 1, .5, "red"); f.rect(0, 0, 1, 1, "green 50%"); f.line(0, 0, 1, 1); f.arrow(0, 0, 1, 1, "#ff8800")
    f.path(ps); f.area([(0, 0), (1, 2)], hue(.3)); f.dots(ps); f.text(1, 1, "t < é"); f.trail(f.t, 1)""",
    "js": """const ps = [{x: 0, y: 0}, {x: 1, y: 1}, {x: 2, y: 0}];
animate(1, f => {
  f.view(0, 4, 0, 2);
  f.field(3, 2, (i, j) => i + j, 0, 3);
  f.circle(1, 1, .5); f.ring(1, 1, .5, "red"); f.rect(0, 0, 1, 1, "green 50%"); f.line(0, 0, 1, 1); f.arrow(0, 0, 1, 1, "#ff8800");
  f.path(ps); f.area([[0, 0], [1, 2]], hue(.3)); f.dots(ps); f.text(1, 1, "t < é"); f.trail(f.t, 1);
}, 10);""",
    "lua": """local ps = {{x = 0, y = 0}, {x = 1, y = 1}, {x = 2, y = 0}}
animate(1, function(f)
  f.view(0, 4, 0, 2)
  f.field(3, 2, function(i, j) return i + j end, 0, 3)
  f.circle(1, 1, .5) f:ring(1, 1, .5, "red") f.rect(0, 0, 1, 1, "green 50%") f.line(0, 0, 1, 1) f.arrow(0, 0, 1, 1, "#ff8800")
  f.path(ps) f.area({{0, 0}, {1, 2}}, hue(.3)) f.dots(ps) f.text(1, 1, "t < é") f.trail(f.t, 1)
end, 10)""",
}


def need(language):
    if language != "py": pytest.importorskip({"js": "quickjs", "lua": "lupa"}[language])


@pytest.mark.parametrize("language", SAME)
def test_same_drawing_in_every_language(s, language):
    need(language)
    a, = shown(s, ALL)
    b, = shown(s, f"%%{language}\n{SAME[language]}")
    assert (a.count, a.rate, a.view, a.starts) == (b.count, b.rate, b.view, b.starts)
    for k in range(a.count):
        for (p, x), (q, y) in zip(a.shapes(k), b.shapes(k), strict=True): assert (p, x) == (q, y), (k, p)


@pytest.mark.parametrize("language, code", [("py", "surface(lambda x, y: x * x + y, 0, 2, -1, 1, zlabel='h')"), ("js", "surface((x, y) => x * x + y, 0, 2, -1, 1, {zlabel: 'h'})"),
                                            ("lua", "surface(function(x, y) return x * x + y end, 0, 2, -1, 1, {zlabel = 'h'})")])
def test_surface_in_every_language(s, language, code):
    need(language)
    a, = shown(s, "surface([](double x, double y) { return x * x + y; }, 0, 2, -1, 1)")
    b, = shown(s, f"%%{language}\n{code}")
    assert (b.z, b.at, b.options) == (a.z, a.at, {"zlabel": "h"})


@pytest.mark.parametrize("language, code", [("py", "surface([[1, 2, 3], [4, 5, None]])"), ("js", "surface([[1, 2, 3], [4, 5, NaN]])"), ("lua", "surface({{1, 2, 3}, {4, 5, 0/0}})")])
def test_rows_in_every_language(s, language, code):
    need(language)
    a, = shown(s, f"%%{language}\n{code}")
    assert (a.nx, a.ny, a.lo, a.hi) == (3, 2, 1, 5)


@pytest.mark.parametrize("language, code", [("py", "def d(f):\n    if f.t >= 1: raise ValueError('here')\n    f.circle(0, 0, 1)\nanimate(2, d)"), ("js", "animate(2, f => { if (f.t >= 1) throw Error('here'); f.circle(0, 0, 1); })"),
                                            ("lua", "animate(2, function(f) if f.t >= 1 then error('here') end f.circle(0, 0, 1) end)")])
def test_errors_in_every_language(s, language, code):
    need(language)
    got = []
    r = s.execute(f"%%{language}\n{code}", on_rich=got.append)
    assert r.status == "runtime_error" and "here" in r.error["message"], r.error
    assert got[0].count == 30 and got[0].planned == 60


@pytest.mark.parametrize("language, code", [("py", "animate(1, lambda f: f.circle(0, 0, 1, 'blu'))"), ("js", "animate(1, f => f.circle(0, 0, 1, 'blu'))"), ("lua", "animate(1, function(f) f.circle(0, 0, 1, 'blu') end)")])
def test_wrong_color_in_every_language(s, language, code):
    need(language)
    r = s.execute(f"%%{language}\n{code}")
    assert r.status == "runtime_error" and "no color 'blu'" in r.error["message"], r.error


def test_plot_says_what_is_wrong_in_javascript(s):
    need("js")
    assert "as many x values as y values" in s.execute("%%js\nplot([1, 2], [1])").error["message"]


def test_the_same_colors_everywhere():
    """A still picture and JupyterLab color heights alike."""
    from pathlib import Path
    from ftlc_kernel import scene
    js = (Path(scene.__file__).parent / "labextension/static/views.js").read_text()
    colors = re.findall("#([0-9a-f]{6})", re.search(r"const RAMP = \[(.*?)\]", js)[1])
    assert [tuple(bytes.fromhex(c)) for c in colors] == scene.RAMP


def test_other_names_of_colors(s):
    from ftlc_kernel import frame
    text = (__import__("pathlib").Path(frame.__file__).parent / "scene.hpp").read_text()
    assert dict(re.findall(r'\{"(\w+)", "([#\w]+)"\}', text)) == frame.ALSO
    assert frame.color("purple 50%") == frame.color("violet 50%") and frame.color("white") == 127 << 24 | 0xffffff
    got = []
    r = s.execute('animate(.1, [](Frame& f) { f.circle(0, 0, 1, "purple"), f.circle(0, 0, 1, "violet"), f.circle(0, 0, 1, "grey 50%"), f.circle(0, 0, 1, "white"); });', on_rich=got.append)
    assert r.status == "ok", r.error
    a = [w[:4] for _, w in got[0].shapes(0)]
    assert a[0] == a[1] and [int.from_bytes(x, "little") for x in a[1:]] == [frame.color(c) for c in ("violet", "muted 50%", "white")]
