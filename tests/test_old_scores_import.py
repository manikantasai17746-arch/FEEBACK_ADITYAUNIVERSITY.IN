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


def test_blank_template_download_and_check(app, admin):
    before = _count(app)
    url = URL + '/template.xlsx'
    assert url in admin.get(URL).get_data(as_text=True)
    response = admin.get(url)
    assert response.status_code == 200
    assert response.mimetype == 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    assert 'attachment; filename="old_teacher_scores_template.xlsx"' in response.headers['Content-Disposition']
    wb = openpyxl.load_workbook(BytesIO(response.data))
    assert len(wb.worksheets) == 1
    expected = HEAD.copy()  # Existing workbooks use the legacy Teacher header.
    expected[2] = 'Teacher Name'
    expected.append('Faculty Type')
    assert wb.active.data_validations.dataValidation[0].formula1 == '"Theory,Lab,Second"'
    assert list(wb.active.values) == [tuple(expected)]
    assert 'Emp Code, Teacher Name, Semester' in admin.get(URL).get_data(as_text=True)
    wb.active.append(['BCA', '0012', 'Test Teacher', 1, 'Maths', '2026-27', 88.5, 91])
    filled = BytesIO()
    wb.save(filled)
    assert _post(admin, filled.getvalue(), 'check').status_code == 200
    assert _count(app) == before


def test_admin_only(client):
    assert client.get(URL + '/template.xlsx').status_code in (302, 401, 403)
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
    assert branch and 'Maths' in html and 'Maths (Lab)' not in html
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
    phase_dots = [d for d in first['chart']['dots'] if not d['overall']]
    assert [d['current'] for d in phase_dots] == [False, False, True]
    assert sum(1 for d in first['chart']['dots'] if d['overall']) == 2  # one per source
    assert first['has_old'] and first['latest']['label'] == 'Phase 1 · Lab · 2026-27'
    assert second['subject'] == 'DBMS' and not second['has_old']


# ---- delete selected rows ---------------------------------------------------
def _seed(admin):
    with admin.application.app_context():      # the test database is shared by the whole session
        db.execute('DELETE FROM historical_scores')
    _post(admin, _book(['BCA', 1, 'TEST TEACHER', 1, 'Maths', '2026 batch', 73.3, 68],
                       ['BCA', 1, 'TEST TEACHER', 1, 'Maths', '2027 batch', 80, None],
                       ['BCA', 2, 'OTHER TEACHER', 2, 'Web', '2026 batch', 60, 70]), 'import')


def _ids(app):
    with app.app_context():
        return [r['id'] for r in db.query('SELECT id FROM historical_scores ORDER BY id')]


def _delete(client, ids, confirm='DELETE', token=True):
    data = {'action': 'delete', 'ids': ids, 'confirm': confirm}
    if token:
        data['_csrf'] = token_from(client, URL)
    return client.post(URL, data=data, follow_redirects=True)


def test_page_has_tick_boxes_and_delete_button(app, admin):
    _seed(admin)
    html = admin.get(URL).get_data(as_text=True)
    assert html.count('class="os-row"') == 3
    assert 'id="os-all"' in html and 'Delete selected' in html
    assert 'old_scores_delete.js' in html


def test_delete_selected_rows_only(app, admin):
    _seed(admin)
    first, second, third = _ids(app)
    html = _delete(admin, f'{first},{third}').get_data(as_text=True)
    assert '2 old-score rows were permanently deleted' in html
    assert _ids(app) == [second]
    assert 'Imported data (1 rows)' in html
    with app.app_context():
        assert db.query("SELECT COUNT(*) FROM audit_log WHERE action='delete_old_scores'",
                        one=True)[0] == 1


def test_delete_needs_the_typed_word(app, admin):
    _seed(admin)
    ids = ','.join(map(str, _ids(app)))
    for wrong in ('', 'delete', 'DEL', 'yes'):
        assert 'Type DELETE to confirm' in _delete(admin, ids, confirm=wrong).get_data(as_text=True)
    assert len(_ids(app)) == 3


def test_delete_rejects_bad_or_empty_ids(app, admin):
    _seed(admin)
    for bad in ('', ' , ', 'abc', '1;2', '-1', '0', '1,x'):
        _delete(admin, bad)
    assert len(_ids(app)) == 3


def test_delete_unknown_ids_removes_nothing(app, admin):
    _seed(admin)
    assert 'already deleted' in _delete(admin, '999999').get_data(as_text=True)
    assert len(_ids(app)) == 3


def test_delete_needs_csrf_and_admin(app, admin, client):
    _seed(admin)
    ids = ','.join(map(str, _ids(app)))
    assert _delete(admin, ids, token=False).status_code == 400
    assert client.post(URL, data={'action': 'delete', 'ids': ids, 'confirm': 'DELETE'}
                       ).status_code in (302, 400, 401, 403)
    assert len(_ids(app)) == 3


def test_delete_is_repeatable_after_reimport(app, admin):
    _seed(admin)
    _delete(admin, ','.join(map(str, _ids(app))))
    assert _ids(app) == []
    assert 'Nothing imported yet.' in admin.get(URL).get_data(as_text=True)
    _seed(admin)
    assert len(_ids(app)) == 3


# ---- teacher-wise layout (merged cells, other header names) -----------------
LAYOUT = ['S.no', 'Staff Name', 'Employee ID', 'Department', 'Semester', 'Subject Name',
          'Academic Year', 'Phase 1 %', 'Phase 2 %']


def _layout_book(*rows):
    wb = openpyxl.Workbook()
    wb.active.append(LAYOUT)
    for row in rows:
        wb.active.append(list(row))
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


TEACHER_WISE = [
    [1, 'TEST TEACHER', 7001, 'BCA', 1, 'Maths', '2026-27', 73.3, 68.1],
    [None, None, None, None, None, None, '2027-28', 65.8, 92],
    [None, None, None, 'BCA', 2, 'Web', '2026-27', 80.2, 84.2],
    [2, 'SECOND TEACHER', 7002, 'MCA', 1, 'Cloud', '2026-27', 60, None],
]


def test_teacher_wise_layout_is_read(app, admin):
    from feedback_system import history_import as hi
    rows = hi.read_scores(_layout_book(*TEACHER_WISE))
    assert [(r['emp_code'], r['program'], r['semester'], r['subject'], r['batch'])
            for r in rows] == [
        ('7001', 'BCA', 1, 'Maths', '2026 batch'), ('7001', 'BCA', 1, 'Maths', '2027 batch'),
        ('7001', 'BCA', 2, 'Web', '2026 batch'), ('7002', 'MCA', 1, 'Cloud', '2026 batch')]
    assert rows[3]['phase2'] is None
    with admin.application.app_context():
        db.execute('DELETE FROM historical_scores')
    assert '<strong>4</strong> rows added' in _post(
        admin, _layout_book(*TEACHER_WISE), 'import').get_data(as_text=True)


def test_layout_reimport_updates_rows_stored_either_way(app, admin):
    with app.app_context():
        db.execute('DELETE FROM historical_scores')
        for batch in ('2026 batch', '2027-28'):       # old imports may have used either wording
            db.execute("INSERT INTO historical_scores(program, emp_code, teacher_name, semester, "
                       "subject, batch, phase1, phase2) VALUES('BCA','7001','OLD',1,'Maths',?,1,1)",
                       (batch,))
    html = _post(admin, _layout_book(*TEACHER_WISE[:2]), 'import').get_data(as_text=True)
    assert '<strong>0</strong> rows added' in html and '<strong>2</strong> updated' in html
    assert _count(app) == 2


def test_blank_cells_still_rejected_for_a_new_teacher(admin):
    bad = _layout_book([1, 'TEST TEACHER', None, 'BCA', 1, 'Maths', '2026-27', 70, 80])
    assert _post(admin, bad, 'import').status_code == 400
    bad = _layout_book([1, 'TEST TEACHER', 7001, None, 1, 'Maths', '2026-27', 70, 80])
    assert _post(admin, bad, 'import').status_code == 400


def test_optional_faculty_types_round_trip(app, admin):
    from feedback_system import history_import as hi
    def typed(rows):
        book = openpyxl.load_workbook(BytesIO(hi.blank_template_xlsx()))
        for role, score in rows:
            book.active.append(['BCA', 'TYPE01', 'Test', 3, 'Maths', '2025-26', score, 85, role])
        data = BytesIO()
        book.save(data)
        return data.getvalue()

    data = typed([('Main', 72), ('LAB', 73), ('Second Faculty', 74), (None, 75)])
    assert _post(admin, data, 'import').status_code == 200
    assert _post(admin, typed([('Lab', 98)]), 'import').status_code == 200
    assert _post(admin, typed([('Bad', 92)]), 'check').status_code == 400
    assert _post(admin, typed([('Lab', 92), ('lab', 93)]), 'check').status_code == 400
    with app.app_context():
        rows = db.query(hi.SCORE_ROWS + " WHERE emp_code='TYPE01'")
        assert {r['faculty_type']: r['phase1'] for r in rows} == {
            'main': 72, 'lab': 98, 'second': 74, '': 75}
    assert _delete(admin, ','.join(r['id'] for r in rows)).status_code == 200
    with app.app_context():
        assert not db.query(hi.SCORE_ROWS + " WHERE emp_code='TYPE01'")


def test_upgrade_preserves_existing_history(tmp_path, monkeypatch):
    import sqlite3
    from feedback_system import history_import as hi
    path = str(tmp_path / 'scores.db')
    with monkeypatch.context() as patch:
        patch.setattr(db, 'MIGRATIONS', [m for m in db.MIGRATIONS if m[0] <= 55])
        db.run_migrations(path)
    with sqlite3.connect(path) as conn:
        conn.execute("""INSERT INTO historical_scores(program, emp_code, teacher_name, semester,
                     subject, batch, phase1) VALUES('A','001','Test',1,'Maths','2025 batch',0)""")
    db.run_migrations(path)
    db.run_migrations(path)
    with sqlite3.connect(path) as conn:
        assert conn.execute(hi.SCORE_ROWS + " WHERE emp_code='001'").fetchone()[-3:] == (0, None, '')
        assert conn.execute('SELECT COUNT(*) FROM historical_faculty_scores').fetchone()[0] == 0


def test_live_faculty_types_are_separate(app, monkeypatch):
    from feedback_system import admin, scoring
    forms = [dict(form_id=i, category=role, subject_name='Maths', overall_score=score)
             for i, (role, score) in enumerate([('main', 75), ('lab', 82), ('second', 90)], 1)]
    monkeypatch.setattr(scoring, 'faculty_scores_for_branches', lambda *a, **k: forms)
    real = db.query
    monkeypatch.setattr(db, 'query', lambda sql, *a, **kw:
                        [dict(id=f['form_id'], phase='phase1') for f in forms]
                        if 'SELECT id, phase' in sql else real(sql, *a, **kw))
    with app.app_context():
        rows = admin._current_phase_scores(1, branch_ids=[1], by_role=True)
    assert {r['faculty_type']: r['phase1'] for r in rows} == {
        'main': '75.0', 'lab': '82.0', 'second': '90.0'}
