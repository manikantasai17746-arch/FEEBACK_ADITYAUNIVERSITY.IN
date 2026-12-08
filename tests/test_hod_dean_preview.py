"""HOD / Dean CSV preview: shows what would happen and saves nothing."""
import html as html_mod
import re
from io import BytesIO

from feedback_system import db, mailer
from helpers import get_csrf
from test_photo_import_no_limit import _admin, _app

CSV = ('role,employee_id,full_name,official_email,designation,department_codes,active\n'
       'dean,PV001,Good Person,good@college.edu,HOD,CSE,1\n'
       'dean,PV002,Bad Person,bad@college.edu,HOD,NOPE,1\n')
URL = '/admin/accounts/hod-dean/import'


def _count(app):
    with app.app_context():
        return db.query("SELECT COUNT(*) n FROM users WHERE role='dean'", one=True)['n']


def test_preview_then_confirm(monkeypatch):
    sent = []
    monkeypatch.setattr(mailer, 'send_email', lambda *a, **k: sent.append(a) or True)
    app = _app()
    with app.app_context():
        db.execute("INSERT INTO branches(code, name) VALUES('CSE','Computer Science')")
    c = _admin(app)
    tok = get_csrf(c.get('/admin/accounts/hod-dean').get_data(as_text=True))

    r = c.post(URL, data={'_csrf': tok, 'mode': 'preview',
                          'csv_file': (BytesIO(CSV.encode()), 'h.csv')},
               content_type='multipart/form-data')
    page = r.get_data(as_text=True)
    assert r.status_code == 200
    assert '1 ready · 1 rejected' in page
    assert 'unknown or not allowed department codes: NOPE' in page
    assert _count(app) == 0 and not sent

    text = html_mod.unescape(
        re.search(r'<textarea name="csv_text" hidden>(.*?)</textarea>', page, re.S)[1])
    r = c.post(URL, data={'_csrf': tok, 'csv_text': text},
               content_type='multipart/form-data')
    assert r.status_code == 302
    assert _count(app) == 1 and len(sent) == 1
