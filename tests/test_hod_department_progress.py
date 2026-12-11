"""HOD Overview: the Department-wise Feedback Progress chart (synthetic data).

The HOD owns CSE and MECH; EEE belongs to nobody in this test.  The chart must
count each student once per department however many forms they are eligible for,
ignore submissions from students who were not eligible, follow the HOD's own
departments and filters, and never show student identities.
"""
import os
import tempfile

import pytest

from feedback_system import create_app
from feedback_system import db as db_module
from feedback_system import hod
from feedback_system.security import hash_password
from helpers import login


@pytest.fixture(scope='module')
def app():
    tmpdir = tempfile.mkdtemp(prefix='ffs-hodprogress-')
    yield create_app({
        'TESTING': True, 'DATABASE': os.path.join(tmpdir, 'test.db'),
        'DATABASE_URL': None, 'SECRET_KEY': 'test-secret-hod-progress',
        'AUTO_IMPORT': False, 'ADMIN_EMAIL': 'admin@college.edu',
        'ADMIN_PASSWORD': 'admin123', 'REQUIRE_ACCOUNT_SETUP': False,
        'LOGIN_MAX_ATTEMPTS': 50,
    })


def _user(role, code, name=None):
    db_module.execute(
        """INSERT INTO users(role, username, emp_code, roll, name, email, password_hash,
                             is_active, onboarding_complete)
           VALUES(?,?,?,?,?,?,?,1,1)""",
        (role, code, code, code if role == 'student' else None, name or code,
         f'{code.lower()}@t.edu', hash_password('pass12345')))
    return db_module.query('SELECT id FROM users WHERE username=?', (code,), one=True)['id']


def _form(branch, ay, sem, tt, teacher, students, subj, status='open'):
    sid = db_module.insert_id(
        """INSERT INTO class_sessions(timetable_id, subject_code, subject_name,
               teacher_user_id, period_no) VALUES(?,?,?,?,?)""",
        (tt, subj, f'Subject {subj}', teacher, 1))
    fid = db_module.insert_id(
        """INSERT INTO feedback_forms(title, academic_year_id, semester_id, branch_id,
               timetable_id, session_id, status, snapshot_subject_code, snapshot_subject_name,
               category) VALUES(?,?,?,?,?,?, ?, ?, ?, 'main')""",
        (f'Form {subj}', ay, sem, branch, tt, sid, status, subj, f'Subject {subj}'))
    db_module.execute('INSERT INTO form_sessions(form_id, session_id) VALUES(?,?)', (fid, sid))
    for stu in students:
        db_module.execute(
            'INSERT INTO session_students(session_id, student_user_id) VALUES(?,?)', (sid, stu))
    return fid


@pytest.fixture(scope='module')
def world(app):
    with app.app_context():
        db_module.execute("INSERT INTO academic_years(name, is_active) VALUES('2026-27', 1)")
        ay = db_module.query("SELECT id FROM academic_years WHERE name='2026-27'", one=True)['id']
        db_module.execute("INSERT INTO semesters(number, label) VALUES(3, 'Semester 3')")
        sem = db_module.query('SELECT id FROM semesters WHERE number=3', one=True)['id']
        w = {'ay': ay, 'sem': sem}
        for code in ('CSE', 'MECH', 'EEE'):
            db_module.execute('INSERT INTO branches(code, name) VALUES(?,?)', (code, code + ' Dept'))
            w[code] = db_module.query('SELECT id FROM branches WHERE code=?', (code,), one=True)['id']
        tt = {}
        for code, br in (('CSE-A', 'CSE'), ('MECH-A', 'MECH'), ('EEE-A', 'EEE')):
            tt[code] = db_module.insert_id(
                'INSERT INTO timetables(branch_id, semester_id, code, name) VALUES(?,?,?,?)',
                (w[br], sem, code, code))
        cse = [_user('student', f'CS{i}') for i in range(3)]
        mech = [_user('student', f'ME{i}') for i in range(2)]
        eee = [_user('student', 'EE0')]
        outsider = _user('student', 'OUT0')             # in no session: never eligible
        t1, t2, t3 = (_user('teacher', c) for c in ('TCH1', 'TCH2', 'TCH3'))
        # CSE: two forms, the same 3 students in both.
        w['cse_f1'] = _form(w['CSE'], ay, sem, tt['CSE-A'], t1, cse, 'C1')
        w['cse_f2'] = _form(w['CSE'], ay, sem, tt['CSE-A'], t1, cse, 'C2')
        w['mech_f1'] = _form(w['MECH'], ay, sem, tt['MECH-A'], t2, mech, 'M1')
        w['eee_f1'] = _form(w['EEE'], ay, sem, tt['EEE-A'], t3, eee, 'E1')
        # CS0 submits both CSE forms, CS1 submits one; the outsider "submits" CSE form 1.
        for fid, stu in ((w['cse_f1'], cse[0]), (w['cse_f2'], cse[0]),
                         (w['cse_f1'], cse[1]), (w['cse_f1'], outsider)):
            db_module.execute(
                'INSERT INTO submissions(form_id, student_user_id) VALUES(?,?)', (fid, stu))
        w['hod'] = _user('hod', 'HODP', 'Dr. Progress')
        for br, t in (('CSE', 'CSE-A'), ('MECH', 'MECH-A')):
            db_module.execute(
                """INSERT INTO hod_allocations(hod_user_id, academic_year_id, branch_id,
                       semester_id, timetable_id) VALUES(?,?,?,?,?)""",
                (w['hod'], ay, w[br], sem, tt[t]))
        return w


def _hod_user(app, w):
    with app.app_context():
        return db_module.query('SELECT * FROM users WHERE id=?', (w['hod'],), one=True)


def _branches(app, w, *codes):
    with app.app_context():
        return [dict(id=w[c], code=c, name=c + ' Dept') for c in codes]


def _by_label(progress):
    return {r['label']: r for r in progress['rows']}


def test_each_student_counted_once_and_outsiders_ignored(app, world):
    with app.app_context():
        user = db_module.query('SELECT * FROM users WHERE id=?', (world['hod'],), one=True)
        p = hod._department_progress(user, _branches(app, world, 'CSE', 'MECH'), None, None)
        rows = _by_label(p)
        assert set(rows) == {'CSE', 'MECH'}             # EEE is not this HOD's department
        assert (rows['CSE']['eligible'], rows['CSE']['submitted'], rows['CSE']['pending']) == (3, 2, 1)
        assert (rows['MECH']['eligible'], rows['MECH']['submitted'], rows['MECH']['pending']) == (2, 0, 2)


def test_form_filter_narrows_the_bar(app, world):
    with app.app_context():
        user = db_module.query('SELECT * FROM users WHERE id=?', (world['hod'],), one=True)
        p = hod._department_progress(user, _branches(app, world, 'CSE', 'MECH'),
                                     None, world['cse_f2'])
        rows = _by_label(p)
        assert set(rows) == {'CSE'}
        assert (rows['CSE']['eligible'], rows['CSE']['submitted']) == (3, 1)   # only CS0 on form 2
        assert p['form_id'] == world['cse_f2']


def test_stale_form_selection_is_dropped(app, world):
    with app.app_context():
        user = db_module.query('SELECT * FROM users WHERE id=?', (world['hod'],), one=True)
        p = hod._department_progress(user, _branches(app, world, 'CSE'), None,
                                     world['eee_f1'])      # another department's form
        assert p['form_id'] is None
        assert set(_by_label(p)) == {'CSE'}


def test_empty_when_filters_match_nothing(app, world):
    with app.app_context():
        user = db_module.query('SELECT * FROM users WHERE id=?', (world['hod'],), one=True)
        p = hod._department_progress(user, _branches(app, world, 'CSE'), 999999, None)
        assert p['rows'] == [] and p['chart'] == []


def test_overview_page_shows_chart_without_student_identities(app, world):
    c = app.test_client()
    assert login(c, '/hod/login', {'emp_code': 'HODP', 'password': 'pass12345'}).status_code == 302
    r = c.get('/hod/')
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert 'Department-wise Feedback Progress' in html
    assert 'title="CSE: 3 eligible, 2 submitted, 1 pending"' in html
    assert 'title="MECH: 2 eligible, 0 submitted, 2 pending"' in html
    assert 'EEE:' not in html
    for roll in ('CS0', 'CS1', 'ME0', 'OUT0'):          # no respondent identity anywhere in the chart
        assert roll not in html
    # Department selector narrows the chart too; a hand-edited foreign department opens nothing.
    one = c.get(f"/hod/?branch_id={world['MECH']}").get_data(as_text=True)
    assert 'title="MECH:' in one and 'title="CSE:' not in one
    foreign = c.get(f"/hod/?branch_id={world['EEE']}").get_data(as_text=True)
    assert 'title="EEE:' not in foreign
