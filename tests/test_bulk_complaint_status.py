"""Admin-only bulk status changes on the shared Student Complaints page."""
from uuid import uuid4

from feedback_system import db
from helpers import get_csrf
from test_student_complaints import complaint_app  # noqa: F401  (pytest fixture)

USERS = {'STUDENT-A': (10, 'student'), 'STUDENT-B': (11, 'student'), 'HOD-A': (30, 'hod'),
         'DEAN-A': (40, 'dean'), 'ADMIN-A': (50, 'admin')}


def _as(app, username):
    uid, role = USERS[username]
    client = app.test_client()
    with client.session_transaction() as session:
        session.update(uid=uid, role=role)
    return client


def _insert(app, student_id, status, description, category='lighting'):
    with app.app_context():
        return db.execute_returning_id("""
            INSERT INTO student_complaints
                (student_user_id, branch_id, semester_id, timetable_id, submission_key, category,
                 description, status)
            VALUES (?, 1, 1, 1, ?, ?, ?, ?)
        """, (student_id, uuid4().hex, category, description, status))


def _status(app, complaint_id):
    with app.app_context():
        return db.query('SELECT status FROM student_complaints WHERE id=?', (complaint_id,), one=True)['status']


def _csrf(client, path):
    return get_csrf(client.get(path).get_data(as_text=True))


def test_admin_updates_ticked_complaints_without_notifying_students(complaint_app):
    app = complaint_app
    first = _insert(app, 10, 'pending', 'Projector broken')
    second = _insert(app, 11, 'pending', 'Lights flicker')
    admin = _as(app, 'ADMIN-A')
    token = _csrf(admin, '/admin/student-complaints')
    response = admin.post('/admin/student-complaints/bulk-status', data={
        '_csrf': token, 'scope': 'selected', 'status': 'in_progress',
        'complaint_ids': [str(first), '99999'],  # unknown id is ignored
    })
    assert response.status_code == 302
    assert _status(app, first) == 'in_progress' and _status(app, second) == 'pending'
    inbox = _as(app, 'STUDENT-A').get('/student/notifications').get_data(as_text=True)
    assert f'Complaint #{first}' not in inbox


def test_filtered_scope_changes_only_matching_rows(complaint_app):
    app = complaint_app
    pending = _insert(app, 10, 'pending', 'Fan noisy', category='fans')
    other = _insert(app, 11, 'in_progress', 'Lab short of PCs', category='lab')
    admin = _as(app, 'ADMIN-A')
    token = _csrf(admin, '/admin/student-complaints')
    response = admin.post('/admin/student-complaints/bulk-status?status=pending', data={
        '_csrf': token, 'scope': 'filtered', 'status': 'resolved',
    })
    assert response.status_code == 302
    assert _status(app, pending) == 'resolved' and _status(app, other) == 'in_progress'
    inbox = _as(app, 'STUDENT-A').get('/student/notifications').get_data(as_text=True)
    assert f'Complaint #{pending}' not in inbox


def test_selected_with_nothing_ticked_changes_nothing(complaint_app):
    app = complaint_app
    complaint = _insert(app, 10, 'pending', 'Stays pending')
    admin = _as(app, 'ADMIN-A')
    token = _csrf(admin, '/admin/student-complaints')
    page = admin.post('/admin/student-complaints/bulk-status', data={
        '_csrf': token, 'scope': 'selected', 'status': 'resolved'}, follow_redirects=True)
    assert b'Select at least one complaint first.' in page.data
    assert _status(app, complaint) == 'pending'


def test_bulk_status_rejects_bad_input_and_other_roles(complaint_app):
    app = complaint_app
    complaint = _insert(app, 10, 'pending', 'Untouched')
    admin = _as(app, 'ADMIN-A')
    token = _csrf(admin, '/admin/student-complaints')
    assert admin.post('/admin/student-complaints/bulk-status', data={
        '_csrf': token, 'scope': 'filtered', 'status': 'bogus'}).status_code == 400
    assert admin.post('/admin/student-complaints/bulk-status', data={
        '_csrf': token, 'scope': 'everything', 'status': 'resolved'}).status_code == 400
    assert _status(app, complaint) == 'pending'
    for username, page in (('DEAN-A', '/dean/student-complaints'), ('HOD-A', '/hod/'), ('STUDENT-A', '/student/notifications')):
        client = _as(app, username)
        response = client.post('/admin/student-complaints/bulk-status', data={
            '_csrf': _csrf(client, page), 'scope': 'filtered', 'status': 'resolved'})
        assert response.status_code == 403, username
    assert _status(app, complaint) == 'pending'


def test_admin_and_dean_pages_have_no_status_controls(complaint_app):
    """Admin sees the same read-only page as the Dean (with the Customize export button)."""
    app = complaint_app
    _insert(app, 10, 'pending', 'Visible complaint')
    for role in ('admin', 'dean'):
        html = _as(app, role.upper() + '-A').get(f'/{role}/student-complaints').text
        assert 'Visible complaint' in html and 'Download Excel' in html, role
        assert 'id="complaint-customize"' in html, role
        for marker in ('id="complaint-bulk"', 'name="complaint_ids"', 'id="complaint-select-all"',
                       'Update all matching filters', 'js/complaints_bulk.js', '>Status</th>',
                       'name="prior_status"', 'Update selected', 'Mark as', '>Update</button>',
                       'id="complaint-status"'):
            assert marker not in html, (role, marker)
    admin_html = _as(app, 'ADMIN-A').get('/admin/student-complaints').text
    assert 'css/dean-theme.css' in admin_html and 'role-dean' in admin_html
    assert 'href="/admin/"' in admin_html and 'Back to Dashboard' in admin_html
