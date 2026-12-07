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
            session.update(uid=uid, role=role)
        return client
    response = login(client, f'/{role}/login', {'emp_code': username, 'password': 'Test-account-password'})
    assert response.status_code == 302
    return client


def _publish(app, session_id):
    with app.app_context():
        admin = db.query("SELECT * FROM users WHERE role='admin'", one=True)
        deadline = (datetime.now(timezone.utc) + timedelta(days=2)).replace(tzinfo=None).isoformat(timespec='seconds')
        form_id = category_forms.create_form(
            admin, 'main', session_id, 'Test feedback',
            [{'text': 'Question', 'qtype': 'rating', 'is_required': True,
              'options': [{'label': 'Good', 'value': 5}, {'label': 'Poor', 'value': 1}]}],
            deadline_at=deadline, auth_required=False,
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


def _report_payload(client, description):
    html = client.get('/student/').get_data(as_text=True)
    assert 'Report a College Issue' in html
    with client.session_transaction() as state:
        seed = client.application.config['TEST_STUDENT_SEEDS'][state['uid']]
    return {
        '_csrf': get_csrf(html), 'code': pyotp.TOTP(seed).now(), 'category': 'lighting', 'description': description,
        'submission_key': re.search(r'name="submission_key" value="([^"]+)"', html)[1],
    }


def test_complaint_available_on_dashboard_and_after_final_feedback(complaint_app):
    app = complaint_app
    student = _portal(app, 'student', 'STUDENT-A')
    html = student.get('/student/').get_data(as_text=True)
    assert html.index('Report a College Issue') < html.index('No feedback forms yet')
    first, last = _publish(app, 1), _publish(app, 4)
    _complete(app, student, first)
    early = _report_payload(student, 'Dashboard report')
    for invalid in ('', 'not-a-code'):
        assert student.post('/student/complaints', data=dict(early, code=invalid)).status_code == 422
    assert student.post('/student/complaints', data=early).status_code == 302
    with app.app_context():
        db.execute('UPDATE feedback_forms SET auth_required=1 WHERE id=?', (last,))
    with student.session_transaction() as state:
        state['feedback_code_ok'] = True
    response = _complete(app, student, last)
    page = student.get(response.location)
    assert b'Report a College Issue' in page.data and b'issue-code' not in page.data
    assert b'Skip for now' in page.data
    assert student.get('/student/progress').status_code == 200
    with app.app_context():
        assert len(db.query('SELECT id FROM student_complaints')) == 1
    payload = _report_payload(student, '  Lights flicker.  ')
    payload.pop('code')
    assert student.post('/student/complaints', data=payload).status_code == 422
    payload['submission_key'] = re.search(rb'name="submission_key" value="([^"]+)"', page.data)[1].decode()
    invalid = student.post('/student/complaints', data={**payload, 'category': 'invalid'})
    assert invalid.status_code == 422 and b'Lights flicker.' in invalid.data
    payload.update(branch_id=2, semester_id=2, status='resolved', student_user_id=12)
    assert student.post('/student/complaints', data=payload).status_code == 302
    assert student.post('/student/complaints', data=payload).status_code == 302
    with app.app_context():
        assert len(db.query('SELECT id FROM student_complaints')) == 2
        complaint = db.query('SELECT * FROM student_complaints WHERE description=?', ('Lights flicker.',), one=True)
        assert (complaint['student_user_id'], complaint['branch_id'], complaint['semester_id']) == (10, 1, 1)
        assert complaint['status'] == 'pending' and complaint['description'] == 'Lights flicker.'
        assert len(db.query('SELECT id FROM submissions')) == 2


def test_dashboard_email_code(complaint_app, monkeypatch):
    app = complaint_app
    mailbox = []
    monkeypatch.setattr(mailer, 'send_email', lambda address, subject, text, html:
                        mailbox.append((address, text)) or True)
    with app.app_context():
        db.execute("UPDATE users SET roll='STUDENTA', email='studenta@adityauniversity.in', email_verified=1 WHERE id=10")
    student = _portal(app, 'student', 'STUDENT-A')
    payload = _report_payload(student, 'Lights flicker.')
    payload.pop('code')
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

    student = _portal(complaint_app, 'student', 'STUDENT-A')
    assert f'value="{category}">{label}</option>' in student.get('/student/').get_data(as_text=True)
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
    workbook = load_workbook(BytesIO(dean.get(path + '/export.xlsx').data))
    assert workbook.active['C5'].value == label
    assert workbook.active['B5'].value == expected


@pytest.mark.parametrize('category', ['bus', 'ragging_bus'])
def test_bus_number_is_optional(complaint_app, category):
    student = _portal(complaint_app, 'student', 'STUDENT-A')
    assert b'Bus number (optional)' in student.get('/student/').data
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
    assert all(value in page for value in ('Fan in Room A', 'Broken projector', 'Allocated HOD',
                                            'Department HOD', 'Scoped HOD', 'Computer Science', 'Electronics'))
    assert 'Student A' not in page and '<b>Room B</b>' not in page
    filtered = dean.get(dean_url, query_string={'department': 2, 'semester': 2}).data
    assert b'Broken projector' in filtered and b'Fan in Room A' not in filtered and b'Room B' not in filtered
    assert b'No complaints match' in dean.get(dean_url, query_string={'department': 2, 'semester': 1}).data
    with app.app_context():
        ids = {row['student_user_id']: row['id'] for row in db.query('SELECT id, student_user_id FROM student_complaints')}
    dean_token = get_csrf(page)
    change = {'_csrf': dean_token, 'prior_status': 'pending', 'status': 'in_progress'}
    hod_token = get_csrf(hod.get('/hod/').get_data(as_text=True))
    assert hod.post(f'{hod_url}/{ids[10]}/status', data={**change, '_csrf': hod_token}).status_code == 404
    assert hod.post(f'{dean_url}/{ids[10]}/status', data={**change, '_csrf': hod_token}).status_code == 403
    assert dean.post(f'{dean_url}/{ids[10]}/status', data={'status': 'in_progress'}).status_code == 400
    assert dean.post(f'{dean_url}/{ids[10]}/status', data={**change, 'status': 'bad'}).status_code == 400
    assert dean.post(f'{dean_url}/{ids[10]}/status', data=change).status_code == 302
    assert b'value="in_progress" selected' in dean.get(dean_url).data
    resolved = {'_csrf': dean_token, 'prior_status': 'in_progress', 'status': 'resolved'}
    assert dean.post(f'{dean_url}/{ids[10]}/status', data=resolved).status_code == 302
    stale = dean.post(f'{dean_url}/{ids[10]}/status', data=change, follow_redirects=True)
    assert b'This complaint changed' in stale.data
    archived_page = dean.get(dean_url, query_string={'view': 'archived'}).data
    assert b'value="resolved" selected' in archived_page
    assert _portal(app, 'student', 'STUDENT-A').get(dean_url).status_code == 403
    assert hod.get(dean_url).status_code == 403
    assert dean.post('/student/complaints', data={'_csrf': dean_token}).status_code == 403


def test_complaint_status_notifies_only_reporting_student(complaint_app):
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
    for role, staff_id, previous, status, expected in (
        ('dean', 40, 'pending', 'in_progress', 302),
        ('dean', 40, 'pending', 'in_progress', 302),  # repeated save
        ('dean', 40, 'pending', 'resolved', 302),    # stale page
        ('dean', 40, 'in_progress', 'resolved', 302),
    ):
        staff = signed_in(staff_id)
        path = f'/{role}/student-complaints'
        csrf = get_csrf(staff.get(path).get_data(as_text=True))
        response = staff.post(f'{path}/{complaint_id}/status', data={
            '_csrf': csrf, 'prior_status': previous, 'status': status, 'student_user_id': 11,
        })
        assert response.status_code == expected
    html = reporter.get(inbox).get_data(as_text=True)
    assert title in html and '2 unread' in html
    assert 'The Dean updated your Lighting complaint from Pending to In Progress.' in html
    assert 'The Dean updated your Lighting complaint from In Progress to Resolved.' in html
    assert 'Private complaint details' not in html
    assert title not in other.get(inbox).get_data(as_text=True)
    with app.app_context():
        notices = db.query('SELECT id, user_id, title FROM notifications ORDER BY id')
        assert [(n['user_id'], n['title']) for n in notices] == [
            (10, f'{title} · In Progress'), (10, f'{title} · Resolved')]
    html = reporter.post(f"{inbox}/{notices[0]['id']}/read", data={'_csrf': get_csrf(html)},
                         follow_redirects=True).get_data(as_text=True)
    assert f'{title} · In Progress' not in html and f'{title} · Resolved' in html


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
    wb = workbook(dean.get(path))
    assert wb.sheetnames == ['III Semester', 'V Semester']
    first = wb['III Semester']
    assert first['A2'].value == 'Student Complaints (III Semester)'
    assert first['A3'].value == 'COMPUTER SCIENCE'
    assert first['A3'].fill.fgColor.rgb.endswith('FFFF00')
    assert first.page_setup.orientation == 'portrait'
    assert first.page_setup.paperSize == int(first.PAPERSIZE_A4)
    assert 'A2:F2' in first.merged_cells and 'A3:F3' in first.merged_cells
    assert [c.value for c in first[4]] == ['S.No', 'Description', 'Category', 'Assigned HOD', 'Date', 'Status']
    assert first['B5'].value.startswith("'=HYPERLINK") and first['B5'].data_type == 's'
    assert first['B5'].alignment.wrap_text and first['F5'].value == 'Pending'
    assert 'Student A' not in str(list(first.values))
    second = wb['V Semester']
    assert [second['A3'].value, second['A7'].value] == ['COMPUTER SCIENCE', 'ELECTRONICS']

    wb = workbook(dean.get(path, query_string={'department': 2, 'semester': 2}))
    assert wb.sheetnames == ['V Semester']
    ws = wb.active
    assert ws['A3'].value == 'ELECTRONICS' and ws['B5'].value == 'Broken projector'
    assert 'Room B' not in str(list(ws.values))
    empty = workbook(dean.get(path, query_string={'department': 2, 'semester': 1})).active
    assert empty['A3'].value == 'ELECTRONICS'
    assert empty['A4'].value == 'No complaints match these filters.'

    chosen = workbook(dean.get(path, query_string={
        'department': 2, 'semester': 2, 'cols': 'status,description,unknown,status'})).active
    assert [c.value for c in chosen[4]] == ['Status', 'Description']
    assert [c.value for c in chosen[5]] == ['Pending', 'Broken projector']
    assert chosen['B5'].alignment.horizontal == 'left'

    single = workbook(dean.get(path, query_string={'cols': 'status'})).active
    assert single['A4'].value == 'Status'
    assert single.max_column == 1 and not single.merged_cells.ranges
    assert b'complaints_excel_picker.js' in dean.get('/dean/student-complaints').data
    assert b'/dean/student-complaints/export.xlsx' in dean.get('/dean/student-complaints').data
    assert hod.get('/hod/student-complaints/export.xlsx').status_code == 404
    assert hod.get(path).status_code == 403
    assert _portal(app, 'student', 'STUDENT-A').get(path).status_code == 403
    with app.app_context():
        assert len(db.query("SELECT 1 FROM audit_log WHERE action='complaint.export'")) == 5


def test_export_category_filter_and_sheet_per_category(complaint_app):
    from io import BytesIO
    from openpyxl import load_workbook

    app = complaint_app
    for username, category, text in [('STUDENT-A', 'fans', 'Fan A'), ('STUDENT-B', 'lighting', 'Light B'),
                                     ('STUDENT-C', 'fans', 'Fan C')]:
        student = _portal(app, 'student', username)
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
    assert 'Fans (2)' in page and 'Hostel (1)' in page
    assert '"category": "fans"' in page.replace('&#34;', '"') or '"category":"fans"' in page

    def book(**query):
        response = dean.get(path + '/export.xlsx', query_string=query)
        assert response.status_code == 200
        return load_workbook(BytesIO(response.data))

    def text(ws):
        return str(list(ws.values))

    # One sheet per category, in the form's category order; semester/department bands inside.
    wb = book(split='category')
    assert wb.sheetnames == ['Fans', 'Lighting', 'Hostel']
    fans = wb['Fans']
    assert fans['A2'].value == 'Student Complaints \u00b7 Fans'
    assert fans['A3'].value == 'COMPUTER SCIENCE \u00b7 III SEMESTER' and fans['B5'].value == 'Fan A'
    assert fans['A7'].value == 'ELECTRONICS \u00b7 V SEMESTER' and fans['B9'].value == 'Fan C'
    assert 'Light B' not in text(fans) and 'Hostel B' not in text(wb['Lighting'])

    # Category filter limits the sheets; unknown keys are ignored.
    wb = book(split='category', categories='hostel,bogus')
    assert wb.sheetnames == ['Hostel'] and 'Hostel B' in text(wb.active)
    assert book(split='category', categories='fans,hostel').sheetnames == ['Fans', 'Hostel']

    # Filter without splitting keeps the per-semester layout.
    wb = book(categories='lighting,hostel')
    assert wb.sheetnames == ['V Semester'] and 'Fan' not in text(wb.active)
    assert 'Light B' in text(wb.active) and 'Hostel B' in text(wb.active)

    # Nothing selected -> a clear empty sheet, never an error or someone else's rows.
    for query in ({'categories': ''}, {'categories': 'bogus', 'split': 'category'}):
        ws = book(**query).active
        assert 'No complaints match these filters.' in text(ws) and 'Fan' not in text(ws)

    # Default (no parameters) is unchanged: per-semester sheets with every category.
    assert book().sheetnames == ['III Semester', 'V Semester']
