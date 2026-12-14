import base64, io, json, time, uuid
from pathlib import Path
import requests
from PIL import Image, ImageOps

template = Path(__file__).parent / 'workflows/workflow_api.json'

def encode(raw):
    with Image.open(io.BytesIO(raw), formats=['PNG','JPEG','WEBP']) as im:
        if im.width * im.height > 24000000:
            raise ValueError('画像は2400万画素以内にしてください')
        im.thumbnail((2048,2048))
        out = io.BytesIO()
        ImageOps.exif_transpose(im).convert('RGB').save(out,'JPEG',quality=95)
        return base64.b64encode(out.getvalue()).decode()

def validate(d):
    if not (1 <= len(d['images']) <= 3 and 1 <= len(d['prompt'].strip()) <= 2000
            and 4 <= d['steps'] <= 8 and 0 <= d['seed'] < 2**53
            and d['size'] in ('auto','1024x1024','832x1216','1216x832')):
        raise ValueError('画像・編集指示・設定値を確認してください')
    if sum(map(len,d['images'])) > 9000000:
        raise ValueError('画像の合計サイズを小さくしてください')

def graph(d,names):
    g = json.loads(template.read_text())
    for i,name in enumerate(names):
        load, scale = str(6+i*2),str(7+i*2)
        g[load] = dict(class_type='LoadImage',inputs=dict(image=name))
        if i == 0 and d['size'] != 'auto':
            w,h = map(int,d['size'].split('x'))
            g[scale] = dict(class_type='ImageScale',inputs=dict(image=[load,0],
                width=w,height=h,upscale_method='lanczos',crop='center'))
        else:
            g[scale] = dict(class_type='FluxKontextImageScale',inputs=dict(image=[load,0]))
        for k in ('20','21'):
            g[k]['inputs']['image'+str(i+1)] = [scale,0]
    g['20']['inputs']['prompt'] = d['prompt']
    g['25']['inputs'].update(seed=d['seed'],steps=d['steps'])
    return g

def comfy(url,d,progress,headers=None):
    validate(d)
    def call(path,**kw):
        r=requests.request('POST' if 'files' in kw or 'json' in kw else 'GET',
                           url.rstrip('/')+path,headers=headers,timeout=90,**kw)
        r.raise_for_status()
        return r
    names=[]
    for img in d['images']:
        name=uuid.uuid4().hex+'.jpg'
        raw=base64.b64decode(img,validate=True)
        names.append(call('/upload/image',files={'image':(name,raw,'image/jpeg')}).json()['name'])
    pid=call('/prompt',json={'prompt':graph(d,names)}).json()['prompt_id']
    progress('ComfyUI で処理中')
    end=time.monotonic()+1200
    while time.monotonic()<end:
        time.sleep(2)
        result=call('/history/'+pid).json().get(pid)
        if result:
            if '27' not in result['outputs']:
                raise RuntimeError('生成失敗。ComfyUI のログを確認してください')
            info=result['outputs']['27']['images'][0]
            raw=call('/view',params=info).content
            with Image.open(io.BytesIO(raw)) as im:
                out=io.BytesIO()
                im.convert('RGB').save(out,'PNG')
                return base64.b64encode(out.getvalue()).decode()
    raise TimeoutError
