"""robots.txt, sitemap.xml and which responses search engines may index."""
import json
import re
from xml.etree import ElementTree

import pytest

from feedback_system import create_app

HOST = 'https://tlfeedback.adityauniversity.in'


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.delenv('DATABASE_URL', raising=False)
    monkeypatch.delenv('SUPABASE_DB_URL', raising=False)
    monkeypatch.delenv('SITE_URL', raising=False)
    app = create_app({'TESTING': True, 'DATABASE': str(tmp_path / 'seo.db'),
                      'DATABASE_URL': None, 'AUTO_IMPORT': False,
                      'GOOGLE_SITE_VERIFICATION': 'test-token'})
    return app.test_client()


def test_home_page_is_indexable_and_described(client):
    resp = client.get('/', base_url=HOST)
    html = resp.get_data(as_text=True)
    assert resp.status_code == 200
    assert 'X-Robots-Tag' not in resp.headers
    assert '<meta name="description"' in html
    assert f'<link rel="canonical" href="{HOST}/">' in html
    assert 'content="test-token"' in html
    data = re.search(r'<script type="application/ld\+json"[^>]*>(.*?)</script>', html, re.S)
    website = json.loads(data.group(1))
    assert website['url'] == HOST + '/'
    assert website['@type'] == 'WebSite'
    assert 'TL Feedback Portal' in website['description']
    assert f'content="{website["description"]}"' in html


@pytest.mark.parametrize('path', ['/student/login', '/hod/login', '/dean/login', '/admin/login'])
def test_sign_in_pages_do_not_advertise_themselves_as_the_homepage(client, path):
    resp = client.get(path, base_url=HOST)
    assert resp.status_code == 200
    assert resp.headers['X-Robots-Tag'] == 'noindex, nofollow'
    assert 'rel="canonical"' not in resp.text
    assert 'google-site-verification' not in resp.text
    assert 'application/ld+json' not in resp.text


def test_other_hosts_are_not_indexable(client):
    resp = client.get('/', base_url='https://some-preview.vercel.app')
    assert resp.headers['X-Robots-Tag'] == 'noindex, nofollow'


def test_other_pages_are_not_indexable(client):
    resp = client.get('/no-such-page', base_url=HOST)
    assert resp.headers['X-Robots-Tag'] == 'noindex, nofollow'


def test_robots_and_sitemap(client):
    robots = client.get('/robots.txt', base_url=HOST)
    assert robots.status_code == 200
    assert f'Sitemap: {HOST}/sitemap.xml' in robots.get_data(as_text=True)
    sitemap = client.get('/sitemap.xml', base_url=HOST)
    assert sitemap.status_code == 200
    root = ElementTree.fromstring(sitemap.data)
    assert [loc.text for loc in root.findall('.//{*}loc')] == [HOST + '/']
