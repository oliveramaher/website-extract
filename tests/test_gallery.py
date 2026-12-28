import unittest
from service.gallery import card


class GalleryTests(unittest.TestCase):
    def test_external_content_is_not_executable(self):
        item = dict(id='a'*32, url="https://example.org/'shell", missing=0, broken_images=0, mode='rendered')
        section = dict(number=4, role='faq', title='<script>alert(1)</script>')
        page = card(item, [section], b'preview')
        self.assertNotIn('<script>', page)
        self.assertNotIn('shell', page)
        self.assertIn('&lt;script&gt;', page)
        self.assertIn('/sections/4?output=zip', page)
