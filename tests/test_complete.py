"""Member completion: what stands before the dot, and what FTLC says its members are."""
import pytest
from ftlc_kernel.complete import place, receiver
from ftlc_kernel.engine import Session


@pytest.fixture(scope="module")
def s():
    s = Session()
    r = s.execute("""#include <map>
#include <optional>
struct Base { int inherited; void base_call(); };
struct P : Base { int x = 1; std::string label; P* next = nullptr; int get() const { return x; } void over(int) {} void over(double) {}
  template <class T> void any_of(T) {} static int made() { return 0; }
 protected: int guarded; private: int hidden; void secret(); };
struct Arrow { P* operator->() { return nullptr; } int own; };
P p; P* q = &p; Arrow arrow; std::vector<P> v(2); std::map<int, P> m; auto u = std::make_unique<P>(); std::optional<P> o; std::string str;
int runs = 0; P& touch() { ++runs; return p; }""")
    assert r.status == "ok", r
    yield s
    s.close()


MEMBERS = {"inherited", "base_call", "x", "label", "next", "get", "over", "any_of", "made"}


def at(s, code):
    """Members at the | in the code."""
    pos = code.index("|")
    found = s.members(code.replace("|", "", 1), pos)
    return found and set(found[1])


@pytest.mark.parametrize("expr", ["p.", "q->", "(*q).", "arrow->", "v[0].", "v.front().", "v.begin()->", "m[1].", "m.begin()->second.", "u->", "o->",
                                  "p.next->", "p.next->next->", "touch().", "P{}.", "static_cast<P&>(p).", "std::make_unique<P>()->", "::p.", "p\n  ."])
def test_expressions(s, expr):
    assert at(s, expr + "|") == MEMBERS


def test_library_types(s):
    assert {"push_back", "size", "begin", "emplace_back"} <= at(s, "v.|") and not at(s, "v.|") & {"find", "x", "first"}
    assert {"substr", "find", "c_str"} <= at(s, "str.|") and at(s, "m.begin()->|") == {"first", "second"}
    assert {"get", "release", "reset"} <= at(s, "u.|") and "x" not in at(s, "u.|")
    assert at(s, "arrow.|") == {"own"}
    assert at(s, "#include <thread>\nstd::thread worker; worker.|") == {"detach", "get_id", "join", "joinable", "native_handle", "swap"}


def test_prefix_and_position(s):
    assert s.members("int k = p.ge + 1;", 12) == (10, ["get"])
    assert s.members("p.zz", 4) == (2, [])
    assert s.members('auto t = "é"; p.ge', 18) == (16, ["get"])


@pytest.mark.parametrize("code", [
    "P loc; loc.|", "auto loc = v[0];\nint k = loc.|\nint later = 1;", "int f(P& loc) { return loc.|", "int f(P& loc) { if (loc.| ) { return 1; } }",
    "for (auto& loc : v) loc.|", "for (auto& loc : v) { std::cout << loc.|", "for (P* loc = q; loc->|", "for (P* loc = q; loc; loc = loc->|",
    "if (P* loc = q) { loc->|", "if (runs) p.x = 1; else p.|", "do { p.|", "try { p.|", "touch().over(p.|", "std::vector<int> w{1, p.|",
    "switch (p.x) { case 1: p.|",
    "#include <vector>\n{ P loc; for (int i = 0; i < 3; ++i) loc.|", "#include <vector>\n#define ONE 1\nfor (P loc : v) { loc.|",
    "namespace n { int f(P loc) { loc.|", "int main() { P loc; loc.|", "struct Z { P z; int f() { return z.|"])
def test_places(s, code):
    assert at(s, code) == MEMBERS


@pytest.mark.parametrize("code", ["std::sort(v.begin(), v.end(), [](const P& a, const P& b) { return a.x < b.|", "auto g = [](P loc) -> int { return loc.|"])
def test_in_a_lambda(s, code):
    assert at(s, code) - {"guarded", "hidden", "secret"} == MEMBERS          # FTLC accepts private members there


@pytest.mark.parametrize("code", [
    "class Z { int mine; void f() { this->|", "class Z { int mine; Z(int a) : mine(a) { this->|", "class Z { int mine; int f(int a) const { if (a) return this->|",
    "class Z { int mine; int f(); int f(int a) { auto g = [this] { return this->|", "class Z { int mine; bool operator==(const Z& o) const { return mine == o.|"])
def test_inside_a_class_private_members_show(s, code):
    assert "mine" in at(s, code) and not at(s, code) & {"x", "push_back"}


@pytest.mark.parametrize("code", ["p|", "1.|", "// p.|", '"p.|', "/* p.|", "P::|", "...|", "|", "x = [] {}.|", "#include <unistd.|", "p.x;\n#define A p.|"])
def test_not_after_a_member_access(s, code):
    assert at(s, code) is None


@pytest.mark.parametrize("code", ["nothing_here.|", "runs.|", "template <class T> void f(T t) { t.|", "p.x.|"])
def test_nothing_to_offer(s, code):
    assert at(s, code) == set()


def test_leaves_the_session_alone(s):
    before = (s.seq, s.slots, s.count, s.names(), s.numbers.read_text() if s.stable else "")
    at(s, "touch().|"); at(s, "int fresh = 1; struct P { int other; }; P p; p.|")
    assert before == (s.seq, s.slots, s.count, s.names(), s.numbers.read_text() if s.stable else "")
    shown = []
    s.execute("runs", on_display=lambda m, d: shown.append(d))
    assert shown == [b"0"]


def test_redefined_in_the_same_cell(s):
    assert at(s, "struct P { int other; }; P r; r.|") == {"other"}


def test_names_from_a_header(tmp_path):
    (tmp_path / "shape.h").write_text("struct Shape { int corners; double area() const { return 0; } };")
    s = Session()
    assert at(s, f'#include "{tmp_path}/shape.h"\nShape a; a.|') == {"corners", "area"}
    assert s.execute(f'#include "{tmp_path}/shape.h"\nShape a;').status == "ok"
    assert at(s, "a.|") == {"corners", "area"}
    s.close()


def test_place_closes_what_is_open():
    code = "int f() { g([] { int a; h(a, b."
    before, expr, dot, _ = receiver(code, len(code))
    assert (expr, dot) == ("b", ".") and place(code, before) == ("int f() { g([] { int a;", "};)};")
