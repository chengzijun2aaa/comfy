# MCP 提效与提质感推荐接入清单

本项目已自带升级版只读 MCP 桥接服务 [studio_mcp.py](studio_mcp.py)（提供模板检索、8 套场景蓝图查询、`nodeInfoList` 下发预览、通道健康/成本统计、订单进度与诊断日志等 10 个工具）。

以下精选自 GitHub 社区、最能直接**提升修图精细度、出图质感与批量效率**的外部 MCP 服务（按推荐优先级排序）：

---

## 1. 最推荐：ComfyUI 工作流构建 & 节点执行 MCP
- **`Comfy-Org` Local MCP / Comfy Cloud MCP**：官方生态，可检查本地节点包、校验图结构、异步提交/取消任务；不想折腾显卡可直接用远程 `https://cloud.comfy.org/mcp`。
- **`miller-joe/comfyui-mcp`**：开箱支持文生图、图生图（`refine_image`）、放大（`upscale_image`）、ControlNet 与 IP-Adapter，并能把成片直接回显给 Agent 做质检。
- **`IO-AtelierTech/comfyui-easy-mcp`**：自带自动节点布局和 schema 校验，适合让 Agent 帮你自动拼高质量多步修图工作流。

## 2. 最省心提质感：fal.ai 云端精修/抠图/放大 MCP
- **`luminarylane/fal-mcp-server`** / **`piebro/fal-ai-mcp-server`**：一个 `FAL_KEY` 即可调用无服务器 GPU 上的 **BiRefNet（发丝/胡须/商品精细抠图）**、**FLUX 编辑**、**Real-ESRGAN / SUPIR 高保真放大**，最适合补齐本地零显卡环境的精细后处理。

## 3. 商业精修收尾天花板：Photoshop & Lightroom MCP
- **`alisaitteke/photoshop-mcp`**：100+ Photoshop 工具（图层、蒙版、频闪/高低频磨皮、尺寸裁切与批量导出），适合把 AI 成片送进 PS 做最后 10% 商业精修（如精准修手/修文字）。
- **`Automaat/lightroom-mcp`**（或扩展分支 **`@pired/lightroom-mcp`**）：直连 Lightroom Classic，批量调色、AI 降噪、主体/天空/背景蒙版和色调曲线——**解决多张组图色调不统一最快的方法**。

## 4. 零 GUI 批量调色与导出：ImageMagick MCP
- **`ncipollo/magick-mcp`** / **`DomoticX/mcp-image-tools`**：免开图形界面，直接批处理套 LUT 调色、锐化、加水印、批量压缩与转 WebP/JPEG。

---

## 配置示例（写入 Claude Desktop / Cursor / 支持 MCP 的 IDE 配置）

```json
{
  "mcpServers": {
    "ai-retouch-studio": {
      "command": "C:\\Users\\Administrator\\.gemini\\antigravity\\scratch\\ai-retouch-studio\\.venv\\Scripts\\python.exe",
      "args": ["C:\\Users\\Administrator\\.gemini\\antigravity\\scratch\\ai-retouch-studio\\studio_mcp.py"],
      "env": { "STUDIO_PORT": "8000" }
    },
    "comfyui": {
      "command": "npx",
      "args": ["-y", "@miller-joe/comfyui-mcp", "--comfyui-url", "http://127.0.0.1:8188"]
    },
    "photoshop": {
      "command": "npx",
      "args": ["-y", "@alisaitteke/photoshop-mcp"]
    }
  }
}
```

> 安全提示：外部 MCP 若涉及 API Key，请仅放在本地 `env` 环境变量里，不要提交进 Git 仓库。
