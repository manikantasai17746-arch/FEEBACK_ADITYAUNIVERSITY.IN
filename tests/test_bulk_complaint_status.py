"""Bulk status changes on the shared Student Complaints page (Dean and Admin)."""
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


def test_admin_updates_ticked_complaints_and_notifies_students(complaint_app):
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
    assert 'The administration updated your Lighting complaint from Pending to In Progress.' in inbox


def test_filtered_scope_changes_only_matching_rows(complaint_app):
    app = complaint_app
    pending = _insert(app, 10, 'pending', 'Fan noisy', category='fans')
    other = _insert(app, 11, 'in_progress', 'Lab short of PCs', category='lab')
    dean = _as(app, 'DEAN-A')
    token = _csrf(dean, '/dean/student-complaints')
    response = dean.post('/dean/student-complaints/bulk-status?status=pending', data={
        '_csrf': token, 'scope': 'filtered', 'status': 'resolved',
    })
    assert response.status_code == 302
    assert _status(app, pending) == 'resolved' and _status(app, other) == 'in_progress'
    inbox = _as(app, 'STUDENT-A').get('/student/notifications').get_data(as_text=True)
    assert 'The Dean updated your Fans complaint from Pending to Resolved.' in inbox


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
    for username, page in (('HOD-A', '/hod/'), ('STUDENT-A', '/student/notifications')):
        client = _as(app, username)
        response = client.post('/dean/student-complaints/bulk-status', data={
            '_csrf': _csrf(client, page), 'scope': 'filtered', 'status': 'resolved'})
        assert response.status_code == 403, username
    assert _status(app, complaint) == 'pending'


def test_pages_show_bulk_controls(complaint_app):
    app = complaint_app
    _insert(app, 10, 'pending', 'Visible complaint')
    for path, action in (('/admin/student-complaints', '/admin/student-complaints/bulk-status'),
                         ('/dean/student-complaints', '/dean/student-complaints/bulk-status')):
        client = _as(app, 'ADMIN-A' if path.startswith('/admin') else 'DEAN-A')
        html = client.get(path).get_data(as_text=True)
        assert f'action="{action}"' in html
        assert 'name="complaint_ids"' in html and 'id="complaint-select-all"' in html
        assert 'Update all matching filters' in html
        assert 'js/complaints_bulk.js' in html
