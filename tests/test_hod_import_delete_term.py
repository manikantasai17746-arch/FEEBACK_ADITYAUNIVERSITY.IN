"""HOD can delete a department's imported data only before Phase 1 is created."""
from feedback_system import db
from test_hod_semester_import import (CSE, _book, _hod, _send, app)  # noqa: F401
from test_hod_import_listing import _term_token


def _count(sql):
    return db.query(sql, one=True)[0]


def _delete(client, token):
    return client.post('/hod/import/delete', data={
        '_csrf': _csrf(client), 'term': token}, follow_redirects=True)


def _csrf(client):
    from test_hod_semester_import import token_from
    return token_from(client, '/hod/import')


def test_delete_button_shown_and_delete_removes_only_that_department(app):  # noqa: F811
    _uid, client = _hod(app)
    _send(client, _book(CSE))
    page = client.get('/hod/import').data.decode()
    assert 'imp-delete-btn' in page
    with app.app_context():
        assert _count('SELECT COUNT(*) FROM timetables') > 0
        token = _term_token(app)
    r = _delete(client, token)
    assert b'was deleted' in r.data
    with app.app_context():
        assert _count('SELECT COUNT(*) FROM timetables') == 0
        assert _count('SELECT COUNT(*) FROM class_sessions') == 0
    assert b'Nothing has been imported' in client.get('/hod/import').data


def test_delete_refused_once_phase1_form_exists(app):  # noqa: F811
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
    page = client.get('/hod/import').data.decode()
    assert 'imp-delete-btn' not in page
    assert 'can be deleted only before Phase 1 is created' in page
    _delete(client, token)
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
