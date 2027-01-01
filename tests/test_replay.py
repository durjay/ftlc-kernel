"""Replay: every step of a cell, written down in one trial run."""
import pytest
from ftlc_kernel import replay
from ftlc_kernel.engine import Session


@pytest.fixture(scope="module")
def s():
    s = Session()
    assert s.execute("int total = 5; vector<int> w{3, 1, 2};").status == "ok"
    yield s
    s.close()


def steps(r): return [(r.sites[k].line, dict(zip(r.sites[k].names, v))) for k, v in r.steps]


def test_a_loop(s):
    r = replay.record(s, "int n = 6, steps = 0;\nwhile (n != 1) {\n  if (n % 2 == 0) n = n / 2;\n  else n = 3 * n + 1;\n  steps++;\n}")
    got = steps(r)
    assert got[:4] == [(1, dict(n=6, steps=0)), (3, dict(n=3)), (5, dict(steps=1)), (4, dict(n=10))] and len(got) == 17 and r.status == "ok"
    d = r.as_dict()
    assert d["steps"] == 17 and [(x["line"], x["names"], len(x["at"])) for x in d["lines"]] == [(1, ["n", "steps"], 1), (3, ["n"], 6), (4, ["n"], 2), (5, ["steps"], 8)]
    assert "17 steps" in r.text("x") and "line 3: n 6x, from 1 to 8, last 1" in r.text("a\nb\nc")
    assert "n" not in s.inspect_state()


# What the cell prints must stay the same, and FTLC has to take every call.
SAME = {
    "functions": ("int fact(int n) { if (n < 2) return 1; int r = n * fact(n - 1); return r; }\ncout << fact(5);", [(1, dict(n=5)), (1, dict(r=2))]),
    "lambdas": ("auto f = [k = 3](double y) mutable { k += 1; double z = y * k; return z; };\ncout << f(2.5) << f(1); auto g = [] { int i = 1; i = 2; return i; }; cout << g();", [(1, dict(y=2.5)), (1, dict(k=5)), (2, dict(i=2))]),
    "classes": ("struct P { int x = 0; void move(int d) { x += d; } int get() const { return x; } };\nP p; p.move(4);\nP q{.x = 9}; q.x--; cout << p.x << q.get();", [(1, dict(d=4)), (1, dict(x=4)), (3, {"q.x": 8})]),
    "loops": ("for (int i = 0; i < 3; ++i) for (int j = i; j--;) if (j) cout << i << j; else cout << '-';\nfor (auto& x : w) x *= 2;\nmap<string, int> m{{\"a\", 1}}; for (auto& [k, v] : m) v++; cout << m[\"a\"] << w[0];",
              [(1, dict(i=2)), (1, dict(j=0)), (2, dict(x=6)), (3, dict(k="a", v=1)), (3, dict(v=2))]),
    "do and switch": ("int k = 9; do k--; while (k > 5);\nswitch (k) { case 5: k = 1; [[fallthrough]]; default: k += 2; break; }\nswitch (k) case 3: k = 8; cout << k;", [(1, dict(k=5)), (2, dict(k=1)), (2, dict(k=3))]),
    "try": ("int k = 0; try { k = 5; throw 1; } catch (int e) { k = e; } catch (...) { k = -1; }\ncout << k;", [(1, dict(k=5)), (1, dict(k=1))]),
    "arrays": ("int a[3] = {1, 2, 3}; a[1] = 7; a[0]++; ++a[2]; swap(a[0], a[1]); int i = 0; a[i++] = 4; a[2] >>= 1; a[2] <<= 2; cout << a[0] << a[1] << a[2] << i;", [(1, {"a[1]": 7}), (1, {"a[2]": 4}), (1, {"a[2]": 2}), (1, {"a[2]": 8})]),
    "constexpr": ("constexpr int sq(int x) { int y = x * x; return y; }\nstatic_assert(sq(3) == 9);\ntemplate <class T> T twice(T v) { v += v; return v; }\ncout << twice(string(\"ab\")) << twice(sq(2));", [(3, dict(v="ab")), (3, dict(v="abab")), (3, dict(v=8))]),
    "containers": ("vector<int> v; v.push_back(3); v.push_back(1); sort(v.begin(), v.end());\nstack<int> st; st.push(2); string t = \"x\"; t += \"y\"; cout << v[0] << st.top() << t;", [(1, dict(v="[]")), (1, dict(v="[1, 3]")), (2, dict(t="xy"))]),
    "no value yet": ("int x; double* p; x = 3; bool b = x > 2; char c = 'q'; unsigned long long big = -1; cout << x << b << c << big;", [(1, dict(x=3)), (1, dict(b="true")), (1, dict(c="'q'")), (1, dict(big="18446744073709551615"))]),
    "if with a variable": ("if (int z = 4; z > 3) { z += 1; cout << z; } else if (z) cout << 1; else { cout << 2; }\nif (true) ; else cout << 3;", [(1, dict(z=5))]),
    "preprocessor": ("#include <map>\n#define ADD(x) \\\n  (x + 1)\n#if 1\nint a = ADD(2);\n#endif\n// int b = 3;\nint c = a; cout << c /* a = 4 */;", [(8, dict(c=3))]),
    "requires": ("template <class T> concept Adds = requires(T a) { a + a; a += a; };\ntemplate <Adds T> auto dbl(T a) -> decltype(a + a) { auto r = a + a; return r; }\ncout << dbl(4);", [(2, dict(a=4)), (2, dict(r=8))]),
    "session": ("total += 3; w.push_back(9); cout << total << w.size();", [(1, dict(total=8)), (1, dict(w="[3, 1, 2, 9]"))]),
    "namespaces": ("namespace geo { int sides = 3; int more(int n) { sides += n; return sides; } }\nenum class E { a, b }; E e = E::a; e = E::b; cout << geo::more(2);", [(1, dict(n=2)), (1, dict(sides=5))]),
}


@pytest.mark.parametrize("name", SAME)
def test_the_cell_does_what_it_did(s, name):
    code, want = SAME[name]
    plain, traced = [], []
    r = s.execute(code, lambda n, t: plain.append(t), trial=True)
    assert r.status == "ok", r.error
    made, *_ = replay.instrument(code, first='__jrec::open("", 1ul, 1ul); ')
    r = s.execute(made, lambda n, t: traced.append(t), trial=True)
    assert r.status == "ok", (r.error, made)
    assert "".join(traced) == "".join(plain) and made.count("\n") == code.count("\n")
    got = steps(replay.record(s, code))
    at = 0
    for line, values in want:                                # a step may say more, such as all of `a` after `a[1] = 7`
        hit = next((k for k in range(at, len(got)) if got[k][0] == line and values.items() <= got[k][1].items()), None)
        assert hit is not None, (line, values, got[at:], made)
        at = hit + 1


def test_up_to_the_crash(s):
    r = replay.record(s, "int i = 3; i--; int* p = nullptr;\n*p = i;\ni = 7;")
    assert steps(r)[-1] == (1, dict(p="0x0")) and "SIGSEGV" in r.error
    r = replay.record(s, "int x = 1; throw runtime_error(\"bad\");")
    assert "bad" in r.error and steps(r) == [(1, dict(x=1))]


def test_a_part_of_the_steps(s):
    code = "int n = 27, steps = 0; char c = 'a';\nwhile (n != 1) {\n  n = n % 2 ? 3 * n + 1 : n / 2;\n  ++steps;\n}\nc = 'b';"
    r = replay.record(s, code)
    def lines(**kw): return r.text(code, **kw).split("\n")
    assert lines(first=-2)[1:] == ["  224. line 4: steps = 111", "  225. line 6: c = 'b'", "after step 225: n = 1, steps = 111, c = 'b'"]
    assert lines(first=4, last=5)[1:] == ["  4. line 4: steps = 1", "  5. line 3: n = 41", "after step 5: n = 41, steps = 1, c = 'a'"]
    got = lines(find="n > 9000", most=4)
    assert got[1:3] == ["n changes 112x; n > 9000 holds after 1 of these changes", "  155. line 3: n = 9232"] and "steps = 76" in got[3]
    got = lines(find="steps", most=4)
    assert got[1] == "steps changes 112x" and got[4] == "  ... 108 more ..." and got[-1].startswith("after step 224:") and len(got) == 8
    assert lines(find="steps", first=1, last=4)[1] == "steps changes 2x in steps 1 to 4"
    for what in ("c = b", "c == 'b'", "c != 'a'"): assert "holds after 1 " in lines(find=what)[1]
    assert "holds after none" in lines(find="n < 0")[1] and len(lines(find="n < 0")) == 2
    for kw, why in ((dict(find="m"), "no step changes m. These change: n, steps, c"), (dict(find="n > x"), "x is not a number"), (dict(first=300), "the run has 225"), (dict(first=9, last=3), "no steps from 9 to 3")):
        with pytest.raises(ValueError, match=why): r.text(code, **kw)


def test_the_last_change_before_a_crash(s):
    code = "vector<int> a{5, 0, 2}; int total = 0;\nfor (int i = 0; i < 3; ++i) {\n  total += a[i];\n  if (a[i] == 0) *(int*)8 = 1;\n}"
    text = replay.record(s, code).text(code, find="total", first=-1)
    assert "SIGSEGV" in text and "total = 5" in text and "i = 1" in text


def test_an_endless_loop_stops_at_the_limit(s):
    r = replay.record(s, "long i = 0; while (true) i++;")
    assert r.full and r.status == "ok" and len(r.steps) == replay.STEPS and steps(r)[-1] == (1, dict(i=replay.STEPS - 1)) and "the limit" in r.text("")
    assert s.execute("total").status == "ok"


def test_what_cannot_be_shown_is_left_out(s):
    r = replay.record(s, "struct Odd { int b : 3; }; Odd o{1}; o.b = 2; int k = 1; vector<int> many(1000, 4); many[3] = 5; string t(500, 'x');\nk = 2;")
    got = steps(r)
    assert (2, dict(k=2)) in got
    assert (1, dict(many="[4, 4, 4, 4, 4, 4, 4, 4, ... 1000 values]")) in got and any(len(v.get("t", "")) == 160 for _, v in got)


@pytest.mark.parametrize("code, why", [("1 + 1", "no statement"), ("int x = ;", "return"), ("int f( {", "ends inside"), ("%%sql\nselect 1", "only C\\+\\+ and Python"), ("nope = 3;", "nope")])
def test_nothing_to_replay(s, code, why):
    with pytest.raises(ValueError, match=why): replay.record(s, code)


def test_python(s):
    r = replay.record(s, "%%py\ndef f(n):\n    r = 1\n    for i in range(2, n + 1):\n        r *= i\n    return r\nt = 0\nfor x in w: t += f(x)\nl = [1]\nl.append(2)")
    got = steps(r)
    assert got[:4] == [(7, dict(t=0)), (2, dict(n=3)), (3, dict(r=1)), (4, dict(i=2))] and got[-1] == (10, dict(l="[1, 2]"))
    assert s.execute("%%py\nt").status == "runtime_error"                    # it was a trial
    assert replay.record(s, "%%py\ni = 0\nwhile True: i += 1").full
    assert "ZeroDivisionError" in replay.record(s, "%%py\nx = 1\nx / 0").error


def test_no_old_values(s):
    """What is shown of a container or object is its state then, also after a change of one part of it."""
    code = ('struct P { int x; vector<int> in; }; P p{1, {}}; vector<int> v{1, 2}; map<int, string> m; set<int> q; int i = 0;\n'
            'v[0] = 9; m[3] = "c"; p.x = 5; p.in.push_back(7);\n'
            'v.push_back(4), m.emplace(1, "a"), q.insert(2); v[i++]++;\nstd::cout.flush(); v.back() = 0;')
    r = replay.record(s, code)
    last = r.after(len(r.steps) - 1)
    assert last["p"] == "P { x: 5, in: [7] }" and last["m"] == '{1: "a", 3: "c"}' and last["q"] == "{2}" and last["v"] == "[10, 2, 0]" and last["i"] == 1
    assert not any("cout" in n for x in r.sites for n in x.names)
    r = replay.record(s, "map<int, int> m; vector<int> v;\nfor (int i = 0; i < 20; i++) m[i] = i, v.push_back(i);")
    last = r.after(len(r.steps) - 1)
    assert last["m"] == "{0: 0, 1: 1, 2: 2, 3: 3, 4: 4, 5: 5, 6: 6, 7: 7, ... 20 values}" and last["v"] == "[0, 1, 2, 3, 4, 5, 6, 7, ... 20 values]"
