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
