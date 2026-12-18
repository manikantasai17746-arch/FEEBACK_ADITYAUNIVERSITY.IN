import pytest

from feedback_system import create_app, db
from feedback_system.security import hash_password
from helpers import login


@pytest.fixture()
def app(tmp_path):
    application = create_app({
        'TESTING': True, 'DATABASE': str(tmp_path / 'archive-overview.db'),
        'DATABASE_URL': None, 'SECRET_KEY': 'hod-archive-overview',
        'AUTO_IMPORT': False, 'ADMIN_EMAIL': 'admin@example.test',
        'ADMIN_PASSWORD': 'admin123', 'REQUIRE_ACCOUNT_SETUP': False,
    })
    with application.app_context():
        db.execute("INSERT INTO branches(code,name) VALUES('ARC','Archive Test')")
        branch_id = db.query("SELECT id FROM branches WHERE code='ARC'", one=True)['id']
        db.execute("INSERT INTO academic_years(name,is_active) VALUES('2025-26',1)")
        year_id = db.query("SELECT id FROM academic_years WHERE name='2025-26'",
                           one=True)['id']
        db.execute("INSERT INTO semesters(number,label) VALUES(3,'Semester 3')")
        db.execute("INSERT INTO semesters(number,label) VALUES(4,'Semester 4')")
        sem3 = db.query("SELECT id FROM semesters WHERE number=3", one=True)['id']
        sem4 = db.query("SELECT id FROM semesters WHERE number=4", one=True)['id']
        hod_id = db.insert_id(
            """INSERT INTO users(role,username,emp_code,name,email,password_hash,
                                 is_active,onboarding_complete)
               VALUES('hod','ARCHOD','ARCHOD','Archive HOD','hod@example.test',?,1,1)""",
            (hash_password('hodpass123'),))
        db.execute("INSERT INTO user_department_scopes(user_id,branch_id) VALUES(?,?)",
                   (hod_id, branch_id))

        teachers = {}
        students = []
        for code in ('ACTIVE_TEACHER', 'ARCHIVED_TEACHER'):
            teachers[code] = db.insert_id(
                """INSERT INTO users(role,username,emp_code,name,password_hash,
                                     is_active,onboarding_complete)
                   VALUES('teacher',?,?,?, ?,1,1)""",
                (code, code, code.replace('_', ' '), hash_password('teacherpass')))
        for code in ('ACTIVE_STUDENT', 'ARCHIVED_STUDENT_1', 'ARCHIVED_STUDENT_2'):
            students.append(db.insert_id(
                """INSERT INTO users(role,username,roll,name,password_hash,
                                     is_active,onboarding_complete)
                   VALUES('student',?,?,?, ?,1,1)""",
                (code, code, code, hash_password('studentpass'))))

        sessions = {}
        for sem_id, code, teacher in (
                (sem4, 'ACTIVE_TT', teachers['ACTIVE_TEACHER']),
                (sem3, 'ARCHIVED_TT', teachers['ARCHIVED_TEACHER'])):
            tt_id = db.insert_id(
                """INSERT INTO timetables(branch_id,semester_id,academic_year_id,code,name)
                   VALUES(?,?,?,?,?)""",
                (branch_id, sem_id, year_id, code, code))
            sessions[code] = db.insert_id(
                """INSERT INTO class_sessions(timetable_id,subject_code,subject_name,
                                              teacher_user_id)
                   VALUES(?,?,?,?)""", (tt_id, code, code, teacher))

        form_ids = {}
        for code, status, sem_id in (
                ('ACTIVE_FORM', 'open', sem4), ('ARCHIVED_FORM', 'closed', sem3)):
            form_ids[code] = db.insert_id(
                """INSERT INTO feedback_forms(title,academic_year_id,semester_id,branch_id,
                                              timetable_id,session_id,status,category)
                   VALUES(?,?,?,?,?,?,?,'main')""",
                (code, year_id, sem_id, branch_id,
                 db.query("SELECT id FROM timetables WHERE code=?",
                          (f"{'ACTIVE' if code == 'ACTIVE_FORM' else 'ARCHIVED'}_TT",),
                          one=True)['id'],
                 sessions[f"{'ACTIVE' if code == 'ACTIVE_FORM' else 'ARCHIVED'}_TT"],
                 status))
        for form_code, timetable_code in (
                ('ACTIVE_FORM', 'ACTIVE_TT'), ('ARCHIVED_FORM', 'ARCHIVED_TT')):
            db.execute("INSERT INTO form_sessions(form_id,session_id) VALUES(?,?)",
                       (form_ids[form_code], sessions[timetable_code]))
        for student in students:
            db.execute(
                "INSERT INTO form_eligible_students(form_id,student_user_id) VALUES(?,?)",
                (form_ids['ACTIVE_FORM'], student))
        for student in students[1:]:
            db.execute(
                "INSERT INTO form_eligible_students(form_id,student_user_id) VALUES(?,?)",
                (form_ids['ARCHIVED_FORM'], student))
        db.execute("INSERT INTO submissions(form_id,student_user_id) VALUES(?,?)",
                   (form_ids['ACTIVE_FORM'], students[0]))
        db.execute("INSERT INTO submissions(form_id,student_user_id) VALUES(?,?)",
                   (form_ids['ARCHIVED_FORM'], students[1]))
        db.execute(
            """INSERT INTO semester_lifecycle(academic_year_id,semester_id,branch_id,status)
               VALUES(?,?,?,'archived')""", (year_id, sem3, branch_id))
        db.insert_id(
            """INSERT INTO feedback_forms(title,branch_id,session_id,status,category)
               VALUES('ARCHIVED_LEGACY_SESSION',?,?,'closed','main')""",
            (branch_id, sessions['ARCHIVED_TT']))
        db.insert_id(
            """INSERT INTO feedback_forms(title,session_id,status,category)
               VALUES('ARCHIVED_LEGACY_NO_BRANCH',?,'closed','main')""",
            (sessions['ARCHIVED_TT'],))
        linked_form = db.insert_id(
            """INSERT INTO feedback_forms(title,branch_id,status,category)
               VALUES('ARCHIVED_LEGACY_COVERED',?,'closed','main')""", (branch_id,))
        db.execute("INSERT INTO form_sessions(form_id,session_id) VALUES(?,?)",
                   (linked_form, sessions['ARCHIVED_TT']))
        db.get_db().commit()
    return application, branch_id, hod_id, sem3, sem4


def test_archived_terms_are_separate_from_active_overview(app):
    application, branch_id, _hod_id, _sem3, sem4 = app
    with application.app_context():
        from feedback_system.hod import (_band_filter_options, _category_overview,
                                         _form_name_options,
                                         _semesters_with_data, _timetable_code_options)
        from feedback_system.semester_lifecycle import archived_form_clause

        active = {row['key']: row for row in _category_overview([branch_id])}
        assert active['main']['assignments'] == 1
        assert active['main']['published'] == 1
        assert active['main']['eligible'] == 3
        assert active['main']['submitted'] == 1
        assert active['main']['pending'] == 2
        assert active['main']['draft'] == 0
        archived_titles = {row['title'] for row in db.query(
            f"""SELECT f.title FROM feedback_forms f
                WHERE (f.branch_id=? OR f.branch_id IS NULL)
                  AND {archived_form_clause('f')}""", (branch_id,))}
        assert {'ARCHIVED_FORM', 'ARCHIVED_LEGACY_SESSION',
                'ARCHIVED_LEGACY_NO_BRANCH', 'ARCHIVED_LEGACY_COVERED'} <= archived_titles

        assert [row['id'] for row in _semesters_with_data([branch_id])] == [sem4]
        assert _timetable_code_options([branch_id]) == ['ACTIVE_TT']
        assert _form_name_options([branch_id]) == ['ACTIVE_FORM']
        band_timetables, _subjects = _band_filter_options([branch_id])
        assert {row['code'] for row in band_timetables} == {'ACTIVE_TT'}


def test_hod_import_does_not_show_archived_feedback_summary(app):
    application, _branch_id, _hod_id, _sem3, _sem4 = app
    client = application.test_client()
    assert login(client, '/hod/login', {
        'emp_code': 'ARCHOD', 'password': 'hodpass123'}).status_code == 302
    active = client.get('/hod/').get_data(as_text=True)
    assert 'Overview' in active and 'Active Data' not in active
    assert 'Archived Data</a>' not in active
    assert 'ARCHIVED_FORM' not in active
    assert 'class="num">1</div><div class="lbl">Faculty' in active

    archived = client.get('/hod/import')
    assert archived.status_code == 200
    html = archived.get_data(as_text=True)
    assert 'Archived Data' not in html
    assert 'ARCHIVED TEACHER' not in html
    assert 'Publish to students' not in html
    filtered = client.get('/hod/import?archive_semester_id=1').get_data(as_text=True)
    assert 'Archived Data' not in filtered
    assert client.get('/hod/archive').status_code == 404


def test_hod_form_management_hides_archived_forms_and_counts(app):
    application, _branch_id, _hod_id, _sem3, _sem4 = app
    client = application.test_client()
    assert login(client, '/hod/login', {
        'emp_code': 'ARCHOD', 'password': 'hodpass123'}).status_code == 302

    response = client.get('/hod/forms')
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert 'ACTIVE_FORM' in html
    for archived_title in (
            'ARCHIVED_FORM', 'ARCHIVED_LEGACY_SESSION',
            'ARCHIVED_LEGACY_NO_BRANCH', 'ARCHIVED_LEGACY_COVERED'):
        assert archived_title not in html
    assert '>1</div><div class="lbl">Total Forms' in html
    assert '>0</div><div class="lbl">Closed' in html


def test_archived_teachers_are_hidden_from_active_hod_results_and_score_bands(app, monkeypatch):
    application, branch_id, _hod_id, _sem3, _sem4 = app
    client = application.test_client()
    assert login(client, '/hod/login', {
        'emp_code': 'ARCHOD', 'password': 'hodpass123'}).status_code == 302
    from feedback_system import hod, scoring

    monkeypatch.setattr(hod.hod_release, 'limit_scope',
                        lambda _user: [{'id': branch_id}])
    monkeypatch.setattr(hod.hod_release, 'phase_predicate',
                        lambda _alias, _branch_ids: ('1=1', []))
    results = client.get('/hod/results')
    assert results.status_code == 200
    html = results.get_data(as_text=True)
    assert 'ACTIVE TEACHER' in html
    assert 'ARCHIVED TEACHER' not in html

    with application.app_context():
        archived_id = db.query(
            "SELECT id FROM feedback_forms WHERE title='ARCHIVED_FORM'", one=True)['id']
        active_id = db.query(
            "SELECT id FROM feedback_forms WHERE title='ACTIVE_FORM'", one=True)['id']
        archived_teacher_id = db.query(
            "SELECT id FROM users WHERE username='ARCHIVED_TEACHER'", one=True)['id']
        active_teacher_id = db.query(
            "SELECT id FROM users WHERE username='ACTIVE_TEACHER'", one=True)['id']
        monkeypatch.setattr(scoring, 'faculty_scores_for_branches',
                            lambda *_args, **_kwargs: [
                                {'form_id': active_id, 'teacher_user_id': active_teacher_id,
                                 'overall_score': 82.0},
                                {'form_id': archived_id, 'teacher_user_id': archived_teacher_id,
                                 'overall_score': 61.0},
                            ])
        bands = hod._band_data([branch_id], None, None, None, None)
        visible_ids = {
            row['teacher_user_id']
            for band in bands for row in band['rows']
        }
    assert visible_ids == {active_teacher_id}
    assert client.get(f'/hod/results/{archived_id}/detail').status_code == 404


def test_archived_teachers_are_hidden_from_hod_comparisons_and_teacher_reports(app, monkeypatch):
    application, branch_id, _hod_id, _sem3, _sem4 = app
    with application.app_context():
        from feedback_system import analytics, scoring, teacher_report

        archived_id = db.query(
            "SELECT id FROM feedback_forms WHERE title='ARCHIVED_FORM'", one=True)['id']
        active_id = db.query(
            "SELECT id FROM feedback_forms WHERE title='ACTIVE_FORM'", one=True)['id']
        archived_teacher_id = db.query(
            "SELECT id FROM users WHERE username='ARCHIVED_TEACHER'", one=True)['id']
        active_teacher_id = db.query(
            "SELECT id FROM users WHERE username='ACTIVE_TEACHER'", one=True)['id']
        monkeypatch.setattr(scoring, 'faculty_scores_for_branches',
                            lambda *_args, **_kwargs: [
                                {'form_id': active_id, 'teacher_user_id': active_teacher_id,
                                 'teacher_name': 'ACTIVE TEACHER', 'teacher_emp_code': 'ACTIVE',
                                 'subject_code': 'ACTIVE_TT', 'subject_name': 'ACTIVE_TT',
                                 'status': 'closed', 'overall_score': 82.0, 'title': 'Active',
                                 'valid_responses': 1},
                                {'form_id': archived_id, 'teacher_user_id': archived_teacher_id,
                                 'teacher_name': 'ARCHIVED TEACHER', 'teacher_emp_code': 'ARCHIVED',
                                 'subject_code': 'ARCHIVED_TT', 'subject_name': 'ARCHIVED_TT',
                                 'status': 'closed', 'overall_score': 61.0, 'title': 'Archived',
                                 'valid_responses': 1},
                            ])
        profiles = analytics.build_teacher_profiles(
            [branch_id], exclude_archived=True)
        assert [profile['teacher_user_id'] for profile in profiles] == [active_teacher_id]

        archived_reports = teacher_report.teachers_with_reports([branch_id])
        active_reports = teacher_report.teachers_with_reports(
            [branch_id], exclude_archived=True)
        assert {teacher['id'] for teacher in archived_reports} == {archived_teacher_id}
        assert active_reports == []
        assert teacher_report.report_forms(
            archived_teacher_id, [branch_id], exclude_archived=True) == []


def test_previous_period_filters_overview_and_reports(app):
    application, branch, _, old, live = app
    c = application.test_client()
    login(c, '/hod/login', {'emp_code': 'ARCHOD', 'password': 'hodpass123'})
    with application.app_context():
        year = db.query('SELECT id FROM academic_years WHERE name=?', ('2025-26',), one=True)['id']
    from helpers import get_csrf
    token = get_csrf(c.get('/hod/').get_data(as_text=True))
    data = dict(_csrf=token, period='previous', academic_year_id=year, semester_id=old, branch_id=branch)
    assert c.post('/report-period', data=dict(data, branch_id=999999)).status_code == 400
    assert c.post('/report-period', data=dict(data, semester_id=live)).status_code == 400
    assert c.post('/report-period', data=data).status_code == 302
    html = c.get('/hod/').get_data(as_text=True)
    assert 'Previous Data' in html
    assert 'ARCHIVED_FORM' in html and 'ACTIVE_FORM' not in html
    assert c.get('/hod/teacher-reports').status_code == 403
    with application.app_context():
        db.execute('INSERT INTO dean_hod_releases(branch_id,published_at,legacy_migrated) '
                   'VALUES(?,CURRENT_TIMESTAMP,0)', (branch,))
        db.get_db().commit()
    reports = c.get('/hod/teacher-reports').get_data(as_text=True)
    assert 'summary-excel' not in reports and '📊 Summary' not in reports
    assert 'ARCHIVED TEACHER' in reports and 'ACTIVE TEACHER' not in reports
    download = c.get('/hod/teacher-reports/all.xlsx')
    assert download.status_code == 200 and download.data.startswith(b'PK')
    assert c.post('/report-period', data={'period': 'current', '_csrf': token}).status_code == 302
    html = c.get('/hod/').get_data(as_text=True)
    assert 'ACTIVE_FORM' in html and 'ARCHIVED_FORM' not in html
