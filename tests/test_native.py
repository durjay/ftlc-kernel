import shutil, sys, threading, time
import pytest
from ftlc_kernel import native
from ftlc_kernel.engine import Session

MAC = sys.platform == "darwin"
mac = pytest.mark.skipif(not MAC, reason="libraries work on macOS")
CC = "clang" if MAC else "gcc"


def need(name):
    if not native.tool(native.find(name).compilers): pytest.skip(f"no compiler for {name}")


@pytest.fixture(scope="module")
def session():
    s = Session()
    yield s
    s.close()


@pytest.fixture
def cell(session):
    def run(code, **more):
        out = []
        r = session.execute(code, lambda n, t: out.append(t), lambda m, d: out.append(d.decode()), **more)
        r.out = "".join(out)
        return r
    return run


PROGRAMS = {
    "clang": ('int x = 4;\nprintf("%d\\n", x * x);', "16\n"), "gcc": ('#include <stdio.h>\nint main(void) { puts("main"); }', "main\n"),
    "clang++": ("auto f = [](auto x) { return x * 2; };\nif (f(1) == 2) { cout << f(4) << endl; }", "8\n"),
    "g++": ("vector<int> v{3, 1};\nsort(v.begin(), v.end());\ncout << v[0] << endl;", "1\n"),
    "rust": ('let v = vec![1, 2, 3];\nprintln!("{}", v.iter().sum::<i32>());', "6\n"), "swift": ("let a = [3, 1, 2].sorted()\nprint(a)", "[1, 2, 3]\n"),
    "go": ('import "strings"\ntype P struct{ X int }\nfunc (p P) up() int {\n  return p.X * 2\n}\np := P{1}\nfmt.Println(strings.Repeat("ab", p.up()))', "abab\n"),
    "fortran": ("integer :: v(3) = [1, 2, 3]\nprint '(i0)', sum(v)", "6\n"), "d": ("int twice(int x) { return 2 * x; }\nwriteln([3, 1, 2].sort.map!twice);", "[2, 4, 6]\n"),
    "cobol": ('DISPLAY "HELLO".', "HELLO\n"),
}


@pytest.mark.parametrize("name", PROGRAMS)
def test_programs(cell, name):
    need(name)
    code, out = PROGRAMS[name]
    r = cell(f"%%{name}\n{code}")
    assert (r.status, r.out) == ("ok", out), r.error
    assert "compile" not in cell(f"%%{name}\n{code}").timing_ms                      # the second time it is there


@mac
def test_objective_c_program(cell):
    r = cell('%%objc\nNSArray* a = @[@"x", @"y"];\nprintf("%lu\\n", a.count);')
    assert (r.status, r.out) == ("ok", "2\n"), r.error


@mac
def test_objective_cpp_program(cell):
    r = cell('%%objc++\nstd::vector<int> v{1, 2, 3};\nNSNumber* n = @(v.size());\nstd::cout << n.intValue << "\\n";')
    assert (r.status, r.out) == ("ok", "3\n"), r.error


LIBRARIES = {
    "objc": ('int letters(int n) { return (int)[@"abc" stringByPaddingToLength:n withString:@"x" startingAtIndex:0].length; }', "letters(5)", "5"),
    "objc++": ('#include <vector>\nextern "C" int both(int n) { std::vector<int> v(n); return (int)(v.size() + @"ab".length); }', "both(4)", "6"),
    "rust": ('#[no_mangle]\npub extern "C" fn total(p: *const f64, n: usize) -> f64 { println!("rust"); unsafe { std::slice::from_raw_parts(p, n) }.iter().sum() }', "total(v.data(), v.size())", "rust\n6.5"),
    "swift": ('@_cdecl("half") public func h(_ x: Double) -> Double { x / 2 }', "half(v[2])", "1.75"),
    "clang": ("static int own(int x) { return x; }\nint sq(int x) { return own(x) * x; }", "sq(7)", "49"),
    "clang++": ('#include <numeric>\ntemplate <class T> T twice(T x) { return 2 * x; }\nextern "C" double both(const double* p, size_t n) { return twice(std::accumulate(p, p + n, 0.0)); }\nextern "C" {\nint one() { return 1; }\n}', "both(v.data(), v.size()) + one()", "14"),
    "asm": ("// int add3(int, int);\n.globl _add3\n.p2align 2\n_add3: add w0, w0, w1\n add w0, w0, #3\n ret", "add3(4, 5)", "12"),
}


@mac
@pytest.mark.parametrize("name", LIBRARIES)
def test_libraries(cell, name):
    need(name)
    code, use, out = LIBRARIES[name]
    cell("std::vector<double> v{1, 2, 3.5};")
    r = cell(f"%%{name}\n{code}")
    assert r.status == "ok" and not r.warnings, r.error
    r = cell(use)
    assert (r.status, r.out) == ("ok", out), r.error


@mac
def test_library_state_lives_on_and_trials_do_not_change_it(cell):
    objc = "%%objc\n@interface Up : NSObject\n- (int)f:(NSString*)s;\n@end\n@implementation Up\n- (int)f:(NSString*)s { return (int)[[s uppercaseString] length]; }\n@end\nstatic int calls;\nint upper(const char* s) { @autoreleasepool { ++calls; return [[Up new] f:@(s)] * 100 + calls; } }"
    assert cell(objc).status == "ok"
    assert cell('upper("hello")').out == "501"
    assert cell('upper("hello")', trial=True).out == "502"
    assert cell('upper("hello")').out == "502"
    cell(objc.replace("* 100", "* 1000"))                     # other code: another library
    assert cell('upper("hello")').out == "5001"


@mac
def test_crash_in_a_library(cell):
    cell("int before = 5;")
    cell("%%clang\nint bad(int* p) { return *p; }")
    assert cell("bad(nullptr)").rolled_back
    assert cell("bad(&before)").out == "5"


@mac
def test_what_cannot_be_called(cell):
    r = cell("%%clang\nstruct P { int x; };\nint good(int x) { return x; }\nint odd(struct P p) { return p.x; }")
    assert r.defined == ["good"] and "'odd'" in r.warnings[0]
    r = cell("%%clang++\nint f(int x) { return x; }")
    assert r.status == "compile_error" and 'extern "C"' in r.error["message"]
    assert "comment" in cell("%%asm\n.globl _f\n_f: ret").error["message"]


@mac
def test_functions_of_the_system(cell):
    assert cell('extern "C" int abs(int); extern "C" unsigned geteuid();\ngeteuid() == geteuid()').out == "true"
    assert cell("abs(-3)").out == "3"


@pytest.mark.skipif(MAC, reason="Linux")
def test_no_libraries_on_linux(cell):
    r = cell("%%gcc\nint sq(int x) { return x * x; }")
    assert r.status == "compile_error" and "on Linux" in r.error["message"]


def test_errors(cell):
    r = cell(f"%%{CC}\nint x = y;")
    assert r.status == "compile_error" and "In[" in r.error["message"] and "]:2:9" in r.error["message"] and "native/" not in r.error["message"]
    r = cell(f"%%{CC}\nabort();")
    assert r.status == "crash" and "signal" in r.error["message"]
    r = cell(f'%%{CC}\nputs("a"); exit(3);')
    assert (r.status, r.out) == ("runtime_error", "a\n") and "exit code 3" in r.error["message"]
    assert "options" in cell(f'%%{CC} "a\nint x;').error["message"]
    r = cell("%%kotlin\nx")
    assert "unknown language %%kotlin" in r.error["message"] and "%%swift" in r.error["message"]


@pytest.mark.parametrize("name, code, where", [("rust", 'let x: i32 = "a";', "]:2:14"), ("go", "x := 1", "]:2"), ("swift", 'let x: Int = "a"', "]:2:14"),
                                               ("fortran", 'integer :: x\nx = "a"', "]:3:4"), ("d", 'int x = "a";', "](2)"), ("cobol", "DISPLAY X.", "]:2: error")])
def test_errors_name_the_line(cell, name, code, where):
    need(name)
    r = cell(f"%%{name}\n{code}")
    assert r.status == "compile_error" and where in r.error["message"] and "native/" not in r.error["message"], r.error


def test_no_compiler(cell, monkeypatch):
    monkeypatch.setattr(native, "tool", lambda names: None)
    r = cell("%%fortran\nprint *, 1\nend")
    assert r.status == "compile_error" and "no compiler for Fortran" in r.error["message"]


def test_options_reach_the_compiler(cell):
    assert cell(f"%%{CC} -DN=5 -O2\nprintf(\"%d %d\\n\", N, __OPTIMIZE__);").out == "5 1\n"


def test_stop(session, cell):
    threading.Timer(1.5, session.interrupt).start()
    t = time.time()
    r = cell(f'%%{CC}\n#include <unistd.h>\nputs("on"); fflush(stdout); for (;;) sleep(1);')
    assert (r.status, r.out) == ("interrupted", "on\n") and time.time() - t < 4


def test_whole_programs(cell, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for name, code in (("fortran", "module m\n integer :: k = 4\nend module\nprogram p\n use m\n print '(i0)', k\nend program p"), ("d", "import std.stdio;\nvoid main() { writeln(4); }"),
                       ("cobol", "IDENTIFICATION DIVISION.\nPROGRAM-ID. P.\nDATA DIVISION.\nWORKING-STORAGE SECTION.\n01 K PIC 9 VALUE 4.\nPROCEDURE DIVISION.\n    DISPLAY K.\n    STOP RUN.")):
        if native.tool(native.find(name).compilers): assert cell(f"%%{name}\n{code}").out == "4\n"
    assert not list(tmp_path.iterdir())                      # nothing is left beside the notebook


def test_gcc_is_gcc(cell):
    if MAC and native.tool(native.find("gcc").compilers).endswith("/gcc"): pytest.skip("only clang here")
    assert cell('%%gcc\n#ifdef __clang__\nputs("clang");\n#else\nputs("gcc");\n#endif').out == "gcc\n"


def test_commands():
    def command(name, compiler, *options): return " ".join(native.command(name, compiler, native.Unit(""), list(options), "cell.x", "out"))
    assert command("fortran", "gfortran", "-lblas") == "gfortran -O1 -J . cell.x -lblas -o out"
    assert command("ada", "gnatmake") == "gnatmake -q cell.x -o out"
    assert command("cobol", "cobc") == "cobc -x -free -o out cell.x"
    assert command("d", "ldc2", "-O") == "ldc2 -O -of=out cell.x"


def test_reading():
    def names(name, code):
        u = native.read(name, code, "c")
        return u.library, [(f.name, f.result, f.params) for f in u.functions], u.skipped
    assert names("rust", '// #[no_mangle] pub extern "C" fn no() {}\n#[unsafe(no_mangle)] pub unsafe extern "C" fn f(a: *mut i32, b: std::os::raw::c_int, c: bool) -> u8 { b\'{\' }') == (True, [("f", "uint8_t", ["int32_t *", "int", "bool"])], [])
    assert names("rust", "fn helper<'a>(x: &'a str) -> char { 'x' }\nfn main() {}") == (False, [], [])
    assert names("rust", '#[no_mangle] pub extern "C" fn f(s: &str) {}') == (True, [], ["f"])
    assert names("swift", '@_cdecl("a") public func b(_ x: UnsafePointer<Int32>?, n y: Int = 3) { }') == (True, [("a", "void", ["int32_t const *", "long"])], [])
    assert names("clang", 'const char* f(unsigned x, double a[], long) { if (x) { return "}"; } return 0; }\nint later(int);') == (True, [("f", "const char *", ["unsigned", "double *", "long"])], [])
    assert names("clang", "for (int i = 0; i < 3; i++) { x(); }") == (False, [], [])
