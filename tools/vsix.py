"""Makes the VS Code extension: python tools/vsix.py <out.vsix, or a folder to put its files in>"""
import json, shutil, sys, zipfile
from pathlib import Path
from xml.sax.saxutils import quoteattr as q

ROOT = Path(__file__).parent.parent
FILES = {"package.json": "vscode/package.json", "extension.js": "vscode/extension.js", "renderer.js": "vscode/renderer.js", "player.js": "vscode/player.js", "replay.js": "vscode/replay.js", "live.js": "vscode/live.js", "colors.js": "vscode/colors.js", "replay.svg": "vscode/replay.svg", "icon.png": "vscode/icon.png", "README.md": "vscode/README.md", "LICENSE.txt": "LICENSE",
         "views.js": "ftlc_kernel/labextension/static/views.js"}


def manifest(p: dict) -> str:
    props = {"Microsoft.VisualStudio.Code.Engine": p["engines"]["vscode"], "Microsoft.VisualStudio.Code.ExtensionDependencies": ",".join(p["extensionDependencies"]),
             "Microsoft.VisualStudio.Code.ExtensionKind": ",".join(p["extensionKind"]), "Microsoft.VisualStudio.Services.Links.Source": p["repository"]["url"],
             "Microsoft.VisualStudio.Services.Branding.Color": p["galleryBanner"]["color"], "Microsoft.VisualStudio.Services.Branding.Theme": p["galleryBanner"]["theme"]}
    return f"""<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011">
  <Metadata>
    <Identity Language="en-US" Id={q(p["name"])} Version={q(p["version"])} Publisher={q(p["publisher"])}/>
    <DisplayName>{p["displayName"]}</DisplayName>
    <Description xml:space="preserve">{p["description"]}</Description>
    <Tags>{",".join(p["keywords"])}</Tags>
    <Categories>{",".join(p["categories"])}</Categories>
    <GalleryFlags>Public</GalleryFlags>
    <Properties>{"".join(f"<Property Id={q(k)} Value={q(v)}/>" for k, v in props.items())}</Properties>
    <License>extension/LICENSE.txt</License>
    <Icon>extension/icon.png</Icon>
  </Metadata>
  <Installation><InstallationTarget Id="Microsoft.VisualStudio.Code"/></Installation>
  <Dependencies/>
  <Assets>
    <Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true"/>
    <Asset Type="Microsoft.VisualStudio.Services.Content.Details" Path="extension/README.md" Addressable="true"/>
    <Asset Type="Microsoft.VisualStudio.Services.Content.License" Path="extension/LICENSE.txt" Addressable="true"/>
    <Asset Type="Microsoft.VisualStudio.Services.Icons.Default" Path="extension/icon.png" Addressable="true"/>
  </Assets>
</PackageManifest>
"""


def build(out: Path):
    if out.suffix != ".vsix":
        out.mkdir(parents=True, exist_ok=True)
        for name, source in FILES.items(): shutil.copy(ROOT / source, out / name)
        return
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="utf-8"?>\n<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">' + "".join(
            f'<Default Extension=".{e}" ContentType="{t}"/>' for e, t in (("json", "application/json"), ("js", "application/javascript"), ("md", "text/markdown"), ("txt", "text/plain"), ("svg", "image/svg+xml"), ("png", "image/png"), ("vsixmanifest", "text/xml"))) + "</Types>")
        z.writestr("extension.vsixmanifest", manifest(json.loads((ROOT / "vscode/package.json").read_text())))
        for name, source in FILES.items(): z.write(ROOT / source, "extension/" + name)


if __name__ == "__main__": build(Path(sys.argv[1]))
