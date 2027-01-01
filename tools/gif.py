"""The moving picture of the README: python tools/gif.py <folder of demo.py> <out.gif> [from] [to] [width] [pictures per second]"""
import json, sys
from pathlib import Path
from PIL import Image

folder, out = Path(sys.argv[1]), sys.argv[2]
start, end, width, rate = (float(a) if len(sys.argv) > k else d for k, d, a in ((k, d, sys.argv[k] if len(sys.argv) > k else 0) for k, d in ((3, 0), (4, 1e9), (5, 800), (6, 10))))
times = json.loads((folder / "times.json").read_text())
end, frames, last, at = min(end, times[-1]), [], -1, 0
for n in range(int((end - start) * rate)):
    while at + 2 < len(times) and times[at + 1] <= start + n / rate: at += 1
    if at == last: frames[-1][1] += 1; continue              # nothing changed: the picture before stays longer
    last = at
    image = Image.open(folder / f"frames/{at:05}.jpg").convert("RGB")
    frames.append([image.resize((int(width), round(image.height * width / image.width)), Image.LANCZOS), 1])
# One palette for all, made from a few pictures of every scene, so that still parts do not flicker. Only the opening has many colors, and its own palette.
def paint(frames, colors):
    some = [f for f, _ in frames[:: max(1, len(frames) // 24)]]
    sheet = Image.new("RGB", (some[0].width, some[0].height * len(some)))
    for k, f in enumerate(some): sheet.paste(f, (0, k * f.height))
    palette = sheet.quantize(colors, method=Image.Quantize.MEDIANCUT, kmeans=3 if colors > 128 else 0)
    return [f.quantize(palette=palette, dither=Image.Dither.NONE) for f, _ in frames]


opening = sum(t < json.loads((folder / "scenes.json").read_text())[1] + .6 - start for t in [sum(n for _, n in frames[:k]) / rate for k in range(len(frames))])
flat = (paint(frames[:opening], 256) if opening else []) + paint(frames[opening:], 128)
flat[0].save(out, save_all=True, append_images=flat[1:], duration=[round(n * 1000 / rate) for _, n in frames], loop=0, optimize=False, disposal=1)
print(len(flat), "pictures,", Path(out).stat().st_size // 1000, "kB")
