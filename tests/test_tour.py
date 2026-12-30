import json, sys
from pathlib import Path
import pytest
from ftlc_kernel import native
from ftlc_kernel.engine import Session


def test_tour():
    """examples/tour.ipynb runs from top to bottom."""
    book = Path(__file__).parent.parent / "examples/tour.ipynb"
    if not book.exists(): pytest.skip("examples/ is not here")
    s, rust = Session(), sys.platform == "darwin" and native.tool(("rustc",))
    try:
        for c in json.loads(book.read_text())["cells"]:
            if c["cell_type"] != "code" or not rust and ("%%rust" in c["source"] or "total(" in c["source"]): continue
            r = s.execute(c["source"], on_rich=lambda x: x.bundle())
            assert r.status == "ok", (c["source"], r.error)
    finally: s.close()
