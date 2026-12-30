"""Cells in Python."""
import threading, time
import pytest
from ftlc_kernel.engine import Session


@pytest.fixture(scope="module")
def session():
    s = Session(flags=["-O0"])
    assert s.execute('struct Ride { int hour; double tip; }; std::vector<Ride> rides{{1, 2}, {1, 4}, {2, 5}}; double k = 2; std::map<int, std::string> m{{7, "x"}};').status == "ok"
    yield s
    s.close()


@pytest.fixture
def x(session):
    def go(code, status="ok", **kw):
        out, go.rich = [], []
        r = go.r = session.execute(code, lambda n, t: out.append(t), lambda m, d: out.append(d.decode(errors="replace")), on_rich=go.rich.append, **kw)
        assert r.status == status, (r.status, r.error, r.diagnostics)
        return r.error["message"] if r.error else "".join(out)
    return go


def test_reads_cpp(x):
    assert x("%%py\nsum(r.tip for r in rides) * k, rides[0]['hour'], m") == "(22.0, 1, {7: 'x'})"
    assert x("%%python\nrides.append(1); k = k + 1; k") == "3.0" and x("k") == "2"      # copies; k is now a variable of Python
    assert x("%%py\nlen(rides), k") == "(3, 3.0)"
    x("%%py\ndel k")
    assert "there are hour, tip" in x("%%py\nrides[0].nope", "runtime_error")


def test_values_and_output(x):
    assert x("%%py\nprint('a', end=''); print('b')\n3") == "ab\n3" and x("%%py\n3;") == "" and x("%%py\nNone") == ""
    assert x("%%py\nimport asyncio\nawait asyncio.sleep(0)\n'done'") == "'done'"
    x("%%py\nfrom dataclasses import dataclass\n@dataclass\nclass P:\n    n: int\n    s: str")
    assert x("%%py\nimport pickle\npickle.loads(pickle.dumps(P(1, 'z')))") == "P(n=1, s='z')"
    x("%%py\nclass H:\n    def _repr_html_(self): return '<b>1</b>'\n    def __repr__(self): return 'one'\nH()")
    assert x.rich[0].bundle() == {"text/html": "<b>1</b>", "text/plain": "one"}
    x("%%py\nplot(lambda t: 1 / t, 0, 3)\nbars(['a', 'b'], [1, 2])\nplot([1, 2], [3, 4])\nplot(range(3))")
    assert [p.count for p in x.rich] == [1001, 2, 2, 3]
    assert x("%%py\nprint = 3\nprint") == "3"
    x("%%py\ndel print\nprint(1)")


def test_errors_say_where(x):
    assert x("%%py\ndef f(x):\n    return 1 / x\n\nf(0)", "runtime_error") == "division by zero (line 2, called from line 4)"
    assert x("%%py\nf(0)", "runtime_error") == "division by zero (line 1, in f() of another cell, line 2)"
    assert x("%%py\n1\nx = (", "runtime_error").endswith("(line 2)")
    assert "exit(3)" in x("%%py\nexit(3)", "runtime_error") and "input" in x("%%py\ninput()", "runtime_error")
    assert x("%%py\ndone = 1\nnope", "runtime_error") and x("%%py\ndone") == "1"


def test_into_cpp(x):
    x("%%py ps\n[{'n': i, 's': str(i)} for i in range(3)]")
    assert x("ps[2].s + std::to_string(ps.size())") == '"23"'
    assert x("%%py pair\n(1, 2.5)") == "(1, 2.5)" and x("pair") == "[1, 2.5]"
    assert "no C++ type" in x("%%py bad\nlambda: 1", "runtime_error")
    assert "no value" in x("%%py bad\npass", "runtime_error")


def test_sql_tables(x):
    x("%%sql\ncreate table by_hour as select hour, sum(tip) as s from rides group by hour")
    assert x("%%py\n[r.s for r in by_hour]") == "[6.0, 5.0]"


def test_trial_and_dependents(x):
    x("%%py\nn = 1", cell_id="a")
    assert x("%%py\nn * 10", cell_id="b") == "10"
    assert x("%%py\nn = 5\nn", cell_id="a", trial=True) == "5" and x("%%py\nn") == "1"
    x("%%py\nn = 7", cell_id="a", auto=True)
    assert x.r.stale == ["b"]


def test_stop_and_crash(session, x):
    x("%%py\nkept = 1")
    def stop(code):
        threading.Timer(0.4, session.interrupt).start()
        t = time.monotonic()
        x(code, "interrupted")
        return time.monotonic() - t
    assert stop("%%py\nimport time\nkept = 2\nwhile True: time.sleep(0.01)") < 1.5
    assert x("%%py\nkept") == "2"                                 # nothing is lost
    assert stop("%%py\nwhile True:\n    try:\n        while True: time.sleep(0.01)\n    except KeyboardInterrupt: pass") < 4
    assert "not defined" in x("%%py\nkept", "runtime_error")
    x("%%py\nimport os\nos.abort()", "crash")
    assert x("%%py\n1") == "1" and x("k") == "2"


def test_numpy_and_pandas(x):
    pytest.importorskip("numpy"), pytest.importorskip("pandas")
    x("%%py\nimport numpy as np, pandas as pd\na = np.random.rand(500, 500); b = a @ a")
    assert x("%%py\n(a @ b).shape") == "(500, 500)"
    x("%%py arr\nnp.arange(3) * 1.5")
    assert x("arr") == "[0, 1.5, 3]"
    x("%%py by\npd.DataFrame(rides).groupby('hour', as_index=False).tip.mean()")
    assert "<table" in x.rich[0].bundle()["text/html"] and x("by[1].tip") == "5"
    x("%%py gaps\npd.DataFrame({'a': [1, None], 'b': ['x', None]})")
    assert x("gaps[1].a.has_value() || gaps[1].b.has_value()") == "false"


def test_matplotlib(session):
    pytest.importorskip("matplotlib")
    got = []
    r = session.execute("%%py\nimport matplotlib.pyplot as plt\nplt.plot([1, 2])\nplt.show()", None, lambda m, d: got.append((m, d[:4])))
    assert r.status == "ok" and got == [("image/png", b"\x89PNG")]
