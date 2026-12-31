"""Local composition and inspection. Rendering can also be invoked by the studio graph."""
import hashlib
import io
import asyncio
import json
import time
import zipfile
from threading import Lock
from tempfile import TemporaryDirectory, TemporaryFile
from fastapi.responses import StreamingResponse
from starlette.background import BackgroundTask
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Form, HTTPException, Response, UploadFile
from PIL import Image, ImageOps, ImageFilter, ImageChops
from pydantic import BaseModel, Field, ConfigDict, field_validator, model_validator
from starlette.concurrency import run_in_threadpool

from . import series
from .control_graphs import build, defaults, graph_id, uses_pose, LOOKS, NEGATIVE, TITLES, MODES
from .finishing import adjust
from .database import db
from .diagnostics import classify_error, record_event
from .models import RunningHubConfig, RunningHubNodeBinding
from .postprocess import render_compare_bytes, render_watermarked_bytes
from .providers import ProviderRequest, get_provider, is_valid_provider_id, provider_status_list
from .providers.base import aspect_ratio_to_openai_size
from .qa import check_selection, photo_review
from .templates import templates

router = APIRouter(prefix="/api/director")
SIZES = {"2:3":(512,768), "3:2":(768,512), "1:1":(640,640), "3:4":(576,768), "4:5":(576,720), "4:3":(768,576)}
NATURAL = "自然优化照片的光线、色彩和清晰度，保留主体特征与真实纹理。未指定的内容沿用原图。"
KEEP = {"face":"面部身份、五官比例与年龄", "pose":"姿势与身体朝向",
        "outfit":"服装与配饰", "background":"原背景与场景布局"}
ASPECTS = {"light":"光线", "color":"色调", "texture":"质感", "scene":"场景", "outfit":"服装", "effect":"特效"}
STRENGTH = {"soft":"轻微点缀，主预设优先", "balanced":"自然融合两套风格",
            "strong":"仅在指定元素上以第二套为主"}


def recommendation(t):
    code = t.code
    if t.subcategory.startswith("easy_"):
        if code[0] in "YIU":
            return "product","edit"
        if code.startswith("G"):
            return "product","compose"
        if code[0] in "DT":
            return "daily","compose"
        return "portrait","edit" if code[0] in "FNWZ" else "compose"
    if code == "E04":
        return "portrait","compose"
    if t.category in {"ecommerce","food","interior","local_biz"} or code=="H03":
        return "product", "compose" if code.startswith("E") or code=="H03" else "edit"
    if code.startswith("K") or code in {"P01","P03","P04","P08","P09","P10","P11","B02","R08"}:
        return "daily","compose" if code.startswith("K") else "edit"
    return "portrait","compose" if code in {"R07","C01","C02","C03","C05","C07","C08","C09","C13"} else "edit"


def preset(t):
    flow,mode=recommendation(t)
    # These templates describe a particular wardrobe and subject in the example photo.
    # Keep the location and lighting. Identity and wardrobe come from the actual inputs.
    scene = {
        "K01":"Seongsu red brick cafe alley, bright morning daylight",
        "K02":"Hannam ivory stone steps, soft bounce light",
        "K03":"Yeonnam bakery storefront, warm natural daylight",
        "K04":"Jeju coast, deep blue sea, volcanic stone wall and gentle breeze",
        "K05":"Seoul convenience store at night, window reflections",
        "K06":"Early summer park, leafy path and sunny lawn",
        "R07":"sunlit heritage apartment, tall French windows, afternoon light",
        "R08":"walnut cafe interior, intimate evening window light",
    }.get(t.code)
    f=t.finishing
    keep = [] if flow=="product" or t.code=="E04" else ["face"]
    if keep and (mode=="edit" or t.code.startswith(("K","T"))):
        keep.append("pose")
    if t.code.startswith(("N","F","P")):
        keep.append("outfit")
    summary=t.description.split("。")[0]
    reference=t.prompt_template.removesuffix(t.preserve_defaults) if t.subcategory.startswith("easy_") else t.description
    return dict(id=t.id,code=t.code,name=t.name,flow=flow,mode=mode,keep=keep,
                reference=(reference.strip() or t.prompt_template)[:800],
                summary=summary[:54]+("…" if len(summary)>54 else ""),group=t.subcategory_label or t.category_label,
                scene=scene or "",style=t.name if scene else t.prompt_template,
                contrast=f.contrast,color=f.saturation,detail=1+f.sharpen,ratio=t.default_aspect_ratio if t.default_aspect_ratio in SIZES else "2:3",
                negative=t.negative_constraints,quality=t.default_quality,guide=t.ref_guide)


class Mix(BaseModel):
    model_config = ConfigDict(extra="forbid")
    template_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{2,64}$")
    aspects: list[Literal["light","color","texture","scene","outfit","effect"]] = Field(min_length=1,max_length=6)
    strength: Literal["soft","balanced","strong"] = "balanced"
    # Save the actual reference text to keep exported recipes independent of template edits.
    reference: str = Field(min_length=1,max_length=800)


ApparelFocus = Literal["balanced", "face", "fabric", "fit", "product"]


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    flow: Literal["portrait","daily","product"]
    mode: Literal["auto","edit","compose"]
    engine: str
    workflow_id: str = Field(default="", pattern=r"^[a-zA-Z0-9_-]{0,100}$")
    source: series.Id
    mask: series.Id | None = None
    pose_image: series.Id | None = None
    outfit_image: series.Id | None = None
    scene_image: series.Id | None = None
    ratio: Literal["2:3","3:2","1:1","3:4","4:5","4:3"] = "2:3"
    template_id: str = ""
    quality: Literal["low","medium","high"] = "high"
    skin: float = Field(0, ge=0, le=1)
    warmth: float = Field(0, ge=-.25, le=.25)
    light: float = Field(1, ge=.5, le=1.5)
    contrast: float = Field(1, ge=.5, le=1.5)
    color: float = Field(1, ge=0, le=2)
    detail: float = Field(1, ge=0, le=2)
    blend: float = Field(1, ge=0, le=1)
    edge: int = Field(0, ge=0, le=20)
    style: str = Field("",max_length=6000)
    outfit: series.Text = ""
    scene: series.Text = ""
    framing: series.Text = ""
    notes: series.Text = ""
    negative: str = Field(NEGATIVE,max_length=3000)
    seed: int = Field(352906, ge=0, le=2147483647)
    steps: int = Field(26, ge=1, le=60)
    cfg: float = Field(6, ge=1, le=14)
    face: float = Field(.83, ge=.1, le=1.5)
    pose: float = Field(.95, ge=.1, le=1.5)
    outfit_weight: float = Field(.52, ge=0, le=1.5)
    scene_weight: float = Field(.35, ge=0, le=1.5)
    denoise: float = Field(.32, ge=.01, le=1)
    quick: bool = False
    apparel_mode: Literal["classic","studio"] = "classic"
    apparel_focus: ApparelFocus = "balanced"
    keep: list[Literal["face","pose","outfit","background"]] = Field(default_factory=list, max_length=4)
    mix: Mix | None = None
    retouch: series.Text = ""

    @field_validator("engine")
    @classmethod
    def check_engine(cls, v: str) -> str:
        if not is_valid_provider_id(v):
            raise ValueError("不支持的生成引擎")
        return v

    @model_validator(mode="after")
    def validate_auto(self):
        if self.mode=="auto" and (self.engine=="runninghub" or self.mask or self.quick):
            raise ValueError("整图创作不支持 RunningHub 节点流或蒙版，请选择图片 API / 自定义渠道 / Mock")
        if self.mix and (self.quick or self.mix.template_id==self.template_id):
            raise ValueError("请选择不同的主预设与搭配预设")
        return self

    def mix_prompt(self):
        if not self.mix:
            return ""
        aspects = list(dict.fromkeys(self.mix.aspects))
        if "scene" in aspects and ("background" in self.keep or self.scene_image):
            aspects.remove("scene")
        if "outfit" in aspects and (self.flow=="product" or "outfit" in self.keep or self.outfit_image or
                                   self.mode=="edit"):
            aspects.remove("outfit")
        if not aspects:
            raise HTTPException(422,"搭配内容与保留项或参考图冲突，请调整搭配元素")
        if self.engine=="runninghub":
            strength={"soft":"subtle","balanced":"balanced","strong":"prominent"}[self.mix.strength]
            return f"Secondary style, {strength}, transfer only {', '.join(aspects)} from ({self.mix.reference}). Keep the primary subject, mask and composition."
        selected="、".join(ASPECTS[k] for k in aspects)
        return (f"仅借用第二套的{selected}，{STRENGTH[self.mix.strength]}。"
                f"第二套参考描述「{self.mix.reference}」。忽略其中其余要求，不引入新主体。"
                "沿用主预设的构图与主体，选区、保留项、参考图和本次要求优先。")

    def references(self):
        return [(key, role) for key, role in (
            (self.pose_image, "姿势和机位"), (self.outfit_image, "服装与造型"),
            (self.scene_image, "背景与光线")) if key]

    @property
    def human(self):
        return uses_pose(self.flow,self.mode)

    @property
    def product(self):
        return self.flow=="product" and self.mode=="compose"

    def prompt(self):
        mix=self.mix_prompt()
        if self.mode=="auto":
            parts=["第一张是主图。只输出一张完整照片，保持主体真实自然。",
                   self.style or NATURAL, self.scene, self.outfit, self.framing,mix]
            for i, (_, role) in enumerate(self.references(), 2):
                parts.append(f"第{i}张只参考{role}，不引入参考图中的其他主体。")
            if self.flow == "product":
                parts.append("保持商品轮廓、材质与印刷内容，逐字保留原有标签和商标，模糊文字不要猜写。")
            else:
                parts.append("如有人物且未要求改变身份，保持五官比例、年龄、肤色与自然皮肤纹理，避免过度磨皮和锐化光晕。")
            replaced = {"pose":self.pose_image, "outfit":self.outfit_image, "background":self.scene_image}
            kept = [KEEP[k] for k in self.keep if not replaced.get(k)]
            if kept:
                parts.append("如主图中存在，请保留主图的"+"、".join(kept)+"。")
            if self.negative:
                parts.append("避免内容："+self.negative)
            if self.retouch:
                parts.append("人像精修要求："+self.retouch)
            if self.notes:
                parts.append("本次要求："+self.notes)
            parts.append("优先遵循本次要求，其次遵循指定参考图和保留选项，最后参考预设。")
            return "\n".join(v for v in parts if v)
        if self.quick:
            return "。".join(v for v in (self.notes,self.scene,self.style,self.framing,self.negative,
                              "仅输出一张完整照片。避免拼图、水印、额外人物或多余文字") if v)
        parts = [LOOKS[self.flow]]
        if self.engine!="runninghub":
            template=templates.get(self.template_id)
            if self.mode=="edit" and not template:
                parts=["只修改指定区域，保持主图的主体特征与真实纹理。"]
            elif template and template.subcategory.startswith("easy_"):
                parts=[template.preserve_defaults]
            else:
                parts.append(series.FLOWS[self.flow][1])
            if self.human:
                parts.append("第一张仅参考面部身份，第二张提供人体动作和机位。")
                if self.outfit_image:
                    parts.append("第三张只参考服装。")
                if self.scene_image:
                    parts.append(("第四" if self.outfit_image else "第三")+"张只参考环境。")
            else:
                parts.append("保持坐标与透视，只修改蒙版内区域。" if self.engine in ("openai_gpt", "flux_fal")
                             else "第二张图为黑白蒙版，只修改白色部分，保持构图不变。")
            parts.append("避免 "+self.negative)
        priority = ("以实际人脸、姿势和穿搭参考为准，模板只参考风格，忽略冲突的原图姿势和服装描述。" if self.human
                    else "保留原图主体位置、轮廓和透视，不移动保护区域。")
        if self.engine!="runninghub":
            parts.append(priority)
        return ", ".join(v for v in [*parts,self.scene,self.outfit,self.framing,self.notes,self.style,mix] if v)


@router.get("/catalog")
def catalog():
    settings = db.get_effective_settings()
    statuses = provider_status_list(settings, include_custom_channels=True)
    engines_map = {str(p["id"]): bool(p["configured"]) for p in statuses}
    return dict(engines=engines_map,
                engine_list=statuses,
                models={
                    "seedream": settings["seedream_model"],
                    "openai_gpt": settings["openai_image_model"],
                    "gemini": settings["gemini_image_model"],
                    "flux_fal": settings["fal_flux_endpoint"],
                    "qwen_wan": settings["dashscope_image_model"],
                },
                natural=NATURAL,negative=NEGATIVE,templates=[preset(t) for t in templates.list_all()],
                defaults={graph_id(f,m):defaults(f,m) for f in TITLES for m in MODES})


def photo(key):
    meta = series.read(key)
    if meta["action"]=="mask" or max(meta["width"],meta["height"])>3072:
        raise HTTPException(422,"请重新上传参考照片")
    with Image.open(series.path(key)) as img:
        return img.convert("RGB")


@router.get("/source/{key}")
def source_review(key:series.Id):
    if series.read(key)["action"]=="mask":
        raise HTTPException(422,"请选择原图")
    review=photo_review(series.path(key))
    m=review["metrics"]
    review["ratio"]=min(SIZES,key=lambda r:abs(SIZES[r][0]/SIZES[r][1]-m["width"]/m["height"]))
    return review


def prepare(p, feedback=None):
    original = photo(p.source)
    if p.mode=="auto":
        return original, None
    if p.human:
        if not p.pose_image:
            raise HTTPException(422,"请指定姿势图，未请求 API")
        return original, None
    if not p.mask and p.product:
        raise HTTPException(422,"请涂满要保护的商品，或导入白色商品蒙版")
    mask = Image.new("L",original.size,255)
    if p.mask:
        if series.read(p.mask)["action"]!="mask":
            raise HTTPException(422,"蒙版格式有误")
        with Image.open(series.path(p.mask)) as m:
            if m.size!=original.size:
                raise HTTPException(422,"蒙版尺寸与原图不一致，请重新绘制")
            mask=m.convert("L")
        if p.product:
            mask=ImageOps.invert(mask)
        if not mask.getbbox():
            raise HTTPException(422,"没有可以修改的区域")
        if p.edge:
            # Feather inwards only. Protected pixels remain exactly zero.
            mask=ImageChops.multiply(mask,mask.filter(ImageFilter.GaussianBlur(p.edge)))
    layer = ImageOps.fit(photo(p.scene_image),original.size) if p.product and p.scene_image else original
    if p.skin:
        from .portrait import refine
        layer, level = refine(layer, p.skin)
        if feedback is not None:
            feedback["X-Skin"] = "applied" if level is not None else "skipped"
    layer = adjust(layer, p.light, p.contrast, p.color, p.detail)
    if p.warmth:
        layer = layer.point([round(x+d*x*(255-x)/255) for d in (p.warmth,0,-p.warmth) for x in range(256)])
    return Image.composite(layer,original,mask),mask


def graph(p,size):
    width,height = SIZES[p.ratio]
    if not p.human:
        scale=min(1,768/max(size))
        width,height=(max(64,round(n*scale/8)*8) for n in size)
    nodes=build(p.flow,p.mode,width=width,height=height,positive=p.prompt(),negative=p.negative,
                seed=p.seed,steps=p.steps,cfg=p.cfg,face=p.face,pose=p.pose,
                outfit=p.outfit_weight if p.outfit_image else 0,scene=p.scene_weight if p.scene_image else 0,
                denoise=1 if p.human else p.denoise)
    return nodes,(width,height)


class PreviewPlan(Plan):
    source: series.Id | None = None


@router.post("/preview-plan")
def preview_plan(p:PreviewPlan):
    """Resolve exactly the text and graph used by render without preparing or sending any image."""
    result={"prompt":p.prompt()}
    if p.engine=="runninghub":
        size=SIZES[p.ratio]
        if p.source:
            source=series.read(p.source)
            size=source["width"],source["height"]
        result.update(nodes=graph(p,size)[0],negative=p.negative)
    return result


def edit_ratio(size):
    return min(("1:1","2:3","3:2"),key=lambda key:abs(SIZES[key][0]/SIZES[key][1]-size[0]/size[1]))


def padding(size,engine):
    # Place the input on the model's canvas without stretching the protected image.
    if engine!="openai_gpt":
        return (0,0,0,0)
    w,h=size
    a,b=map(int,aspect_ratio_to_openai_size(edit_ratio(size)).split("x"))
    dx=max(0,round(h*a/b)-w)
    dy=max(0,round(w*b/a)-h)
    return (dx//2,dy//2,dx-dx//2,dy-dy//2)


def assets(p, folder, draft, mask):
    if p.mode=="auto":
        files={"1":series.path(p.source)}
        for i,(key,_) in enumerate(p.references(),2):
            if series.read(key)["action"]=="mask" or not series.path(key).is_file():
                raise HTTPException(422,"参考图缺失或格式有误，请重新上传")
            files[str(i)]=series.path(key)
        return None,files
    nodes, size = graph(p,draft.size)
    files = {}
    if p.human:
        files={"1":series.path(p.source),"2":series.path(p.pose_image)}
        for k,key in [("3",p.outfit_image),("4",p.scene_image)]:
            if key:
                files[k]=series.path(key)
            elif p.engine=="runninghub":
                files[k]=files["1"]  # disabled via weight=0
        for key in set(files.values()):
            if not key.is_file():
                raise HTTPException(422,"参考素材缺失，请重新上传")
        files["2"]=folder/"pose.png"
        ImageOps.fit(photo(p.pose_image),size,method=Image.Resampling.LANCZOS).save(files["2"])
    else:
        border=padding(draft.size,p.engine)
        if any(border):
            draft=ImageOps.expand(draft,border,fill=(128,128,128))
            mask=ImageOps.expand(mask,border,fill=0)
        if p.engine!="runninghub":
            size=draft.size
        files={"1":folder/"source.png","2":folder/"mask.png"}
        draft.resize(size,Image.Resampling.LANCZOS).save(files["1"])
        mask.resize(size,Image.Resampling.NEAREST).save(files["2"])
    return nodes,files


def bindings(nodes):
    editable={"11":["text"],"12":["text"],"21":["weight"],"23":["weight"],"24":["weight"],
              "25":["width","height"],"28":["strength"],"29":["width","height"],
              "40":["seed","steps","cfg","denoise"]}
    return [RunningHubNodeBinding(node_id=k,field_name=field,source="literal",literal_value=nodes[k]["inputs"][field])
            for k in editable if k in nodes for field in editable[k]]


_full_size_busy = Lock()


@router.post("/full-size")
def full_size(file: UploadFile, light: float = Form(1, ge=.5, le=1.5),
              contrast: float = Form(1, ge=.5, le=1.5), color: float = Form(1, ge=0, le=2),
              detail: float = Form(1, ge=0, le=2), skin: float = Form(0, ge=0, le=1)):
    """Apply the simple editor recipe to the original without creating a library entry."""
    if not _full_size_busy.acquire(False):
        raise HTTPException(409, "本机正在导出原尺寸照片，请稍后重试")
    try:
        image, state = render_original(file, light, contrast, color, detail, skin)
        headers = {"Cache-Control": "no-store", "Content-Disposition": 'attachment; filename="retouched.png"'}
        if skin:
            headers["X-Skin"] = state
        buf = io.BytesIO()
        image.save(buf, "PNG", compress_level=3)
        return Response(buf.getvalue(), media_type="image/png", headers=headers)
    finally:
        _full_size_busy.release()


def render_original(file, light, contrast, color, detail, skin):
    data = file.file.read(20 * 1024**2 + 1)
    if len(data) > 20 * 1024**2:
        raise HTTPException(413, "单张图片上限 20 MB")
    image = series.decode(data, full_size=True)
    if max(image.size) > 16384:
        raise HTTPException(413, "原尺寸导出长边上限 16384 像素")
    state = "off"
    if skin:
        from .portrait import refine
        image, level = refine(image, skin)
        state = "applied" if level is not None else "skipped"
    return adjust(image, light, contrast, color, detail), state


@router.post("/full-batch")
def full_batch(files: list[UploadFile], delivery: bool = Form(False), light: float = Form(1, ge=.5, le=1.5),
               contrast: float = Form(1, ge=.5, le=1.5), color: float = Form(1, ge=0, le=2),
               detail: float = Form(1, ge=0, le=2), skin: float = Form(0, ge=0, le=1)):
    if not 1 <= len(files) <= 10 or sum(f.size or 0 for f in files) > 80*1024**2:
        raise HTTPException(413, "每批最多 10 张，总计不超过 80 MB")
    if not _full_size_busy.acquire(False):
        raise HTTPException(409, "本机正在导出原尺寸照片，请稍后重试")
    try:
        return batch_archive(files, light, contrast, color, detail, skin, delivery)
    except OSError as exc:
        raise HTTPException(507, "无法写入批量成片，请检查临时目录可用空间") from exc
    finally:
        _full_size_busy.release()


def batch_archive(files, light, contrast, color, detail, skin, delivery):
    tmp = TemporaryFile()
    rows = []
    done = 0
    try:
        with zipfile.ZipFile(tmp, "w") as archive:
            for i, file in enumerate(files, 1):
                row = {"序号": i, "原文件": (file.filename or "").replace(chr(92), "/").split("/")[-1]}
                rows.append(row)
                try:
                    image, state = render_original(file, light, contrast, color, detail, skin)
                except HTTPException as exc:
                    if delivery:
                        raise HTTPException(422, f"第 {i} 张无法处理，未生成交付包。请核对原片或选择内部核对包。") from exc
                    row["失败原因"] = exc.detail
                    continue
                filename = f"{i:03d}.png"
                with archive.open(filename, "w") as dest:
                    image.save(dest, "PNG", compress_level=3)
                row.update({"成片": filename, "尺寸": list(image.size),
                            "肤质": {"applied":"已应用", "off":"关闭", "skipped":"未识别清晰单人脸，已跳过"}[state]})
                del image
                done += 1
            if not done:
                raise HTTPException(422, "没有可导出的照片。"+rows[0]["失败原因"])
            report = {"成功":done, "失败":len(files)-done, "明细":rows,
                      "参数":dict(light=light, contrast=contrast, color=color, detail=detail, skin=skin)}
            if not delivery:
                archive.writestr("report.json", json.dumps(report, ensure_ascii=False, indent=2))
        tmp.seek(0)
        filename = "studio-delivery.zip" if delivery else "studio-local.zip"
        return StreamingResponse(iter(lambda: tmp.read(1024*1024), b""), media_type="application/zip",
            headers={"Cache-Control":"no-store", "X-Completed":str(done),
                     "Content-Disposition":f'attachment; filename="{filename}"'},
            background=BackgroundTask(tmp.close))
    except BaseException:
        tmp.close()
        raise


@router.post("/draft")
def draft_view(p:Plan):
    feedback = {}
    draft,mask=prepare(p, feedback)
    if p.mode=="auto":
        draft=ImageOps.fit(draft,SIZES[p.ratio])
    elif p.human:
        draft=ImageOps.fit(photo(p.pose_image),SIZES[p.ratio])
    buf=io.BytesIO()
    draft.save(buf,"PNG")
    return Response(buf.getvalue(), media_type="image/png", headers=feedback)


def recent(limit=40):
    directory=series.config.data_dir / "series"
    result=[]
    for file in sorted(directory.glob("*.json"), key=lambda f:f.stat().st_mtime_ns, reverse=True):
        try:
            entry=json.loads(file.read_text("utf8"))
        except (OSError, ValueError):
            continue
        if entry.get("action") not in ("directed","local"):
            continue
        result.append({**{k:entry.get(k) for k in ("id","width","height","model","action")},
                       "source_id":entry["plan"].get("source"),
                       "mix_id":(entry["plan"].get("mix") or {}).get("template_id"),
                       "template_id":entry["plan"].get("template_id","")})
        if len(result)>=limit:
            break
    return result


@router.get("/history")
def history():
    return {"items":recent()}


@router.get("/result/{key}")
def result_detail(key:series.Id):
    entry=series.read(key)
    if entry["action"] not in ("directed","local"):
        raise HTTPException(404,"未找到成片")
    settings=db.get_effective_settings()
    return {
        "pipeline":entry.get("pipeline"), "run_id":entry.get("run_id"),
        "plan":entry["plan"],
        "qa":audit(key),
        "default_watermark":settings.get("watermark_text","AI 视觉工坊 · 样片预览"),
    }


@router.get("/result/{key}/watermark")
def result_watermark(
    key: series.Id,
    text: str = "",
    style: Literal["diagonal", "corner", "frame"] = "diagonal",
    opacity: float = 0.32,
):
    entry = series.read(key)
    if entry["action"] not in ("directed", "local"):
        raise HTTPException(404, "未找到成片")
    settings = db.get_effective_settings()
    wm_text = text.strip() or settings.get("watermark_text", "").strip() or "AI 视觉工坊 · 样片预览"
    data = render_watermarked_bytes(series.path(key), wm_text, style=style, opacity=opacity)
    return Response(data, media_type="image/jpeg")


@router.get("/result/{key}/compare")
def result_compare(
    key: series.Id,
    mode: Literal["side_by_side", "xhs_cover"] = "side_by_side",
):
    entry = series.read(key)
    if entry["action"] not in ("directed", "local"):
        raise HTTPException(404, "未找到成片")
    p = Plan(**entry["plan"])
    original_path = series.path(p.source)
    if not original_path.is_file():
        raise HTTPException(404, "原图已缺失，无法生成对比图")
    t = templates.get(p.template_id)
    label_right = t.name if t else "AI 成片"
    headline = (t.viral_hook if t and t.viral_hook else f"{label_right} · 前后真实质感对比")
    code_label = t.code if t else ""
    data = render_compare_bytes(
        original_path,
        series.path(key),
        mode=mode,
        label_right=label_right,
        headline=headline,
        code_label=code_label,
    )
    return Response(data, media_type="image/jpeg")


def audit(key):
    entry=series.read(key)
    p=Plan(**entry["plan"])
    stats={"width":entry["width"],"height":entry["height"],"protected":0,"changed_protected":0}
    original_path=series.path(p.source)
    stats.update(photo_review(series.path(key),original_path if original_path.is_file() else None))
    t=templates.get(p.template_id)
    stats["preset"]=t.name if t else "自然优化"
    if p.mix:
        other=templates.get(p.mix.template_id)
        stats["preset"]+=" + "+(other.name if other else p.mix.template_id)
        stats["mix"]={"aspects":[ASPECTS[k] for k in p.mix.aspects],"strength":STRENGTH[p.mix.strength]}
    if p.product:
        stats["check"]="放大核对商品边缘、标签文字和接触阴影。"
    elif p.mask:
        stats["check"]="对比原图，检查涂抹边缘的颜色与纹理是否自然。"
    elif t and t.code.startswith("U"):
        stats["check"]="对比原图，检查毛色、斑纹和眼睛。"
    elif p.flow=="product":
        stats["check"]="对比原图，核对主体的颜色、比例与材质。"
    elif t or p.pose_image:
        stats["check"]="对比原图，核对五官、手指以及服装细节。"
    else:
        stats["check"]="放大检查主体纹理和边缘，确认保留了需要的细节。"
    if not original_path.is_file() or (p.mask and not series.path(p.mask).is_file()):
        stats["tips"].append("原图或选区缺失，无法核对保护区域。")
        return stats
    if not p.mask or p.human:
        return stats
    with Image.open(series.path(p.mask)) as mask:
        locked=mask.convert("L").point(lambda x:255 if x==(255 if p.product else 0) else 0)
    original=photo(p.source)
    output=photo(key)
    if original.size!=output.size:
        raise ValueError("成片尺寸与原图不符")
    diff=ImageChops.difference(original,output)
    r,g,b=diff.split()
    changed=ImageChops.lighter(ImageChops.lighter(r,g),b).point(lambda x:255 if x else 0)
    stats.update(protected=locked.histogram()[255],
                 changed_protected=ImageChops.multiply(changed,locked).histogram()[255],
                 changed_total=changed.histogram()[255])
    check_selection(original, output, locked, stats)
    return stats


@router.post("/pack")
def package(p:Plan):
    return make_package(p)


def make_package(p, pipeline=None):
    draft,mask=prepare(p)
    buf=io.BytesIO()
    with TemporaryDirectory() as temp, zipfile.ZipFile(buf,"w",zipfile.ZIP_DEFLATED) as z:
        nodes,files=assets(p,Path(temp),draft,mask)
        z.writestr("recipe.json",p.model_dump_json(indent=2))
        if pipeline:
            z.writestr("pipeline.json",json.dumps(pipeline))
        z.writestr("prompt.txt",p.prompt())
        if p.engine=="runninghub":
            z.writestr(graph_id(p.flow,p.mode)+".json",json.dumps(nodes,ensure_ascii=False,indent=2))
        if nodes:
            for k,file in files.items():
                z.write(file,"input/"+nodes[k]["inputs"]["image"])
        for field in ("source","mask","pose_image","outfit_image","scene_image"):
            key=getattr(p,field)
            if key:
                z.write(series.path(key),f"original/{field}.png")
    return Response(buf.getvalue(),media_type="application/zip")


@router.post("/unpack")
def unpack(file:UploadFile):
    # Only read the named assets. Never extract arbitrary paths, graphs or scripts.
    try:
        with zipfile.ZipFile(file.file) as archive:
            def member(name,limit):
                if archive.getinfo(name).file_size>limit:
                    raise HTTPException(413,"备份文件超过大小限制")
                return archive.read(name)

            p=Plan.model_validate_json(member("recipe.json",100000))
            for field in ("source","mask","pose_image","outfit_image","scene_image"):
                if not getattr(p,field):
                    continue
                image=series.decode(member("original/"+field+".png",32*1024**2))
                if field=="mask":
                    image=image.convert("L")
                saved=series.save(image,action="mask" if field=="mask" else "source")
                setattr(p,field,saved["id"])
            # Imported archives must never select a remote workflow on the user's behalf.
            p.workflow_id=""
            if not templates.get(p.template_id):
                p.template_id=""
            return p
    except (KeyError, ValueError, RuntimeError, OSError, zipfile.BadZipFile) as exc:
        raise HTTPException(422,"备份损坏或缺少本工作台的配方与原图") from exc


@router.post("/local")
def local(p:Plan):
    if p.human or p.mode=="auto":
        raise HTTPException(422,"整图创作需要生成引擎，局部调色可以在本机保存")
    image,_=prepare(p)
    return series.save(image,action="local",plan=p.model_dump(),parent=p.source,mask=p.mask)


def finish(p, draft, mask, data, model, task, cost=0, action="directed"):
    image=series.decode_result(data)
    if mask is not None:
        left,top,right,bottom=padding(draft.size,p.engine)
        if any((left,top,right,bottom)):
            sx=image.width/(draft.width+left+right)
            sy=image.height/(draft.height+top+bottom)
            image=image.crop((round(left*sx),round(top*sy),image.width-round(right*sx),image.height-round(bottom*sy)))
        image=image.resize(draft.size,Image.Resampling.LANCZOS)
        image=Image.composite(image,draft,mask.point(lambda x:round(x*p.blend)))
    else:
        a,b=map(int,p.ratio.split(":"))
        unit=max(1,min(image.width//a,image.height//b))
        image=ImageOps.fit(image,(a*unit,b*unit),method=Image.Resampling.LANCZOS)
    return series.save(image,action=action,cost_usd=cost,plan=p.model_dump(),parent=p.source,mask=p.mask,
                       prompt=p.prompt(),model=model,task=task)


def reuse(p,settings):
    """Use prior completed jobs only. No retries or surprise duplicate requests."""
    if p.engine == "mock":
        return None
    for item in recent(80):
        if item["action"]!="directed":
            continue
        result=series.read(item["id"])
        if result.get("pipeline") or {"warmth":0,"quick":False,"keep":[],"mix":None,"retouch":"","skin":0,"apparel_mode":"classic","apparel_focus":"balanced",**result["plan"]}!=p.model_dump() or not series.path(item["id"]).is_file():
            continue
        if p.engine=="openai_gpt" and result.get("model")!=settings.get("openai_image_model"):
            continue
        if p.engine=="seedream" and result.get("model")!=settings.get("seedream_model"):
            continue
        if p.engine=="gemini" and result.get("model")!=settings.get("gemini_image_model"):
            continue
        if p.engine=="qwen_wan" and result.get("model")!=settings.get("dashscope_image_model"):
            continue
        if p.engine=="flux_fal" and result.get("model")!=settings.get("fal_flux_endpoint"):
            continue
        return {**result,"reused":True}


# Multi-slot concurrency (deduplicates identical concurrent plans instead of blocking all users)
pipeline_tasks: dict[str, asyncio.Task] = {}
_active_plans: set[str] = set()
_render_semaphore_size = 0
_render_semaphore: asyncio.Semaphore | None = None
inflight = asyncio.Lock()  # retained for backwards compatibility if referenced externally


def _get_semaphore() -> asyncio.Semaphore:
    global _render_semaphore, _render_semaphore_size
    settings = db.get_effective_settings()
    try:
        desired = max(1, min(8, int(settings.get("max_concurrency") or 3)))
    except ValueError:
        desired = 3
    if _render_semaphore is None or (_render_semaphore_size != desired and not _active_plans):
        _render_semaphore = asyncio.Semaphore(desired)
        _render_semaphore_size = desired
    return _render_semaphore


def active_render_count() -> int:
    return len(_active_plans)


_render_state={
    "active": False,
    "active_count": 0,
    "stage": "idle",
    "label": "",
    "percent": 0,
    "started_at": 0.0,
    "engine": "",
    "source": "",
}


def _set_progress(stage: str, label: str, percent: int, active: bool = True, engine: str | None = None, source: str | None = None):
    _render_state["active"] = active or bool(_active_plans)
    _render_state["active_count"] = len(_active_plans)
    _render_state["stage"] = stage
    _render_state["label"] = label
    _render_state["percent"] = percent
    if engine is not None:
        _render_state["engine"] = engine
    if source is not None:
        _render_state["source"] = source


@router.get("/progress")
def render_progress():
    elapsed = int((time.time() - _render_state["started_at"]) * 1000) if _render_state["active"] and _render_state["started_at"] else 0
    return {**_render_state, "active_count": len(_active_plans), "elapsed_ms": elapsed}


@router.post("/render")
async def render(p:Plan):
    if pipeline_tasks or inflight.locked():
        raise HTTPException(409, "工作流正在运行，请等待完成后再提交")
    plan_sig = hashlib.sha256(p.model_dump_json().encode("utf-8")).hexdigest()[:16]
    if plan_sig in _active_plans:
        raise HTTPException(409,"相同原图与参数正在生成中，请勿重复提交")
    sem = _get_semaphore()
    if sem.locked():
        raise HTTPException(409,"当前并发槽位已满，请等待一张完成后再试")
    _active_plans.add(plan_sig)
    try:
        async with sem:
            _render_state["started_at"] = time.time()
            _set_progress("preparing", "正在准备素材与保护区…", 12, active=True, engine=p.engine, source=p.source)
            try:
                res = await render_one(p)
                _set_progress("done", "生图完成，正在载入对比视图…", 100, active=False)
                return res
            except Exception:
                _set_progress("error", "生成未完成", 0, active=False)
                raise
    finally:
        _active_plans.discard(plan_sig)
        _render_state["active"] = bool(_active_plans)
        _render_state["active_count"] = len(_active_plans)


async def render_one(p:Plan, *, intermediate=False):
    settings=db.get_effective_settings()
    cached=None if intermediate else await run_in_threadpool(reuse,p,settings)
    if cached:
        return cached
    tpl=templates.get(p.template_id or series.FLOWS[p.flow][0])
    if tpl is None:
        raise HTTPException(422,"模板已移除，请重新选择")
    tpl=tpl.model_copy(deep=True)
    if p.engine=="runninghub":
        if not p.workflow_id:
            raise HTTPException(422,"请填写与当前节点图对应的云端工作流 ID")
        tpl.runninghub=RunningHubConfig(workflow_id=p.workflow_id)
    provider=get_provider(p.engine)
    if not provider.is_configured(settings,tpl):
        raise HTTPException(409,"请先在引擎与设置配置 API 密钥")
    if p.quick and (p.engine=="runninghub" or p.pose_image or p.outfit_image or p.scene_image):
        raise HTTPException(422,"单图模式仅支持一张原照和图片 API")
    whole = p.mode=="auto" or p.human
    if not p.quick and not whole and not p.mask:
        raise HTTPException(422,"提交前请先画出修改范围或商品保护区")
    if not whole and not p.blend:
        raise HTTPException(422,"AI 混合比例为零，请使用本地保存")
    single=p.quick and not p.mask
    if single:
        draft,mask=await run_in_threadpool(photo,p.source),None
    else:
        draft,mask=await run_in_threadpool(prepare,p)
    with TemporaryDirectory() as temp:
        if single:
            files={"1":series.path(p.source)}
        else:
            nodes,files=await run_in_threadpool(assets,p,Path(temp),draft,mask)
        ratio=p.ratio if whole or single else edit_ratio(draft.size)
        req=ProviderRequest(files["1"],p.prompt(),tpl,p.quality,ratio,p.seed,settings)
        if p.engine=="runninghub":
            req.graph_images=files
            tpl.runninghub.bindings=bindings(nodes)
        elif not single and not whole and p.engine in ("openai_gpt", "flux_fal", "gemini", "qwen_wan"):
            req.mask_path=files["2"]
        else:
            req.extra_image_paths=list(files.values())[1:]
        t0 = time.perf_counter()
        try:
            _set_progress("calling_provider", "正在云端模型推理渲染中…", 42, active=True)
            result=await provider.run(req)
        except Exception as exc:
            # Record ONLY sanitized category + HTTP status code (never raw upstream text or secrets)
            err_cat, http_status = classify_error(exc)
            record_event(
                provider=p.engine,
                model="",
                stage="quick" if p.quick else "director",
                ok=False,
                http_status=http_status,
                error_category=err_cat,
                latency_ms=int((time.perf_counter() - t0) * 1000),
            )
            reason = str(exc).lower()
            if any(flag in reason for flag in ("authenticationerror","key status is not active","http 401","http 403")):
                raise HTTPException(502, "模型通道鉴权失败，请核对密钥状态、模型权限和服务商通道。未自动重试。") from exc
            if "http 429" in reason:
                raise HTTPException(502, "模型通道限流或额度不足，请核对账户。未自动重试。") from exc
            raise HTTPException(502, "生成请求未完成，请检查云端任务记录、工作流 ID 或模型权限。未自动重试或切换引擎。") from exc
        _set_progress("finishing", "正在检查并保存成片…", 84, active=True)
        try:
            saved = await run_in_threadpool(finish, p, draft, mask, result.image_bytes, result.model,
                                            result.remote_task_id, result.cost_usd,
                                            "stage" if intermediate else "directed")
        except (HTTPException, OSError, ValueError) as exc:
            storage = isinstance(exc, OSError)
            message = ("本机保存失败，请检查磁盘空间和权限，重试前核对云端扣费。" if storage
                       else "模型返回的图片无效，请先核对云端任务和扣费。")
            record_event(provider=p.engine, model=result.model, stage="quick" if p.quick else "director",
                         ok=False, error_category="storage" if storage else "invalid_image",
                         latency_ms=int((time.perf_counter()-t0)*1000), summary=message)
            raise HTTPException(507 if storage else 502, message) from exc
        record_event(
            provider=p.engine,
            model=result.model,
            stage="quick" if p.quick else "director",
            ok=True,
            http_status=200,
            latency_ms=int((time.perf_counter() - t0) * 1000),
            summary="单图生成完成",
        )
        return saved
