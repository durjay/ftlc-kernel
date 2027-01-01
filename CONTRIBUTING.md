# Contributing

Bug reports and ideas are as welcome as code. For a larger change, please open an issue first, so that nobody works for nothing.

## Set up

```sh
curl -fsSL https://ftlc.sh | bash
git clone https://github.com/durjay/ftlc-kernel && cd ftlc-kernel
uv venv -p 3.12 && uv pip install -e '.[languages,mcp,test,lab]'
.venv/bin/jupyter lab
```

## Test

```sh
.venv/bin/python -m pytest              # one to two minutes
.venv/bin/python bench/latency.py       # cell times, on a quiet machine
```

Tests that need something you do not have, such as Chrome or `rustc`, are skipped. `FTLC=<path>` tests another compiler.

## Change

- After a change in `labextension/`, run `uv pip install -e .` again and reload the page.
- [docs/design.md](docs/design.md) says what each file does and why. If your change makes a sentence there or in the [guide](docs/guide.md) wrong, change it too.
- A bug fix comes with a test that fails without it.
- Cells should stay fast: if you touch what every cell compiles or runs, say what `bench/latency.py` shows before and after.
- The code is dense on purpose. Please follow the style of the file you are in, and do not add dependencies without asking.
- A pull request does one thing, and its description says why.

If FTLC itself is wrong, a small example without the kernel helps most. Report it to [FTLC](https://github.com/rysana-os/ftlc), and here if the kernel should work around it.

## Another platform

Nearly all of the kernel is the same everywhere. What is not is the loader: a few hundred lines of C that put a compiled cell into the live process, start it, and get control back
when it ends. [Running a cell](docs/design.md#running-a-cell) explains the two there are.

| Platform | What it takes |
|---|---|
| Windows on x86-64 | A new loader for its executables, and another way back after a crash, as Windows has no `fork` |
| Browser | FTLC runs as WebAssembly, but a page has neither processes nor `fork`, so this needs a design first |
| Intel Mac | An FTLC for it, which does not exist |

If you want to try one, open an issue first. It is a good place to ask, and to see whether somebody has begun.

## A new version

Change it in `pyproject.toml`, `ftlc_kernel/__init__.py`, `ftlc_kernel/labextension/package.json` and `vscode/package.json`, and name it in the [changelog](CHANGELOG.md). Then publish a release
on GitHub with the tag `v` and the version, and attach `ftlc-kernel.vsix` (see below), to which the guide links. The package goes to PyPI by itself; the extension is uploaded at the [Marketplace](https://marketplace.visualstudio.com/manage) by hand.

## The VS Code extension

It is in `vscode/` and shares `views.js`, which draws the outputs, with JupyterLab. There is no build: `python tools/vsix.py ftlc-kernel.vsix` packs it.

## The demo in the README

`python tools/demo.py out`, `python tools/opening.py out docs/media/social.png`, `python tools/music.py out`, then `swift tools/encode.swift out docs/media/demo.mp4` and `python tools/gif.py out docs/media/demo.gif 2.6 45.6 960 12`. It needs macOS, Chrome, numpy and Pillow.

## License

What you contribute is under the [MIT license](LICENSE).
