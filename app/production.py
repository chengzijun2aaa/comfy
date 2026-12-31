"""Explicit photo graphs. Each node reads immutable frame IDs from its input ports."""
import asyncio
import json
import time
import uuid
from typing import Literal

from fastapi import APIRouter, HTTPException, UploadFile
from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from starlette.concurrency import run_in_threadpool

from . import director, series
from .finishing import adjust
from .database import db, now_iso
from .providers import is_valid_provider_id
from .templates import templates

router = APIRouter(prefix="/api/studio")
active = director.pipeline_tasks
CLOUD = ("ai", "style")


class Node(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,31}$")
    kind: Literal["tone", "detail", "ai", "style", "blend", "resize"]
    inputs: list[str] = Field(min_length=1, max_length=2)
    enabled: bool = True
    engine: str | None = None
    preset_id: str = Field("",max_length=160)
    amount: float = Field(1, ge=0, le=2)
    warmth: float = Field(0,ge=-.25,le=.25)
    contrast: float = Field(1, ge=.5, le=1.5)
    color: float = Field(1, ge=0, le=2)

    @field_validator("engine")
    @classmethod
    def check_engine(cls, v: str | None) -> str | None:
        if v is not None and not is_valid_provider_id(v):
            raise ValueError("不支持的节点引擎")
        return v


class Graph(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan: director.Plan
    nodes: list[Node] = Field(min_length=1, max_length=12)
    resume: series.Id | None = None
    rerun: str = ""
    stop_after: str = ""
    confirmed_calls: int = Field(0, ge=0, le=2)

    @model_validator(mode="after")
    def validate_links(self):
        seen = {"source"}
        models = set()
        for n in self.nodes:
            if n.id in seen or not seen.issuperset(n.inputs):
                raise ValueError("节点名重复或连接无效，只能引用前面的步骤")
            if len(set(n.inputs)) != (2 if n.kind == "blend" else 1) or len(n.inputs) != len(set(n.inputs)):
                raise ValueError("融合需要两路不同输入，其他步骤只接收一路")
            if n.enabled:
                if n.kind in CLOUD:
                    if n.kind in models:
                        raise ValueError("主预设、搭配预设各最多执行一次")
                    models.add(n.kind)
                if n.kind == "style" and (not self.plan.mix or (n.engine or self.plan.engine) == "runninghub"):
                    raise ValueError("第二次生成需要搭配预设，并选择 GPT Image 或 Seedream")
                if n.kind == "blend" and n.amount > 1:
                    raise ValueError("融合比例不能超过 100%")
                if n.kind == "tone" and not .5 <= n.amount <= 1.5:
                    raise ValueError("亮度应在 50% 至 150% 之间")
                if n.kind == "resize" and (self.plan.mask or n.amount < 1):
                    raise ValueError("放大仅支持未使用蒙版的照片，倍率为 1 至 2")
            seen.add(n.id)
        ids = seen - {"source"}
        if (self.rerun and self.rerun not in ids) or (self.stop_after and self.stop_after not in ids):
            raise ValueError("所选节点不存在")
        if len(self.path_to(self.nodes[-1].id, True)) != len(ids):
            raise ValueError("存在未接入最终输出的节点，请连接或删除")
        return self

    def path_to(self, target, include_disabled=False):
        needed = {target}
        for n in reversed(self.nodes):
            if n.id in needed:
                needed.update(n.inputs if n.enabled or include_disabled else n.inputs[:1])
        return [n for n in self.nodes if n.id in needed]

    def node_plan(self, n):
        p = self.plan
        engine = n.engine or p.engine
        if n.kind=="ai" and n.preset_id:
            tpl = templates.get(n.preset_id)
            if tpl is None:
                raise ValueError("预设不存在")
            preset = director.preset(tpl)
            fields = {key:preset[key] for key in ("style","scene","negative")}
            if p.mode=="auto":
                fields.update(flow=preset["flow"],keep=list(dict.fromkeys(p.keep+preset["keep"])))
            p = type(p).model_validate({**p.model_dump(), **fields, "template_id":tpl.id})
        if n.kind == "style":
            return type(p)(source=p.source, flow=p.flow, mode="auto", engine=engine,
                                 ratio=p.ratio, quality=p.quality, keep=p.keep,
                                 template_id=p.mix.template_id, style=p.mix_prompt(), seed=p.seed)
        split = any(x.kind == "style" and x.enabled for x in self.path_to(self.nodes[-1].id))
        return type(p).model_validate({**p.model_dump(), "engine":engine,
                                             "mix":None if split or not p.mix else p.mix.model_dump()})


def persist(record):
    with db.connect() as conn:
        conn.execute("INSERT OR REPLACE INTO studio_runs VALUES(?,?,?)",
                     (record["id"], record["created"], json.dumps(record, ensure_ascii=False)))


@router.get("/runs/{key}")
def get_run(key: series.Id):
    with db.connect() as conn:
        row = conn.execute("SELECT body FROM studio_runs WHERE id=?", (key,)).fetchone()
    if not row:
        raise HTTPException(404, "找不到运行记录")
    run = json.loads(row[0])
    if run["status"] == "running" and key not in active:
        run.update(status="interrupted", error="运行中断，请先核对云端扣费再继续")
        for step in run["steps"]:
            if step["status"] == "running":
                step["status"] = "interrupted"
    return run


@router.get("/runs")
def history():
    with db.connect() as conn:
        keys = conn.execute("SELECT id FROM studio_runs ORDER BY created DESC,rowid DESC LIMIT 30").fetchall()
    return {"items":[get_run(row[0]) for row in keys]}


def schedule(g):
    p = g.plan
    if p.quick:
        raise HTTPException(422, "请从自由创作打开管线")
    director.prepare(p)
    for key, _ in p.references():
        director.photo(key)
    old = get_run(g.resume) if g.resume else {}
    cache = {s["id"]:s for s in old.get("steps", []) if s["status"] in ("done","cached")}
    settings = db.get_effective_settings()
    known = {"source":p.source}
    steps = []
    needs = g.path_to(g.stop_after or g.nodes[-1].id)
    if not any(n.enabled for n in needs) or (g.rerun and g.rerun not in [x.id for x in needs if x.enabled]):
        raise HTTPException(422, "请启用要运行的步骤")
    for n in needs:
        inputs = [known.get(i) for i in n.inputs]
        step = dict(id=n.id, kind=n.kind, status="pending", spec=n.model_dump(), inputs=inputs)
        if not n.enabled:
            step.update(status="bypass", output=inputs[0])
        else:
            if n.kind in CLOUD:
                try:
                    plan = g.node_plan(n)
                except ValueError:
                    raise HTTPException(422, "当前模式不支持所选引擎")
                tpl = templates.get(plan.template_id or series.FLOWS[p.flow][0])
                if not tpl:
                    raise HTTPException(422, "预设不存在")
                if not plan.mask and plan.mode != "auto" and not plan.human:
                    raise HTTPException(422, "请先涂选修改范围")
                if plan.mask and not plan.blend:
                    raise HTTPException(422, "AI 混合比例为零")
                if plan.engine == "runninghub" and not plan.workflow_id:
                    raise HTTPException(422, "请先填写工作流 ID")
                if plan.engine == "runninghub" and not settings.get("runninghub_api_key"):
                    raise HTTPException(409, "请配置 RunningHub 密钥")
                plan.prompt()
                step.update(plan=plan.model_dump(), engine=plan.engine,
                            configured_model=settings.get({
                                "openai_gpt":"openai_image_model",
                                "seedream":"seedream_model",
                                "gemini":"gemini_image_model",
                                "qwen_wan":"dashscope_image_model",
                                "flux_fal":"fal_flux_endpoint",
                            }.get(plan.engine,""),""))
            old_step = cache.get(n.id, {})
            if (n.id != g.rerun and all(inputs) and old_step and
                    all(old_step.get(k) == step.get(k) for k in ("inputs","spec","plan","configured_model")) and
                    series.path(old_step["output"]).is_file() and series.path(old_step["output"], ".json").is_file()):
                step.update(status="cached", output=old_step["output"], model=old_step.get("model"),
                            cost_usd=old_step.get("cost_usd", 0))
            elif n.kind in CLOUD and plan.engine != "runninghub" and not director.get_provider(plan.engine).is_configured(settings, tpl):
                raise HTTPException(409, "请在引擎与设置中配置所选模型")
        known[n.id] = step.get("output")
        steps.append(step)
    return dict(steps=steps, calls=[s["engine"] for s in steps if s["status"] == "pending" and "engine" in s])


@router.post("/estimate")
def estimate(g: Graph):
    return schedule(g)


def process(n, inputs):
    image = director.photo(inputs[0])
    if n.kind == "tone":
        image = adjust(image, n.amount, n.contrast, n.color)
        if n.warmth:
            image = image.point([round(x+d*x*(255-x)/255) for d in (n.warmth,0,-n.warmth) for x in range(256)])
    elif n.kind == "detail":
        image = adjust(image, detail=n.amount)
    elif n.kind == "blend":
        other = ImageOps.fit(director.photo(inputs[1]), image.size, method=Image.Resampling.LANCZOS)
        image = Image.blend(image, other, n.amount)
    elif n.kind == "resize":
        scale = min(n.amount, 3072 / max(image.size))
        image = image.resize(tuple(max(1, round(x*scale)) for x in image.size), Image.Resampling.LANCZOS)
    return series.save(image, action="stage", parent=inputs[0], model="Pillow")


def finalize(g, run, key):
    image = director.photo(key)
    p = g.plan
    if p.mask and not p.human:
        _, mask = director.prepare(p)
        image = Image.composite(ImageOps.fit(image, mask.size), director.photo(p.source),
                                mask.point(lambda v: 255 if v else 0))
    models = [s["model"] for s in run["steps"] if s.get("engine") and s.get("model")]
    result = series.save(image, action="directed" if models else "local", plan=p.model_dump(),
                         parent=p.source, mask=p.mask, model=" + ".join(models) or "本地管线",
                         pipeline=run["graph"]["nodes"], run_id=run["id"],
                         cost_usd=round(sum(s.get("cost_usd",0) for s in run["steps"]),6))
    run["result"] = result
    run["qa"] = director.audit(result["id"])


async def execute(g, run):
    outputs = {"source":g.plan.source}
    start = time.monotonic()
    step = None
    try:
        async with director.inflight:
            director._render_state["started_at"] = time.time()
            for step in run["steps"]:
                n = Node(**step["spec"])
                inputs = [outputs[i] for i in (n.inputs if n.enabled else n.inputs[:1])]
                step["inputs"] = inputs
                if not n.enabled:
                    step["output"] = inputs[0]
                elif step["status"] != "cached":
                    step["status"] = "running"
                    persist(run)
                    tick = time.monotonic()
                    if n.kind in CLOUD:
                        plan = director.Plan(**{**step["plan"], "source":inputs[0]})
                        meta = await director.render_one(plan, intermediate=True)
                    else:
                        meta = await run_in_threadpool(process, n, inputs)
                    cost = meta.get("cost_usd") or 0
                    run["cost_usd"] = round(run["cost_usd"] + cost, 6)
                    step.update(status="done", output=meta["id"], model=meta["model"], cost_usd=cost,
                                ms=round((time.monotonic()-tick)*1000))
                outputs[n.id] = step["output"]
                persist(run)
            if g.stop_after and g.stop_after != g.nodes[-1].id:
                run.update(status="paused")
            else:
                await run_in_threadpool(finalize, g, run, outputs[g.nodes[-1].id])
                run.update(status="done")
    except Exception as exc:
        if step and step["status"] == "running":
            step["status"] = "failed"
        run.update(status="failed", error=exc.detail if isinstance(exc, HTTPException) else "处理失败，请检查素材、磁盘空间或模型配置。")
    finally:
        director._set_progress("idle", "", 0, active=False)
        run["ms"] = round((time.monotonic()-start)*1000)
        try:
            persist(run)
        finally:
            active.pop(run["id"], None)


@router.post("/runs")
async def start(g: Graph):
    planned = await run_in_threadpool(schedule, g)
    if len(planned["calls"]) != g.confirmed_calls:
        raise HTTPException(409, "云端生成次数已变化，请重新确认")
    if active or director.inflight.locked() or director.active_render_count():
        raise HTTPException(409, "已有任务运行中，未重复提交")
    key = uuid.uuid4().hex
    run = dict(id=key, created=now_iso(), status="running", graph=g.model_dump(), cost_usd=0, **planned)
    persist(run)
    active[key] = asyncio.create_task(execute(g,run))
    return {"id": key}


class Archive(BaseModel):
    ids: list[series.Id] = Field(min_length=1, max_length=40)


@router.post("/orders/{order_id}/archive")
def archive(order_id: str, body: Archive):
    """Attach immutable creations to real order items without generating another image."""
    from .database import new_id
    from .config import config
    from .postprocess import create_watermarked_preview, create_compare_sheet
    from .qa import evaluate_local_qa
    order = db.get_order_summary(order_id)
    if not order:
        raise HTTPException(404, "找不到订单")
    profile = db.get_profile(order["profile_id"]) if order.get("profile_id") else None
    settings = db.get_effective_settings()
    wm = (profile or {}).get("watermark_text") or settings.get("watermark_text") or config.default_watermark_text
    try:
        rate = float(settings.get("usd_to_cny") or config.usd_to_cny)
    except ValueError:
        rate = config.usd_to_cny
    jobs = []
    for key in dict.fromkeys(body.ids):
        entry = series.read(key)
        if entry["action"] not in ("directed","local","preview","shot","repair","upscale"):
            raise HTTPException(422, "只能归档已完成的作品")
        job = "art_" + key
        prev = db.get_job(job)
        if prev:
            if prev["order_id"] != order_id:
                raise HTTPException(409, "成片已关联其他订单，请先核对客户")
            continue
        plan = entry.get("plan") or entry.get("recipe")
        source = plan.get("source") or entry.get("source") or entry["parent"]
        origin = series.read(source)
        template = plan.get("template_id") or entry.get("template") or "custom"
        provider = "local" if entry["action"] in ("local","upscale") else plan["engine"]
        ms = 0
        if entry.get("run_id"):
            run = get_run(entry["run_id"])
            provider = "+".join(s["engine"] for s in run["steps"] if s.get("engine")) or "local"
            ms = run.get("ms", 0)
        label = templates.get(template)
        item = new_id("itm")
        original, output = series.path(source), series.path(key)
        if not original.exists() or not output.exists():
            raise HTTPException(409, "原图或成片缺失")
        preview = config.data_dir / "previews" / (item + ".jpg")
        compare = config.data_dir / "compares" / (item + ".jpg")
        qa = evaluate_local_qa(original, output)
        create_watermarked_preview(output, preview, wm)
        create_compare_sheet(original, output, compare)
        cost = entry.get("cost_usd") or 0
        now = now_iso()
        meta = json.dumps(dict(result_id=key, action=entry["action"], width=entry["width"], height=entry["height"], source_id=source, run_id=entry.get("run_id"), qa=qa), ensure_ascii=False)
        jobs.append((job,template,label.name if label else "自定义创作",
                     (item,order_id,"作品_"+key[:10]+".png",str(original),origin["width"],origin["height"],now),
                     (job,order_id,item,template,provider,entry.get("model",""),str(output),str(preview),str(compare),
                      meta,cost,round(cost*rate,4),ms,now,now,qa["score"],qa["summary"])))
    added = 0
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if not conn.execute("SELECT 1 FROM orders WHERE id=?",(order_id,)).fetchone():
            raise HTTPException(404, "订单已删除")
        for job,template,title,item_values,values in jobs:
            existing = conn.execute("SELECT order_id FROM jobs WHERE id=?",(job,)).fetchone()
            if existing:
                if existing[0] != order_id:
                    raise HTTPException(409, "成片已关联其他订单")
                continue
            group = conn.execute("SELECT id FROM groups WHERE order_id=? AND template_id=? AND substr(id,1,4)='arc_'",
                                 (order_id,template)).fetchone()
            gid = group[0] if group else "arc_" + uuid.uuid4().hex
            if not group:
                conn.execute("INSERT INTO groups(id,order_id,name,template_id,created_at) VALUES(?,?,?,?,?)",
                             (gid,order_id,"成片 · "+title,template,now_iso()))
            conn.execute("""INSERT INTO items(group_id,id,order_id,original_filename,original_path,width,height,created_at)
                         VALUES(?,?,?,?,?,?,?,?)""", (gid,*item_values))
            conn.execute("""INSERT INTO jobs(group_id,id,order_id,item_id,template_id,provider,model,output_path,
                         preview_path,compare_path,metadata_json,cost_usd,cost_cny,duration_ms,created_at,updated_at,
                         qa_score,qa_summary,status,progress) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'succeeded',100)""",
                         (gid,*values))
            added += 1
    db.refresh_order_status(order_id)
    return {"order_id":order_id,"added":added}


class Review(BaseModel):
    verdict: Literal["pending","pass","fail"]
    notes: str = Field("", max_length=500)


@router.get("/samples")
def samples():
    from .config import WEB_DIR
    items = json.loads((WEB_DIR / "samples" / "index.json").read_text("utf8"))
    with db.connect() as conn:
        reviews = {r["id"]:dict(r) for r in conn.execute("SELECT * FROM studio_reviews")}
    for item in items:
        item["review"] = reviews.get(item["id"])
    return {"items":items}


@router.put("/samples/{key}")
def review_sample(key: str, body: Review):
    if not any(x["id"] == key for x in samples()["items"]):
        raise HTTPException(404, "找不到样片")
    if body.verdict == "fail" and not body.notes.strip():
        raise HTTPException(422, "请记录需要返工的原因")
    with db.connect() as conn:
        conn.execute("INSERT OR REPLACE INTO studio_reviews VALUES(?,?,?,?)",
                     (key,body.verdict,body.notes,now_iso()))
    return {"saved":True}



@router.post("/pack")
def backup(body: Graph):
    return director.make_package(body.plan, [n.model_dump() for n in body.nodes])


@router.post("/unpack")
def restore(file: UploadFile):
    import zipfile
    plan = director.unpack(file)
    with zipfile.ZipFile(file.file) as archive:
        nodes = None
        if "pipeline.json" in archive.namelist():
            if archive.getinfo("pipeline.json").file_size > 65536:
                raise HTTPException(413, "管线文件过大")
            try:
                nodes = Graph(plan=plan, nodes=json.loads(archive.read("pipeline.json"))).nodes
            except (ValueError, RuntimeError, zipfile.BadZipFile):
                raise HTTPException(422, "管线节点或连接有误")
    return {"plan":plan, "nodes":nodes}



class PreviewGraph(Graph):
    plan: director.PreviewPlan


@router.post("/preview")
def preview(g: PreviewGraph):
    text, result = [], {}
    for node in g.path_to(g.nodes[-1].id):
        if node.enabled and node.kind in CLOUD:
            try:
                plan = g.node_plan(node)
            except ValueError:
                raise HTTPException(422, "请核对节点模型和处理方式")
            part = director.preview_plan(plan)
            text.append(plan.engine + "\n" + part["prompt"])
            if part.get("nodes"):
                result.update(nodes=part["nodes"], negative=part["negative"])
    return {**result, "prompt":"\n\n".join(text) or "纯本地处理，不使用提示词。"}
