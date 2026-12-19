"""A Dean can only view and export student complaints from their own departments."""
from uuid import uuid4

from feedback_system import db
from helpers import get_csrf
from test_student_complaints import complaint_app  # noqa: F401  (pytest fixture)
from test_bulk_complaint_status import _as, _insert, _status


def _other_department(app):
    """A department no Dean in the fixture oversees, with one pending complaint."""
    with app.app_context():
        bid = db.insert_id("INSERT INTO branches(code, name) VALUES('OTH', 'Other School')")
        db.get_db().commit()
    with app.app_context():
        cid = db.execute_returning_id("""
            INSERT INTO student_complaints
                (student_user_id, branch_id, semester_id, timetable_id, submission_key, category,
                 description, status)
            VALUES (10, ?, 1, 1, ?, 'lighting', 'Other school issue', 'pending')
        """, (bid, uuid4().hex))
    return bid, cid


def _csrf(client, path):
    return get_csrf(client.get(path).get_data(as_text=True))


def test_dean_list_hides_other_departments(complaint_app):
    app = complaint_app
    _other_department(app)
    mine = _insert(app, 10, 'pending', 'My department issue')
    page = _as(app, 'DEAN-A').get('/dean/student-complaints').get_data(as_text=True)
    assert 'My department issue' in page
    assert 'Other school issue' not in page


def test_dean_cannot_change_other_department_complaint(complaint_app):
    app = complaint_app
    _, other_id = _other_department(app)
    dean = _as(app, 'DEAN-A')
    token = _csrf(dean, '/dean/student-complaints')
    response = dean.post(f'/dean/student-complaints/{other_id}/status', data={
        '_csrf': token, 'status': 'resolved', 'prior_status': 'pending'})
    assert response.status_code == 404
    assert _status(app, other_id) == 'pending'


def test_dean_cannot_bulk_update_any_department(complaint_app):
    app = complaint_app
    _, other_id = _other_department(app)
    mine = _insert(app, 10, 'pending', 'Fan noisy', category='fans')
    dean = _as(app, 'DEAN-A')
    token = _csrf(dean, '/dean/student-complaints')
    response = dean.post('/dean/student-complaints/bulk-status', data={
        '_csrf': token, 'scope': 'filtered', 'status': 'in_progress'})
    assert response.status_code == 404
    assert _status(app, mine) == 'pending'
    assert _status(app, other_id) == 'pending'


def test_admin_still_sees_all_departments(complaint_app):
    app = complaint_app
    _other_department(app)
    page = _as(app, 'ADMIN-A').get('/admin/student-complaints').get_data(as_text=True)
    assert 'Other school issue' in page


def test_dean_phase_filter_narrows_list_and_admin_bulk_update(complaint_app):
    app = complaint_app
    first = _insert(app, 10, 'pending', 'Phase one issue')
    second = _insert(app, 10, 'pending', 'Phase two issue', category='fans')
    with app.app_context():
        for phase, cid in (('phase1', first), ('phase2', second)):
            db.get_db().execute('UPDATE student_complaints SET phase=? WHERE id=?', (phase, cid))
        db.get_db().commit()
    dean = _as(app, 'DEAN-A')
    page = dean.get('/dean/student-complaints?phase=phase1').get_data(as_text=True)
    assert 'Phase one issue' in page
    assert 'Phase two issue' not in page
    admin = _as(app, 'ADMIN-A')
    token = _csrf(admin, '/admin/student-complaints')
    admin.post('/admin/student-complaints/bulk-status?phase=phase2', data={
        '_csrf': token, 'scope': 'filtered', 'status': 'in_progress'})
    assert _status(app, first) == 'pending'
    assert _status(app, second) == 'in_progress'


def test_admin_department_filter_accepts_several_departments(complaint_app):
    """The department filter is a set of checkboxes: ?department=a&department=b shows both."""
    app = complaint_app
    other_id, _ = _other_department(app)
    _insert(app, 10, 'pending', 'My department issue')
    admin = _as(app, 'ADMIN-A')
    path = '/admin/student-complaints'
    only_other = admin.get(path, query_string={'department': other_id}).get_data(as_text=True)
    assert 'Other school issue' in only_other and 'My department issue' not in only_other
    with app.app_context():
        ids = [row['id'] for row in db.query('SELECT id FROM branches ORDER BY id')]
    both = admin.get(path, query_string={'department': ids}).get_data(as_text=True)
    assert 'Other school issue' in both and 'My department issue' in both
    assert both.count('name="department"') == len(ids)
    assert both.count(' checked') >= len(ids)
    # Junk values are ignored; the export honours the same repeated parameter.
    assert admin.get(path, query_string={'department': ['x', '-1']}).status_code == 200
    assert admin.get(path + '/export.xlsx', query_string={'department': ids}).status_code == 200
