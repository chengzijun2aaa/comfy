"""One source, one preset, one output. No provider calls until the explicit run."""
import json
from typing import Literal

from fastapi import APIRouter, HTTPException
from PIL import Image, ImageChops, ImageDraw, ImageFilter
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.concurrency import run_in_threadpool

from . import director, series
from .config import PROVIDER_SHORT_LABELS, config
from .database import db
from .providers import is_valid_provider_id, provider_status_list
from .templates import FEATURED_CODES, MACRO_CATEGORIES, macro_category_for, templates

router = APIRouter(prefix="/api/quick")

GROUPS = {
    "S": "白棚棚拍", "Q": "写真", "D": "日常街拍", "T": "旅行", "J": "职业形象", "M": "男生写真",
    "W": "情侣婚礼", "A": "古风汉服", "F": "胶片氛围", "N": "自然修图", "G": "商品主图",
    "Y": "美食探店", "I": "空间民宿", "U": "宠物", "Z": "纪念日", "C": "COS", "V": "场景特效",
}
FEATURED = list(FEATURED_CODES)
ALIASES = {
    "S": "白棚 无影墙 纯白 影棚 棚拍 极简 海马体 证件照 Lookbook 商业影棚",
    "N": "修脸 磨皮 补光 美颜 皮肤 清晰 修复", "Q": "人像 女生 女人 个人 头像 棚拍 莫奈花园 千金 女团 破碎感 爆款",
    "D": "小红书 街头 生活 网红 甜妹", "J": "简历 职场 证件 头像 西装 商务 天真蓝 海马体 创始人",
    "T": "旅游 旅拍 风景 度假 日照金山 橘子海", "M": "男士 男人 男友 白棚 撕拉片 少年感", "W": "结婚 婚纱 双人 领证 情侣",
    "G": "商业 电商 产品 带货 白底图 静物 白棚 大理石 美妆", "Y": "餐饮 菜品 咖啡 饮料",
    "I": "房间 室内 装修 建筑 酒店", "U": "小猫 小狗 萌宠 动物",
    "Z": "合照 合影 节日 生日 毕业", "A": "新中式 国风 古装 唐风 宋制 旗袍 民国",
    "F": "复古 调色 氛围感 撕拉片 拍立得 闪光灯 胶片", "C": "cosplay 二次元 漫展 白棚 民俗", "V": "特效 电影 仙女棒 蓝色时刻 丁达尔 樱花",
}

QUICK_ENGINE_PRIORITY = ("openai_gpt", "gemini", "flux_fal", "seedream", "qwen_wan", "custom_api")


def group(t):
    if t.subcategory.startswith("easy_"):
        return t.code[0]
    if t.code.startswith("S") or (t.subcategory == "white_studio" and not t.code.startswith("M")):
        return "S"
    if t.code in ("M07", "M08"):
        return "M"
    if t.code in ("J07", "J08"):
        return "J"
    if t.code in ("G07", "G08"):
        return "G"
    if t.code in ("H11", "H12"):
        return "F"
    if t.code in ("H13", "H17"):
        return "A"
    if t.code in ("H14", "H15", "H16", "H18", "H19", "H20"):
        return "Q"
    if t.code == "L03":
        return "I"
    if t.code in ("H03", "E04"):
        return "G"
    if t.code == "H02":
        return "C"
    if t.code in ("B03", "B04"):
        return "W"
    if t.code in ("P01", "P02", "P03", "P04"):
        return "F"
    if t.code in ("P08", "P09", "B02", "R08") or t.code.startswith("K"):
        return "D"
    return {
        "commercial_portrait": "J", "portrait": "N", "ecommerce": "G", "food": "Y",
        "local_biz": "Y", "interior": "I", "cosplay": "C", "scene_vfx": "V",
    }.get(t.category, "Q")


def load_template_sample_urls() -> dict[str, str]:
    mapping: dict[str, str] = {"easy_u03": "/static/samples/chelsea-openai_gpt.webp"}
    meta_file = config.data_dir / "template_samples" / "index.json"
    if meta_file.is_file():
        try:
            raw = json.loads(meta_file.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for tid, filename in raw.items():
                    if isinstance(filename, str) and (config.data_dir / "template_samples" / filename).is_file():
                        mapping[tid] = f"/api/templates/{tid}/sample"
        except (OSError, ValueError):
            pass
    return mapping


def item(t, sample_urls: dict[str, str] | None = None):
    k = group(t)
    macro_id, macro_label = macro_category_for(t)
    sample_url = (sample_urls or {}).get(t.id, "")
    return dict(
        id=t.id,
        code=t.code,
        name=t.name,
        group=k,
        macro=macro_id,
        macro_label=macro_label,
        featured=t.code in FEATURED,
        sample_url=sample_url,
        price_cny=t.suggested_price_cny,
        summary=t.description.split("。")[0][:54],
        keywords=" ".join(t.tags + [ALIASES.get(k, ""), macro_label]),
        ratio=director.preset(t)["ratio"],
        new=t.subcategory.startswith("easy_"),
        apparel_studio=t.code=="E04",
    )


@router.get("/catalog")
def catalog():
    settings = db.get_effective_settings()
    statuses = [
        p for p in provider_status_list(settings, include_custom_channels=True)
        if p["id"] != "runninghub"
    ]
    engine_list = [
        {
            "id": str(p["id"]),
            "label": PROVIDER_SHORT_LABELS.get(str(p["id"]), str(p["label"])),
            "full_label": str(p["label"]),
            "configured": bool(p["configured"]),
            "is_custom": bool(p.get("is_custom")),
        }
        for p in statuses
    ]
    configured_ids = [e["id"] for e in engine_list if e["configured"] and e["id"] != "mock"]
    default_pref = settings.get("default_provider", "")
    if default_pref in configured_ids:
        engine = default_pref
    else:
        engine = next((k for k in QUICK_ENGINE_PRIORITY if k in configured_ids), configured_ids[0] if configured_ids else None)

    sample_urls = load_template_sample_urls()
    return {
        "items": [item(t, sample_urls) for t in templates.list_all()],
        "groups": dict(GROUPS),
        "macros": MACRO_CATEGORIES,
        "featured": FEATURED,
        "engine": engine,
        "engines": engine_list,
    }


RETOUCH_LEVELS = {
    "none": "",
    "natural": "人像自然提气色精修：柔和去除面部暗沉发黄与多余油光，肤色均匀透亮显白净，自然淡化黑眼圈、痘印与深法令纹，保留真实皮肤毛孔与本人辨识度，杜绝塑料磨皮。",
    "polished": "人像精致上镜精修：提亮肤色去黄气呈现清透好气色，适度收紧下颌线与脸颊轮廓、自然淡化双下巴，轻度优化体态显瘦挺拔，提升发顶蓬松度（高颅顶）并加清透伪素颜淡妆，在保持一眼认出是本人的前提下显著提升上镜颜值，杜绝假面网红脸。",
    "glam": "商业杂志级高定上镜精修：打造白皙通透奶油好肤质、明显紧致瘦脸与清晰下颌线、体态显瘦拉长比例、修饰副乳与斜方肌、精致清透眼妆唇妆与立体高光，大幅提升整体美感与气场，同时保留本人核心五官神韵，绝不换脸或塑料磨皮。",
}
RETOUCH_TAGS = {
    "brighten": "去除面部暗黄与菜色，肤色匀净提亮、清透白净有血色",
    "slim_face": "适度瘦脸收紧下颌线与脸颊轮廓，自然淡化双下巴（避免锥子脸畸变）",
    "slim_body": "轻度显瘦优化身形比例，自然收腰、瘦手臂与修饰斜方肌，体态舒展挺拔",
    "clean_skin": "细腻去除痘印、斑点、红血丝与油光，自然淡化黑眼圈、泪沟和法令纹",
    "makeup": "增添高级清透伪素颜淡妆、自然提气色唇色与灵动眼神光",
    "hair_volume": "适度提升发顶蓬松度（高颅顶显脸小），抚平毛躁碎发",
}


def build_retouch_prompt(level: str, tags: list[str]) -> str:
    parts = []
    if level in RETOUCH_LEVELS and RETOUCH_LEVELS[level]:
        parts.append(RETOUCH_LEVELS[level])
    tag_texts = [RETOUCH_TAGS[k] for k in dict.fromkeys(tags) if k in RETOUCH_TAGS]
    if tag_texts:
        parts.append("重点精修项：" + "；".join(tag_texts) + "。")
    return "".join(parts)


APPAREL_FOCUS = {
    "balanced": "",
    "face": "脸颊与鼻翼保留不同的细微毛孔和色泽，眼下有自然浅阴影，发际线有细碎胎毛。避免统一磨皮、玻璃眼珠、假发片和刻意添加噪点。",
    "fabric": "按参考区分哑光织物、皮革和五金的反射范围。若有手套，指节弯曲处保留压褶，黑色暗部仍可辨别纹理。人物和服装共用同一主光与柔和阴影。",
    "fit": "肩胯自然错落，膝踝承重合理，衣长相对于腰线和膝盖的位置遵循原款。裙摆随重力垂落，避免腰肢过细、腿部拉长或裙撑悬浮。",
    "product": "优先从原商品图核对领型、腰线、下摆轮廓、分层、刺绣与印花落点、配色和扣件数量。模特正面站立，手臂略离躯干，发丝放在肩后，不遮挡服饰细节。",
}


class QuickRun(BaseModel):
    model_config = ConfigDict(extra="forbid")
    template_id: str
    source: series.Id
    engine: str
    keep_pose: bool = True
    apparel_mode: Literal["classic","studio"] = "classic"
    apparel_focus: director.ApparelFocus = "balanced"
    extra: series.Text = ""
    retouch_level: Literal["none", "natural", "polished", "glam"] = "natural"
    retouch_tags: list[Literal["brighten", "slim_face", "slim_body", "clean_skin", "makeup", "hair_volume"]] = Field(default_factory=list, max_length=6)

    @field_validator("engine")
    @classmethod
    def check_engine(cls, v: str) -> str:
        if v == "runninghub" or not is_valid_provider_id(v):
            raise ValueError("一键出图仅支持云端图片 API、自定义渠道或本地 Mock 演示引擎")
        return v


def product_mask(source):
    """Keep an isolated subject only if the border is a uniform, light backdrop."""
    photo = director.photo(source)
    small = photo.copy()
    small.thumbnail((960, 960))
    w, h = small.size
    if min(w, h) < 64:
        return None
    corners = [small.getpixel(pt) for pt in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1))]
    background = tuple(sum(samples) // 4 for samples in zip(*corners))
    if min(background) < 180 or max(abs(c[i] - background[i]) for c in corners for i in range(3)) > 16:
        return None
    r, g, b = ImageChops.difference(small, Image.new("RGB", small.size, background)).split()
    selection = ImageChops.lighter(r, ImageChops.lighter(g, b)).point(lambda v: 255 if v > 26 else 0)
    for point in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)):
        if selection.getpixel(point) == 0:
            ImageDraw.floodfill(selection, point, 100)
    selection = selection.point(lambda v: 0 if v == 100 else 255)
    box = selection.getbbox()
    if not box or box[0] < 2 or box[1] < 2 or box[2] > w - 2 or box[3] > h - 2:
        return None
    if not .035 < selection.histogram()[255] / (w * h) < .84:
        return None
    return selection.resize(photo.size, Image.Resampling.NEAREST).filter(ImageFilter.MaxFilter(3))


def make_plan(req):
    t = templates.get(req.template_id)
    if t is None:
        raise HTTPException(404, "模板不存在，请刷新后重新选择")
    if series.read(req.source)["action"] == "mask":
        raise HTTPException(422, "请选择一张照片")
    params = director.preset(t)
    k = group(t)
    person = k not in ("I", "G", "Y", "U")
    if person:
        retouch_text = build_retouch_prompt(req.retouch_level, req.retouch_tags)
        if retouch_text:
            rules = "以原照为唯一人物参考，保留人数、本人核心五官神韵与身份辨识度（一眼认出是本人，不换脸），只出现原有真人，镜中反射不要变成第二个人。" + retouch_text
        else:
            rules = "以原照为唯一人物参考，保留人数、五官比例、年龄、发际线、肤色与身份特征。只出现原有真人，镜中反射不要变成第二个人。"
        pose = (
            "优先保留原照姿态、表情、头部角度和原穿搭，忽略模板中冲突的姿势与服装要求。"
            if req.keep_pose
            else "依模板安排自然动作与服装，避免遮脸，手指完整。"
        )
    else:
        rules = {
            "I": "保留房间布局、设施和实际尺度。", "G": "严格保留原商品轮廓、颜色、印刷与商标细节。",
            "U": "保留动物数量、瞳色、耳形、毛色与独有斑纹，不增加人物。",
            "Y": "忠于原有食材、份量和摆盘，保留器皿与餐具。",
        }[k]
        pose = "保留原主体与视角，按场景调整光线，避免裁掉主体。"
    if req.apparel_focus != "balanced" and req.apparel_mode != "studio":
        raise HTTPException(422, "请先选择真人棚拍模式")
    if req.apparel_mode == "studio":
        if t.code != "E04":
            raise HTTPException(422, "真人棚拍仅适用于 E04 服装上身")
        # Compose from the single original. A product mask would freeze the mannequin.
        rules = "商品还原优先于人物造型和补充要求，原图只作为服饰依据。"
        params["scene"] = "真人棚拍，素净中性背景，服装颜色以原图为准"
        params["style"] = (
            "忠实保留原有色块边界、版型、衣长、腰线、领袖剪裁、层叠顺序、织纹、走线、"
            "刺绣和印花位置比例、文字及五金数量形状。只允许穿着产生的自然褶皱与透视变化。"
            "若有裙摆，按原有长度和面料重量自然垂落，不夸大蓬度；若有手套，保留原材质、"
            "指节弯折和接缝，反光符合材质。不要凭空增加手套、首饰或其他商品。\n"
            + t.realism_suffix
        )
        pose = ("平视全身商品照，镜头约在成人腰胸高度，保持水平，后退使用约 70mm 等效焦距。"
                "头顶和脚下各留约 10% 空间，完整呈现领口、双袖及下摆，避免广角拉腿与遮挡")
        if APPAREL_FOCUS[req.apparel_focus]:
            pose += "。本次重点要求：" + APPAREL_FOCUS[req.apparel_focus]
        params["negative"] = ("避免蜡像、塑料皮肤、磨皮美颜、夸大的眼睛和精修对称脸、整块假发、"
                              "动漫、游戏角色、CGI 渲染、塑胶布料、漂浮裙摆、错误关节和不一致的投影")
    elif t.code == "E04":
        pose = "用原图服装作为唯一商品参考，展示自然成年模特穿着效果，忠实还原衣饰图案和版型。"
    return director.Plan(
        template_id=t.id, source=req.source, flow=params["flow"], mode=params["mode"],
        engine=req.engine, quick=True, apparel_mode=req.apparel_mode, apparel_focus=req.apparel_focus,
        quality=params["quality"], ratio=params["ratio"],
        scene=params["scene"], style=params["style"], negative=params["negative"],
        framing=pose, notes=rules + req.extra,
    )


@router.post("/product-mask/{source}")
def product_selection(source: series.Id):
    for item_row in director.recent(80):
        previous = series.read(item_row["id"])["plan"]
        if previous.get("quick") and previous.get("source") == source and previous.get("mask"):
            return {"mask": previous["mask"]}
    mask = product_mask(source)
    return {"mask": series.save(mask, action="mask")["id"] if mask is not None else None}


def plan_with_protection(req):
    p = make_plan(req)
    if p.product:
        p.mask = product_selection(req.source)["mask"]
    return p


@router.post("/run")
async def run(req: QuickRun):
    plan = await run_in_threadpool(plan_with_protection, req)
    return await director.render(plan)
