"""Local photo adjustments with gradual highlight and shadow roll-off."""
import numpy as np
from . import compute
from PIL import Image, ImageEnhance, ImageFilter, ImageStat


def _roll(value, extent, limit):
    if extent <= limit:
        return value
    # Keep the linear midtones. Compress only the range at risk of clipping.
    span = min(80, 2 * (extent - limit))
    knee = limit - span
    if value <= knee:
        return value
    t = (value - knee) / (extent - knee)
    return knee + span * t


def _sharpen(image, strength):
    # One luminance correction per pixel keeps RGB channel differences intact.
    gray = image.convert("L")
    low = gray.filter(ImageFilter.GaussianBlur(1.2))
    gpu = compute.process(image, "sharpen", gray, low, np.float32(strength))
    if gpu is not None:
        return gpu
    result = Image.new("RGB", image.size)
    for top in range(0, image.height, 256):
        box = (0, top, image.width, min(top + 256, image.height))
        rgb = np.asarray(image.crop(box), dtype=np.int16)
        diff = np.asarray(gray.crop(box), dtype=np.int16) - np.asarray(low.crop(box))
        # Soft noise floor and bounded gain on high-contrast edges.
        gain = np.maximum(np.abs(diff) - 4, 0)
        delta = np.rint(np.sign(diff) * strength * 16 * np.tanh(gain / 18))
        delta = np.clip(delta, -rgb.min(axis=2), 255 - rgb.max(axis=2))
        rgb += delta.astype(np.int16)[:, :, None]
        result.paste(Image.fromarray(rgb.astype(np.uint8)), box)
    return result


def adjust(image: Image.Image, light=1., contrast=1., color=1., detail=1.):
    if light != 1 or contrast != 1:
        pivot = ImageStat.Stat(image.convert("L")).mean[0] if contrast != 1 else 0
        offset = light * pivot * (1 - contrast)
        slope = light * contrast
        table = []
        for i in range(256):
            v = slope * i + offset
            if v < 128:
                v = -_roll(-v, -offset, 0)
            else:
                v = _roll(v, slope * 255 + offset, 255)
            table.append(round(v))
        image = compute.process(image, "tone", np.asarray(table, dtype=np.uint8)) or image.point(table * 3)
    if color != 1:
        image = ImageEnhance.Color(image).enhance(color)
    if detail > 1:
        # Ignore small variations in smooth skin and noisy shadows.
        image = _sharpen(image, detail - 1)
    elif detail < 1:
        image = ImageEnhance.Sharpness(image).enhance(detail)
    return image


def validate_result(image):
    if min(image.size) < 16 or image.getextrema() in (((0, 0),)*3, ((255, 255),)*3):
        raise ValueError("模型返回了空白或过小的图片，请核对云端任务和扣费。")
