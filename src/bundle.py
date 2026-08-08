#!/usr/bin/env python3
"""
Fold index.html + studio-data.js + the encoder into one self-contained .html.

The folder build reads the pre-baked GIFs off disk for its thumbnails. The
single-file build has no folder, so it sets OUTLIERS_SINGLE_FILE and the page
animates the cards on canvas from the same inlined sheets the studio uses.

    python3 src/bundle.py --out outliers-gif-studio.html
"""
import argparse, re
from pathlib import Path

HERE = Path(__file__).parent
ROOT = HERE.parent


def inline(html, tag, code):
    """Replace <script src="tag"></script> with the code itself."""
    pattern = re.compile(r'<script src="' + re.escape(tag) + r'"></script>')
    if not pattern.search(html):
        raise SystemExit(f"bundle: no <script src=\"{tag}\"> in index.html")
    # a literal </script> inside the payload would close the tag early
    return pattern.sub(lambda _: "<script>\n" + code.replace("</script>", "<\\/script>")
                       + "\n</script>", html, count=1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="outliers-gif-studio.html")
    args = ap.parse_args()

    html = (ROOT / "index.html").read_text()
    # og:image, favicon and friends all point at sibling files that do not
    # travel with a single .html
    html = re.sub(r"<!--site-only.*?<!--/site-only-->", "", html, flags=re.S)
    html = html.replace("<script src=\"studio-data.js\"></script>",
                        "<script>window.OUTLIERS_SINGLE_FILE = true;</script>\n"
                        "<script src=\"studio-data.js\"></script>", 1)
    html = inline(html, "studio-data.js", (ROOT / "studio-data.js").read_text())
    html = inline(html, "src/gif-encoder.js", (HERE / "gif-encoder.js").read_text())

    # data-src is fine — the folder build reads it, the single-file build deletes
    # the node. A real src= would fire a request the host cannot answer.
    stray = re.search(r'(?<![-\w])(src|href)="(?!data:|https?:|#)[^"]+"', html)
    if stray:
        raise SystemExit(f"bundle: {stray.group(0)} would 404 when hosted")

    out = ROOT / args.out
    out.write_text(html)
    print(f"{out}  {out.stat().st_size/1e6:.1f} MB")


if __name__ == "__main__":
    main()
