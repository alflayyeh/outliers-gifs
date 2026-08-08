# OUTLIERS — GIF Library

Every character from *OUTLIERS: One Gazillion Problems* as a downloadable GIF. Pick
someone, pick what they do, put your own text under them, download it.

Nothing is uploaded anywhere — the GIF is encoded in your browser.

## Use it

**Online:** open the site. **Offline:** download `outliers-gif-studio.html` and
double-click it. It is the whole thing in one file: no server, no internet, no install.

**Ready-made files** live in `gifs/<character>/` — walking in four directions, looking
around, walking across the frame, plus standing stills. All at 4× (192×288) with a
transparent background.

## What you can make

- Any of the 19 characters, walking in any direction, standing, or looking around
- **Walk across** — they stroll through a wide transparent strip
- **A line-up** — add up to eight people with the `+` on a card and they walk together
- **Captions** — type under any character; in a line-up each person gets their own line.
  "Use their names" fills them in for you. Any language works, Arabic included
- Sizes 1×–8×, speed 2–20 fps, and a transparent, dark, white, gold or green-screen
  background

Transparent GIFs sit on any background but have hard edges — GIF only does on/off
transparency. For Slack or WhatsApp, transparent at 2×–4× usually looks right; for a
slide, pick a solid background that matches the deck.

## Build it yourself

```bash
python3 src/make_gifs.py --game ~/outliers-game --out . --scale 4   # the gifs/ folder
python3 src/make_social.py --out .                                  # og.png + favicon
python3 src/bundle.py                                               # the single file
python3 src/test_encoder.py                                         # encoder tests
```

`make_gifs.py` needs Pillow and a copy of the game build. It reads the sprite sheets,
the sprite `manifest.json`, and pulls names and titles straight out of the game's
`data.js`, so a new character in the game appears here without editing anything.

`test_encoder.py` needs node and Pillow. It encodes with the browser encoder under node,
decodes with Pillow, and checks frame count, timing, transparency and colour against the
source: flat colours must round-trip lossless, and the anti-aliased sprites must quantise
at least as well as Pillow's own median cut.

## How it works

`src/gif-encoder.js` is a dependency-free GIF89a encoder. The art is not flat pixel art —
it is anti-aliased, roughly 5,000 colours per character — so it builds a
population-weighted palette per file (median cut, then a few Lloyd iterations) rather
than using a fixed one. It magnifies palette indices instead of pixels, so asking for 8×
costs almost nothing, and it encodes one frame per turn of the event loop so the page
stays responsive on the big ones.

Two things that are deliberate and easy to break:

- **Walk-across is clamped to the art's bounding box** so a sliver of the character is on
  screen in every frame. Pillow writes a GIF some decoders reject when a frame is fully
  transparent, so `make_gifs.py` also decodes every frame of every file it writes.
- **The sprite sheets are inlined as data URIs** in `studio-data.js`. The page has to run
  from a double-clicked file, and a canvas drawn from a `file://` image is tainted, so
  reading the pixels back to encode would throw.

Yazan's sheet only has three directions in the game (front, right, left), so his "walk
up" reuses the front view — the game does the same, so the GIFs match what you see in
play.
