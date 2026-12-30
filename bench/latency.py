"""Cell latency: this kernel against what design v0.1 describes (compile the whole notebook again, exec it).

Run on a quiet machine; takes about half a minute.   python bench/latency.py
"""
import statistics, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))
from ftlc_kernel.engine import Session

INC = "#include <algorithm>\n#include <map>\n#include <print>\n#include <ranges>\n#include <string>\n#include <vector>\n"
CELL = "std::vector<double> v{i}(100, 1.5); std::map<int, double> m{i}; for (int i = 0; i < 100; ++i) m{i}[i % 7] += v{i}[i]; std::println(\"{{}}\", m{i}[3]);".replace


def cell(i): return CELL("{i}", str(i)).replace("{{}}", "{}")
def show(name, xs): print(f"{name:58} median {statistics.median(xs):7.1f} ms   p90 {sorted(xs)[int(.9 * (len(xs) - 1))]:7.1f} ms")


N = 40
for flag in ("-O0", "-O1", "-O3"):
    s = Session(flags=[flag])
    s.execute(INC)
    t = []
    for i in range(N):
        a = time.perf_counter(); r = s.execute(cell(i)); t.append((time.perf_counter() - a) * 1e3)
        assert r.status == "ok", r
    show(f"kernel {flag}, cells 1-10", t[:10]); show(f"kernel {flag}, cells 31-40", t[30:])
    s.close()
s = Session(); s.execute("int a = 1;")
t = []
for i in range(20): b = time.perf_counter(); s.execute(f"a += {i}; a"); t.append((time.perf_counter() - b) * 1e3)
show("kernel, 'a += 1; a'", t)
t = []
for i in range(20): b = time.perf_counter(); s.execute(f"a.oops{i}();"); t.append((time.perf_counter() - b) * 1e3)
show("kernel, time to a compile error", t)
s.execute("#include <map>\nstruct P { int x; std::string label; int get() const { return x; } }; std::map<int, P> m;")
for code in ("m.", "m.begin()->second.", "for (auto& [k, p] : m) p."):
    t = []
    for i in range(20): b = time.perf_counter(); assert s.members(code, len(code))[1]; t.append((time.perf_counter() - b) * 1e3)
    show(f"Tab after '{code}'", t)
s.close()
with tempfile.TemporaryDirectory() as d:
    t = []
    for i in range(N):
        Path(d, "n.cpp").write_text(INC + "int main() {\n" + "\n".join(cell(k) for k in range(i + 1)) + "\n}\n")
        a = time.perf_counter()
        subprocess.run(["ftlc", "-O1", "n.cpp", "-o", "n"], cwd=d, check=True, capture_output=True)
        subprocess.run([d + "/n"], check=True, capture_output=True); t.append((time.perf_counter() - a) * 1e3)
    show("v0.1 model (recompile all + exec) -O1, cells 1-10", t[:10]); show("v0.1 model (recompile all + exec) -O1, cells 31-40", t[30:])
