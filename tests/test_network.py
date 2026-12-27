import unittest
from service.network import normalize, public


class URLs(unittest.TestCase):
    def test_normalization(self):
        self.assertEqual(normalize('https://Example.COM:443/a?b=1#title'),'https://example.com/a?b=1')

    def test_bad_input(self):
        for url in ('file:///not-allowed','http://example.org','https://user@domain.test',
                    'https://localhost','https://test.local/','https://example.org:8080'):
            with self.assertRaises(ValueError):
                normalize(url)

    def test_addresses(self):
        for ip in ('127.0.0.1','::1','::ffff:127.0.0.1','10.0.0.1','169.254.169.254','0.0.0.0',
                   '100.64.0.1','224.0.0.1','::','fc00::1'):
            self.assertFalse(public(ip))
        self.assertTrue(public('1.1.1.1'))
