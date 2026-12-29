"""Build the six API-format ComfyUI graphs and their editable inputs."""
import json
from pathlib import Path

TITLES = {"portrait": "女性写真", "daily": "小红书日常照", "product": "商业摄影"}
LOOKS = {
    "portrait": "editorial portrait, natural skin texture, soft studio key light",
    "daily": "candid lifestyle photo, ambient daylight, natural skin, environmental details",
    "product": "commercial product photography, realistic material, contact shadow, clean advertising layout",
}
MODES = {"edit": "原照精修", "compose": "受控生成"}
NEGATIVE = "illustration, distorted anatomy, extra fingers, watermark, blurry, plastic skin, duplicate objects"


def graph_id(flow, mode):
    return f"studio_{flow}_{mode}"


def uses_pose(flow, mode):
    return mode == "compose" and flow != "product"


def defaults(flow, mode):
    return dict(seed=352906, steps=26, cfg=6.0, face=.83, pose=.95, outfit=.52, scene=.35,
                denoise=1.0 if mode == "compose" else {"portrait":.32,"daily":.22,"product":.28}[flow])


def build(flow, mode, *, width=512, height=768, positive=None, negative=NEGATIVE, **settings):
    p = {**defaults(flow, mode), **settings}
    nodes = {}

    def add(key, kind, title, **inputs):
        nodes[str(key)] = {"class_type":kind, "inputs":inputs, "_meta":{"title":title}}
        return [str(key), 0]

    def load(key, slot, title):
        return add(key, "LoadImage", title, image=slot+".png")

    human = uses_pose(flow, mode)
    source = load(1, "source", "人脸近照" if human else "原图或合成底图")
    ckpt = add(10, "CheckpointLoaderSimple", "云端 SD 1.5 底模", ckpt_name="v1-5-pruned-emaonly.safetensors")
    pos = add(11, "CLIPTextEncode", "正向提示", clip=["10",1], text=positive or LOOKS[flow])
    neg = add(12, "CLIPTextEncode", "负向约束", clip=["10",1], text=negative)
    model = ckpt
    if human:
        pose = load(2, "pose", "姿势与机位参考")
        clothes = load(3, "outfit", "服装参考 · 无素材时权重为零")
        scene = load(4, "scene", "环境参考 · 无素材时权重为零")
        adapter = add(20, "IPAdapterUnifiedLoader", "人脸参考模型", model=model, preset="PLUS FACE (portraits)")
        face = add(21, "IPAdapter", "面部相似度", model=adapter, ipadapter=["20",1], image=source,
                   weight=p["face"], start_at=0., end_at=1., weight_type="standard")
        style = add(22, "IPAdapterUnifiedLoader", "服装与场景参考模型", model=face, preset="PLUS (high strength)")
        outfit = add(23, "IPAdapter", "服装参考强度", model=style, ipadapter=["22",1], image=clothes,
                     weight=p["outfit"], start_at=0., end_at=.82, weight_type="standard")
        model = add(24, "IPAdapter", "场景参考强度", model=outfit, ipadapter=["22",1], image=scene,
                    weight=p["scene"], start_at=0., end_at=.7, weight_type="style transfer")
        target = add(25, "ImageScale", "姿势图适配画幅", image=pose, upscale_method="lanczos", width=width, height=height, crop="center")
        skeleton = add(26, "DWPreprocessor", "提取身体与手部骨架", image=target, detect_hand="enable", detect_body="enable",
                       detect_face="disable", resolution=512, bbox_detector="yolox_l.onnx",
                       pose_estimator="dw-ll_ucoco_384.onnx", scale_stick_for_xinsr_cn="disable")
        control = add(27, "ControlNetLoader", "SD 1.5 OpenPose", control_net_name="control_v11p_sd15_openpose.pth")
        pos = add(28, "ControlNetApplyAdvanced", "锁定骨架布局", positive=pos, negative=neg, control_net=control,
                  image=skeleton, strength=p["pose"], start_percent=0., end_percent=.9)
        neg = ["28",1]
        latent = add(29, "EmptyLatentImage", "指定画幅 · 单张", width=width, height=height, batch_size=1)
    else:
        mask_image = load(2, "mask", "白色可修改 · 黑色保护")
        mask = add(30, "ImageToMask", "读取修改范围", image=mask_image, channel="red")
        encoded = add(31, "VAEEncode", "底图编码", pixels=source, vae=["10",2])
        latent = add(32, "SetLatentNoiseMask", "背景重绘" if mode=="compose" else "限定低强度精修区", samples=encoded, mask=mask)
    sample = add(40, "KSampler", "固定种子 · 单次采样", model=model, positive=pos, negative=neg, latent_image=latent,
                 seed=p["seed"], steps=p["steps"], cfg=p["cfg"], sampler_name="dpmpp_2m", scheduler="karras", denoise=p["denoise"])
    result = add(41, "VAEDecode", "解码", samples=sample, vae=["10",2])
    if not human:
        result = add(42, "ImageCompositeMasked", "回贴原图保护区", destination=source, source=result,
                     x=0, y=0, resize_source=False, mask=mask)
    add(50, "SaveImage", "成片", images=result, filename_prefix=graph_id(flow, mode))
    return nodes


META = {}
for flow, title in TITLES.items():
    for mode, label in MODES.items():
        pose = uses_pose(flow, mode)
        META[graph_id(flow, mode)] = dict(
            name=f"{title} · {label}", category="自由创作", engine="RunningHub API",
            summary=("人脸 + 服装 + 环境 → IPAdapter 分别调权 → 姿势图提取骨架 → ControlNet → 固定种子单张输出"
                     if pose else ("商品保护蒙版 → 背景重绘 → 商品原像素合成" if mode=="compose"
                                   else "原照编码 → 选区限制 → 低强度精修 → 原像素回贴")),
            required_nodes=["ComfyUI_IPAdapter_plus", "comfyui_controlnet_aux"] if pose else ["ComfyUI 内置节点"])


if __name__ == "__main__":
    for flow in TITLES:
        for mode in MODES:
            target = Path(__file__).resolve().parents[1] / "workflows" / (graph_id(flow, mode)+".json")
            target.write_text(json.dumps(build(flow, mode), ensure_ascii=False, indent=2)+"\n", "utf8")
