from __future__ import annotations

import asyncio
import re
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import httpx

from ..models import TemplateSpec
from .base import (
    fetch_result,
    ProviderError,
    ProviderRequest,
    ProviderResult,
    RetouchProvider,
    detect_image_ext,
    guess_mime,
)


class RunningHubProvider(RetouchProvider):
    """RunningHub 云端 ComfyUI 工作流 API 适配器（upload → create → outputs 轮询）."""

    name = "runninghub"

    def is_configured(self, settings: Dict[str, str], template: Optional[TemplateSpec] = None) -> bool:
        has_key = bool(settings.get("runninghub_api_key", "").strip())
        wf_id = ""
        if template and template.runninghub.workflow_id.strip():
            wf_id = template.runninghub.workflow_id.strip()
        elif settings.get("runninghub_default_workflow_id", "").strip():
            wf_id = settings.get("runninghub_default_workflow_id", "").strip()
        return has_key and bool(wf_id)

    async def run(self, req: ProviderRequest) -> ProviderResult:
        api_key = req.settings.get("runninghub_api_key", "").strip()
        if not api_key:
            raise ProviderError("未配置 RUNNINGHUB_API_KEY，请在设置面板填写或切换为 Mock 演示模式")
        base_url = (req.settings.get("runninghub_base_url") or "https://www.runninghub.cn").rstrip("/")
        workflow_id = (
            req.template.runninghub.workflow_id.strip()
            or req.settings.get("runninghub_default_workflow_id", "").strip()
        )
        if not workflow_id:
            raise ProviderError(
                f"模板 {req.template.id} 未绑定 RunningHub workflow_id，且设置中无默认工作流 ID"
            )

        host = urlparse(base_url).netloc
        json_headers = {"Content-Type": "application/json", "Host": host}

        async with httpx.AsyncClient(timeout=httpx.Timeout(180.0, connect=20.0), follow_redirects=True) as client:
            # Step 1: 上传输入图
            if req.on_progress:
                await req.on_progress(15, "rh_upload")
            upload_url = f"{base_url}/task/openapi/upload"
            file_bytes = req.input_path.read_bytes()
            files = {"file": (req.input_path.name, file_bytes, guess_mime(req.input_path))}
            form = {"apiKey": api_key, "fileType": "input"}
            up_resp = await client.post(upload_url, data=form, files=files)
            if up_resp.status_code >= 400:
                raise ProviderError(f"RunningHub 上传失败 (HTTP {up_resp.status_code}): {up_resp.text[:300]}")
            up_json = up_resp.json()
            if up_json.get("code") != 0:
                raise ProviderError(f"RunningHub 上传返回异常: {up_json}")
            uploaded_name = (up_json.get("data") or {}).get("fileName")
            if not uploaded_name:
                raise ProviderError(f"RunningHub 上传缺少 fileName: {up_json}")

            # Optional secondary reference image (scene / costume / prop)
            uploaded_ref_name: Optional[str] = None
            if req.extra_image_paths and req.extra_image_paths[0].is_file():
                ref_p = req.extra_image_paths[0]
                ref_resp = await client.post(
                    upload_url,
                    data=form,
                    files={"file": (ref_p.name, ref_p.read_bytes(), guess_mime(ref_p))},
                )
                if ref_resp.status_code < 400 and ref_resp.json().get("code") == 0:
                    uploaded_ref_name = (ref_resp.json().get("data") or {}).get("fileName")

            # Step 2: 构造 nodeInfoList 参数注入
            node_info_list: List[Dict[str, Any]] = []
            # Multi-input studio graphs use explicit node IDs, never infer slots by order.
            uploaded = {req.input_path: uploaded_name}
            for node_id, path in req.graph_images.items():
                if path not in uploaded:
                    resp = await client.post(
                        upload_url, data=form,
                        files={"file": (path.name, path.read_bytes(), guess_mime(path))},
                    )
                    resp.raise_for_status()
                    payload = resp.json()
                    name = (payload.get("data") or {}).get("fileName")
                    if payload.get("code") != 0 or not name:
                        raise ProviderError(f"节点 {node_id} 素材上传失败，未提交生成")
                    uploaded[path] = name
                node_info_list.append({"nodeId":node_id, "fieldName":"image", "fieldValue":uploaded[path]})
            # Merge live blueprint bindings (if template references an edited blueprint)
            # Priority: explicit graph_images > explicit template bindings > blueprint live bindings
            merged_bindings = list(req.template.runninghub.bindings)
            explicit_keys = {(str(b.node_id), b.field_name) for b in merged_bindings}
            if not req.graph_images and req.template.workflow_ref:
                from ..workflows import get_effective_bindings
                for bp in get_effective_bindings(req.template.workflow_ref):
                    key = (str(bp["node_id"]), str(bp["field_name"]))
                    if key not in explicit_keys:
                        explicit_keys.add(key)
                        from ..models import RunningHubNodeBinding
                        merged_bindings.append(RunningHubNodeBinding(**bp))

            for binding in merged_bindings:
                if binding.source == "input_image":
                    val: Any = uploaded_name
                elif binding.source == "ref_image":
                    if not uploaded_ref_name:
                        continue
                    val = uploaded_ref_name
                elif binding.source == "prompt":
                    val = req.prompt
                elif binding.source == "negative_prompt":
                    val = req.template.negative_constraints
                elif binding.source == "seed":
                    val = req.seed
                elif binding.source == "aspect_ratio":
                    val = req.aspect_ratio
                else:
                    val = binding.literal_value
                node_info_list.append(
                    {
                        "nodeId": str(binding.node_id),
                        "fieldName": binding.field_name,
                        "fieldValue": val,
                    }
                )

            if req.on_progress:
                await req.on_progress(30, "rh_create_task")

            create_url = f"{base_url}/task/openapi/create"
            create_payload: Dict[str, Any] = {
                "apiKey": api_key,
                "workflowId": workflow_id,
            }
            if node_info_list:
                create_payload["nodeInfoList"] = node_info_list

            cr_resp = await client.post(create_url, headers=json_headers, json=create_payload)
            if cr_resp.status_code >= 400:
                raise ProviderError(f"RunningHub 创建任务失败 (HTTP {cr_resp.status_code}): {cr_resp.text[:300]}")
            cr_json = cr_resp.json()
            if cr_json.get("code") != 0:
                raise ProviderError(f"RunningHub 创建任务返回异常: {cr_json}")
            task_id = str((cr_json.get("data") or {}).get("taskId", ""))
            if not task_id:
                raise ProviderError(f"RunningHub 创建任务缺少 taskId: {cr_json}")

            # Step 3: 轮询 outputs（0=成功，804=运行中，813=排队中，805=失败）
            outputs_url = f"{base_url}/task/openapi/outputs"
            output_items: Optional[List[Dict[str, Any]]] = None
            for attempt in range(120):
                await asyncio.sleep(2.5)
                out_resp = await client.post(
                    outputs_url,
                    headers=json_headers,
                    json={"apiKey": api_key, "taskId": task_id},
                )
                if out_resp.status_code >= 400:
                    raise ProviderError(f"RunningHub 查询失败 (HTTP {out_resp.status_code}): {out_resp.text[:300]}")
                out_json = out_resp.json()
                code = out_json.get("code")
                if code == 0 and out_json.get("data"):
                    output_items = out_json["data"]
                    break
                if code == 805:
                    raise ProviderError(f"RunningHub 任务执行失败: {out_json.get('msg') or out_json}")
                if req.on_progress:
                    stage = "rh_queued" if code == 813 else "rh_running"
                    await req.on_progress(min(82, 35 + attempt), stage)

            if not output_items:
                raise ProviderError(f"RunningHub 任务超时或无输出 (taskId={task_id})")

            first = output_items[0]
            file_url = first.get("fileUrl")
            if not file_url:
                raise ProviderError(f"RunningHub 输出缺少 fileUrl: {output_items}")
            img_resp = await fetch_result(client, file_url)
            img_resp.raise_for_status()
            img_bytes = img_resp.content
            raw_cost = str(first.get("taskCostTime") or "")
            m = re.search(r"\d+(?:\.\d+)?", raw_cost)
            cost_num = float(m.group(0)) if m else 0.0
            cost_time_ms = int(cost_num * 1000) if ("s" in raw_cost.lower() and "ms" not in raw_cost.lower()) else int(cost_num)

        # 粗略按秒估算云端算力成本（默认参考值，实际以 RunningHub 账单为准）
        est_usd = round(max(0.015, (cost_time_ms / 1000.0) * 0.0012), 4) if cost_time_ms else req.template.est_cost_usd
        return ProviderResult(
            image_bytes=img_bytes,
            ext=detect_image_ext(img_bytes),
            model=f"runninghub/{workflow_id}",
            remote_task_id=task_id,
            cost_usd=est_usd,
            metadata={"workflow_id": workflow_id, "task_cost_time_ms": cost_time_ms, "node_count": len(node_info_list)},
        )
