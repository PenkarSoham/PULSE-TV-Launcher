# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
"""Regenerates the layered SVG scenes in web/scenes (original artwork)."""
import math
import random
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "web" / "scenes"
W, H = 1920, 1080

SCENES = {  # sky stops, orb (x, y, r, colour), stars, far ridges, near silhouette colour, water, haze
    "night": (["#040716", "#111c46", "#33457d"], (1500, 230, 70, "#eef3ff"), 260, ["#17234a", "#0e1733"], "#050913", False, 0),
    "golden": (["#33204f", "#c2536a", "#ffc46b"], (1220, 590, 130, "#ffe3a3"), 0, ["#9a4a5c", "#5b2c47"], "#1d0f22", False, 0),
    "waterline": (["#071c33", "#1c5e82", "#a8d8d9"], (520, 400, 80, "#fff6dd"), 40, ["#245a70", "#123b52"], "#06141f", True, 0),
    "fog": (["#59666f", "#95a3a8", "#d6dcda"], (960, 300, 110, "#f4f5ef"), 0, ["#7d8c91", "#56676d"], "#1f2b30", False, 4),
    "rainforest": (["#0e3b3a", "#4f8f72", "#f2d9a0"], (1460, 470, 100, "#fff0c2"), 0, ["#2f6a55", "#18463a"], "#06180f", False, 2),
}


def ridge(rng, base, amp, colour, step=80):
    points = [f"0,{H}"]
    phase = rng.random() * 6
    for x in range(0, W + step, step):
        y = base + math.sin(x / 260 + phase) * amp + rng.uniform(-amp, amp) * 0.45
        points.append(f"{x},{y:.0f}")
    points.append(f"{W},{H}")
    return f'<polygon fill="{colour}" points="{" ".join(points)}"/>'


def pine(x, y, h, colour):
    parts = []
    for i in range(4):
        top = y - h + i * h * 0.2
        half = h * (0.09 + i * 0.045)
        parts.append(f"M{x:.0f} {top:.0f}L{x + half:.0f} {top + h * 0.34:.0f}L{x - half:.0f} {top + h * 0.34:.0f}Z")
    return f'<path fill="{colour}" d="{"".join(parts)}M{x - 5:.0f} {y - h * .1:.0f}h10v{h * .1 + 20:.0f}h-10Z"/>'


def frond(rng, x, y, length, angle, colour):
    ex, ey = x + math.cos(angle) * length, y + math.sin(angle) * length
    mx, my = (x + ex) / 2, (y + ey) / 2 - length * 0.25
    w = length * rng.uniform(0.1, 0.18)
    return (f'<path fill="{colour}" d="M{x:.0f} {y:.0f}Q{mx:.0f} {my - w:.0f} {ex:.0f} {ey:.0f}'
            f'Q{mx:.0f} {my + w:.0f} {x:.0f} {y:.0f}Z"/>')


def svg(body):
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" preserveAspectRatio="xMidYMax slice">{body}</svg>'


def build(name, spec):
    sky, (ox, oy, orb, glow), stars, ridges, near, water, haze = spec
    rng = random.Random(name)
    stops = "".join(f'<stop offset="{i / (len(sky) - 1):.2f}" stop-color="{c}"/>' for i, c in enumerate(sky))
    back = [f'<defs><linearGradient id="s" x1="0" y1="0" x2="0" y2="1">{stops}</linearGradient>'
            f'<radialGradient id="g"><stop offset="0" stop-color="{glow}" stop-opacity=".55"/>'
            f'<stop offset="1" stop-color="{glow}" stop-opacity="0"/></radialGradient></defs>',
            f'<rect width="{W}" height="{H}" fill="url(#s)"/>']
    for _ in range(stars):
        back.append(f'<circle cx="{rng.uniform(0, W):.0f}" cy="{rng.uniform(0, 640):.0f}" r="{rng.uniform(.5, 2):.1f}" '
                    f'fill="#fff" opacity="{rng.uniform(.25, .95):.2f}"/>')
    back.append(f'<circle cx="{ox}" cy="{oy}" r="{orb * 4}" fill="url(#g)"/><circle cx="{ox}" cy="{oy}" r="{orb}" fill="{glow}"/>')
    for i, colour in enumerate(ridges):
        back.append(ridge(rng, 700 + i * 100, 80 - i * 20, colour))
        if i < haze:
            back.append(f'<rect y="{680 + i * 100}" width="{W}" height="130" fill="{sky[-1]}" opacity=".28"/>')
    if water:
        back.append(f'<rect y="840" width="{W}" height="240" fill="{ridges[-1]}"/>')
        for _ in range(90):
            y = rng.uniform(852, 1060)
            x = rng.gauss(ox, 40 + (y - 840) * 1.6)
            back.append(f'<rect x="{x:.0f}" y="{y:.0f}" width="{rng.uniform(20, 110):.0f}" height="3" rx="1.5" fill="{glow}" opacity="{rng.uniform(.15, .6):.2f}"/>')
    front = []
    if name == "rainforest":
        for cx, cy, a0, a1 in ((0, 1080, -1.7, 0.1), (1920, 1080, -3.2, -1.45), (0, 0, 0.1, 1.2), (1920, 0, 2.0, 3.0)):
            for _ in range(11 if cy else 6):
                front.append(frond(rng, cx, cy, rng.uniform(260, 560) * (1 if cy else .65), rng.uniform(a0, a1), near))
    elif water:
        front.append(ridge(rng, 1050, 14, near, 60))
        for x in list(range(20, 360, 16)) + list(range(1580, 1920, 16)):
            h = rng.uniform(80, 270)
            front.append(f'<path stroke="{near}" stroke-width="5" fill="none" stroke-linecap="round" d="M{x} 1080q{rng.uniform(-12, 12):.0f} {-h / 2:.0f} {rng.uniform(-40, 40):.0f} {-h:.0f}"/>')
    else:
        front.append(ridge(rng, 1020, 28, near, 60))
        for x in range(-20, W + 60, 62):
            edge = abs(x - W / 2) / (W / 2)
            front.append(pine(x + rng.uniform(-18, 18), 1050 + rng.uniform(-14, 20), 90 + 270 * edge ** 2 * rng.uniform(.65, 1.15), near))
    (OUT / f"{name}.svg").write_text(svg("".join(back)))
    (OUT / f"{name}.fg.svg").write_text(svg("".join(front)))


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for scene, spec in SCENES.items():
        build(scene, spec)
    print("wrote", len(list(OUT.glob("*.svg"))), "files")
