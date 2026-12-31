"""Local, single-face texture finishing. No identity embeddings or disk cache."""
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
from . import compute


def detect(image):
    thumb = image.copy()
    thumb.thumbnail((960, 960))
    model = Path(__file__).resolve().parents[1] / "models/face_detection_yunet_2023mar.onnx"
    source = (str(model), "") if str(model).isascii() else ("onnx", model.read_bytes(), b"")
    detector = cv2.FaceDetectorYN.create(*source, thumb.size, .85)
    faces = detector.detect(cv2.cvtColor(np.asarray(thumb), cv2.COLOR_RGB2BGR))[1]
    if faces is None or len(faces) != 1 or min(faces[0, 2:4]) < 48:
        return None
    return faces[0, :14].reshape(-1, 2) * (image.width / thumb.width, image.height / thumb.height)


def refine(image, strength):
    """Return image and median face brightness, or unchanged image and None."""
    face = detect(image)
    if face is None:
        return image, None
    (x, y), (w, h) = face[:2]
    left, top = max(0, int(x)), max(0, int(y))
    box = left, top, min(image.width, int(x+w)), min(image.height, int(y+h))
    patch = image.crop(box)
    # Bound working memory on large studio files. Upsample only the correction.
    patch.thumbnail((1200, 1200))
    sx, sy = patch.width/(box[2]-left), patch.height/(box[3]-top)
    points = np.rint((face[2:] - (left, top)) * (sx, sy)).astype(int)
    w, h = w*sx, h*sy
    rgb = np.asarray(patch)
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)
    mask = np.zeros(rgb.shape[:2], np.uint8)
    center = (round((x-left)*sx+.5*w), round((y-top)*sy+.48*h))
    cv2.ellipse(mask, center, (round(.42*w), round(.45*h)), 0, 0, 360, 255, -1)
    for i, point in enumerate(points):
        radius = (.20, .135) if i < 2 else (.11, .07) if i == 2 else (.18, .12)
        cv2.ellipse(mask, tuple(point), (round(w*radius[0]), round(h*radius[1])), 0, 0, 360, 0, -1)
    cv2.line(mask, tuple(points[3]), tuple(points[4]), 0, max(1, round(.2*h)))
    # Estimate complexion from the visible face instead of targeting a fixed skin tone.
    valid = (mask > 0) & (lab[:,:,0] > 20) & (lab[:,:,0] < 245)
    if valid.sum() < .06*w*h:
        return image, None
    mid = np.median(lab[valid], axis=0)
    distance = np.linalg.norm(lab[:,:,1:].astype(np.float32)-mid[1:], axis=2)
    weight = np.clip((22-distance)/12, 0, 1) * valid
    weight *= np.minimum(cv2.distanceTransform(mask, cv2.DIST_L2, 3)/max(2, .05*w), 1)
    if weight.sum() < .03*w*h:
        return image, None
    if not (weight > .3).any():
        return image, None
    luma = float(np.median(cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)[weight > .3]))
    if not strength:
        return image, luma
    # Smooth medium-scale variations only. Add the correction to the untouched
    # original so high-frequency texture survives without a Lab round trip.
    base = cv2.GaussianBlur(rgb, (0, 0), max(.65, w*.0025))
    sigma = min(6, max(2, w*.012))
    radius = round(sigma*1.5)
    smooth = None
    if compute.preference() != "cpu":
        padded = cv2.copyMakeBorder(base, radius, radius, radius, radius, cv2.BORDER_REFLECT_101)
        smooth = compute.run("skin", base.shape, padded, np.int32(patch.width),
                             np.int32(radius), np.float32(sigma))
    if smooth is None:
        smooth = cv2.bilateralFilter(base, 2*radius+1, 32, sigma)
    delta = np.clip(smooth.astype(np.float32)-base, -10, 10)
    delta *= (weight * strength * .85)[:,:,None]
    out = image.copy()
    channels = []
    for i, channel in enumerate(image.crop(box).split()):
        change = Image.fromarray(delta[:,:,i]).resize(channel.size, Image.Resampling.BILINEAR)
        data = np.asarray(channel) + np.rint(np.asarray(change))
        channels.append(Image.fromarray(np.clip(data, 0, 255).astype(np.uint8)))
    out.paste(Image.merge("RGB", channels), (left, top))
    return out, luma
