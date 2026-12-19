"""Dean filters explain themselves when a department has no active semester (archived)."""
import os
import tempfile

import pytest

from feedback_system import create_app
from feedback_system import db as db_module
from feedback_system.security import hash_password
from helpers import login


@pytest.fixture(scope='module')
def app():
    tmpdir = tempfile.mkdtemp(prefix='ffs-deannosem-')
    yield create_app({
        'TESTING': True, 'DATABASE': os.path.join(tmpdir, 'test.db'),
        'DATABASE_URL': None, 'SECRET_KEY': 'test-secret-dean-nosem',
        'AUTO_IMPORT': False, 'ADMIN_EMAIL': 'admin@college.edu',
        'ADMIN_PASSWORD': 'admin123', 'REQUIRE_ACCOUNT_SETUP': False,
    })


def _user(role, code):
    return db_module.insert_id(
        """INSERT INTO users(role, username, emp_code, name, email, password_hash,
                             is_active, onboarding_complete)
           VALUES(?,?,?,?,?,?,1,1)""",
        (role, code, code, code, f'{code.lower()}@t.edu', hash_password('pass12345')))


@pytest.fixture(scope='module')
def dean_client(app):
    with app.app_context():
        branch = db_module.insert_id("INSERT INTO branches(code, name) VALUES('NOSEM','No Sem Dept')")
        ay = db_module.insert_id("INSERT INTO academic_years(name,is_active) VALUES('2097-2098',1)")
        sem = db_module.insert_id("INSERT INTO semesters(number,label) VALUES(91,'Only sem')")
        teacher = _user('teacher', 'NOSEM_T')
        tt = db_module.insert_id(
            """INSERT INTO timetables(branch_id,academic_year_id,semester_id,code,name)
               VALUES(?,?,?,?,?)""", (branch, ay, sem, 'NS1', 'NS1'))
        sid = db_module.insert_id(
            """INSERT INTO class_sessions(timetable_id,subject_code,subject_name,teacher_user_id)
               VALUES(?,?,?,?)""", (tt, 'NS1', 'NS1', teacher))
        fid = db_module.insert_id(
            """INSERT INTO feedback_forms(title,academic_year_id,semester_id,branch_id,timetable_id,
                   session_id,status,category,phase,snapshot_subject_code,snapshot_subject_name)
               VALUES(?,?,?,?,?,?,'closed','main','phase1',?,?)""",
            ('NS1', ay, sem, branch, tt, sid, 'NS1', 'NS1'))
        db_module.execute('INSERT INTO form_sessions(form_id,session_id) VALUES(?,?)', (fid, sid))
        db_module.execute(
            """INSERT INTO semester_lifecycle(academic_year_id,semester_id,branch_id,status)
               VALUES(?,?,?,'archived')""", (ay, sem, branch))
        dean = _user('dean', 'NOSEM_DEAN')
        db_module.execute('INSERT INTO user_department_scopes(user_id, branch_id) VALUES(?,?)',
                          (dean, branch))
        ids = {'branch': branch}
    c = app.test_client()
    assert login(c, '/dean/login', {'emp_code': 'NOSEM_DEAN', 'password': 'pass12345'}).status_code == 302
    c.ids = ids
    return c


def test_performance_explains_missing_active_semester(dean_client):
    html = dean_client.get(f"/dean/performance?branch_id={dean_client.ids['branch']}").get_data(as_text=True)
    assert 'No active semesters for NOSEM' in html
    assert 'data-semester-notice' in html and 'data-semester-notice hidden' not in html
    assert '>All semesters<' not in html          # nothing to select, so no "All" either
    assert 'novalidate' in html                   # Apply answers with our message, not a silent tooltip


def test_performance_names_missing_fields(dean_client):
    html = dean_client.get('/dean/performance').get_data(as_text=True)
    assert 'data-semester-notice hidden' in html
    assert 'Select an HOD, department, semester' in html


def test_comparison_shows_same_notice(dean_client):
    html = dean_client.get(f"/dean/comparison?branch_id={dean_client.ids['branch']}").get_data(as_text=True)
    assert 'No active semesters for NOSEM' in html


# ---------------------------------------------------------------- HOD pages
@pytest.fixture(scope='module')
def hod_client(app, dean_client):
    with app.app_context():
        hod = _user('hod', 'NOSEM_HOD')
        tt = db_module.query('SELECT id, academic_year_id, semester_id FROM timetables '
                             'WHERE branch_id=?', (dean_client.ids['branch'],), one=True)
        db_module.execute(
            """INSERT INTO hod_allocations(hod_user_id, academic_year_id, branch_id,
                   semester_id, timetable_id) VALUES(?,?,?,?,?)""",
            (hod, tt['academic_year_id'], dean_client.ids['branch'], tt['semester_id'], tt['id']))
        db_module.execute(
            "INSERT INTO dean_hod_phase_releases(branch_id, phase, published_at) "
            "VALUES(?, 'phase1', '2099-01-01')", (dean_client.ids['branch'],))
    c = app.test_client()
    assert login(c, '/hod/login', {'emp_code': 'NOSEM_HOD', 'password': 'pass12345'}).status_code == 302
    return c


@pytest.mark.parametrize('path', ['/hod/performance', '/hod/comparison', '/hod/results',
                                  '/hod/performance/bands'])
def test_hod_pages_explain_missing_active_semester(hod_client, path):
    html = hod_client.get(path).get_data(as_text=True)
    assert 'data-no-active-semester' in html


def test_hod_performance_does_not_offer_archived_semester(hod_client):
    html = hod_client.get('/hod/performance').get_data(as_text=True)
    assert '91' not in html.split('name="semester_id"')[1].split('</select>')[0]
