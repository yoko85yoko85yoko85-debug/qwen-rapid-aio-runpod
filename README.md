# Qwen Rapid AIO NSFW v19 Pod installer

Standalone RunPod installer for Phr00t's
Qwen-Image-Edit-Rapid-AIO NSFW v19 (GGUF Q6_K, Novice25
conversion) with the Comfy-Org Qwen2.5-VL fp8 text encoder and
Qwen-Image VAE.

[Rapid Studio（日本語アプリ・Pod／Serverless 対応）の設定手順](rapid/README.md)

Run on the Pod (Jupyter terminal):

```bash
curl -fL --retry 3 https://raw.githubusercontent.com/yoko85yoko85yoko85-debug/qwen-rapid-aio-runpod/main/install.sh -o /tmp/install-qwen-rapid-aio.sh && bash /tmp/install-qwen-rapid-aio.sh
```

- Installs to `/opt/qwen-rapid-aio` (own ComfyUI + ComfyUI-GGUF),
  serves on 8188 behind the template auth proxy when present.
- Downloads ~26.6 GB total, resumable, size + SHA256 verified.
- Workflows: `Qwen-Rapid-AIO-NSFW-v19-Edit` (1 image) and
  `-Edit-3Images`, Japanese labels, 6 steps / CFG 1 / er_sde / beta
  (author range 4-8 steps; euler_ancestral/beta also recommended).
- Restart after Pod reboot: `bash /opt/qwen-rapid-aio/start-qwen-rapid.sh`
- Saved PNGs carry no prompt/workflow metadata by default
  (`--disable-metadata`). Set `QWEN_RAPID_DISABLE_METADATA=0`
  to embed metadata instead.
- Needs a 24 GB-class GPU and ~31 GiB+ free disk (60 GB container
  disk recommended). Stops the ComfyUI currently holding the port,
  so do not run it while generating.

Built 2026-12-14; bash syntax, embedded Python, workflow link
validation and download-resume logic tested locally. Not yet run
on a Pod — first Pod run is the test.

## Serverless worker

`rapid/serverless/Dockerfile` + `handler.py` build a RunPod
Serverless worker with the same model baked into the image (headless
ComfyUI, metadata disabled), compatible with the Rapid Studio app.
Deploy via RunPod console: Serverless → New Endpoint → Import Git
Repository → this repo, branch `main`, Dockerfile path
`/rapid/serverless/Dockerfile`, build context `/rapid`.
Recommended endpoint settings: 24 GB+ GPU, max workers 1, active
workers 0, idle timeout 5-60s, execution timeout 900s+, container
disk 60 GB. No network volume or env vars needed.

Job input: `image_base64` (or `images_base64`, 1-3 images), `prompt`,
optional `negative_prompt`, `steps` (4-8, default 6), `cfg` (default
1.0), `sampler` (`er_sde` default), `scheduler` (`beta` default),
`seed`. `{"diagnose": true}` returns worker diagnostics. Output:
`image_base64` plus seed/steps/worker_version/elapsed_seconds.
