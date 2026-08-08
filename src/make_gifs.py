#!/usr/bin/env python3
"""
Build the OUTLIERS GIF library from the game's sprite sheets.

Reads assets/sprites/processed/*.png + manifest.json from the game build and
writes one GIF per character per action, plus PNG stills and a cast showcase.

    python3 src/make_gifs.py --game ~/outliers-game --out .
"""
import argparse, base64, json, re, shutil
from pathlib import Path
from PIL import Image

FW, FH = 48, 72          # frame size in the sheets
WALK_FPS = 8             # matches buildAnims() in game.js
TURN_MS = 420            # per-direction hold in the "turn" loop
SCALE = 4                # library scale: 48x72 -> 192x288

# The two characters the game never lists in data.js.
EXTRA_NAMES = {
    "mbs":  ("Mohammed bin Salman", "HRH the Crown Prince"),
    "nora_alsarhan": ("Nora Alsarhan", "CEO of SVC"),
}


def read_names(game: Path):
    """Pull key/name/title out of data.js so the gallery uses the game's own labels."""
    src = (game / "data.js").read_text()
    names = {}
    for key, name, title in re.findall(
            r'key:"(\w+)",\s*name:"([^"]+)",\s*title:"([^"]*)"', src):
        names[key] = (name, title)
    for key, name in re.findall(r'(\w+):\s*\{\s*key:"\1",\s*name:"([^"]+)"\s*\}', src):
        names.setdefault(key, (name, "Team lead"))
    names.update(EXTRA_NAMES)
    return names


def rows_to_actions(rows):
    """Map manifest rows to named animations, mirroring buildAnims() in game.js."""
    r = [list(x) for x in rows]
    if len(r) >= 4:
        dirs = [("down", r[0]), ("up", r[1]), ("left", r[2]), ("right", r[3])]
    else:                                   # 3-row sheets: down / right / left
        dirs = [("down", r[0]), ("right", r[1]), ("left", r[2])]
        dirs.append(("up", r[0]))           # no back view drawn; reuse the front
    idle = {d: frames[0] for d, frames in dirs}
    walk = {d: (frames[1:] or frames) for d, frames in dirs}
    return idle, walk


def cut(sheet, idx):
    x = idx * FW
    return sheet.crop((x, 0, x + FW, FH))


def upscale(img, scale):
    return img.resize((img.width * scale, img.height * scale), Image.NEAREST)


def save_gif(frames, path, duration, loop=0):
    """Write a transparent GIF. Index 255 is reserved as the transparent slot."""
    rgb = [f.convert("RGB") for f in frames]
    strip = Image.new("RGB", (rgb[0].width, rgb[0].height * len(rgb)))
    for i, f in enumerate(rgb):
        strip.paste(f, (0, i * f.height))
    pal_src = strip.quantize(colors=255, method=Image.MEDIANCUT)

    out = []
    for src, f in zip(rgb, frames):
        p = src.quantize(palette=pal_src, dither=Image.NONE)
        alpha = f.split()[3].point(lambda a: 255 if a < 128 else 0)
        p.paste(255, mask=alpha)            # transparent pixels -> reserved index
        out.append(p)

    path.parent.mkdir(parents=True, exist_ok=True)
    out[0].save(path, save_all=True, append_images=out[1:], duration=duration,
                loop=loop, transparency=255, disposal=2, optimize=False)
    verify(path, len(out))


def walk_across(sheet, walk_frames, scale, span=3.0, steps=24, margin=6):
    """Character walks left-to-right over a transparent canvas `span` bodies wide.

    The travel is clamped to the art's own bounding box so a sliver of the
    character is on screen in every single frame. Letting them start fully
    outside produces empty frames, and Pillow writes a GIF that some decoders
    then refuse to read."""
    w, h = int(FW * span), FH
    box = union_bbox(sheet, walk_frames)
    x0 = margin - box[2]                    # right edge of the art just inside the frame
    x1 = w - margin - box[0]                # left edge of the art just short of the end
    out = []
    for i in range(steps):
        canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        x = round(x0 + (x1 - x0) * i / (steps - 1))
        canvas.paste(cut(sheet, walk_frames[i % len(walk_frames)]), (x, 0))
        out.append(upscale(canvas, scale))
    return out


def union_bbox(sheet, frames):
    """Bounding box of the drawn pixels across a set of frames."""
    box = None
    for i in frames:
        b = cut(sheet, i).getbbox()
        if b is None:
            continue
        box = b if box is None else (min(box[0], b[0]), min(box[1], b[1]),
                                     max(box[2], b[2]), max(box[3], b[3]))
    return box or (0, 0, FW, FH)


def verify(path, expected_frames):
    """Open a written GIF and decode every frame. A file that merely opens is not
    proof — a malformed frame descriptor only shows up on seek."""
    im = Image.open(path)
    size, n = im.size, im.n_frames
    for i in range(n):
        im.seek(i)
        im.load()
        if im.size != size:
            raise ValueError(f"{path}: frame {i} is {im.size}, expected {size}")
    if n > expected_frames:
        raise ValueError(f"{path}: {n} frames written, only {expected_frames} given")
    return n


def build_cast(sheets, keys, walks, scale=2, cols=7):
    """One looping showcase frame-set with every character walking in place."""
    rows = (len(keys) + cols - 1) // cols
    canvas_size = (FW * cols, FH * rows)
    longest = max(len(walks[k]["down"]) for k in keys)
    out = []
    for step in range(longest):
        canvas = Image.new("RGBA", canvas_size, (0, 0, 0, 0))
        for i, k in enumerate(keys):
            fr = walks[k]["down"]
            canvas.paste(cut(sheets[k], fr[step % len(fr)]),
                         ((i % cols) * FW, (i // cols) * FH))
        out.append(upscale(canvas, scale))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--game", default="~/outliers-game")
    ap.add_argument("--out", default=".")
    ap.add_argument("--scale", type=int, default=SCALE)
    args = ap.parse_args()

    game = Path(args.game).expanduser()
    out = Path(args.out).expanduser()
    sprites = game / "assets/sprites/processed"
    manifest = json.loads((sprites / "manifest.json").read_text())
    names = read_names(game)

    sheets, walks, catalog = {}, {}, []
    walk_ms = round(1000 / WALK_FPS)

    for key, meta in manifest.items():
        sheet = Image.open(sprites / f"{key}.png").convert("RGBA")
        sheets[key] = sheet
        idle, walk = rows_to_actions(meta["rows"])
        walks[key] = walk
        name, title = names.get(key, (key.replace("_", " ").title(), ""))
        # the studio needs the drawn extent to frame a walk-across the same way
        box = union_bbox(sheet, sorted(set(sum(walk.values(), []) + list(idle.values()))))
        entry = {"key": key, "name": name, "title": title, "box": list(box),
                 "idle": idle, "walk": walk, "gifs": {}, "stills": {}}

        for d in ("down", "up", "left", "right"):
            frames = [upscale(cut(sheet, i), args.scale) for i in walk[d]]
            rel = f"gifs/{key}/{key}-walk-{d}.gif"
            save_gif(frames, out / rel, walk_ms)
            entry["gifs"][f"walk-{d}"] = rel

            still_rel = f"gifs/{key}/{key}-stand-{d}.png"
            (out / still_rel).parent.mkdir(parents=True, exist_ok=True)
            upscale(cut(sheet, idle[d]), args.scale).save(out / still_rel)
            entry["stills"][f"stand-{d}"] = still_rel

        # look around: idle in each direction, held
        turn = [upscale(cut(sheet, idle[d]), args.scale)
                for d in ("down", "left", "up", "right")]
        rel = f"gifs/{key}/{key}-turn.gif"
        save_gif(turn, out / rel, TURN_MS)
        entry["gifs"]["turn"] = rel

        rel = f"gifs/{key}/{key}-walk-across.gif"
        save_gif(walk_across(sheet, walk["right"], args.scale), out / rel, walk_ms)
        entry["gifs"]["walk-across"] = rel

        catalog.append(entry)
        print(f"  {key:18s} {len(entry['gifs'])} gifs")

    keys = [c["key"] for c in catalog]
    save_gif(build_cast(sheets, keys, walks), out / "gifs/cast-lineup.gif", walk_ms)

    # Sheets travel with the studio page, inlined as data URIs. A double-clicked
    # index.html can't read a canvas drawn from a file:// image (Chrome taints
    # it), and the studio has to read pixels back to encode a GIF.
    dest = out / "assets/sprites"
    dest.mkdir(parents=True, exist_ok=True)
    for key in keys:
        shutil.copy(sprites / f"{key}.png", dest / f"{key}.png")
    shutil.copy(sprites / "manifest.json", dest / "manifest.json")

    data = {"frame": [FW, FH], "scale": args.scale, "fps": WALK_FPS,
            "characters": catalog}
    (out / "catalog.json").write_text(json.dumps(data, indent=1))

    for entry in catalog:
        raw = (sprites / f"{entry['key']}.png").read_bytes()
        entry["sheet"] = "data:image/png;base64," + base64.b64encode(raw).decode()
    (out / "studio-data.js").write_text(
        "/* Generated by src/make_gifs.py — sprite sheets inlined for offline use. */\n"
        "window.OUTLIERS = " + json.dumps(data, separators=(",", ":")) + ";\n")

    size = (out / "studio-data.js").stat().st_size / 1e6
    print(f"\n{len(catalog)} characters -> {out}  (studio-data.js {size:.1f} MB)")


if __name__ == "__main__":
    main()
