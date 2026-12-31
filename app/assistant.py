"""Read-only photography planning. Rendering remains a separate operator action."""
import json
import re

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from .database import db
from .director import Plan, source_review

router = APIRouter()
LABELS = dict(light="亮度", contrast="对比度", color="饱和度", detail="锐度", warmth="冷暖")
RULES = {
    "light": ("提亮|亮一点|亮点|调亮|加亮|增亮|太暗|补光|提高曝光", "压暗|暗一点|暗点|调暗|太亮|降低曝光|降低亮度"),
    "contrast": ("通透|立体|增加对比|增强对比|提高对比", "柔和|降低对比|减弱对比|低对比"),
    "color": ("鲜艳|浓郁|增饱和|提高饱和|增加饱和", "清淡|低饱和|降饱和|降低饱和|淡一点|太艳|减饱和"),
    "detail": ("锐化|清晰|锐一点|增强细节|太糊", "柔焦|柔化|降低锐度|减少锐化"),
    "warmth": ("暖|偏黄一点|去蓝", "冷|清凉|去黄|去暖"),
}


class Request(BaseModel):
    plan: Plan
    text: str = Field(min_length=1, max_length=400)
    cloud: bool = False
    context: str = Field(default="", max_length=500)


class Advice(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    light: float = Field(0, ge=-.5, le=.5)
    contrast: float = Field(0, ge=-.5, le=.5)
    color: float = Field(0, ge=-1, le=1)
    detail: float = Field(0, ge=-1, le=1)
    warmth: float = Field(0, ge=-.25, le=.25)
    explanation: str = Field("", max_length=500)
    prompt: str = Field("", max_length=500)


def interpret(text, m):
    changes = {}
    creative = []
    for phrase in re.split(r"[，,。；;、\n]+|然后|同时", text):
        phrase = phrase.strip()
        if not phrase:
            continue
        if re.search("背景|衣服|换装|妆|头发|发丝|天空|祛痘|磨皮|五官|皮肤|肤色|瘦脸|人脸|去掉|移除|局部|海报|场景|发型|虚化|裁剪", phrase):
            creative.append(phrase)
            continue
        if re.search("不要|不想|别|不变|保持|不用|不调", phrase):
            continue
        if re.search("自动|自然优化|帮我修|一键|怎么修|建议", phrase):
            changes.update(light=max(-.12,min(.12,(128-m["brightness"])/400)),
                           contrast=-.04 if m["clipped_high_pct"]>10 else .04,
                           detail=.08 if m["sharpness"]<110 else 0,
                           color=-.06 if m["saturation_pct"]>55 else 0)
        if "黑白" in phrase:
            changes["color"] = -1
        if "日系" in phrase:
            changes.update(light=.08,contrast=-.07,color=-.12,warmth=.04)
        if "电影" in phrase:
            changes.update(contrast=.12,color=-.12,warmth=-.08)
        for key, patterns in RULES.items():
            match = re.search(rf"({patterns[1]})|({patterns[0]})", phrase)
            named = re.search(LABELS[key]+r"(?:度)?\s*(增加|提高|降低|减少|调低|调高|[+-])\s*(\d+)\s*[%％]", phrase)
            if not match and not named:
                continue
            if named:
                delta = int(named[2])/100 * (-1 if named[1] in ("降低","减少","调低","-") else 1)
            else:
                amount = re.match(r"(?:度)?\s*(\d+)\s*[%％]", phrase[match.end():])
                step = .04 if re.search("一点|稍|微|点",phrase) else .15 if "大幅" in phrase else .08
                delta = (int(amount[1])/100 if amount else step)*(-1 if match[1] else 1)
            changes[key] = delta
    if not changes and not creative:
        raise HTTPException(422,"没有识别到调整项。试试「提亮10%，降低饱和度5%」，或使用 AI 理解。")
    try:
        return Advice(**changes,prompt="，".join(creative))
    except ValueError as exc:
        raise HTTPException(422,"单次调整幅度过大，请减小百分比。") from exc


class RecipeAdvice(Advice):
    code: str = Field(max_length=30)
    enlarge: bool = False


async def reason(req, metrics, catalog=None):
    settings = db.get_effective_settings()
    key = settings.get("openai_api_key","").strip()
    if not key:
        raise HTTPException(409,"请先配置 OpenAI 兼容通道，或关闭 AI 理解使用本机指令。")
    url = (settings.get("openai_base_url") or "https://api.openai.com/v1").rstrip("/")
    model = settings.get("vision_qa_model") or "gpt-4.1-mini"
    system = ("你是摄影后期助手。只返回 JSON。根据指标和用户要求给出本轮增量，0.1表示增加10个百分点。"
              "可用键 light,contrast 范围±0.5，color,detail 范围±1，warmth 范围±0.25，正暖负冷。"
              "explanation 是简短中文摄影建议。prompt 仅用于需要图像模型的编辑，如换景、精修局部，"
              "合并上轮生成要求，保留未要求修改的主体。纯调色时 prompt 为空。不要声称看过原图。")
    if catalog:
        system += ("另返回 code，必须选择以下摄影预设的编号。仅需调色时仍返回参数增量和编号，"
                   "不改变场景。需要生成时 prompt 必须描述具体修改。仅在明确要求放大时返回 enlarge=true。"
                   +json.dumps(catalog,ensure_ascii=False))
    content = dict(request=req.text,previous=req.context,metrics=metrics,
                   current={k:getattr(req.plan,k) for k in LABELS})
    try:
        async with httpx.AsyncClient(timeout=35) as client:
            response = await client.post(url+"/chat/completions",headers={"Authorization":"Bearer "+key},
                json={"model":model,"response_format":{"type":"json_object"},"messages":[
                    {"role":"system","content":system},
                    {"role":"user","content":json.dumps(content,ensure_ascii=False)}]})
            response.raise_for_status()
            return (RecipeAdvice if catalog else Advice).model_validate_json(response.json()["choices"][0]["message"]["content"])
    except (httpx.HTTPError,ValueError,IndexError,TypeError,KeyError) as exc:
        raise HTTPException(502,"助手通道未返回有效方案，请检查兼容接口和视觉质检模型设置。未提交生图。") from exc


@router.post("/api/assistant/plan")
async def propose(req: Request):
    p = req.plan
    review = await run_in_threadpool(source_review,p.source)
    m = review["metrics"]
    advice = await reason(req,m) if req.cloud else interpret(req.text,m)
    values = {}
    for k in LABELS:
        field = Plan.model_fields[k]
        value = getattr(p,k)+getattr(advice,k)
        values[k] = round(max(field.metadata[0].ge,min(field.metadata[1].le,value)),2)
    values["color"] = 0 if "黑白" in req.text and not req.cloud and advice.color == -1 else values["color"]
    changes = [f"{label} {getattr(p,k):.0%} → {values[k]:.0%}" for k,label in LABELS.items() if getattr(p,k)!=values[k]]
    prompt = advice.prompt
    if not req.cloud and prompt:
        prompt = "，".join(filter(None,[req.context,prompt]))
    if len(prompt)>500:
        raise HTTPException(422,"生成要求太长，请重置后精简描述。")
    return dict(values=values,changes=changes,prompt=prompt or req.context,
                summary=advice.explanation or "。".join(review["tips"][:2]) or "曝光与清晰度未见明显异常。",
                metrics=m)

class AutoRequest(BaseModel):
    source: str = Field(pattern=r"^[a-f0-9]{32}$")
    text: str = Field(min_length=1,max_length=350)
    cloud: bool = False
    engine: str = Field(default="",max_length=100)


# Numbered styles are also available without a chat service.
LOOKS = [
    ("黑白","F03"),("电影|蓝调","F06"),("日系|日杂","F02"),("柔光|奶油","Q01"),
    ("白底|纯白商品","G07"),("珠宝","G03"),("商品|电商","G01"),("婚纱|婚礼","W01"),
    ("宠物|猫咪|狗狗","U03"),("证件|形象照","S05"),("职业|商务","B01"),
    ("复古|港风","F01"),("去黄","N03"),("夜景","N04"),("杂物","N05"),
    ("人像|写真","N01"),("清晰|自然|通透","N06")
]


def local_recipe(text, metrics, catalog):
    code = next((k for k in catalog if re.search(r"(?<![A-Z0-9])"+re.escape(k)+r"(?![A-Z0-9])",text.upper())),None)
    named = code or next((k for k,v in catalog.items() if v and v in text),None)
    code = named or next((k for pattern,k in LOOKS if re.search(pattern,text)),None)
    positive = re.sub(r"(?:不要|不改|不换|保持|保留|别)[^，,。；;]*","",text)
    generate = bool(named or re.search("换|替换|背景|婚纱|职业照|证件照|移除|杂物|磨皮|祛痘|换装|白底|海报|写真|水彩|动漫|去掉|改成|变成|棚拍|插画|西装",positive))
    enlarge = bool(re.search("放大|超分|2倍|两倍",positive))
    defaults = {"F03":"黑白","F06":"电影","F02":"日系","Q01":"柔和，提亮一点",
                "G01":"鲜艳，清晰","F01":"暖一点，降低饱和度","N06":"自然优化"}
    try:
        advice = interpret(text,metrics)
    except HTTPException as error:
        if not (code or generate or enlarge) or re.search(r"\d+\s*[%％]",text):
            raise error
        advice = Advice() if generate or enlarge else interpret(defaults.get(code,"自然优化"),metrics)
    if code in defaults and not generate and not re.search("不要|不想|别|不变",text):
        advice = advice.model_copy(update={**interpret(defaults[code],metrics).model_dump(exclude_unset=True),
                                          **advice.model_dump(exclude_unset=True)})
    if not generate and advice.prompt and not any(getattr(advice,k) for k in LABELS):
        generate=True
    return RecipeAdvice(**{**advice.model_dump(),"prompt":text if generate else ""},
                        code=code or "N06",enlarge=enlarge)


@router.post("/api/assistant/auto")
async def automatic(req: AutoRequest):
    from .director import catalog as directory
    from .production import Graph, Node
    text=req.text.strip()
    if not text:
        raise HTTPException(422,"请描述想要的效果")
    review=await run_in_threadpool(source_review,req.source)
    info=await run_in_threadpool(directory)
    styles={t["code"]:t for t in info["templates"]}
    names={k:v["name"] for k,v in styles.items()}
    base=Plan(source=req.source,flow="daily",mode="auto",engine="mock",ratio=review["ratio"])
    m=review["metrics"]
    if req.cloud:
        a=await reason(Request(plan=base,text=text,cloud=True),m,names)
    else:
        a=local_recipe(text,m,names)
    if a.code not in styles:
        raise HTTPException(422,"未找到匹配的预设，请换个说法")
    style=styles[a.code]
    nodes=[]
    steps=[]
    def add(kind,label,**kwargs):
        parent=nodes[-1].id if nodes else "source"
        nodes.append(Node(id=kind,kind=kind,inputs=[parent],**kwargs))
        steps.append(label)
    args=dict(source=req.source,flow=style["flow"],mode="auto",engine="mock",
              ratio=review["ratio"],notes=text,template_id=style["id"],quality="high")
    if a.prompt:
        available=[k for k,v in info["engines"].items() if v and k not in ("mock","runninghub")]
        if not available:
            raise HTTPException(409,"已匹配「"+style["name"]+"」。需要图片模型，请先配置生成引擎。仅调色可试「自然提亮，暖一点」。")
        if req.engine not in ("","mock") and req.engine not in available:
            raise HTTPException(409,"当前引擎不可用于自动生成，请在工作台选择已配置的图片 API。")
        engine=req.engine if req.engine in available else available[0]
        args.update(engine=engine,style=style["style"],scene=style["scene"],negative=style["negative"],
                    keep=style["keep"],notes=(text+"。"+a.prompt if a.prompt!=text else text)[:500])
        add("ai","生成场景与主体")
    if a.light or a.color or a.warmth or a.contrast:
        add("tone","调整光线和颜色",amount=1+a.light,contrast=1+a.contrast,
            color=1+a.color,warmth=a.warmth)
    if a.enlarge and max(m["width"],m["height"])<3072:
        add("resize","放大至最多 2 倍",amount=2)
    if a.detail:
        add("detail","调整细节",amount=1+a.detail)
    if not nodes:
        raise HTTPException(422,"没有可执行的调整，请说明亮度、风格或场景要求。")
    graph=Graph(plan=Plan(**args),nodes=nodes)
    label=next((e["label"] for e in info["engine_list"] if e["id"]==graph.plan.engine),"")
    return dict(graph=graph.model_dump(),title=a.code+" · "+style["name"],steps=steps,
                engine=label,model=info["models"].get(graph.plan.engine,""),reason=a.explanation)
