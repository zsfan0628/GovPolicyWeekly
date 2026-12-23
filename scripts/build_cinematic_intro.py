"""Bake the high-density stardust ribbon, organic dissolve, galaxy vortex, and glyph coalescence.
No runtime particle engine or video codec ships with the app."""
from __future__ import annotations

from math import atan2, ceil, cos, floor, hypot, pi, sin
from pathlib import Path
from random import Random
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PIL import Image, ImageChops, ImageFilter
from PySide6.QtCore import QLineF, QRectF, Qt
from PySide6.QtGui import (
    QColor, QFont, QGuiApplication, QImage, QLinearGradient, QPainter, QPen,
)

from gov_report.ui_fonts import configure_workspace_fonts

ASSETS = ROOT / "ui/preview/assets"
PHRASE = "Welcome to Policy Weekly"
TITLE = "政策周报"

# Logical stage dimensions shared with WelcomeSweep.qml
W, H = 544, 240
WORD_X, WORD_W = 44, 456
CN_W = 248

# Codex-inspired deep-space palette: electric cobalt, ice sapphire, pearl silver, warm champagne, white-gold
PALETTE = [
    (66, 124, 255),   # 0: deep electric cobalt
    (112, 166, 255),  # 1: bright sapphire blue
    (176, 208, 255),  # 2: ice blue-silver
    (226, 235, 252),  # 3: cool starlight silver
    (255, 202, 134),  # 4: warm amber-champagne
    (255, 228, 186),  # 5: soft champagne gold
    (255, 246, 234),  # 6: incandescent ivory-white
]


def ease(t: float) -> float:
    if t <= 0.0:
        return 0.0
    if t >= 1.0:
        return 1.0
    return t * t * (3.0 - 2.0 * t)


def smoother(t: float) -> float:
    if t <= 0.0:
        return 0.0
    if t >= 1.0:
        return 1.0
    return t * t * t * (t * (t * 6.0 - 15.0) + 10.0)


def lerp_rgb(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    t = max(0.0, min(1.0, t))
    return (
        round(a[0] + (b[0] - a[0]) * t),
        round(a[1] + (b[1] - a[1]) * t),
        round(a[2] + (b[2] - a[2]) * t),
    )


def qimage_to_pil(qimg: QImage) -> Image.Image:
    converted = qimg.convertToFormat(QImage.Format.Format_RGBA8888)
    ptr = converted.constBits()
    return Image.frombytes("RGBA", (converted.width(), converted.height()), bytes(ptr))


def render_qt_glyph_mask(family: str, text: str, weight: QFont.Weight, target_width: int) -> Image.Image:
    """Render exact Qt-shaped glyphs and resize tight ink bounds to target_width."""
    font = QFont(family)
    font.setPixelSize(260)
    font.setWeight(weight)
    font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    pad_w, pad_h = max(2400, len(text) * 320), 640
    canvas = QImage(pad_w, pad_h, QImage.Format.Format_RGBA8888)
    canvas.fill(Qt.GlobalColor.transparent)
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    painter.setFont(font)
    painter.setPen(QColor(255, 255, 255, 255))
    painter.drawText(QRectF(0, 0, pad_w, pad_h), Qt.AlignmentFlag.AlignCenter, text)
    painter.end()
    alpha = qimage_to_pil(canvas).getchannel("A")
    bbox = alpha.getbbox()
    assert bbox is not None, f"Empty glyph render for {text!r}"
    cropped = alpha.crop(bbox)
    target_height = max(1, round(target_width * cropped.height / cropped.width))
    return cropped.resize((target_width, target_height), Image.Resampling.LANCZOS)


def emissive_rgba(
    sharp_rgb: Image.Image,
    tight_radius: float = 2.0,
    tight_gain: float = 0.45,
    wide_radius: float = 5.5,
    wide_gain: float = 0.35,
) -> Image.Image:
    """Combine crisp sub-pixel starlight with soft filmic multi-scale bloom (preventing white blowout)."""
    # Apply gentle shoulder compression to sharp additive buffer so dense cores retain color tint
    base = sharp_rgb.point(lambda v: min(255, round(255.0 * (1.0 - (1.0 - min(255, v) / 255.0) ** 1.18))))
    light = base
    if tight_gain > 0.005 and tight_radius > 0.1:
        b1 = base.filter(ImageFilter.GaussianBlur(tight_radius))
        b1 = b1.point(lambda p: min(255, round(p * tight_gain)))
        light = ImageChops.add(light, b1)
    if wide_gain > 0.005 and wide_radius > 0.1:
        b2 = base.filter(ImageFilter.GaussianBlur(wide_radius))
        b2 = b2.point(lambda p: min(255, round(p * wide_gain)))
        light = ImageChops.add(light, b2)
    r, g, b = light.split()
    alpha = ImageChops.lighter(r, ImageChops.lighter(g, b)).point(
        lambda a: min(255, round(255.0 * ((a / 255.0) ** 0.86))) if a > 3 else 0
    )
    zero_mask = alpha.point(lambda a: 255 if a > 0 else 0)
    r = ImageChops.multiply(r, zero_mask)
    g = ImageChops.multiply(g, zero_mask)
    b = ImageChops.multiply(b, zero_mask)
    return Image.merge("RGBa", (r, g, b, alpha)).convert("RGBA")


def build_word_plate(mask: Image.Image) -> tuple[Image.Image, Image.Image]:
    """Sculpted Codex-style sapphire -> pearl-silver -> warm-champagne metallic word plate + hot rim."""
    w, h = mask.size
    qimg = QImage(w, h, QImage.Format.Format_RGBA8888)
    qimg.fill(Qt.GlobalColor.transparent)
    painter = QPainter(qimg)
    grad = QLinearGradient(0, 0, w, 0)
    grad.setColorAt(0.00, QColor(114, 156, 255))
    grad.setColorAt(0.28, QColor(166, 196, 255))
    grad.setColorAt(0.58, QColor(224, 232, 250))
    grad.setColorAt(0.84, QColor(246, 238, 228))
    grad.setColorAt(1.00, QColor(232, 226, 238))
    painter.fillRect(0, 0, w, h, grad)

    bevel = QLinearGradient(0, 0, 0, h)
    bevel.setColorAt(0.00, QColor(255, 255, 255, 95))
    bevel.setColorAt(0.38, QColor(255, 255, 255, 18))
    bevel.setColorAt(0.75, QColor(36, 52, 98, 42))
    bevel.setColorAt(1.00, QColor(24, 38, 84, 78))
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
    painter.fillRect(0, 0, w, h, bevel)
    painter.end()

    plate_rgb = qimage_to_pil(qimg).convert("RGB")
    plate = plate_rgb.copy()
    plate.putalpha(mask)

    hot_rgb = Image.new("RGB", (w, h), (248, 250, 255))
    hot = Image.blend(plate_rgb, hot_rgb, 0.74)
    hot.putalpha(mask)
    return plate, hot


def draw_additive_particles(
    width_px: int,
    height_px: int,
    buckets: dict[tuple[int, int, int, int], list[QLineF]],
) -> Image.Image:
    """Render batched antialiased sub-pixel glowing capsules with additive blending."""
    qimg = QImage(width_px, height_px, QImage.Format.Format_ARGB32_Premultiplied)
    qimg.fill(QColor(0, 0, 0, 255))
    painter = QPainter(qimg)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
    pen = QPen()
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    for (r, g, b, w_tenth), lines in buckets.items():
        if not lines:
            continue
        pen.setColor(QColor(r, g, b))
        pen.setWidthF(w_tenth * 0.1)
        painter.setPen(pen)
        painter.drawLines(lines)
    painter.end()
    return qimage_to_pil(qimg).convert("RGB")


def bake_deposition(en_mask_4x: Image.Image) -> Image.Image:
    """Bake cinema-word.png (progressive ink strips) and cinema-ribbon.png (gossamer dual stardust sweep)."""
    plate, hot_plate = build_word_plate(en_mask_4x)
    n, cols, top, h = 112, 8, 4, 180
    scale = 1.25
    tile_w, tile_h = round(W * scale), round(h * scale)
    origin = (30.0, 146.0 - top)
    resolution, strip, slots = 4, 24, 20
    baseline = H / 2.0 - top - plate.height / (2.0 * resolution)

    rng = Random(234)
    parcels = []
    for y in range(0, plate.height, 4):
        for x in range(0, plate.width, 4):
            rect = (x, y, min(x + 4, plate.width), min(y + 4, plate.height))
            patch = plate.crop(rect)
            box = patch.getchannel("A").getbbox()
            if box is None:
                continue
            tx = WORD_X + (x + (box[0] + box[2]) * 0.5) / resolution
            ty = baseline + (y + (box[1] + box[3]) * 0.5) / resolution
            u = max(0.0, min(1.0, (tx - WORD_X) / WORD_W))
            band = 0 if rng.random() < 0.54 else 1
            depth = rng.gauss(0.0, 0.58)
            birth = 0.05 + 0.45 * u * rng.uniform(0.14, 1.0) + rng.uniform(0.0, 0.06)
            arrival = 0.22 + 0.64 * u + rng.uniform(0.0, 0.095)
            high = ((0.07 + 0.93 * u) ** 0.62) * (54.0 + 78.0 * band + 24.0 * depth)
            if band == 0:
                c_idx = 0 if rng.random() < 0.54 else (1 if rng.random() < 0.72 else 2)
            else:
                c_idx = 4 if rng.random() < 0.56 else (5 if rng.random() < 0.76 else 6)
            # Fine micro-stardust radii so overlapping sheets look like gossamer silk, not solid white paint
            rad = 0.20 + 0.36 * (rng.random() ** 1.6)
            parcels.append((birth, arrival, tx, ty, high, depth, rad, PALETTE[c_idx], rng.uniform(0.35, 1.0), rect))

    ambient = []
    for i in range(3200):
        u = rng.random() ** 0.88
        band = i % 2
        depth = rng.gauss(0.0, 0.92)
        tx = WORD_X + WORD_W * u + rng.uniform(-10.0, 28.0)
        ty = (H / 2.0 - top) + rng.gauss(0.0, 18.0)
        birth = 0.04 + 0.45 * u * rng.uniform(0.15, 1.0)
        arrival = 0.23 + 0.65 * u + rng.uniform(0.02, 0.12)
        high = ((0.08 + 0.92 * u) ** 0.62) * (50.0 + 84.0 * band + 26.0 * depth)
        c_idx = (0 if rng.random() < 0.65 else 1) if band == 0 else (4 if rng.random() < 0.62 else 5)
        ambient.append((birth, arrival, tx, ty, high, depth, rng.uniform(0.18, 0.42), PALETTE[c_idx], rng.uniform(0.25, 0.75)))

    strip_px = strip * resolution
    num_strips = WORD_W // strip
    ink_sheet = Image.new("RGBA", (plate.width, slots * plate.height))
    for i in range(num_strips):
        first = floor((n - 1) * (0.22 + 0.64 * i / num_strips)) - 1
        landings: dict[int, list[tuple[int, int, int, int]]] = {}
        for _, arrival, *_, box in parcels:
            if box[0] // strip_px != i:
                continue
            f = max(0, min(slots - 1, ceil((n - 1) * arrival) - first))
            landings.setdefault(f, []).append(box)
        settled = Image.new("RGBA", (strip_px, plate.height))
        for slot in range(slots):
            frame_strip = settled.copy()
            for age in range(3, 0, -1):
                prev_boxes = landings.get(slot - age, [])
                if prev_boxes:
                    blend_t = age / 4.0
                    for box in prev_boxes:
                        p_cool = Image.blend(hot_plate.crop(box), plate.crop(box), blend_t)
                        frame_strip.paste(p_cool, (box[0] - i * strip_px, box[1]))
            for box in landings.get(slot, []):
                settled.paste(plate.crop(box), (box[0] - i * strip_px, box[1]))
                frame_strip.paste(
                    hot_plate.crop(box) if slot < slots - 1 else plate.crop(box),
                    (box[0] - i * strip_px, box[1]),
                )
            if slot == slots - 1:
                frame_strip = plate.crop((i * strip_px, 0, (i + 1) * strip_px, plate.height))
            ink_sheet.paste(frame_strip, (i * strip_px, slot * plate.height))
    ink_sheet.save(ASSETS / "cinema-word.png", optimize=True)

    sheet = Image.new("RGBA", (tile_w * cols, tile_h * (n // cols)))
    all_flyers = [(b, a, x, y, hi, d, r, c, e, True) for b, a, x, y, hi, d, r, c, e, _ in parcels]
    all_flyers.extend((b, a, x, y, hi, d, r, c, e, False) for b, a, x, y, hi, d, r, c, e in ambient)

    for f in range(n):
        p = f / (n - 1)
        buckets: dict[tuple[int, int, int, int], list[QLineF]] = {}
        for birth, arrival, x, y, high, depth, r, c, energy, is_ink in all_flyers:
            fade_tail = 0.042 if is_ink else 0.065
            if p < birth or p > arrival + fade_tail:
                continue
            span = max(0.03, arrival - birth)
            q = min(1.0, (p - birth) / span)

            def pos(v: float) -> tuple[float, float]:
                a = 1.0 - (1.0 - v) ** 1.54
                lift = 4.0 * v * (1.0 - v) * (1.0 - 0.24 * v)
                px = origin[0] + (x - origin[0]) * a + 7.5 * depth * lift
                py = origin[1] + (y - origin[1]) * a - high * lift * (0.78 + 0.22 * cos(2.0 * pi * v + depth))
                return px, py

            xx, yy = pos(q)
            # Subtle velocity micro-trail that shrinks cleanly to zero at landing (no long streak bug!)
            trail_dq = (0.0055 / span) * (1.0 - ease((q - 0.82) / 0.18)) * (1.0 if p <= arrival else 0.0)
            if trail_dq > 1e-4:
                tx, ty = pos(max(0.0, q - trail_dq))
            else:
                tx, ty = xx - 0.001, yy
            if abs(xx - tx) < 1e-4 and abs(yy - ty) < 1e-4:
                tx = xx - 0.001

            appear = ease((p - birth) / 0.028)
            vanish = 1.0 - ease((p - arrival) / fade_tail)
            # Delicate additive energy per grain so 9,000 overlapping grains keep rich cobalt & gold gradients
            heat = appear * vanish * energy * (0.14 + 0.12 * min(1.0, abs(depth) + 0.15) + (0.08 if r > 0.42 else 0.0))
            if not is_ink:
                heat *= 0.62
            if heat < 0.012:
                continue
            flash = ease((q - 0.86) / 0.14) * 0.65 if is_ink else 0.0
            cr = min(255, round(((c[0] + (248 - c[0]) * flash) * heat) / 6) * 6)
            cg = min(255, round(((c[1] + (250 - c[1]) * flash) * heat) / 6) * 6)
            cb = min(255, round(((c[2] + (255 - c[2]) * flash) * heat) / 6) * 6)
            if cr == 0 and cg == 0 and cb == 0:
                continue
            w_tenth = max(3, round(r * 2.0 * scale * 10))
            buckets.setdefault((cr, cg, cb, w_tenth), []).append(
                QLineF(tx * scale, ty * scale, xx * scale, yy * scale)
            )

        power = ease((p + 0.018) / 0.055) * (1.0 - ease((p - 0.46) / 0.16))
        if power > 0.01:
            ox, oy = origin[0] * scale, origin[1] * scale
            for radius, gain, col in (
                (4.6, 0.14, (96, 148, 255)),
                (2.6, 0.34, (168, 204, 255)),
                (1.4, 0.78, (232, 242, 255)),
                (0.75, 0.95, (255, 252, 245)),
            ):
                rr = max(3, round(radius * (0.55 + 0.45 * power) * 2.0 * scale * 10))
                cc = tuple(min(255, round(k * gain * power)) for k in col)
                buckets.setdefault((*cc, rr), []).append(QLineF(ox - 0.001, oy, ox, oy))

        sharp = draw_additive_particles(tile_w, tile_h, buckets)
        frame = emissive_rgba(sharp, tight_radius=1.9, tight_gain=0.46, wide_radius=5.8, wide_gain=0.36)
        sheet.paste(frame, ((f % cols) * tile_w, (f // cols) * tile_h))

    sheet.save(ASSETS / "cinema-ribbon.png", optimize=True)
    print(f"Ribbon baked: {len(parcels)} glyph patches + {len(ambient)} veil motes across {n} frames")
    return plate


def sample_glyph_stardust(
    mask: Image.Image, logical_w: float, center_x: float, center_y: float, count: int, seed: int
) -> tuple[list[tuple[float, float, float, float]], Image.Image]:
    """Sample high-density sub-pixel targets inside glyph strokes, weighting edges so strokes stay razor-sharp."""
    sub = 4
    w4 = round(logical_w * sub)
    h4 = max(1, round(w4 * mask.height / mask.width))
    m4 = mask.resize((w4, h4), Image.Resampling.LANCZOS)
    edges = ImageChops.difference(
        m4.filter(ImageFilter.MaxFilter(3)),
        m4.filter(ImageFilter.MinFilter(3)),
    )
    m_bytes = m4.tobytes()
    e_bytes = edges.tobytes()

    ox = center_x - logical_w * 0.5
    oy = center_y - (h4 / sub) * 0.5
    rng = Random(seed)

    border_pts: list[tuple[float, float, float, float]] = []
    inner_pts: list[tuple[float, float, float, float]] = []
    for py in range(h4):
        row_off = py * w4
        for px in range(w4):
            a = m_bytes[row_off + px]
            if a < 118:
                continue
            e = e_bytes[row_off + px]
            lx = ox + (px + rng.uniform(0.15, 0.85)) / sub
            ly = oy + (py + rng.uniform(0.15, 0.85)) / sub
            ux = px / max(1, w4 - 1)
            uy = py / max(1, h4 - 1)
            if e > 68 and a >= 148:
                border_pts.append((lx, ly, ux, uy))
            elif a >= 165:
                inner_pts.append((lx, ly, ux, uy))

    n_border = min(len(border_pts), round(count * 0.45))
    n_inner = count - n_border
    chosen = rng.sample(border_pts, n_border)
    if len(inner_pts) >= n_inner:
        chosen.extend(rng.sample(inner_pts, n_inner))
    else:
        chosen.extend(rng.choices(inner_pts or border_pts, k=n_inner))
    return chosen, m4


def sublimation_front_u(p: float) -> float:
    """Shared right-to-left wavefront in [0, 1] word space so static erosion and particle birth lock 1:1."""
    return 1.03 - (p / 0.225) * 1.09


def build_eroding_word_tile(
    plate_tile: Image.Image, tile_w: int, tile_h: int, word_x_px: int, word_y_px: int, p: float
) -> Image.Image:
    """Render the remaining intact left portion of 'Welcome to Policy Weekly' with an incandescent wavy rim."""
    canvas = Image.new("RGBA", (tile_w, tile_h), (0, 0, 0, 0))
    front_base = sublimation_front_u(p)
    if front_base <= -0.06:
        return canvas
    pw, ph = plate_tile.size
    if p <= 0.0:
        canvas.paste(plate_tile, (word_x_px, word_y_px), plate_tile)
        return canvas

    src_rgba = plate_tile.copy()
    px_data = src_rgba.load()
    for y in range(ph):
        wave = 0.018 * sin(y * 0.24 + p * 95.0) + 0.010 * cos(y * 0.11 - p * 55.0)
        front = front_base + wave
        for x in range(pw):
            r, g, b, a = px_data[x, y]
            if a == 0:
                continue
            u = x / max(1, pw - 1)
            dist = u - front
            if dist > 0.022:
                px_data[x, y] = (0, 0, 0, 0)
            elif dist > -0.046:
                rim = (dist + 0.046) / 0.068
                fade = 1.0 - smoother(max(0.0, (rim - 0.34) / 0.66))
                glow = sin(min(1.0, rim * 1.2) * pi * 0.5)
                nr = min(255, round(r + (255 - r) * glow * 0.86))
                ng = min(255, round(g + (240 - g) * glow * 0.80))
                nb = min(255, round(b + (204 - b) * glow * 0.62))
                px_data[x, y] = (nr, ng, nb, round(a * fade))
    canvas.paste(src_rgba, (word_x_px, word_y_px), src_rgba)
    return canvas


def build_cn_coalesce_plates(cn_mask_tile: Image.Image) -> tuple[Image.Image, Image.Image]:
    """Build (1) Codex-style sculpted cobalt/champagne glowing glyph plate and (2) #f6eff4 final handoff plate."""
    w, h = cn_mask_tile.size
    qimg = QImage(w, h, QImage.Format.Format_RGBA8888)
    qimg.fill(Qt.GlobalColor.transparent)
    painter = QPainter(qimg)
    diag = QLinearGradient(0, h, w, 0)
    diag.setColorAt(0.00, QColor(112, 158, 255))
    diag.setColorAt(0.34, QColor(186, 210, 255))
    diag.setColorAt(0.62, QColor(242, 240, 248))
    diag.setColorAt(1.00, QColor(255, 232, 206))
    painter.fillRect(0, 0, w, h, diag)
    painter.end()

    sculpt_plate = qimage_to_pil(qimg).convert("RGB")
    sculpt_plate.putalpha(cn_mask_tile)

    final_plate = Image.new("RGBA", (w, h), (246, 239, 244, 255))
    final_plate.putalpha(cn_mask_tile)
    return sculpt_plate, final_plate


def bake_spiral_and_coalescence(en_mask_4x: Image.Image, en_plate_4x: Image.Image, cn_mask_hi: Image.Image) -> None:
    """Bake 112-frame cinema-spiral.png:
    0.00..0.23: Organic right-to-left incandescent dissolve of 'Welcome to Policy Weekly'
    0.10..0.54: Multi-lane 3D sapphire & champagne barred spiral galaxy (airy starry filaments, zero white blowout)
    0.42..0.74: Tangential streamline convergence into sharp strokes of '政策周报'
    0.72..0.85: 15,600 crisp shimmering stardust micro-grains holding '政策周报'
    0.83..1.00: Coalescence into sculpted metallic strokes -> seamless #f6eff4 handoff
    """
    n, cols = 112, 8
    scale = 1.375  # 748 x 330 tiles -> 5984 x 4620 atlas (< 8192 GPU limit)
    tile_w, tile_h = round(W * scale), round(H * scale)
    cx, cy = W * 0.5, H * 0.5

    en_w_px = round(WORD_W * scale)
    en_h_px = max(1, round(en_w_px * en_plate_4x.height / en_plate_4x.width))
    en_plate_tile = en_plate_4x.resize((en_w_px, en_h_px), Image.Resampling.LANCZOS)
    en_x_px = round(WORD_X * scale)
    en_y_px = round(cy * scale - en_h_px * 0.5)

    cn_w_px = round(CN_W * scale)
    cn_h_px = max(1, round(cn_w_px * cn_mask_hi.height / cn_mask_hi.width))
    cn_mask_tile = cn_mask_hi.resize((cn_w_px, cn_h_px), Image.Resampling.LANCZOS)
    cn_x_px = round(tile_w * 0.5 - cn_w_px * 0.5)
    cn_y_px = round(tile_h * 0.5 - cn_h_px * 0.5)
    sculpt_cn, final_cn = build_cn_coalesce_plates(cn_mask_tile)

    num_grains = 15600
    rng = Random(519)
    src_pts, _ = sample_glyph_stardust(en_mask_4x, WORD_W, cx, cy, num_grains, seed=101)
    dst_pts, _ = sample_glyph_stardust(cn_mask_hi, CN_W, cx, cy, num_grains, seed=202)

    tilt = -0.18
    cos_tilt, sin_tilt = cos(tilt), sin(tilt)

    def galaxy_xy(r_norm: float, theta: float, z_off: float) -> tuple[float, float]:
        gx = 216.0 * r_norm * cos(theta)
        gy = 92.0 * r_norm * sin(theta) + z_off * 9.5 * r_norm
        rx = gx * cos_tilt - gy * sin_tilt
        ry = gx * sin_tilt + gy * cos_tilt
        return cx + rx, cy + ry

    src_sorted = sorted(src_pts, key=lambda pt: -pt[0] + rng.uniform(-6.0, 6.0))

    # Multi-filament barred spiral (2 main arms + 2 delicate sub-arms, wide airy stardust dispersion like Codex t=6.25s)
    raw_vortex = []
    for i in range(num_grains):
        sx, sy, _, _ = src_sorted[i]
        arm = i % 2
        sub_arm = 1 if (i % 5 == 0) else 0
        r_norm = 0.08 + 0.94 * (rng.random() ** 0.66)
        arm_base = arm * pi + sub_arm * (0.46 * pi)
        spread = rng.gauss(0.0, 0.34 + 0.22 * (1.0 - r_norm))
        theta0 = arm_base - 4.45 * (r_norm ** 0.78) + spread
        z_off = rng.gauss(0.0, 1.0)
        theta_mid = theta0 + (3.15 + 0.52 / (0.32 + r_norm)) * 0.56
        mx, my = galaxy_xy(r_norm, theta_mid, z_off)
        ang_mid = atan2((my - cy) * 2.15, mx - cx)
        raw_vortex.append((ang_mid, r_norm, sx, sy, arm, theta0, z_off))

    raw_vortex.sort(key=lambda item: (item[0] + rng.uniform(-0.14, 0.14), item[1]))
    dst_sorted = sorted(
        dst_pts,
        key=lambda pt: (
            atan2((pt[1] - cy) * 2.15, pt[0] - cx) + rng.uniform(-0.10, 0.10),
            hypot(pt[0] - cx, (pt[1] - cy) * 2.15),
        ),
    )

    grains = []
    for i in range(num_grains):
        _, r_norm, sx, sy, arm, theta0, z_off = raw_vortex[i]
        ux, uy, local_u, local_v = dst_sorted[i]
        u_en = max(0.0, min(1.0, (sx - WORD_X) / WORD_W))
        release = max(0.0, 0.225 * (1.03 - u_en) / 1.09 + rng.uniform(-0.008, 0.008))
        char_wave = 0.55 * local_u + 0.45 * (1.0 - min(1.0, r_norm))
        land_start = 0.41 + 0.11 * char_wave + rng.uniform(-0.025, 0.030)
        land_dur = 0.255 + rng.uniform(-0.025, 0.030)

        diag_t = 0.58 * local_u + 0.42 * (1.0 - local_v) + rng.uniform(-0.12, 0.12)
        if arm == 0:
            gal_col = PALETTE[0 if rng.random() < 0.52 else (1 if rng.random() < 0.74 else 2)]
        else:
            gal_col = PALETTE[4 if rng.random() < 0.54 else (5 if rng.random() < 0.76 else 6)]

        if diag_t < 0.34:
            stroke_col = PALETTE[1 if rng.random() < 0.58 else 2]
        elif diag_t < 0.68:
            stroke_col = PALETTE[3 if rng.random() < 0.68 else 2]
        else:
            stroke_col = PALETTE[5 if rng.random() < 0.54 else 6]

        twinkle_phase = rng.uniform(0.0, 2.0 * pi)
        # Fine pinpoint stars during galaxy flight (no thick sausages!) and razor-sharp micro-grains on strokes
        rad_flight = 0.22 + 0.44 * (rng.random() ** 1.7)
        rad_landed = rng.uniform(0.27, 0.48)
        curl_sign = (1.0 if arm == 0 else -1.0) * rng.uniform(10.0, 26.0)
        # Sparse bright hero stars (~10%) give Codex's starry sparkle against translucent nebula mist
        energy = rng.uniform(0.75, 1.15) if rng.random() < 0.12 else rng.uniform(0.24, 0.62)
        grains.append((
            sx, sy, ux, uy, r_norm, theta0, z_off, release,
            land_start, land_dur, gal_col, stroke_col,
            twinkle_phase, rad_flight, rad_landed, curl_sign, energy,
        ))

    halo = []
    for i in range(2600):
        sx, sy, _, _ = rng.choice(src_pts)
        u_en = max(0.0, min(1.0, (sx - WORD_X) / WORD_W))
        release = max(0.0, 0.21 * (1.0 - u_en) + rng.uniform(0.0, 0.03))
        arm = i % 2
        r_norm = 0.30 + 0.88 * (rng.random() ** 0.58)
        theta0 = arm * pi - 4.1 * (r_norm ** 0.78) + rng.gauss(0.0, 0.52)
        z_off = rng.gauss(0.0, 1.3)
        col = PALETTE[0 if arm == 0 else 4] if rng.random() < 0.74 else PALETTE[2]
        halo.append((sx, sy, r_norm, theta0, z_off, release, col, rng.uniform(0.20, 0.46), rng.uniform(0.18, 0.52)))

    sheet = Image.new("RGBA", (tile_w * cols, tile_h * (n // cols)))

    for f in range(n):
        p = f / (n - 1)
        buckets: dict[tuple[int, int, int, int], list[QLineF]] = {}

        condensed = ease((p - 0.56) / 0.20)
        coalesce = smoother((p - 0.83) / 0.13)
        grain_fade = 1.0 - smoother((p - 0.89) / 0.09)

        if grain_fade > 0.005:
            for (
                sx, sy, ux, uy, r_norm, theta0, z_off, release,
                land_start, land_dur, gal_col, stroke_col,
                tw_phase, rad_fl, rad_ld, curl, energy,
            ) in grains:
                if p < release - 0.006:
                    continue

                def particle_pos(tp: float) -> tuple[float, float, float]:
                    lift = smoother((tp - release) / 0.24)
                    raw_land = max(0.0, min(1.0, (tp - land_start) / land_dur))
                    land = 1.0 - ((1.0 - raw_land) ** 2.6) * (1.0 - smoother(raw_land))
                    omega = 3.15 + 0.52 / (0.32 + r_norm)
                    theta = theta0 + omega * tp
                    r_cur = r_norm * (1.0 - 0.26 * ease((tp - 0.38) / 0.30))
                    gx, gy = galaxy_xy(r_cur, theta, z_off)
                    vx = sx + (gx - sx) * lift
                    vy = sy + (gy - sy) * lift
                    arc = sin(land * pi) * (1.0 - land) * curl
                    dx, dy = ux - vx, uy - vy
                    inv_d = 1.0 / max(12.0, hypot(dx, dy))
                    px = vx + dx * land - dy * inv_d * arc
                    py = vy + dy * land + dx * inv_d * arc
                    return px, py, land

                xx, yy, land = particle_pos(p)
                air = (1.0 - land) * ease((p - release) / 0.08)
                if air > 0.03:
                    tx, ty, _ = particle_pos(max(release, p - 0.0065 * (0.30 + 0.70 * air)))
                else:
                    tx, ty = xx - 0.001, yy
                if abs(xx - tx) < 1e-4 and abs(yy - ty) < 1e-4:
                    tx = xx - 0.001

                shimmer = 1.0 + 0.24 * land * sin(tw_phase + p * 26.0)
                appear = ease((p - release + 0.006) / 0.026)
                ignite = (1.0 - ease((p - release) / 0.045)) * 0.35
                col = lerp_rgb(gal_col, stroke_col, ease((land - 0.22) / 0.65))
                if ignite > 0.02:
                    col = lerp_rgb(col, (255, 242, 214), ignite)

                # Airy translucent brightness in galaxy (0.32) -> vibrant crisp luminance on landed strokes (0.64)!
                mode_gain = 0.31 + 0.34 * (land ** 1.35)
                landed_energy = energy + (0.76 - energy) * 0.58 * land
                alpha_gain = appear * grain_fade * landed_energy * shimmer * mode_gain
                if alpha_gain < 0.014:
                    continue
                cr = min(255, round((col[0] * alpha_gain) / 6) * 6)
                cg = min(255, round((col[1] * alpha_gain) / 6) * 6)
                cb = min(255, round((col[2] * alpha_gain) / 6) * 6)
                if cr == 0 and cg == 0 and cb == 0:
                    continue
                rad = rad_fl + (rad_ld - rad_fl) * (land ** 0.85)
                w_tenth = max(3, round(rad * 2.0 * scale * 10))
                buckets.setdefault((cr, cg, cb, w_tenth), []).append(
                    QLineF(tx * scale, ty * scale, xx * scale, yy * scale)
                )

        halo_fade = 1.0 - smoother((p - 0.48) / 0.22)
        if halo_fade > 0.01:
            for sx, sy, r_norm, theta0, z_off, release, col, rad, energy in halo:
                if p < release:
                    continue
                lift = smoother((p - release) / 0.25)
                omega = 2.85 + 0.42 / (0.35 + r_norm)
                gx, gy = galaxy_xy(r_norm * (0.85 + 0.22 * p), theta0 + omega * p, z_off)
                xx = sx + (gx - sx) * lift
                yy = sy + (gy - sy) * lift
                p_prev = max(0.0, p - 0.006)
                gx0, gy0 = galaxy_xy(r_norm * (0.85 + 0.22 * p_prev), theta0 + omega * p_prev, z_off)
                tx = sx + (gx0 - sx) * lift
                ty = sy + (gy0 - sy) * lift
                if abs(xx - tx) < 1e-4 and abs(yy - ty) < 1e-4:
                    tx = xx - 0.001
                gain = ease((p - release) / 0.04) * halo_fade * energy * 0.34
                if gain < 0.014:
                    continue
                cr = min(255, round((col[0] * gain) / 6) * 6)
                cg = min(255, round((col[1] * gain) / 6) * 6)
                cb = min(255, round((col[2] * gain) / 6) * 6)
                w_tenth = max(3, round(rad * 2.0 * scale * 10))
                buckets.setdefault((cr, cg, cb, w_tenth), []).append(
                    QLineF(tx * scale, ty * scale, xx * scale, yy * scale)
                )

        sharp_rgb = draw_additive_particles(tile_w, tile_h, buckets)

        # Controlled nebula glow in galaxy -> razor-sharp pinpoint stardust on 政策周报
        tight_r = 2.0 - 0.75 * condensed
        tight_g = 0.42 - 0.20 * condensed
        wide_r = 6.2 - 3.0 * condensed
        wide_g = (0.34 - 0.26 * condensed) * (1.0 - coalesce * 0.85)
        frame = emissive_rgba(
            sharp_rgb,
            tight_radius=tight_r,
            tight_gain=tight_g * (1.0 - 0.45 * coalesce),
            wide_radius=wide_r,
            wide_gain=wide_g,
        )

        if p < 0.245:
            erode_tile = build_eroding_word_tile(en_plate_tile, tile_w, tile_h, en_x_px, en_y_px, p)
            frame = Image.alpha_composite(erode_tile, frame)

        if coalesce > 0.004:
            settle = smoother((p - 0.915) / 0.082)
            solid_cn = Image.blend(sculpt_cn, final_cn, settle)
            rim_glow_amt = sin(min(1.0, (p - 0.81) / 0.19) * pi) * 0.40
            cn_layer = Image.new("RGBA", (tile_w, tile_h), (0, 0, 0, 0))
            if rim_glow_amt > 0.01:
                glow_src = sculpt_cn.filter(ImageFilter.GaussianBlur(3.4))
                r_c, g_c, b_c, a_c = glow_src.split()
                a_c = a_c.point(lambda a: round(a * rim_glow_amt))
                cn_layer.paste(Image.merge("RGBA", (r_c, g_c, b_c, a_c)), (cn_x_px, cn_y_px))
            r_s, g_s, b_s, a_s = solid_cn.split()
            a_s = a_s.point(lambda a: round(a * coalesce))
            tmp_solid = Image.new("RGBA", (tile_w, tile_h), (0, 0, 0, 0))
            tmp_solid.paste(Image.merge("RGBA", (r_s, g_s, b_s, a_s)), (cn_x_px, cn_y_px))
            cn_layer = Image.alpha_composite(cn_layer, tmp_solid)
            frame = Image.alpha_composite(cn_layer, frame) if settle < 0.72 else Image.alpha_composite(frame, cn_layer)

        sheet.paste(frame, ((f % cols) * tile_w, (f // cols) * tile_h))

    sheet.save(ASSETS / "cinema-spiral.png", optimize=True)
    print(f"Spiral & coalescence baked: {num_grains} glyph stardust + {len(halo)} halo motes across {n} frames")


def main() -> None:
    app = QGuiApplication.instance() or QGuiApplication([])
    families = configure_workspace_fonts(app, ROOT / "assets/fonts")
    en_mask = render_qt_glyph_mask(families["sans"], PHRASE, QFont.Weight.Medium, WORD_W * 4)
    cn_mask = render_qt_glyph_mask(families["serif"], TITLE, QFont.Weight.DemiBold, CN_W * 4)
    en_plate = bake_deposition(en_mask)
    bake_spiral_and_coalescence(en_mask, en_plate, cn_mask)


if __name__ == "__main__":
    main()
