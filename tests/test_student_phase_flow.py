"""One button per phase: the forms of a phase are shown in order and submitted once."""
import os
import re
import tempfile

import pytest

from feedback_system import category_forms, create_app, db, services
from feedback_system.feedback_categories import LAB, MAIN, SECOND
from feedback_system.security import hash_password
from helpers import future_deadline, get_csrf, login_as_test_user


@pytest.fixture()
def app():
    tmp = tempfile.mkdtemp(prefix='ffs-student-phase-')
    return create_app({
        'TESTING': True, 'DATABASE': os.path.join(tmp, 't.db'), 'DATABASE_URL': None,
        'SECRET_KEY': 'k', 'AUTO_IMPORT': True, 'ADMIN_EMAIL': 'a@b.c', 'ADMIN_PASSWORD': 'admin123',
        'DEFAULT_STUDENT_PASSWORD': 'student@123', 'DEFAULT_TEACHER_PASSWORD': 'teacher@123',
        'LOGIN_MAX_ATTEMPTS': 50, 'REQUIRE_ACCOUNT_SETUP': False})


def _seed_class(app, branch_id):
    """One class with a teacher and a student, so the tests need no sample spreadsheet."""
    with app.app_context():
        year = db.insert_id("INSERT INTO academic_years(name, is_active) VALUES('2026-27', 1)")
        sem = db.insert_id("INSERT INTO semesters(number, label) VALUES(1, 'Semester 1')")
        tt = db.insert_id('INSERT INTO timetables(branch_id, semester_id, academic_year_id, code, name) '
                          "VALUES(?,?,?,'TT1','TT1')", (branch_id, sem, year))
        ids = {}
        for role, key in (('teacher', 'T1'), ('student', 'S1')):
            ids[role] = db.insert_id(
                'INSERT INTO users(role, username, emp_code, roll, name, email, password_hash, is_active) '
                'VALUES(?,?,?,?,?,?,?,1)',
                (role, key, key if role == 'teacher' else None, key if role == 'student' else None,
                 key, f'{key}@test.edu', hash_password('x')))
        sid = db.insert_id('INSERT INTO class_sessions(timetable_id, subject_code, subject_name, '
                           "teacher_user_id, period_no) VALUES(?,'CP','Coding',?,1)", (tt, ids['teacher']))
        db.execute('INSERT INTO session_students(session_id, student_user_id) VALUES(?,?)',
                   (sid, ids['student']))
        db.get_db().commit()


@pytest.fixture()
def phase_setup(app):
    """A student with a published Main, Lab and Second Faculty form, all in Phase 1."""
    from test_hod_feedback_second_and_results import _ensure_sfa, _seed_hod
    seed = _seed_hod(app)
    _seed_class(app, seed['branch_id'])
    assignment_id, = _ensure_sfa(app, seed['branch_id'], n=1)
    with app.app_context():
        hod = dict(db.query('SELECT * FROM users WHERE id=?', (seed['hod_id'],), one=True))
        session_id = db.query('SELECT session_id FROM second_faculty_assignments WHERE id=?',
                              (assignment_id,), one=True)['session_id']
        questions = [{'text': 'Q', 'qtype': 'rating', 'is_required': True,
                      'options': [{'label': 'Good', 'value': 5}, {'label': 'Bad', 'value': 1}]}]
        deadline = services.parse_deadline_input(future_deadline(7))
        forms = {}
        for category, scope in ((LAB, session_id), (SECOND, assignment_id), (MAIN, session_id)):
            forms[category] = category_forms.create_form(
                hod, category, scope, 'Phase 1', questions, deadline_at=deadline,
                auth_required=False, phase='phase1')
        category_forms.publish_many(hod, forms.values())
        st = services.eligible_students(session_id)[0]
        db.execute("UPDATE users SET password_hash=?, must_change_password=0, onboarding_complete=1, "
                   "email='t@adityauniversity.in', email_verified=1 WHERE id=?",
                   (hash_password('student@123'), st['id']))
    client = app.test_client()
    login_as_test_user(client, 'student', st['roll'])
    client.get('/student/anonymous-id')      # the anonymous ID is shown once per login
    return {'client': client, 'forms': forms, 'student_id': st['id']}


def _answers(app, forms, skip=()):
    data = {}
    with app.app_context():
        for category, form_id in forms.items():
            if category in skip:
                continue
            question, = services.form_questions(form_id)
            data[f"q_{question['id']}"] = str(question['options'][0]['id'])
    return data


def _saved(app, student_id):
    with app.app_context():
        return {r['form_id'] for r in db.query(
            'SELECT form_id FROM submissions WHERE student_user_id=?', (student_id,))}


def test_dashboard_has_one_phase_button_and_no_single_form_buttons(phase_setup):
    html = phase_setup['client'].get('/student/').get_data(as_text=True)
    waiting = html.split('Waiting for your feedback', 1)[1].split('Your feedback history', 1)[0]
    assert waiting.count('href="/student/phase/phase1"') == 1
    assert 'Give feedback' not in waiting
    for form_id in phase_setup['forms'].values():
        assert f'/student/form/{form_id}"' not in waiting


def test_phase_page_shows_main_then_lab_then_second_in_one_form(phase_setup):
    page = phase_setup['client'].get('/student/phase/phase1')
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert re.findall(r'<h1 class="form-category">([^<]+)</h1>', html) == [
        'Theory Faculty Feedback', 'Lab Feedback', 'Second Faculty Feedback']
    assert html.count('data-phase-panel') == 3 and html.count('<form method="post"') == 1
    assert 'action="/student/phase/phase1/submit"' in html and 'Submit feedback' in html and 'Next feedback form' in html
    assert '#phaseForm [hidden]' in html           # hidden buttons really stay hidden


def test_one_submit_saves_every_form_of_the_phase(app, phase_setup):
    client, forms = phase_setup['client'], phase_setup['forms']
    page = client.get('/student/phase/phase1').get_data(as_text=True)
    data = {'_csrf': get_csrf(page), **_answers(app, forms)}
    response = client.post('/student/phase/phase1/submit', data=data)
    assert response.status_code == 302
    assert _saved(app, phase_setup['student_id']) == set(forms.values())
    # Everything is answered, so the phase is no longer offered.
    assert client.get('/student/phase/phase1').status_code in (302, 401)


def test_a_missing_answer_saves_nothing_and_reopens_that_form(app, phase_setup):
    client, forms = phase_setup['client'], phase_setup['forms']
    page = client.get('/student/phase/phase1').get_data(as_text=True)
    data = {'_csrf': get_csrf(page), **_answers(app, forms, skip=(LAB,))}
    response = client.post('/student/phase/phase1/submit', data=data)
    html = response.get_data(as_text=True)
    assert response.status_code == 200 and 'Lab Feedback' in html and 'Please answer' in html
    assert 'data-start="1"' in html                       # the Lab form is the second one
    assert _saved(app, phase_setup['student_id']) == set()
    # The answers that were given are still in the page.
    assert html.count('checked') >= 2


def test_unknown_phase_goes_back_to_the_dashboard(phase_setup):
    response = phase_setup['client'].get('/student/phase/phase9')
    assert response.status_code == 302 and response.headers['Location'].endswith('/student/')


def test_order_rule_is_main_then_second_then_lab(app, phase_setup):
    forms, student_id = phase_setup['forms'], phase_setup['student_id']
    answers = _answers(app, forms)
    with app.app_context():
        ok, message = services.submit_feedback(student_id, forms[SECOND], answers)
        assert not ok and 'earlier feedback' in message
        ok, message = services.submit_feedback(student_id, forms[MAIN], answers)
        assert ok, message
        ok, message = services.submit_feedback(student_id, forms[LAB], answers)
        assert not ok and 'earlier feedback' in message
        ok, message = services.submit_feedback(student_id, forms[SECOND], answers)
        assert ok, message
        ok, message = services.submit_feedback(student_id, forms[LAB], answers)
        assert ok, message
