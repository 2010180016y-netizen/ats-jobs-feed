#!/usr/bin/env python3
"""Render the 512x512 ATS Jobs Feed icon (flat geometric vector style).

Design
------
* Deep navy rounded square (#0C2135) with a lighter navy corner shape.
* Teal briefcase (#17B8A6) with a seam + clasp — "job".
* Two feed lines inside the briefcase — "job feed / listing".
* A coral "live" dot with a teal ring in the top-right corner — "live watch".

Everything is drawn at 4x (2048 px) and downsampled with LANCZOS for crisp
anti-aliased edges. No AI-generated art, no text. Run:

    python3 scripts/make_icon.py       # writes .actor/icon.png + .actor/icon.svg
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
OUT_PNG = ROOT / ".actor" / "icon.png"
OUT_SVG = ROOT / ".actor" / "icon.svg"

SIZE = 512
SCALE = 4  # supersampling factor

# Palette
NAVY = (12, 33, 53)  # #0C2135 background
NAVY_DEEP = (8, 24, 40)  # #081828 seam / shadow
NAVY_LIGHT = (18, 50, 74)  # #12324A corner shape
TEAL = (23, 184, 166)  # #17B8A6 briefcase
TEAL_LIGHT = (158, 227, 218)  # #9EE3DA secondary feed line
WHITE = (231, 251, 247)  # #E7FBF7 primary feed line
CORAL = (255, 122, 89)  # #FF7A59 live dot
MINT = (44, 224, 196)  # #2CE0C4 live ring


def _s(value: float) -> int:
    return int(round(value * SCALE))


def draw_icon() -> Image.Image:
    size = SIZE * SCALE
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # Rounded-square background
    d.rounded_rectangle([0, 0, size - 1, size - 1], radius=_s(112), fill=NAVY)

    # Lighter navy corner shape (big circle, clipped by the rounded background)
    d.ellipse([_s(300), _s(300), _s(640), _s(640)], fill=NAVY_LIGHT)
    # Small top-left accent dot-grid feel
    d.ellipse([_s(52), _s(52), _s(92), _s(92)], fill=NAVY_LIGHT)

    # Briefcase handle (ring) — bottom sits behind the briefcase body
    d.rounded_rectangle([_s(196), _s(120), _s(316), _s(250)], radius=_s(42), outline=TEAL, width=_s(24))

    # Briefcase body
    d.rounded_rectangle([_s(92), _s(196), _s(420), _s(396)], radius=_s(44), fill=TEAL)

    # Briefcase seam (navy line splitting the flap)
    d.rounded_rectangle([_s(92), _s(262), _s(420), _s(276)], radius=0, fill=NAVY)

    # Clasp
    d.rounded_rectangle([_s(222), _s(238), _s(290), _s(302)], radius=_s(16), fill=NAVY)
    d.rounded_rectangle([_s(244), _s(258), _s(268), _s(282)], radius=_s(7), fill=WHITE)

    # Feed lines inside the briefcase — the "job feed"
    # Row 1: dot + long line
    d.ellipse([_s(126), _s(312), _s(152), _s(338)], fill=WHITE)
    d.rounded_rectangle([_s(166), _s(314), _s(386), _s(336)], radius=_s(11), fill=WHITE)
    # Row 2: dot + shorter line (lighter)
    d.ellipse([_s(126), _s(350), _s(152), _s(376)], fill=TEAL_LIGHT)
    d.rounded_rectangle([_s(166), _s(352), _s(326), _s(374)], radius=_s(11), fill=TEAL_LIGHT)

    # Live dot with ring (top-right) — "live watch"
    cx, cy = 396, 112
    d.ellipse([_s(cx - 38), _s(cy - 38), _s(cx + 38), _s(cy + 38)], fill=NAVY)
    d.ellipse([_s(cx - 36), _s(cy - 36), _s(cx + 36), _s(cy + 36)], outline=MINT, width=_s(8))
    d.ellipse([_s(cx - 20), _s(cy - 20), _s(cx + 20), _s(cy + 20)], fill=CORAL)

    # Apply rounded-square alpha mask so the corner shape never leaks outside
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, size - 1, size - 1], radius=_s(112), fill=255)
    img.putalpha(mask)

    return img.resize((SIZE, SIZE), Image.LANCZOS)


def svg_source() -> str:
    return """<svg xmlns="http://www.w3.org/2000/svg" width="512" height="512" viewBox="0 0 512 512">
  <defs><clipPath id="r"><rect width="512" height="512" rx="112"/></clipPath></defs>
  <g clip-path="url(#r)">
    <rect width="512" height="512" fill="#0C2135"/>
    <circle cx="470" cy="470" r="170" fill="#12324A"/>
    <circle cx="72" cy="72" r="20" fill="#12324A"/>
    <rect x="196" y="120" width="120" height="130" rx="42" fill="none" stroke="#17B8A6" stroke-width="24"/>
    <rect x="92" y="196" width="328" height="200" rx="44" fill="#17B8A6"/>
    <rect x="92" y="262" width="328" height="14" fill="#0C2135"/>
    <rect x="222" y="238" width="68" height="64" rx="16" fill="#0C2135"/>
    <rect x="244" y="258" width="24" height="24" rx="7" fill="#E7FBF7"/>
    <circle cx="139" cy="325" r="13" fill="#E7FBF7"/>
    <rect x="166" y="314" width="220" height="22" rx="11" fill="#E7FBF7"/>
    <circle cx="139" cy="363" r="13" fill="#9EE3DA"/>
    <rect x="166" y="352" width="160" height="22" rx="11" fill="#9EE3DA"/>
    <circle cx="396" cy="112" r="38" fill="#0C2135"/>
    <circle cx="396" cy="112" r="32" fill="none" stroke="#2CE0C4" stroke-width="8"/>
    <circle cx="396" cy="112" r="20" fill="#FF7A59"/>
  </g>
</svg>
"""


def main() -> None:
    OUT_PNG.parent.mkdir(parents=True, exist_ok=True)
    img = draw_icon()
    img.save(OUT_PNG, format="PNG", optimize=True)
    OUT_SVG.write_text(svg_source(), encoding="utf-8")
    print(f"wrote {OUT_PNG} ({img.size[0]}x{img.size[1]}) and {OUT_SVG}")


if __name__ == "__main__":
    main()
