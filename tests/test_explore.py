"""Trying a range of values, and finding the input for a wanted result."""
import pytest
from ftlc_kernel import explore as X
from ftlc_kernel.engine import Session

BALL = """double angle = 45;
double speed = 30.0;
vector<double> xs{0}, ys{2};
double vx = speed * cos(angle / 57.3), vy = speed * sin(angle / 57.3);
while (ys.back() > 0) {
  vy -= .098;
  xs.push_back(xs.back() + vx / 100);
  ys.push_back(ys.back() + vy / 100);
}
stat("Distance", xs.back());
plot(xs, ys, "ball").xlabel("metres")"""


@pytest.fixture(scope="module")
def s():
    s = Session(flags=["-O0"])
    s.execute("int runs = 0; double k = 2;")
    yield s
    s.close()


# Emulated machines need much longer than the limits meant for people.
def sweep(s, code, name, *a, **k): return X.sweep(s, code, X.find(code, name, X.attempt(s, code, {}, "", 20)), *a, **{"seconds": 100, "each": 20, **k})
def seek(s, code, target): return X.seek(s, code, target, seconds=100, each=20)


def test_sweep(s):
    r = sweep(s, BALL, "angle")
    assert (r.lo, r.hi, len(r.good), r.planned) == (0, 90, 33, 33)
    family, distance = r.pictures()
    b = family.bundle()
    curves = b["application/vnd.ftlc.family+json"]["curves"]
    assert len(curves) == 33 and curves[0]["text"] == "0" and all(len(c["points"]) <= 160 for c in curves) and "metres" in b["image/svg+xml"]
    assert "Distance" in distance.svg() and distance.bundle()["application/vnd.ftlc.plot+json"]["pick"][-1] == "90"
    r = sweep(s, BALL, "speed", 1, 2, 5)
    assert [t for t, *_ in r.tried] == ["1.00", "1.25", "1.50", "1.75", "2.00"]
    assert r.text().split("\n")[0].startswith("speed | Distance | plot: lowest")


def test_sweep_leaves_the_session_alone(s):
    assert len(sweep(s, "int n = 2; runs += n; runs", "n").good) == 5
    assert s.inspect_state()["runs"] == "0" and "n" not in s.inspect_state()


def test_values_that_fail(s):
    r = sweep(s, "int n = 2; if (n == 1) throw std::runtime_error(\"one\"); 10 * n", "n")
    assert [o.status for *_, o in r.tried] == ["ok", "runtime_error", "ok", "ok", "ok"] and "one" in r.text()
    r = sweep(s, "int n = 1; while (n == 0) k += 1e-9; n", "n", each=3)
    assert [o.status for *_, o in r.tried] == ["slow", "ok", "ok"]


@pytest.mark.parametrize("code, name, texts", [
    ("double x = -0.5;\nx", "x", ["-1.0", "-0.5", "0.0"]), ("float x = 1.5f; x", "x", ["0.0f", "1.5f", "3.0f"]), ("unsigned x{4u}; x", "x", ["0u", "4u", "8u"]),
    ("double x = 2e3; x", "x", ["0.0", "2000.0", "4000.0"]), ("int x = 0; x", "x", ["-10", "0", "10"]), ('string a = "x = 7;"; // x = 8;\nint x = 3; x', "x", ["0", "3", "6"])])
def test_how_numbers_are_written(s, code, name, texts):
    r = sweep(s, code, name, count=3)
    assert [t for t, *_ in r.tried] == texts and len(r.good) == 3


@pytest.mark.parametrize("code, target, text, reached", [
    ("double x = 2.0; x * x", 9, "3.0", True), ("double x = 2.0; x * x", 1e6, "1000.0", True), ("double x = 2.0; x * x", -1, None, False), ("int n = 5; n * 3", 39, "13", True),
    ("int n = 0; n + 7", 40, "33", True), ("double y = 1; double x = 1.0; x * k", 0.5, "0.25", True), ("double x = 0.001; x * 2", 0.5, "0.25", True), ("int a = 1; for (int i = 0; i < 3; i++) a++; a", 9, "6", True)])
def test_seek(s, code, target, text, reached):
    f = seek(s, code, target)
    assert f.reached == reached and f.runs < 40
    if text: assert float(f.text) == float(text)


def test_seek_with_a_slider(s):
    code = 'auto monthly = slider("Each month", 0, 2000); double pot = 0; for (int m = 1; m <= 360; m++) pot = pot * 1.005 + monthly; stat("Total", "$" + group(pot));'
    f = seek(s, code, 1e6)
    assert (f.where.name, f.text, f.got, f.reached) == ("Each month", "996", 1000497, True) and f.runs <= 8
    assert seek(s, code, 1.1e6).runs <= 4                        # remembers the last search
    f = seek(s, code, 9e6)
    assert (f.text, f.reached) == ("2000", False)
    f = seek(s, BALL, 60)
    assert f.where.name == "angle" and abs(f.got - 60) < 1.5


def test_what_cannot_be_done(s):
    for code, message in {"int n = 5; 3": "changes this result", 'string a = "b"; a': "no number to aim at", "int n = 5; nope": "nope"}.items():
        with pytest.raises(ValueError, match=message): seek(s, code, 1)
    with pytest.raises(ValueError, match="it does for: n"): X.find("int n = 5; n", "m", X.attempt(s, "int n = 5; n", {}, ""))
    with pytest.raises(ValueError): X.Literal("x", 0, 4, "0x10")
    assert X.Literal("x", 2, 3, "1").put("x-1", "-4")[0] == "x- -4"
