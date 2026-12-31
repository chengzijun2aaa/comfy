"""Reference-based photo series. Each immutable frame records its source and edit history."""
import io
import json
import uuid
import zipfile
from pathlib import Path
from tempfile import SpooledTemporaryFile
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from PIL import Image, ImageCms, ImageFilter, ImageOps
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from .config import config
from .database import db
from .finishing import validate_result
from .providers import ProviderRequest, get_provider
from .templates import templates

router = APIRouter(prefix="/api/series")
Id = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
Text = Annotated[str, Field(max_length=500)]

FLOWS = {
    "portrait": ("portrait_05_clean_korean", "成年女性写真。保持脸型、眼距、鼻唇、发际线与年龄，保留毛孔和细小肤纹，柔光有层次，避免磨皮。"),
    "daily": ("portrait_08_old_money_street", "小红书日常摄影。保留面部身份、真实肤色，手机自然抓拍，环境光和生活细节，避免摆拍与过度虚化。"),
    "product": ("ecom_01_minimal_studio", "商业摄影。逐项保留商品尺寸比例、材质、颜色、商标、标签文字和包装结构，不增删文字。光影与接触阴影可信。"),
}


class Recipe(BaseModel):
    flow: Literal["portrait", "daily", "product"]
    style: Text
    scene: Text
    outfit: Text
    framing: Text
    notes: Text = ""
    virtual: Text = ""
    engine: Literal["mock", "openai_gpt", "seedream"] = "mock"
    ratio: Literal["1:1", "2:3", "3:2"] = "2:3"
    quality: Literal["medium", "high"] = "medium"


class Frame(BaseModel):
    action: Literal["preview", "shot", "repair", "upscale"]
    parent: Id
    recipe: Recipe | None = None
    direction: Text = ""
    seed: int = Field(default=1, ge=0, le=2147483647)
    mask: Id | None = None


def path(key: str, ext=".png") -> Path:
    return config.data_dir / "series" / (key + ext)


def read(key):
    if not path(key, ".json").is_file():
        raise HTTPException(404, "图片不存在，请重新上传")
    return json.loads(path(key, ".json").read_text("utf8"))


def save(image, **meta):
    key = uuid.uuid4().hex
    target = path(key)
    target.parent.mkdir(parents=True, exist_ok=True)
    meta.update(id=key, width=image.width, height=image.height)
    body = json.dumps(meta, ensure_ascii=False, indent=2)
    # The JSON file publishes the frame to history. Always publish it last.
    temp = target.with_suffix(".tmp")
    try:
        image.save(target)
        temp.write_text(body, "utf8")
        temp.replace(path(key, ".json"))
    except Exception:
        temp.unlink(missing_ok=True)
        target.unlink(missing_ok=True)
        raise
    return meta


def decode(data, *, mask=False, full_size=False):
    try:
        with Image.open(io.BytesIO(data), formats=["PNG", "JPEG", "WEBP"]) as raw:
            if raw.width * raw.height > 24000000:
                raise HTTPException(413, "图片不能超过 2400 万像素")
            image = ImageOps.exif_transpose(raw)
            profile = image.info.get("icc_profile")
            if profile and not mask and image.mode in ("RGB", "RGBA", "CMYK", "L"):
                try:
                    image = ImageCms.profileToProfile(image, io.BytesIO(profile),
                                                      ImageCms.createProfile("sRGB"), outputMode="RGB")
                except (ImageCms.PyCMSError, OSError, ValueError, TypeError):
                    pass  # Malformed camera profile. Fall back to standard RGB.
            image = image.convert("RGB")
            if not full_size:
                image.thumbnail((3072, 3072), Image.Resampling.LANCZOS)
            image.info.clear()
            return image
    except (OSError, ValueError, Image.DecompressionBombError):
        raise HTTPException(422, "请提供有效的 PNG、JPG 或 WebP 图片")


@router.post("/upload")
def upload(file: UploadFile, mask: bool = False):
    data = file.file.read(20 * 1024**2 + 1)
    if len(data) > 20 * 1024**2:
        raise HTTPException(413, "单张图片上限 20 MB")
    image = decode(data, mask=mask)
    if mask:
        image = image.convert("L")
        if not image.getbbox():
            raise HTTPException(422, "请先涂抹需要重绘的位置")
    return save(image, action="mask" if mask else "source")


@router.get("/image/{key}")
def image_file(key: Id):
    read(key)
    return FileResponse(path(key))


def decode_result(data):
    try:
        image = decode(data)
    except HTTPException as exc:
        raise HTTPException(502, "模型返回的图片损坏或超出尺寸限制，请先核对云端任务和扣费。") from exc
    try:
        validate_result(image)
    except ValueError as exc:
        raise HTTPException(502, str(exc)) from exc
    return image


def finish(data, frame, recipe):
    image = decode_result(data)
    if frame.action == "repair":
        with Image.open(path(frame.parent)) as base, Image.open(path(frame.mask)) as mask:
            return Image.composite(image.resize(base.size, Image.Resampling.LANCZOS), base, mask.resize(base.size, Image.Resampling.NEAREST))
    if recipe.engine == "mock":
        a, b = map(int, recipe.ratio.split(":"))
        unit = min(image.width // a, image.height // b)
        unit = max(1, int(unit * (1 - frame.seed % 5 * .03)))
        image = ImageOps.fit(image, (unit * a, unit * b), centering=((frame.seed % 7)/6, .45))
    return image


def upscale(frame, recipe):
    with Image.open(path(frame.parent)) as base:
        scale = min(2, 6144 / max(base.size))
        if scale <= 1:
            raise HTTPException(422, "已达到长边 6144 像素上限")
        size = tuple(round(n * scale) for n in base.size)
        image = base.resize(size, Image.Resampling.LANCZOS).filter(ImageFilter.UnsharpMask(1.3, 85, 3))
        return save(image, action="upscale", parent=frame.parent, recipe=recipe.model_dump(), model="Lanczos + UnsharpMask")


@router.post("/frame")
async def render(frame: Frame):
    if frame.mask and frame.action != "repair":
        raise HTTPException(422, "仅局部重绘可使用蒙版")
    parent = read(frame.parent)
    if frame.action == "preview":
        recipe = frame.recipe
        if not recipe or parent["action"] != "source":
            raise HTTPException(422, "请选择原图与拍摄参数")
        if recipe.virtual and recipe.flow == "product":
            raise HTTPException(422, "商业摄影需要商品原图")
    else:
        if not parent.get("recipe") or parent["action"] == "upscale":
            raise HTTPException(422, "请先选择未放大的生成图")
        recipe = Recipe(**parent["recipe"])
        if frame.action == "upscale":
            return await run_in_threadpool(upscale, frame, recipe)
    settings = db.get_effective_settings()
    provider = get_provider(recipe.engine)
    if not provider.is_configured(settings):
        raise HTTPException(409, "请先到引擎与设置配置所选模型")
    template_id, rules = FLOWS[recipe.flow]
    prompt = (f"{rules} 风格：{recipe.style}。场景：{recipe.scene}。服装或道具：{recipe.outfit}。"
              f"构图：{recipe.framing}。补充：{recipe.notes}。只输出单幅照片，手指解剖自然，无水印。")
    source = parent.get("source", frame.parent)
    refs = []
    native_mask = None
    if frame.action == "repair":
        if not frame.mask or read(frame.mask)["action"] != "mask" or not frame.direction.strip():
            raise HTTPException(422, "请涂抹并填写修复说明")
        if recipe.engine == "openai_gpt":
            native_mask = path(frame.mask)
            prompt += "只重绘蒙版指定区域，严格保持原图位置和尺寸。"
        else:
            refs.append(path(frame.mask))
            prompt += "第一张为待修改照片，第二张黑白图白色为待修改区域。严格保持原图位置和尺寸，只修复白色范围。"
    elif frame.action == "shot":
        prompt += "锁定第一张基准图的主体、服装、环境、色调和光线，仅改变动作与机位。"
        if not recipe.virtual:
            refs.append(path(source))
            prompt += "第二张原图仅用于校准人物身份或商品细节。"
    elif recipe.virtual:
        prompt += "全新创作虚构成年模特：" + recipe.virtual + "。"
    else:
        prompt += "以原图为主体参考。"
    prompt += frame.direction
    request = ProviderRequest(path(frame.parent), prompt, templates.get(template_id), recipe.quality,
                              recipe.ratio, frame.seed, settings, extra_image_paths=refs,
                              text_only=bool(recipe.virtual and frame.action == "preview"), mask_path=native_mask)
    try:
        result = await provider.run(request)
    except Exception as exc:
        raise HTTPException(502, f"引擎请求失败，请检查模型配置或网络（{type(exc).__name__}）") from exc
    image = await run_in_threadpool(finish, result.image_bytes, frame, recipe)
    return await run_in_threadpool(save, image, **frame.model_dump(exclude={"recipe"}),
                                   recipe=recipe.model_dump(), source=source, prompt=prompt,
                                   model=result.model, template=template_id, task=result.remote_task_id,cost_usd=result.cost_usd)


class Selection(BaseModel):
    ids: list[Id] = Field(min_length=1, max_length=40)


@router.post("/export")
def export(selection: Selection):
    history = {}
    archive = SpooledTemporaryFile(max_size=8 * 1024**2)
    with zipfile.ZipFile(archive, "w") as out:
        for i, key in enumerate(selection.ids, 1):
            out.write(path(read(key)["id"]), f"{i:02}_{key}.png")
            while key and key not in history:
                entry = history[key] = read(key)
                if entry.get("mask"):
                    out.write(path(entry["mask"]), f"masks/{entry['mask']}.png")
                key = entry.get("parent")
        out.writestr("parameters.json", json.dumps({"selected": selection.ids, "history": history}, ensure_ascii=False, indent=2))
    archive.seek(0)

    def chunks():
        with archive:
            yield from iter(lambda: archive.read(65536), b"")

    return StreamingResponse(chunks(), media_type="application/zip")
