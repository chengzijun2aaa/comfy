# AI 视觉工坊 (AI Retouch Studio · 小红书 & COS 爆款版)

零本地 GPU 依赖的 **小红书 / COS / 场景特效 / 商业修图内部批量工作台**。支持 **大类 → 小类 → 52 套差异化模板**、**特效强度调节**、**可选参考图融合槽位**、**一键复制小红书爆款钩子与选片报价单**，并直连 RunningHub / GPT Image / FLUX / Seedream 四大云端引擎。

## 为什么这套模板库与别人有本质差异？
不是千篇一律的“磨皮瘦脸白底图”，而是 **7 大类 × 17 小类 × 52 套** 围绕小红书高转化审美与高客单需求打造的差异化预设：

| 大类 | 数量 | 包含小类 |
|---|---|---|
| **COS 与二次元破壁** | 14 套 | 国风仙侠特效 (`C01–C05`) · 战损奇幻法术 (`C06–C09`) · 漫展场照拯救 (`C10–C12`) · 乙女甜酷日系 (`C13–C14`) |
| **人像精修与出片** | 12 套 | 胶片与纪实感 (`P01–P04`) · 韩系清透与审美 (`P05–P08`) · 废片拯救与光影 (`P09–P12`) |
| **场景特效与氛围造梦** | 10 套 | 天气与自然奇观 (`V01–V04`) · 空间穿越梦境 (`V05–V07`) · 节日爆款节点 (`V08–V10`) |
| **商业 IP 与婚恋** | 4 套 | 职场与个人 IP (`B01–B02`) · 婚纱情侣闺蜜 (`B03–B04`) |
| **电商商拍与种草** | 5 套 | 美妆香氛饰品 (`E01–E03`) · 穿搭鞋包户外 (`E04–E05`) |
| **餐饮门店与空间** | 4 套 | 餐饮美食 (`L01–L02`, `L04`) · 民宿与探店空间 (`L03`) |
| **ComfyUI 云端混合流** | 3 套 | RunningHub 专属管线 (`H01–H03`: IC-Light+毛孔回贴 / COS二阶段发丝法术 / 商品Logo绝对锁定) |

每套模板自带：
- `viral_hook`：**小红书爆款标题钩子**（卡片上一键复制）
- `vfx_elements`：包含的电影特效组件标签
- `difficulty`：难度/溢价等级（`入门直出` / `进阶特效` / `高定爆款`）
- `ref_guide`：参考图搭配建议（如目标山峰/法阵/街道/穿搭参考图）
- `fx_intensity`：后台免改词切换 **`克制真实` / `标准出片` / `电影强化`**
- `finishing`：CPU 轻量光学收尾（胶片颗粒 / S曲线 / 色温 / 锐化 / 暗角）
- **一键生成选片菜单**：模板库右上角点击「📋 复制选片报价单」直接发微信/小红书给客户报编号点菜

## 快速启动

1. 双击 [start.bat](start.bat)，或在项目目录执行：
   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
   ```
2. 浏览器打开 `http://127.0.0.1:8000`。
3. 默认 `mock` 演示引擎零成本即可联调完整接单、参考图上传、滑块审图、水印预览与 ZIP 交付包。

## 可视化 ComfyUI 工作流管线 (`工作流管线` 菜单)
仓库内置 `workflows/` 目录下的 **4 套真实可导入 ComfyUI / RunningHub 的 API 格式蓝图 JSON**：
- `wf_01_hybrid_portrait_relight.json`：人像写实重打光 + 毛孔回贴流（IC-Light + SRPO + 原图五官回贴）
- `wf_02_cosplay_vfx_2stage.json`：COS 二阶段破壁特效流（原图+场景参考图 → 法术/场景 → 锁脸+假发美瞳精修 → SeedVR2 放大）
- `wf_03_ecom_logo_lock.json`：电商商品 Logo 绝对锁定流（BiRefNet 抠图锁字 → 场景重绘 → LayerStyle 100% 回贴）
- `wf_04_scene_atmosphere_vfx.json`：场景氛围造梦特效流（Depth 透视锁定 → 雪景/极光/暴雨霓虹/烟花 → 环境色溢）

在后台 **「工作流管线」** 中可以直接：
1. 查看每套工作流的 **左右流向节点拓扑与连线**（每套模板卡片上的「工作流」按钮可直达）
2. 一键 **下载 ComfyUI JSON** 导入 RunningHub 搭建/替换节点
3. 点击 **「+ 导入 ComfyUI API JSON」** 上传你从 RunningHub / ComfyUI 导出的 `Save (API Format)` 文件，后端自动识别 `LoadImage` / `CLIPTextEncode` / `KSampler(seed)` 节点 ID，填入 `workflow_id` 即可一键绑定到模板

## 多参考图融合（COS 换景 / 道具 / 穿搭核心能力）
在任意分组中除了拖入多张客户原图，还可以点 **「+ 上传参考图」** 挂 1 张目标场景 / 仙侠云海 / 战损氛围 / 服装参考图：
- 自动随任务传入 **OpenAI GPT Image (`image[]`)**、**FLUX fal.ai (`image_urls[]`)**、**Seedream Ark (`image[]`)**、**RunningHub (`ref_image` 节点绑定)**。
- 系统自动注入环境光影融合指令，确保人物边缘色溢与地面接触阴影真实自然。

## 引擎配置（零本地 GPU）
进入左侧 **「引擎与设置」** 填写并保存（或复制 `.env.example` 为 `.env`）：
- `flux_fal`：写实毛孔、敦煌质感、胶片与高定影棚首选
- `openai_gpt`：仙侠/战损/冰晶/血月大特效与复杂多图融合首选（已自动在 `gpt-image-2+` 省略旧版 `input_fidelity`）
- `seedream`：电商批量换景、服装上身、节日爆款跑量
- `runninghub`：云端 ComfyUI 混合工作流（IC-Light / 锁脸 / 商品 Logo 无损回贴），节点绑定见 `templates/comfy/*.yaml`

## 运行自检测试

```powershell
.\.venv\Scripts\python.exe -m unittest tests/test_studio.py -v
```
