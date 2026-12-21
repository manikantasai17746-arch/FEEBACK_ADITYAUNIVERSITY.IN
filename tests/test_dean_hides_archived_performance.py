"""Forms of a semester the HOD archived must not appear on Dean performance pages."""
from helpers import performance_url
import os
import tempfile

import pytest

from feedback_system import create_app
from feedback_system import db as db_module
from feedback_system.security import hash_password


@pytest.fixture()
def app():
    tmpdir = tempfile.mkdtemp(prefix='ffs-deanarch-')
    yield create_app({
        'TESTING': True, 'DATABASE': os.path.join(tmpdir, 'test.db'),
        'DATABASE_URL': None, 'SECRET_KEY': 'test-secret-dean-archived',
        'AUTO_IMPORT': False, 'ADMIN_EMAIL': 'admin@college.edu',
        'ADMIN_PASSWORD': 'admin123', 'REQUIRE_ACCOUNT_SETUP': False,
    })


def _user(role, code, name=None):
    return db_module.insert_id(
        """INSERT INTO users(role, username, emp_code, name, email, password_hash,
                             is_active, onboarding_complete)
           VALUES(?,?,?,?,?,?,1,1)""",
        (role, code, code, name or code, f'{code.lower()}@t.edu', hash_password('pass12345')))


def _setup_dean(app):
    from helpers import login
    with app.app_context():
        branch_id = db_module.insert_id("INSERT INTO branches(code, name) VALUES('ARCH','Arch Dept')")
        ay = db_module.insert_id("INSERT INTO academic_years(name,is_active) VALUES('2098-2099',1)")
        sem_live = db_module.insert_id("INSERT INTO semesters(number,label) VALUES(81,'Live sem')")
        sem_old = db_module.insert_id("INSERT INTO semesters(number,label) VALUES(82,'Old sem')")
        teacher = _user('teacher', 'ARCH_T', 'Arch Teacher')
        form_ids = {}
        for sem, code, status in ((sem_live, 'LIVESUB', 'closed'), (sem_old, 'OLDSUB', 'closed')):
            tt = db_module.insert_id(
                """INSERT INTO timetables(branch_id,academic_year_id,semester_id,code,name)
                   VALUES(?,?,?,?,?)""", (branch_id, ay, sem, code, code))
            sid = db_module.insert_id(
                """INSERT INTO class_sessions(timetable_id,subject_code,subject_name,
                                              teacher_user_id) VALUES(?,?,?,?)""",
                (tt, code, code, teacher))
            fid = db_module.insert_id(
                """INSERT INTO feedback_forms(title,academic_year_id,semester_id,branch_id,
                       timetable_id,session_id,status,category,phase,
                       snapshot_subject_code,snapshot_subject_name)
                   VALUES(?,?,?,?,?,?,?,'main','phase1',?,?)""",
                (code, ay, sem, branch_id, tt, sid, status, code, code))
            db_module.execute('INSERT INTO form_sessions(form_id,session_id) VALUES(?,?)',
                              (fid, sid))
            form_ids[code] = fid
        db_module.execute(
            """INSERT INTO semester_lifecycle(academic_year_id,semester_id,branch_id,status)
               VALUES(?,?,?,'archived')""", (ay, sem_old, branch_id))
        dean_id = _user('dean', 'ARCH_DEAN')
        db_module.execute('INSERT INTO user_department_scopes(user_id, branch_id) VALUES(?,?)',
                          (dean_id, branch_id))
    c = app.test_client()
    assert login(c, '/dean/login', {'emp_code': 'ARCH_DEAN', 'password': 'pass12345'}
                 ).status_code == 302
    return c, teacher, form_ids


def test_archived_term_forms_are_hidden_from_dean_performance(app):
    c, teacher, form_ids = _setup_dean(app)
    html = c.get(performance_url()).get_data(as_text=True)
    assert 'LIVESUB' not in html  # no faculty details before selecting a band
    assert 'class="dz-stats"' in html
    assert 'OLDSUB' not in html
    detail = c.get(f'/dean/performance/faculty/{teacher}').get_data(as_text=True)
    assert 'LIVESUB' in detail
    assert 'OLDSUB' not in detail
    stats = c.get(f'/dean/teachers/{teacher}/stats').get_data(as_text=True)
    assert 'LIVESUB' in stats
    assert 'OLDSUB' not in stats
    assert c.get(
        f'/dean/performance/faculty/{teacher}/result?form_id={form_ids["OLDSUB"]}'
    ).status_code == 404
    assert c.get(
        f'/dean/performance/faculty/{teacher}/result?form_id={form_ids["LIVESUB"]}'
    ).status_code == 200
    for url in ('/dean/comparison', '/dean/teacher-reports'):
        page = c.get(url)
        assert page.status_code == 200
        assert 'OLDSUB' not in page.get_data(as_text=True)


def test_archived_only_teacher_requires_complete_employee_id(app, monkeypatch):
    from feedback_system import scoring
    c, teacher, forms = _setup_dean(app)
    with app.app_context():
        db_module.execute("UPDATE feedback_forms SET is_deleted=1 WHERE id=?", (forms['LIVESUB'],))
        db_module.execute("""INSERT INTO semester_lifecycle(academic_year_id,semester_id,branch_id,status)
                             SELECT academic_year_id,semester_id,branch_id,'archived'
                             FROM feedback_forms WHERE id=?""", (forms['LIVESUB'],))
        db_module.execute("UPDATE users SET emp_code='9004' WHERE id=?", (teacher,))
        other = _user('teacher', '90040', 'Other Teacher')
        db_module.execute('''INSERT INTO historical_scores
            (program, emp_code, teacher_name, semester, subject, batch, phase1)
            VALUES('OUTSIDE', '9004', 'Arch Teacher', 3, 'Private Course', '2024-25', 72)''')
    def scores(ids, **kwargs):
        return {i: dict(overall_score=88, valid_responses=20, hidden=False, criteria=[]) for i in ids}
    monkeypatch.setattr(scoring, 'compute_form_scores_bulk', scores)
    stats = f'/dean/teachers/{teacher}/stats'
    for query in ('', '?teacher=900', '?teacher=Arch', '?teacher=90040', '?q=9004'):
        assert 'OLDSUB' not in c.get('/dean/comparison' + query).text
        assert c.get(stats + query).status_code == 404
    query = '?teacher=9004'
    page = c.get('/dean/comparison' + query)
    results = page.text.split('id="subjects"', 1)[1]
    assert 'ARCH (Archived)' in results and 'OLDSUB' in results and 'LIVESUB' not in results
    assert stats + query in page.text
    detail = c.get(stats + query)
    assert detail.status_code == 200 and 'OLDSUB' in detail.text
    assert 'Private Course' not in detail.text
    assert c.get(f'/dean/teachers/{other}/stats' + query).status_code == 404
    for view in ('teacher', 'rounds'):
        detail = c.get(f'/dean/comparison/{view}/{teacher}' + query)
        assert detail.status_code == 200 and 'OLDSUB' in detail.text
    assert c.get(f'/dean/comparison/pdf/teacher?teacher_id={teacher}&teacher=9004').data.startswith(b'%PDF')
    with app.app_context():
        db_module.execute("DELETE FROM user_department_scopes WHERE user_id IN (SELECT id FROM users WHERE role='dean')")
    assert c.get(stats + query).status_code in (403, 404)
    assert 'OLDSUB' not in c.get('/dean/comparison' + query).text
