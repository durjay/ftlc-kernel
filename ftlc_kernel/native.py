"""Cells for other compilers: %%objc, %%swift, %%rust, %%go, %%asm, %%clang, ... with compiler options after the name.

A cell is one of two things. A program runs in a process of its own; where the language needs a main and there is none, the statements
become one. A cell that exports C functions becomes a library, and C++ cells call these functions by name, in the same process, so a
pointer to a C++ vector works. FTLC cannot link objects of other compilers; the library is loaded at run time (native.hpp).
"""
from __future__ import annotations
import hashlib, os, re, select, shlex, shutil, signal, subprocess, sys
from dataclasses import dataclass, field
from pathlib import Path

MAC = sys.platform == "darwin"
PLACES = ["~/.cargo/bin", "/opt/homebrew/opt/rustup/bin", "/opt/homebrew/bin", "/usr/local/bin", "/usr/local/go/bin", "~/.ghcup/bin"]


@dataclass
class Language:
    title: str
    compilers: tuple                     # the first one found is used
    ext: str
    args: tuple = ()                     # always
    level: tuple = ()                    # unless the cell says something about optimization
    before: tuple = ()                   # between the compiler and everything else
    library: tuple | None = None         # what makes a library; None: only programs
    get: str = ""                        # how to get the compiler


# On macOS `gcc` is clang under another name; Homebrew's has its version in the name.
def gnu(name): return (*(f"{name}-{n}" for n in range(20, 12, -1)), name) if MAC else (name,)


C = dict(level=("-O1",), library=("-dynamiclib" if MAC else "-shared", "-fPIC"), get="xcode-select --install" if MAC else "the package gcc or clang")
OBJC = dict(C, args=("-fobjc-arc", "-framework", "Foundation") if MAC else ())
LANGUAGES = {
    "clang": Language("C", ("clang",), ".c", **C), "gcc": Language("C", gnu("gcc"), ".c", **C),
    "clang++": Language("C++", ("clang++",), ".cpp", args=("-std=c++20",), **C), "g++": Language("C++", gnu("g++"), ".cpp", args=("-std=c++20",), **C),
    "objc": Language("Objective-C", ("clang", "gcc"), ".m", **OBJC), "objc++": Language("Objective-C++", ("clang++", "g++"), ".mm", **{**OBJC, "args": ("-std=c++20", *OBJC["args"])}),
    "asm": Language("Assembly", ("clang", "gcc"), ".S", **{**C, "level": ()}),
    "swift": Language("Swift", ("swiftc",), ".swift", args=("-suppress-warnings",), level=("-Onone",), library=("-emit-library", "-parse-as-library"), get="Xcode or swift.org"),
    "rust": Language("Rust", ("rustc",), ".rs", args=("--edition", "2021", "--crate-name", "cell", "--color", "never", "-A", "unused"), level=("-C", "opt-level=1"), library=("--crate-type", "cdylib"), get="rustup.rs"),
    "go": Language("Go", ("go",), ".go", before=("build",), get="go.dev"),
    "fortran": Language("Fortran", ("gfortran", "flang", "flang-new"), ".f90", level=("-O1",), get="the package gfortran or gcc"),
    "d": Language("D", ("gdc", "ldc2", "dmd"), ".d", get="the package gdc or ldc"),
    "ada": Language("Ada", ("gnatmake",), ".adb", before=("-q",), get="the package gnat"),
    "modula2": Language("Modula-2", ("gm2",), ".mod", args=("-fiso",), get="the package gm2"),
    "cobol": Language("COBOL", ("cobc", "gcobol"), ".cob", get="the package gnucobol"),
}
ALSO = {"c++": "clang++" if MAC else "g++", "cpp": "clang++" if MAC else "g++", "objective-c": "objc", "golang": "go", "rs": "rust", "s": "asm", "f90": "fortran", "m2": "modula2"}


def find(name: str) -> Language | None: return LANGUAGES.get(ALSO.get(name, name))


def tool(names: tuple) -> str | None:
    return shutil.which(names[0]) or next((p for n in names for p in [shutil.which(n) or shutil.which(n, path=os.pathsep.join(map(os.path.expanduser, PLACES)))] if p), None)


@dataclass
class Function:
    name: str
    result: str
    params: list                         # C types


@dataclass
class Unit:
    """What a cell becomes."""
    text: str
    library: bool = False
    functions: list = field(default_factory=list)
    skipped: list = field(default_factory=list)      # exported, but with types that C++ cells cannot pass


def masked(code: str, quotes: str = "\"'", line: str = "//", nested: bool = False) -> str:
    """The code with blanks for comments and for what is in quotes; every character keeps its place."""
    out, i = list(code), 0

    def blank(a, b):
        for k in range(a, min(b, len(code))):
            if code[k] != "\n": out[k] = " "
    while i < len(code):
        if line and code.startswith(line, i): end = code.find("\n", i); end = len(code) if end < 0 else end; blank(i, end); i = end
        elif code.startswith("/*", i):
            end, deep = i + 2, 1
            while end < len(code) and deep:
                if code.startswith("*/", end): deep -= 1; end += 2
                elif nested and code.startswith("/*", end): deep += 1; end += 2
                else: end += 1
            blank(i, end); i = end
        elif code.startswith('"""', i): end = code.find('"""', i + 3); end = len(code) if end < 0 else end + 3; blank(i, end); i = end
        elif code[i] in quotes:
            if code[i] == "'" and not re.match(r"'(\\[^\n]{1,10}?|[^\\\n])'", code[i:i + 13]): i += 1; continue     # a lifetime of Rust, 1'000
            end = i + 1
            while end < len(code) and code[end] != code[i] and (code[end] != "\n" or code[i] == "`"): end += 2 if code[end] == "\\" and code[i] != "`" else 1
            blank(i + 1, end); i = end + 1
        else: i += 1
    return "".join(out)


def flat(text: str) -> str:
    """Without what is inside of braces."""
    out, deep = [], 0
    for c in text:
        if c == "}": deep = max(0, deep - 1)
        out.append(c if not deep or c == "\n" else " ")
        if c == "{": deep += 1
    return "".join(out)


C_WORDS = {"void", "char", "short", "int", "long", "float", "double", "signed", "unsigned", "const", "bool", "size_t", "ptrdiff_t", "intptr_t", "uintptr_t", *(f"{u}int{n}_t" for u in ("", "u") for n in (8, 16, 32, 64))}


def c_type(text: str, named: bool = False) -> str | None:
    """A type of C as C++ takes it, or None. With `named`, a name may follow, as in a parameter."""
    text = re.sub(r"\b(?:_Nonnull|_Nullable|restrict|__restrict|extern|inline)\b", " ", text).replace("_Bool", "bool")
    if m := re.search(r"\[[^\]]*\]\s*$", text): text = re.sub(r"(\w+)?\s*$", r"* \1", text[:m.start()], count=1)
    parts = re.findall(r"\w+|\*|\S", text)
    if named and len(parts) > 1 and re.match(r"[A-Za-z_]", parts[-1]) and parts[-1] not in C_WORDS: parts.pop()
    return " ".join(parts) if parts and set(parts) <= C_WORDS | {"*"} and set(parts) - {"const", "*"} else None


def c_function(result: str, name: str, params: str) -> Function | None:
    r = c_type(result)
    ps = [] if params.strip() in ("", "void") else [c_type(p, True) for p in params.split(",")]
    return Function(name, r, ps) if r and all(ps) else None


FIXED = {**{f"{a}{n}": f"{b}int{n}_t" for a, b in (("i", ""), ("u", "u"), ("Int", ""), ("UInt", "u")) for n in (8, 16, 32, 64)}, "f32": "float", "f64": "double", "isize": "long", "usize": "unsigned long", "bool": "bool", "()": "void",
         "c_int": "int", "c_uint": "unsigned", "c_char": "char", "c_long": "long", "c_ulong": "unsigned long", "c_double": "double", "c_float": "float", "c_void": "void",
         "Int": "long", "UInt": "unsigned long", "Double": "double", "Float": "float", "Bool": "bool", "Void": "void", "CInt": "int", "CChar": "char", "CDouble": "double", "CFloat": "float", "CLong": "long"}


def rust_type(t: str) -> str | None:
    t = t.strip()
    if m := re.fullmatch(r"\*\s*(const|mut)\s+(.+)", t): return (inner := rust_type(m[2])) and f"{inner} {'const ' * (m[1] == 'const')}*"
    return FIXED.get(t.split("::")[-1])


def swift_type(t: str) -> str | None:
    t = t.strip().rstrip("?!").strip()
    if m := re.fullmatch(r"Unsafe(Mutable)?Pointer\s*<(.+)>", t): return (inner := swift_type(m[2])) and f"{inner} {'' if m[1] else 'const '}*"
    if m := re.fullmatch(r"Unsafe(Mutable)?RawPointer", t): return "void *" if m[1] else "const void *"
    return FIXED.get(t)


def pieces(params: str) -> list[str]:
    """Split at commas that are not inside of <> or ()."""
    out, deep, last = [], 0, 0
    for i, c in enumerate(params):
        deep += (c in "<([") - (c in ">)]" and params[i - 1:i] != "-")
        if c == "," and not deep: out.append(params[last:i]); last = i + 1
    return [p for p in [*out, params[last:]] if p.strip()]


def typed(code: str, see: str, pattern: str, kind) -> tuple[list, list]:
    """Exported functions of Rust and Swift: `pattern` finds name and what comes before the parameters."""
    good, bad = [], []
    for m in re.finditer(pattern, see):
        name = code[m.start("name"):m.end("name")]
        end, deep = m.end(), 1
        while end < len(see) and deep: deep += (see[end] == "(") - (see[end] == ")"); end += 1
        back = re.match(r"\s*->\s*([^{]+?)\s*(?:\bwhere\b|\{)", see[end:])
        result = kind(back[1]) if back else "void"
        params = [kind(p.split(":", 1)[-1].split("=")[0]) for p in pieces(see[m.end():end - 1])]
        if result and all(params): good.append(Function(name, result, params))
        else: bad.append(name)
    return good, bad


GO_PACKAGES = {n.split("/")[-1]: n for n in ("fmt", "math", "math/rand", "math/big", "strings", "strconv", "sort", "os", "time", "errors", "sync", "bufio", "bytes", "slices", "maps", "regexp", "unicode", "encoding/json", "path/filepath", "runtime", "context", "io")}


def go(code: str, cell: str) -> str:
    see = masked(code, "\"'`")
    if re.search(r"^\s*package\s+\w+", see, re.M): return code
    top, body, shape, at = [], [], flat(see), 0
    has_main = bool(re.search(r"^func\s+main\s*\(", shape, re.M))
    lines, shapes, k = code.split("\n"), shape.split("\n"), 0
    imported = set(re.findall(r'"([\w/.-]+)"', " ".join(re.findall(r"^import\s*(?:\([^)]*\)|[^\n]*)", code, re.M))))
    while k < len(lines):
        end = k + 1
        if start := re.match(r"(import|func|type|const|var)\b", shapes[k]):
            deep = lambda: sum(masked("\n".join(lines[k:end]), "\"'`").count(a) - masked("\n".join(lines[k:end]), "\"'`").count(b) for a, b in ("{}", "()"))
            while end < len(lines) and deep() > 0: end += 1
        ours = start and (has_main or start[1] in ("import", "func", "type"))
        (top if ours else body).append((start and start[1] == "import", f"//line {cell}:{k + 1}\n" + "\n".join(lines[k:end])))
        k = end
    more = [p for n, p in GO_PACKAGES.items() if p not in imported and re.search(rf"(?<![\w.]){n}\.[A-Z]", see)]
    out = ["package main", *(f'import "{p}"' for p in more), *(t for i, t in top if i), *(t for i, t in top if not i)]
    if not has_main: out += ["func main() {", *(t for _, t in body), "}"]
    elif body: out += [t for _, t in body]
    return "\n".join(out) + "\n"


def c_family(name: str, code: str, cell: str) -> Unit:
    plus, objc = name.endswith("++"), name.startswith("objc")
    line = f'#line 1 "{cell}"\n'
    head = "#import <Foundation/Foundation.h>\n" if objc and MAC else ""
    see = masked(code)
    see = re.sub(r"^[ \t]*#(?:[^\n\\]|\\\n|\\.)*", lambda m: re.sub(r"[^\n]", " ", m[0]), see, flags=re.M)
    own = re.sub(r"@(?:interface|implementation|protocol)\b.*?@end\b", lambda m: re.sub(r"[^\n]", " ", m[0]), see, flags=re.S)
    if re.search(r"(?<![\w.])main\s*\(", flat(own)): return Unit(head + line + code)
    outside = own
    if plus:                                                 # only what has the name of C
        outside = re.sub(r'extern\s*"[^"\n]*"\s*\{', lambda m: " " * (len(m[0]) - 1) + "\x01", own)
        parts, k = [], 0
        for m in re.finditer("\x01", outside):               # extern "C" { ... }: its inside counts
            end, deep = m.end(), 1
            while end < len(outside) and deep: deep += (outside[end] == "{") - (outside[end] == "}"); end += 1
            parts.append(outside[m.end():end - 1])
        single = [m[0] for m in re.finditer(r'extern\s*"[^"\n]*"\s*(?!\{)[^{};]*\{\}', re.sub(r"\{[^{}]*\}", "{}", flat(outside).replace("\x01", " ")))]
        outside = "\n".join([*parts, *(re.sub(r'extern\s*"[^"\n]*"', "", s) for s in single)])
    shape = re.sub(r"\{\s*\}", "{}", flat(outside))
    good, bad = [], []
    defined = r"(?:^|(?<=[;}]))\s*((?:[A-Za-z_]\w*[\s*]+)+)(\w+)\s*\(([^(){};]*)\)\s*\{\}"
    for m in re.finditer(defined, shape):
        if re.search(r"\b(?:static|else|return)\b", m[1]): continue
        f = c_function(m[1], m[2], m[3])
        if f: good.append(f)
        else: bad.append(m[2])
    whole = re.sub(r"\{\s*\}", "{}", flat(own))
    if good or bad or "@implementation" in see or re.search(r"\w\s*\([^(){};]*\)\s*(?:const\s*)?\{\}", re.sub(r"\b(?:if|for|while|switch)\s*\([^{}]*?\)\s*\{\}", "", whole)):
        return Unit(head + line + code, True, good, bad)
    lines, top = code.split("\n"), []                       # what goes before main: includes, and other directives at the start, but no #if
    for l in lines:
        first = all(t or not x.strip() or x.lstrip().startswith("//") for t, x in zip(top, lines))
        top.append(bool(re.match(r"\s*(#\s*(include|import)\b|@import\b|using\b)", l) or first and re.match(r"\s*#\s*(define|undef|pragma)\b", l)))
    includes, rest = ("\n".join(l if t == want else "" for t, l in zip(top, lines)) for want in (True, False))
    std = "".join(f"#include <{h}>\n" for h in ("algorithm", "cmath", "cstdio", "iostream", "map", "string", "vector")) + "using namespace std;\n" if plus else "".join(f"#include <{h}.h>\n" for h in ("stdio", "stdlib", "string", "math", "stdint", "stdbool"))
    a, b = ("@autoreleasepool {", "}") if objc and MAC else ("", "")
    return Unit(f"{head}{std}{line}{includes}\nint main(void) {{ {a}\n{line}{rest}\n{b} return 0; }}\n")


def read(name: str, code: str, cell: str) -> Unit:
    """Decide what the cell is, and find what C++ can call."""
    name = ALSO.get(name, name)
    if name in ("clang", "clang++", "gcc", "g++", "objc", "objc++"): return c_family(name, code, cell)
    if name == "asm":
        said = [(c_function(m[1], m[2], m[3]), m[2]) for m in re.finditer(r"^[ \t]*(?://|;|#|/\*)[ \t]*((?:[A-Za-z_]\w*[\s*]+)+)(\w+)[ \t]*\(([^()\n]*)\)[ \t]*;?[ \t]*(?:\*/)?[ \t]*$", code, re.M)]
        code = re.sub(r"^([ \t]*)#(?=[ \t]*(?:[A-Za-z_]\w*[ \t*]+)+\w+[ \t]*\([^()\n]*\)[ \t]*;?[ \t]*$)", r"\1//", code, flags=re.M)
        return Unit(f'# 1 "{cell}"\n{code}\n', not re.search(r"^\s*_?main:", code, re.M), [f for f, _ in said if f], [n for f, n in said if not f])
    if name == "rust":
        see = masked(code, nested=True)
        good, bad = typed(code, see, r"#\[\s*(?:unsafe\s*\(\s*)?no_mangle\s*\)?\s*\]\s*(?:#\[[^\]]*\]\s*)*pub\s+(?:unsafe\s+)?extern\s*(?:\"[^\"\n]*\"\s*)?fn\s+(?P<name>\w+)\s*\(", rust_type)
        if re.search(r"\bfn\s+main\s*\(", flat(see)): return Unit(code)
        if good or bad: return Unit(code, True, good, bad)
        return Unit("fn main() { " + code + "\n}")
    if name == "swift":
        good, bad = typed(code, masked(code, nested=True), r"@(?:_cdecl\s*\(\s*\"(?P<c>[^\"\n]*)\"\s*\)|c\b)\s*(?:@\w+\s*)*(?:(?:public|internal)\s+)?func\s+(?P<name>\w+)\s*\(", swift_type)
        for m in re.finditer(r"@_cdecl\s*\(\s*\"(\w+)\"\s*\)[^{]*?\bfunc\s+(\w+)", code):          # its name in C
            for f in good:
                if f.name == m[2]: f.name = m[1]
        return Unit(code, bool(good or bad), good, bad)
    if name == "go": return Unit(go(code, cell))
    if name == "d" and not re.search(r"\bmain\s*\(", masked(code, "\"'`")): return Unit("import std; void main() { " + code + "\n}\n")
    if name == "fortran":
        lines = [l for l in re.sub(r"!.*", "", code).lower().split("\n") if l.strip()]
        unit = r"\s*(?:program|module|submodule|subroutine|(?:[\w()=*, ]+\s)?function)\s+\w+"        # these have an end of their own
        if lines and not re.match(unit, lines[0]) and not any(re.fullmatch(r"\s*end(?:\s*program.*)?\s*", l) for l in lines): code += "\nend"
    if name == "cobol":
        start = "" if re.search(r"\bprogram-id\b", code, re.I) else "IDENTIFICATION DIVISION. PROGRAM-ID. CELL. " + ("" if re.search(r"\bprocedure\s+division\b", code, re.I) else "PROCEDURE DIVISION. ")
        code = start + code
    return Unit(code + "\n")


def optimizes(options: list[str]) -> bool: return any(re.match(r"-O|opt-level|-Copt-level", o) for o in options)


def command(name: str, compiler: str, unit: Unit, options: list[str], source: str, out: str) -> list[str]:
    l = find(name)
    level = [] if optimizes(options) else l.level
    args = [compiler, *l.before, *l.args, *level, *(l.library if unit.library else ()), *options]
    base = os.path.basename(compiler)
    if name == "go": return [compiler, "build", "-o", out, *options, source]
    if name == "fortran": args += ["-J" if "gfortran" in base else "-module-dir", os.path.dirname(out) or "."]      # else its .mod files land beside the notebook
    if base == "cobc": return [*args, "-x", *([] if any(o.startswith(("-free", "-fixed")) for o in options) else ["-free"]), "-o", out, source]
    if base == "gcobol": return [*args, "-ffree-form", "-o", out, source]
    if base in ("ldc2", "dmd"): return [*args, f"-of={out}", source]
    # Libraries come after the source that needs them, or a linker of Linux skips them.
    return [*[a for a in args if not a.startswith("-l")], source, *[a for a in args if a.startswith("-l")], "-o", out]


def key(name: str, compiler: str, unit: Unit, options: list[str], cell: str) -> str | None:
    """Names the result of a compilation, whatever the number of the cell, or None if it depends on other files."""
    if re.search(r'#\s*(?:include|import)\s*"|include(?:_str|_bytes)?!|^\s*mod\s+\w+\s*;|\.incbin|\.include|//go:embed|^\s*(?:include|copy)\s+[\'"]', unit.text, re.M | re.I): return None
    return hashlib.sha256("\0".join([name, compiler, str(unit.library), *options, unit.text.replace(cell, "")]).encode()).hexdigest()[:20]


def wrappers(path: str, functions: list[Function]) -> str:
    """C++ for calling them."""
    out = []
    for f in functions:
        named = ", ".join(f"{t} a{k}" for k, t in enumerate(f.params))
        call = f'(({f.result} (*)({", ".join(f.params)}))at)({", ".join(f"a{k}" for k in range(len(f.params)))})'
        out.append(f'{f.result} {f.name}({named}) {{ static void* const at = jup_native("{path}", "{f.name}"); {"" if f.result == "void" else "return "}{call}; }}')
    return "\n".join(["#include <cstdint>", *out, *(f'jup_native("{path}", "{f.name}");' for f in functions)])


def run(program: str, on_output, wake: int, stopped) -> int:
    """Run a program and pass on what it prints. Everything it started ends with it when it is stopped."""
    import codecs
    p = subprocess.Popen([program], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
    open_ = {p.stdout.fileno(): "stdout", p.stderr.fileno(): "stderr"}
    text = {fd: codecs.getincrementaldecoder("utf-8")("replace") for fd in open_}
    killed = False
    try:
        while open_:
            if stopped() and not killed:
                killed = True
                try: os.killpg(p.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError): p.kill()
            ready, _, _ = select.select([*open_, *([] if killed else [wake])], [], [], 0.05 if p.poll() is not None else None)
            for fd in ready:
                if fd == wake: os.read(wake, 4096); continue
                data = os.read(fd, 1 << 16)
                if s := text[fd].decode(data, not data): on_output(open_[fd], s)
                if not data: del open_[fd]
            if not ready and p.poll() is not None: break          # something it left behind holds the pipe
    except BaseException:
        try: os.killpg(p.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError): pass
        raise
    finally:
        p.stdout.close(), p.stderr.close()
    return p.wait()


def tidy(text: str, source: Path, cell: str) -> str:
    """What a compiler printed, about the cell and not about our file."""
    text = re.sub(r"\x1b\[[0-9;]*m", "", text)
    for place in (os.path.realpath(source.parent), str(source.parent)): text = text.replace(f"{place}/{cell}", cell)       # Go adds the folder
    for s in (os.path.realpath(source), str(source), f"./{source.name}", source.name): text = text.replace(s, cell)
    return "\n".join(l for l in text.split("\n") if not l.startswith("# command-line-arguments")).strip()
