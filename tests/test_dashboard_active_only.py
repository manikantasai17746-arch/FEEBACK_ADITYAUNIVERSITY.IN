"""The Admin dashboard counts ACTIVE data only: archived semesters are left out."""
import pytest
from feedback_system import db, services
from test_semester_lifecycle import app, load, SEM3  # noqa: F401


@pytest.fixture(autouse=True)
def _seed_term(app):
    load(app, 3, '2025-26', SEM3)


def _term(app):
    """(academic_year_id, semester_id, branch_id) of a term that has timetables + sessions."""
    row = db.query("""SELECT t.academic_year_id AS ay, t.semester_id AS sem, t.branch_id AS br
        FROM timetables t JOIN class_sessions cs ON cs.timetable_id=t.id
        WHERE t.is_deleted=0 AND cs.is_deleted=0 LIMIT 1""", one=True)
    return row['ay'], row['sem'], row['br']


def _archive(ay, sem, br):
    db.execute("INSERT INTO semester_lifecycle(academic_year_id, semester_id, branch_id, status, "
               "archived_at) VALUES(?,?,?, 'archived', CURRENT_TIMESTAMP)", (ay, sem, br))


def _unarchive(ay, sem, br):
    db.execute("DELETE FROM semester_lifecycle WHERE academic_year_id=? AND semester_id=? "
               "AND branch_id=?", (ay, sem, br))


def test_archived_term_is_not_counted_and_comes_back_when_restored(app):
    with app.app_context():
        ay, sem, br = _term(app)
        before = services.dashboard_stats()
        before_scoped = services.dashboard_stats([br])
        tts = db.query("SELECT COUNT(*) c FROM timetables WHERE is_deleted=0 AND academic_year_id=? "
                       "AND semester_id=? AND branch_id=?", (ay, sem, br), one=True)['c']
        sess = db.query("""SELECT COUNT(*) c FROM class_sessions cs JOIN timetables t
            ON t.id=cs.timetable_id WHERE cs.is_deleted=0 AND t.is_deleted=0 AND
            t.academic_year_id=? AND t.semester_id=? AND t.branch_id=?""",
                        (ay, sem, br), one=True)['c']
        assert tts and sess
        _archive(ay, sem, br)
        try:
            after = services.dashboard_stats()
            assert after['timetables'] == before['timetables'] - tts
            assert after['sessions'] == before['sessions'] - sess
            assert after['forms'] <= before['forms']
            assert after['submissions'] <= before['submissions']
            scoped = services.dashboard_stats([br])
            assert scoped['timetables'] == before_scoped['timetables'] - tts
            assert scoped['sessions'] == before_scoped['sessions'] - sess
        finally:
            _unarchive(ay, sem, br)
        assert services.dashboard_stats() == before
        assert services.dashboard_stats([br]) == before_scoped


def test_only_people_and_branches_with_current_assignments_count(app):
    load(app, 4, '2025-26', [('TT2', 'CS401', 'T1', 'R1')])
    with app.app_context():
        db.execute("INSERT INTO branches(code, name) VALUES('EMPTY', 'Empty department')")
        empty = db.query("SELECT id FROM branches WHERE code='EMPTY'", one=True)['id']
        s = services.dashboard_stats()
        assert (s['students'], s['teachers'], s['branches'], s['timetables']) == (2, 1, 1, 2)
        assert set(services.dashboard_stats([empty]).values()) == {0}


def test_forms_and_submissions_in_an_archived_term_are_not_counted(app):
    from test_semester_lifecycle import answer, make_form
    with app.app_context():
        sess = db.query("""SELECT cs.id, t.academic_year_id ay, t.semester_id sem, t.branch_id br
            FROM class_sessions cs JOIN timetables t ON t.id=cs.timetable_id
            WHERE cs.is_deleted=0 AND t.is_deleted=0 LIMIT 1""", one=True)
        ay, sem, br = sess['ay'], sess['sem'], sess['br']
        sid = sess['id']
    fid = make_form(app, sid, 'open', title='Dashboard count check')
    assert answer(app, sid, fid, 'R1')[0]
    with app.app_context():
        before = services.dashboard_stats()
        assert before['submissions'] == 1
        assert before['forms'] >= 1 and before['forms_open'] >= 1
        _archive(ay, sem, br)
        try:
            after = services.dashboard_stats()
            mine = db.query('SELECT COUNT(*) c FROM feedback_forms f WHERE f.id=? AND '
                            'NOT ' + services.lifecycle.archived_form_clause('f'), (fid,),
                            one=True)['c']
            assert mine == 0                       # the form itself is archived
            assert after['forms'] < before['forms']
            assert after['forms_open'] < before['forms_open']
            assert after['submissions'] == 0
        finally:
            _unarchive(ay, sem, br)
        assert services.dashboard_stats()['forms'] == before['forms']
