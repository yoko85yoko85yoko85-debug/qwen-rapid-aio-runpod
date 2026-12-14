# Qwen Rapid AIO NSFW v19 Pod installer

[Rapid Studio（日本語アプリ・Pod／Serverless 対応）の設定手順](rapid/README.md)

Standalone RunPod installer for Phr00t's
Qwen-Image-Edit-Rapid-AIO NSFW v19 (GGUF Q6_K, Novice25
conversion) with the Comfy-Org Qwen2.5-VL fp8 text encoder and
Qwen-Image VAE.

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
- `QWEN_RAPID_DISABLE_METADATA=1` starts ComfyUI with
  `--disable-metadata` so saved PNGs carry no prompt/workflow.
- Needs a 24 GB-class GPU and ~31 GiB+ free disk (60 GB container
  disk recommended). Stops the ComfyUI currently holding the port,
  so do not run it while generating.

Built 2026-12-14; bash syntax, embedded Python, workflow link
validation and download-resume logic tested locally. Not yet run
on a Pod — first Pod run is the test.
