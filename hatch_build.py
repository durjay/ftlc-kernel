"""PyPI shows the README too, but does not know the files beside it: there, links and pictures lead to GitHub."""
import re
from pathlib import Path
from hatchling.metadata.plugin.interface import MetadataHookInterface

AT = "https://github.com/durjay/ftlc-kernel/{}/main/"


class CustomMetadataHook(MetadataHookInterface):
    def update(self, metadata):
        def link(m): return m[1] + AT.format("raw" if m[2].endswith((".gif", ".png")) else "blob") + m[2]
        parts = re.split(r"(```.*?```)", Path(self.root, "README.md").read_text(encoding="utf-8"), flags=re.S)          # code stays as it is
        text = "".join(p if p.startswith("```") else re.sub(r'(\]\(|href=")(?!https?:|#)([^)"\s]+)', link, p) for p in parts)
        metadata["readme"] = {"content-type": "text/markdown", "text": text}
