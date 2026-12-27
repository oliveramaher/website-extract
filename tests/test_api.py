from fastapi.testclient import TestClient
from unittest.mock import patch
import json
import tempfile
import time
import unittest
from pathlib import Path
import zipfile
from service import api
from service.paths import key


class APITests(unittest.TestCase):
    def setUp(self):
        self.dir=tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.url='https://example.org/'
        self.ident=key(self.url)
        self.client=TestClient(api.app,headers={'Authorization':'Bearer demo'})
        for target,value in [('service.api.token','demo'),('service.store.DATA',Path(self.dir.name)),
                             ('service.cloud.config',lambda:{})]:
            mock=patch(target,value)
            mock.start()
            self.addCleanup(mock.stop)
        self.file=Path(self.dir.name)/(self.ident+'.zip')
        with zipfile.ZipFile(self.file,'w') as z:
            z.writestr('page.html','offline')
            z.writestr('source.html','original')
            z.writestr('record.json',json.dumps(dict(url=self.url,final_url=self.url,id=self.ident,
                                                      created=int(time.time()),mode='interactive')))

    def test_auth_and_validation(self):
        self.assertEqual(TestClient(api.app).post('/v1/extract',json={'url':self.url}).status_code,401)
        self.assertEqual(self.client.post('/v1/extract',json={'url':'file:///abc'}).status_code,422)

    def test_download(self):
        response=self.client.post('/v1/extract',json={'url':self.url})
        self.assertEqual(response.text,'offline')
        self.assertEqual(response.headers['x-cache'],'disk')
        self.assertIn('attachment',response.headers['content-disposition'])
        self.assertEqual(self.client.get(f'/v1/pages/{self.ident}/files/source.html').text,'original')
        self.assertEqual(self.client.get('/v1/pages/'+'a'*32).status_code,404)

    def test_cloud_restore(self):
        raw=self.file.read_bytes()
        self.file.unlink()
        with patch('service.store.Cloud') as cloud:
            cloud.return_value.get.return_value=raw
            result=self.client.get(f'/v1/pages/{self.ident}')
            self.assertEqual(result.json()['cache'],'cloudflare')
            self.assertEqual(self.file.read_bytes(),raw)

    def test_source_only_recovery(self):
        from service.source import salvage
        folder = Path(self.dir.name)
        (folder/'source.html').write_text('<html>Original</html>')
        self.assertFalse(salvage(folder,self.url))
        (folder/'url.txt').write_text(self.url)
        (folder/'live.json').write_text(json.dumps(dict(title='Original',height=1000)))
        self.assertTrue(salvage(folder,self.url))
        (folder/'page.zip').replace(self.file)
        response=self.client.post('/v1/extract',json={'url':self.url})
        self.assertEqual(response.headers['x-mode'],'source')
        self.assertIn('source.html',response.headers['content-disposition'])
        self.assertEqual(response.text,'<html>Original</html>')
        self.assertEqual(self.client.get(f'/v1/pages/{self.ident}/sections').status_code,409)

    def test_partial_refresh_keeps_the_working_archive(self):
        with patch('service.store.local_capture',return_value=None) as capture:
            response=self.client.post('/v1/extract',json={'url':self.url,'refresh':True})
            capture.assert_called_once_with(self.url,allow_source=True,retain_previous=True)
            self.assertEqual(response.headers['x-cache'],'retained')
            self.assertEqual(response.text,'offline')
