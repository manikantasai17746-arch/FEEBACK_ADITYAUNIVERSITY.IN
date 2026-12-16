"""Search-engine support: robots.txt, sitemap.xml and indexing rules.

Only the public home page (``/``) may appear in search results. Every other
response - sign-in variants, dashboards, public faculty report links, error
pages - is sent with ``X-Robots-Tag: noindex, nofollow``. Hosts other than
SITE_URL (Vercel preview / *.vercel.app addresses) are not indexable at all.
"""
import os
from urllib.parse import urlsplit
from xml.sax.saxutils import escape

from flask import Response, request

DEFAULT_SITE_URL = 'https://tlfeedback.adityauniversity.in'


def init_seo(app):
    site_url = (app.config.get('SITE_URL') or os.environ.get('SITE_URL')
                or DEFAULT_SITE_URL).rstrip('/')
    site_host = urlsplit(site_url).netloc.lower()
    verification = (app.config.get('GOOGLE_SITE_VERIFICATION')
                    or os.environ.get('GOOGLE_SITE_VERIFICATION', '')).strip()

    @app.context_processor
    def _seo_globals():
        return {'site_url': site_url, 'google_site_verification': verification}

    @app.route('/robots.txt')
    def robots_txt():
        # Private pages are deliberately not Disallowed: a crawler has to be able
        # to fetch a page to see its noindex header.
        body = f'User-agent: *\nAllow: /\n\nSitemap: {site_url}/sitemap.xml\n'
        return Response(body, mimetype='text/plain')

    @app.route('/sitemap.xml')
    def sitemap_xml():
        body = ('<?xml version="1.0" encoding="UTF-8"?>\n'
                '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                f'  <url><loc>{escape(site_url)}/</loc></url>\n'
                '</urlset>\n')
        return Response(body, mimetype='application/xml')

    @app.after_request
    def _robots_header(resp):
        if request.endpoint in ('static', 'favicon', 'robots_txt', 'sitemap_xml'):
            return resp
        indexable = (request.endpoint == 'auth.landing'
                     and resp.status_code == 200
                     and request.host.lower() == site_host)
        if not indexable:
            resp.headers['X-Robots-Tag'] = 'noindex, nofollow'
        return resp
