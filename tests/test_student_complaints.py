"""Exercise report gating, enrollment, and staff access through the real routes."""
import re
import time
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pyotp
import pytest
from cryptography.fernet import Fernet

from feedback_system import authenticator, mailer, category_forms, create_app, db, services
from feedback_system.security import hash_password
from helpers import get_csrf, login


@pytest.fixture()
def complaint_app(tmp_path):
    app = create_app({
        'TESTING': True, 'DATABASE': str(tmp_path / 'complaints.sqlite'),
        'DATABASE_URL': None, 'SECRET_KEY': 'complaint-test',
        'TOTP_ENCRYPTION_KEY': Fernet.generate_key().decode(),
        'AUTO_IMPORT': False, 'REQUIRE_ACCOUNT_SETUP': False,
    })
    with app.app_context():
        conn = db.get_db()
        conn.execute("INSERT INTO academic_years(id, name, is_active) VALUES(1, '2026-27', 1)")
        conn.executemany('INSERT INTO branches(id, code, name) VALUES(?, ?, ?)',
                         [(1, 'CSE', 'Computer Science'), (2, 'ECE', 'Electronics')])
        conn.executemany('INSERT INTO semesters(id, number, label) VALUES(?, ?, ?)',
                         [(1, 3, 'Semester 3'), (2, 5, 'Semester 5')])
        password = hash_password('Test-account-password')
        conn.executemany("""
            INSERT INTO users(id, role, username, name, roll, emp_code, password_hash,
                              onboarding_complete, first_login_complete)
            VALUES (?, ?, ?, ?, ?, ?, ?, 1, 1)
        """, [
            (10, 'student', 'STUDENT-A', 'Student A', 'STUDENT-A', None, password),
            (11, 'student', 'STUDENT-B', 'Student B', 'STUDENT-B', None, password),
            (12, 'student', 'STUDENT-C', 'Student C', 'STUDENT-C', None, password),
            (20, 'teacher', 'TEACHER-A', 'Teacher A', None, 'TEACHER-A', password),
            (30, 'hod', 'HOD-A', 'Allocated HOD', None, 'HOD-A', password),
            (31, 'hod', 'HOD-B', 'Department HOD', None, 'HOD-B', password),
            (32, 'hod', 'HOD-C', 'Scoped HOD', None, 'HOD-C', password),
            (40, 'dean', 'DEAN-A', 'Dean A', None, 'DEAN-A', password),
            (50, 'admin', 'ADMIN-A', 'Admin A', None, None, password),
        ])
        conn.executemany("""
            INSERT INTO timetables(id, branch_id, semester_id, academic_year_id, code, name)
            VALUES (?, ?, ?, 1, ?, ?)
        """, [(1, 1, 1, 'CSE-A', 'CSE A'), (2, 1, 2, 'CSE-B', 'CSE B'), (3, 2, 2, 'ECE-A', 'ECE A')])
        conn.executemany("""
            INSERT INTO enrollments(student_user_id, timetable_id, semester_id, academic_year_id)
            VALUES (?, ?, ?, 1)
        """, [(10, 1, 1), (11, 2, 2), (12, 3, 2)])
        conn.executemany("""
            INSERT INTO class_sessions(id, timetable_id, subject_code, subject_name, teacher_user_id)
            VALUES (?, ?, ?, 'Test subject', 20)
        """, [(1, 1, 'SUBJECT-A'), (2, 2, 'SUBJECT-B'), (3, 3, 'SUBJECT-C'), (4, 1, 'SUBJECT-D')])
        conn.executemany('INSERT INTO session_students(session_id, student_user_id) VALUES (?, ?)',
                         [(1, 10), (2, 11), (3, 12), (4, 10)])
        conn.execute("""
            INSERT INTO hod_allocations(hod_user_id, academic_year_id, branch_id, semester_id, timetable_id)
            VALUES (30, 1, 1, 1, 1)
        """)
        conn.executemany('INSERT INTO user_department_scopes(user_id, branch_id, is_primary) VALUES (?, ?, 1)',
                         [(31, 2), (32, 1)])
        conn.execute('INSERT INTO dean_hod_assignments(dean_user_id, hod_user_id) VALUES (40, 30)')
        conn.commit()
        app.config['TEST_STUDENT_SEEDS'] = {}
        past = time.time() - 120
        for uid in (10, 11, 12):
            seed = authenticator.begin_enrollment(uid)
            assert authenticator.confirm_enrollment(uid, pyotp.TOTP(seed).at(past), now=past)
            app.config['TEST_STUDENT_SEEDS'][uid] = seed
    return app


def _portal(app, role, username):
    client = app.test_client()
    if role == 'student':
        with app.app_context():
            uid = db.query('SELECT id FROM users WHERE username=?', (username,), one=True)['id']
        with client.session_transaction() as session:
            # As after a real login that has shown the anonymous ID (the gate before a form).
            session.update(uid=uid, role=role, feedback_id_ok=True)
        return client
    response = login(client, f'/{role}/login', {'emp_code': username, 'password': 'Test-account-password'})
    assert response.status_code == 302
    return client


def _publish(app, session_id, phase='phase1'):
    with app.app_context():
        admin = db.query("SELECT * FROM users WHERE role='admin'", one=True)
        deadline = (datetime.now(timezone.utc) + timedelta(days=2)).replace(tzinfo=None).isoformat(timespec='seconds')
        form_id = category_forms.create_form(
            admin, 'main', session_id, 'Test feedback',
            [{'text': 'Question', 'qtype': 'rating', 'is_required': True,
              'options': [{'label': 'Good', 'value': 5}, {'label': 'Poor', 'value': 1}]}],
            deadline_at=deadline, auth_required=False, phase=phase,
        )
        category_forms.publish(admin, form_id)
    return form_id


def _complete(app, client, form_id):
    path = f'/student/form/{form_id}'
    page = client.get(path)
    assert page.status_code == 200
    questions = page.get_data(as_text=True)
    with app.app_context():
        question, = services.form_questions(form_id)
    response = client.post(path + '/submit', data={
        '_csrf': get_csrf(questions), f"q_{question['id']}": question['options'][0]['id'],
    })
    assert response.status_code == 302
    return response


def _blind_post(client, description='x'):
    """A hand-made complaint POST (valid CSRF, no form shown), as a crafted request would send."""
    token = get_csrf(client.get('/student/').get_data(as_text=True))
    return client.post('/student/complaints', data={
        '_csrf': token, 'category': 'lighting', 'description': description, 'submission_key': uuid4().hex})


def _ready(app, username, session_id, phase='phase1'):
    """A signed-in student who has just finished every open form of the given phase."""
    student = _portal(app, 'student', username)
    _complete(app, student, _publish(app, session_id, phase))
    return student


def _report_payload(client, description):
    html = client.get('/student/completed/complaint').get_data(as_text=True)
    assert 'Report a College Issue' in html
    with client.session_transaction() as state:
        seed = client.application.config['TEST_STUDENT_SEEDS'][state['uid']]
    return {
        '_csrf': get_csrf(html), 'code': pyotp.TOTP(seed).now(), 'category': 'lighting', 'description': description,
        'submission_key': re.search(r'name="submission_key" value="([^"]+)"', html)[1],
    }


def test_complaint_only_after_finishing_a_phase_and_once_per_phase(complaint_app):
    app = complaint_app
    student = _portal(app, 'student', 'STUDENT-A')
    # Never on the dashboard, with or without feedback forms.
    assert b'Report a College Issue' not in student.get('/student/').data
    first, last = _publish(app, 1), _publish(app, 4)
    assert b'Report a College Issue' not in student.get('/student/').data
    # Not allowed before any phase is complete (direct POST is refused server-side).
    assert _blind_post(student, 'x').status_code == 302
    _complete(app, student, first)
    # One form is still pending, so the phase is not finished and no form is offered.
    assert student.get('/student/completed/complaint').status_code == 302
    assert b'Report a College Issue' not in student.get('/student/').data
    response = _complete(app, student, last)
    page = student.get(response.location)
    assert b'Report a College Issue' in page.data and b'issue-code' not in page.data
    # Only "Skip for now" is offered (no "and log out"), and the top bar is just Logout.
    assert b'Phase 1' in page.data and b'Skip for now' in page.data
    assert b'Skip for now and log out' not in page.data
    assert b'>My Feedback<' not in page.data and b'>Notifications<' not in page.data
    assert b'>Security<' not in page.data and b'>Logout<' in page.data
    assert b'STUDENT-A' not in page.data
    with app.app_context():
        assert db.query('SELECT id FROM student_complaints') == []
    payload = _report_payload(student, '  Lights flicker.  ')
    payload.pop('code')
    payload['submission_key'] = re.search(rb'name="submission_key" value="([^"]+)"', page.data)[1].decode()
    invalid = student.post('/student/complaints', data={**payload, 'category': 'invalid'})
    assert invalid.status_code == 422 and b'Lights flicker.' in invalid.data
    payload.update(branch_id=2, semester_id=2, status='resolved', student_user_id=12)
    sent = student.post('/student/complaints', data=payload)
    # After the complaint the next page is the progress page, then the anonymous-ID logout ...
    assert sent.status_code == 302 and sent.location.endswith('/student/progress')
    progress = student.get(sent.location)
    assert b'Your progress' in progress.data and b'log out of anonymous ID' in progress.data
    page2 = student.get('/student/anonymous/logout-id')
    assert b'Log out of anonymous ID' in page2.data
    # ... and logging out of the anonymous ID opens the dashboard (still logged in).
    out = student.post('/student/anonymous/logout', data={'_csrf': get_csrf(page2.get_data(as_text=True))})
    assert out.status_code == 302 and out.location.endswith('/student/')
    assert student.get(out.location).status_code == 200
    with student.session_transaction() as state:
        assert 'feedback_id_ok' not in state and 'feedback_code_ok' not in state
    student = _portal(app, 'student', 'STUDENT-A')
    with app.app_context():
        complaint, = db.query('SELECT * FROM student_complaints')
        assert (complaint['student_user_id'], complaint['branch_id'], complaint['semester_id']) == (10, 1, 1)
        assert complaint['status'] == 'pending' and complaint['description'] == 'Lights flicker.'
        assert complaint['phase'] == 'phase1'
    # Phase 1's single complaint is used: no second form, and a second POST is refused.
    assert student.get('/student/completed/complaint').status_code == 302
    again = _blind_post(student, 'again')
    assert again.status_code == 302
    with app.app_context():
        assert len(db.query('SELECT id FROM student_complaints')) == 1


def test_phase_two_allows_one_more_complaint(complaint_app):
    app = complaint_app
    student = _ready(app, 'STUDENT-A', 1, 'phase1')
    assert student.post('/student/complaints', data=_report_payload(student, 'Phase one')).status_code == 302
    student = _portal(app, 'student', 'STUDENT-A')       # the complaint step logged them out
    with app.app_context():
        db.execute("UPDATE feedback_forms SET status='closed' WHERE phase='phase1'")
    # A new open Phase 2 form: the student has unfinished feedback, so nothing can be sent yet.
    phase2 = _publish(app, 4, 'phase2')
    assert _blind_post(student, 'early').status_code == 302
    with app.app_context():
        assert len(db.query('SELECT id FROM student_complaints')) == 1
    _complete(app, student, phase2)
    second = student.post('/student/complaints', data=_report_payload(student, 'Phase two'))
    assert second.status_code == 302
    student = _portal(app, 'student', 'STUDENT-A')
    third = _blind_post(student, 'again')
    assert third.status_code == 302
    with app.app_context():
        rows = db.query('SELECT description, phase FROM student_complaints ORDER BY id')
        assert [(r['description'], r['phase']) for r in rows] == [('Phase one', 'phase1'),
                                                                   ('Phase two', 'phase2')]
        # The database itself refuses a second complaint for the same student, semester and phase.
        db.execute("""INSERT INTO student_complaints(student_user_id, branch_id, semester_id,
            timetable_id, academic_year_id, submission_key, category, description, phase)
            VALUES (10, 1, 1, 1, 1, 'dup', 'fans', 'dup', 'phase2') ON CONFLICT DO NOTHING""")
        assert len(db.query('SELECT id FROM student_complaints')) == 2


def test_finishing_without_a_complaint_to_offer_opens_the_anonymous_id_logout(complaint_app):
    app = complaint_app
    student = _portal(app, 'student', 'STUDENT-A')
    # A form with no phase never unlocks a complaint: finishing goes to progress, then the logout.
    response = _complete(app, student, _publish(app, 1, phase=None))
    assert response.location.endswith('/student/progress')
    assert b'log out of anonymous ID' in student.get(response.location).data
    page = student.get('/student/anonymous/logout-id')
    assert b'Log out of anonymous ID' in page.data
    out = student.post('/student/anonymous/logout', data={'_csrf': get_csrf(page.get_data(as_text=True))})
    assert out.location.endswith('/student/') and student.get('/student/').status_code == 200


def test_skip_on_the_complaint_step_opens_progress_then_the_anonymous_id_logout_then_the_dashboard(complaint_app):
    app = complaint_app
    student = _ready(app, 'STUDENT-A', 1)
    page = student.get('/student/completed/complaint')
    assert b'Skip for now' in page.data and b'Skip for now and log out' not in page.data
    token = get_csrf(page.get_data(as_text=True))
    # Skipping saves nothing and shows the progress page, then the logout page (no logout yet).
    skipped = student.post('/student/progress', data={'_csrf': token})
    assert skipped.status_code == 200 and b'Your progress' in skipped.data
    assert b'log out of anonymous ID' in skipped.data
    with app.app_context():
        assert db.query('SELECT id FROM student_complaints') == []
    logout_page = student.get('/student/anonymous/logout-id')
    assert b'Log out of anonymous ID' in logout_page.data
    out = student.post('/student/anonymous/logout', data={'_csrf': get_csrf(logout_page.get_data(as_text=True))})
    assert out.status_code == 302 and out.location.endswith('/student/')
    assert student.get('/student/').status_code == 200


def test_finish_and_anonymous_logout_keep_the_student_in_while_feedback_is_pending(complaint_app):
    app = complaint_app
    student = _portal(app, 'student', 'STUDENT-A')
    first, last = _publish(app, 1), _publish(app, 4)
    token = get_csrf(student.get('/student/').get_data(as_text=True))
    for path in ('/student/finish', '/student/anonymous/logout'):
        response = student.post(path, data={'_csrf': token})
        assert response.status_code == 302 and '/student' in response.location
    assert student.get('/student/').status_code == 200
    # Logging out of the anonymous ID means the next form shows a fresh anonymous ID first.
    assert student.get(f'/student/form/{first}').status_code == 302
    assert student.get('/student/anonymous-id').status_code == 200
    _complete(app, student, first)
    done = _complete(app, student, last)
    # Everything is finished: leaving anonymous mode opens the dashboard, still logged in.
    token = get_csrf(student.get(done.location).get_data(as_text=True))
    out = student.post('/student/anonymous/logout', data={'_csrf': token})
    assert out.status_code == 302 and out.location.endswith('/student/')
    assert student.get('/student/').status_code == 200


def test_dashboard_email_code(complaint_app, monkeypatch):
    app = complaint_app
    mailbox = []
    monkeypatch.setattr(mailer, 'send_email', lambda address, subject, text, html:
                        mailbox.append((address, text)) or True)
    with app.app_context():
        db.execute("UPDATE users SET roll='STUDENTA', email='studenta@adityauniversity.in', email_verified=1 WHERE id=10")
    student = _ready(app, 'STUDENT-A', 1)
    payload = _report_payload(student, 'Lights flicker.')
    payload.pop('code')
    # A key that is not the just-finished one asks for a verification code.
    payload['submission_key'] = uuid4().hex
    path = '/student/complaints'
    assert student.post(path, data=dict(payload, action='send_email')).status_code == 200
    assert mailbox[0][0] == 'studenta@adityauniversity.in'
    code = re.search(r'\b[0-9]{6}\b', mailbox[0][1])[0]
    proof = dict(payload, action='verify_email', code=code)
    assert student.post(path, data=dict(proof, submission_key=uuid4().hex)).status_code == 422
    assert student.post(path, data=proof).status_code == 302
    with app.app_context():
        assert len(db.query('SELECT id FROM student_complaints')) == 1


@pytest.mark.parametrize(('category', 'label'), [
    ('hostel', 'Hostel'), ('bus', 'Bus transport'), ('ragging', 'Ragging (general)'),
    ('ragging_bus', 'Ragging on the bus'), ('ragging_campus', 'Ragging on campus'),
])
def test_student_category_reaches_dean_and_export(complaint_app, category, label):
    from io import BytesIO
    from openpyxl import load_workbook

    student = _ready(complaint_app, 'STUDENT-A', 1)
    assert f'value="{category}">{label}</option>' in student.get('/student/completed/complaint').get_data(as_text=True)
    payload = _report_payload(student, 'Synthetic report')
    payload['category'] = category
    expected = 'Synthetic report'
    if category in ('bus', 'ragging_bus', 'ragging_campus'):
        campus = category == 'ragging_campus'
        if campus:
            assert student.post('/student/complaints', data=payload).status_code == 422
        payload['location'] = 'North Campus' if campus else '12A'
        label_text = 'Campus name' if campus else 'Bus number'
        expected = f"{label_text}: {payload['location']}\n{expected}"
    response = student.post('/student/complaints', data=payload)
    assert response.status_code == 302
    dean = _portal(complaint_app, 'dean', 'DEAN-A')
    path = '/dean/student-complaints'
    assert label in dean.get(path).get_data(as_text=True)
    workbook = load_workbook(BytesIO(dean.get(path + '/export.xlsx?cols=serial,description').data))
    # The category is a heading row above its suggestions, not a column.
    assert workbook.active['A5'].value == label
    assert workbook.active['B6'].value == expected


@pytest.mark.parametrize('category', ['bus', 'ragging_bus'])
def test_bus_number_is_optional(complaint_app, category):
    student = _ready(complaint_app, 'STUDENT-A', 1)
    assert b'Bus number (optional)' in student.get('/student/completed/complaint').data
    payload = _report_payload(student, 'Bus report')
    payload.update(category=category, location='  ')
    assert student.post('/student/complaints', data=payload).status_code == 302
    with complaint_app.app_context():
        row = db.query('SELECT description FROM student_complaints', one=True)
        assert row['description'] == 'Bus report'


def test_staff_filters_and_status_updates(complaint_app):
    app = complaint_app
    reports = [('STUDENT-A', 'Fan in Room A', 1), ('STUDENT-B', '<b>Room B</b>', 2),
               ('STUDENT-C', 'Broken projector', 3)]
    for username, description, session_id in reports:
        student = _portal(app, 'student', username)
        _complete(app, student, _publish(app, session_id))
        assert student.post('/student/complaints', data=_report_payload(student, description)).status_code == 302
    hod = _portal(app, 'hod', 'HOD-A')
    dean = _portal(app, 'dean', 'DEAN-A')
    hod_url = '/hod/student-complaints'
    dean_url = '/dean/student-complaints'
    assert b'Student Complaints' not in hod.get('/hod/').data
    assert b'href="/dean/student-complaints"' in dean.get('/dean/').data
    assert hod.get(hod_url).status_code == 404
    page = dean.get(dean_url).get_data(as_text=True)
    # DEAN-A oversees Computer Science only (through HOD-A): Electronics complaints stay hidden.
    assert all(value in page for value in ('Fan in Room A', 'Allocated HOD', 'Computer Science'))
    assert 'Broken projector' not in page and 'Electronics' not in page
    assert 'Student A' not in page and '<b>Room B</b>' not in page
    filtered = dean.get(dean_url, query_string={'department': 2, 'semester': 2}).data
    assert b'Broken projector' not in filtered and b'Fan in Room A' not in filtered
    assert b'No complaints match' in filtered
    assert b'No complaints match' in dean.get(dean_url, query_string={'department': 2, 'semester': 1}).data
    with app.app_context():
        ids = {row['student_user_id']: row['id'] for row in db.query('SELECT id, student_user_id FROM student_complaints')}
    dean_token = get_csrf(page)
    change = {'_csrf': dean_token, 'prior_status': 'pending', 'status': 'in_progress'}
    hod_token = get_csrf(hod.get('/hod/').get_data(as_text=True))
    assert hod.post(f'{hod_url}/{ids[10]}/status', data={**change, '_csrf': hod_token}).status_code == 404
    assert dean.post(f'{dean_url}/{ids[10]}/status', data=change).status_code == 404
    admin = app.test_client()
    with admin.session_transaction() as session:
        session.update(uid=50, role='admin')
    admin_url = '/admin/student-complaints'
    admin_token = get_csrf(admin.get('/admin/').text)     # the list page has no forms to post
    change['_csrf'] = admin_token
    assert hod.post(f'{admin_url}/{ids[10]}/status', data={**change, '_csrf': hod_token}).status_code == 403
    assert admin.post(f'{admin_url}/{ids[10]}/status', data={'status': 'in_progress'}).status_code == 400
    assert admin.post(f'{admin_url}/{ids[10]}/status', data={**change, 'status': 'bad'}).status_code == 400
    assert admin.post(f'{admin_url}/{ids[10]}/status', data=change).status_code == 302
    with app.app_context():
        assert db.query('SELECT status FROM student_complaints WHERE id=?', (ids[10],), one=True)['status'] == 'in_progress'
    resolved = {'_csrf': admin_token, 'prior_status': 'in_progress', 'status': 'resolved'}
    assert admin.post(f'{admin_url}/{ids[10]}/status', data=resolved).status_code == 302
    stale = admin.post(f'{admin_url}/{ids[10]}/status', data=change, follow_redirects=True)
    assert b'This complaint changed' in stale.data
    archived_page = admin.get(admin_url, query_string={'view': 'archived'}).data
    assert b'Fan in Room A' in archived_page and b'value="resolved" selected' not in archived_page
    assert _portal(app, 'student', 'STUDENT-A').get(dean_url).status_code == 403
    assert hod.get(dean_url).status_code == 403
    assert dean.post('/student/complaints', data={'_csrf': dean_token}).status_code == 403


def test_complaint_status_updates_are_silent(complaint_app):
    app = complaint_app
    with app.app_context():
        complaint_id = db.execute_returning_id("""
            INSERT INTO student_complaints
                (student_user_id, branch_id, semester_id, timetable_id, submission_key, category, description)
            VALUES (10, 1, 1, 1, ?, 'lighting', 'Private complaint details')
        """, (uuid4().hex,))

    def signed_in(user_id):
        client = app.test_client()
        with client.session_transaction() as session:
            session['uid'] = user_id
        return client

    reporter, other = signed_in(10), signed_in(11)
    inbox = '/student/notifications'
    title = f'Complaint #{complaint_id}'
    for previous, status, expected in (
        ('pending', 'in_progress', 302),
        ('pending', 'in_progress', 302),  # repeated save
        ('pending', 'resolved', 302),    # stale page
        ('in_progress', 'resolved', 302),
    ):
        staff = signed_in(50)
        path = '/admin/student-complaints'
        csrf = get_csrf(staff.get(path).get_data(as_text=True))
        response = staff.post(f'{path}/{complaint_id}/status', data={
            '_csrf': csrf, 'prior_status': previous, 'status': status, 'student_user_id': 11,
        })
        assert response.status_code == expected
    html = reporter.get(inbox).get_data(as_text=True)
    assert title not in html
    assert title not in other.get(inbox).get_data(as_text=True)
    with app.app_context():
        assert db.query('SELECT status FROM student_complaints WHERE id=?',
                        (complaint_id,), one=True)['status'] == 'resolved'
        assert not db.query('SELECT id FROM notifications')


def test_staff_can_download_complaints_as_excel(complaint_app):
    from io import BytesIO
    from openpyxl import load_workbook

    app = complaint_app
    reports = [('STUDENT-A', '=HYPERLINK("http://x","Fan in Room A")', 1),
               ('STUDENT-B', 'Room B', 2), ('STUDENT-C', 'Broken projector', 3)]
    for username, description, session_id in reports:
        student = _portal(app, 'student', username)
        _complete(app, student, _publish(app, session_id))
        assert student.post('/student/complaints', data=_report_payload(student, description)).status_code == 302
    hod = _portal(app, 'hod', 'HOD-A')
    dean = _portal(app, 'dean', 'DEAN-A')

    def workbook(response):
        assert response.status_code == 200
        assert response.mimetype == 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        assert 'attachment' in response.headers['Content-Disposition']
        return load_workbook(BytesIO(response.data))

    path = '/dean/student-complaints/export.xlsx'
    assert 'id="complaint-customize"' in dean.get('/dean/student-complaints').text
    plain = workbook(dean.get(path)).active
    assert 'CSE A' not in plain['A3'].value
    assert plain['A6'].value == 'CSE A'
    assert plain['A7'].value == 1 and plain['B7'].data_type == 's'
    assert [c.value for c in plain[4]] == ['S.No', 'Description']

    wb = workbook(dean.get(path, query_string={'cols': 'serial,description,hod,date,status'}))
    assert wb.sheetnames == ['Computer Science']
    first = wb['Computer Science']
    assert first['A2'].value == 'Suggestions to Management'
    assert first['A3'].value.startswith('COMPUTER SCIENCE')
    assert first['A3'].fill.fgColor.rgb.endswith('FFFF00')
    assert first.page_setup.orientation == 'portrait'
    assert first.page_setup.paperSize == int(first.PAPERSIZE_A4)
    assert 'A2:E2' in first.merged_cells and 'A3:E3' in first.merged_cells
    assert [c.value for c in first[4]] == ['S.No', 'Description', 'Assigned HOD', 'Date', 'Status']
    assert first['A5'].value and first['B5'].value is None          # category heading row
    assert first['B6'].value.startswith("'=HYPERLINK") and first['B6'].data_type == 's'
    assert first['B6'].alignment.wrap_text and first['E6'].value == 'Pending'
    assert 'Student A' not in str(list(first.values))
    # Electronics is outside this Dean's school: nothing from it, not even its name.
    wb = workbook(dean.get(path, query_string={'department': 2, 'semester': 2}))
    text = str(list(wb.active.values))
    assert 'Broken projector' not in text and 'ELECTRONICS' not in text.upper()
    assert 'No complaints match these filters.' in text
    empty = workbook(dean.get(path, query_string={'department': 2, 'semester': 1})).active
    assert 'ELECTRONICS' not in str(list(empty.values)).upper()
    assert 'No complaints match these filters.' in str(list(empty.values))
    assert not empty.print_title_rows

    chosen = workbook(dean.get(path, query_string={
        'department': 1, 'semester': 2, 'cols': 'status,description,unknown,status'})).active
    assert [c.value for c in chosen[4]] == ['Status', 'Description']
    assert chosen['B6'].value is not None
    assert chosen['B6'].alignment.horizontal == 'left'

    single = workbook(dean.get(path, query_string={'cols': 'status'})).active
    assert single['A4'].value == 'Status'
    assert single.max_column == 1 and not single.merged_cells.ranges
    assert b'complaints_excel_picker.js' in dean.get('/dean/student-complaints').data
    assert b'/dean/student-complaints/export.xlsx' in dean.get('/dean/student-complaints').data
    assert hod.get('/hod/student-complaints/export.xlsx').status_code == 404
    assert hod.get(path).status_code == 403
    assert _portal(app, 'student', 'STUDENT-A').get(path).status_code == 403
    with app.app_context():
        assert len(db.query("SELECT 1 FROM audit_log WHERE action='complaint.export'")) == 6


def test_export_category_filter_and_sheet_per_category(complaint_app):
    from io import BytesIO
    from openpyxl import load_workbook

    app = complaint_app
    for username, category, text in [('STUDENT-A', 'fans', 'Fan A'), ('STUDENT-B', 'lighting', 'Light B'),
                                     ('STUDENT-C', 'fans', 'Fan C')]:
        student = _ready(app, username, {'STUDENT-A': 1, 'STUDENT-B': 2, 'STUDENT-C': 3}[username])
        payload = _report_payload(student, text)
        payload['category'] = category
        assert student.post('/student/complaints', data=payload).status_code == 302
    with app.app_context():        # a 4th report (a code can't be reused by the same student in 30s)
        db.execute("""INSERT INTO student_complaints(student_user_id, branch_id, semester_id,
                       timetable_id, academic_year_id, submission_key, category, description)
                       VALUES (11, 1, 2, 2, 1, 'k-hostel', 'hostel', 'Hostel B')""")
    dean = _portal(app, 'dean', 'DEAN-A')
    path = '/dean/student-complaints'

    page = dean.get(path).get_data(as_text=True)
    assert 'Which categories do you want?' in page
    assert 'id="complaint-cat-ms"' in page and 'Separate sheet for each category' in page
    assert 'Fans (1)' in page and 'Hostel (1)' in page
    assert '"category_key": "fans"' in page.replace('&#34;', '"') or '"category_key":"fans"' in page

    def book(**query):
        response = dean.get(path + '/export.xlsx', query_string=query)
        assert response.status_code == 200
        return load_workbook(BytesIO(response.data))

    def text(ws):
        return str(list(ws.values))

    # One sheet per category, in the form's category order; semester/department bands inside.
    wb = book(split='category')
    assert wb.sheetnames == ['Fans', 'Hostel', 'Lighting']
    fans = wb['Fans']
    assert fans['A2'].value == 'Suggestions to Management \u00b7 Fans'
    assert fans['A3'].value.endswith('III SEMESTER') and fans['B5'].value == 'Fan A'
    assert 'Fan C' not in text(fans) and 'ELECTRONICS' not in text(fans).upper()
    assert 'Light B' not in text(fans) and 'Hostel B' not in text(wb['Lighting'])

    # Category filter limits the sheets; unknown keys are ignored.
    wb = book(split='category', categories='hostel,bogus')
    assert wb.sheetnames == ['Hostel'] and 'Hostel B' in text(wb.active)
    assert book(split='category', categories='fans,hostel').sheetnames == ['Fans', 'Hostel']

    # Filter without splitting keeps the per-branch layout.
    wb = book(categories='lighting,hostel')
    assert wb.sheetnames == ['Computer Science'] and 'Fan' not in text(wb.active)
    assert 'Light B' in text(wb.active) and 'Hostel B' in text(wb.active)

    # Nothing selected -> a clear empty sheet, never an error or someone else's rows.
    for query in ({'categories': ''}, {'categories': 'bogus', 'split': 'category'}):
        ws = book(**query).active
        assert 'No complaints match these filters.' in text(ws) and 'Fan' not in text(ws)

    # Default (no parameters) is unchanged: per-branch sheets with every category.
    assert book().sheetnames == ['Computer Science']


def test_form_button_says_next_until_the_last_form(complaint_app):
    """With another open form waiting the button reads 'Next feedback form'; on the last it
    reads 'Submit feedback'."""
    student = _portal(complaint_app, 'student', 'STUDENT-A')   # enrolled in sessions 1 and 4
    first = _publish(complaint_app, 1)
    second = _publish(complaint_app, 4)
    page = student.get(f'/student/form/{first}').get_data(as_text=True)
    assert 'Next feedback form' in page and 'Submit feedback' not in page
    _complete(complaint_app, student, first)
    page = student.get(f'/student/form/{second}').get_data(as_text=True)
    assert 'Submit feedback' in page and 'Next feedback form' not in page


def test_submitted_page_is_the_complaint_form_and_logout_id_is_the_next_page(complaint_app):
    """Page 1 is only the 'Report a College Issue' form; the 'Log out of anonymous ID' card is
    on a separate page 2."""
    student = _ready(complaint_app, 'STUDENT-A', 1)
    with student.session_transaction() as session:
        session['feedback_code_ok'] = True          # inside an anonymous ID session
    page1 = student.get('/student/anonymous/submitted').get_data(as_text=True)
    assert 'Report a College Issue' in page1
    assert '3 Report college issue' in page1      # the stepper shows it between 2 and 4
    assert 'Log out of anonymous ID' not in page1
    assert '/student/progress' in page1        # Skip leads to the progress page
    page2 = student.get('/student/anonymous/logout-id').get_data(as_text=True)
    assert 'Log out of anonymous ID' in page2
    assert 'Report a College Issue' not in page2


def test_skip_leads_to_the_progress_page_then_the_logout_id_page(complaint_app):
    student = _ready(complaint_app, 'STUDENT-A', 1)
    with student.session_transaction() as session:
        session['feedback_code_ok'] = True
    page1 = student.get('/student/anonymous/submitted').get_data(as_text=True)
    skip = student.post('/student/progress', data={'_csrf': get_csrf(page1)})
    body = skip.get_data(as_text=True)
    assert skip.status_code == 200 and 'Your progress' in body and 'log out of anonymous ID' in body
    assert 'Log out of anonymous ID' in student.get('/student/anonymous/logout-id').get_data(as_text=True)


def test_logout_id_page_needs_an_anonymous_session(complaint_app):
    student = _ready(complaint_app, 'STUDENT-A', 1)
    with student.session_transaction() as state:
        state.pop('feedback_id_ok', None)
        state.pop('feedback_code_ok', None)
    r = student.get('/student/anonymous/logout-id')
    assert r.status_code == 302 and r.headers['Location'].endswith('/student/')


def test_form_has_previous_on_the_left_and_no_cancel_button(complaint_app):
    """The first form has no Previous; the second links back to the first. No Cancel button."""
    student = _portal(complaint_app, 'student', 'STUDENT-A')
    first = _publish(complaint_app, 1)
    second = _publish(complaint_app, 4)
    page1 = student.get(f'/student/form/{first}').get_data(as_text=True)
    assert 'Previous' not in page1 and 'Cancel' not in page1
    _complete(complaint_app, student, first)
    page2 = student.get(f'/student/form/{second}').get_data(as_text=True)
    assert f'href="/student/form/{first}?review=1">← Previous' in page2
    assert page2.index('Previous') < page2.index('Submit feedback')
    assert 'Cancel' not in page2


def test_first_form_of_a_new_sitting_has_no_previous_button(complaint_app):
    """A form submitted in an earlier login does not give the next sitting's first form a Previous."""
    first = _publish(complaint_app, 1)
    second = _publish(complaint_app, 4)
    student = _portal(complaint_app, 'student', 'STUDENT-A')
    _complete(complaint_app, student, first)
    again = _portal(complaint_app, 'student', 'STUDENT-A')       # a fresh login
    assert 'Previous' not in again.get(f'/student/form/{second}').get_data(as_text=True)


def test_previous_opens_the_submitted_form_read_only(complaint_app):
    """Previous shows the earlier form itself (read-only, anonymous layout), not the
    'already submitted' card, and Continue leads on to the next form."""
    student = _portal(complaint_app, 'student', 'STUDENT-A')
    first = _publish(complaint_app, 1)
    second = _publish(complaint_app, 4)
    with complaint_app.app_context():
        db.execute('UPDATE feedback_forms SET auth_required=1 WHERE id IN (?, ?)', (first, second))
    with student.session_transaction() as state:
        state['feedback_code_ok'] = True
    _complete(complaint_app, student, first)
    page = student.get(f'/student/form/{first}?review=1').get_data(as_text=True)
    assert 'Q1.' in page and '<fieldset disabled' in page
    assert 'Feedback already submitted' not in page
    assert 'Logout (' not in page                      # no name or roll number in the top bar
    assert f'href="/student/form/{second}' in page and 'Continue' in page
    # Without ?review=1 the dashboard's View still shows the plain "already submitted" card.
    assert 'Feedback already submitted' in student.get(f'/student/form/{first}').get_data(as_text=True)


def test_top_bar_is_only_logout_while_giving_feedback(complaint_app):
    """While answering a form the nav links and the ID in the Logout button are hidden."""
    app = complaint_app
    student = _portal(app, 'student', 'STUDENT-A')
    form_id = _publish(app, 1)
    # The dashboard keeps the full navigation; Logout never shows the name.
    dashboard = student.get('/student/').get_data(as_text=True)
    assert '>My Feedback<' in dashboard and '>Notifications<' in dashboard
    assert '>Security<' in dashboard and '>Logout<' in dashboard and 'Logout (' not in dashboard
    # The open form: only Logout, with no name or roll number.
    page = student.get(f'/student/form/{form_id}').get_data(as_text=True)
    assert '>My Feedback<' not in page and '>Notifications<' not in page
    assert '>Security<' not in page
    assert '>Logout<' in page and 'Logout (' not in page
    # The anonymous-ID page before the form is the same: only Logout, no roll number.
    idpage = student.get('/student/anonymous-id').get_data(as_text=True)
    assert '>My Feedback<' not in idpage and '>Security<' not in idpage
    assert '>Logout<' in idpage and 'Logout (' not in idpage
    # The anonymous-ID page before a form is the same: only Logout.
    ident = student.get('/student/anonymous-id').get_data(as_text=True)
    assert '>My Feedback<' not in ident and '>Security<' not in ident
    assert '>Logout<' in ident and 'Logout (' not in ident
    # Reviewing a submitted form is not "giving feedback": the navigation is back.
    _complete(app, student, form_id)
    with student.session_transaction() as state:
        state['feedback_id_ok'] = True
    done = student.get(f'/student/form/{form_id}').get_data(as_text=True)
    assert '>My Feedback<' in done and '>Logout<' in done and 'Logout (' not in done


def test_export_has_one_sheet_per_branch_in_time_table_order():
    from io import BytesIO
    from openpyxl import load_workbook
    from feedback_system import complaints

    def row(branch_id, branch, timetable):
        return dict(department_id=branch_id, department=branch, semester=1, timetable=timetable,
                    description='x', category='fans', hod_name=None, status='pending',
                    created_at='2026-12-16 10:00:00')

    rows = [row(2, 'MCA', 'Time Table-1'), row(1, 'BCA', 'Time Table-10'), row(1, 'BCA', 'Time Table-2')]
    wb = load_workbook(BytesIO(complaints.build_xlsx(rows)))
    assert wb.sheetnames == ['BCA', 'MCA']
    bands = [c.value for c in wb['BCA']['A'] if str(c.value).startswith('BCA')]
    assert [b.split()[-1] for b in bands] == ['TABLE-2', 'TABLE-10']


def test_suggestion_export_uses_a4_width_and_wraps_long_text():
    from io import BytesIO
    from openpyxl import load_workbook
    from feedback_system import complaints

    row = dict(department_id=1, department='BCA', semester=1, timetable='Time Table-1',
               description='Improve classroom lighting. ' * 20, category='lighting',
               hod_name=None, status='pending', created_at='2026-12-16 10:00:00')
    for columns in [('serial', 'description'), ('description', 'status', 'serial')]:
        sheet = load_workbook(BytesIO(complaints.build_xlsx([row], columns=columns))).active
        assert sheet.page_setup.orientation == 'portrait'
        assert int(sheet.page_setup.paperSize) == int(sheet.PAPERSIZE_A4)
        assert sheet.sheet_properties.pageSetUpPr.fitToPage
        assert (sheet.page_setup.fitToWidth, sheet.page_setup.fitToHeight) == (1, 0)
        assert sheet.calculate_dimension() in str(sheet.print_area).replace('$', '')
        assert sheet['A5'].value == 'Lighting'                      # category heading row
        desc = sheet.cell(6, columns.index('description') + 1)
        serial = sheet.cell(6, columns.index('serial') + 1)
        assert desc.value == row['description'] and desc.alignment.wrap_text
        assert sheet.column_dimensions[desc.column_letter].width >= 90
        assert sheet.column_dimensions[serial.column_letter].width == 7
        for row_number, weight in ((4, 'medium'), (6, 'thin')):
            for cell in sheet[row_number]:
                assert cell.border.bottom.style == weight
                for side in (cell.border.left, cell.border.right, cell.border.top):
                    assert side.style == 'thin'
        assert 60 < sheet.row_dimensions[6].height < 170


def test_suggestion_categories_sort_by_label_and_only_column_headings_repeat():
    from io import BytesIO
    from openpyxl import load_workbook
    from feedback_system import complaints

    rows = [dict(department_id=1, department='BCA', semester=1, timetable=table,
                 description=text, category=category, hod_name=None, status='pending',
                 created_at='2026-12-16 10:00:00')
            for table in ('Table-2', 'Table-1')
            for category, text in [('lab', 'First'), ('bus', 'Bus'), ('lab', 'Second')]]
    sheet = load_workbook(BytesIO(complaints.build_xlsx(rows, columns=('serial', 'description')))).active
    assert sheet.print_title_rows.replace('$', '') == '4:4'
    assert [cell.value for cell in sheet[4]] == ['S.No', 'Description']
    # Category is a heading row (sorted A-Z by label); its suggestions are numbered from 1 under it.
    for start in (5, 13):
        assert [sheet.cell(i, 1).value for i in range(start, start + 5)] == [
            'Bus transport', 1, 'Lab facilities', 1, 2]
        assert [sheet.cell(i, 2).value for i in (start + 1, start + 3, start + 4)] == ['Bus', 'First', 'Second']
        assert 'A%d:B%d' % (start, start) in sheet.merged_cells


def test_suggestion_export_puts_categories_in_rows_not_columns():
    from io import BytesIO
    from openpyxl import load_workbook
    from feedback_system import complaints

    assert 'category' not in complaints.EXPORT_COLUMNS
    rows = [dict(department_id=1, department='BCA', semester=1, timetable='Time Table-1',
                 description=text, category=category, hod_name=None, status='pending',
                 created_at='2026-12-16 10:00:00')
            for category, text in [('fans', 'Fan'), ('bus', 'Bus one'), ('bus', 'Bus two')]]
    sheet = load_workbook(BytesIO(complaints.build_xlsx(rows, columns=('serial', 'description')))).active
    assert [c.value for c in sheet[4]] == ['S.No', 'Description']
    assert [sheet.cell(i, 1).value for i in range(5, 10)] == ['Bus transport', 1, 2, 'Fans', 1]
    # One sheet per category already names the category, so no heading rows there.
    split = load_workbook(BytesIO(complaints.build_xlsx(
        rows, columns=('serial', 'description'), split=True)))
    assert split.sheetnames == ['Bus transport', 'Fans']
    assert [split['Bus transport'].cell(i, 1).value for i in (5, 6)] == [1, 2]


def test_dean_category_first_workbook():
    from io import BytesIO
    from openpyxl import load_workbook
    from feedback_system.complaints import build_xlsx

    rows = [dict(department_id=1, department='BCA', semester=1, timetable=f'Time Table-{num}',
                 description=description, category=category, hod_name=None, status='pending',
                 created_at='2026-12-16 10:00:00')
            for category, num, description in [('fans', 2, 'A'), ('bus', 10, 'B'),
                                                ('bus', 2, 'C'), ('bus', 2, 'D')]]
    ws = load_workbook(BytesIO(build_xlsx(rows, category_first=True))).active
    assert ws.title == 'BCA' and ws._images
    assert [cell.value for cell in ws['A'][1:]] == [
        'Suggestions to Management (I Semester)', 'BCA', 'S.No', 'BUS TRANSPORT',
        'TIME TABLE-2', 1, 2, 'TIME TABLE-10', 1, 'FANS', 'TIME TABLE-2', 1]
    assert [c.value for c in ws['B'] if c.value] == ['Description', 'C', 'D', 'B', 'A']
    assert ws['A5'].alignment.horizontal == 'center' and ws['A6'].alignment.horizontal == 'left'
    assert ws.print_title_rows.replace('$', '') == '4:4'
    assert ws.page_setup.orientation == 'portrait' and str(ws.page_setup.paperSize) == '9'
