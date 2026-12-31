from __future__ import annotations

import os
from pathlib import Path
from typing import Dict

BASE_DIR = Path(__file__).resolve().parent.parent
WORKSPACE = Path(os.environ.get("STUDIO_WORKSPACE") or BASE_DIR)
TEMPLATES_DIR = WORKSPACE / "templates"
WEB_DIR = BASE_DIR / "web"


def _load_dotenv(env_path: Path) -> None:
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


_load_dotenv(WORKSPACE / ".env")


class Config:
    host: str = os.getenv("STUDIO_HOST", "127.0.0.1")
    port: int = int(os.getenv("STUDIO_PORT", "8000"))
    data_dir: Path = Path(os.getenv("STUDIO_DATA_DIR", str(BASE_DIR / "data")))
    max_concurrency: int = max(1, min(12, int(os.getenv("STUDIO_MAX_CONCURRENCY", "3"))))
    default_provider: str = os.getenv("STUDIO_DEFAULT_PROVIDER", "mock")
    default_watermark_text: str = os.getenv(
        "STUDIO_DEFAULT_WATERMARK_TEXT", "样片预览 · 确认后交付无水印原图"
    )
    usd_to_cny: float = float(os.getenv("USD_TO_CNY", "7.25"))

    def ensure_dirs(self) -> None:
        self.data_dir = self.data_dir.resolve()
        for sub in ("uploads", "outputs", "previews", "compares", "exports", "template_samples"):
            (self.data_dir / sub).mkdir(parents=True, exist_ok=True)
        TEMPLATES_DIR.mkdir(parents=True, exist_ok=True)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "studio.db"


config = Config()
config.ensure_dirs()

# Settings exposed in the UI settings drawer (env fallback names included)
SETTING_DEFS: Dict[str, Dict[str, object]] = {
    "default_provider": {
        "env": "STUDIO_DEFAULT_PROVIDER",
        "default": "mock",
        "secret": False,
        "label": "默认调度引擎",
    },
    "max_concurrency": {
        "env": "STUDIO_MAX_CONCURRENCY",
        "default": "3",
        "secret": False,
        "label": "最大并发任务数",
    },
    "usd_to_cny": {
        "env": "USD_TO_CNY",
        "default": "7.25",
        "secret": False,
        "label": "美元汇率 (USD→CNY)",
    },
    "watermark_text": {
        "env": "STUDIO_DEFAULT_WATERMARK_TEXT",
        "default": "样片预览 · 确认后交付无水印原图",
        "secret": False,
        "label": "预览水印文字",
    },
    "studio_access_password": {
        "env": "STUDIO_ACCESS_PASSWORD",
        "default": "",
        "secret": True,
        "label": "工作台访问密码 (留空免登录)",
    },
    "enable_vision_qa": {
        "env": "STUDIO_ENABLE_VISION_QA",
        "default": "false",
        "secret": False,
        "label": "开启 VLM 视觉毒舌质检",
    },
    "vision_qa_provider": {
        "env": "STUDIO_VISION_QA_PROVIDER",
        "default": "auto",
        "secret": False,
        "label": "视觉质检通道",
    },
    "vision_qa_model": {
        "env": "STUDIO_VISION_QA_MODEL",
        "default": "gpt-4.1-mini",
        "secret": False,
        "label": "视觉质检模型 ID",
    },
    # OpenAI GPT Image
    "openai_api_key": {
        "env": "OPENAI_API_KEY",
        "default": "",
        "secret": True,
        "label": "OpenAI / GPT Image API Key",
    },
    "openai_base_url": {
        "env": "OPENAI_BASE_URL",
        "default": "https://api.openai.com/v1",
        "secret": False,
        "label": "OpenAI Base URL",
    },
    "openai_image_model": {
        "env": "OPENAI_IMAGE_MODEL",
        "default": "gpt-image-2",
        "secret": False,
        "label": "GPT Image 模型 ID",
    },
    "openai_flat_cost_cny": {
        "env": "OPENAI_FLAT_COST_CNY",
        "default": "0.10",
        "secret": False,
        "label": "GPT 单张固定成本 (¥, 填0按官方估算)",
    },
    # Google Gemini / Nano Banana
    "gemini_api_key": {
        "env": "GEMINI_API_KEY",
        "default": "",
        "secret": True,
        "label": "Google Gemini API Key (Nano Banana)",
    },
    "gemini_base_url": {
        "env": "GEMINI_BASE_URL",
        "default": "https://generativelanguage.googleapis.com/v1beta",
        "secret": False,
        "label": "Gemini Base URL",
    },
    "gemini_image_model": {
        "env": "GEMINI_IMAGE_MODEL",
        "default": "gemini-3.1-flash-image",
        "secret": False,
        "label": "Gemini 生图/改图模型 ID",
    },
    "gemini_flat_cost_cny": {
        "env": "GEMINI_FLAT_COST_CNY",
        "default": "0",
        "secret": False,
        "label": "Gemini 单张固定成本 (¥, 填0按官方估算)",
    },
    # FLUX fal.ai
    "fal_key": {
        "env": "FAL_KEY",
        "default": "",
        "secret": True,
        "label": "fal.ai API Key (FLUX)",
    },
    "fal_queue_base_url": {
        "env": "FAL_QUEUE_BASE_URL",
        "default": "https://queue.fal.run",
        "secret": False,
        "label": "fal.ai 队列 Base URL",
    },
    "fal_flux_endpoint": {
        "env": "FAL_FLUX_ENDPOINT",
        "default": "blackforestlabs/flux-3.1/edit-image",
        "secret": False,
        "label": "FLUX 编辑端点 ID",
    },
    "fal_flux_resolution": {
        "env": "FAL_FLUX_RESOLUTION",
        "default": "auto",
        "secret": False,
        "label": "FLUX 输出分辨率档位",
    },
    "fal_safety_tolerance": {
        "env": "FAL_SAFETY_TOLERANCE",
        "default": "2",
        "secret": False,
        "label": "FLUX 安全容忍度 (0最严-4宽松)",
    },
    # ByteDance Seedream
    "ark_api_key": {
        "env": "ARK_API_KEY",
        "default": "",
        "secret": True,
        "label": "火山方舟 / BytePlus Ark Key (Seedream)",
    },
    "ark_base_url": {
        "env": "ARK_BASE_URL",
        "default": "https://ark.cn-beijing.volces.com/api/v3",
        "secret": False,
        "label": "Ark Base URL (国内火山 / 海外BytePlus)",
    },
    "seedream_model": {
        "env": "SEEDREAM_MODEL",
        "default": "doubao-seedream-5-5-261028",
        "secret": False,
        "label": "Seedream 模型 ID (国内doubao- / 海外dola-)",
    },
    "seedream_resolution": {
        "env": "SEEDREAM_RESOLUTION",
        "default": "2k",
        "secret": False,
        "label": "Seedream high 档分辨率上限",
    },
    # Alibaba Qwen-Image / Wan (DashScope)
    "dashscope_api_key": {
        "env": "DASHSCOPE_API_KEY",
        "default": "",
        "secret": True,
        "label": "阿里百炼 DashScope API Key (Qwen/Wan)",
    },
    "dashscope_base_url": {
        "env": "DASHSCOPE_BASE_URL",
        "default": "https://dashscope.aliyuncs.com/api/v1",
        "secret": False,
        "label": "DashScope Base URL",
    },
    "dashscope_image_model": {
        "env": "DASHSCOPE_IMAGE_MODEL",
        "default": "qwen-image-edit-max",
        "secret": False,
        "label": "Qwen/Wan 改图模型 ID",
    },
    "dashscope_flat_cost_cny": {
        "env": "DASHSCOPE_FLAT_COST_CNY",
        "default": "0",
        "secret": False,
        "label": "Qwen/Wan 单张固定成本 (¥, 填0按估算)",
    },
    # RunningHub ComfyUI
    "runninghub_api_key": {
        "env": "RUNNINGHUB_API_KEY",
        "default": "",
        "secret": True,
        "label": "RunningHub API Key",
    },
    "runninghub_base_url": {
        "env": "RUNNINGHUB_BASE_URL",
        "default": "https://www.runninghub.cn",
        "secret": False,
        "label": "RunningHub Base URL (.cn / .ai)",
    },
    "runninghub_default_workflow_id": {
        "env": "RUNNINGHUB_DEFAULT_WORKFLOW_ID",
        "default": "",
        "secret": False,
        "label": "RunningHub 默认工作流 ID",
    },
    # Multi-channel custom gateway (JSON array, keys redacted on read)
    "custom_channels_json": {
        "env": "STUDIO_CUSTOM_CHANNELS_JSON",
        "default": "[]",
        "secret": False,
        "label": "自定义多渠道配置 (JSON)",
    },
}

PROVIDER_LABELS: Dict[str, str] = {
    "mock": "本地演示引擎 (Mock · 零成本)",
    "openai_gpt": "OpenAI GPT Image",
    "gemini": "Google Gemini (Nano Banana)",
    "flux_fal": "FLUX Edit (fal.ai)",
    "seedream": "Seedream (火山方舟/Ark)",
    "qwen_wan": "Qwen-Image / 万相 Wan (百炼)",
    "runninghub": "RunningHub (ComfyUI 云工作流)",
    "custom_api": "自定义聚合渠道",
}

PROVIDER_SHORT_LABELS: Dict[str, str] = {
    "mock": "Mock 演示",
    "openai_gpt": "GPT Image",
    "gemini": "Gemini",
    "flux_fal": "FLUX",
    "seedream": "Seedream",
    "qwen_wan": "Qwen/Wan",
    "runninghub": "RunningHub",
    "custom_api": "自定义渠道",
}


def mask_secret(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 8:
        return "****"
    return f"{value[:4]}****{value[-4:]}"
