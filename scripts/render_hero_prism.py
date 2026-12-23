"""Deterministic 2x-supersampled ray-optics hero artwork renderer for Hansei Showcase.

Generates `site/assets/hansei-prism-gate.jpg` (1600x900, JPEG q=88, subsampling=0)
on deep obsidian `#070b14`:
  - Left 0..46%: pure unobstructed obsidian negative space for poster typography.
  - Right ~68%: precision-machined vertical optical quartz & dark anodized titanium
    prism gate resting on a brushed graphite horizon plane with Fresnel edge highlights.
  - Far right -> prism right face: 18 razor-thin chaotic crimson/amber laser filaments
    terminating cleanly at the glass barrier in diffraction pinpoint halos (zero pass-through).
  - Prism left facet -> fading before headline: one calm, coherent laminar emerald-teal
    light sheet gliding across subtle micro-grooved brushed titanium.

Zero external assets, zero text, zero watermarks. Safe on import (`main(argv=None)`).
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

import numpy as np
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = REPO_ROOT / "site" / "assets" / "hansei-prism-gate.jpg"

# Canvas base color: #070b14
BG_R, BG_G, BG_B = 7.0 / 255.0, 11.0 / 255.0, 20.0 / 255.0


def _smoothstep(edge0: float, edge1: float, x: np.ndarray) -> np.ndarray:
    t = np.clip((x - edge0) / max(1e-9, edge1 - edge0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _segment_dist(
    px: np.ndarray,
    py: np.ndarray,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
) -> tuple[np.ndarray, np.ndarray]:
    dx = x1 - x0
    dy = y1 - y0
    denom = dx * dx + dy * dy + 1e-12
    t = np.clip(((px - x0) * dx + (py - y0) * dy) / denom, 0.0, 1.0)
    dist = np.hypot(px - (x0 + t * dx), py - (y0 + t * dy))
    return dist, t


def render_prism_scene(width: int = 2400, height: int = 1350) -> Image.Image:
    rng = np.random.default_rng(20261216)

    xs = np.linspace(0.0, 1.0, width, dtype=np.float64)[None, :]
    ys = np.linspace(0.0, 1.0, height, dtype=np.float64)[:, None]
    aspect = width / height

    # Initialize obsidian canvas
    img = np.empty((height, width, 3), dtype=np.float64)
    img[..., 0] = BG_R
    img[..., 1] = BG_G
    img[..., 2] = BG_B

    # Horizon plane (brushed dark anodized titanium table surface)
    horizon_y = 0.675
    table_mask = _smoothstep(horizon_y - 0.004, horizon_y + 0.006, ys)
    depth = np.clip((ys - horizon_y) / (1.0 - horizon_y), 0.0, 1.0)

    # Subtle micro-grooved brushed metal texture on the right half
    groove_1 = np.sin(ys * 820.0 + 0.4) * 0.5 + 0.5
    groove_2 = np.sin(ys * 2040.0 + 1.9) * 0.5 + 0.5
    brushed = (0.65 * groove_1 + 0.35 * groove_2) * 0.012
    right_focus = _smoothstep(0.32, 0.66, xs)
    table_sheen = (0.018 + brushed) * np.exp(-((ys - horizon_y - 0.02) / 0.14) ** 2) * right_focus
    img[..., 0] += table_mask * table_sheen * 0.72
    img[..., 1] += table_mask * table_sheen * 0.92
    img[..., 2] += table_mask * table_sheen * 1.25

    # Razor horizon specular line
    h_line = np.exp(-((ys - horizon_y) / 0.0016) ** 2) * _smoothstep(0.38, 0.58, xs) * (1.0 - _smoothstep(0.92, 1.0, xs))
    img[..., 0] += h_line * 0.11
    img[..., 1] += h_line * 0.18
    img[..., 2] += h_line * 0.24

    # Optical quartz monolith geometry (subtle perspective trapezoid, vertical gate faces)
    x_left_top, x_left_bot = 0.642, 0.642
    x_right_top, x_right_bot = 0.716, 0.716
    x_mid_back = 0.678
    y_top, y_bot = 0.145, 0.742

    # Back-depth side facet (dark anodized titanium frame + beveled optical thickness)
    prism_outer = (xs >= x_left_top - 0.010) & (xs <= x_right_top + 0.004) & (ys >= y_top - 0.012) & (ys <= y_bot + 0.008)
    prism_glass = (xs >= x_left_top) & (xs <= x_right_top) & (ys >= y_top) & (ys <= y_bot)

    # Ambient emerald/cyan studio rim halo behind the monolith
    cx, cy = 0.678, 0.455
    dist_c = np.hypot((xs - cx) * aspect, ys - cy)
    halo_teal = np.exp(-(dist_c / 0.26) ** 2) * 0.085
    halo_emerald = np.exp(-((xs - 0.625) / 0.16) ** 2) * np.exp(-((ys - 0.46) / 0.22) ** 2) * 0.075
    img[..., 0] += halo_teal * 0.25 + halo_emerald * 0.12
    img[..., 1] += halo_teal * 0.72 + halo_emerald * 0.85
    img[..., 2] += halo_teal * 1.05 + halo_emerald * 0.62

    # Dark anodized titanium housing behind glass slab
    frame_shade = 0.045 + 0.03 * np.exp(-((ys - 0.24) / 0.18) ** 2)
    frame_mask = prism_outer.astype(np.float64) * (1.0 - prism_glass.astype(np.float64))
    img[..., 0] = img[..., 0] * (1.0 - frame_mask) + frame_mask * (frame_shade * 0.85)
    img[..., 1] = img[..., 1] * (1.0 - frame_mask) + frame_mask * (frame_shade * 1.05)
    img[..., 2] = img[..., 2] * (1.0 - frame_mask) + frame_mask * (frame_shade * 1.38)

    # Internal quartz refraction volume (layered cool optical glass caustics)
    glass_u = np.clip((xs - x_left_top) / (x_right_top - x_left_top), 0.0, 1.0)
    glass_v = np.clip((ys - y_top) / (y_bot - y_top), 0.0, 1.0)
    fresnel = np.power(np.abs(glass_u - 0.5) * 2.0, 2.8)
    internal_caustic = (
        np.exp(-((glass_v - 0.525) / 0.095) ** 2) * (0.28 + 0.45 * (1.0 - glass_u))
        + 0.12 * np.exp(-((glass_u - 0.18) / 0.10) ** 2)
        + 0.08 * np.exp(-((glass_u - 0.86) / 0.08) ** 2) * np.sin(glass_v * np.pi)
    )
    gm = prism_glass.astype(np.float64)
    glass_r = 0.04 + 0.20 * fresnel + 0.06 * internal_caustic
    glass_g = 0.10 + 0.34 * fresnel + 0.46 * internal_caustic
    glass_b = 0.16 + 0.46 * fresnel + 0.42 * internal_caustic
    # Blend semi-transparent smoked optical quartz over scene
    img[..., 0] = img[..., 0] * (1.0 - 0.72 * gm) + gm * 0.72 * glass_r
    img[..., 1] = img[..., 1] * (1.0 - 0.72 * gm) + gm * 0.72 * glass_g
    img[..., 2] = img[..., 2] * (1.0 - 0.72 * gm) + gm * 0.72 * glass_b

    # Crisp glass edge bevel lines & specular streaks
    for bx, bw, col, amp in (
        (x_left_top, 0.0014, (0.72, 0.96, 1.0), 0.82),
        (x_left_top + 0.006, 0.0009, (0.22, 0.88, 0.72), 0.42),
        (x_mid_back, 0.0008, (0.45, 0.65, 0.85), 0.22),
        (x_right_top, 0.0016, (0.95, 0.96, 1.0), 0.76),
        (x_right_top - 0.005, 0.0010, (0.98, 0.68, 0.62), 0.34),
    ):
        v_env = _smoothstep(y_top - 0.006, y_top + 0.014, ys) * (1.0 - _smoothstep(y_bot - 0.014, y_bot + 0.006, ys))
        line = np.exp(-((xs - bx) / bw) ** 2) * v_env * amp
        img[..., 0] += line * col[0]
        img[..., 1] += line * col[1]
        img[..., 2] += line * col[2]

    # Top and bottom chamfer specular lines
    h_env = _smoothstep(x_left_top - 0.004, x_left_top + 0.006, xs) * (1.0 - _smoothstep(x_right_top - 0.004, x_right_top + 0.005, xs))
    for by, amp in ((y_top, 0.55), (y_bot, 0.38)):
        line = np.exp(-((ys - by) / 0.0013) ** 2) * h_env * amp
        img[..., 0] += line * 0.72
        img[..., 1] += line * 0.88
        img[..., 2] += line * 1.0

    # Subtle vertical refraction shadow reflection on the titanium horizon plane
    refl_mask = _smoothstep(horizon_y, horizon_y + 0.01, ys) * (1.0 - _smoothstep(horizon_y + 0.14, 0.98, ys))
    refl_x = np.exp(-((xs - 0.655) / 0.075) ** 2)
    img[..., 0] += refl_mask * refl_x * 0.015
    img[..., 1] += refl_mask * refl_x * 0.12
    img[..., 2] += refl_mask * refl_x * 0.10

    # =====================================================================
    # 18 Incoming Chaotic Crimson/Amber Threat Filaments (Stopped DEAD at x_right_top)
    # =====================================================================
    impact_ys = np.linspace(0.185, 0.705, 18)
    for i, iy in enumerate(impact_ys):
        # Jittered incoming angle from right edge
        jitter = float(rng.uniform(-0.14, 0.14))
        src_y = float(np.clip(iy + jitter, 0.04, 0.92))
        src_x = 1.01
        hit_x = x_right_top + 0.0005

        dist, t = _segment_dist(xs, ys, src_x, src_y, hit_x, float(iy))
        # Clamp strictly to the right side of the barrier (zero pass-through!)
        gate_clamp = (xs >= x_right_top - 0.001).astype(np.float64)

        is_amber = (i % 3 == 0)
        core_col = (1.0, 0.68, 0.28) if is_amber else (1.0, 0.36, 0.38)
        glow_col = (0.95, 0.42, 0.12) if is_amber else (0.95, 0.16, 0.22)

        core = np.exp(-(dist / 0.00095) ** 2) * gate_clamp
        glow = np.exp(-(dist / 0.0052) ** 2) * gate_clamp
        # Slightly brighter near impact point
        boost = 0.45 + 0.75 * np.power(t, 1.5)
        edge_fade = 1.0 - _smoothstep(0.95, 1.01, xs) * 0.35

        beam = (0.85 * core + 0.24 * glow) * boost * edge_fade
        img[..., 0] += beam * (0.65 * core_col[0] + 0.35 * glow_col[0])
        img[..., 1] += beam * (0.65 * core_col[1] + 0.35 * glow_col[1])
        img[..., 2] += beam * (0.65 * core_col[2] + 0.35 * glow_col[2])

        # Jewel-like diffraction pinpoint halo precisely on the glass impact plane
        hit_d = np.hypot((xs - hit_x) * aspect, ys - float(iy))
        spark = np.exp(-(hit_d / 0.0038) ** 2) * 1.15 + np.exp(-(hit_d / 0.015) ** 2) * 0.26
        img[..., 0] += spark * core_col[0]
        img[..., 1] += spark * core_col[1] * 0.85
        img[..., 2] += spark * core_col[2] * 0.80

        # Subtle vertical surface scatter strictly inside the right outer bevel
        surf_scatter = np.exp(-((xs - hit_x) / 0.0035) ** 2) * np.exp(-((ys - float(iy)) / 0.014) ** 2) * 0.22
        img[..., 0] += surf_scatter * glow_col[0]
        img[..., 1] += surf_scatter * glow_col[1]
        img[..., 2] += surf_scatter * glow_col[2]

    # =====================================================================
    # One Calm, Coherent Laminar Emerald-Teal Ribbon Exiting Leftward
    # =====================================================================
    ribbon_y = 0.468
    left_span = (xs <= x_left_top + 0.001).astype(np.float64)
    # Smooth intensity fade before reaching the headline text zone (~0.36)
    ribbon_fade_x = _smoothstep(0.30, 0.625, xs) * left_span
    # Gentle perspective taper widening slightly as light leaves the facet
    width_core = 0.0020 + 0.0032 * (1.0 - np.clip(xs / x_left_top, 0.0, 1.0))
    width_mid = 0.011 + 0.022 * (1.0 - np.clip(xs / x_left_top, 0.0, 1.0))
    width_air = 0.045 + 0.075 * (1.0 - np.clip(xs / x_left_top, 0.0, 1.0))

    r_core = np.exp(-((ys - ribbon_y) / width_core) ** 2) * ribbon_fade_x
    r_mid = np.exp(-((ys - ribbon_y) / width_mid) ** 2) * ribbon_fade_x
    r_air = np.exp(-((ys - ribbon_y) / width_air) ** 2) * ribbon_fade_x

    # Crisp laminar emerald-white core (#34d399 -> #ecfdf5) with soft sky-cyan outer caustic
    img[..., 0] += r_core * 0.68 + r_mid * 0.14 + r_air * 0.03
    img[..., 1] += r_core * 1.12 + r_mid * 0.62 + r_air * 0.14
    img[..., 2] += r_core * 0.92 + r_mid * 0.48 + r_air * 0.17

    # Mirror reflection of the emerald ribbon across the brushed titanium floor (soft edge, no hard clip)
    floor_fade_r = 1.0 - _smoothstep(x_left_top - 0.015, x_left_top + 0.045, xs)
    floor_ribbon = (
        np.exp(-((ys - (horizon_y + 0.045)) / 0.068) ** 2)
        * table_mask
        * _smoothstep(0.32, 0.635, xs)
        * floor_fade_r
        * (0.14 + 0.45 * brushed * 25.0)
    )
    img[..., 0] += floor_ribbon * 0.08
    img[..., 1] += floor_ribbon * 0.46
    img[..., 2] += floor_ribbon * 0.36

    # =====================================================================
    # Smooth Negative-Space Vignette + Soft Film Tone-Mapping + Dither
    # =====================================================================
    # Keep left 44% deeply quiet for effortless white display typography
    left_protect = 0.10 + 0.90 * _smoothstep(0.28, 0.56, xs)
    edge_v = _smoothstep(0.0, 0.11, ys) * (1.0 - _smoothstep(0.89, 1.0, ys))
    edge_h = 1.0 - _smoothstep(0.95, 1.0, xs) * 0.55
    mask = left_protect * edge_v * edge_h

    img[..., 0] = BG_R + (img[..., 0] - BG_R) * mask
    img[..., 1] = BG_G + (img[..., 1] - BG_G) * mask
    img[..., 2] = BG_B + (img[..., 2] - BG_B) * mask

    # Gentle ACES-inspired soft shoulder so specular highlights glow naturally without hard clipping
    lum_in = np.maximum(0.0, img)
    tone = lum_in / (1.0 + 0.48 * lum_in) * 1.18
    tone = np.clip(tone, 0.0, 1.0)

    # Restore exact #070b14 base tint after tone-mapping
    out = tone.copy()
    out[..., 0] = np.maximum(BG_R, out[..., 0])
    out[..., 1] = np.maximum(BG_G, out[..., 1])
    out[..., 2] = np.maximum(BG_B, out[..., 2])

    # Tiny triangular dither eliminates 8-bit dark gradient banding
    dither = (rng.random((height, width, 3)) - rng.random((height, width, 3))) * (0.65 / 255.0)
    rgb_u8 = np.clip((out + dither) * 255.0, 0.0, 255.0).astype(np.uint8)
    return Image.fromarray(rgb_u8, mode="RGB")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(allow_abbrev=False, description="Render Hansei hero prism artwork.")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--width", type=int, default=1600)
    parser.add_argument("--height", type=int, default=900)
    parser.add_argument("--supersample", type=int, default=2)
    args = parser.parse_args(argv)

    hi_w = args.width * max(1, args.supersample)
    hi_h = args.height * max(1, args.supersample)
    hi_img = render_prism_scene(hi_w, hi_h)
    final_img = hi_img.resize((args.width, args.height), Image.Resampling.LANCZOS)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    final_img.save(args.out, format="JPEG", quality=88, subsampling=0, optimize=True)
    size_bytes = args.out.stat().st_size
    print(f"Rendered {args.out} ({args.width}x{args.height}, {size_bytes} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
