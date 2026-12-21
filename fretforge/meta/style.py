"""Textfarbe passend zum Cover. Clone Hero versteht in Titel, Interpret und Album Unity-Rich-Text wie <color=#RRGGBB>."""

from __future__ import annotations

import colorsys
import subprocess

import numpy as np

from ..audio import io as aio


def accent_color(cover: bytes) -> str | None:
    """Kräftigste Farbe des Covers, aufgehellt, damit sie auf dunklem Grund lesbar bleibt. None bei grauen Covern."""
    try:
        res = subprocess.run([aio._require("ffmpeg"), "-v", "error", "-nostdin", "-i", "-", "-vf", "scale=32:32",
                              "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                             input=cover, capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    if res.returncode != 0 or len(res.stdout) < 32 * 32 * 3:
        return None
    px = np.frombuffer(res.stdout[: 32 * 32 * 3], dtype=np.uint8).reshape(-1, 3) / 255.0
    hsv = np.array([colorsys.rgb_to_hsv(*p) for p in px])
    h, s, v = hsv[:, 0], hsv[:, 1], hsv[:, 2]
    weight = s * v * (s > 0.25) * (v > 0.2)  # satte, nicht zu dunkle Pixel zählen
    if weight.sum() < 0.04 * len(px):  # fast grau/schwarz/weiß: lieber keine Farbe als eine falsche
        return None
    bins = np.minimum((h * 12).astype(int), 11)
    best = int(np.argmax([weight[bins == b].sum() for b in range(12)]))
    sel = (bins == best) & (weight > 0)
    hue = float(np.average(h[sel], weights=weight[sel]))  # Hue ist hier gut genug (Rot-Umlauf ignorieren)
    sat = float(np.clip(np.average(s[sel], weights=weight[sel]), 0.45, 0.9))
    r, g, b = colorsys.hsv_to_rgb(hue, sat, 1.0)
    return "#{:02X}{:02X}{:02X}".format(int(r * 255), int(g * 255), int(b * 255))


def lighten(hex_color: str, amount: float = 0.55) -> str:
    c = [int(hex_color[i:i + 2], 16) for i in (1, 3, 5)]
    return "#{:02X}{:02X}{:02X}".format(*(int(x + (255 - x) * amount) for x in c))


def style_fields(title: str, artist: str, color: str) -> tuple[str, str]:
    """Titel in der Albumfarbe, Interpret in einem helleren Ton davon."""
    return f"<color={color}>{title}</color>", f"<color={lighten(color)}>{artist}</color>"
