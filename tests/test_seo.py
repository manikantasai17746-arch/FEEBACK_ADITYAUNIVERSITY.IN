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


@pytest.mark.parametrize('host', [HOST, 'https://feeback-adityauniversity-in.vercel.app'])
def test_shared_link_preview_points_at_the_shared_address(client, host):
    """WhatsApp/Telegram/Facebook cards: title, text and a 1200x630 picture, all on the address
    that was shared, and the picture must really be served and stay small (WhatsApp skips
    pictures over about 300 KB)."""
    html = client.get('/', base_url=host).get_data(as_text=True)
    image = re.search(r'<meta property="og:image" content="([^"]+)"', html).group(1)
    assert image.startswith(f'{host}/static/img/share-card-2.png')
    assert f'<meta property="og:url" content="{host}/">' in html
    assert f'<meta property="og:image:secure_url" content="{image}">' in html
    assert f'<meta name="twitter:image" content="{image}">' in html
    assert '<meta property="og:title" content="TL Feedback">' in html
    assert '<meta name="twitter:card" content="summary_large_image">' in html
    png = client.get(image[len(host):], base_url=host)
    assert png.status_code == 200 and png.mimetype == 'image/png'
    assert int.from_bytes(png.data[16:20], 'big') == 1200
    assert int.from_bytes(png.data[20:24], 'big') == 630
    assert len(png.data) < 300 * 1024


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
