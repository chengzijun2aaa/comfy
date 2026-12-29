from __future__ import annotations

import io
import math
import random
from pathlib import Path
from typing import Tuple

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

from .models import FinishingProfile

CJK_FONT_CANDIDATES = [
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\msyhbd.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\simsun.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/System/Library/Fonts/PingFang.ttc",
]


def _load_font(size: int) -> ImageFont.ImageFont:
    for candidate in CJK_FONT_CANDIDATES:
        path = Path(candidate)
        if path.is_file():
            try:
                return ImageFont.truetype(str(path), size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _apply_warmth(img: Image.Image, warmth: float) -> Image.Image:
    if abs(warmth) < 1e-4:
        return img
    r, g, b = img.split()
    r_lut = [min(255, max(0, int(i * (1.0 + warmth * 0.65)))) for i in range(256)]
    g_lut = [min(255, max(0, int(i * (1.0 + warmth * 0.10)))) for i in range(256)]
    b_lut = [min(255, max(0, int(i * (1.0 - warmth * 0.65)))) for i in range(256)]
    return Image.merge("RGB", (r.point(r_lut), g.point(g_lut), b.point(b_lut)))


def _apply_film_curve(img: Image.Image, strength: float = 0.25) -> Image.Image:
    """Gentle photographic S-curve lifting deep blacks slightly and rolling off highlights."""
    if strength <= 0:
        return img
    lut = []
    for i in range(256):
        x = i / 255.0
        # Soft S-curve + tiny matte lift
        s = x - strength * 0.08 * math.sin(2.0 * math.pi * x)
        s = 0.015 * strength + s * (1.0 - 0.02 * strength)
        lut.append(min(255, max(0, int(round(s * 255)))))
    return img.point(lut * 3)


def _apply_grain(img: Image.Image, amount: float, seed: int) -> Image.Image:
    """Lightweight CPU monochrome film grain (natural ISO texture, avoids plastic sheen)."""
    if amount <= 0:
        return img
    w, h = img.size
    # Generate noise on half-resolution tile for speed & organic optical softness
    nw = max(64, w // 2)
    nh = max(64, h // 2)
    rng = random.Random(seed)
    sigma = max(1, int(amount * 255 * 0.9))
    buf = bytearray(nw * nh)
    for idx in range(nw * nh):
        val = int(128 + rng.gauss(0, sigma))
        if val < 0:
            val = 0
        elif val > 255:
            val = 255
        buf[idx] = val
    noise_l = Image.frombytes("L", (nw, nh), bytes(buf)).resize((w, h), Image.Resampling.BILINEAR)
    noise_rgb = Image.merge("RGB", (noise_l, noise_l, noise_l))
    alpha = min(0.22, amount * 2.2)
    return Image.blend(img, noise_rgb, alpha * 0.45)


def _apply_vignette(img: Image.Image, amount: float) -> Image.Image:
    if amount <= 0:
        return img
    w, h = img.size
    # Compute smooth radial falloff on small grid and upscale
    gw, gh = 96, 96
    cx, cy = gw / 2.0, gh / 2.0
    max_r = math.sqrt(cx * cx + cy * cy)
    vals = bytearray(gw * gh)
    for y in range(gh):
        dy = y - cy
        for x in range(gw):
            dx = x - cx
            dist = math.sqrt(dx * dx + dy * dy) / max_r
            falloff = max(0.0, (dist - 0.35) / 0.65)
            shade = int(255 * (1.0 - amount * (falloff * falloff)))
            vals[y * gw + x] = min(255, max(0, shade))
    mask = Image.frombytes("L", (gw, gh), bytes(vals)).resize((w, h), Image.Resampling.BICUBIC)
    dark = Image.new("RGB", (w, h), (0, 0, 0))
    return Image.composite(img, dark, mask)


def apply_finishing_pass(
    raw_bytes: bytes,
    profile: FinishingProfile,
    output_path: Path,
    seed: int = 42,
) -> Tuple[int, int]:
    """Apply photographic optical finishing pass (去塑料感收尾)."""
    with Image.open(io.BytesIO(raw_bytes)) as src:
        img = ImageOps.exif_transpose(src).convert("RGB")

        if profile.preset != "none":
            if profile.preset == "warm_film":
                img = _apply_film_curve(img, 0.35)
            elif profile.preset == "soft_korean":
                img = _apply_film_curve(img, 0.22)
                img = ImageEnhance.Brightness(img).enhance(1.03)
            elif profile.preset == "food_amber":
                img = _apply_film_curve(img, 0.18)
            elif profile.preset == "cool_editorial":
                img = _apply_film_curve(img, 0.28)
            elif profile.preset == "crisp_interior":
                img = ImageEnhance.Brightness(img).enhance(1.02)

            if abs(profile.contrast - 1.0) > 1e-3:
                img = ImageEnhance.Contrast(img).enhance(profile.contrast)
            if abs(profile.saturation - 1.0) > 1e-3:
                img = ImageEnhance.Color(img).enhance(profile.saturation)
            if abs(profile.warmth) > 1e-3:
                img = _apply_warmth(img, profile.warmth)
            if profile.sharpen > 0:
                img = img.filter(
                    ImageFilter.UnsharpMask(
                        radius=1.2,
                        percent=int(profile.sharpen * 80),
                        threshold=3,
                    )
                )
            if profile.grain > 0:
                img = _apply_grain(img, profile.grain, seed)
            if profile.vignette > 0:
                img = _apply_vignette(img, profile.vignette)

        output_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(output_path, format="PNG", optimize=True)
        return img.size


def create_watermarked_preview(
    clean_path: Path,
    preview_path: Path,
    watermark_text: str,
    max_edge: int = 1280,
) -> None:
    """Create downscaled watermarked preview for safe two-stage customer approval."""
    with Image.open(clean_path) as src:
        img = ImageOps.exif_transpose(src).convert("RGBA")
        if max(img.size) > max_edge:
            img.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)

        w, h = img.size
        overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        font_size = max(18, min(42, int(w * 0.032)))
        font = _load_font(font_size)
        text = watermark_text.strip() or "样片预览"

        # Draw diagonal repeating semi-transparent watermark pattern
        tile_w = max(280, int(len(text) * font_size * 0.95) + 140)
        tile_h = max(170, int(font_size * 4.2))
        stamp = Image.new("RGBA", (w * 2, h * 2), (0, 0, 0, 0))
        sdraw = ImageDraw.Draw(stamp)
        for y in range(0, h * 2, tile_h):
            offset = (tile_w // 2) if ((y // tile_h) % 2 == 1) else 0
            for x in range(-tile_w, w * 2, tile_w):
                sdraw.text((x + offset, y), text, font=font, fill=(255, 255, 255, 72))
        rotated = stamp.rotate(24, resample=Image.Resampling.BICUBIC)
        crop_x = (rotated.width - w) // 2
        crop_y = (rotated.height - h) // 2
        overlay.alpha_composite(rotated.crop((crop_x, crop_y, crop_x + w, crop_y + h)))

        # Bottom subtle pill tag
        bar_h = max(28, int(font_size * 1.45))
        draw.rectangle([(0, h - bar_h), (w, h)], fill=(12, 13, 16, 150))
        small_font = _load_font(max(13, int(font_size * 0.56)))
        draw.text((16, h - bar_h + max(4, (bar_h - int(font_size * 0.7)) // 2)), text, font=small_font, fill=(235, 238, 245, 235))

        merged = Image.alpha_composite(img, overlay).convert("RGB")
        preview_path.parent.mkdir(parents=True, exist_ok=True)
        merged.save(preview_path, format="JPEG", quality=86, optimize=True)


def create_compare_sheet(
    original_path: Path,
    clean_path: Path,
    compare_path: Path,
    label_right: str = "成片",
    max_height: int = 900,
) -> None:
    """Create side-by-side Before/After comparison image for fast QA and social showcase."""
    with Image.open(original_path) as o_src, Image.open(clean_path) as r_src:
        left = ImageOps.exif_transpose(o_src).convert("RGB")
        right = ImageOps.exif_transpose(r_src).convert("RGB")

        target_h = min(max_height, max(left.height, right.height))

        def _fit_h(im: Image.Image) -> Image.Image:
            if im.height == target_h:
                return im
            new_w = max(1, int(im.width * (target_h / im.height)))
            return im.resize((new_w, target_h), Image.Resampling.LANCZOS)

        left = _fit_h(left)
        right = _fit_h(right)
        gap = 12
        header_h = 40
        canvas = Image.new("RGB", (left.width + gap + right.width, target_h + header_h), (18, 19, 23))
        canvas.paste(left, (0, header_h))
        canvas.paste(right, (left.width + gap, header_h))

        draw = ImageDraw.Draw(canvas)
        font = _load_font(17)
        draw.text((14, 10), "原图 BEFORE", font=font, fill=(180, 186, 198))
        draw.text((left.width + gap + 14, 10), f"{label_right} AFTER", font=font, fill=(120, 224, 178))

        compare_path.parent.mkdir(parents=True, exist_ok=True)
        canvas.save(compare_path, format="JPEG", quality=88, optimize=True)


def create_xhs_cover(
    original_path: Path,
    clean_path: Path,
    cover_path: Path,
    headline: str,
    code_label: str = "",
) -> None:
    """Create a 3:4 (1080x1440) Xiaohongshu high-contrast Before/After viral cover card."""
    W, H = 1080, 1440
    canvas = Image.new("RGB", (W, H), (14, 15, 19))
    draw = ImageDraw.Draw(canvas)

    header_h = 210
    footer_h = 110
    img_h = H - header_h - footer_h
    half_w = (W - 60) // 2  # 24px side margin, 12px center gap

    def _fit_crop(path: Path, tw: int, th: int) -> Image.Image:
        with Image.open(path) as src:
            im = ImageOps.exif_transpose(src).convert("RGB")
            return ImageOps.fit(im, (tw, th), method=Image.Resampling.LANCZOS)

    left = _fit_crop(original_path, half_w, img_h)
    right = _fit_crop(clean_path, half_w, img_h)
    canvas.paste(left, (24, header_h))
    canvas.paste(right, (24 + half_w + 12, header_h))

    # Top title banner
    tag_font = _load_font(28)
    title_font = _load_font(44)
    badge_font = _load_font(26)

    badge_text = f"模板 {code_label} · 前后对比" if code_label else "真实质感 · 前后对比"
    draw.rounded_rectangle([(32, 34), (360, 82)], radius=24, fill=(245, 201, 107))
    draw.text((54, 42), badge_text, font=tag_font, fill=(18, 19, 24))

    short_title = (headline or "拒绝假面 AI，看原图与成片真实质感对比").strip()
    if len(short_title) > 21:
        short_title = short_title[:21] + "…"
    draw.text((32, 108), short_title, font=title_font, fill=(246, 248, 252))

    # Before / After tags over image corners
    draw.rounded_rectangle([(42, header_h + 18), (222, header_h + 62)], radius=22, fill=(12, 14, 18))
    draw.text((62, header_h + 25), "原图 BEFORE", font=badge_font, fill=(205, 212, 224))
    ax = 24 + half_w + 12 + half_w - 208
    draw.rounded_rectangle([(ax, header_h + 18), (ax + 190, header_h + 62)], radius=22, fill=(20, 88, 66))
    draw.text((ax + 20, header_h + 25), "成片 AFTER", font=badge_font, fill=(170, 252, 222))

    # Bottom footer callout
    foot_font = _load_font(28)
    draw.text((36, H - 76), "放大看真实肌理 / 发丝 / 光影边缘融合 · 零贴纸塑料感", font=foot_font, fill=(185, 192, 205))

    cover_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(cover_path, format="JPEG", quality=90, optimize=True)


def inspect_image_size(path: Path) -> Tuple[int, int]:
    with Image.open(path) as src:
        im = ImageOps.exif_transpose(src)
        return im.size


def render_watermarked_bytes(
    clean_path: Path,
    watermark_text: str,
    style: str = "diagonal",
    opacity: float = 0.32,
    max_edge: int = 1600,
) -> bytes:
    """Render a watermarked JPEG image into memory with selectable studio styles."""
    alpha_val = max(0.08, min(0.9, float(opacity)))
    text = (watermark_text or "").strip() or "AI 视觉工坊 · 样片预览"

    with Image.open(clean_path) as src:
        img = ImageOps.exif_transpose(src).convert("RGBA")
        if max(img.size) > max_edge:
            img.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)

        w, h = img.size
        if style == "frame":
            bar_h = max(54, int(h * 0.085))
            canvas = Image.new("RGBA", (w, h + bar_h), (14, 15, 20, 255))
            canvas.paste(img, (0, 0))
            draw = ImageDraw.Draw(canvas)
            draw.line([(0, h), (w, h)], fill=(255, 255, 255, 36), width=1)
            font_size = max(16, min(30, int(bar_h * 0.36)))
            font = _load_font(font_size)
            sub_font = _load_font(max(12, int(font_size * 0.72)))
            draw.text((24, h + (bar_h - font_size) // 2 - 2), text, font=font, fill=(238, 242, 250, 240))
            badge = f"{w} × {h}"
            bbox = draw.textbbox((0, 0), badge, font=sub_font)
            bw = bbox[2] - bbox[0]
            draw.text((w - bw - 24, h + (bar_h - int(font_size * 0.72)) // 2), badge, font=sub_font, fill=(148, 158, 178, 210))
            out = canvas.convert("RGB")
        elif style == "corner":
            overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            draw = ImageDraw.Draw(overlay)
            font_size = max(15, min(32, int(w * 0.026)))
            font = _load_font(font_size)
            bbox = draw.textbbox((0, 0), text, font=font)
            tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
            pad_x, pad_y = max(14, int(font_size * 0.75)), max(8, int(font_size * 0.42))
            margin = max(16, int(min(w, h) * 0.028))
            x1 = max(margin, w - tw - pad_x * 2 - margin)
            y1 = max(margin, h - th - pad_y * 2 - margin)
            x2 = min(w - margin, x1 + tw + pad_x * 2)
            y2 = min(h - margin, y1 + th + pad_y * 2)
            bg_alpha = int(min(220, max(70, alpha_val * 340)))
            fg_alpha = int(min(255, max(120, alpha_val * 460)))
            draw.rounded_rectangle([(x1, y1), (x2, y2)], radius=max(10, (y2 - y1) // 2), fill=(12, 14, 20, bg_alpha), outline=(255, 255, 255, min(140, bg_alpha // 2 + 25)), width=1)
            draw.text((x1 + pad_x, y1 + pad_y - 1), text, font=font, fill=(246, 248, 255, fg_alpha))
            out = Image.alpha_composite(img, overlay).convert("RGB")
        else:
            # diagonal full-frame anti-theft watermark + bottom signature bar
            overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            draw = ImageDraw.Draw(overlay)
            font_size = max(18, min(42, int(w * 0.032)))
            font = _load_font(font_size)
            tile_w = max(260, int(len(text) * font_size * 0.95) + 120)
            tile_h = max(150, int(font_size * 4.0))
            stamp = Image.new("RGBA", (w * 2, h * 2), (0, 0, 0, 0))
            sdraw = ImageDraw.Draw(stamp)
            fill_alpha = int(max(24, min(210, alpha_val * 255)))
            for y in range(0, h * 2, tile_h):
                offset = (tile_w // 2) if ((y // tile_h) % 2 == 1) else 0
                for x in range(-tile_w, w * 2, tile_w):
                    sdraw.text((x + offset, y), text, font=font, fill=(255, 255, 255, fill_alpha))
            rotated = stamp.rotate(24, resample=Image.Resampling.BICUBIC)
            crop_x = (rotated.width - w) // 2
            crop_y = (rotated.height - h) // 2
            overlay.alpha_composite(rotated.crop((crop_x, crop_y, crop_x + w, crop_y + h)))

            bar_h = max(30, int(font_size * 1.45))
            draw.rectangle([(0, h - bar_h), (w, h)], fill=(10, 12, 18, 165))
            small_font = _load_font(max(13, int(font_size * 0.56)))
            draw.text((16, h - bar_h + max(4, (bar_h - int(font_size * 0.7)) // 2)), text, font=small_font, fill=(238, 242, 250, 238))
            out = Image.alpha_composite(img, overlay).convert("RGB")

        buf = io.BytesIO()
        out.save(buf, format="JPEG", quality=90, optimize=True)
        return buf.getvalue()


def render_compare_bytes(
    original_path: Path,
    clean_path: Path,
    mode: str = "side_by_side",
    label_right: str = "成片",
    headline: str = "",
    code_label: str = "",
) -> bytes:
    """Render side-by-side comparison or 3:4 XHS cover card into JPEG bytes."""
    from tempfile import TemporaryDirectory

    with TemporaryDirectory() as tmp:
        out_path = Path(tmp) / "compare.jpg"
        if mode == "xhs_cover":
            create_xhs_cover(original_path, clean_path, out_path, headline=headline, code_label=code_label)
        else:
            create_compare_sheet(original_path, clean_path, out_path, label_right=label_right, max_height=1100)
        return out_path.read_bytes()
