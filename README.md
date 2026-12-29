# AI 修图工作台 (AI Retouch Studio)

零本地 GPU 依赖的 **内部批量工作流修图接单台**。专为「多组图上传 → 预设模板批量调度 → 云端生图 API（RunningHub / GPT Image / FLUX / Seedream）→ 真实光学质感收尾 → 滑块对比审图 → 水印预览与无水印交付 ZIP」设计。

## 为什么这套方案适合没有 N 卡的机器（如 RX 6800）？
- **不折腾本地 CUDA / 重型节点**：所有生成和重绘统一调度云端 API 或 RunningHub ComfyUI 工作流。
- **本地 CPU 负责轻量光学收尾**：色温微调、柔和胶片 S 曲线、低频/ISO 自然颗粒、轻度锐化、暗角、自动水印预览图、原图/成片并排对比图（发小红书获客与验收神器）。
- **模板即资产（YAML 热重载）**：内置 **14 套**跨赛道预设模板（电商商拍 `E01–E05`、人像写真 `P01–P05`、餐饮门店 `F01–F02`、门店空间 `S01`、RunningHub 混合工作流 `C01`）。以后新增第 50 套模板，只需要在界面点「新建模板」或往 `templates/` 丢一个 `.yaml`，不用改代码、不用重启。

## 快速启动

1. 直接双击运行 [start.bat](start.bat)，或在项目目录执行：
   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
   ```
2. 浏览器打开 `http://127.0.0.1:8000`。
3. **默认内置零成本 `mock` 演示引擎**：不填任何 API Key 也能立刻测试「新建订单 → 多组传图 → 一键开跑 → 滑块对比审图 → 导出水印/无水印 ZIP」。

## 接入真实云端引擎

方式 A：启动后进入左侧 **「引擎与设置」** 填写并保存（仅存本地 `data/studio.db`，接口自动脱敏）。  
方式 B：复制 `.env.example` 为 `.env` 后填入环境变量：

| 引擎 ID | 用途强项 | 必填项 |
|---|---|---|
| `flux_fal` | **写实纹理/皮肤毛孔/奢品材质天花板** | `FAL_KEY`（端点默认 `blackforestlabs/flux-3.1/edit-image`，也可改 `fal-ai/flux-2-pro/edit` 或 `fal-ai/flux-pro/kontext`） |
| `openai_gpt` | **复杂多图融合/语义重构/文字排版** | `OPENAI_API_KEY`（默认 `gpt-image-2`，兼容自定义 Base URL；代码已自动在 `gpt-image-2+` 省略旧版 `input_fidelity`） |
| `seedream` | **电商批量换色/换景/服装上身** | `ARK_API_KEY`（火山方舟 `.volces.com` 或 BytePlus `.bytepluses.com`） |
| `runninghub` | **云端 ComfyUI 混合工作流（IC-Light / 肤质 / 放大 / 原图回贴）** | `RUNNINGHUB_API_KEY` + 对应模板的 `runninghub.workflow_id`（国内站点填 `https://www.runninghub.cn`） |

## RunningHub 工作流节点绑定说明

在 `templates/*.yaml` 里填好你的 `workflow_id` 与节点 ID 映射即可动态注入参数：

```yaml
runninghub:
  workflow_id: "1904136902449209346"
  bindings:
    - node_id: "10"          # LoadImage 节点 ID
      field_name: "image"
      source: "input_image"
    - node_id: "6"           # 正向 Prompt 节点 ID
      field_name: "text"
      source: "prompt"
    - node_id: "3"           # KSampler 节点 ID
      field_name: "seed"
      source: "seed"
```

## 目录结构

- `app/main.py`：FastAPI 接口与静态前端托管
- `app/templates.py`：YAML 模板注册与热重载中心
- `app/providers/`：`mock` / `openai_gpt` / `flux_fal` / `seedream` / `runninghub` 适配器
- `app/worker.py`：异步并发任务队列、自动重试、成本/汇率结算
- `app/postprocess.py`：CPU 光学收尾（胶片颗粒/色调曲线/暗角/锐化）、水印预览与并排对比图
- `app/exporter.py`：一键打包 ZIP（终稿成片 / 水印预览 / 对比图 / CSV 成本交付清单）
- `templates/`：14 套预置商用模板 YAML
- `web/`：暗房风零构建 SPA 工作台
- `tests/test_studio.py`：端到端自动化冒烟测试

## 运行自检测试

```powershell
.\.venv\Scripts\python.exe -m unittest tests/test_studio.py -v
```
