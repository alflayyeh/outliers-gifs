#!/usr/bin/env python3
"""
Build the social preview card and favicon for the hosted site.

    python3 src/make_social.py --out .

Writes og.png (1200x630, what Slack/WhatsApp/Twitter show when the link is
pasted) and favicon.png / favicon.ico.
"""
import argparse, json
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

BG = (8, 8, 16)
GOLD = (240, 208, 96)
DIM = (128, 128, 136)
TEXT = (232, 232, 238)
FW, FH = 48, 72

MONO = "/System/Library/Fonts/Supplemental/Courier New Bold.ttf"
MONO_REG = "/System/Library/Fonts/Supplemental/Courier New.ttf"


def font(path, size):
    try:
        return ImageFont.truetype(path, size)
    except OSError:
        return ImageFont.load_default()


def sheet_frame(sprites, key, idx):
    im = Image.open(sprites / f"{key}.png").convert("RGBA")
    return im.crop((idx*FW, 0, idx*FW + FW, FH))


def make_og(catalog, sprites, out, W=1200, H=630):
    card = Image.new("RGBA", (W, H), BG + (255,))
    d = ImageDraw.Draw(card)

    # a faint checker, the same one the studio uses behind transparency
    for y in range(0, H, 32):
        for x in range(0, W, 32):
            if (x//32 + y//32) % 2 == 0:
                d.rectangle([x, y, x+31, y+31], fill=(13, 13, 22))

    d.text((W//2, 112), "OUTLIERS", font=font(MONO, 82), fill=GOLD, anchor="mm")
    d.text((W//2, 188), "GIF LIBRARY", font=font(MONO, 52), fill=TEXT, anchor="mm")
    d.text((W//2, 248), f"{len(catalog['characters'])} characters · walk, stand, look around · caption them",
           font=font(MONO_REG, 24), fill=DIM, anchor="mm")

    # A walking line-up along the bottom, spread across the cast rather than the
    # first N, each caught on a different step so the row reads as motion.
    chars = catalog["characters"]
    band_top, pad = 300, 40
    scale = 3
    fit = max(1, (W - pad*2) // (FW*scale))
    count = min(fit, len(chars))
    step = max(1, len(chars) // count)
    picks = [chars[(i*step) % len(chars)] for i in range(count)]

    row_y = band_top + (H - band_top - FH*scale)//2
    x0 = (W - FW*scale*count)//2
    for i, c in enumerate(picks):
        frames = c["walk"]["down"]
        sp = sheet_frame(sprites, c["key"], frames[i % len(frames)])
        sp = sp.resize((FW*scale, FH*scale), Image.NEAREST)
        card.alpha_composite(sp, (x0 + i*FW*scale, row_y))

    card.convert("RGB").save(out / "og.png", quality=92)
    return out / "og.png"


def make_favicon(catalog, sprites, out):
    """The lead character's head, since a 32px full body is unreadable."""
    c = catalog["characters"][0]
    sp = sheet_frame(sprites, c["key"], c["idle"]["down"])
    box = sp.getbbox()
    head = sp.crop((box[0], box[1], box[2], box[1] + (box[3]-box[1])//2))
    side = max(head.width, head.height)
    sq = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    sq.alpha_composite(head, ((side-head.width)//2, (side-head.height)//2))
    sq.resize((64, 64), Image.NEAREST).save(out / "favicon.png")
    sq.resize((32, 32), Image.NEAREST).save(out / "favicon.ico", sizes=[(32, 32)])
    return out / "favicon.png"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=".")
    ap.add_argument("--game", default="~/outliers-game")
    args = ap.parse_args()
    out = Path(args.out).expanduser()
    sprites = Path(args.game).expanduser() / "assets/sprites/processed"
    catalog = json.loads((out / "catalog.json").read_text())

    print(" ", make_og(catalog, sprites, out))
    print(" ", make_favicon(catalog, sprites, out))


if __name__ == "__main__":
    main()
