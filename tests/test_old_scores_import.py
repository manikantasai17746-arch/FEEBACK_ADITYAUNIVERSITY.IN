"""Admin import of old Phase 1 / Phase 2 teacher scores (synthetic data only)."""
from io import BytesIO

import openpyxl

from feedback_system import db
from helpers import token_from

HEAD = ['Program', 'Emp Code', 'Teacher', 'Semester', 'Subject', 'Batch', 'Phase 1 %', 'Phase 2 %']
URL = '/admin/old-scores'


def _book(*rows):
    wb = openpyxl.Workbook()
    wb.active.append(HEAD)
    for row in rows:
        wb.active.append(list(row))
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


def _post(client, data, action):
    return client.post(URL, data={'_csrf': token_from(client, URL), 'action': action,
                                  'workbook': (BytesIO(data), 'old.xlsx')},
                       content_type='multipart/form-data')


def _count(app):
    with app.app_context():
        return db.query('SELECT COUNT(*) FROM historical_scores', one=True)[0]


def test_check_import_reimport_and_reject(app, admin):
    good = _book(['BCA', 1, 'TEST TEACHER', 1, 'Maths', '2026 batch', 73.3, 68],
                 ['BCA', 1, 'TEST TEACHER', 1, 'Maths', '2027 batch', 80, None])
    assert _post(admin, good, 'check').status_code == 200
    assert _count(app) == 0
    assert '<strong>2</strong> rows added' in _post(admin, good, 'import').get_data(as_text=True)
    assert '<strong>2</strong> updated' in _post(admin, good, 'import').get_data(as_text=True)
    assert _count(app) == 2

    bad = _book(['BCA', 2, 'OTHER', 1, 'Maths', '2026 batch', 50, 50],
                ['BCA', 3, 'OTHER', 1, 'Maths', '2026 batch', 150, 50])
    assert _post(admin, bad, 'import').status_code == 400
    assert _post(admin, b'not excel', 'import').status_code == 400
    assert _count(app) == 2


def test_admin_only(client):
    assert client.get(URL).status_code in (302, 401, 403)
