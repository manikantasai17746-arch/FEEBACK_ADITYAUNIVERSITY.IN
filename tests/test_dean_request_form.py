"""Dean asks HODs by e-mail to create a Phase-I / Phase-II feedback form."""
import pytest

from feedback_system import db, mailer
from test_dean_band_downloads import _login, app, world  # noqa: F401

URL = '/dean/actions/request-form'


@pytest.fixture()
def dated_timetables(app, world):
    """The shared world's timetables have no academic year, so no term is offered.
    Give them the world's year for this test only, then restore them."""
    with app.app_context():
        db.execute('UPDATE timetables SET academic_year_id=? WHERE academic_year_id IS NULL', (world['ay'],))
    yield
    with app.app_context():
        db.execute('UPDATE timetables SET academic_year_id=NULL WHERE academic_year_id=?', (world['ay'],))


def test_request_goes_only_to_this_deans_hods(app, world, dated_timetables, monkeypatch):
    sent = []
    monkeypatch.setattr(mailer, 'send_email', lambda to, subject, *a, **k: sent.append((to, subject, a)) or True)
    with app.app_context():
        db.execute('UPDATE users SET email=? WHERE id=?', ('a@example.com', world['hodA']))
        db.execute('UPDATE users SET email=? WHERE id=?', ('m@example.com', world['hodM']))
    c = _login(app, 'PDEAN1')
    assert 'Request feedback form' in c.get('/dean/actions').get_data(as_text=True)
    page = c.get(URL).get_data(as_text=True)
    assert 'Select all HODs' in page and 'Students give feedback by' in page
    with c.session_transaction() as s:
        token = s.get('token')
    for dates in ({}, {'due_date': '2099-01-10'}, {'student_due_date': '2099-01-20T17:15'},
                  {'due_date': '2099-01-21', 'student_due_date': '2099-01-20T17:15'}):
        c.post(URL, data={'_csrf': token, 'phase': 'phase1', 'term': 'all',
                          'hod_id': [world['hodA']], **dates})
        assert not sent
    r = c.post(URL, data={'_csrf': token, 'phase': 'phase1', 'term': 'all',
                          'due_date': '2099-01-10', 'student_due_date': '2099-01-20T17:15',
                          'hod_id': [world['hodA']]})
    assert r.status_code == 302
    sent.clear()
    r = c.post(URL, data={'_csrf': token, 'phase': 'phase2', 'term': 'all',
                          'due_date': '2099-01-10', 'student_due_date': '2099-01-20T17:15',
                          'hod_id': [world['hodA'], world['hodM']]})
    assert r.status_code == 302
    assert [(t, sub) for t, sub, _ in sent] == [('a@example.com', 'Request: create the Phase-II feedback form')]
    body = sent[0][2][0]
    assert 'by 10 Jan 2099' in body
    assert 'Students must submit their feedback by 20 Jan 2099, 05:15 PM.' in body


def test_phase2_requires_a_sent_phase1_request_first(app, world, dated_timetables, monkeypatch):
    sent = []
    monkeypatch.setattr(mailer, 'send_email', lambda to, subject, *a, **k: sent.append((to, subject)) or True)
    with app.app_context():
        db.execute('UPDATE users SET email=? WHERE id=?', ('b@example.com', world['hodB']))
    c = _login(app, 'PDEAN1')
    c.get(URL)
    with c.session_transaction() as s:
        token = s.get('token')

    r = c.post(URL, data={'_csrf': token, 'phase': 'phase2', 'term': 'all',
                          'due_date': '2099-01-10', 'student_due_date': '2099-01-20T17:15',
                          'hod_id': [world['hodB']]}, follow_redirects=True)
    assert r.status_code == 200
    body = r.get_data(as_text=True)
    with c.session_transaction() as s:
        flashes = s.get('_flashes', [])
    assert 'Please create the Phase-I request first' in body, (
        f"final_path={r.request.path}; redirects={[x.location for x in r.history]}; "
        f"flashes={flashes}")
    assert sent == []
    with app.app_context():
        assert db.query(
            "SELECT COUNT(*) c FROM dean_request_mails WHERE dean_id=? AND hod_id=? "
            "AND phase='phase2'", (world['dean'], world['hodB']), one=True)['c'] == 0

    c.post(URL, data={'_csrf': token, 'phase': 'phase1', 'term': 'all',
                          'due_date': '2099-01-10', 'student_due_date': '2099-01-20T17:15',
                      'hod_id': [world['hodB']]})
    sent.clear()
    r = c.post(URL, data={'_csrf': token, 'phase': 'phase2', 'term': 'all',
                          'due_date': '2099-01-10', 'student_due_date': '2099-01-20T17:15',
                          'hod_id': [world['hodB']]})
    assert r.status_code == 302
    assert sent == [('b@example.com', 'Request: create the Phase-II feedback form')]



def test_all_semesters_sends_one_mail_per_hod_and_records_each_term(app, world, dated_timetables, monkeypatch):
    sent = []
    monkeypatch.setattr(mailer, 'send_email', lambda to, subject, *a, **k: sent.append((to, subject, a)) or True)
    with app.app_context():
        db.execute('UPDATE users SET email=? WHERE id=?', ('a@example.com', world['hodA']))
        base = db.query('SELECT branch_id, academic_year_id FROM timetables '
                        'WHERE is_deleted=0 AND academic_year_id IS NOT NULL LIMIT 1', one=True)
        db.execute("INSERT INTO semesters(number, label) VALUES(9, 'Semester 9')")
        other = db.query('SELECT id FROM semesters WHERE number=9', one=True)['id']
        tt = db.insert_id('INSERT INTO timetables(code, name, branch_id, semester_id, academic_year_id, is_deleted) '
                   'VALUES(?,?,?,?,?,0)', ('TT-OTHER', 'Other semester', base['branch_id'], other,
                                           base['academic_year_id']))
        db.execute('INSERT INTO hod_allocations(hod_user_id, academic_year_id, branch_id, '
                   'semester_id, timetable_id) VALUES(?,?,?,?,?)',
                   (world['hodA'], base['academic_year_id'], base['branch_id'], other, tt))
    c = _login(app, 'PDEAN1')
    page = c.get(URL).get_data(as_text=True)
    assert 'Select all semesters' in page
    with c.session_transaction() as s:
        token = s.get('token')
    r = c.post(URL, data={'_csrf': token, 'phase': 'phase1', 'term': 'all',
                          'due_date': '2099-01-10', 'student_due_date': '2099-01-20T17:15',
                          'hod_id': [world['hodA']]})
    assert r.status_code == 302
    assert len(sent) == 1                                  # one e-mail per HOD, not per semester
    with app.app_context():
        rows = db.query('SELECT DISTINCT semester_id FROM dean_request_mails WHERE hod_id=? AND status=?',
                        (world['hodA'], 'sent'))
        assert {r['semester_id'] for r in rows} >= {other}


def test_phase1_asks_for_department_and_filters_targets(app, world, dated_timetables, monkeypatch):
    sent = []
    monkeypatch.setattr(mailer, 'send_email', lambda to, subject, *a, **k: sent.append((to, subject)) or True)
    with app.app_context():
        db.execute('UPDATE users SET email=? WHERE id=?', ('a@example.com', world['hodA']))
        branch = db.query('SELECT branch_id FROM timetables '
                          'WHERE is_deleted=0 AND academic_year_id IS NOT NULL LIMIT 1', one=True)['branch_id']
    c = _login(app, 'PDEAN1')
    page = c.get(URL).get_data(as_text=True)
    assert 'Select all departments' in page and 'name="department"' in page
    assert 'name="dept_scope"' in page
    with c.session_transaction() as s:
        token = s.get('token')
    data = {'_csrf': token, 'phase': 'phase1', 'term': 'all', 'due_date': '2099-01-10',
            'student_due_date': '2099-01-20T17:15', 'hod_id': [world['hodA']]}
    # Phase-I with the department question but no department chosen: nothing is mailed.
    r = c.post(URL, data={**data, 'dept_scope': '1'})
    assert r.status_code == 302 and not sent
    # A department the Dean was never offered is ignored, so still nothing is mailed.
    r = c.post(URL, data={**data, 'dept_scope': '1', 'department': [999999]})
    assert r.status_code == 302 and not sent
    # An offered department goes through.
    r = c.post(URL, data={**data, 'dept_scope': '1', 'department': [branch]})
    assert r.status_code == 302
    assert sent == [('a@example.com', 'Request: create the Phase-I feedback form')]
    # Phase-II never asks for a department: a stray department list does not block it.
    sent.clear()
    r = c.post(URL, data={**data, 'phase': 'phase2', 'dept_scope': '1', 'department': []})
    assert r.status_code == 302
    assert sent == [('a@example.com', 'Request: create the Phase-II feedback form')]
