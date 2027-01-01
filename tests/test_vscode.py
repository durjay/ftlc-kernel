"""The VS Code extension, as far as it can be tested without VS Code."""
import importlib.util, json, re, shutil, subprocess, xml.etree.ElementTree as ET, zipfile
from pathlib import Path
import pytest
import ftlc_kernel

ROOT = Path(__file__).parent.parent
if not (ROOT / "vscode").exists(): pytest.skip("only in the repository", allow_module_level=True)
spec = importlib.util.spec_from_file_location("vsix", ROOT / "tools/vsix.py")
vsix = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vsix)


def test_package(tmp_path):
    vsix.build(tmp_path / "x.vsix")
    with zipfile.ZipFile(tmp_path / "x.vsix") as z:
        names, p, m = set(z.namelist()), json.loads(z.read("extension/package.json")), ET.fromstring(z.read("extension.vsixmanifest"))
        types = z.read("[Content_Types].xml").decode()
    assert p["version"] == ftlc_kernel.__version__
    assert m.find(".//{*}Identity").attrib == {"Language": "en-US", "Id": p["name"], "Version": p["version"], "Publisher": p["publisher"]}
    assert all("extension/" + f.removeprefix("./") in names for f in (p["main"], p["contributes"]["notebookRenderer"][0]["entrypoint"], "views.js", "README.md", p["icon"]))
    assert m.find(".//{*}Icon").text == "extension/" + p["icon"]
    assert all(f'Extension=".{n.rsplit(".")[-1]}"' in types for n in names if not n.startswith("["))


def test_draws_every_output_of_the_kernel():
    views = (ROOT / vsix.FILES["views.js"]).read_text()
    drawn = json.loads((ROOT / "vscode/package.json").read_text())["contributes"]["notebookRenderer"][0]["mimeTypes"]
    assert set(re.findall(r'"(application/vnd\.ftlc\.\w+\+json)"', views)) == set(drawn)


@pytest.mark.skipif(not shutil.which("node"), reason="no node")
def test_numbers_to_drag(tmp_path):
    shutil.copy(ROOT / vsix.FILES["views.js"], tmp_path / "views.mjs")
    cases = {"double w = 3.0;\nplot([&](double x) { return sin(w * x); }, 0, 10)": [["w", "3.0", "3.2", "3.0;"]], "plot([](double x) { return sin(x * 3) - 1; })": [["x *", "3", "5", "3) - 1"]],
             "%use fmt@12\n// 5\nfor (int i = 0; i < 3; ++i) {} string s = \"7\"; int n{-2}, k = 08;": [["n", "-2", "0", "-2}, k"]], 'auto n = slider("N", 0, 10); int k = 5;': [], "a-1; x = 0x1F + 'c'": [["a-", "1", "3", "1;"]]}
    (tmp_path / "t.mjs").write_text(f'import {{ handles }} from "./views.mjs"; console.log(JSON.stringify({json.dumps(list(cases))}.map(c => handles(c).map(n => [n.label, n.text(0), n.text(2), n.from]))));')
    got = json.loads(subprocess.run(["node", "t.mjs"], cwd=tmp_path, capture_output=True, text=True, check=True).stdout)
    assert {c: [[*n[:3], c.index(n[3])] for n in want] for c, want in cases.items()} == dict(zip(cases, got))


@pytest.mark.skipif(not shutil.which("node"), reason="no node")
@pytest.mark.parametrize("name", [n for n in vsix.FILES if n.endswith(".js")])
def test_syntax(tmp_path, name):
    module = "import " in (ROOT / vsix.FILES[name]).read_text().split("\nconst", 1)[0] or "\nexport " in "\n" + (ROOT / vsix.FILES[name]).read_text()
    to = tmp_path / (name.replace(".js", ".mjs") if module else name)
    shutil.copy(ROOT / vsix.FILES[name], to)
    subprocess.run(["node", "--check", str(to)], check=True)
