"""Optional local OpenCL kernels. CPU mode needs no GPU runtime."""
from functools import lru_cache
from threading import RLock

import numpy as np
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from PIL import Image

from .config import config

router = APIRouter()
lock = RLock()
last = "尚未执行"
program = """
kernel void sharpen(global const uchar *src, global const uchar *gray,
                    global const uchar *low, float strength, global uchar *out) {
    int i=get_global_id(0);
    int d=(int)gray[i]-low[i];
    float gain=fmax(0.f, (float)abs(d)-4.f);
    int change=convert_int_rte(sign((float)d)*strength*16.f*tanh(gain/18.f));
    int3 rgb=convert_int3(vload3(i,src));
    change=clamp(change,-min(rgb.x,min(rgb.y,rgb.z)),255-max(rgb.x,max(rgb.y,rgb.z)));
    vstore3(convert_uchar3(rgb+change),i,out);
}
kernel void tone(global const uchar *src, global const uchar *lut, global uchar *out) {
    int i=get_global_id(0);
    vstore3((uchar3)(lut[src[i*3]],lut[src[i*3+1]],lut[src[i*3+2]]),i,out);
}
kernel void skin(global const uchar *src,int width,int radius,float sigma,global uchar *out) {
    int i=get_global_id(0);
    int center=(i/width+radius)*(width+2*radius)+i%width+radius;
    float3 pixel=convert_float3(vload3(center,src));
    float3 sum=(float3)(0.f);
    float total=0.f;
    for(int y=-radius;y<=radius;y++)for(int x=-radius;x<=radius;x++){
        int r=x*x+y*y;
        if(r>radius*radius) continue;
        float3 sampleRGB=convert_float3(vload3(center+y*(width+2*radius)+x,src));
        float3 diff=fabs(pixel-sampleRGB);
        float d=diff.x+diff.y+diff.z;
        float weight=exp(-.5f*(r/(sigma*sigma)+d*d/1024.f));
        sum+=weight*sampleRGB;
        total+=weight;
    }
    vstore3(convert_uchar3_sat_rte(sum/total),i,out);
}
"""


def preference():
    try:
        return (config.data_dir/"compute.txt").read_text("utf8").strip() or "cpu"
    except OSError:
        return "cpu"


@lru_cache(maxsize=1)
def devices():
    import pyopencl as cl
    found = {}
    for platform in cl.get_platforms():
        try:
            for device in platform.get_devices(cl.device_type.GPU):
                key = f"{device.vendor.strip()} / {device.name.strip()}"
                if key in found:
                    key += f" #{len(found)+1}"
                found[key] = device
        except cl.Error:
            continue
    return found


@lru_cache(maxsize=1)
def engine(key):
    import pyopencl as cl
    device = devices().get(key)
    if device is None:
        raise RuntimeError("设备不可用")
    ctx = cl.Context([device])
    built = cl.Program(ctx, program).build()
    return cl.CommandQueue(ctx), {n: cl.Kernel(built,n) for n in ("sharpen","tone","skin")}


def execute(key, name, shape, *args):
    import pyopencl as cl
    queue, kernels = engine(key)
    flags = cl.mem_flags
    inputs = [cl.Buffer(queue.context, flags.READ_ONLY | flags.COPY_HOST_PTR,
                        hostbuf=np.ascontiguousarray(a)) if isinstance(a,np.ndarray) else a for a in args]
    out = np.empty(shape,np.uint8)
    dest = cl.Buffer(queue.context, flags.WRITE_ONLY, out.nbytes)
    kernels[name](queue, (out.size//3,), None, *inputs, dest)
    cl.enqueue_copy(queue,out,dest,is_blocking=True)
    return out


def run(name, shape, *args):
    global last
    key = preference()
    if key == "cpu":
        last = "CPU"
        return None
    with lock:
        try:
            result = execute(key,name,shape,*args)
            last = key
            return result
        except Exception as exc:
            last = f"已回退 CPU · {type(exc).__name__}，请检查显卡驱动和显存"
            return None


def process(image, name, *args):
    if preference() == "cpu":
        return None
    result = Image.new("RGB", image.size)
    for top in range(0,image.height,256):
        box = (0,top,image.width,min(top+256,image.height))
        rgb = np.asarray(image.crop(box))
        inputs = [np.asarray(a.crop(box)) if isinstance(a,Image.Image) else a for a in args]
        block = run(name,rgb.shape,rgb,*inputs)
        if block is None:
            return None
        result.paste(Image.fromarray(block),box)
    return result


class Choice(BaseModel):
    device: str = Field(max_length=512)


@router.get("/api/compute")
def status():
    try:
        names = list(devices())
    except Exception:
        names = []
    return dict(device=preference(), devices=names, last=last)


def samples():
    """Small deterministic fixtures, independent of customer images and preferences."""
    import cv2
    y, x = np.indices((37, 53))
    src = np.stack((3*x+y, x+4*y, 2*x+2*y), axis=2).astype(np.uint8)
    src[::3, ::2] += 24
    src[10:23, 20:34] = (255, 130, 0)
    lut = np.arange(255, -1, -1, dtype=np.uint8)
    yield "tone", "明暗映射", (src, lut), 255-src, 0

    gray = cv2.cvtColor(src, cv2.COLOR_RGB2GRAY)
    low = cv2.GaussianBlur(gray, (7, 7), 1.2)
    diff = gray.astype(np.int16) - low
    rgb = src.astype(np.int16)
    delta = np.rint(np.sign(diff)*12*np.tanh(np.maximum(np.abs(diff)-4, 0)/18))
    delta = np.clip(delta, -rgb.min(axis=2), 255-rgb.max(axis=2))
    expected = (rgb+delta[:,:,None]).astype(np.uint8)
    yield "sharpen", "细节锐化", (src, gray, low, np.float32(.75)), expected, 1

    padded = cv2.copyMakeBorder(src, 3, 3, 3, 3, cv2.BORDER_REFLECT_101)
    expected = cv2.bilateralFilter(src, 7, 32, 2)
    yield "skin", "自然肤质", (padded, np.int32(src.shape[1]), np.int32(3), np.float32(2)), expected, 1


@router.post("/api/compute/check")
def check(choice: Choice):
    with lock:
        key = choice.device
        if key == "cpu" or key not in status()["devices"]:
            raise HTTPException(422, "请选择已识别的 OpenCL 显卡")
        checks = []
        for name, label, args, expected, limit in samples():
            try:
                actual = execute(key, name, expected.shape, *args)
                if actual.shape != expected.shape or actual.dtype != expected.dtype:
                    raise ValueError()
                diff = np.abs(actual.astype(np.int16)-expected)
                peak = int(diff.max())
                ok = peak <= limit and diff.mean() <= .1
                reason = f"最大通道差 {peak}" if ok else "与 CPU 结果差异过大"
            except Exception:
                ok, reason = False, "执行失败，请检查 OpenCL 驱动"
            checks.append(dict(label=label, ok=bool(ok), reason=reason))
        return dict(device=key, checks=checks, ok=all(c["ok"] for c in checks))


@router.post("/api/compute")
def choose(choice: Choice):
    global last
    with lock:
        key = choice.device
        if key != "cpu":
            failed = [c["label"] for c in check(choice)["checks"] if not c["ok"]]
            if failed:
                raise HTTPException(422, "、".join(failed)+"自检失败，原设置未改变。")
        path = config.data_dir/"compute.txt"
        path.with_suffix(".tmp").write_text(key,"utf8")
        path.with_suffix(".tmp").replace(path)
        last = "CPU" if key == "cpu" else "自检通过 · "+key
        return status()
