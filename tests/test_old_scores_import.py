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


def test_teacher_stats_page(app, admin):
    with app.app_context():
        db.execute("INSERT INTO users(role, username, emp_code, name, password_hash) "
                   "VALUES('teacher','T9001','T9001','TEST STATS','x')")
        t = db.query("SELECT id FROM users WHERE emp_code='T9001'", one=True)
    url = f"/admin/teachers/{t['id']}/stats"
    assert 'No old data' in admin.get(url).get_data(as_text=True)
    _post(admin, _book(['BCA', 'T9001', 'T', 1, 'A', '2026 batch', 70, 80],
                       ['BCA', 'T9001', 'T', 2, 'B', '2026 batch', 80, None]), 'import')
    html = admin.get(url).get_data(as_text=True)
    assert 'alt="TEST STATS"' in html
    assert '75.0%' in html and '80.0%' in html
    assert 'BCA · Semester 1' in html and 'Previous data' in html and '<polyline' in html
    assert url in admin.get('/admin/teachers').get_data(as_text=True)


def test_stats_page_shows_current_phase(app, admin, monkeypatch):
    from feedback_system import scoring
    with app.app_context():
        db.execute("INSERT INTO users(role, username, emp_code, name, password_hash) "
                   "VALUES('teacher','T9002','T9002','TEST CURRENT','x')")
        uid = db.query("SELECT id FROM users WHERE emp_code='T9002'", one=True)['id']
    url = f'/admin/teachers/{uid}/stats'
    assert 'No data.' in admin.get(url).get_data(as_text=True)
    with app.app_context():
        db.execute("INSERT INTO branches(code, name) VALUES('ZZT', 'Test')")
        branch = db.query("SELECT id FROM branches WHERE code='ZZT'", one=True)['id']
    row = {'form_id': 1, 'category': 'lab', 'subject_name': 'Maths', 'overall_score': 82.5}
    monkeypatch.setattr(scoring, 'faculty_scores_for_branches', lambda *a, **k: [dict(row)])
    real = db.query
    monkeypatch.setattr(db, 'query', lambda sql, args=(), one=False:
                        [{'id': 1, 'phase': 'phase1'}] if 'SELECT id, phase' in sql
                        else real(sql, args, one))
    html = admin.get(url).get_data(as_text=True)
    assert branch and 'Maths (Lab)' in html
    assert '<td>82.5</td><td>No data</td>' in html
    assert html.index('<th>Department') < html.index('<th>Subject') < html.index('<th>Academic year')


def test_batch_shown_as_academic_year():
    from feedback_system.history_import import academic_year
    assert academic_year('2026 batch') == '2026-27'
    assert academic_year('2027 batch') == '2027-28'
    assert academic_year('Evening') == 'Evening'


def test_current_points_join_previous_chart(app):
    from feedback_system.admin import _phase_cards
    old = {'program': 'BCA', 'semester': 1, 'subject': 'CODING PRACTICE', 'year': '2026-27',
           'phase1': 73.3, 'phase2': 68.1}
    now = {'semester': 1, 'subject': 'Coding Practice', 'year': '2026-27', 'kind': 'Lab',
           'department': 'BCA', 'class': 1, 'phase1': '83.7', 'phase2': 'No data'}
    other = dict(now, subject='DBMS')
    first, second = _phase_cards([now, other], [old])
    assert [d['current'] for d in first['chart']['dots']] == [False, False, True]
    assert first['has_old'] and first['latest']['label'] == 'Phase 1 · Lab · 2026-27'
    assert second['subject'] == 'DBMS' and not second['has_old']
