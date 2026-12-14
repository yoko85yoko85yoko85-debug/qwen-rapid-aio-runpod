import io, unittest, time
from unittest.mock import patch, Mock
from PIL import Image
import studio, engine

class TestStudio(unittest.TestCase):
    def setUp(self):
        self.client=studio.app.test_client()
        self.headers={'X-Studio':studio.token}
        buf=io.BytesIO()
        Image.new('RGB',(64,64),'teal').save(buf,'PNG')
        self.raw=buf.getvalue()

    def test_guard(self):
        self.assertEqual(self.client.post('/jobs').status_code,403)

    def test_modes(self):
        def fake(method,url,**kw):
            path=url.split('/')[-1]
            if path=='image':
                result={'name':kw['files']['image'][0]}
            elif path=='prompt':
                g=kw['json']['prompt']
                self.assertEqual(g['20']['inputs']['image3'],['11',0])
                self.assertEqual(g['7']['inputs']['width'],832)
                result={'prompt_id':'abc'}
            elif path=='abc':
                result={'abc':{'outputs':{'27':{'images':[{'filename':'out.png'}]}}}}
            elif path=='view':
                return Mock(content=self.raw)
            else:
                raise AssertionError(path)
            return Mock(**{'json.return_value':result})
        def post(url,**kwargs):
            self.assertEqual(kwargs['headers']['Authorization'],'Bearer test')
            engine.validate(kwargs['json']['input'])
            return Mock(**{'json.return_value':{'id':'xyz'}})
        with patch.multiple(studio,modes=['Pod','Serverless'],pod='http://pod',endpoint='example',key='test'),patch('requests.request',fake),patch('requests.post',post),patch('requests.get',return_value=Mock(**{'json.return_value':{'status':'COMPLETED','output':{'image':'data'}}})),patch('time.sleep'):
            for mode in studio.modes:
                data=dict(mode=mode,images=[(io.BytesIO(self.raw),'x.png') for _ in range(3)],
                          prompt='テスト',count='2',seed='12',size='832x1216',steps='6')
                uid=self.client.post('/jobs',headers=self.headers,data=data).json['id']
                end=time.monotonic()+5
                while not studio.jobs[uid]['done'] and time.monotonic()<end:
                    studio.threading.Event().wait(.01)
                j=self.client.get('/jobs/'+uid,headers=self.headers).json
                self.assertEqual(j['state'],'完了')
                self.assertEqual([r['seed'] for r in j['results']],[12,13])

if __name__=='__main__':
    unittest.main()
