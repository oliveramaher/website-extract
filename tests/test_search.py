from unittest import TestCase
from unittest.mock import patch
from fastapi.testclient import TestClient
from service import api
from service.search import search

def example(i,role,vector):
    return dict(id=str(i)*32,url=f'https://demo{i}.example/',title=role,vector=vector,
                sections=[dict(number=1,role=role,title=role,tags=[],heading_size='40px',height=100,
                               excerpt='example',vector=vector)])


class SearchTests(TestCase):
    def setUp(self):
        self.items = [example(1, 'faq', [1.,0.]), example(2, 'hero', [0.,1.]), example(3, 'faq', [.99,.1])]
        self.client = TestClient(api.app, headers={'Authorization':'Bearer demo'})

    def test_keywords_when_cloud_is_offline(self):
        with patch('service.search.Cloud') as cloud:
            cloud.return_value.request.side_effect = TimeoutError
            result = search(self.items, 'hero')
            self.assertEqual(result['backend'], 'keywords')
            self.assertEqual(result['results'][0]['role'], 'hero')

    def test_similar_examples_and_library(self):
        with patch('service.api.token', 'demo'), patch('service.catalog.load', return_value=self.items):
            data = self.client.get('/v1/library').json()
            self.assertEqual(data['sections'], 3)
            self.assertNotIn('vector', str(data))
            for kind in ('site','section'):
                result = self.client.get('/v1/search', params=dict(similar_to='1'*32,kind=kind,limit=1,
                                          **({'section':1} if kind=='section' else {}))).json()
                self.assertEqual(result['results'][0]['id'], '3'*32)
                self.assertNotIn('vector', str(result))
            self.assertEqual(self.client.get('/v1/search').status_code,422)
            self.assertEqual(self.client.get('/v1/search?q=hero&section=1').status_code,422)
            self.assertEqual(self.client.get('/v1/search?similar_to='+'4'*32).status_code,404)

    def test_context_prioritizes_visible_employment(self):
        from service.profiles import description
        source = """<script type="application/ld+json">
          {"@type":"Person","jobTitle":"Engineer","worksFor":{"name":"Old studio"}}
          </script>"""
        site = description(source, [
            dict(role='navigation',excerpt='Other studio'),
            dict(role='hero',excerpt='I work at New studio as a software engineer.')], 'Pat')
        self.assertIn('portfolio',site)
        self.assertIn('New studio',site)
        self.assertNotIn('Old studio',site)
        self.assertNotIn('Other studio',site)

    def test_style_search_ignores_copy_and_repeat_counts(self):
        from service.profiles import style_similarity, visual
        a,b,c = self.items
        for site in (a,b,c):
            row = site['sections'][0]
            row['tags'] = ['dark','grid'] if site is not c else ['light']
            row['visual'] = visual(row)
        self.assertEqual(style_similarity(a,b),1)
        self.assertEqual(style_similarity(a,c),0)
        b['sections'].append(dict(c['sections'][0],number=2))
        baseline=style_similarity(a,b)
        b['sections'].extend(dict(b['sections'][0],number=n) for n in range(3,25))
        self.assertEqual(style_similarity(a,b),baseline)
        with patch('service.api.token', 'demo'), patch('service.catalog.load', return_value=self.items):
            data = self.client.get('/v1/search',params=dict(mode='style',similar_to=a['id'],kind='site')).json()
            self.assertEqual(data['results'][0]['id'],b['id'])
            self.assertEqual(data['backend'],'visual-features')
            data = self.client.get('/v1/search?q=dark%20grid&mode=style').json()
            self.assertEqual(data['count'],2)
