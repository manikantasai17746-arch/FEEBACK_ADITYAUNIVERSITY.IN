"""The HOD import page lists the data already imported for the HOD's own department."""
from feedback_system import db
from test_hod_semester_import import (CSE, _book, _hod, _send, app)  # noqa: F401


def test_empty_state_then_listing_after_import(app):  # noqa: F811
    _uid, client = _hod(app)
    r = client.get('/hod/import')
    assert b'Imported data' in r.data and b'Nothing has been imported' in r.data
    assert b'>Import &amp; Archive Sem</a>' in r.data
    assert b'<h1>Import and Archive</h1>' in r.data

    r = _send(client, _book(CSE))                      # import form's own response
    assert b'Import complete' in r.data
    assert b'Semester 4' in r.data and b'2026-27' in r.data
    assert b'Nothing has been imported' not in r.data

    page = client.get('/hod/import').data.decode()      # and on a fresh visit
    assert 'imp-active' in page and 'T1' in page


def test_listing_shows_archived_badge_and_stays_in_department(app):  # noqa: F811
    _uid, client = _hod(app)
    _send(client, _book(CSE))
    with app.app_context():
        row = db.query(
            'SELECT t.academic_year_id AS ay, t.semester_id AS sem, t.branch_id AS br '
            'FROM timetables t', one=True)
        db.execute("INSERT INTO semester_lifecycle(academic_year_id, semester_id, branch_id, "
                   "status) VALUES(?,?,?, 'archived')", (row['ay'], row['sem'], row['br']))
    page = client.get('/hod/import').data.decode()
    assert 'imp-archived' in page and 'imp-active' not in page

    # A second HOD from another department sees none of it.
    _uid2, other = _hod(app, code='HOD2', dept='ECE')
    assert b'Nothing has been imported' in other.get('/hod/import').data


# --------------------------------------------------------------------------- #
# Archive button: blurred until Phase 1 and Phase 2 are completed
# --------------------------------------------------------------------------- #
def _term_token(app):
    with app.app_context():
        r = db.query('SELECT academic_year_id AS ay, semester_id AS sem, branch_id AS br '
                     'FROM timetables', one=True)
        return f"{r['ay']}-{r['sem']}-{r['br']}"


def _add_form(app, phase, status):
    with app.app_context():
        r = db.query('SELECT t.id AS tt, t.academic_year_id AS ay, t.semester_id AS sem, '
                     't.branch_id AS br, cs.id AS sid FROM timetables t '
                     'JOIN class_sessions cs ON cs.timetable_id=t.id', one=True)
        fid = db.insert_id(
            "INSERT INTO feedback_forms(title, phase, status, academic_year_id, semester_id, "
            "branch_id, timetable_id, session_id) VALUES(?,?,?,?,?,?,?,?)",
            (f'{phase} form', phase, status, r['ay'], r['sem'], r['br'], r['tt'], r['sid']))
        db.execute('INSERT INTO form_sessions(form_id, session_id) VALUES(?,?)',
                   (fid, r['sid']))
        db.get_db().commit()


def _archive(client, token):
    from helpers import token_from
    return client.post('/hod/import/archive', data={
        '_csrf': token_from(client, '/hod/import'), 'term': token}, follow_redirects=True)


def test_archive_button_is_blurred_until_both_phases_completed(app):  # noqa: F811
    _uid, client = _hod(app)
    _send(client, _book(CSE))
    page = client.get('/hod/import').data.decode()
    assert 'Phase 1 pending' in page and 'Phase 2 pending' in page
    assert 'imp-archive-btn" type="submit" disabled' in page

    _add_form(app, 'phase1', 'closed')                       # only Phase 1 done
    page = client.get('/hod/import').data.decode()
    assert 'Phase 1 completed' in page and 'Phase 2 pending' in page
    assert 'imp-archive-btn" type="submit" disabled' in page

    _add_form(app, 'phase2', 'closed')                       # both done
    page = client.get('/hod/import').data.decode()
    assert 'Phase 2 completed' in page
    assert 'imp-archive-btn" type="submit" disabled' not in page


def test_archive_is_refused_on_the_server_until_ready(app):  # noqa: F811
    _uid, client = _hod(app)
    _send(client, _book(CSE))
    token = _term_token(app)
    r = _archive(client, token)                               # forced POST, not ready
    assert b'cannot be archived yet' in r.data and b'Phase 1 is not completed' in r.data
    assert 'imp-archived' not in client.get('/hod/import').data.decode()

    _add_form(app, 'phase1', 'closed')
    _add_form(app, 'phase2', 'open')                          # still open -> blocked
    assert b'cannot be archived yet' in _archive(client, token).data

    with app.app_context():
        db.execute("UPDATE feedback_forms SET status='closed'")
    r = _archive(client, token)
    assert b'Archived:' in r.data
    page = client.get('/hod/import').data.decode()
    assert 'imp-archived' in page and 'Archived' in page


def test_hod_cannot_archive_another_departments_semester(app):  # noqa: F811
    _uid, client = _hod(app)
    _send(client, _book(CSE))
    _add_form(app, 'phase1', 'closed')
    _add_form(app, 'phase2', 'closed')
    token = _term_token(app)
    _uid2, other = _hod(app, code='HOD2', dept='ECE')
    r = _archive(other, token)
    assert b'only archive semesters of your own department' in r.data
    assert 'imp-archived' not in client.get('/hod/import').data.decode()
