"""The HOD import page lists the data already imported for the HOD's own department."""
from feedback_system import db
from test_hod_semester_import import (CSE, _book, _hod, _send, app)  # noqa: F401


def test_empty_state_then_listing_after_import(app):  # noqa: F811
    _uid, client = _hod(app)
    r = client.get('/hod/import')
    assert b'Imported data' in r.data and b'Nothing has been imported' in r.data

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
