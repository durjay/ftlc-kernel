"""Names a cell may use without std:: or without the include. They are added only after FTLC did not know them, so a cell that
compiles as it is does not change its meaning. The exception is INT."""
import re

HELPERS = {n: ("plot.hpp", "jup") for n in ("plot", "bars", "stat", "slider", "group")} | {n: ("scene.hpp", "jup") for n in ("surface", "animate", "Frame", "Color", "hue")}
# Without std:: these exist too, but only for int, and FTLC would not complain: abs(-1.5) would be 1. So they are known from the start.
INT = {"abs": ("cmath", "std"), "div": ("cstdlib", "std")}
STD = {n: (header, "std") for header, names in {
    "string": "string to_string stoi stod getline", "vector": "vector", "map": "map multimap", "set": "set multiset", "unordered_map": "unordered_map",
    "unordered_set": "unordered_set", "array": "array", "deque": "deque", "list": "list", "queue": "queue priority_queue", "stack": "stack",
    "span": "span", "string_view": "string_view", "tuple": "tuple make_tuple tie", "utility": "pair make_pair swap move exchange forward",
    "optional": "optional nullopt", "variant": "variant visit get_if holds_alternative", "memory": "unique_ptr shared_ptr weak_ptr make_unique make_shared",
    "functional": "function hash", "iostream": "cout cerr cin endl", "sstream": "stringstream ostringstream istringstream", "iomanip": "setw setprecision",
    "print": "print println", "format": "format", "limits": "numeric_limits", "complex": "complex", "bitset": "bitset", "random": "mt19937 random_device "
    "uniform_int_distribution uniform_real_distribution normal_distribution", "numeric": "accumulate iota gcd lcm reduce partial_sum",
    "algorithm": "sort stable_sort min max minmax clamp find find_if count count_if reverse transform copy fill fill_n generate for_each any_of all_of none_of "
    "unique remove_if min_element max_element lower_bound upper_bound binary_search next_permutation shuffle", "chrono": "chrono", "ranges": "views ranges",
    "stdexcept": "runtime_error invalid_argument out_of_range logic_error", "thread": "thread this_thread", "mutex": "mutex lock_guard unique_lock",
    "atomic": "atomic", "filesystem": "filesystem", "fstream": "ifstream ofstream fstream", "initializer_list": "initializer_list", "regex": "regex"}.items() for n in names.split()}
SPACES = {"chrono", "views", "ranges", "filesystem", "this_thread"}
CMATH = {n: ("cmath", "") for n in "sin cos tan asin acos atan atan2 sinh cosh tanh exp log log2 log10 pow sqrt cbrt hypot floor ceil round fabs fmod isnan isinf M_PI M_E".split()}
CMATH |= {n: ("cstdlib", "") for n in "rand srand getenv malloc free".split()} | {n: ("cstdio", "") for n in "printf puts putchar snprintf sscanf fopen fclose fgets fputs fprintf fflush scanf getchar stdin stdout stderr".split()} | {n: ("cstdint", "") for n in "int32_t int64_t uint8_t uint32_t uint64_t".split()}


def unknown(message: str) -> tuple[str, str, str] | None:
    """(name, header, namespace) for an error about a name that an include or a using-declaration makes known."""
    m = re.match(r"(?:use of undeclared identifier )?'(std::)?(\w+)'(?: does not name a type|$)|no (?:member|type|template)[\w ]* named '()(\w+)' in namespace 'std'", message)
    if not m: return None
    if m.group(1) or m.group(4):
        name = m.group(2) or m.group(4)
        return ("std::" + name, STD[name][0], "") if name in STD else None
    name = m.group(2)
    found = STD.get(name) or CMATH.get(name)
    return (name, *found) if found else None


def lines(known: dict, used: set, own: set) -> list[str]:
    """What to put in front of a program that uses `used` and itself defines `own`."""
    out = []
    for name, (header, space) in known.items():
        bare = name.removeprefix("std::")
        if bare not in used: continue
        out.append(f'#include "{header}"' if header.endswith(".hpp") else f"#include <{header}>")
        if space and bare not in own: out.append(f"namespace {bare} = std::{bare};" if bare in SPACES else f"using {space}::{name};")
    return list(dict.fromkeys(out))


def qualify(text: str, name: str, space: str) -> str:
    """Writes the namespace in front of a name that a new definition is about to hide."""
    return re.sub(rf"(?<![\w.:])(?<!->){name}\b", f"{space}::{name}", re.sub(r"\s+::\s*", "::", text))


# FTLC lets some of these write through const iterators: std::fill on a const vector compiles, and fills it. Before 0.5.8, std::sort did too.
WRITES = re.compile(r"\b(sort|stable_sort|partial_sort|reverse|fill|fill_n|iota|generate|generate_n|replace|replace_if|remove|remove_if|unique|make_heap|push_heap|pop_heap|sort_heap)\s*\(")
WRITES_LAST = re.compile(r"\b(copy|copy_n|copy_if|copy_backward|move|move_backward|transform|partial_sum|inclusive_scan|exclusive_scan|adjacent_difference|merge|replace_copy|reverse_copy)\s*\(")


def written(text: str, names: set) -> str:
    """One of `names` that an algorithm in `text` writes to, or ""."""
    for calls, first in ((WRITES, 0), (WRITES_LAST, 2)):
        for m in calls.finditer(text):
            depth, args = 1, [""]
            for c in text[m.end():]:
                depth += (c in "([{") - (c in ")]}")
                if not depth: break
                if c == "," and depth == 1: args.append("")
                else: args[-1] += c
            for w in re.findall(r"[A-Za-z_]\w*", " ".join(args[first:])):
                if w in names: return w
    return ""
