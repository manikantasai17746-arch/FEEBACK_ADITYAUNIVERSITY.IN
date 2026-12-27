"""Dean request-mail log and the HOD form count check (synthetic data, no SMTP)."""
from helpers import performance_url
import os
import tempfile

import pytest

from feedback_system import create_app, db, dean_requests, mailer
from helpers import get_csrf, login
from test_dean_hod_scope import _user

URL = '/dean/actions/request-form'


@pytest.fixture()
def app():
    tmp = tempfile.mkdtemp(prefix='ffs-deanreq-')
    return create_app({'TESTING': True, 'DATABASE': os.path.join(tmp, 'test.db'),
                       'DATABASE_URL': None, 'SECRET_KEY': 'k', 'AUTO_IMPORT': False,
                       'REQUIRE_ACCOUNT_SETUP': False, 'LOGIN_MAX_ATTEMPTS': 50})


def _form(w, category, phase, status, session, sfa=None):
    fid = db.insert_id(
        'INSERT INTO feedback_forms(title, category, phase, status, session_id, '
        'second_faculty_assignment_id) VALUES(?,?,?,?,?,?)',
        ('F', category, phase, status, w[session], sfa))
    db.execute('INSERT INTO form_sessions(form_id, session_id) VALUES(?,?)', (fid, w[session]))


@pytest.fixture()
def w(app):
    """HOD A: two sessions (s1 is a lab with a second faculty). HOD B: no e-mail address."""
    with app.app_context():
        w = {'ay': db.insert_id("INSERT INTO academic_years(name, is_active) VALUES('2026-27',1)"),
             'sem': db.insert_id("INSERT INTO semesters(number, label) VALUES(3,'Semester 3')"),
             'br': db.insert_id("INSERT INTO branches(code, name) VALUES('CSE','CSE')")}
        w['dean'] = _user('dean', 'RDEAN', 'Dean')
        for key, name in (('hodA', 'Dr. Alpha'), ('hodB', 'Dr. Beta')):
            w[key] = _user('hod', key, name)
            tt = db.insert_id(
                'INSERT INTO timetables(branch_id, semester_id, academic_year_id, code, name) '
                'VALUES(?,?,?,?,?)', (w['br'], w['sem'], w['ay'], key + '-T', key))
            w[key + 'tt'] = tt
            db.execute('INSERT INTO hod_allocations(hod_user_id, academic_year_id, branch_id, '
                       'semester_id, timetable_id) VALUES(?,?,?,?,?)',
                       (w[key], w['ay'], w['br'], w['sem'], tt))
            db.execute('INSERT INTO dean_hod_assignments(dean_user_id, hod_user_id) VALUES(?,?)',
                       (w['dean'], w[key]))
        db.execute('UPDATE users SET email=? WHERE id=?', ('a@example.com', w['hodA']))
        for key, code in (('s1', 'T1'), ('s2', 'T2')):
            w[code] = _user('teacher', code, f'Teacher {code}')
            w[key] = db.insert_id(
                'INSERT INTO class_sessions(timetable_id, subject_code, subject_name, '
                'teacher_user_id) VALUES(?,?,?,?)', (w['hodAtt'], key, 'Subject ' + key, w[code]))
        db.execute("INSERT INTO teacher_subject_settings(session_id, teacher_user_id, "
                   "lab_available, lab_status) VALUES(?,?,1,'available')", (w['s1'], w['T1']))
        second = _user('teacher', 'T3', 'Teacher T3')
        w['sfa'] = db.insert_id(
            "INSERT INTO second_faculty_assignments(session_id, subject_code, second_emp_code, "
            "second_teacher_user_id, status) VALUES(?,?,?,?,'confirmed')",
            (w['s1'], 's1', 'T3', second))
        db.execute('UPDATE users SET email=NULL WHERE id=?', (w['hodB'],))   # also commits
    return w


@pytest.fixture()
def dean(app, w, monkeypatch):
    monkeypatch.setattr(mailer, 'send_email', lambda *a, **k: True)
    c = app.test_client()
    assert login(c, '/dean/login', {'emp_code': 'RDEAN', 'password': 'pass12345'}).status_code == 302
    return c


def _send(c, w, term=None):
    # The active term is the default, exactly as the form pre-selects it.
    data = {'_csrf': get_csrf(c.get(URL).get_data(as_text=True)), 'phase': 'phase1',
            'due_date': '2099-01-10', 'student_due_date': '2099-01-20T17:15',
            'hod_id': [w['hodA'], w['hodB']], 'term': term or f"{w['ay']}-{w['sem']}"}
    return c.post(URL, data=data)


def _rows(app):
    with app.app_context():
        return [dict(r) for r in db.query('SELECT * FROM dean_request_mails ORDER BY hod_id')]


def _report(app, w):
    with app.app_context():
        hods = [{'id': w['hodA'], 'name': 'Dr. Alpha'}, {'id': w['hodB'], 'name': 'Dr. Beta'}]
        return dean_requests.report(w['dean'], hods, None)[2]


def test_one_row_per_hod(app, w, dean):
    _send(dean, w, f"{w['ay']}-{w['sem']}")
    rows = _rows(app)
    assert [(r['hod_id'], r['status']) for r in rows] == [(w['hodA'], 'sent'), (w['hodB'], 'no_email')]
    assert {(r['dean_id'], r['phase'], r['academic_year_id'], r['semester_id']) for r in rows} == {
        (w['dean'], 'phase1', w['ay'], w['sem'])}
    with app.app_context():
        assert db.query("SELECT COUNT(*) c FROM audit_log WHERE action='dean.request_feedback_form'",
                        one=True)['c'] == 1


def test_failed_mail_is_logged(app, w, dean, monkeypatch):
    monkeypatch.setattr(mailer, 'send_email', lambda *a, **k: False)
    _send(dean, w)
    assert [r['status'] for r in _rows(app)] == ['failed', 'no_email']


def test_counts_missing_list_and_drafts(app, w, dean):
    _send(dean, w)
    with app.app_context():
        _form(w, 'main', 'phase1', 'open', 's1')
        _form(w, 'main', 'phase1', 'draft', 's2')             # draft: still missing
        _form(w, 'lab', 'phase1', 'closed', 's1')
        _form(w, 'second', 'phase1', 'open', 's1', w['sfa'])
    alpha = _report(app, w)[0]
    (one,) = alpha['phases']                 # only Phase I was requested, so only Phase I shows
    assert one['label'] == 'Phase I'
    assert [(t['label'], t['published'], t['total']) for t in one['types']] == [
        ('Theory', 1, 2), ('Lab', 1, 1), ('Second', 1, 1)]
    assert [(m['teacher'], m['subject_code'], m['section']) for m in one['types'][0]['missing']] == [
        ('Teacher T2', 's2', 'hodA-T')]
    page = dean.get('/dean/actions').get_data(as_text=True)
    assert '/employee-photo/T2' in page and '/employee-photo/hodA' in page
    assert '3 / 4 published' in page and '<progress' in page
    assert 'Not equal: 1 missing' in page and 'All equal' in page and 'No form created' in page


def test_theory_row_counts_as_done_when_its_form_was_made_in_the_lab_wizard(app, w, dean):
    """s1 is Lab Available: a published Lab form on it also satisfies its Theory row. A draft
    Lab form does not, and a Lab form never covers a session that is not Lab Available."""
    _send(dean, w)
    with app.app_context():
        _form(w, 'lab', 'phase1', 'open', 's1')               # no Theory form for s1
        _form(w, 'lab', 'phase1', 'draft', 's2')              # draft never counts
    (one,) = _report(app, w)[0]['phases']
    theory, lab, _second = one['types']
    assert (theory['published'], theory['total']) == (1, 2)    # s1 done via its Lab form
    assert [m['subject_code'] for m in theory['missing']] == ['s2']
    assert (lab['published'], lab['total']) == (1, 1)
    with app.app_context():
        _form(w, 'lab', 'phase2', 'open', 's2')               # other phase: no effect on Phase I
    (one,) = _report(app, w)[0]['phases']
    assert [m['subject_code'] for m in one['types'][0]['missing']] == ['s2']


def test_pure_lab_subject_is_not_a_theory_assignment(app, w, dean):
    """The HOD Theory wizard skips course_type 'L' sessions, so the Dean must not expect a
    Theory form for them (that mismatch made 123 selected show as 141)."""
    _send(dean, w)
    with app.app_context():
        db.execute("UPDATE class_sessions SET course_type='L' WHERE id="
                   "(SELECT id FROM class_sessions WHERE subject_code='s2')")
    (one,) = _report(app, w)[0]['phases']
    theory = one['types'][0]
    assert theory['total'] == 1 and [m['subject_code'] for m in theory['missing']] == ['s1']


def test_score_review_mail_is_logged(app, w, dean):
    from test_dean_hod_scope import _form as scored_form
    with app.app_context():
        studs = [_user('student', f'RS{i}') for i in range(9)]
        fid = scored_form(w['br'], w['ay'], w['sem'], w['hodAtt'], w['T1'], studs, 'Excellent', 'X')
    page = dean.get(performance_url(band='high')).get_data(as_text=True)
    r = dean.post('/dean/performance/bands/email-hod', headers={'X-Requested-With': 'fetch'}, data={
        '_csrf': get_csrf(page), 'band': 'high', 'form_id': str(fid), 'subject': 'Review',
        'message': 'See {teachers}', 'submit_token': 't1'})
    assert r.status_code == 200
    assert [(x['hod_id'], x['status'], x['academic_year_id'], x['semester_id'])
            for x in _rows(app)] == [(w['hodA'], 'sent', w['ay'], w['sem'])]


def test_archived_semester_is_hidden_from_count_check(app, w, dean):
    _send(dean, w)
    with app.app_context():
        db.execute("INSERT INTO semester_lifecycle(academic_year_id, semester_id, branch_id, status) "
                   "VALUES(?,?,?,'archived')", (w['ay'], w['sem'], w['br']))
    before = _rows(app)
    page = dean.get(f"/dean/actions?term={w['ay']}-{w['sem']}").get_data(as_text=True)
    assert 'Form count check' not in page
    assert 'Archived — view only' not in page
    assert 'Teacher T2' not in page
    assert _report(app, w) == []
    _send(dean, w, f"{w['ay']}-{w['sem']}")                    # refused: nothing new is written
    assert _rows(app) == before


def test_archived_term_is_excluded_when_active_term_remains(app, w, dean):
    _send(dean, w)
    with app.app_context():
        sem4 = db.insert_id("INSERT INTO semesters(number, label) VALUES(4,'Semester 4')")
        tt = db.insert_id(
            'INSERT INTO timetables(branch_id, semester_id, academic_year_id, code, name) '
            'VALUES(?,?,?,?,?)', (w['br'], sem4, w['ay'], 'hodA-S4', 'Semester 4'))
        db.execute(
            'INSERT INTO hod_allocations(hod_user_id, academic_year_id, branch_id, '
            'semester_id, timetable_id) VALUES(?,?,?,?,?)',
            (w['hodA'], w['ay'], w['br'], sem4, tt))
        dean_requests.record(w['dean'], w['hodA'], 'phase1', w['ay'], sem4, 'sent')
        db.execute(
            "INSERT INTO semester_lifecycle(academic_year_id, semester_id, branch_id, status) "
            "VALUES(?,?,?,'archived')", (w['ay'], w['sem'], w['br']))

    terms, selected, rows = None, None, None
    with app.app_context():
        hods = [{'id': w['hodA'], 'name': 'Dr. Alpha'}, {'id': w['hodB'], 'name': 'Dr. Beta'}]
        terms, selected, rows = dean_requests.report(w['dean'], hods, None)
    assert [term['ids'] for term in terms] == [(w['ay'], sem4)]
    assert selected['ids'] == (w['ay'], sem4)
    assert [row['name'] for row in rows] == ['Dr. Alpha']
    page = dean.get('/dean/actions').get_data(as_text=True)
    assert 'Semester 4' in page and 'Semester 3' not in page
    assert 'Archived — view only' not in page


def test_archived_form_is_not_counted_as_published(app, w, dean):
    _send(dean, w)
    with app.app_context():
        _form(w, 'main', 'phase1', 'archived', 's1')
        _form(w, 'main', 'phase1', 'closed', 's2')

    main = _report(app, w)[0]['phases'][0]['types'][0]
    assert (main['published'], main['total']) == (1, 2)
    assert [missing['teacher'] for missing in main['missing']] == ['Teacher T1']


def test_working_department_limits_the_counts(app, w, dean):
    _send(dean, w)
    with app.app_context():
        hods = [{'id': w['hodA'], 'name': 'Dr. Alpha'}]
        other = dean_requests.report(w['dean'], hods, None, w['br'] + 1)
        own = dean_requests.report(w['dean'], hods, None, w['br'])[2][0]
    assert other == ([], None, [])
    assert [t['total'] for t in own['phases'][0]['types']] == [2, 1, 1]


def test_request_without_a_current_term_sends_nothing(app, w, dean, monkeypatch):
    """All terms archived: a POST with no term (or a stale term) mails nobody and logs nothing."""
    with app.app_context():
        db.execute("INSERT INTO semester_lifecycle(academic_year_id, semester_id, branch_id, status) "
                   "VALUES(?,?,?,'archived')", (w['ay'], w['sem'], w['br']))
    sent = []
    monkeypatch.setattr(mailer, 'send_email', lambda *a, **k: sent.append(a) or True)
    before = _rows(app)
    r = dean.post(URL, data={'_csrf': get_csrf(dean.get(URL).get_data(as_text=True)),   # no term field
                             'phase': 'phase1', 'hod_id': [w['hodA'], w['hodB']]})
    assert r.status_code == 302
    r = _send(dean, w, f"{w['ay']}-{w['sem']}")          # an archived term named explicitly
    assert r.status_code == 302
    assert sent == [] and _rows(app) == before
    with app.app_context():
        assert db.query("SELECT COUNT(*) c FROM audit_log WHERE action='dean.request_feedback_form'",
                        one=True)['c'] == 0


def test_only_requested_phase_is_shown(app, w, dean):
    _send(dean, w)                              # request sent for Phase I only
    alpha = _report(app, w)[0]
    assert [p['label'] for p in alpha['phases']] == ['Phase I']


def test_department_specific_emails_with_shared_semester(app, w, dean, monkeypatch):
    sent = {}

    def capture(to, subject, text, html, inline_images=None):
        assert to not in sent
        sent[to] = (text, html)
        return True

    monkeypatch.setattr(mailer, 'send_email', capture)
    with app.app_context():
        other = db.insert_id("INSERT INTO branches(code, name) VALUES('MCA','MCA')")
        db.execute('UPDATE timetables SET branch_id=? WHERE id=?', (other, w['hodBtt']))
        db.execute('UPDATE hod_allocations SET branch_id=? WHERE hod_user_id=?', (other, w['hodB']))
        db.execute("UPDATE users SET email='b@example.com' WHERE id=?", (w['hodB'],))
        # A broad department scope cannot override a specific allocation.
        db.execute('INSERT INTO user_department_scopes(user_id, branch_id) VALUES(?,?)',
                   (w['hodB'], w['br']))
    _send(dean, w, 'all')
    assert set(sent) == {'a@example.com', 'b@example.com'}
    for part in sent['a@example.com']:
        assert 'CSE' in part and 'MCA' not in part
    for part in sent['b@example.com']:
        assert 'MCA' in part and 'CSE' not in part

    sent.clear()
    cse = f"{w['ay']}-{w['sem']}-{w['br']}"
    _send(dean, w, cse)
    assert list(sent) == ['a@example.com']
    assert [r['hod_id'] for r in _rows(app)].count(w['hodB']) == 1
    sent.clear()
    dean.post(URL, data={'_csrf': get_csrf(dean.get(URL).get_data(as_text=True)),
                         'phase': 'phase1', 'term': cse, 'hod_id': w['hodB'],
                         'due_date': '2099-01-10', 'student_due_date': '2099-01-20T17:15'})
    assert not sent and len(_rows(app)) == 3


def test_counts_split_by_department_and_semester(app, w, dean):
    _send(dean, w)
    with app.app_context():
        other = db.insert_id("INSERT INTO branches(code, name) VALUES('MCA','MCA')")
        sem4 = db.insert_id("INSERT INTO semesters(number, label) VALUES(4,'Semester 4')")
        for bid, sem, code in [(other, w['sem'], 'M3'), (w['br'], sem4, 'C4')]:
            tt = db.insert_id(
                'INSERT INTO timetables(branch_id, semester_id, academic_year_id, code, name) '
                'VALUES(?,?,?,?,?)', (bid, sem, w['ay'], code, code))
            db.execute('INSERT INTO hod_allocations(hod_user_id, academic_year_id, branch_id, '
                       'semester_id, timetable_id) VALUES(?,?,?,?,?)',
                       (w['hodA'], w['ay'], bid, sem, tt))
        db.execute('UPDATE class_sessions SET timetable_id=? WHERE id=?',
                   (db.query("SELECT id FROM timetables WHERE code='M3'", one=True)['id'], w['s2']))
        dean_requests.record(w['dean'], w['hodA'], 'phase2', w['ay'], sem4, 'sent')
        _form(w, 'main', 'phase1', 'open', 's1')
        hods = [{'id': w['hodA'], 'name': 'Dr. Alpha'}]
        _, selected, rows = dean_requests.report(w['dean'], hods, 'all')
        assert selected['key'] == 'all'
        assert len(rows) == 3
        counts = {(r['department'], r['term']['ids'][1]): r['phases'] for r in rows}
        assert [p['label'] for p in counts['CSE', sem4]] == ['Phase II']
        assert [p['label'] for p in counts['MCA', w['sem']]] == ['Phase I']
        assert counts['CSE', w['sem']][0]['types'][0]['published'] == 1
        assert counts['MCA', w['sem']][0]['types'][0]['missing'][0]['emp_code'] == 'T2'
    page = dean.get(f'/dean/actions?term=all&department={other}').get_data(as_text=True)
    assert 'MCA &middot; 2026-27' in page and 'CSE &middot;' not in page
    assert '/employee-photo/T2' in page and '/employee-photo/T1' not in page


def test_failed_request_mail_tells_the_dean_why(app, w, dean, monkeypatch):
    monkeypatch.setattr(mailer, 'send_email', lambda *a, **k: False)
    monkeypatch.setattr(mailer, 'last_failure', lambda: 'the sender mail account reached its sending limit')
    response = _send(dean, w)
    page = dean.get('/dean/actions').get_data(as_text=True)
    assert 'reached its sending limit' in page
