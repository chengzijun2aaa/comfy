"""Local photo adjustments with gradual highlight and shadow roll-off."""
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
        image = image.point(table * 3)
    if color != 1:
        image = ImageEnhance.Color(image).enhance(color)
    if detail > 1:
        # Ignore small variations in smooth skin and noisy shadows.
        image = image.filter(ImageFilter.UnsharpMask(radius=1.2, percent=round(90*(detail-1)), threshold=4))
    elif detail < 1:
        image = ImageEnhance.Sharpness(image).enhance(detail)
    return image


def validate_result(image):
    if min(image.size) < 16 or image.getextrema() in (((0, 0),)*3, ((255, 255),)*3):
        raise ValueError("模型返回了空白或过小的图片，请核对云端任务和扣费。")
