"""An archived semester disappears from the HOD's create-feedback lookups (history stays)."""
import pytest

from feedback_system import db, hod
from feedback_system import semester_lifecycle as lc
from test_semester_lifecycle import (SEM3, admin_user, app, load, session_of, term)  # noqa: F401
from helpers import login

SEM4 = [('TT4', 'CS401', 'T1', 'R1'), ('TT4', 'CS401', 'T1', 'R2')]


def _hod_client(app, monkeypatch):
    with app.app_context():
        branch = db.get_db().execute('SELECT id FROM branches LIMIT 1').fetchone()[0]
        db.execute("""INSERT INTO users(role, username, emp_code, name, email, password_hash,
                      is_active, onboarding_complete) VALUES('hod','h1','H1','HOD','h1@t.edu','x',1,1)""")
        uid = db.query("SELECT id FROM users WHERE username='h1'", one=True)['id']
    monkeypatch.setattr(hod, 'scoped_branch_ids_or_none', lambda user: [branch])
    client = app.test_client()
    with client.session_transaction() as sess:
        sess['uid'] = uid
    return client, branch


def test_archived_term_is_not_offered_but_active_term_is(app, monkeypatch):
    load(app, 3, '2025-26', SEM3)
    load(app, 4, '2025-26', SEM4)
    client, branch = _hod_client(app, monkeypatch)
    with app.app_context():
        tts = {r['code']: r['id'] for r in db.query('SELECT id, code FROM timetables')}
        lc.archive_terms(db.get_db(), [term(app, 3, '2025-26')], None, 'done', True)
        db.get_db().commit()

    codes = {t['code'] for t in client.get(f'/hod/api/timetables?branch_id={branch}').get_json()['timetables']}
    assert codes == {'TT4'}                      # Semester 3 (archived) is gone, Semester 4 stays

    r = client.get(f"/hod/api/sessions?timetable_id={tts['TT1']}&timetable_id={tts['TT4']}").get_json()
    assert {s['subject_code'] for s in r['sessions']} == {'CS401'}

    pick = client.get(f'/hod/api/teacher-picker?branch_id={branch}&category=main').get_json()
    assert {s['code'] for s in pick['subjects']} == {'CS401'}


def test_hod_feedback_create_pages_hide_archived_terms(app, monkeypatch):
    """The Main / Lab / Second create pages (hod_feedback module) offer only active terms."""
    from feedback_system import hod_feedback
    load(app, 3, '2025-26', SEM3)
    load(app, 4, '2025-26', SEM4)
    client, branch = _hod_client(app, monkeypatch)
    monkeypatch.setattr(hod_feedback, 'scoped_branch_ids_or_none', lambda user: [branch])
    monkeypatch.setattr(hod_feedback, 'scoped_branches',
                        lambda user: [{'id': branch, 'code': 'CSE', 'name': 'CSE'}])
    monkeypatch.setattr(hod_feedback, 'scoped_timetable_ids', lambda user: None)
    monkeypatch.setattr(hod_feedback, 'timetable_scope_sql', lambda user, col: ('', []))

    def subjects(url):
        data = client.get(url).get_json()
        return {s['subject_code'] for s in data['subjects']}

    before = subjects(f'/hod/feedback/main/api/sessions?branch_id={branch}')
    assert before == {'CS301', 'CS401'}                     # both visible while active

    with app.app_context():
        lc.archive_terms(db.get_db(), [term(app, 3, '2025-26')], None, 'done', True)
        db.get_db().commit()

    assert subjects(f'/hod/feedback/main/api/sessions?branch_id={branch}') == {'CS401'}
    page = client.get(f'/hod/feedback/main?branch_id={branch}').get_data(as_text=True)
    assert 'CS401' in page and 'CS301' not in page          # the Main list page too
    # Lab / Second lists use the same rule (they are empty here, but must not error).
    assert client.get(f'/hod/feedback/lab?branch_id={branch}').status_code == 200
    assert client.get(f'/hod/feedback/second?branch_id={branch}').status_code == 200
