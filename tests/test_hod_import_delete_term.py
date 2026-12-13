"""HOD deletion of one selected import."""
import re
from feedback_system import db
from test_hod_semester_import import (CSE, _book, _hod, _send, app)  # noqa: F401
from test_hod_import_listing import _term_token


def _count(sql):
    return db.query(sql, one=True)[0]


def _delete(client, token, confirm=None):
    if confirm is None:
        match = re.search(rb'name="confirm" value="([a-f0-9]+)"', client.get('/hod/import').data)
        confirm = match[1].decode() if match else 'invalid'
    return client.post('/hod/import/delete', data={
        '_csrf': _csrf(client), 'term': token, 'confirm': confirm}, follow_redirects=True)


def _csrf(client):
    from test_hod_semester_import import token_from
    return token_from(client, '/hod/import')


def test_delete_removes_only_that_department(app):  # noqa: F811
    _uid, client = _hod(app)
    _send(client, _book(CSE))
    with app.app_context():
        assert _count('SELECT COUNT(*) FROM timetables') > 0
        token = _term_token(app)
    r = _delete(client, token)
    assert b'was deleted' in r.data
    with app.app_context():
        assert _count('SELECT COUNT(*) FROM timetables') == 0
        assert _count('SELECT COUNT(*) FROM class_sessions') == 0
    assert b'Nothing has been imported' in client.get('/hod/import').data


def test_unconfirmed_form_deletion_refused(app):  # noqa: F811
    _uid, client = _hod(app)
    _send(client, _book(CSE))
    with app.app_context():
        r = db.query('SELECT t.id AS tt, t.academic_year_id AS ay, t.semester_id AS sem, '
                     't.branch_id AS br, cs.id AS sid FROM timetables t '
                     'JOIN class_sessions cs ON cs.timetable_id=t.id', one=True)
        db.insert_id("INSERT INTO feedback_forms(title, phase, status, academic_year_id, "
                     "semester_id, branch_id, timetable_id, session_id) "
                     "VALUES('p1','phase1','draft',?,?,?,?,?)",
                     (r['ay'], r['sem'], r['br'], r['tt'], r['sid']))
        db.get_db().commit()
        token = _term_token(app)
    _delete(client, token, confirm="")
    with app.app_context():
        assert _count('SELECT COUNT(*) FROM timetables') > 0


def test_other_hod_cannot_delete_this_department(app):  # noqa: F811
    _uid, client = _hod(app)
    _send(client, _book(CSE))
    with app.app_context():
        token = _term_token(app)
    _uid2, other = _hod(app, code='HOD2', dept='ECE')
    _delete(other, token)
    with app.app_context():
        assert _count('SELECT COUNT(*) FROM timetables') > 0


def test_selected_empty_open_forms_removed_and_users_kept(app):
    from test_hod_import_listing import _add_form
    _, client = _hod(app)
    _send(client, _book(CSE), semester='2')
    token = _term_token(app)
    for _ in range(18):
        _add_form(app, 'phase1', 'open')
    with app.app_context():
        users = _count('SELECT COUNT(*) FROM users')
    assert b'18 empty' in client.get('/hod/import').data
    assert b'was deleted' in _delete(client, token).data
    with app.app_context():
        assert _count('SELECT COUNT(*) FROM feedback_forms') == 0
        assert _count('SELECT COUNT(*) FROM users') == users
        assert _count('SELECT COUNT(*) FROM timetables') == 0


def test_new_submission_after_selection_blocks_delete(app):
    from test_hod_import_listing import _add_form
    _, client = _hod(app)
    _send(client, _book(CSE))
    token = _term_token(app)
    _add_form(app, 'phase1', 'open')
    confirm = re.search(rb'name="confirm" value="([a-f0-9]+)"', client.get('/hod/import').data)[1]
    with app.app_context():
        db.execute('INSERT INTO submissions(form_id, student_user_id) '
                   'SELECT f.id, e.student_user_id FROM feedback_forms f CROSS JOIN enrollments e LIMIT 1')
        db.get_db().commit()
    assert b'student submission' in _delete(client, token, confirm.decode()).data
    with app.app_context():
        assert _count('SELECT COUNT(*) FROM submissions') == 1
        assert _count('SELECT COUNT(*) FROM timetables') == 1


def test_delete_lab_import_preserves_other_semester_and_permits_retry(app):
    from test_import_lab_room_second import _workbook
    from io import BytesIO
    import openpyxl
    _, client = _hod(app)
    book = openpyxl.load_workbook(_workbook())
    book.active.title = 'CSE'
    buf = BytesIO()
    book.save(buf)
    data = buf.getvalue()
    assert _send(client, data, semester='2').status_code == 200
    token = _term_token(app)
    assert _send(client, _book(CSE), semester='1').status_code == 200
    assert b'was deleted' in _delete(client, token).data
    with app.app_context():
        assert _count('SELECT COUNT(*) FROM second_faculty_assignments') == 0
        assert _count('SELECT COUNT(*) FROM teacher_subject_settings') == 0
        assert _count('SELECT COUNT(*) FROM timetables') == 1
        assert _count('SELECT s.number FROM semesters s JOIN timetables t ON s.id=t.semester_id') == 1
    assert _send(client, data, semester='2').status_code == 200
    assert _send(client, data, semester='2').status_code == 409


def test_new_form_invalidates_selection_and_draft_blocks_retry(app):
    from test_hod_import_listing import _add_form
    _, client = _hod(app)
    _send(client, _book(CSE))
    token = _term_token(app)
    confirm = re.search(rb'name="confirm" value="([a-f0-9]+)"', client.get('/hod/import').data)[1]
    _add_form(app, 'phase1', 'open')
    assert b'Review the current semester' in _delete(client, token, confirm.decode()).data
    with app.app_context():
        db.execute('INSERT INTO form_drafts(form_id, student_user_id) '
                   'SELECT f.id, e.student_user_id FROM feedback_forms f CROSS JOIN enrollments e LIMIT 1')
        db.get_db().commit()
    page = client.get('/hod/import').data
    assert b'saved student draft' in page and b'Delete selected import' not in page


def test_shared_form_blocks_both_terms(app):
    from test_hod_import_listing import _add_form
    _, client = _hod(app)
    _send(client, _book(CSE), semester='2')
    _add_form(app, 'phase1', 'open')
    _send(client, _book(CSE), semester='3')
    with app.app_context():
        db.execute('INSERT INTO form_sessions(form_id, session_id) '
                   'SELECT f.id, cs.id FROM feedback_forms f CROSS JOIN class_sessions cs '
                   'WHERE cs.id<>f.session_id')
        db.get_db().commit()
    page = client.get('/hod/import').data
    assert page.count(b'linked to another term') == 2
    assert b'Delete selected import' not in page
