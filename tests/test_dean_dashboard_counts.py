"""Dean dashboard counts each STUDENT once, not once per feedback form."""
from helpers import performance_url
import os
import tempfile

import pytest

from feedback_system import create_app
from feedback_system import db as db_module
from feedback_system import dean
from feedback_system.security import hash_password


@pytest.fixture(scope='module')
def app():
    tmpdir = tempfile.mkdtemp(prefix='ffs-deancount-')
    yield create_app({
        'TESTING': True, 'DATABASE': os.path.join(tmpdir, 'test.db'),
        'DATABASE_URL': None, 'SECRET_KEY': 'test-secret-dean-counts',
        'AUTO_IMPORT': False, 'ADMIN_EMAIL': 'admin@college.edu',
        'ADMIN_PASSWORD': 'admin123', 'REQUIRE_ACCOUNT_SETUP': False,
    })


def _user(role, code):
    db_module.execute(
        """INSERT INTO users(role, username, emp_code, roll, name, email, password_hash,
                             is_active, onboarding_complete)
           VALUES(?,?,?,?,?,?,?,1,1)""",
        (role, code, code, code if role == 'student' else None, code,
         f'{code.lower()}@t.edu', hash_password('pass12345')))
    return db_module.query('SELECT id FROM users WHERE username=?', (code,), one=True)['id']


def test_students_not_multiplied_by_number_of_forms(app):
    with app.app_context():
        db_module.execute("INSERT INTO branches(code, name) VALUES('ZZ','Test Branch')")
        branch = db_module.query("SELECT id FROM branches WHERE code='ZZ'", one=True)
        branch_id = branch['id']
        branches = [dict(id=branch_id, code='ZZ', name='Test Branch')]
        sem = db_module.query('SELECT id FROM semesters LIMIT 1', one=True)
        if sem is None:
            db_module.execute("INSERT INTO semesters(number, label) VALUES(1, 'Sem 1')")
            sem = db_module.query('SELECT id FROM semesters LIMIT 1', one=True)
        tt = db_module.insert_id(
            "INSERT INTO timetables(branch_id, semester_id, code, name) VALUES(?,?,?,?)",
            (branch_id, sem['id'], 'ZZ-A', 'ZZ A'))
        teacher = _user('teacher', 'T1')
        students = [_user('student', f'S{i}') for i in range(3)]

        form_ids = []
        for k in range(4):                       # 4 forms (e.g. 4 subjects)
            sid = db_module.insert_id(
                """INSERT INTO class_sessions(timetable_id, subject_code, subject_name,
                       teacher_user_id, period_no) VALUES(?,?,?,?,?)""",
                (tt, f'SUB{k}', f'Subject {k}', teacher, k + 1))
            fid = db_module.insert_id(
                """INSERT INTO feedback_forms(title, branch_id, status, session_id)
                   VALUES(?,?, 'open', ?)""", (f'Form {k}', branch_id, sid))
            db_module.execute('INSERT INTO form_sessions(form_id, session_id) VALUES(?,?)',
                              (fid, sid))
            for stu in students:                 # every student is in every form
                db_module.execute(
                    'INSERT INTO session_students(session_id, student_user_id) VALUES(?,?)',
                    (sid, stu))
            form_ids.append(fid)

        # S0 submits 2 forms, S1 submits 1 form, S2 submits nothing.
        for fid, stu in [(form_ids[0], students[0]), (form_ids[1], students[0]),
                         (form_ids[0], students[1])]:
            db_module.execute(
                'INSERT INTO submissions(form_id, student_user_id) VALUES(?,?)', (fid, stu))

        data = dean._dashboard_data({'id': 0}, branches, None, None, None)
        assert data['eligible'] == 3        # 3 students, NOT 12 student-form pairs
        assert data['submitted'] == 2       # S0 and S1 (S0 counted once, not twice)
        assert data['pending'] == 1
        assert data['rows'][0]['eligible'] == 3
        assert data['rows'][0]['submitted'] == 2
        # Dropdown labels are "<emp id> (<department>) <title>", not a bare title.
        labels = [o['title'] for o in data['form_options']]
        assert labels[0] == 'T1 (ZZ) Form 0'
        assert len(set(labels)) == len(labels)


def test_archived_term_data_is_excluded_from_dean_dashboard(app):
    from datetime import date, timedelta

    with app.app_context():
        branch_id = db_module.insert_id(
            "INSERT INTO branches(code, name) VALUES('DARC','Dean Archive Test')")
        academic_year_id = db_module.insert_id(
            "INSERT INTO academic_years(name,is_active) VALUES('2099-2100',0)")
        active_semester_id = db_module.insert_id(
            "INSERT INTO semesters(number,label) VALUES(71,'Active test semester')")
        archived_semester_id = db_module.insert_id(
            "INSERT INTO semesters(number,label) VALUES(72,'Archived test semester')")
        branches = [dict(id=branch_id, code='DARC', name='Dean Archive Test')]
        teacher = _user('teacher', 'DARC_T')
        active_student = _user('student', 'DARC_S1')
        archived_student = _user('student', 'DARC_S2')

        forms = {}
        for sem_id, code, status, student in (
                (active_semester_id, 'DARC_ACTIVE', 'open', active_student),
                (archived_semester_id, 'DARC_ARCHIVED', 'closed', archived_student)):
            timetable_id = db_module.insert_id(
                """INSERT INTO timetables(branch_id,academic_year_id,semester_id,code,name)
                   VALUES(?,?,?,?,?)""",
                (branch_id, academic_year_id, sem_id, code, code))
            session_id = db_module.insert_id(
                """INSERT INTO class_sessions(timetable_id,subject_code,subject_name,
                                              teacher_user_id)
                   VALUES(?,?,?,?)""", (timetable_id, code, code, teacher))
            form_id = db_module.insert_id(
                """INSERT INTO feedback_forms(title,academic_year_id,semester_id,branch_id,
                                              timetable_id,session_id,status,category)
                   VALUES(?,?,?,?,?,?,?,'main')""",
                (code, academic_year_id, sem_id, branch_id, timetable_id, session_id, status))
            db_module.execute('INSERT INTO form_sessions(form_id,session_id) VALUES(?,?)',
                              (form_id, session_id))
            db_module.execute('INSERT INTO session_students(session_id,student_user_id) '
                              'VALUES(?,?)', (session_id, student))
            forms[code] = form_id

        db_module.execute(
            """INSERT INTO semester_lifecycle(academic_year_id,semester_id,branch_id,status)
               VALUES(?,?,?,'archived')""",
            (academic_year_id, archived_semester_id, branch_id))
        db_module.execute(
            """INSERT INTO feedback_requirements
               (academic_year_id,semester_id,branch_id,title,deadline,status)
               VALUES(?,?,?,?,?,'required')""",
            (academic_year_id, archived_semester_id, branch_id, 'Archived requirement',
             (date.today() + timedelta(days=1)).isoformat()))
        db_module.execute(
            'INSERT INTO submissions(form_id,student_user_id) VALUES(?,?)',
            (forms['DARC_ARCHIVED'], archived_student))

        data = dean._dashboard_data({'id': 0}, branches, None, None, None)

    assert data['form_options'] == [{
        'id': forms['DARC_ACTIVE'], 'title': 'DARC_T (DARC) DARC_ACTIVE'}]
    assert data['eligible'] == 1
    assert data['submitted'] == 0
    assert data['pending'] == 1
    assert data['active_forms'] == 1
    assert data['rows'][0]['form_total'] == 1
    assert not data['rows'][0]['configured']


def test_publication_page_lists_departments_without_summary_or_requirements(app):
    """/dean/publication shows the publish cards only: no summary table, no requirements card."""
    from helpers import login
    with app.app_context():
        branch = db_module.query("SELECT id FROM branches WHERE code='ZZ'", one=True)
        dean_id = _user('dean', 'PDEAN')
        hid = _user('hod', 'PHOD')
        db_module.execute('INSERT INTO user_department_scopes(user_id, branch_id) VALUES(?,?)',
                          (hid, branch['id']))
        db_module.execute(
            'INSERT INTO user_department_scopes(user_id, branch_id) VALUES(?,?)',
            (dean_id, branch['id']))
    c = app.test_client()
    r = login(c, '/dean/login', {'emp_code': 'PDEAN', 'password': 'pass12345'})
    assert r.status_code == 302
    html = c.get(f'/dean/publication?hod_id={hid}').get_data(as_text=True)
    # The summary table and the requirements card were removed; the publish cards remain.
    assert 'Department publication summary' not in html
    assert 'Feedback requirements' not in html and 'Requirements not configured' not in html
    assert 'dz-pub-heading' in html and 'ZZ' in html


def test_department_performance_opens_for_the_deans_department(app):
    from helpers import login
    with app.app_context():
        branch = db_module.query("SELECT id FROM branches WHERE code='ZZ'", one=True)
        teacher = db_module.query("SELECT id FROM users WHERE username='T1'", one=True)
    c = app.test_client()
    assert login(c, '/dean/login', {'emp_code': 'PDEAN', 'password': 'pass12345'}).status_code == 302
    with app.app_context():
        hid = db_module.query("SELECT id FROM users WHERE username='PHOD'", one=True)['id']
    pub = c.get(f'/dean/publication?hod_id={hid}').get_data(as_text=True)
    assert f'/dean/performance?branch_id={branch["id"]}' not in pub   # the summary's View button is gone
    perf = c.get(performance_url(branch_id=branch['id']))
    assert perf.status_code == 200
    html = perf.get_data(as_text=True)
    assert 'Faculty Performance' in html and 'ZZ' in html
    assert f'/dean/performance/faculty/{teacher["id"]}' not in html  # choose a band first
    detail = c.get(f'/dean/performance/faculty/{teacher["id"]}')
    assert detail.status_code == 200
    assert 'Eligible Students' in detail.get_data(as_text=True)
    # a department outside the Dean's scope is ignored, not an error
    assert c.get('/dean/performance?branch_id=999999').status_code == 200
