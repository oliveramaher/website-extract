import time
import unittest
from unittest.mock import patch
from service.cloud import Cloud, WEEK


class CacheTests(unittest.TestCase):
    def test_roundtrip_partial_corrupt_and_stale(self):
        cache = Cloud()
        store = {}
        def request(method,path,data=None):
            if method=='GET':return store.get(path)
            store[path]=data
        cache.request=request
        with patch('service.cloud.CHUNK',3):
            digest=cache.put('page/test',b'abcdefgh',time.time())
            self.assertEqual(cache.get('page/test'),b'abcdefgh')
            part='page/test/'+digest+'/1'
            del store[part]
            self.assertIsNone(cache.get('page/test'))
            store[part]=b'abc'
            with self.assertRaises(ValueError):cache.get('page/test')
            cache.put('page/test',b'abcdefgh',time.time()-WEEK-1)
            self.assertIsNone(cache.get('page/test'))
