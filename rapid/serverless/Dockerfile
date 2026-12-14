# Qwen-Image-Edit Rapid AIO NSFW v19 (GGUF Q6_K) RunPod Serverless worker.
# Models are baked into the image (~26.6 GB), so cold starts only pay
# ComfyUI startup + model load: no per-worker download, no network volume.
# Build context is the REPO ROOT (COPY paths are root-relative).
# The same Dockerfile also lives at the repo root; use either path.
FROM pytorch/pytorch:2.8.0-cuda12.8-cudnn9-runtime

RUN apt-get update && apt-get install -y --no-install-recommends \
        git build-essential libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

# ComfyUI + GGUF node, pinned.
ARG COMFYUI_COMMIT=c377229cf226df12af1e182fc5dd6a5bb81dead1
ARG COMFYUI_GGUF_COMMIT=6ea2651e7df66d7585f6ffee804b20e92fb38b8a
RUN git clone https://github.com/Comfy-Org/ComfyUI.git /opt/ComfyUI \
    && git -C /opt/ComfyUI checkout "$COMFYUI_COMMIT" \
    && git clone https://github.com/city96/ComfyUI-GGUF.git \
        /opt/ComfyUI/custom_nodes/ComfyUI-GGUF \
    && git -C /opt/ComfyUI/custom_nodes/ComfyUI-GGUF \
        checkout "$COMFYUI_GGUF_COMMIT"

# Python deps. Torch comes from the base image; drop it (and torchvision,
# which ComfyUI only uses optionally) from ComfyUI's requirements so pip
# does not replace the CUDA build.
RUN grep -v -E '^(torch|torchvision)([<>=!~ ]|$)' \
        /opt/ComfyUI/requirements.txt > /tmp/comfy-requirements.txt \
    && pip install --no-cache-dir \
        runpod==1.7.9 \
        -r /tmp/comfy-requirements.txt \
        -r /opt/ComfyUI/custom_nodes/ComfyUI-GGUF/requirements.txt

WORKDIR /rapid

# Model files (SHA256-verified). Kept before the handler copy so handler
# changes do not invalidate this layer when build cache is available.
COPY rapid/serverless/models.py /rapid/models.py
RUN python /rapid/models.py /opt/ComfyUI

COPY rapid/serverless/handler.py /rapid/handler.py
RUN python -m py_compile /rapid/handler.py /rapid/models.py

ENV PYTHONUNBUFFERED=1
ENV TOKENIZERS_PARALLELISM=false
CMD ["python", "-u", "/rapid/handler.py"]
