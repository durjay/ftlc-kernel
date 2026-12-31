# Contributing

Bug reports and ideas are as welcome as code. For a larger change, please open an issue first, so that nobody works for nothing.

## Set up

```sh
curl -fsSL https://ftlc.sh | bash
git clone https://github.com/durjay/ftlc-kernel && cd ftlc-kernel
uv venv -p 3.12 && uv pip install -e '.[languages,mcp,test,lab]'
.venv/bin/ftlc-kernel install && .venv/bin/jupyter lab
```

## Test

```sh
.venv/bin/python -m pytest              # one to two minutes
.venv/bin/python bench/latency.py       # cell times, on a quiet machine
```

Tests that need something you do not have, such as Chrome or `rustc`, are skipped. `FTLC=<path>` tests another compiler.

## Change

- [docs/design.md](docs/design.md) says what each file does and why. If your change makes a sentence there or in the [guide](docs/guide.md) wrong, change it too.
- A bug fix comes with a test that fails without it.
- Cells should stay fast: if you touch what every cell compiles or runs, say what `bench/latency.py` shows before and after.
- The code is dense on purpose. Please follow the style of the file you are in, and do not add dependencies without asking.
- A pull request does one thing, and its description says why.

If FTLC itself is wrong, a small example without the kernel helps most. Report it to [FTLC](https://github.com/rysana-os/ftlc), and here if the kernel should work around it.

## The demo in the README

`python tools/demo.py out`, `python tools/music.py out`, then `swift tools/encode.swift out docs/media/demo.mp4` and `python tools/gif.py out docs/media/demo.gif 3.3 41.5 960 12`. It needs macOS, Chrome and numpy.

## License

What you contribute is under the [MIT license](LICENSE).
