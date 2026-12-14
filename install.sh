#!/usr/bin/env bash
# Qwen-Image-Edit Rapid AIO NSFW v19 (GGUF Q6_K) standalone Pod installer.
#
# Installs its own ComfyUI + ComfyUI-GGUF under /opt/qwen-rapid-aio and
# starts it on port 8188 (behind the template auth proxy on 18188 when
# that proxy is present, same URL/password as usual).
#
# Model: Phr00t Qwen-Image-Edit-Rapid-AIO NSFW v19 (2511 base, NSFW and
# Lightning LoRAs baked in), GGUF Q6_K conversion by Novice25.
# Text encoder / VAE: Comfy-Org Qwen-Image repackaged files.
# All downloads are size- and SHA256-verified and resumable; re-running
# the script reuses verified files and restarts ComfyUI.
#
# Optional env:
#   QWEN_RAPID_PORT=8188              listen port (proxy-aware on 8188)
#   Metadata is disabled by default (--disable-metadata), so saved
#   PNGs carry no prompt/workflow. Set QWEN_RAPID_DISABLE_METADATA=0
#   to embed prompt/workflow metadata instead.
#   QWEN_RAPID_NO_START=1             install only, do not start ComfyUI
set -euo pipefail

ROOT="${QWEN_RAPID_ROOT:-/opt/qwen-rapid-aio}"
COMFY="$ROOT/ComfyUI"
PYTHON="${QWEN_RAPID_PYTHON:-python3}"

mkdir -p "$ROOT"
if [[ "$ROOT" == /opt/* && "$(findmnt -n -o TARGET -T "$ROOT")" != / ]]; then
    echo "Expected container root filesystem at $ROOT" >&2
    exit 1
fi
df -h "$ROOT"

"$PYTHON" - <<'PREFLIGHT'
import shutil
import sys
from pathlib import Path

try:
    import torch
except ImportError:
    sys.exit("PyTorch is not installed. Use a PyTorch/ComfyUI Pod template.")
if not torch.cuda.is_available():
    sys.exit("NVIDIA GPU was not detected; do not use a CPU Pod.")
name = torch.cuda.get_device_name(0)
vram_gb = torch.cuda.get_device_properties(0).total_memory / 2**30
print(f"GPU: {name} ({vram_gb:.1f} GiB VRAM)")
if vram_gb < 16:
    print("Warning: under 16 GiB VRAM this will offload heavily and be slow.")

# Free-space check: bytes still to download plus headroom for the
# ComfyUI clone and pip packages.
import os
root = Path(os.environ.get("QWEN_RAPID_ROOT", "/opt/qwen-rapid-aio"))
comfy = root / "ComfyUI"
files = [
    (comfy / "models/unet/Qwen-Rapid-AIO-NSFW-v19_Q6_K.gguf", 16994385376),
    (comfy / "models/text_encoders/qwen_2.5_vl_7b_fp8_scaled.safetensors",
     9384670680),
    (comfy / "models/vae/qwen_image_vae.safetensors", 253806246),
]
missing = 0
for path, size in files:
    have = path.stat().st_size if path.exists() else 0
    missing += max(0, size - min(have, size))
free = shutil.disk_usage(root).free
need = missing + 4 * 2**30
print(f"Download remaining: {missing / 2**30:.1f} GiB, "
      f"free disk: {free / 2**30:.1f} GiB")
if free < need:
    sys.exit(f"Not enough free disk: need about {need / 2**30:.1f} GiB "
             f"(models plus headroom). Use a larger container disk.")
PREFLIGHT

clone_once() {
    if [[ ! -d "$2/.git" ]]; then
        git clone --depth 1 "$1" "$2"
    fi
}

clone_once https://github.com/Comfy-Org/ComfyUI.git "$COMFY"
NODES="$COMFY/custom_nodes"
mkdir -p "$NODES" "$COMFY/input" \
    "$COMFY/models/unet" "$COMFY/models/text_encoders" "$COMFY/models/vae"
clone_once https://github.com/city96/ComfyUI-GGUF.git "$NODES/ComfyUI-GGUF"

"$PYTHON" -m pip install --no-cache-dir \
    -r "$COMFY/requirements.txt" \
    -r "$NODES/ComfyUI-GGUF/requirements.txt"

# --- Model downloads (resumable, SHA256-verified) ---------------------------
"$PYTHON" - "$COMFY" <<'DOWNLOAD'
import hashlib
import sys
import urllib.error
import urllib.request
from pathlib import Path

comfy = Path(sys.argv[1])
FILES = [
    (
        "https://huggingface.co/Novice25/Qwen-Image-Edit-Rapid-AIO-GGUF"
        "/resolve/main/v19/Qwen-Rapid-AIO-NSFW-v19_Q6_K.gguf",
        comfy / "models/unet/Qwen-Rapid-AIO-NSFW-v19_Q6_K.gguf",
        16994385376,
        "1d1721b9efe083109c0512f018c3c1c69ee522b1d62beb88467b9c99807834f4",
    ),
    (
        "https://huggingface.co/Comfy-Org/Qwen-Image/resolve/main"
        "/split_files/text_encoders/qwen_2.5_vl_7b_fp8_scaled.safetensors",
        comfy / "models/text_encoders/qwen_2.5_vl_7b_fp8_scaled.safetensors",
        9384670680,
        "cb5636d852a0ea6a9075ab1bef496c0db7aef13c02350571e388aea959c5c0b4",
    ),
    (
        "https://huggingface.co/Comfy-Org/Qwen-Image/resolve/main"
        "/split_files/vae/qwen_image_vae.safetensors",
        comfy / "models/vae/qwen_image_vae.safetensors",
        253806246,
        "a70580f0213e67967ee9c95f05bb400e8fb08307e017a924bf3441223e023d1f",
    ),
]


def sha256_of(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(4 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fetch(url, out, expected_size, expected_sha256):
    for attempt in range(1, 9):
        size = out.stat().st_size if out.exists() else 0
        if size > expected_size:
            out.unlink()
            size = 0
        if size == expected_size:
            if sha256_of(out) == expected_sha256:
                print(f"Verified: {out.name} ({size} bytes)", flush=True)
                return
            print(f"SHA256 mismatch for {out.name}; downloading again",
                  flush=True)
            out.unlink()
            size = 0
        headers = {"User-Agent": "qwen-rapid-aio-installer"}
        if size:
            headers["Range"] = f"bytes={size}-"
            print(f"Resuming {out.name} at {size / 2**30:.2f} GiB",
                  flush=True)
        else:
            print(f"Downloading {out.name} "
                  f"({expected_size / 2**30:.2f} GiB)", flush=True)
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=300) as resp:
                mode = "ab" if size and resp.status == 206 else "wb"
                done = size if mode == "ab" else 0
                next_report = done + 512 * 1024 * 1024
                with out.open(mode) as handle:
                    while True:
                        chunk = resp.read(4 * 1024 * 1024)
                        if not chunk:
                            break
                        handle.write(chunk)
                        done += len(chunk)
                        if done >= next_report:
                            print(f"  {out.name}: {done / 2**30:.2f}"
                                  f"/{expected_size / 2**30:.2f} GiB",
                                  flush=True)
                            next_report = done + 512 * 1024 * 1024
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            print(f"Download attempt {attempt} interrupted: {e}",
                  flush=True)
    sys.exit(f"Download did not complete: {out.name}; re-run to resume")


for url, out, size, sha256 in FILES:
    out.parent.mkdir(parents=True, exist_ok=True)
    fetch(url, out, size, sha256)
DOWNLOAD

# --- Workflows ---------------------------------------------------------------
# Regenerated on every run so wiring fixes always apply. Japanese titles on
# the controls the user touches. Settings per the Rapid AIO author for v19:
# CFG 1, 4-8 steps, er_sde/beta or euler_ancestral/beta.
"$PYTHON" - "$COMFY" <<'WORKFLOWS'
import json
import sys
from pathlib import Path

comfy = Path(sys.argv[1])

# Placeholder input so the workflow runs before the first upload.
sample = comfy / "input" / "input.png"
if not sample.exists():
    from PIL import Image
    Image.new("RGB", (1024, 1024), (128, 128, 128)).save(sample)


def node(nid, ntype, pos, size, title, inputs, outputs, widgets):
    return {
        "id": nid,
        "type": ntype,
        "pos": pos,
        "size": size,
        "flags": {},
        "order": nid,
        "mode": 0,
        "properties": {"Node name for S&R": ntype},
        "title": title,
        "inputs": inputs,
        "outputs": outputs,
        "widgets_values": widgets,
    }


def inp(name, typ):
    return {"name": name, "type": typ, "link": None}


def out(name, typ):
    return {"name": name, "type": typ, "links": [], "slot_index": 0}


def build(image_count):
    nodes = []
    links = []

    def add(*args):
        n = node(*args)
        nodes.append(n)
        return n

    def link(src, sslot, dst, dname, typ):
        lid = len(links) + 1
        dslot = next(i for i, x in enumerate(dst["inputs"])
                     if x["name"] == dname)
        assert dst["inputs"][dslot]["type"] == typ
        assert src["outputs"][sslot]["type"] == typ
        dst["inputs"][dslot]["link"] = lid
        src["outputs"][sslot]["links"].append(lid)
        links.append([lid, src["id"], sslot, dst["id"], dslot, typ])

    unet = add(1, "UnetLoaderGGUF", [40, 40], [360, 80],
               "モデル（Rapid AIO NSFW v19 Q6_K）", [],
               [out("MODEL", "MODEL")],
               ["Qwen-Rapid-AIO-NSFW-v19_Q6_K.gguf"])
    shift = add(2, "ModelSamplingAuraFlow", [40, 170], [360, 80],
                "シフト（3.1固定）", [inp("model", "MODEL")],
                [out("MODEL", "MODEL")], [3.1])
    cfgnorm = add(3, "CFGNorm", [40, 300], [360, 80],
                  "CFGノーム（1固定）", [inp("model", "MODEL")],
                  [out("patched_model", "MODEL")], [1])
    clip = add(4, "CLIPLoader", [40, 440], [360, 110],
               "テキストエンコーダー", [], [out("CLIP", "CLIP")],
               ["qwen_2.5_vl_7b_fp8_scaled.safetensors", "qwen_image",
                "default"])
    vae = add(5, "VAELoader", [40, 600], [360, 80],
              "VAE", [], [out("VAE", "VAE")],
              ["qwen_image_vae.safetensors"])

    scales = []
    for i in range(image_count):
        load = add(6 + i * 2, "LoadImage", [460, 40 + i * 380], [340, 320],
                   f"入力画像{'①②③'[i]}", [],
                   [out("IMAGE", "IMAGE"),
                    {"name": "MASK", "type": "MASK", "links": [],
                     "slot_index": 1}],
                   ["input.png", "image"])
        scale = add(7 + i * 2, "FluxKontextImageScale",
                    [460, 380 + i * 380], [340, 60],
                    f"画像{'①②③'[i]}サイズ調整",
                    [inp("image", "IMAGE")], [out("IMAGE", "IMAGE")], [])
        link(load, 0, scale, "image", "IMAGE")
        scales.append(scale)

    def encode(nid, y, title, prompt):
        inputs = [inp("clip", "CLIP"), inp("vae", "VAE")]
        inputs += [inp(f"image{i + 1}", "IMAGE")
                   for i in range(image_count)]
        return add(nid, "TextEncodeQwenImageEditPlus", [880, y],
                   [420, 240], title, inputs,
                   [out("CONDITIONING", "CONDITIONING")], [prompt])

    pos = encode(20, 40, "編集指示（英語で書く）",
                 "Keep the same person, face, expression, pose and "
                 "background. Change only: ")
    neg = encode(21, 340, "ネガティブ（空のまま）", "")
    ref_pos = add(22, "FluxKontextMultiReferenceLatentMethod", [1360, 40],
                  [340, 80], "参照方式（固定）",
                  [inp("conditioning", "CONDITIONING")],
                  [out("CONDITIONING", "CONDITIONING")],
                  ["index_timestep_zero"])
    ref_neg = add(23, "FluxKontextMultiReferenceLatentMethod", [1360, 340],
                  [340, 80], "参照方式（固定）",
                  [inp("conditioning", "CONDITIONING")],
                  [out("CONDITIONING", "CONDITIONING")],
                  ["index_timestep_zero"])
    vae_enc = add(24, "VAEEncode", [880, 640], [300, 80],
                  "入力画像を潜在化",
                  [inp("pixels", "IMAGE"), inp("vae", "VAE")],
                  [out("LATENT", "LATENT")], [])
    sampler = add(25, "KSampler", [1760, 160], [340, 300],
                  "生成（ステップ4〜8 / CFG 1）",
                  [inp("model", "MODEL"), inp("positive", "CONDITIONING"),
                   inp("negative", "CONDITIONING"),
                   inp("latent_image", "LATENT")],
                  [out("LATENT", "LATENT")],
                  [0, "randomize", 6, 1.0, "er_sde", "beta", 1.0])
    decode = add(26, "VAEDecode", [1760, 540], [300, 80], "デコード",
                 [inp("samples", "LATENT"), inp("vae", "VAE")],
                 [out("IMAGE", "IMAGE")], [])
    save = add(27, "SaveImage", [2140, 540], [340, 100], "保存",
               [inp("images", "IMAGE")], [], ["Qwen-Rapid-v19"])
    add(28, "Note", [460, 820], [840, 200], "使い方", [], [],
        ["入力画像をアップロードして、編集指示を英語で書いて実行。\n"
         "ステップは4〜8（既定6）、CFGは1のまま。\n"
         "サンプラーは er_sde / beta か euler_ancestral / beta が作者推奨。\n"
         "保存PNGのメタデータ（プロンプト/ワークフロー）は既定で無効です。"
         "入れたい場合だけ QWEN_RAPID_DISABLE_METADATA=0 で再起動。"])

    link(unet, 0, shift, "model", "MODEL")
    link(shift, 0, cfgnorm, "model", "MODEL")
    link(cfgnorm, 0, sampler, "model", "MODEL")
    for enc, ref in ((pos, ref_pos), (neg, ref_neg)):
        link(clip, 0, enc, "clip", "CLIP")
        link(vae, 0, enc, "vae", "VAE")
        for i, scale in enumerate(scales):
            link(scale, 0, enc, f"image{i + 1}", "IMAGE")
        link(enc, 0, ref, "conditioning", "CONDITIONING")
    link(ref_pos, 0, sampler, "positive", "CONDITIONING")
    link(ref_neg, 0, sampler, "negative", "CONDITIONING")
    link(scales[0], 0, vae_enc, "pixels", "IMAGE")
    link(vae, 0, vae_enc, "vae", "VAE")
    link(vae_enc, 0, sampler, "latent_image", "LATENT")
    link(sampler, 0, decode, "samples", "LATENT")
    link(vae, 0, decode, "vae", "VAE")
    link(decode, 0, save, "images", "IMAGE")

    # Validate every link resolves on both ends before writing.
    by_id = {n["id"]: n for n in nodes}
    for lid, src, sslot, dst, dslot, typ in links:
        assert lid in (by_id[src]["outputs"][sslot].get("links") or []), lid
        assert by_id[dst]["inputs"][dslot].get("link") == lid, lid
        assert by_id[src]["outputs"][sslot]["type"] == typ, lid
        assert by_id[dst]["inputs"][dslot]["type"] == typ, lid

    return {
        "last_node_id": max(by_id),
        "last_link_id": len(links),
        "nodes": nodes,
        "links": links,
        "groups": [],
        "config": {},
        "extra": {},
        "version": 0.4,
    }


target_dir = comfy / "user/default/workflows"
target_dir.mkdir(parents=True, exist_ok=True)
for name, count in [("Qwen-Rapid-AIO-NSFW-v19-Edit.json", 1),
                    ("Qwen-Rapid-AIO-NSFW-v19-Edit-3Images.json", 3)]:
    target = target_dir / name
    target.write_text(
        json.dumps(build(count), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8")
    print(f"Workflow: {target}")
WORKFLOWS

# --- Start script (also used for restarts after a Pod reboot) ----------------
cat > "$ROOT/start-qwen-rapid.sh" <<'START_EOF'
#!/usr/bin/env bash
set -euo pipefail

ROOT="__ROOT__"
COMFY="$ROOT/ComfyUI"
PYTHON="__PYTHON__"
PORT="${QWEN_RAPID_PORT:-8188}"
PID_FILE="$ROOT/comfyui.pid"
LOG_FILE="$ROOT/comfyui.log"
MAIN="$COMFY/main.py"

exec 9>"$ROOT/comfyui-start.lock"
flock 9

if [[ -f "$PID_FILE" ]]; then
    old_pid="$(cat "$PID_FILE")"
    if [[ "$old_pid" =~ ^[1-9][0-9]*$ ]] &&
        grep -Fzxq -- "$MAIN" "/proc/$old_pid/cmdline" 2>/dev/null &&
        [[ "$(readlink "/proc/$old_pid/cwd" || true)" == "$COMFY" ]]; then
        echo "Stopping previous Qwen Rapid ComfyUI (PID $old_pid)"
        kill -TERM "$old_pid"
        for attempt in {1..30}; do
            if ! grep -Fzxq -- "$MAIN" "/proc/$old_pid/cmdline" 2>/dev/null; then
                break
            fi
            sleep 1
        done
        if grep -Fzxq -- "$MAIN" "/proc/$old_pid/cmdline" 2>/dev/null; then
            echo "Previous ComfyUI did not stop. See $LOG_FILE" >&2
            exit 1
        fi
    fi
    rm -f "$PID_FILE"
fi

endpoint="$("$PYTHON" - "$PORT" <<'PORT_CHECK'
import errno
import os
from pathlib import Path
import signal
import socket
import sys
import time

port = int(sys.argv[1])
if not 1 <= port <= 65535:
    sys.exit("QWEN_RAPID_PORT must be between 1 and 65535.")

listen_host = "0.0.0.0"

def port_is_free():
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((listen_host, port))
        except OSError as error:
            if error.errno == errno.EADDRINUSE:
                return False
            raise
    return True

def listener_inodes():
    inodes = set()
    for table in (Path("/proc/net/tcp"), Path("/proc/net/tcp6")):
        if not table.exists():
            continue
        for line in table.read_text().splitlines()[1:]:
            fields = line.split()
            if fields[3] == "0A" and int(fields[1].split(":")[1], 16) == port:
                inodes.add(f"socket:[{fields[9]}]")
    return inodes

def listening_processes(inodes):
    owners = {}
    for proc in Path("/proc").iterdir():
        if not proc.name.isdecimal():
            continue
        try:
            descriptors = list((proc / "fd").iterdir())
        except OSError:
            continue
        for fd in descriptors:
            try:
                target = os.readlink(fd)
            except OSError:
                continue
            if target in inodes:
                owners.setdefault(proc, set()).add(target)
    return owners

def is_comfyui(proc):
    try:
        args = (proc / "cmdline").read_bytes().split(b"\0")
        cwd = (proc / "cwd").resolve(strict=True)
    except OSError:
        return False
    for arg in args[1:]:
        path = Path(os.fsdecode(arg))
        if path.name == "main.py":
            folder = (cwd / path).resolve().parent
            if (folder / "folder_paths.py").is_file() and (
                folder / "comfy/model_management.py"
            ).is_file():
                return True
    return False

if port == 8188:
    frontend_owners = listening_processes(listener_inodes())
    proxy_path = b"/opt/comfyui-auth-proxy/auth_proxy.py"
    for proc in frontend_owners:
        try:
            args = (proc / "cmdline").read_bytes().split(b"\0")
            if proxy_path not in args:
                continue
            variables = (proc / "environ").read_bytes().split(b"\0")
        except OSError:
            continue
        upstream = next(
            (item.split(b"=", 1)[1] for item in variables
             if item.startswith(b"COMFYUI_UPSTREAM=")),
            b"127.0.0.1:18188",
        )
        host, separator, raw_port = upstream.rpartition(b":")
        if (not separator or host != b"127.0.0.1" or not raw_port.isdigit()
                or not 1 <= int(raw_port) <= 65535 or int(raw_port) == 8188):
            sys.exit("Unsupported ComfyUI auth proxy upstream. Expected a separate IPv4 loopback port.")
        listen_host, port = "127.0.0.1", int(raw_port)
        print(f"Keeping auth proxy on 8188; using {listen_host}:{port} for ComfyUI.",
              file=sys.stderr, flush=True)
        break

if not port_is_free():
    inodes = listener_inodes()
    owners = listening_processes(inodes)
    if (not owners or set.union(*owners.values()) != inodes
            or not all(map(is_comfyui, owners))):
        sys.exit(f"Port {port} is occupied by an unverified process. No port takeover performed.")
    for proc in owners:
        if not is_comfyui(proc):
            sys.exit(f"Process {proc.name} changed before shutdown.")
        print(f"Stopping ComfyUI on port {port} (PID {proc.name})", file=sys.stderr, flush=True)
        try:
            os.kill(int(proc.name), signal.SIGTERM)
        except ProcessLookupError:
            pass

    deadline = time.monotonic() + 30
    while not port_is_free():
        if time.monotonic() >= deadline:
            sys.exit(f"Port {port} is still in use. Check whether the old ComfyUI is being restarted automatically.")
        time.sleep(0.5)
print(listen_host, port)
PORT_CHECK
)"
read -r LISTEN_HOST PORT <<< "$endpoint"

EXTRA_ARGS=()
if [[ "${QWEN_RAPID_DISABLE_METADATA:-1}" != 0 ]]; then
    EXTRA_ARGS+=(--disable-metadata)
    echo "Metadata saving disabled: output PNGs carry no prompt/workflow."
fi

cd "$COMFY"
nohup "$PYTHON" -u "$MAIN" --listen "$LISTEN_HOST" --port "$PORT" \
    "${EXTRA_ARGS[@]}" </dev/null >>"$LOG_FILE" 2>&1 9>&- &
comfy_pid=$!
printf '%s\n' "$comfy_pid" >"$PID_FILE"

echo "Waiting for ComfyUI on port $PORT. Log: $LOG_FILE"
for attempt in {1..90}; do
    if ! kill -0 "$comfy_pid" 2>/dev/null; then
        rm -f "$PID_FILE"
        tail -n 35 "$LOG_FILE" >&2
        exit 1
    fi
    if curl -fsS --noproxy '*' --max-time 1 \
        "http://127.0.0.1:$PORT/system_stats" >/dev/null 2>&1; then
        # Confirm the GGUF loader registered; a missing node would only
        # show up as a red node in the workflow otherwise.
        if curl -fsS --noproxy '*' --max-time 5 \
            "http://127.0.0.1:$PORT/object_info/UnetLoaderGGUF" \
            | grep -q UnetLoaderGGUF; then
            echo "ComfyUI is ready on port $PORT (PID $comfy_pid)"
            echo "Workflow: Qwen-Rapid-AIO-NSFW-v19-Edit"
            exit 0
        fi
        echo "ComfyUI is up but UnetLoaderGGUF is missing. Check $LOG_FILE" >&2
        exit 1
    fi
    sleep 1
done

echo "ComfyUI did not become ready. Check $LOG_FILE" >&2
exit 1
START_EOF

# Bake the install root / python into the start script.
sed -i "s|__ROOT__|$ROOT|g; s|__PYTHON__|$PYTHON|g" \
    "$ROOT/start-qwen-rapid.sh"
chmod +x "$ROOT/start-qwen-rapid.sh"

if [[ "${QWEN_RAPID_NO_START:-0}" == 1 ]]; then
    echo "Installed. Start with: bash $ROOT/start-qwen-rapid.sh"
    exit 0
fi

# The start script stops any ComfyUI currently holding the port (verified
# as a ComfyUI process first), so generation must not be running.
bash "$ROOT/start-qwen-rapid.sh"
