"""Permanent semester removal with a deletion-approval OTP. Isolated databases only."""
import re

import pytest

from feedback_system import db, mailer, services, semester_lifecycle as lc
from helpers import get_csrf
from test_import_delete import _admin
from test_semester_lifecycle import (app, load, term, SEM3, session_of, make_form,
                                     answer, _add_suggestion, admin_user)

YEAR = '2025-26'


@pytest.fixture()
def inbox(monkeypatch):
    monkeypatch.setenv('DELETE_OTP_EMAIL', 'approval@college.edu')
    sent = []
    def send(to, subject, text, html):
        assert to == 'approval@college.edu'
        sent.append(re.search(r'\n\n([0-9]{6})\n\n', text)[1])
        return True
    monkeypatch.setattr(mailer, 'send_email', send)
    return sent


def path(token):
    return f'/admin/semesters/{token}/delete'


def request_code(client, url, mode):
    page = client.get(url)
    assert page.status_code == 200
    digest = re.search('name="digest" value="([^"]+)"', page.text)[1]
    data = dict(_csrf=get_csrf(page.text), action='send', mode=mode, digest=digest)
    return client.post(url, data=data, follow_redirects=True)


def confirm(client, url, code):
    return client.post(url, data=dict(_csrf=get_csrf(client.get('/admin/semesters').text),
                                      action='delete', code=code), follow_redirects=True)


@pytest.mark.parametrize('mode', ['keep', 'discard'])
def test_archived_term_with_feedback_and_suggestions(app, inbox, mode):
    load(app, 3, YEAR, SEM3)
    token = term(app, 3, YEAR)
    url = path(token)
    sid = session_of(app, 3, YEAR)
    for phase in ('phase1', 'phase2'):
        fid = make_form(app, sid, phase=phase)
        assert answer(app, sid, fid, 'R1')[0]
        with app.app_context():
            services.set_form_status(fid, 'closed', admin_user(app)['id'])
    _add_suggestion(app, 3, YEAR, 'Pending issue')
    _add_suggestion(app, 3, YEAR, 'Earlier issue', 'resolved')
    with app.app_context():
        lc.archive_terms(db.get_db(), [token], admin_user(app), acknowledge_warnings=True)
    load(app, 3, YEAR, [('TT2', 'B01', 'T2', 'B2')], dept='ECE')
    other = term(app, 3, YEAR, 'ECE')
    with app.app_context():
        users = db.query('SELECT COUNT(*) FROM users', one=True)[0]
    c = _admin(app)
    assert url in c.get('/admin/semesters?status=archived').text
    assert 'Request a deletion code' in confirm(c, url, '000000').text
    page = request_code(c, url, mode)
    assert 'Verify OTP' in page.text
    assert len(inbox) == 1
    assert 'Request a deletion code' in confirm(c, path(other), inbox[0]).text
    wrong = '000000' if inbox[0] != '000000' else '111111'
    assert 'Invalid or expired' in confirm(c, url, wrong).text
    with app.app_context():
        assert db.query('SELECT COUNT(*) FROM submissions', one=True)[0] == 2
    response = confirm(c, url, inbox[0])
    assert 'Deleted Semester' in response.text, re.findall(r'.{0,20}(?:failed|OTP|changed).{0,90}', response.text)
    with app.app_context():
        for table in ('semester_lifecycle', 'feedback_forms', 'submissions', 'answers',
                      'feedback_responses', 'student_complaints', 'form_questions', 'form_sessions'):
            assert db.query(f'SELECT COUNT(*) FROM {table}', one=True)[0] == 0, table
        assert db.query('SELECT COUNT(*) FROM users', one=True)[0] == users
        assert [t['token'] for t in lc.list_terms(db.get_db())] == [other]
        stats = services.dashboard_stats()
        assert (stats['students'], stats['teachers'], stats['branches'], stats['timetables']) == (1, 1, 1, 1)
        assert stats['sessions'] == 1 and stats['forms'] == stats['submissions'] == 0
        assert set(services.dashboard_stats([lc.parse_term(token)[2]]).values()) == {0}
        saved = db.query('SELECT * FROM historical_faculty_scores')
        assert len(saved) == int(mode == 'keep')
        if saved:
            assert saved[0]['phase1'] == saved[0]['phase2'] == 50.0
            assert saved[0]['subject'] == 'CS301'
            assert saved[0]['faculty_type'] == 'main' and saved[0]['program'] == 'CSE'
        assert db.query("SELECT 1 FROM audit_log WHERE action='admin.semester_deleted'")
    assert 'Request a deletion code' in confirm(c, url, inbox[0]).text


def test_delivery_expiry_scope_and_stale_preview(app, inbox, monkeypatch):
    load(app, 3, YEAR, SEM3)
    url = path(term(app, 3, YEAR))
    c = _admin(app)
    assert c.post(url, data={'action':'delete'}).status_code == 400
    assert 'choose whether' in request_code(c, url, '').text and not inbox
    with monkeypatch.context() as m:
        m.delenv('DELETE_OTP_EMAIL')
        assert 'disabled' in c.get(url).text
    with monkeypatch.context() as m:
        m.setattr(mailer, 'send_email', lambda *args: False)
        assert 'delivery failed' in request_code(c, url, 'keep').text
    request_code(c, url, 'keep')
    with app.app_context():
        db.execute("UPDATE email_codes SET expires_ts=0 WHERE purpose LIKE 'delete_term:%'")
    assert 'Invalid or expired' in confirm(c, url, inbox[-1]).text
    request_code(c, url, 'discard')
    _add_suggestion(app, 3, YEAR, 'New issue')
    assert 'semester changed' in confirm(c, url, inbox[-1]).text
    with app.app_context():
        assert db.query('SELECT 1 FROM timetables')
        assert db.query('SELECT 1 FROM student_complaints')


def test_hod_import_active_admin_only(app, inbox):
    from test_hod_semester_import import _hod, _send, _book, CSE
    with app.app_context():
        db.execute("INSERT INTO branches(code, name) VALUES('CSE', 'CSE')")
    _, hod = _hod(app)
    assert b'Import complete' in _send(hod, _book(CSE)).data
    with app.app_context():
        url = path(lc.list_terms(db.get_db())[0]['token'])
    assert hod.get(url).status_code in (302,403)
    c = _admin(app)
    request_code(c, url, 'discard')
    assert 'Deleted Semester' in confirm(c, url, inbox[0]).text
    with app.app_context():
        assert not db.query('SELECT 1 FROM timetables')
        assert not db.query('SELECT 1 FROM timetable_imports')
        assert set(services.dashboard_stats().values()) == {0}
    tiles = c.get('/admin/').text.split('class="tiles mb admin-stats">')[1].split('Quick Actions')[0]
    assert re.findall(r'class="num">([0-9]+)<', tiles) == ['0'] * 8


def test_shared_form_blocked_and_a_failure_rolls_back(app, inbox, monkeypatch):
    from feedback_system import semester_delete
    load(app, 3, YEAR, SEM3)
    load(app, 1, YEAR, [('TT2', 'B01', 'T2', 'B2')])
    sid = session_of(app, 3, YEAR)
    other = session_of(app, 1, YEAR, 'T2')
    fid = make_form(app, sid)
    assert answer(app, sid, fid, 'R1')[0]
    _add_suggestion(app, 3, YEAR, 'Room lighting')
    with app.app_context():
        db.execute('INSERT INTO form_sessions(form_id,session_id) VALUES(?,?)', (fid, other))
    url = path(term(app, 3, YEAR))
    c = _admin(app)
    assert 'shares records' in c.get(url, follow_redirects=True).text
    with app.app_context():
        db.execute('DELETE FROM form_sessions WHERE form_id=? AND session_id=?', (fid, other))
    request_code(c, url, 'keep')
    def fail(*args):
        raise RuntimeError('simulated audit failure')
    monkeypatch.setattr(semester_delete, 'insert_audit', fail)
    assert 'deletion failed' in confirm(c, url, inbox[0]).text
    with app.app_context():
        assert db.query('SELECT 1 FROM feedback_forms WHERE id=?', (fid,))
        assert db.query('SELECT 1 FROM submissions WHERE form_id=?', (fid,))
        assert db.query('SELECT 1 FROM student_complaints')
        assert not db.query('SELECT 1 FROM historical_faculty_scores')


def test_keep_never_overwrites_existing_scores(app, inbox):
    load(app, 3, YEAR, SEM3)
    sid = session_of(app, 3, YEAR)
    fid = make_form(app, sid)
    assert answer(app, sid, fid, 'R1')[0]
    with app.app_context():
        services.set_form_status(fid, 'closed', admin_user(app)['id'])
        db.execute("""INSERT INTO historical_faculty_scores
            (program,emp_code,teacher_name,semester,subject,batch,faculty_type,phase1)
            VALUES('CSE','T1','Teacher T1',3,'CS301','2025 batch','main',88)""")
    url = path(term(app, 3, YEAR))
    c = _admin(app)
    request_code(c, url, 'keep')
    assert 'conflicts with these scores' in confirm(c, url, inbox[0]).text
    with app.app_context():
        assert db.query('SELECT phase1 FROM historical_faculty_scores', one=True)[0] == 88
        assert db.query('SELECT 1 FROM feedback_forms WHERE id=?', (fid,))


def test_dean_gets_the_code_on_their_own_email(app, inbox, monkeypatch):
    from test_hod_semester_import import _hod, _send, _book, CSE
    with app.app_context():
        db.execute("INSERT INTO branches(code, name) VALUES('CSE', 'CSE')")
    _, hod = _hod(app)
    assert b'Import complete' in _send(hod, _book(CSE)).data
    with app.app_context():
        url = path(lc.list_terms(db.get_db())[0]['token'])
        db.execute("UPDATE users SET role='dean', email='dean@college.edu' WHERE role='hod'")
        dean = db.query("SELECT id FROM users WHERE role='dean'", one=True)['id']
    with hod.session_transaction() as sess:
        assert sess['uid'] == dean
    sent = []
    monkeypatch.setattr(mailer, 'send_email',
                        lambda to, subject, text, html: sent.append(to) or True)
    request_code(hod, url, 'discard')
    assert sent == ['dean@college.edu']
