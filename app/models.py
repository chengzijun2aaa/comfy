from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field


class RunningHubNodeBinding(BaseModel):
    node_id: str
    field_name: str
    source: Literal["input_image", "ref_image", "prompt", "negative_prompt", "seed", "aspect_ratio", "literal"] = "literal"
    literal_value: Optional[Any] = None


class RunningHubConfig(BaseModel):
    workflow_id: str = ""
    bindings: List[RunningHubNodeBinding] = Field(default_factory=list)


class FinishingProfile(BaseModel):
    preset: Literal["none", "clean_studio", "warm_film", "cool_editorial", "food_amber", "soft_korean", "crisp_interior"] = "clean_studio"
    grain: float = Field(default=0.018, ge=0.0, le=0.12)
    contrast: float = Field(default=1.04, ge=0.7, le=1.4)
    saturation: float = Field(default=1.02, ge=0.0, le=1.5)
    warmth: float = Field(default=0.0, ge=-0.25, le=0.25)
    sharpen: float = Field(default=0.35, ge=0.0, le=1.5)
    vignette: float = Field(default=0.08, ge=0.0, le=0.4)


class TemplateSpec(BaseModel):
    id: str = Field(..., pattern=r"^[a-zA-Z0-9_-]{2,64}$")
    code: str
    name: str
    category: Literal["pro_photo", "portrait", "cosplay", "scene_vfx", "commercial_portrait", "ecommerce", "local_biz", "comfy", "food", "interior"]
    category_label: str
    subcategory: str = "general"
    subcategory_label: str = "通用风格"
    description: str
    viral_hook: str = ""
    vfx_elements: List[str] = Field(default_factory=list)
    difficulty: Literal["入门直出", "进阶特效", "高定爆款"] = "进阶特效"
    ref_guide: str = ""
    tags: List[str] = Field(default_factory=list)
    default_provider: Literal["mock", "openai_gpt", "gemini", "flux_fal", "seedream", "qwen_wan", "runninghub", "custom_api"] = "flux_fal"
    recommended_providers: List[str] = Field(default_factory=lambda: ["flux_fal", "openai_gpt", "gemini", "seedream"])
    default_quality: Literal["low", "medium", "high"] = "medium"
    default_aspect_ratio: str = "3:4"
    default_fx_intensity: Literal["克制真实", "标准出片", "电影强化"] = "标准出片"
    est_cost_usd: float = 0.05
    suggested_price_cny: float = 39.0
    accent_from: str = "#2b303a"
    accent_to: str = "#111317"
    prompt_template: str
    realism_suffix: str = (
        "Shot on full-frame camera, natural optical depth of field, authentic micro-textures, "
        "subtle skin pores or material grain preserved, realistic contact shadows and bounce light, "
        "cohesive color science, no plastic sheen, no waxy over-smoothing, no cheap AI HDR halo."
    )
    negative_constraints: str = (
        "Do not alter facial identity, eye shape, brand logos, printed typography, product shape, "
        "wig color/cut, costume patterns, or authentic material weave. Avoid waxy skin, floating cutouts, "
        "deformed hands, garbled text, or cartoonish oversaturation."
    )
    preserve_defaults: str = "严格保留人物骨相五官、真实肤质纹理、服化道纹路与文字细节"
    finishing: FinishingProfile = Field(default_factory=FinishingProfile)
    workflow_ref: str = ""
    runninghub: RunningHubConfig = Field(default_factory=RunningHubConfig)
    sort_order: int = 100


class OrderCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    customer: str = Field(default="", max_length=120)
    profile_id: Optional[str] = None
    quoted_price_cny: float = Field(default=0.0, ge=0.0)
    notes: str = Field(default="", max_length=2000)


class GroupCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    template_id: str
    provider_override: Optional[str] = None
    preserve_notes: str = Field(default="", max_length=500)
    extra_prompt: str = Field(default="", max_length=1000)
    fx_intensity: Optional[Literal["克制真实", "标准出片", "电影强化"]] = None
    variants_per_image: int = Field(default=1, ge=1, le=4)
    quality: Optional[Literal["low", "medium", "high"]] = None
    aspect_ratio: Optional[str] = None


class GroupUpdate(BaseModel):
    name: Optional[str] = None
    template_id: Optional[str] = None
    provider_override: Optional[str] = None
    preserve_notes: Optional[str] = None
    extra_prompt: Optional[str] = None
    fx_intensity: Optional[Literal["克制真实", "标准出片", "电影强化"]] = None
    variants_per_image: Optional[int] = Field(default=None, ge=1, le=4)
    quality: Optional[Literal["low", "medium", "high"]] = None
    aspect_ratio: Optional[str] = None


class ReviewUpdate(BaseModel):
    review_status: Literal["pending", "approved", "rejected"]


class SettingsUpdate(BaseModel):
    values: Dict[str, str]


class ExportRequest(BaseModel):
    mode: Literal["approved_clean", "all_clean", "watermarked_preview", "compare_sheets", "full_bundle", "xhs_kit"] = "approved_clean"
    watermark_text: Optional[str] = None
    include_manifest: bool | None = None


class ProfileCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    kind: Literal["client", "cos_char", "brand"] = "cos_char"
    preserve_notes: str = Field(default="", max_length=800)
    extra_prompt: str = Field(default="", max_length=800)
    preferred_provider: str = Field(default="")
    preferred_template_id: str = Field(default="")
    watermark_text: str = Field(default="", max_length=120)
    discount_rate: float = Field(default=1.0, ge=0.5, le=1.5)
    notes: str = Field(default="", max_length=1000)


class ProfileUpdate(BaseModel):
    name: Optional[str] = None
    kind: Optional[Literal["client", "cos_char", "brand"]] = None
    preserve_notes: Optional[str] = None
    extra_prompt: Optional[str] = None
    preferred_provider: Optional[str] = None
    preferred_template_id: Optional[str] = None
    watermark_text: Optional[str] = None
    discount_rate: Optional[float] = Field(default=None, ge=0.5, le=1.5)
    notes: Optional[str] = None


class PkRaceRequest(BaseModel):
    budget_cny: float | None = Field(None, ge=0, le=1000000, allow_inf_nan=False)
    quote_id: str = Field("", max_length=64)
    group_id: str
    providers: List[str] = Field(..., min_length=1, max_length=5)
    item_ids: Optional[List[str]] = None
    quality: Optional[Literal["low", "medium", "high"]] = None


class PricingEstimateRequest(BaseModel):
    template_id: str
    image_count: int = Field(default=6, ge=1, le=500)
    quality: Literal["low", "medium", "high"] = "medium"
    variants: int = Field(default=2, ge=1, le=5)
    retry_factor: float = Field(default=1.25, ge=1.0, le=3.0)
    rush_multiplier: float = Field(default=1.0, ge=1.0, le=2.5)
    discount_rate: float = Field(default=1.0, ge=0.5, le=1.2)


class RunOrderRequest(BaseModel):
    provider_override: Optional[str] = None
    force_rerun: bool = False
    group_ids: Optional[List[str]] = None
    only_rejected: bool = False


class TemplateRawUpdate(BaseModel):
    yaml_content: str


class WorkflowImportRequest(BaseModel):
    id: str = Field(..., pattern=r"^[a-zA-Z0-9_-]{2,64}$")
    raw_json: str


class WorkflowBindRequest(BaseModel):
    workflow_ref: str = ""
    runninghub_workflow_id: str = ""
    bindings: List[RunningHubNodeBinding] = Field(default_factory=list)
    set_as_default_provider: bool = False
