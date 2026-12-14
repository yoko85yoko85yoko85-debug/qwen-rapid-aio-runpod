"""RunPod Serverless worker: Qwen-Image-Edit Rapid AIO NSFW v19 (GGUF Q6_K).

Runs a headless ComfyUI (models baked into the image) and queues the same
edit graph as the Pod workflow in install.sh: UnetLoaderGGUF ->
ModelSamplingAuraFlow(3.1) -> CFGNorm(1) -> KSampler, with
TextEncodeQwenImageEditPlus conditioning and index_timestep_zero
reference latents. Output PNGs carry no metadata (--disable-metadata).

Job input (Rapid Studio format also accepted: "images" instead of
"images_base64", plus "size": auto|1024x1024|832x1216|1216x832;
the output then also carries the image under "image"):
  {
    "image_base64": "...",            # or "images_base64": [1..3 images]
    "prompt": "edit instruction",
    "negative_prompt": "",            # optional
    "steps": 6,                       # 4-8, default 6
    "cfg": 1.0,                       # default 1.0
    "sampler": "er_sde",              # er_sde | euler_ancestral | euler
    "scheduler": "beta",              # beta | simple | normal
    "seed": 123                       # optional, random when omitted
  }
  {"diagnose": true} returns worker/GPU/node diagnostics without generating.

Output: {"image_base64": ..., "seed": ..., "steps": ...,
         "worker_version": ..., "elapsed_seconds": ...}
"""
import base64
import io
import json
import os
import random
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import runpod
from PIL import Image

WORKER_VERSION = "qwen-rapid-v19-q6k-v1"
COMFY_DIR = Path(os.environ.get("COMFY_DIR", "/opt/ComfyUI"))
COMFY_PORT = int(os.environ.get("COMFY_PORT", "8188"))
COMFY_URL = f"http://127.0.0.1:{COMFY_PORT}"
LOG_PATH = Path("/tmp/comfyui.log")

UNET_NAME = "Qwen-Rapid-AIO-NSFW-v19_Q6_K.gguf"
CLIP_NAME = "qwen_2.5_vl_7b_fp8_scaled.safetensors"
VAE_NAME = "qwen_image_vae.safetensors"
REQUIRED_NODES = [
    "UnetLoaderGGUF", "TextEncodeQwenImageEditPlus",
    "FluxKontextImageScale", "FluxKontextMultiReferenceLatentMethod",
    "ModelSamplingAuraFlow", "CFGNorm",
]
SAMPLERS = {"er_sde", "euler_ancestral", "euler"}
SCHEDULERS = {"beta", "simple", "normal"}
Image.MAX_IMAGE_PIXELS = 20_000_000

_comfy_proc = None
_comfy_lock = threading.Lock()
phase = "registered"


def failure(error, failed_phase):
    return {
        "error": f"{failed_phase}: {type(error).__name__}: {error}"[:3000],
        "diagnostic": {
            "worker_version": WORKER_VERSION,
            "phase": failed_phase,
            "error_type": type(error).__name__,
            "traceback": traceback.format_exc(limit=6)[-3000:],
        },
    }


def http_json(path, payload=None, timeout=30):
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(COMFY_URL + path, data=data,
                                 headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


def log_tail(lines=40):
    try:
        return "\n".join(
            LOG_PATH.read_text(errors="replace").splitlines()[-lines:])
    except OSError:
        return "(no ComfyUI log)"


def ensure_comfy():
    """Start ComfyUI once and wait until it answers with the GGUF node."""
    global _comfy_proc, phase
    with _comfy_lock:
        if _comfy_proc is not None and _comfy_proc.poll() is None:
            return
        phase = "comfy_start"
        log = LOG_PATH.open("ab")
        _comfy_proc = subprocess.Popen(
            [sys.executable, str(COMFY_DIR / "main.py"),
             "--listen", "127.0.0.1", "--port", str(COMFY_PORT),
             "--disable-metadata", "--preview-method", "none"],
            cwd=COMFY_DIR, stdout=log, stderr=subprocess.STDOUT,
        )
        deadline = time.monotonic() + 600
        while time.monotonic() < deadline:
            if _comfy_proc.poll() is not None:
                raise RuntimeError(
                    f"ComfyUI exited early.\n{log_tail()}")
            try:
                http_json("/system_stats", timeout=5)
                break
            except (urllib.error.URLError, TimeoutError, ConnectionError):
                time.sleep(2)
        else:
            raise RuntimeError(f"ComfyUI did not start.\n{log_tail()}")
        info = http_json("/object_info/UnetLoaderGGUF", timeout=30)
        if "UnetLoaderGGUF" not in info:
            raise RuntimeError(
                f"UnetLoaderGGUF node missing.\n{log_tail()}")
        phase = "comfy_ready"


SIZES = {"auto", "1024x1024", "832x1216", "1216x832"}


def build_graph(filenames, prompt, negative, steps, cfg, sampler,
                scheduler, seed, prefix, size="auto"):
    graph = {
        "1": {"class_type": "UnetLoaderGGUF",
              "inputs": {"unet_name": UNET_NAME}},
        "2": {"class_type": "ModelSamplingAuraFlow",
              "inputs": {"model": ["1", 0], "shift": 3.1}},
        "3": {"class_type": "CFGNorm",
              "inputs": {"model": ["2", 0], "strength": 1}},
        "4": {"class_type": "CLIPLoader",
              "inputs": {"clip_name": CLIP_NAME, "type": "qwen_image",
                         "device": "default"}},
        "5": {"class_type": "VAELoader",
              "inputs": {"vae_name": VAE_NAME}},
    }
    scale_ids = []
    for i, name in enumerate(filenames):
        load_id, scale_id = str(10 + i * 2), str(11 + i * 2)
        graph[load_id] = {"class_type": "LoadImage",
                          "inputs": {"image": name}}
        if i == 0 and size != "auto":
            width, height = (int(x) for x in size.split("x"))
            graph[scale_id] = {
                "class_type": "ImageScale",
                "inputs": {"image": [load_id, 0], "width": width,
                           "height": height, "upscale_method": "lanczos",
                           "crop": "center"}}
        else:
            graph[scale_id] = {"class_type": "FluxKontextImageScale",
                               "inputs": {"image": [load_id, 0]}}
        scale_ids.append(scale_id)

    def encode(text):
        inputs = {"clip": ["4", 0], "vae": ["5", 0], "prompt": text}
        for i, scale_id in enumerate(scale_ids):
            inputs[f"image{i + 1}"] = [scale_id, 0]
        return {"class_type": "TextEncodeQwenImageEditPlus",
                "inputs": inputs}

    graph["20"] = encode(prompt)
    graph["21"] = encode(negative)
    for node_id, src in (("22", "20"), ("23", "21")):
        graph[node_id] = {
            "class_type": "FluxKontextMultiReferenceLatentMethod",
            "inputs": {"conditioning": [src, 0],
                       "reference_latents_method": "index_timestep_zero"},
        }
    graph["24"] = {"class_type": "VAEEncode",
                   "inputs": {"pixels": [scale_ids[0], 0], "vae": ["5", 0]}}
    graph["25"] = {"class_type": "KSampler",
                   "inputs": {"model": ["3", 0], "positive": ["22", 0],
                              "negative": ["23", 0],
                              "latent_image": ["24", 0], "seed": seed,
                              "steps": steps, "cfg": cfg,
                              "sampler_name": sampler,
                              "scheduler": scheduler, "denoise": 1.0}}
    graph["26"] = {"class_type": "VAEDecode",
                   "inputs": {"samples": ["25", 0], "vae": ["5", 0]}}
    graph["27"] = {"class_type": "SaveImage",
                   "inputs": {"images": ["26", 0],
                              "filename_prefix": prefix}}
    return graph


def parse_request(p):
    if not isinstance(p, dict):
        raise ValueError("input must be an object")
    prompt = p.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("prompt is required")
    if len(prompt) > 4000:
        raise ValueError("prompt is too long (max 4000 chars)")
    negative = p.get("negative_prompt", "")
    if not isinstance(negative, str) or len(negative) > 4000:
        raise ValueError("negative_prompt must be a string up to 4000 chars")

    images = p.get("images_base64", p.get("images"))
    if images is None and p.get("image_base64") is not None:
        images = [p["image_base64"]]
    if (not isinstance(images, list) or not 1 <= len(images) <= 3
            or not all(isinstance(x, str) and x for x in images)):
        raise ValueError("image_base64 or images_base64 (1-3 images) "
                         "is required")

    steps = p.get("steps", 6)
    if not isinstance(steps, int) or isinstance(steps, bool) \
            or not 4 <= steps <= 8:
        raise ValueError("steps must be an integer between 4 and 8")
    cfg = p.get("cfg", 1.0)
    if not isinstance(cfg, (int, float)) or isinstance(cfg, bool) \
            or not 0.5 <= float(cfg) <= 2.0:
        raise ValueError("cfg must be between 0.5 and 2.0")
    sampler = p.get("sampler", "er_sde")
    if sampler not in SAMPLERS:
        raise ValueError(f"sampler must be one of {sorted(SAMPLERS)}")
    scheduler = p.get("scheduler", "beta")
    if scheduler not in SCHEDULERS:
        raise ValueError(f"scheduler must be one of {sorted(SCHEDULERS)}")
    seed = p.get("seed")
    if seed is None:
        seed = random.randint(0, 2**31 - 1)
    if not isinstance(seed, int) or isinstance(seed, bool) or seed < 0:
        raise ValueError("seed must be a non-negative integer")

    size = p.get("size", "auto")
    if size not in SIZES:
        raise ValueError(f"size must be one of {sorted(SIZES)}")
    return {
        "prompt": prompt.strip(), "negative": negative.strip(),
        "images": images, "steps": steps, "cfg": float(cfg),
        "sampler": sampler, "scheduler": scheduler, "seed": seed,
        "size": size,
    }


def save_input_images(images_b64, job_tag):
    names = []
    input_dir = COMFY_DIR / "input"
    input_dir.mkdir(parents=True, exist_ok=True)
    for i, encoded in enumerate(images_b64):
        if encoded.startswith("data:"):
            encoded = encoded.split(",", 1)[-1]
        raw = base64.b64decode(encoded, validate=True)
        if len(raw) > 20 * 1024 * 1024:
            raise ValueError("input image is too large (max 20 MB)")
        with Image.open(io.BytesIO(raw)) as img:
            img = img.convert("RGB")
            name = f"{job_tag}_{i}.png"
            img.save(input_dir / name, format="PNG")
        names.append(name)
    return names


def diagnose():
    global phase
    report = {"worker_version": WORKER_VERSION}
    try:
        phase = "gpu"
        import torch
        report["cuda_available"] = torch.cuda.is_available()
        if torch.cuda.is_available():
            report["gpu"] = torch.cuda.get_device_name(0)
            free, total = torch.cuda.mem_get_info(0)
            report["vram_free_gib"] = round(free / 2**30, 2)
            report["vram_total_gib"] = round(total / 2**30, 2)
        phase = "model_files"
        for rel in (f"models/unet/{UNET_NAME}",
                    f"models/text_encoders/{CLIP_NAME}",
                    f"models/vae/{VAE_NAME}"):
            path = COMFY_DIR / rel
            report[rel] = path.stat().st_size if path.exists() else None
        ensure_comfy()
        phase = "nodes"
        missing = []
        for node in REQUIRED_NODES:
            info = http_json(f"/object_info/{node}", timeout=30)
            if node not in info:
                missing.append(node)
        report["missing_nodes"] = missing
        report["ok"] = not missing and report.get("cuda_available", False)
        phase = "diagnostic_complete"
        return {"diagnostic": report}
    except Exception as error:
        output = failure(error, phase)
        output["diagnostic"].update(report)
        output["diagnostic"]["ok"] = False
        return output


def generate(req):
    global phase
    started = time.monotonic()
    ensure_comfy()
    job_tag = f"job_{uuid.uuid4().hex[:12]}"
    filenames = []
    output_path = None
    try:
        phase = "input_images"
        filenames = save_input_images(req["images"], job_tag)
        phase = "queue"
        graph = build_graph(filenames, req["prompt"], req["negative"],
                            req["steps"], req["cfg"], req["sampler"],
                            req["scheduler"], req["seed"], job_tag,
                            req["size"])
        queued = http_json("/prompt",
                           {"prompt": graph, "client_id": job_tag},
                           timeout=60)
        prompt_id = queued.get("prompt_id")
        if not prompt_id:
            raise RuntimeError(f"ComfyUI did not queue the job: {queued}")
        phase = "sampling"
        deadline = time.monotonic() + 1100
        history = None
        while time.monotonic() < deadline:
            result = http_json(f"/history/{prompt_id}", timeout=30)
            if prompt_id in result:
                history = result[prompt_id]
                break
            time.sleep(1)
        if history is None:
            raise RuntimeError("generation timed out after 1100s")
        status = history.get("status", {})
        if status.get("status_str") == "error":
            messages = json.dumps(status.get("messages", []))[:2000]
            raise RuntimeError(f"ComfyUI execution error: {messages}")
        images = (history.get("outputs", {}).get("27", {})
                  .get("images", []))
        if not images:
            raise RuntimeError(f"no output image in history: "
                               f"{json.dumps(history)[:1000]}")
        first = images[0]
        output_path = (COMFY_DIR / "output" / first.get("subfolder", "")
                       / first["filename"])
        phase = "output"
        encoded = base64.b64encode(output_path.read_bytes()).decode()
        return {
            "image": encoded,
            "image_base64": encoded,
            "seed": req["seed"],
            "steps": req["steps"],
            "sampler": req["sampler"],
            "scheduler": req["scheduler"],
            "worker_version": WORKER_VERSION,
            "elapsed_seconds": round(time.monotonic() - started, 1),
        }
    finally:
        for name in filenames:
            (COMFY_DIR / "input" / name).unlink(missing_ok=True)
        if output_path is not None:
            output_path.unlink(missing_ok=True)


def handler(job):
    global phase
    try:
        payload = job.get("input") or {}
        if payload.get("diagnose"):
            return diagnose()
        phase = "parse"
        return generate(parse_request(payload))
    except Exception as error:
        return failure(error, phase)


if __name__ == "__main__":
    runpod.serverless.start({"handler": handler})
