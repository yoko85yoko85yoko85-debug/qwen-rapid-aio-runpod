import subprocess, sys, time
from pathlib import Path
import requests, runpod
from engine import comfy
root=Path('/opt/ComfyUI')
# Use the worker's local disk. ComfyUI discovers its own model directories.
subprocess.run([sys.executable, '-u', str(Path(__file__).with_name('models.py')), str(root)], check=True)
proc=subprocess.Popen([sys.executable,'main.py','--listen','127.0.0.1','--port','8188',
    '--disable-metadata'],cwd=root)
url='http://127.0.0.1:8188'
for _ in range(240):
    if proc.poll() is not None:
        raise RuntimeError('ComfyUI exited')
    try:
        if requests.get(url+'/object_info/UnetLoaderGGUF',timeout=3).json().get('UnetLoaderGGUF'):
            break
    except requests.RequestException:
        pass
    time.sleep(1)
else:
    raise RuntimeError('ComfyUI or GGUF unavailable')

def handler(job):
    try:
        image=comfy(url,job['input'],lambda s: runpod.serverless.progress_update(job,s))
        return {'image':image}
    finally:
        for folder,pattern in [('input','*.jpg'),('output','Rapid_*.png')]:
            for path in (root/folder).glob(pattern):
                path.unlink(missing_ok=True)

runpod.serverless.start({'handler':handler})
