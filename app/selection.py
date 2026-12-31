"""On-demand, local proof review. Face features live only inside one request."""
import io
import json
import tempfile
import zipfile
from fastapi.responses import StreamingResponse
from starlette.background import BackgroundTask
from .portrait import refine
from pathlib import Path
from statistics import median
from threading import Lock

import cv2
import numpy as np
from fastapi import APIRouter, HTTPException, Response
from PIL import Image, ImageOps, ImageStat

from .database import db
from .finishing import adjust
from .qa import measure_image

router = APIRouter()
models = Path(__file__).resolve().parents[1] / "models"
busy = Lock()


class Portrait:
    def __init__(self):
        def source(name):
            path = models / name
            # OpenCV's native Windows file loader may not accept a Unicode profile path.
            if not str(path).isascii():
                return "onnx", path.read_bytes(), b""
            return str(path), ""

        self.detector = cv2.FaceDetectorYN.create(*source("face_detection_yunet_2023mar.onnx"), (320,320), .85)
        self.encoder = cv2.FaceRecognizerSF.create(*source("face_recognition_sface_2021dec.onnx"))

    def feature(self, path):
        with Image.open(path) as raw:
            image = ImageOps.exif_transpose(raw).convert("RGB")
            image.thumbnail((960,960))
            pixels = cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2BGR)
        self.detector.setInputSize(image.size)
        faces = self.detector.detect(pixels)[1]
        if faces is None or len(faces) != 1 or min(faces[0][2:4]) < 48:
            return None
        return self.encoder.feature(self.encoder.alignCrop(pixels, faces[0])).copy()

    def compare(self, source, path):
        other = self.feature(path)
        if source is None or other is None:
            return None
        return round(self.encoder.match(source, other, cv2.FaceRecognizerSF_FR_COSINE), 3)


def inspect(path, portrait, source):
    m = measure_image(path)
    with Image.open(path) as img:
        thumb = img.convert("RGB")
        thumb.thumbnail((256,256))
        red, _, blue = ImageStat.Stat(thumb).mean
    flags = []
    if m["sharpness"] < 110:
        flags.append("细节偏软")
    if m["clipped_low_pct"] > 18 or m["clipped_high_pct"] > 12:
        flags.append("检查明暗层次")
    if max(m["width"],m["height"]) < 768:
        flags.append("尺寸偏小")
    similarity = None
    if portrait:
        similarity = portrait.compare(source, path)
        if similarity is None:
            flags.append("非清晰单人脸，人工核对")
        elif similarity < .45:
            flags.append("人脸相似度偏低")
    return dict(flags=flags, similarity=similarity, tone=[m["brightness"],m["saturation_pct"],round(red-blue,1)],
                sharpness=m["sharpness"])


def rank(rows, reference=None):
    valid = [r for r in rows if "tone" in r]
    if not valid:
        return
    anchor = next((r["tone"] for r in valid if r["id"] == reference), None)
    center = anchor or list(map(median, zip(*(r["tone"] for r in valid))))
    winners = {}
    for r in valid:
        delta = [round(v-c,1) for v,c in zip(r["tone"], center)]
        r["delta"] = delta
        drift = [abs(d)/limit for d,limit in zip(delta,(25,14,18))]
        if max(drift)>1:
            r["flags"].append("偏离组内色调")
        r["score"] = max(0, round(100-16*len(r["flags"])-min(20,sum(drift)*3)))
        if r["flags"] or r["rejected"]:
            continue
        key = (r["score"],r["similarity"] or 0,min(600,r["sharpness"]))
        previous = winners.get(r["item"])
        if not previous or key > previous[0]:
            winners[r["item"]] = (key,r)
    for _,r in winners.values():
        r["best"] = True


@router.post("/api/orders/{order_id}/proofs")
def proofs(order_id: str, faces: bool=False, reference: str=""):
    order = db.get_order_detail(order_id)
    if not order:
        raise HTTPException(404,"订单不存在")
    if not busy.acquire(False):
        raise HTTPException(409,"本机正在审片，请稍后再试")
    try:
        portrait = Portrait() if faces else None
        rows = []
        for group in order["groups"]:
            batch = []
            for item in group["items"]:
                try:
                    source = portrait.feature(item["original_path"]) if portrait else None
                except (OSError, cv2.error):
                    source = None
                for job in item["jobs"]:
                    if job["status"] != "succeeded":
                        continue
                    row = dict(id=job["id"], item=item["id"], group_id=group["id"], group=group["name"],
                               name=item["original_filename"], variant=job["variant_index"],
                               approved=job["review_status"]=="approved", rejected=job["review_status"]=="rejected")
                    try:
                        row.update(inspect(job["output_path"],portrait,source))
                    except (OSError, cv2.error, ValueError, AttributeError):
                        row.update(flags=["文件缺失或无法检测"],score=0)
                    batch.append(row)
            rank(batch,reference)
            rows.extend(batch)
        return {"rows":rows}
    finally:
        busy.release()


@router.get("/api/jobs/{job_id}/match-tone")
def match_tone(job_id: str, reference: str):
    job, base = db.get_job(job_id), db.get_job(reference)
    if not job or not base or job["group_id"] != base["group_id"]:
        raise HTTPException(409, "请选择同组基准")
    if any(j["status"]!="succeeded" or j["review_status"]=="rejected" for j in (job,base)):
        raise HTTPException(409,"只支持已完成且未驳回的作品")
    try:
        current, target = [inspect(j["output_path"],None,None)["tone"] for j in (job,base)]
        with Image.open(job["output_path"]) as raw:
            image = raw.convert("RGB")
    except OSError as exc:
        raise HTTPException(404,"成片文件缺失") from exc
    image = harmonize(image, current, target)
    buf = io.BytesIO()
    image.save(buf,"PNG")
    return Response(buf.getvalue(),media_type="image/png",headers={"Cache-Control":"no-store"})



def harmonize(image, current, target):
    def ratio(i):
        return 1 + min(.12,max(-.12,.6*(target[i]-current[i])/max(current[i],20)))
    image = adjust(image, light=ratio(0), color=ratio(1))
    shift = min(6,max(-6,(target[2]-current[2])*.25))
    # Taper the colour shift at black and white.
    image = image.point([round(x + d*x*(255-x)/16256.25)
                         for d in (shift,0,-shift) for x in range(256)])
    return image


@router.get("/api/orders/{order_id}/tone-pack")
def tone_pack(order_id: str, reference: str, portrait: bool = False, approved_only: bool = False, delivery: bool = False):
    order = db.get_order_detail(order_id)
    if not order:
        raise HTTPException(404, "订单不存在")
    for group in order["groups"]:
        jobs = [(item["original_filename"], job) for item in group["items"]
                for job in item["jobs"] if job["status"] == "succeeded"
                and job["review_status"] != "rejected"]
        base = next((j for _, j in jobs if j["id"] == reference), None)
        if base:
            break
    else:
        raise HTTPException(409, "请重新选择未驳回的基准照")
    if approved_only or delivery:
        jobs = [(name, j) for name, j in jobs if j["review_status"] == "approved"]
        if not jobs:
            raise HTTPException(409, "该组没有已通过的成片，请先审核")
    if not busy.acquire(False):
        raise HTTPException(409, "本机正在审片，请稍后再试")
    try:
        response = build_pack(jobs, base, portrait, delivery)
        if delivery:
            response.headers["Content-Disposition"] = 'attachment; filename="studio-delivery.zip"'
        elif approved_only:
            response.headers["Content-Disposition"] = 'attachment; filename="studio-tone-approved.zip"'
        return response
    except OSError as exc:
        raise HTTPException(409, "无法读取成片或写入临时文件，请核对文件和磁盘空间") from exc
    finally:
        busy.release()


def build_pack(jobs, base, portrait, delivery=False):
    target = inspect(base["output_path"], None, None)["tone"]
    if portrait:
        with Image.open(base["output_path"]) as raw:
            _, target[0] = refine(raw.convert("RGB"), 0)
        if target[0] is None:
            raise HTTPException(422, "基准照未检测到清晰单人脸，请换一张或使用普通同色")
    tmp = tempfile.TemporaryFile()
    records = []
    try:
        with zipfile.ZipFile(tmp, "w", allowZip64=True) as archive:
            for index, (name, job) in enumerate(jobs, 1):
                with Image.open(job["output_path"]) as raw:
                    image = raw.convert("RGB")
                current = inspect(job["output_path"], None, None)["tone"]
                if portrait:
                    image, current[0] = refine(image, .4)
                state = "基准" if job["id"] == base["id"] else "同色"
                if current[0] is None:
                    state = "未检测到清晰单人脸，未调整"
                elif job["id"] != base["id"]:
                    image = harmonize(image, current, target)
                if delivery:
                    image.info.clear()
                filename = f"{index:04d}.png"
                with archive.open(filename, "w", force_zip64=True) as dest:
                    image.save(dest, "PNG")
                records.append(dict(file=filename, source=name, variant=job["variant_index"],
                                    status=state, skin=bool(portrait and current[0] is not None)))
            if not delivery:
                archive.writestr("report.json", json.dumps(records, ensure_ascii=False, indent=2))
        tmp.seek(0)
        return StreamingResponse(iter(lambda: tmp.read(1024*1024), b""),
            media_type="application/zip", background=BackgroundTask(tmp.close),
            headers={"Content-Disposition": 'attachment; filename="studio-tone.zip"',
                     "Cache-Control": "no-store"})
    except BaseException:
        tmp.close()
        raise
