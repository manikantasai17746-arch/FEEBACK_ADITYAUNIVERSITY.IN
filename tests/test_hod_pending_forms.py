"""Popup for Dean-requested forms the HOD has not published yet."""
from feedback_system import db, dean_requests
from tests.test_hod_semester_import import _book, _hod, _send, app  # noqa: F401


def test_popup_only_after_dean_request(app):
    uid, hod = _hod(app)
    assert _send(hod, _book({'CSE': [('T1', 'E1', 'R1')]})).status_code == 200
    assert b'pending-forms-dialog' not in hod.get('/hod/').data
    with app.app_context():
        conn = db.get_db()
        ay, sem = conn.execute('SELECT academic_year_id, semester_id FROM timetables').fetchone()[0:2]
        conn.execute("INSERT INTO dean_request_mails(dean_id, hod_id, phase, academic_year_id, "
                     "semester_id, status) VALUES(?,?,?,?,?,'sent')", (uid, uid, 'phase1', ay, sem))
        conn.commit()
        rows = dean_requests.hod_pending(uid)
    assert [(r['phase'], r['total']) for r in rows] == [('Phase I', 1)]
    page = hod.get('/hod/').data
    assert b'pending-forms-dialog' in page and b'1 Theory' in page


def test_popup_hidden_after_student_deadline(app):
    uid, hod = _hod(app)
    assert _send(hod, _book({'CSE': [('T1', 'E1', 'R1')]})).status_code == 200
    with app.app_context():
        conn = db.get_db()
        ay, sem = conn.execute('SELECT academic_year_id, semester_id FROM timetables').fetchone()[0:2]
        dean_requests.record(uid, uid, 'phase1', ay, sem, 'sent', None, '2000-01-01T00:00:00')
        assert dean_requests.hod_pending(uid) == []
    assert b'pending-forms-dialog' not in hod.get('/hod/').data
    with app.app_context():
        # A later request with a new deadline brings the reminder back.
        dean_requests.record(uid, uid, 'phase1', ay, sem, 'sent', None, '2999-01-01T00:00:00')
        assert [r['phase'] for r in dean_requests.hod_pending(uid)] == ['Phase I']


def test_remind_me_later_until_pending_list_changes_or_new_login(app):
    uid, hod = _hod(app)
    book = _book({'CSE': [('T1', 'E1', 'R1'), ('T2', 'E2', 'R2')]})
    assert _send(hod, book).status_code == 200
    with app.app_context():
        conn = db.get_db()
        ay, sem = conn.execute('SELECT academic_year_id, semester_id FROM timetables').fetchone()[0:2]
        dean_requests.record(uid, uid, 'phase1', ay, sem, 'sent')
        rows = dean_requests.hod_pending(uid)
        # Publishing one form leaves a shorter list, which counts as a new state.
        fewer = [dict(rows[0], forms=rows[0]['forms'][1:])]
        assert dean_requests.pending_state(fewer) != dean_requests.pending_state(rows)
    assert b'pending-forms-dialog' in hod.get('/hod/').data
    with hod.session_transaction() as s:
        token = s.get('token')
    assert hod.post('/hod/pending-forms/later', headers={'X-CSRF-Token': token}).status_code == 204
    assert b'pending-forms-dialog' not in hod.get('/hod/').data
    with hod.session_transaction() as s:
        s['pending_forms_later'] = 'older-list'
    assert b'pending-forms-dialog' in hod.get('/hod/').data
