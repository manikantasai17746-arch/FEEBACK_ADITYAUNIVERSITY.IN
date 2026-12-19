"""Admin access to the Student Complaints page, with shared views and admin-only status updates."""
from uuid import uuid4

from feedback_system import db
from helpers import get_csrf
from test_student_complaints import complaint_app  # noqa: F401  (pytest fixture)

USERS = {'STUDENT-A': (10, 'student'), 'TEACHER-A': (20, 'teacher'), 'HOD-A': (30, 'hod'),
         'DEAN-A': (40, 'dean'), 'ADMIN-A': (50, 'admin')}


def _as(app, username):
    """Sign in as a seeded user by session, the same way the existing student tests do."""
    uid, role = USERS[username]
    client = app.test_client()
    with client.session_transaction() as session:
        session.update(uid=uid, role=role)
    return client


def _insert(app, student_id, status, description):
    # Mirror the app: resolved complaints are archived (archived_at set).
    archived = 'CAST(CURRENT_TIMESTAMP AS TEXT)' if status == 'resolved' else 'NULL'
    with app.app_context():
        return db.execute_returning_id(f"""
            INSERT INTO student_complaints
                (student_user_id, branch_id, semester_id, timetable_id, submission_key, category,
                 description, status, archived_at)
            VALUES (?, 1, 1, 1, ?, 'lighting', ?, ?, {archived})
        """, (student_id, uuid4().hex, description, status))


def test_admin_page_filters_exports_and_updates_status(complaint_app):
    app = complaint_app
    open_id = _insert(app, 10, 'pending', 'Projector broken')
    _insert(app, 11, 'resolved', 'Fan noisy')
    admin, dean = _as(app, 'ADMIN-A'), _as(app, 'DEAN-A')

    page = admin.get('/admin/student-complaints')
    html = page.get_data(as_text=True)
    assert page.status_code == 200
    assert 'Projector broken' in html and 'Fan noisy' not in html  # resolved ones are archived
    assert 'id="complaint-status"' not in html          # read-only page, same as the Dean's
    assert 'action="/admin/student-complaints"' in html
    assert 'href="/admin/student-complaints/export.xlsx"' in html
    assert 'href="/dean/' not in html
    assert 'href="/admin/student-complaints"' in html  # menu link present

    dean_html = dean.get('/dean/student-complaints').get_data(as_text=True)
    assert 'id="complaint-status"' not in dean_html
    assert 'action="/dean/student-complaints/' not in dean_html

    resolved = admin.get('/admin/student-complaints',
                         query_string={'view': 'archived', 'status': 'resolved'}).get_data(as_text=True)
    assert 'Fan noisy' in resolved and 'Projector broken' not in resolved

    export = admin.get('/admin/student-complaints/export.xlsx')
    assert export.status_code == 200 and export.data[:2] == b'PK'

    token = get_csrf(admin.get('/admin/').get_data(as_text=True))   # the page itself has no forms to post
    change = {'_csrf': token, 'prior_status': 'pending', 'status': 'in_progress'}
    response = admin.post(f'/admin/student-complaints/{open_id}/status', data=change)
    assert response.status_code == 302 and '/admin/student-complaints' in response.location
    assert admin.post(f'/dean/student-complaints/{open_id}/status', data=change).status_code == 404

    inbox = _as(app, 'STUDENT-A').get('/student/notifications').get_data(as_text=True)
    assert f'Complaint #{open_id}' not in inbox


def test_student_complaints_admin_routes_reject_other_roles(complaint_app):
    app = complaint_app
    _insert(app, 10, 'pending', 'Private note')
    for username in ('HOD-A', 'STUDENT-A', 'DEAN-A'):
        client = _as(app, username)
        assert client.get('/admin/student-complaints').status_code == 403, username
        assert client.get('/admin/student-complaints/export.xlsx').status_code == 403, username
    # Teachers are not loaded as signed-in users by current_user(), so the admin guard sends them to admin login.
    teacher = _as(app, 'TEACHER-A')
    for path in ('/admin/student-complaints', '/admin/student-complaints/export.xlsx'):
        response = teacher.get(path)
        assert response.status_code == 302 and '/admin/login' in response.location, path
        assert b'Private note' not in response.data
