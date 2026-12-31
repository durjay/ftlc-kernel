import os, signal, subprocess, sys, threading, time
import pytest
from ftlc_kernel.engine import Session


class Cells:
    def __init__(self, **kw): self.s = Session(**kw)
    def __call__(self, code, status="ok", **kw):
        self.out, self.shown = "", []
        def add(n, t): self.out += t
        self.r = r = self.s.execute(code, add, lambda m, d: self.shown.append((m, d.decode())), **kw)
        assert r.status == status, (r.status, r.error, [(d["file"], d["line"], d["message"]) for d in r.diagnostics])
        return self.shown[-1][1] if self.shown else self.out


@pytest.fixture(params=["-O0", "-O1", "-O3"])
def x(request):
    c = Cells(flags=[request.param])
    yield c
    c.s.close()


@pytest.fixture
def y():
    c = Cells()
    yield c
    c.s.close()


def test_state_of_every_kind(x):
    x("""#include <map>
#include <unordered_map>
#include <memory>
#include <mutex>
#include <optional>
#include <set>
#include <deque>
struct P { int a; std::string s; std::vector<double> d; };
int n = 1; const int c = 2; long big(3); double d{.5}; std::string s = "a longer string than fits inline ........";
std::map<std::string, std::vector<int>> m{{"k", {1, 2}}}; std::unordered_map<int, P> um; std::set<int> st{3, 1};
auto up = std::make_unique<P>(P{7, "p", {1, 2}}); std::mutex mu; std::optional<P> op; std::deque<int> dq{1};
int arr[2][2] = {{1, 2}, {3, 4}}; char text[] = "txt"; const char* lit = "lit"; int zero; int *ptr = &n, plain = 9;""")
    x("um[4] = {5, \"five\", {}}; m[\"z\"].push_back(8); up->d.push_back(3); st.insert(2); op = P{1, \"o\", {}}; dq.push_front(0); arr[1][0] = 30; *ptr = 100; { std::lock_guard g(mu); }")
    assert x("n + c + int(big) + zero + plain") == "114"
    assert x("m") == '{"k": [1, 2], "z": [8]}'
    assert x("um.at(4).s + s.substr(0, 3) + lit + text + *&up->s") == '"fivea llittxtp"'
    assert x("up->d.size() + dq.size() + st.size()") == "8"
    assert x("arr") == "[[1, 2], [30, 4]]"
    x("up.reset(); m.clear(); um.clear(); s.clear(); op.reset(); dq.clear();")
    x("c = 3;", "compile_error")


def test_grows_across_many_cells(y):
    y("std::vector<int> v; std::string s;")
    for i in range(30): y(f"for (int i = 0; i < 1000; ++i) v.push_back({i}); s += std::to_string({i});")
    assert y("v.size() + s.size()") == "30050"


def test_references_and_order_in_one_cell(x):
    assert x("std::vector<int> v{1}; v.push_back(2); auto& r = v; auto k = r.size(); r[0] = 5; const auto& t = v.at(0) + 1; k * 100 + t") == "206"
    assert x("r.push_back(1); v.size() * 10 + t") == "36"


def test_lambdas_bindings_ctad(x):
    x("int b = 2; auto add = [k = 10](int a) { return a + b + k; }; auto [i, z] = std::pair{1, std::string(\"z\")}; std::vector w{1, 2, 3}; std::pair pr{1, 2.5};")
    x("b = 3; i = 7; z += \"!\";")
    assert x("std::to_string(add(1)) + z + std::to_string(i + w.size())") == '"14z!10"'


def test_functions_types_templates(x):
    x("struct S { int v; int twice() const; S& operator+=(int); };\nint S::twice() const { return v * 2; }\nS& S::operator+=(int k) { v += k; return *this; }\ntemplate <class T> T sq(T a) { return a * a; }\nnamespace n { inline int f() { return 5; } }\nenum class E { red, blue };\nconstexpr int N = 3;\n#define TWICE(q) ((q) * 2)")
    x("#include <array>\nS s{4}; s += 1; E e = E::blue; std::array<int, N> a{1, 2, 3};")
    assert x("s.twice() + sq(3) + n::f() + TWICE(a[2])") == "30"
    assert x("e") == "blue" or "blue" in x("e")


def test_redefinition(x):
    x("int g(int a) { return a; }\nint h(int a) { return g(a) * 2; }")
    x("int k = 5;\nint g(int a) { return a + k; }")
    assert x("h(1)") == "12"
    x("struct T { int a; }; T t{1}; std::vector<T> ts{t};")
    x("struct T { int a; long b; };")
    x("t", "runtime_error"); assert x.r.error["name"] == "StaleVariable"
    x("ts.size()", "runtime_error")
    x("T t{1, 2}; std::vector<T> ts{t};")
    assert x("t.b + ts.size()") == "3"


def test_running_a_cell_again_replaces_it(y):
    y("namespace q { int f() { return 1; } }\nint n = 0;", cell_id="A")
    y("namespace q { int f() { return 2; } }", cell_id="A")
    assert y("q::f() + n") == "2"


def test_values_that_cannot_cross_cells_are_refused(y):
    y.s.stable = False                               # as with an ftlc that has no -fnumber-file
    y("""#include <functional>
#include <memory>
struct B { virtual int f() { return 1; } virtual ~B() = default; }; struct D : B { int f() override { return 2; } };
int twice(int a) { return 2 * a; }
D d; std::unique_ptr<B> b = std::make_unique<D>(); std::function<int(int)> fn = twice; int (*fp)(int) = twice; auto sp = std::make_shared<int>(1); std::vector<std::function<void()>> fs; int keep = 1;
int uses() { return fn(1); }
b->f() + fn(1) + fp(1) + *sp""")
    assert set(y.r.not_kept) == {"d", "b", "fn", "fp", "sp", "fs", "uses"}
    assert y("keep + twice(2)") == "5"
    y("fn(1)", "compile_error")
    assert "std::function" in y.r.diagnostics[0]["help"]
    assert y("D x; x.f()") == "2"


def test_exception_keeps_what_ran(x):
    x("int a = 1; a = 5; throw std::runtime_error(\"no\"); int b = 2;", "runtime_error")
    assert x.r.error == dict(name="std::runtime_error", message="no")
    assert x("a") == "5"
    x("b", "compile_error")


@pytest.mark.parametrize("bad", ["*(volatile int*)8 = 1;", "abort();", "__builtin_trap();"])
def test_crash_rolls_back(y, bad):
    y("std::vector<int> v{1, 2};")
    y("v.push_back(3); " + bad, "crash")
    assert y.r.rolled_back and y("v") == "[1, 2]"


def test_exit_does_not_end_the_session(y):
    y("int a = 1;"); y("a = 2; exit(3);", "runtime_error"); assert y("a") == "2"


def test_interrupt_rolls_back(y):
    y("int a = 1;")
    seen = []
    def out(n, t):                                   # interrupt once the cell is known to run
        seen.append(t)
        threading.Timer(0.1, lambda: os.kill(os.getpid(), signal.SIGINT)).start()
    r = y.s.execute("a = 2; std::cout << \"tick\\n\"; for (volatile int i = 0;;) i = i + 1;", out)
    assert (r.status, r.rolled_back, seen) == ("interrupted", True, ["tick\n"]) and y("a") == "1"


def test_interrupt_while_compiling(y):
    y("int a = 1;")
    real = y.s._compile
    def compile_(*k):
        os.kill(os.getpid(), signal.SIGINT)
        return real(*k)
    y.s._compile = compile_
    y("a = 2;", "interrupted")
    y.s._compile = real
    assert y("a") == "1"


def test_output_streams_while_running(y):
    seen = []
    y.s.execute('#include <unistd.h>\nprintf("one\\n"); usleep(300000); std::cout << "two" << std::endl;', lambda n, t: seen.append((time.time(), t)))
    assert "".join(t for _, t in seen) == "one\ntwo\n" and seen[-1][0] - seen[0][0] > 0.2


def test_large_output_and_order(y):
    y('for (int i = 0; i < 200000; ++i) printf("%d\\n", i);')
    assert y.out == "".join(f"{i}\n" for i in range(200000))
    order = []
    y.s.execute('std::cout << "a"; jup::html("<b>"); std::cout << "c";', lambda n, t: order.append(t), lambda m, d: order.append(m))
    assert order == ["a", "text/html", "c"]


def test_threads(y):
    y("#include <thread>\n#include <atomic>\nstd::atomic<int> n = 0; { std::vector<std::thread> t; for (int i = 0; i < 4; ++i) t.emplace_back([] { std::vector<int> v(1000); n += v.size(); }); for (auto& q : t) q.join(); }")
    assert y("n.load()") == "4000"


def test_diagnostics_point_into_the_cell(y):
    y("std::vector<int> v;\n\n  v.push_bak(1);\nint é = 1;", "compile_error")
    d = y.r.diagnostics[0]
    assert (d["file"], d["line"], d["col"]) == ("In[1]", 3, 5)
    assert y.r.fixed_code.split("\n")[2] == "  v.push_back(1);"
    y("int a = 1; double b = undefined_name;", "compile_error")
    d = y.r.diagnostics[0]
    assert (d["file"], d["line"], d["col"]) == ("In[2]", 1, 23)


def test_failed_compile_changes_nothing(y):
    y("int a = 1;"); y("int a = 2; oops();", "compile_error"); assert y("a") == "1"


def test_whole_program(y):
    y('#include <cstdio>\nint helper() { return 41; }\nint main() { printf("%d\\n", helper() + 1); return 0; }')
    assert y.out == "42\n" and y("helper()") == "41"
    y("int main() { return 3; }", "runtime_error")


def test_incomplete_and_empty(y):
    y("int f() {", "incomplete"); y("// only a comment"); y("std::cout << 1")
    assert y.out == "1"


def test_inspect_state(y):
    y("int a = 1; std::vector<int> v{1}; struct T { int a; }; T t{1};"); y("struct T { long a; };")
    got = y.s.inspect_state()
    assert got["a"] == "1" and got["v"] == "[1]" and got["t"].startswith("<stale")


def test_constants_and_static_locals(y):
    y("const int N = 4; int a[N]; a[0] = 1;"); assert y("int b[N] = {}; std::size(b) + a[0]") == "5"
    y("int next() { static int n = 0; return ++n; }"); assert "starts over" in y.r.warnings[0]
    y("int f(int a) { static constexpr int k = 2; return a * k; }\nstruct Q { static int make(int a) { return a; } };"); assert not y.r.warnings


def test_threads_outlive_their_cell(y):
    y("#include <thread>\n#include <atomic>\n#include <chrono>\nstd::atomic<int> k = 0; std::atomic<bool> stop = false; std::thread th([] { while (!stop) { ++k; std::this_thread::sleep_for(std::chrono::milliseconds(1)); } });")
    y("int a = k; std::this_thread::sleep_for(std::chrono::milliseconds(50));"); assert y("k > a + 5") == "true"
    y("*(volatile int*)8 = 1;", "crash"); assert "all state was lost" in y.r.error["message"] or y.r.rolled_back


def test_exit_and_processes_started_by_a_cell(y):
    """The runner intercepts a cell's exit; other processes must still exit normally."""
    y("#include <cstdlib>\n#include <sys/wait.h>\n#include <unistd.h>\nint a = 1;")
    assert y('int st = system("exit 7"); WEXITSTATUS(st)') == "7"
    assert y("pid_t p = fork(); if (!p) _exit(5); waitpid(p, &st, 0); a = 2; WEXITSTATUS(st)") == "5"
    assert y("a") == "2"


def test_heap_across_cells(y):
    """Blocks allocated in one cell are resized and freed in others; C allocation functions share the heap."""
    y("#include <cstring>\n#include <cstdlib>\nstd::vector<std::string> v; char* c = strdup(\"dup\"); void* al = aligned_alloc(4096, 8192); void* pm = nullptr; int rc = posix_memalign(&pm, 256, 1000); struct alignas(128) Big { char b[128]; }; auto big = std::make_unique<Big>(); std::vector<char> huge(5 << 20, 'h');")
    for i in range(6): y(f"for (int i = 0; i < 20000; ++i) v.push_back(std::string((i * 37 + {i}) % 3000, 'a' + i % 26)); if ({i} % 2) v.erase(v.begin(), v.begin() + 15000); huge.resize((5 + {i}) << 20, 'x');")
    assert y("bool ok = true; for (auto& s : v) for (char ch : s) ok = ok && ch == s[0]; ok && v.size() == 75000") == "true"
    assert y("(size_t(al) % 4096) + (size_t(pm) % 256) + (size_t(big.get()) % 128) + rc") == "0"
    assert y("huge[0] == 'h' && huge[(5 << 20) - 1] == 'h' && huge.back() == 'x' && !strcmp(c, \"dup\")") == "true"
    y("free(c); free(al); free(pm); big.reset(); v.clear(); v.shrink_to_fit(); huge = {};")
    assert y("std::string(100, 'z').size()") == "100"
    y("#include <thread>\n{ std::vector<std::thread> t; for (int k = 0; k < 4; ++k) t.emplace_back([k] { std::vector<std::string> w; for (int i = 0; i < 20000; ++i) { w.emplace_back(i % 700, char('a' + k)); if (i % 3 == 0) w.pop_back(); } for (auto& s : w) if (!s.empty() && s.back() != 'a' + k) abort(); }); for (auto& q : t) q.join(); }")


def test_every_allocation_function_uses_the_session_heap(x):
    x("""#include <cstdlib>
#include <cstring>
#include <cstdio>
#include <malloc.h>
void* p[7]; int rc = posix_memalign(&p[0], 64, 100); p[1] = memalign(256, 10); p[2] = aligned_alloc(32, 64); p[3] = strdup("s"); p[4] = strndup("abc", 2); p[5] = calloc(3, 5); p[6] = realloc(nullptr, 9);
char* line = nullptr; size_t cap = 0; { FILE* f = tmpfile(); fputs("text\\n", f); rewind(f); getline(&line, &cap, f); fclose(f); }
struct alignas(512) A { char c; }; A* a = new A; A* as = new A[3]; int* is = new int[5];""")
    assert x("rc + (size_t(p[0]) % 64) + (size_t(p[1]) % 256) + (size_t(a) % 512) + (size_t(as) % 512)") == "0"
    x("for (auto*& q : p) { q = realloc(q, 5000); memset(q, 1, 5000); }")
    x("for (auto* q : p) free(q); free(line); delete a; delete[] as; delete[] is;")


def test_abs_is_not_only_for_int(x):
    assert x("abs(-1.5)") == "1.5" and x("float f = -1.25f; abs(f)") == "1.25" and x("abs(-3)") == "3"
    assert x("abs(-5000000000)") == "5000000000" and x("div(5000000000, 2L).quot") == "2500000000"
    assert x("auto h = [](double x) { return abs(x) / 2; }; h(-0.5)") == "0.25" and x("h(-3)") == "1.5"
    assert x("#include <cstdlib>\ndouble d = -2.7; abs(d) + std::abs(d)") == "5.4"


def test_an_abs_of_your_own(x, tmp_path):
    own = "double abs(double v) { return v < 0 ? -v + 100 : v; }"
    (tmp_path / "a.cpp").write_text(f"#include <cmath>\n{own}\nint main() {{ return abs(-1.5) == 101.5 ? 0 : 7; }}")
    subprocess.run([x.s.ftlc, "a.cpp", "-o", "a"], cwd=tmp_path, check=True)
    if subprocess.run([tmp_path / "a"]).returncode == 7: pytest.skip("this FTLC takes the abs of <cmath> in a plain program too, as 0.5.5 does on x86-64")
    x("auto h = [](double x) { return abs(x) / 2; };")
    x(own)
    assert x("abs(-1.5)") == "101.5" and x("h(-0.5)") == "0.25"


def test_a_part_of_what_a_function_returns(x):
    x("""#include <string>
#include <vector>
struct Row { int a; };
struct P { std::string name; std::vector<int> v; std::vector<Row> rows; int n; };
P make() { return {std::string(60, 'x'), {1, 2, 3}, {{7}, {8}}, 42}; }
struct Fixed { int n = 5; Fixed() = default; Fixed(const Fixed&) = delete; std::string _repr_html_() const { return "<b>5</b>"; } };
int calls = 0; void quiet() { ++calls; } int count() { return ++calls; }""")
    assert "x" * 60 in x("make().name") and x("make().v") == "[1, 2, 3]" and x("std::move(make().v)") == "[1, 2, 3]"
    assert x("make().n") == "42" and x("P{std::string(50, 'y'), {}, {}, 7}.name").count("y") == 50
    assert not x("quiet()") and x("count()") == "2" and x("calls") == "2"


def test_own_div_and_abs_win(y):
    assert y("int div(int a, int b) { return a / b; }\ndiv(9, 2)") == "4" and y("int abs = 4; abs + 1") == "5"
    assert y("struct V { double x; double abs() const { return std::abs(x); } }; V{-2.5}.abs()") == "2.5"


@pytest.mark.skipif(sys.platform != "linux", reason="Linux")
def test_no_crash_reporter(y):
    """1 is the only limit that also stops a reporter such as Ubuntu's, which takes a second for each crash."""
    y("int n = 1;")
    assert "core file size 1 1" in " ".join(open(f"/proc/{y.s.pid}/limits").read().split())


def test_free_of_a_foreign_pointer_is_a_crash(y):
    y("int a = 1; int* q = (int*)malloc(4);")
    y("struct In { static int* at() { static int s[4]; return s; } };")
    y("free(In::at());", "crash")                    # static storage
    y("free((char*)q + 8);", "crash")                # inside a block
    y("free(q); a = 2;")
    assert y("a") == "2"


@pytest.fixture
def z(x):
    if not x.s.stable: pytest.skip("this ftlc has no -fnumber-file")
    return x


KINDS = """#include <any>
#include <functional>
struct B { virtual int f() { return 1; } virtual ~B() = default; }; struct D : B { int f() override { return 2; } };
int tw(int x) { return 2 * x; }
int k = 10; std::function<int(int)> fn = [](int x) { return x + k; }; int (*fp)(int) = tw; D d; std::unique_ptr<B> b = std::make_unique<D>();
auto sp = std::make_shared<std::string>("hi"); std::any an = std::string("any"); std::vector<std::function<int()>> fs; std::shared_ptr<void> del(new int(3), [](void* q) { k += *(int*)q; delete (int*)q; });"""


def test_stable_numbers_keep_every_kind_of_value(z):
    z(KINDS); assert not z.r.not_kept
    z("struct Z : B { int f() override { return 9; } }; int neg(int x) { return -x; } std::function<int(int)> other = [](int x) { return -x; }; int (*np)(int) = neg; B* zb = new Z;")
    assert z("fn(1) + fp(4) + d.f() + b->f()") == "23"
    z("for (int i = 0; i < 3; ++i) fs.push_back([i] { return i * k; }); b = std::make_unique<Z>(); struct Local : B { int f() override { return 77; } }; zb = new Local;")
    z("k = 1;")
    assert z("int t = 0; for (auto& f : fs) t += f(); t * 1000 + b->f() * 100 + zb->f()") == "3977"
    assert z("std::any_cast<std::string>(an) + *sp") == '"anyhi"'
    assert z("typeid(*b) == typeid(Z) && dynamic_cast<Z*>(b.get()) && !dynamic_cast<D*>(b.get())") == "true"
    z("del.reset(); sp.reset(); an.reset(); fs.clear();"); assert z("k") == "4"
    z("fn = [](int x) { return x * 100; };"); assert z("fn(3) + other(1) + np(1)") == "298"


def test_stable_numbers_and_redefinition(z):
    z("#include <functional>\nint n = 1, m = 3; std::function<int()> f = [] { return n; }, h = [] { return m; }; int g(int x) { return x; }\nint (*p)(int) = g;")
    z("int g(int x) { return x + 100; }"); assert z("p(1)") == "101"      # a pointer follows the redefinition, as callers do
    z("std::string n = \"text\";"); assert "In[1]" in z.r.warnings[0]
    assert z("h()") == "3" and z("n") == '"text"'
    assert z("f()", "runtime_error") is not None and z.r.error["name"] == "std::bad_function_call"
    z("f = [] { return int(n.size()); };"); assert z("f()") == "4"


def test_redefined_virtual_class_warns(z):
    z("struct B { virtual int f() { return 1; } virtual ~B() = default; }; struct D : B { int f() override { return 2; } };\nstd::unique_ptr<B> b = std::make_unique<D>();")
    z("struct D : B { int f() override { return 20; } };"); assert not z.r.warnings and z("b->f()") == "20"
    z("struct D : B { long x = 5; int f() override { return 3; } };"); assert "'D' changed" in z.r.warnings[0]
    for use in ("b->f()", "b = std::make_unique<D>();", "dynamic_cast<D*>(b.get())", "typeid(*b).name()"):
        z(use, "crash"); assert "changed class (D)" in z.r.error["message"] and z.r.rolled_back
    z("std::unique_ptr<B> b = std::make_unique<D>();"); assert z("b->f()") == "3"


def test_same_text_in_several_cells(z):
    z("#include <functional>\nint k = 1; std::vector<std::function<double(double)>> v;")
    for _ in range(3): z("v.push_back([](double x) { return x + k; });", cell_id="same")
    z("double k = 0.5;"); z("v.push_back([](double x) { return x + k; });")
    assert z("v[3](1)") == "1.5"
    z("v[0](1)", "runtime_error")


def test_kept_lambda_with_math_functions(z):
    """The next cell may bring <cmath> in, for its result or because the user asks. The lambda must stay the same one."""
    for body, want in (("sin(x)", "sin(4.0)"), ("pow(x, 2)", "16.0"), ("abs(-x)", "4.0"), ("floor(x)", "4.0")):
        z(f"std::function<double(double)> f = [](double x) {{ return {body}; }};")
        assert z(f"f(4) == {want}") == "true"
        z("#include <cmath>\ndouble y = f(4);"); assert z(f"y == {want}") == "true"
    z("double sin(double x, int k) { return x * k; }")
    z("f = [](double x) { return sin(x, 2); };"); assert z("f(4) == 8") == "true"


def test_suspended_generator_and_exception(z):
    z("#include <generator>\n#include <exception>\nstd::generator<int> count(int n) { for (int i = 0; i < n; ++i) co_yield i; }\nauto g = count(5); auto i = g.begin(); std::exception_ptr ep = std::make_exception_ptr(std::runtime_error(\"kept\"));")
    z("++i;"); assert z("++i; *i") == "2"
    z("std::rethrow_exception(ep);", "runtime_error"); assert z.r.error["message"] == "kept"


def test_plain_cells_keep_no_code(y):
    y("std::vector<int> v{1, 2}; int a = 1;"); y("v.push_back(a); for (int i = 0; i < 3; ++i) a += i;"); y("v")
    y("#include <map>\nstd::map<int, double> m{{1, 2}}; std::cout << m[1];"); y("std::string s = \"x\"; s += std::to_string(a);")
    assert not y.s.kept_code


def test_preprocessor_inside_an_item(y):
    assert y("int f() {\n#ifdef NOPE\n  return 1;\n#else\n  return 2;\n#endif\n}\nf()") == "2"
    assert y("int g(int x) {\n#define TWICE 2\n  if (x) {\n#if TWICE == 2\n    return TWICE; }\n#else\n    return 9; }\n#endif\n  return 0;\n}\ng(1)") == "2"
    assert y("struct Q {\n#if 1\n  int a = 3;\n#endif\n  int b = 4;\n};\nQ q; q.a + q.b") == "7"
    assert y("int only_there() { return 5; }\nint h() {\n#if 0\n  return 1;\n#else\n  return only_there();\n#endif\n}\nh()") == "5"
    assert y("{\n#ifdef __cplusplus\n  std::cout << 1;\n#endif\n}") == "1"


def test_statements_between_if_and_endif(y):
    y("int z = 1;\n#ifdef __cplusplus\nz = 5;\n#else\nz = 6;\n#endif\nz *= 2;")
    assert y("z") == "10"
    assert y("#ifdef __cplusplus\nint only() { return 3; }\n#endif\nonly()") == "3" and y("only() + z") == "13"


def test_template_defaults(y):
    y("#include <list>\n#include <unordered_map>\ntemplate <class K, class H = std::hash<K>, int N = (3 > 2), class L = std::list<std::pair<K, int>>> class T { public: H h; L l; int n = N; };")
    assert y("T<int>{}.n") == "1"
    assert y("template <class A, class B = std::vector<A>>\nauto make(A a) { return B{a}; }\nmake(4)") == "[4]"


def test_a_namespace_defined_again(y):
    y("namespace n { struct S { int a = 1; }; int f() { return S{}.a; } }\nusing n::S;\nint use() { return S{}.a + n::f(); }")
    y("namespace n { int more() { return 7; } }")
    assert y("use() + n::more()") == "9"
    y("namespace n { struct S { int a = 10; }; int f() { return S{}.a; } int g() { return 3; } }\nusing n::S;")
    assert y("use() + n::more() + n::g()") == "30"


def test_fix_without_a_line(y):
    y("std::println(\"{}\", 1);\nint k = nope;", "compile_error")


def test_a_local_name_is_no_dependency(y):
    y("int c = 1;")
    y("int f() { int c = 5; return c; }")
    y("auto c = f();")
    assert y("c") == "5"
    y("int f() { int c = 6; return c; }")          # the other way round: c needs the new f
    assert y("c + f()") == "11"


def test_a_trial_changes_nothing(x):
    x("std::vector<int> v{1}; int n = 5;")
    for _ in range(3): assert x("v.push_back(2); int n = 7; struct S { int a = 3; }; S s; std::to_string(n) + std::to_string(v.size() + s.a)", trial=True) == '"75"'
    x("v.clear(); throw 1;", "runtime_error", trial=True)
    x("v.clear(); *(volatile int*)8 = 1;", "crash", trial=True)
    x("v.oops();", "compile_error", trial=True)
    assert x("std::to_string(n) + std::to_string(v.size())") == '"51"'
    x("s", "compile_error")
    assert x("v.push_back(4); v") == "[1, 4]"


def test_a_trial_needs_a_snapshot(y):
    y("#include <thread>\nint n = 1; std::thread t([] { for (;;) std::this_thread::sleep_for(std::chrono::seconds(1)); });")
    y("n = 2;", "runtime_error", trial=True)
    assert "running threads" in y.r.error["message"] and y("n") == "1"
