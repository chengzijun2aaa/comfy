"""Local read-only MCP bridge. No generic requests, secrets, or image uploads."""
import os
import re
import httpx
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

mcp = FastMCP("studio-review")
read_only = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)
port = int(os.environ.get("STUDIO_PORT", "8000"))


def get(path):
    response = httpx.get(f"http://127.0.0.1:{port}/api/director/"+path, timeout=15, trust_env=False)
    response.raise_for_status()
    return response.json()


@mcp.tool(annotations=read_only)
def find_templates(query: str = "") -> list[dict]:
    """Find presets by code or name, report the recommended workflow and mode."""
    return [{k:t[k] for k in ("code","name","flow","mode","ratio","quality")}
            for t in get("catalog")["templates"] if query.lower() in (t["code"]+" "+t["name"]).lower()]


@mcp.tool(annotations=read_only)
def inspect_workflow(code: str) -> dict:
    """Check required inputs, default controls and configured engines. Never starts a job."""
    data=get("catalog")
    t=next((item for item in data["templates"] if item["code"].lower()==code.lower()),None)
    if not t:
        return {"error":"未知模板编号"}
    flow,mode=t["flow"],t["mode"]
    inputs=["原图","修改区蒙版"]
    if mode=="compose":
        inputs=["商品照片","商品保护蒙版"] if flow=="product" else ["人脸","姿势","服装参考（可选）","场景参考（可选）"]
    return {"name":t["name"],"inputs":["主图"],"optional":["姿势","服装","场景","补充要求"],
            "ratio":t["ratio"],"quality":t["quality"],"keep":t["keep"],"effect":t["summary"],
            "advanced_inputs":inputs,"engines_configured":data["engines"],
            "local_controls":{k:t[k] for k in ("contrast","color","detail")} if mode=="edit" or flow=="product" else {},
            "runninghub_only":data["defaults"]["studio_"+flow+"_"+mode]}


@mcp.tool(annotations=read_only)
def recent_outputs() -> list[dict]:
    """List up to 40 local result and source IDs, sizes and models without images or prompts."""
    return get("history")["items"]


@mcp.tool(annotations=read_only)
def check_source(image_id: str) -> dict:
    """Review local input quality and suggest framing and edits without uploading the image."""
    if not re.fullmatch("[a-f0-9]{32}",image_id):
        raise ValueError("非法图片编号")
    return get("source/"+image_id)


@mcp.tool(annotations=read_only)
def check_output(result_id: str) -> dict:
    """Review local sharpness, exposure, color, changes from the original and protected pixels.

    Returns editing suggestions. No identity, aesthetic or semantic inference.
    """
    if not re.fullmatch("[a-f0-9]{32}",result_id):
        raise ValueError("非法成片编号")
    return get("result/"+result_id)["qa"]


if __name__=="__main__":
    mcp.run(transport="stdio")
