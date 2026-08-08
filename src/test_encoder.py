#!/usr/bin/env python3
"""Round-trip test for src/gif-encoder.js: encode in node, decode with PIL, compare."""
import json, subprocess, sys, tempfile
from pathlib import Path
from PIL import Image, ImageSequence

HERE = Path(__file__).parent
TMP = Path(tempfile.mkdtemp())

NODE = r"""
const fs=require('fs');
const {encodeGIF}=require(process.argv[2]);
const spec=JSON.parse(fs.readFileSync(process.argv[3],'utf8'));
const raw=fs.readFileSync(process.argv[4]);
const per=spec.width*spec.height*4;
const frames=[];
for(let i=0;i<spec.count;i++)
  frames.push({width:spec.width,height:spec.height,
               data:new Uint8ClampedArray(raw.subarray(i*per,(i+1)*per))});
fs.writeFileSync(process.argv[5],
  Buffer.from(encodeGIF(frames,{delay:spec.delay,scale:spec.scale})));
"""


def roundtrip(frames, delay, label, scale=1):
    w, h = frames[0].size[0] * scale, frames[0].size[1] * scale
    blob = b"".join(f.convert("RGBA").tobytes() for f in frames)
    (TMP / "raw.bin").write_bytes(blob)
    (TMP / "spec.json").write_text(json.dumps(
        {"width": frames[0].size[0], "height": frames[0].size[1],
         "count": len(frames), "delay": delay, "scale": scale}))
    (TMP / "run.js").write_text(NODE)
    out = TMP / f"{label}.gif"
    subprocess.run(["node", str(TMP / "run.js"), str(HERE / "gif-encoder.js"),
                    str(TMP / "spec.json"), str(TMP / "raw.bin"), str(out)], check=True)

    im = Image.open(out)
    decoded = [f.convert("RGBA") for f in ImageSequence.Iterator(im)]
    assert im.size == (w, h), f"{label}: size {im.size} != {(w, h)}"
    assert len(decoded) == len(frames), f"{label}: {len(decoded)} frames != {len(frames)}"
    assert abs(im.info["duration"] - delay) <= 10, f"{label}: duration {im.info['duration']}"

    if scale > 1:                       # compare against the nearest-neighbour blow-up
        frames = [f.resize((w, h), Image.NEAREST) for f in frames]

    worst, total, n_px = 0, 0, 0
    for n, (src, got) in enumerate(zip(frames, decoded)):
        s, g = src.convert("RGBA").load(), got.load()
        for y in range(h):
            for x in range(w):
                sp, gp = s[x, y], g[x, y]
                if sp[3] < 128:
                    assert gp[3] < 128, f"{label}: f{n} ({x},{y}) should be transparent"
                    continue
                assert gp[3] >= 128, f"{label}: f{n} ({x},{y}) lost opacity"
                err = max(abs(a - b) for a, b in zip(sp[:3], gp[:3]))
                worst = max(worst, err)
                total += err
                n_px += 1
    mean = total / max(1, n_px)
    print(f"  {label + ('' if scale == 1 else f' x{scale}'):14s} "
          f"{len(frames)}f {w}x{h}  {out.stat().st_size:>7,}B  "
          f"mean err {mean:5.2f}  max {worst}")
    return mean, worst, out


def main():
    game = Path("~/outliers-game/assets/sprites/processed").expanduser()
    sheet = Image.open(game / "sarah.png").convert("RGBA")
    walk = [sheet.crop((i * 48, 0, i * 48 + 48, 72)) for i in (1, 2, 3, 4)]
    big = [f.resize((192, 288), Image.NEAREST) for f in walk]

    fails = []

    # The sprites are anti-aliased (~5k colours), so 255 slots means some error.
    # PIL's own median cut is the yardstick: we must be in the same league.
    mean, worst, gif = roundtrip(big, 120, "sprite")
    baseline = pil_error(big)
    print(f"  {'(PIL baseline)':14s} {' ' * 26}mean err {baseline:5.2f}")
    if mean > baseline + 0.25:      # must match PIL's median cut or better
        fails.append(f"sprite quantisation {mean:.2f} vs PIL {baseline:.2f}")

    # a couple of flat colours: palette must be exact
    flat = Image.new("RGBA", (32, 32), (240, 208, 96, 255))
    flat.paste((64, 208, 128, 255), (0, 0, 16, 16))
    mean, worst, _ = roundtrip([flat, flat.transpose(Image.FLIP_LEFT_RIGHT)], 200, "flat")
    if worst != 0:
        fails.append(f"flat colours should be lossless, max err {worst}")

    # fully opaque, single frame
    mean, worst, _ = roundtrip([big[0].convert("RGB").convert("RGBA")], 100, "opaque")

    # scale must be a clean nearest-neighbour blow-up of the 1x encode
    small = [f.copy() for f in walk]
    mean, worst, _ = roundtrip(small, 120, "scaled", scale=6)
    base_mean, _, _ = roundtrip(small, 120, "unscaled")
    if abs(mean - base_mean) > 0.01:
        fails.append(f"scale changed quantisation: {mean:.2f} vs {base_mean:.2f}")

    # a smooth gradient, the worst case for a 255-colour table
    grad = Image.new("RGBA", (140, 90))
    px = grad.load()
    for y in range(90):
        for x in range(140):
            px[x, y] = (x * 255 // 139, y * 255 // 89, (x + y) % 256, 255)
    mean, worst, _ = roundtrip([grad], 100, "gradient")
    if mean > 12:
        fails.append(f"gradient mean error {mean:.2f}")

    # the incremental path the page uses must produce the very same bytes
    if not async_matches_sync():
        fails.append("encodeGIFAsync output differs from encodeGIF")
    else:
        print(f"  {'async':14s} byte-identical to the sync encoder")

    # side-by-side proof sheet for eyeballing
    contact(gif, big, TMP / "compare.png")
    print(f"  visual check: {TMP / 'compare.png'}")

    for f in fails:
        print("  FAIL:", f)
    print("FAIL" if fails else "all encoder tests passed")
    return 1 if fails else 0


ASYNC_CHECK = r"""
const {encodeGIF,encodeGIFAsync}=require(process.argv[2]);
const frames=[];
for(let f=0;f<5;f++){
  const w=37,h=23,data=new Uint8ClampedArray(w*h*4);
  for(let i=0;i<w*h;i++){
    data[i*4]=(i*7+f*13)%256; data[i*4+1]=(i*3)%256; data[i*4+2]=(i+f)%256;
    data[i*4+3]=(i%11===0)?0:255;          // scattered holes exercise transparency
  }
  frames.push({width:w,height:h,data});
}
const a=encodeGIF(frames,{delay:90,scale:3});
let ticks=0;
encodeGIFAsync(frames,{delay:90,scale:3},()=>ticks++).then(b=>{
  const same=a.length===b.length && a.every((v,i)=>v===b[i]);
  console.log(JSON.stringify({same,bytes:a.length,progressCalls:ticks}));
  process.exit(same&&ticks>1?0:1);
});
"""


def async_matches_sync():
    (TMP / "async.js").write_text(ASYNC_CHECK)
    r = subprocess.run(["node", str(TMP / "async.js"), str(HERE / "gif-encoder.js")],
                       capture_output=True, text=True)
    if r.stdout.strip():
        print("  async check:", r.stdout.strip())
    return r.returncode == 0


def pil_error(frames):
    """Mean channel error PIL gets quantising the same frames to 255 colours.

    Counts opaque pixels only — the same pixels the encoder test measures.
    Averaging over the transparent margin too would flatter the baseline."""
    strip = Image.new("RGBA", (frames[0].width, frames[0].height * len(frames)))
    for i, f in enumerate(frames):
        strip.paste(f.convert("RGBA"), (0, i * f.height))
    rgb = strip.convert("RGB")
    got = rgb.quantize(colors=255, method=Image.MEDIANCUT, dither=Image.NONE).convert("RGB")
    a, b, al = rgb.load(), got.load(), strip.split()[3].load()
    total, n = 0, 0
    for y in range(strip.height):
        for x in range(strip.width):
            if al[x, y] < 128:
                continue
            total += max(abs(p - q) for p, q in zip(a[x, y], b[x, y]))
            n += 1
    return total / max(1, n)


def contact(gif_path, originals, out):
    """Original frames on top, node-encoded below, on the studio's dark background."""
    dec = [f.convert("RGBA") for f in ImageSequence.Iterator(Image.open(gif_path))]
    w, h = originals[0].size
    sheet = Image.new("RGBA", (w * len(dec), h * 2), (16, 16, 24, 255))
    for i, (o, d) in enumerate(zip(originals, dec)):
        sheet.alpha_composite(o.convert("RGBA"), (i * w, 0))
        sheet.alpha_composite(d, (i * w, h))
    sheet.save(out)


if __name__ == "__main__":
    sys.exit(main())
