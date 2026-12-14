import os, secrets, time, threading, logging
from concurrent.futures import ThreadPoolExecutor
import requests
from flask import Flask,request,abort,send_from_directory
from engine import comfy,validate,encode

app=Flask(__name__)
app.config['MAX_CONTENT_LENGTH']=32000000
pool=ThreadPoolExecutor(1)
lock=threading.Lock()
jobs={}
token=secrets.token_hex(24)
pod=os.getenv('POD_URL')
endpoint=os.getenv('RUNPOD_ENDPOINT_ID')
key=os.getenv('RUNPOD_API_KEY')
modes=[m for m,v in [('Pod',pod),('Serverless',endpoint and key)] if v]

def remote(d,progress):
    root='https://api.runpod.ai/v2/'+endpoint
    headers={'Authorization':'Bearer '+key}
    response=requests.post(root+'/run',headers=headers,json={'input':d},timeout=60)
    response.raise_for_status()
    jid=response.json()['id']
    end=time.monotonic()+1800
    while time.monotonic()<end:
        time.sleep(3)
        response=requests.get(root+'/status/'+jid,headers=headers,timeout=60)
        response.raise_for_status()
        j=response.json()
        state=j['status']
        if state=='COMPLETED':
            return j['output']['image']
        if state not in ('IN_QUEUE','IN_PROGRESS'):
            raise RuntimeError('RunPod で処理が終了しました '+state)
        progress('ワーカー待機中' if state=='IN_QUEUE' else 'Serverless で処理中')
    raise TimeoutError

def run(job,mode,d,count):
    def progress(s):
        job['state']=f'{i+1}/{count} 枚目 · {s}'
    try:
        for i in range(count):
            progress('送信中')
            if mode=='Pod':
                auth=os.getenv('POD_AUTHORIZATION')
                image=comfy(pod,d,progress,{'Authorization':auth} if auth else {})
            else:
                image=remote(d,progress)
            job['results'].append(dict(seed=d['seed'],image=image))
            d['seed']+=1
        job['state']='完了'
    except Exception as e:
        logging.exception('Generation failed')
        job['state']=str(e) if isinstance(e,RuntimeError) else '通信または生成に失敗しました。再送前にジョブ状況を確認してください'
    finally:
        job['done']=True

@app.before_request
def guard():
    if request.host.split(':')[0] not in ('localhost','127.0.0.1'):
        abort(403)
    if request.path.startswith('/jobs') and request.headers.get('X-Studio')!=token:
        abort(403)

@app.get('/')
def home():
    return send_from_directory('app','index.html')

@app.get('/config')
def config():
    return {'modes':modes,'token':token},200,{'Cache-Control':'no-store'}

@app.post('/jobs')
def start():
    f=request.form
    mode=f['mode']
    if mode not in modes:
        abort(400)
    try:
        count=int(f['count'])
        seed=int(f['seed']) if f['seed'] else secrets.randbelow(2**52)
        if not 1<=count<=4 or seed+count>2**53:
            raise ValueError('枚数またはシードが範囲外です')
        files=request.files.getlist('images')
        if not 1<=len(files)<=3:
            raise ValueError('画像は1〜3枚選択してください')
        d=dict(images=[encode(file.read()) for file in files],prompt=f['prompt'],
               size=f['size'],steps=int(f['steps']),seed=seed)
        validate(d)
    except (ValueError,OSError) as e:
        return {'error':str(e) if isinstance(e,ValueError) else '画像を読み込めません'},400
    with lock:
        if any(not j['done'] for j in jobs.values()):
            return {'error':'処理中のジョブがあります'},409
        jobs.clear()
        uid=secrets.token_hex(16)
        jobs[uid]=dict(state='準備中',results=[],done=False)
        pool.submit(run,jobs[uid],mode,d,count)
    return {'id':uid}

@app.get('/jobs/<uid>')
def status(uid):
    if uid not in jobs:
        abort(404)
    j=jobs[uid]
    return dict(state=j['state'],done=j['done'],results=j['results'][:]),200,{'Cache-Control':'no-store'}

if __name__=='__main__':
    from waitress import serve
    print('http://127.0.0.1:7860',flush=True)
    serve(app,host='127.0.0.1',port=7860,max_request_body_size=32000000)
