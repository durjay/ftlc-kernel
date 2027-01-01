"""%use: your own files and libraries in cells.

FTLC links only what it compiles, so a library is its source: folders to search for headers, and files that are compiled with each cell.
"""
from __future__ import annotations
import re, shlex, shutil, subprocess, tarfile, tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

# Releases that are known to work with FTLC, each at one commit: a tag can be moved later, a commit cannot.
# name: (repository, version, commit, folders with headers, sources, defines, what to include)
KNOWN = {
    "cli11": ("CLIUtils/CLI11", "2.7.2", "cbd58a3696887b34c70949aef21a71735a0c2ad5", ["include"], [], [], "CLI/CLI.hpp"),
    "doctest": ("doctest/doctest", "2.5.3", "2d0a9359a60c51affe2a9bebb1be1dca47868151", [".", "doctest"], [], ["-DDOCTEST_CONFIG_IMPLEMENT"], "doctest/doctest.h"),
    "eigen": ("https://gitlab.com/libeigen/eigen", "3.4.0", "3147391d946bb4b6c68edd901f2add6ac1f31f8c", ["."], [], [], "Eigen/Dense"),
    "fmt": ("fmtlib/fmt", "12.2.1", "208219daff58f2a7438f6931cc2ddc358acf33ef", ["include"], ["src/format.cc"], [], "fmt/format.h"),
    "glm": ("g-truc/glm", "1.0.3", "8d1fd52e5ab5590e2c81768ace50c72bae28f2ed", ["."], [], [], "glm/glm.hpp"),
    "json": ("nlohmann/json", "3.12.0", "55f93686c01528224f448c19128836e7df245f72", ["single_include"], [], [], "nlohmann/json.hpp"),
    "magic_enum": ("Neargye/magic_enum", "0.10.0", "8b69251a96d755dc9364fdf31c0f4056efdad365", ["include"], [], [], "magic_enum/magic_enum.hpp"),
    "pugixml": ("zeux/pugixml", "1.15", "ee86beb30e4973f5feffe3ce63bfa4fbadf72f38", ["src"], ["src/pugixml.cpp"], [], "pugixml.hpp"),
    "range-v3": ("ericniebler/range-v3", "0.12.0", "a81477931a8aa2ad025c6bda0609f38e09e4d7ec", ["include"], [], [], "range/v3/all.hpp"),
    "spdlog": ("gabime/spdlog", "1.17.0", "79524ddd08a4ec981b7fea76afd08ee05f83755d", ["include"], [], [], "spdlog/spdlog.h"),
    "stb": ("nothings/stb", "2026-12-11", "21866938dc8288aec83f31bb02e655a0d3847cd7", ["."], [], ["-DSTBI_NO_SIMD"], "stb_image.h"),
    "tinyxml2": ("leethomason/tinyxml2", "11.0.0", "9148bdf719e997d1f474be6bcc7943881046dba1", ["."], ["tinyxml2.cpp"], [], "tinyxml2.h"),
    "toml++": ("marzer/tomlplusplus", "3.4.0", "30172438cee64926dc41fdd9c11fb3ba5b2ba9de", ["include"], [], [], "toml++/toml.hpp"),
    "yaml-cpp": ("jbeder/yaml-cpp", "0.9.0", "56e3bb550c91fd7005566f19c079cb7a503223cf", ["include"], ["src/*.cpp"], ["-DYAML_CPP_STATIC_DEFINE"], "yaml-cpp/yaml.h"),
    "zlib": ("madler/zlib", "1.3.1", "51b7f2abdade71cd9bb0e7a373ef2610ec6f9daf", ["."], [f"{n}.c" for n in "adler32 compress crc32 deflate inffast inflate inftrees trees uncompr zutil".split()], [], "zlib.h"),
}
SAME = {"nlohmann": "json", "nlohmann-json": "json", "nlohmann_json": "json", "eigen3": "eigen", "tomlplusplus": "toml++", "toml": "toml++", "yaml": "yaml-cpp", "ranges-v3": "range-v3", "cli": "cli11"}
LINE = re.compile(r"[ \t]*%use\b([^\n]*)")
CODE, HEADS = (".c", ".cc", ".cpp", ".cxx"), (".h", ".hh", ".hpp", ".hxx", ".inl")
MOST = 300 << 20                                             # bytes of one library
# A file like VERSION in a library's folder would be taken for <version> where the disk does not tell capitals apart.
STD = set("""algorithm any array atomic barrier bit bitset charconv chrono codecvt compare complex concepts condition_variable coroutine deque exception
execution expected filesystem flat_map flat_set format forward_list fstream functional future generator initializer_list iomanip ios iosfwd iostream istream
iterator latch limits list locale map mdspan memory memory_resource mutex new numbers numeric optional ostream print queue random ranges ratio regex
scoped_allocator semaphore set shared_mutex source_location span spanstream sstream stack stacktrace stdexcept stdfloat stop_token streambuf string
string_view strstream syncstream system_error thread tuple type_traits typeindex typeinfo unordered_map unordered_set utility valarray variant vector
version""".split())


class LibraryError(Exception): pass


@dataclass
class Library:
    name: str
    root: Path
    version: str = ""
    includes: list[Path] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)         # patterns in root: a new file in your folder counts at once
    defines: list[str] = field(default_factory=list)
    hint: str = ""

    def files(self) -> list[Path]:
        found = {p: None for s in self.sources for p in sorted(self.root.glob(s)) if p.suffix in CODE and p.is_file()}
        # A folder may hold a program beside its parts. Only patterns can find one; a file named in %use is taken as it is.
        return [p for p in found if p.relative_to(self.root).as_posix() in self.sources or not re.search(r"^\s*(?:int|auto)\s+main\s*\(", p.read_text(errors="replace"), re.M)]

    def headers(self) -> list[str]: return [*self.defines, *(a for p in self.includes for a in ("-I", str(p)))]

    def __str__(self):
        n = len(self.files())
        parts = [f"{self.name} {self.version}".strip(), f"#include <{self.hint}>" if self.hint else "", f"{n} source file{'s' * (n != 1)}" if n else ""]
        return ": ".join(p for p in (parts[0], ", ".join(p for p in parts[1:] if p)) if p)


def take(code: str) -> tuple[str, list[str]]:
    """The %use lines at the top of a cell, and the cell with empty lines in their place."""
    lines, found = code.split("\n"), []
    for k, line in enumerate(lines):
        if m := LINE.fullmatch(line): found.append(m.group(1).split(" //")[0].strip()); lines[k] = ""
        elif line.strip() and not line.lstrip().startswith("//"): break
    return ("\n".join(lines), found) if found else (code, [])


def _without_std(folder: Path, spare: Path) -> Path:
    """The folder, or one that shows the same without files that would hide a standard header."""
    names = [p.name for p in folder.iterdir()]
    hides = {n for n in names if n.lower() in STD and (folder / n).is_file()}
    if not hides: return folder
    spare.mkdir(parents=True, exist_ok=True)
    for n in names:
        if n not in hides and not (spare / n).is_symlink(): (spare / n).symlink_to((folder / n).resolve())
    return spare


def _fetch(repo: str, ref: str, cache: Path, run: Callable) -> tuple[Path, str]:
    """Downloads the source at a tag, branch or commit. Returns its folder and its commit."""
    site = repo.removesuffix(".git").rstrip("/")
    name = site.split("/")[-1]
    url = f"{site}/-/archive/{ref}/{name}.tar.gz" if "gitlab" in site else f"https://codeload.github.com/{site.removeprefix('https://github.com/')}/tar.gz/{ref}"
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache) as t:
        file = Path(t) / "x.tar.gz"
        code, said = run(["curl", "-fsSL", "--proto", "=https", "--proto-redir", "=https", "--connect-timeout", "10", "--max-time", "300", "--max-filesize", str(MOST), "-o", str(file), url])
        if code == 22 or code and "404" in said: raise FileNotFoundError(f"there is no {ref} of {site}")
        if code: raise LibraryError(f"could not download {url}: {said.strip()[-200:] or f'curl ended with {code}'}")
        try:
            with tarfile.open(file) as tar:
                members, size = [], 0
                for m in tar:
                    size += m.size
                    if size > 4 * MOST: raise LibraryError(f"{site} is too large")
                    members.append(m)
                commit = tar.pax_headers.get("comment", "")
                out = Path(t) / "out"
                # Links are left out: some point outside, and headers and sources are files.
                tar.extractall(out, [m for m in members if m.isfile() or m.isdir()], filter="data")
        except (tarfile.TarError, EOFError, OSError) as e: raise LibraryError(f"what came from {url} is not an archive: {e}") from None
        tops = list(out.iterdir())
        if len(tops) != 1 or not re.fullmatch(r"[0-9a-f]{40}", commit): raise LibraryError(f"what came from {url} is not the source of a repository")
        where = cache / f"{re.sub(r'[^\w.+-]+', '-', site.split('://')[-1])}-{commit}"
        if not where.exists():
            try: tops[0].rename(where)
            except OSError:
                if not where.exists(): raise
    return where, commit


def _guess(root: Path) -> list[str]:
    for d in ("single_include", "include"):
        if (root / d).is_dir(): return [d]
    return ["."] + (["src"] if any(p.suffix in HEADS for p in (root / "src").glob("*")) else [])


def find(spec: str, cwd: Path, cache: Path, run: Callable, say: Callable = lambda s: None, download: bool = True) -> Library:
    """What a %use line names. `run` runs a program that can be stopped and returns its exit code and errors."""
    try: words = shlex.split(spec)
    except ValueError as e: raise LibraryError(f"cannot read '%use {spec}': {e}") from None
    what, rest = words[0], words[1:]
    defines = [w for w in rest if w.startswith("-D")]
    folders = [w[2:] for w in rest if w.startswith("-I")]
    sources = [w for w in rest if not w.startswith("-")]
    if odd := [w for w in rest if w.startswith("-") and w[:2] not in ("-D", "-I") or w == "-I" or Path(w.removeprefix("-I")).is_absolute() or ".." in Path(w.removeprefix("-I")).parts]:
        raise LibraryError(f"'{odd[0]}' is not possible in %use: after the library come -DNAME, -Ifolder and source files, all inside the library")

    path = Path(what).expanduser()
    if what.startswith((".", "/", "~")) or path.suffix in CODE + HEADS:
        path = (cwd / path).resolve()
        if not path.exists(): raise LibraryError(f"there is no {path}")
        if path.is_file():
            lib = Library(path.name, path.parent, includes=[path.parent], sources=[path.name] if path.suffix in CODE else [], defines=defines)
        else:
            inside = folders or [d for d in (".", "include", "src") if (path / d).is_dir()]
            lib = Library(path.name, path, includes=[path / d for d in inside], sources=sources or ["*", "src/*"], defines=defines)
    else:
        name, _, ref = what.partition("@")
        name = name.removeprefix("https://github.com/").removesuffix(".git").rstrip("/")
        known = KNOWN.get(key := SAME.get(name.lower(), name.lower()))
        if not known and not re.fullmatch(r"(?:https://gitlab\.com/[\w./-]+|[\w.-]+/[\w.-]+)", name):
            raise LibraryError(f"no library '{name}' is known here. Name a folder (%use ./{name}), a repository on GitHub (%use owner/{name}), or one of: {', '.join(KNOWN)}")
        if ref and not re.fullmatch(r"\w[\w./+-]*", ref): raise LibraryError(f"'{ref}' is not a version")
        repo, version, commit, inside, files, switches, hint = known or (name, "", "", [], [], [], "")
        if known and ref.removeprefix("v") == version: ref = ""
        want = ref or commit
        root = next(iter(sorted(cache.glob(f"*{repo.split('/')[-1]}-{want}*"))), None) if re.fullmatch(r"[0-9a-f]{7,40}", want) else None
        kept = cache / "versions" / re.sub(r"[^\w.+-]+", "-", f"{repo}@{want}")      # which commit a version was, so that it stays that one
        if not root and want and kept.exists(): root = next(iter(cache.glob(f"*-{kept.read_text().strip()}")), None)
        if not root:
            if not download: raise LibraryError(f"{name} is not here yet: run the cell to download it")
            say(f"downloading {key if known else name} {ref or version}".rstrip() + " ...\n")
            for r in [want] + ([f"v{want}"] if re.match(r"\d+\.", want) else []) if want else ["HEAD"]:
                try: root, got = _fetch(repo, r, cache, run); break
                except FileNotFoundError as e: missing = str(e)
            else: raise LibraryError(missing)
            if not ref and commit and got != commit: raise LibraryError(f"{repo} gave commit {got} instead of {commit}; it was not used")
            if want and want != got:
                kept.parent.mkdir(exist_ok=True)
                kept.write_text(got)
            if not want: version = got[:10]; say(f"this is the newest state. To stay with it: %use {name}@{version}\n")
        lib = Library(key if known else name.split("/")[-1], root, ref or version, [root / d for d in folders or inside or _guess(root)], sources or files, [*switches, *defines], hint)
    lost = [s for s in sources if not any(p.suffix in CODE for p in lib.root.glob(s))]
    lost += [str(p.relative_to(lib.root)) for p in lib.includes if not p.is_dir()]
    if lost: raise LibraryError(f"{lib.name} has no {lost[0]}")
    lib.includes = list(dict.fromkeys(lib.includes))
    return lib


def prepared(lib: Library, spare: Path) -> Library:
    """Its folders, cleared of what would hide a standard header."""
    shutil.rmtree(spare, ignore_errors=True)
    lib.includes = [_without_std(p, spare / str(k)) for k, p in enumerate(lib.includes)]
    return lib
