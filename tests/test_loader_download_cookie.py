"""The loading screen stays until the next page; downloads tell it to hide."""
from flask import Response

from feedback_system import create_app


def test_only_downloads_set_the_loader_cookie(tmp_path):
    app = create_app({'TESTING': True, 'DATABASE': str(tmp_path / 'x.db')})
    app.add_url_rule('/_file', 'f', lambda: Response('x', headers={
        'Content-Disposition': 'attachment; filename=a.txt'}))
    app.add_url_rule('/_page', 'p', lambda: 'x')
    client = app.test_client()
    assert 'ffs_download=1' in ' '.join(client.get('/_file').headers.getlist('Set-Cookie'))
    assert 'ffs_download' not in ' '.join(client.get('/_page').headers.getlist('Set-Cookie'))
