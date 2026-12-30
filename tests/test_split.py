import pytest
from ftlc_kernel.split import Incomplete, split


@pytest.mark.parametrize("code, kinds", [
    ("int x = 1;", "var"), ("int a = 1, *b = &a;", "var var"), ("auto [a, b] = f();", "bind"),
    ("std::map<int, std::vector<int>> m{{1, {2}}};", "var"), ("std::map<int,int> a, b;", "var var"),
    ("auto m = std::map<K, V, C>{};", "var"), ("Foo f(3);", "var"), ("Foo f(x);", "var"), ("Foo f();", "func"),
    ("int f(int a, char* b);", "func"), ("Foo f(Bar b) { return b; }", "func"), ("Foo::Foo(int a) : x(a) {}", "func"),
    ("int S::get() const { return 1; }", "func"), ("bool operator<(A a, A b) { return a.x < b.x; }", "func"),
    ("template <class T> T id(T x) { return x; }", "func"), ("template <class T> struct Box { T v; };", "decl"),
    ("template <class T> requires requires(T t) { t + t; } T twice(T t) { return t + t; }", "func"),
    ("template <class T> concept C = requires(T t) { t.x; };", "decl"),
    ("struct P { int x; };", "decl"), ("enum class E { a, b };", "decl"), ("struct alignas(16) P { int x; };", "decl"), ("struct [[nodiscard]] P { int x; } ;", "decl"), ("using namespace std;", "decl"),
    ("namespace n { int f() { return 1; } }", "decl"), ("constexpr int N = 5;", "decl"),
    ("#include <map>\nx.y();", "pre stmt"), ("#if 1\nint q;\n#endif", "pre"), ("f(x);", "stmt"), ("a = b;", "stmt"),
    ("std::cout << x;", "stmt"), ("v[0]++;", "stmt"), ("x < y", "expr"), ("x", "expr"), ("f(1) + 2", "expr"),
    ("if (a) b(); else c();", "stmt"), ("for (int i = 0; i < 3; ++i) { f(i); }\ng()", "stmt expr"),
    ("do { x(); } while (y);", "stmt"), ("try { f(); } catch (...) { g(); }", "stmt"), ("{ int x; }", "stmt"),
    ('auto s = R"(;}{)"; s', "var expr"), ("int x = 1; // ; {\nx", "var expr"), ("std::println(\"{}\", x);", "stmt"),
    ("return;", "stmt"), ("int a[2][2] = {{1, 2}, {3, 4}};", "var"), ("char c = ';';", "var"), ("int n = 1'000;", "var"),
])
def test_kinds(code, kinds):
    assert " ".join(i.kind for i in split(code)) == kinds


@pytest.mark.parametrize("code", ["int f() {", "int x = 1", "/* a", "f(", "if (x)", "#if 1\nint x;"])
def test_incomplete(code):
    with pytest.raises(Incomplete): split(code)


def test_variables_are_multiplied():
    kinds = lambda code, **k: [i.kind for i in split(code, **k)]
    assert kinds("double x = 2; x * x") == ["var", "expr"] and kinds("int n = 5; n * n;") == ["var", "stmt"] and kinds("a & b", variables={"a"}) == ["expr"]
    assert kinds("struct T {}; T * p;") == ["decl", "var"] and kinds("auto [a, b] = f(); a * b") == ["bind", "expr"]
    assert kinds("int x = 1; struct x {}; x * p;") == ["var", "decl", "var"]
