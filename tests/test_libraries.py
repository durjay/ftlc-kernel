import io, os, tarfile
import pytest
from ftlc_kernel import explore, replay
from ftlc_kernel.engine import Session, once
from ftlc_kernel.libraries import KNOWN, LibraryError, find, take

ID = "0123456789abcdef0123456789abcdef01234567"


@pytest.fixture
def cell(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    s = Session()
    def run(code, status="ok", text="", **kw):
        out, shown = [], []
        r = s.execute(code, lambda n, t: out.append(t), lambda m, d: shown.append(d.decode()), on_rich=lambda x: shown.append(x.text()), ask=once(text), **kw)
        assert r.status == status, (r.status, r.error)
        run.r, run.out = r, "".join(out)
        return shown[-1] if shown else ""
    run.s = s
    yield run
    s.close()


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def test_lines_at_the_top():
    assert take("// notes\n%use fmt // for text\n  %use ./a b.cpp\nint x; // %use c") == ("// notes\n\n\nint x; // %use c", ["fmt", "./a b.cpp"])
    assert take("int a = 7, use = 2;\n%use;") == ("int a = 7, use = 2;\n%use;", []) and take("%user") == ("%user", [])
    assert take("%use") == ("", [""])


def test_headers_beside_the_notebook(cell, tmp_path):
    write(tmp_path / "side.h", "inline int side() { return 11; }\n")
    write(tmp_path / "version", "#error the wrong one\n")
    assert cell('#include "side.h"\n#include <version>\nside()') == "11"
    write(tmp_path / "side.h", "inline int side() { return 12; }\n")
    assert cell("side()") == "12"                            # a change of the file counts at once


def test_a_folder(cell, tmp_path):
    write(tmp_path / "my lib/mine.h", "#pragma once\nint twice(int);\n")
    write(tmp_path / "my lib/src/mine.cpp", '#include "../mine.h"\nint twice(int x) { return 2 * x; }\n')
    write(tmp_path / "my lib/app.cpp", "#include <cstdio>\nint main(int, char**) { return 1; }\n")
    write(tmp_path / "my lib/VERSION", "1.0\n")
    assert cell('%use "./my lib"\n#include <mine.h>\n#include <version>\ntwice(4)') == "8" and "1 source file" in cell.out
    assert cell("twice(5)") == "10"
    write(tmp_path / "my lib/more.c", "int more(void) { return 3; }\n")
    assert cell('extern "C" int more(); more() + twice(1)') == "5"      # a new file counts too
    cell("%use ./my\\ lib")
    assert not cell.out                                       # it was in use already


def test_one_file(cell, tmp_path):
    write(tmp_path / "util.cpp", "int util() { return 6; }\n")
    assert cell("%use util.cpp\nint util(); util()") == "6"
    cell("%use")
    assert "util.cpp: 1 source file" in cell.out and "fmt" in cell.out


def test_what_does_not_compile_is_not_used(cell, tmp_path):
    write(tmp_path / "bad/a.cpp", "int f() { return nope; }\n")
    cell("int x = 1;")
    cell("%use ./bad\nx = 2;", "runtime_error")
    assert cell.r.error["name"] == "LibraryError" and "nope" in cell.r.error["message"] and not cell.s.libs
    assert cell("x") == "1"


@pytest.mark.parametrize("line, says", [
    ("nothing", "%use ./nothing"), ("./nothing", "there is no"), ("owner/../x", "no library"), ("fmt@--help", "not a version"), ("./ -O3", "not possible"),
    ("./ -I/usr/include", "not possible"), ("./ ../secret.cpp", "not possible"), ("./ none.cpp", "has no none.cpp"), ('"a', "cannot read")])
def test_what_is_wrong(cell, line, says):
    cell(f"%use {line}", "runtime_error")
    assert says in cell.r.error["message"]


def test_places_in_the_cell_stay(cell, tmp_path):
    write(tmp_path / "side.h", "")
    code = "%use side.h\nvector<int> v;\nv.push_bak(3);"
    cell(code, "compile_error")
    assert cell.r.diagnostics[0]["line"] == 3 and cell.r.fixed_code == code.replace("bak", "back")
    assert cell.s.is_complete("%use side.h\nint f() {") == "incomplete" and cell.s.is_complete("%use side.h") == "complete"


def test_replay_and_ranges(cell, tmp_path):
    write(tmp_path / "side.h", "inline int side(int a) { return a + 1; }\n")
    code = '%use side.h\n#include "side.h"\nint n = 1;\nn = side(n);\nn'
    cell(code)
    assert [l["values"] for l in replay.record(cell.s, code).lines()][-1] == [[2]]
    assert [x.text for x in explore.literals("%use fmt@12\nint n = 1;")] == ["1"]


# ---- downloads
def archive(files, commit=ID, links=()):
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w:gz", format=tarfile.PAX_FORMAT, pax_headers={"comment": commit} if commit else {}) as t:
        for name, text in files.items():
            m = tarfile.TarInfo(name)
            m.size = len(text)
            t.addfile(m, io.BytesIO(text.encode()))
        for name, to in links:
            m = tarfile.TarInfo(name)
            m.type, m.linkname = tarfile.SYMTYPE, to
            t.addfile(m)
    return data.getvalue()


class Web:
    """Stands in for curl."""
    def __init__(self, **pages): self.pages, self.asked = pages, []
    def __call__(self, command):
        url = command[-1]
        self.asked.append(url)
        page = next((p for k, p in self.pages.items() if url.endswith("/" + k.replace("_", "."))), None)
        if page is None: return 22, "404"
        with open(command[command.index("-o") + 1], "wb") as f: f.write(page)
        return 0, ""


def test_download(tmp_path):
    web, said = Web(v1_2=archive({"x-1.2/include/x.h": "int x;", "x-1.2/src/x.cc": "int x = 1;"}, links=[("x-1.2/include/out.h", "/etc/hosts")])), []
    lib = find("me/x@1.2 src/*.cc -DX=1", tmp_path, tmp_path / "c", web, said.append)
    assert [u.split("/")[-1] for u in web.asked] == ["1.2", "v1.2"] and "downloading me/x 1.2" in said[0]
    assert lib.headers() == ["-DX=1", "-I", str(lib.root / "include")] and [p.name for p in lib.files()] == ["x.cc"]
    assert not (lib.root / "include/out.h").exists()          # links may point anywhere
    again = find("me/x@1.2", tmp_path, tmp_path / "c", web, download=False)
    assert again.root == lib.root and len(web.asked) == 2     # kept, even if the tag moves


def test_newest_state_says_how_to_stay(tmp_path):
    web, said = Web(HEAD=archive({"x/x.h": ""})), []
    lib = find("https://github.com/me/x", tmp_path, tmp_path / "c", web, said.append)
    assert lib.version == ID[:10] and f"%use me/x@{ID[:10]}" in said[-1]
    assert find(f"me/x@{ID[:10]}", tmp_path, tmp_path / "c", web, download=False).root == lib.root


@pytest.mark.parametrize("data, says", [
    (archive({"fmt/a.h": ""}), "instead of"), (b"<html>", "not an archive"), (archive({"fmt/a.h": ""}, commit=""), "not the source"),
    (archive({"../../evil.h": "x"}), "not an archive")], ids=["other commit", "no archive", "no commit", "leaves its folder"])
def test_bad_downloads(tmp_path, data, says):
    with pytest.raises(LibraryError, match=says): find("fmt", tmp_path, tmp_path / "c/d", Web(**{KNOWN["fmt"][2]: data}))
    assert not list(tmp_path.rglob("evil.h"))
    with pytest.raises(LibraryError): find("fmt", tmp_path, tmp_path / "c/d", Web(), download=False)


def test_a_trial_downloads_nothing(cell, monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "empty"))
    cell("%use me/nothing_like_this\n1", "runtime_error", trial=True)
    assert "run the cell" in cell.r.error["message"]


USES = {
    "cli11": ('int n = 0; CLI::App app{"t"}; app.add_option("-n", n); app.parse("-n 5"); n', "5"),
    "doctest": ('int fac(int n) { return n < 2 ? 1 : n * fac(n - 1); }\nTEST_CASE("fac") { CHECK(fac(3) == 6); }\ndoctest::Context().run()', "0"),
    "eigen": ("Eigen::Matrix2d m; m << 1, 2, 3, 4; Eigen::MatrixXd i = Eigen::MatrixXd::Identity(9, 9) * 2; m.determinant() + i.inverse().trace()", "2.5"),
    "fmt": ('fmt::format("{:>5}|{:.2f}", 42, 3.14159)', '"   42|3.14"'),
    "glm": ("glm::vec3 a{1, 2, 3}; glm::dot(a, a)", "14"),
    "json": ('auto j = nlohmann::json::parse(R"({"a": [1, 2.5]})"); j["a"]', "[\n  1,\n  2.5\n]"),
    "magic_enum": ("enum class Color { Red, Green }; std::string(magic_enum::enum_name(Color::Green))", '"Green"'),
    "pugixml": ('pugi::xml_document d; d.load_string("<a x=\\"7\\"/>"); d.child("a").attribute("x").as_int()', "7"),
    "range-v3": ("ranges::accumulate(ranges::views::iota(1, 6) | ranges::views::transform([](int x) { return x * x; }), 0)", "55"),
    "spdlog": ("spdlog::get_level() == spdlog::level::info", "true"),
    "stb": ("stbi_failure_reason() == nullptr", "true"),
    "tinyxml2": ('tinyxml2::XMLDocument d; d.Parse("<a x=\\"7\\"/>"); d.RootElement()->IntAttribute("x")', "7"),
    "toml++": ('auto t = toml::parse("[a]\\nx = 5"); t["a"]["x"].value_or(0)', "5"),
    "yaml-cpp": ('YAML::Load("{a: [1, 7]}")["a"][1].as<int>()', "7"),
    "zlib": ('crc32(0, (const Bytef*)"abc", 3)', "891568578"),
}


@pytest.mark.skipif(not os.environ.get("FTLC_KERNEL_DOWNLOADS"), reason="downloads; set FTLC_KERNEL_DOWNLOADS=1")
@pytest.mark.parametrize("name", KNOWN)
def test_known_libraries(cell, name):
    before = "#define STB_IMAGE_IMPLEMENTATION\n" if name == "stb" else ""
    assert cell(f"%use {name}\n{before}#include <{KNOWN[name][6]}>\n{USES[name][0]}") == USES[name][1], cell.out


# ---- values and tests
def test_json_values(cell):
    cell("struct J { int a; std::string dump(int n = -1) const { return n < 0 ? \"{\\\"a\\\":1}\" : \"{\\n  \\\"a\\\": 1\\n}\"; } int* begin() const { return nullptr; } int* end() const { return nullptr; } };")
    assert cell("J{1}") == '{\n  "a": 1\n}'
    cell("vector<J> many{J{1}, J{2}};")
    assert cell("many") == '[{"a":1},{"a":1}]'


def test_cases(cell):
    cell("struct Case { Case(void (*f)()) { all().push_back(f); } static vector<void (*)()>& all() { static vector<void (*)()> v; return v; } };\n"
         "#define JOIN2(a, b) a##b\n#define JOIN(a, b) JOIN2(a, b)\n#define TEST_CASE(name) static void JOIN(f, __LINE__)(); static Case JOIN(c, __LINE__)(JOIN(f, __LINE__)); static void JOIN(f, __LINE__)()\nint ran = 0;")
    cell('TEST_CASE("one") { ran += 1; }')
    cell('\nTEST_CASE("two") { ran += 10; }')
    assert cell("for (auto f : Case::all()) f();\nran") == "11"
    cell('\nTEST_CASE("two") { ran += 100; }')               # the same title: a new version
    assert cell("for (auto f : Case::all()) f();\nran") == "112"


# ---- std::cin
def test_input(cell):
    assert cell('int a, b; std::cout << "two? "; std::cin >> a >> b; a + b', text="3 4\n") == "7" and cell.out == "two? "
    assert cell("string s; getline(cin, s); s", text="hello you") == '"hello you"'        # nothing is left of the last cell
    assert cell("int n = 0; string l; while (getline(cin, l)) ++n; n", text="a\nb\nc\n") == "3"
    assert cell("int m = 0; for (string l; getline(cin, l);) m += l.size(); m", text="x" * 100000 + "\ny") == "100001"


def test_no_input(cell):
    assert cell("int a = 5; bool got = bool(cin >> a); got") == "false" and "no more input" in cell.r.warnings[0]
    assert cell("int b = 5; bool two = bool(cin >> b); two", text="7", trial=True) == "false"            # dragging a number asks nobody


def test_asked_line_by_line(cell):
    lines, out = ["1", "2"], []
    r = cell.s.execute("int x, y; cin >> x; cout << x << endl; cin >> y; x + y", lambda n, t: out.append(t), lambda m, d: out.append(d.decode()), ask=lambda: lines.pop(0) if not out.append("?") else "")
    assert r.status == "ok" and "".join(out) == "?1\n?3"


@pytest.mark.parametrize("code, lines, want, asked", [
    ('int a; printf("a? "); scanf("%d", &a); a', ["3"], "3", 1),
    ("int a, b; int n = scanf(\"%d %d\", &a, &b); to_string(n) + ':' + to_string(a + b)", ["3", "", "4"], '"2:7"', 3),        # goes on over lines, as in a terminal
    ("int a, b, c; cin >> a; scanf(\"%d\", &b); cin >> c; a * 100 + b * 10 + c", ["1 2 3"], "123", 1),                       # they share a line
    ("int a; double x; char w[20]; std::scanf(\"%d,%lf %19s\", &a, &x, w); string(w) + to_string(a + int(x))", ["3,4.5 abc"], '"abc7"', 1),
    ("int a = 1, n = scanf(\"%d\", &a); n * 10 + a", ["x"], "1", 1),                                                       # what does not fit asks for no more
    ("int a = 1, n = scanf(\"%d\", &a); n * 10 + a", [], "-9", 1),
    ("char w[9]; scanf(\" %8[^:]:\", w); int c = getchar(); string(w) + char(c)", ["ab:c"], '"abc"', 1),
    ("char l[50]; string all; while (fgets(l, 50, stdin)) all += l; all", ["a b", "c"], '"a b\\nc\\n"', 3),
    ("int n = 0, c; while ((c = getchar()) != EOF) n += c == 'x'; n", ["xx", "ax"], "3", 3),
    ("char c = 0; cin.get(c); cin.unget(); string s; cin >> s; s", ["hey"], '"hey"', 1),
    ("string s; cin >> s; cin.ignore(99, '\\n'); string l; getline(cin, l); s + l", ["a b", "c d"], '"ac d"', 2),
    ("char* l = nullptr; size_t n = 0; string all; while (getline(&l, &n, stdin) > 0) all += l; free(l); all", ["a b", "c"], '"a b\\nc\\n"', 3),
    ("char* l = nullptr; size_t n = 0; auto k = getdelim(&l, &n, ';', stdin); string s(l); free(l); s + to_string(k)", ["a", "b;c"], '"a\\nb;4"', 2),
    ("char b[9] = {}; auto n = fread(b, 2, 2, stdin); string(b) + to_string(n)", ["abc"], '"abc\\n2"', 1),
    ("#include <unistd.h>\nchar b[9] = {}; auto n = read(0, b, 8); string(b) + to_string(n)", ["abc"], '"abc\\n4"', 1),
    ("#include <unistd.h>\nchar b[9] = {}; auto n = ::read(STDIN_FILENO, b, 8); n", [], "0", 1),
    ("char b[9] = {}; cin.read(b, 5); char u[9]; cin.getline(u, 9); string t; getline(cin, t); string(b) + u + t", ["abc", "def", "g"], '"abc\\ndefg"', 3),      # the members are others
])
def test_c_input(cell, code, lines, want, asked):
    left, asks, out = list(lines), [], []
    r = cell.s.execute(code, lambda n, t: None, lambda m, d: out.append(d.decode()), ask=lambda: asks.append(1) or (left.pop(0) if left else None))
    assert r.status == "ok", (r.error, r.diagnostics)
    assert out == [want] and len(asks) == asked and not left


@pytest.mark.parametrize("code, lines, want, asked", [
    ('int a, b; printf("two? "); scanf("%d %d", &a, &b);\na + b', ["3", "4"], "two? 7\n", 2),
    ("#include <stdio.h>\n#include <stdlib.h>\nint main(void) { char *l = 0; size_t n = 0; while (getline(&l, &n, stdin) > 0) printf(\"<%s>\", l); free(l); }", ["ab", "c"], "<ab\n><c\n>", 3),
    ("#include <unistd.h>\nchar b[9] = {0}; long n = read(0, b, 8); printf(\"%ld %s\", n, b);", ["hey"], "4 hey\n", 1),
    ("char b[9] = {0}; fread(b, 1, 5, stdin); printf(\"%s|%c\", b, getchar());", ["hey", "you"], "hey\ny|o", 2),
    ("char l[9]; fgets(l, 9, stdin); puts(l);", ["x"], "x\n\n", 1),
    ("int getline(char s[], int most) { int c, n = 0; while (n < most - 1 && (c = getchar()) != EOF && c != '\\n') s[n++] = c; s[n] = 0; return n; }\nchar l[9]; printf(\"%d\", getline(l, 9)); puts(l);", ["abc"], "3abc\n", 1),      # as in the book
])
def test_input_in_c(cell, code, lines, want, asked):
    left, asks, out = list(lines), [], []
    r = cell.s.execute("%%c\n" + code, lambda n, t: out.append(t), ask=lambda: asks.append(1) or (left.pop(0) if left else None))
    assert r.status == "ok", (r.error, r.diagnostics)
    assert "".join(out) == want and len(asks) == asked and not left


def test_mistakes_in_c_that_reads(cell):
    for code, line in (('%%c\nint x;\nscanf("%d", &x);\nx = y;', 4), ('%%c\n#include <stdio.h>\nint main(void) {\n  int x; scanf("%d", &x);\n  x = y;\n}', 5)):
        cell(code, status="compile_error")
        assert cell.r.diagnostics[0]["line"] == line
    cell("%%c\nint x; scanf(\"%d\", &x);", text="7", trial=True)
    assert "no more input" not in str(cell.r.warnings)


def test_files_are_read_as_before(cell, tmp_path):
    (tmp_path / "t").write_text("4 5\nline\n")
    assert cell(f'FILE* f = fopen("{tmp_path}/t", "r"); int a, b, c; int n = fscanf(f, "%d %d %d", &a, &b, &c); char l[9]; fgets(l, 9, f); fclose(f); scanf("%d", &c); to_string(n * 100 + a * 10 + b) + l + to_string(c)', text="6") == '"245line\\n6"'
    assert cell("int getchar() { return 7; } getchar()") == "7"
    assert cell('int q; scanf("%d", &q); q * 10 + getchar()', text="4") == "47"                         # one of its own beside one of ours


def test_own_files_with_our_names(cell, tmp_path):
    for n in ("input.h", "input.hpp", "plot.hpp", "prelude.hpp", "share.hpp"): write(tmp_path / n, f"inline int mine_{n.replace('.', '_')} = 5;")
    assert cell("int a; cin >> a; a", text="7") == "7"
    cell('%%c\nint x; scanf("%d", &x); x', text="7")
    assert cell.out == "7\n" and "plot" in cell("plot(vector{1, 2})").lower()
    assert cell('#include "input.h"\n#include "input.hpp"\n#include "plot.hpp"\nmine_input_h + mine_input_hpp + mine_plot_hpp') == "15"


def test_stopped_while_waiting(cell):
    def ask():
        cell.s.interrupt()
        return None
    cell("int z = 1;")
    r = cell.s.execute("z = 2; int q; cin >> q; for (;;);", ask=ask)
    assert r.status == "interrupted" and cell("z") == "1"


@pytest.mark.parametrize("code", ["int q; cin >> q;", 'jup::html("x"); for (;;);'])
def test_stopped_while_an_answer_is_on_its_way(cell, code):
    """The answer may come when the cell is gone. It must not become a part of the next command."""
    cell("int z = 1;")
    for _ in range(30):
        r = cell.s.execute(f"z = 2; {code}", on_display=lambda m, d: cell.s.interrupt(), ask=cell.s.interrupt)
        assert r.status == "interrupted" and cell("z") == "1"
