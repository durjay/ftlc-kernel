"""`ftlc-kernel html`: a notebook as one page that needs no kernel."""
import json, os, re, subprocess, sys
import pytest
pytest.importorskip("nbconvert")
from ftlc_kernel import export, plot
from ftlc_kernel.engine import Session

EVIL = 'x</script><script>alert(1)</script><img src=x onerror=alert(2)>'


@pytest.fixture(scope="module")
def notebook():
    s, cells = Session(flags=["-O0"]), []
    for code in ("plot(vector{1, 4, 2})", "surface([](double x, double y) { return x * y; })", "animate(1, [](Frame& f) { f.circle(f.t, 0, .2); })",
                 f'auto n = slider("N", 0, 9, 3); stat({json.dumps(EVIL)}, n);', "%%sql\nselect 1 as one"):
        out = []
        r = s.execute(code, on_rich=out.append)
        assert r.status == "ok", r.error
        cells.append(dict(cell_type="code", id=f"c{len(cells)}", metadata={}, execution_count=1, source=code.splitlines(True), outputs=[dict(output_type="display_data", metadata={}, data=x.bundle()) for x in out]))
    s.close()
    return json.dumps(dict(nbformat=4, nbformat_minor=5, metadata=dict(language_info=dict(name="c++", pygments_lexer="cpp")), cells=cells))


def saved(page): return [json.loads(x) for x in re.findall(r'<div class="ftlc-saved">.*?<script type="application/json">(.*?)</script></div>', page, re.S)]


def test_a_page(notebook):
    page = export.page(notebook)
    kinds = [next(k for k in d if k.startswith(export.OURS)) for d in saved(page)]
    assert [k.split(".")[-1].split("+")[0] for k in kinds] == ["plot", "surface", "animation", "slider", "stat"]
    assert "<script>alert" not in page and "onerror=alert(2)>" not in re.sub(r'<script type="application/json">.*?</script>', "", page, flags=re.S)
    assert saved(page)[-1][kinds[-1]]["label"] == EVIL
    script = page.rsplit('<script type="module">', 1)[1]
    assert "export " not in re.sub(r"//.*", "", script.split("export const", 1)[0][:200]) and not re.search(r"^export ", script, re.M)
    plain = export.page(json.dumps(dict(nbformat=4, nbformat_minor=5, metadata={}, cells=[])))
    assert 'type="module">\n//' not in plain                         # nothing of ours in it, so no script of ours


def test_command(notebook, tmp_path):
    (tmp_path / "a.ipynb").write_text(notebook)
    def go(*args): return subprocess.run([sys.executable, "-m", "ftlc_kernel", "html", *args], cwd=tmp_path, capture_output=True, text=True)
    assert go("a.ipynb").returncode == 0 and "ftlc-saved" in (tmp_path / "a.html").read_text()
    assert go("a.ipynb", "b.html", "--dark").returncode == 0 and "dark: () => true" in (tmp_path / "b.html").read_text()
    assert go("none.ipynb").returncode and "cannot read none.ipynb" in go("none.ipynb").stderr
    (tmp_path / "bad.ipynb").write_text("no json")
    assert "cannot read bad.ipynb" in go("bad.ipynb").stderr and "ftlc-kernel html" in go().stderr
