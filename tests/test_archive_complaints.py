"""Resolved student complaints move to an Archived view on the Dean and Admin pages."""
from io import BytesIO
from uuid import uuid4

from openpyxl import load_workbook

from feedback_system import db
from helpers import get_csrf
from test_student_complaints import complaint_app  # noqa: F401  (pytest fixture)

USERS = {'STUDENT-A': (10, 'student'), 'STUDENT-B': (11, 'student'), 'DEAN-A': (40, 'dean'),
         'ADMIN-A': (50, 'admin')}


def _as(app, username):
    uid, role = USERS[username]
    client = app.test_client()
    with client.session_transaction() as session:
        session.update(uid=uid, role=role)
    return client


def _insert(app, student_id, description):
    with app.app_context():
        return db.execute_returning_id("""
            INSERT INTO student_complaints
                (student_user_id, branch_id, semester_id, timetable_id, submission_key, category,
                 description, status)
            VALUES (?, 1, 1, 1, ?, 'lighting', ?, 'pending')
        """, (student_id, uuid4().hex, description))


def _archived(app, complaint_id):
    with app.app_context():
        row = db.query('SELECT archived_at, status FROM student_complaints WHERE id=?',
                       (complaint_id,), one=True)
    return row['archived_at'] is not None, row['status']


def _excel_text(response):
    workbook = load_workbook(BytesIO(response.data))
    return ' '.join(str(cell) for sheet in workbook.worksheets for row in sheet.iter_rows(values_only=True)
                    for cell in row if cell is not None)


def test_resolving_archives_and_reopening_restores(complaint_app):
    app = complaint_app
    complaint = _insert(app, 10, 'Projector broken')
    admin = _as(app, 'ADMIN-A')
    token = get_csrf(admin.get('/admin/student-complaints').get_data(as_text=True))
    admin.post(f'/admin/student-complaints/{complaint}/status',
               data={'_csrf': token, 'prior_status': 'pending', 'status': 'resolved'})
    assert _archived(app, complaint) == (True, 'resolved')

    active = admin.get('/admin/student-complaints').get_data(as_text=True)
    archived = admin.get('/admin/student-complaints', query_string={'view': 'archived'}).get_data(as_text=True)
    assert 'Projector broken' not in active and 'Projector broken' in archived
    assert 'Active (0)' in active and 'Archived (1)' in active
    assert 'aria-current="page"' in archived

    token = get_csrf(archived)
    admin.post(f'/admin/student-complaints/{complaint}/status',
               data={'_csrf': token, 'prior_status': 'resolved', 'status': 'in_progress'})
    assert _archived(app, complaint) == (False, 'in_progress')
    assert 'Projector broken' in admin.get('/admin/student-complaints').get_data(as_text=True)


def test_bulk_resolve_archives_and_dean_sees_same_views(complaint_app):
    app = complaint_app
    first = _insert(app, 10, 'Fan noisy')
    second = _insert(app, 11, 'Lights flicker')
    dean = _as(app, 'DEAN-A')
    admin = _as(app, 'ADMIN-A')
    token = get_csrf(admin.get('/admin/student-complaints').get_data(as_text=True))
    admin.post('/admin/student-complaints/bulk-status', data={
        '_csrf': token, 'scope': 'selected', 'status': 'resolved', 'complaint_ids': [str(first)]})
    assert _archived(app, first) == (True, 'resolved')
    assert _archived(app, second) == (False, 'pending')

    active = dean.get('/dean/student-complaints').get_data(as_text=True)
    archived = dean.get('/dean/student-complaints', query_string={'view': 'archived'}).get_data(as_text=True)
    assert 'Fan noisy' not in active and 'Lights flicker' in active
    assert 'Fan noisy' in archived and 'Lights flicker' not in archived


def test_excel_follows_the_selected_view(complaint_app):
    app = complaint_app
    _insert(app, 10, 'Still open complaint')
    done = _insert(app, 11, 'Finished complaint')
    admin = _as(app, 'ADMIN-A')
    token = get_csrf(admin.get('/admin/student-complaints').get_data(as_text=True))
    admin.post(f'/admin/student-complaints/{done}/status',
               data={'_csrf': token, 'prior_status': 'pending', 'status': 'resolved'})

    active_file = _excel_text(admin.get('/admin/student-complaints/export.xlsx'))
    archived_file = _excel_text(admin.get('/admin/student-complaints/export.xlsx',
                                          query_string={'view': 'archived'}))
    assert 'Still open complaint' in active_file and 'Finished complaint' not in active_file
    assert 'Finished complaint' in archived_file and 'Still open complaint' not in archived_file


def test_migration_adds_archive_column(complaint_app):
    with complaint_app.app_context():
        columns = [row['name'] for row in db.query('PRAGMA table_info(student_complaints)')]
    assert 'archived_at' in columns


def test_semester_archive_and_restore_follow_the_term_for_dean_and_admin(complaint_app):
    """Only the selected term moves, and resolution status stays independent."""
    from feedback_system import semester_lifecycle as lc
    from test_bulk_complaint_status import _as, _insert
    app = complaint_app
    in_term = _insert(app, 10, 'pending', 'Fan in the archived semester')       # CSE, sem 3, year 1
    _insert(app, 11, 'pending', 'Different semester stays active')              # filed below
    with app.app_context():
        db.execute('UPDATE student_complaints SET semester_id=2, timetable_id=2 WHERE id<>?',
                   (in_term,))
        lc.archive_terms(db.get_db(), [lc.term_token(1, 1, 1)], None, acknowledge_warnings=True)
    for who, url in (('DEAN-A', '/dean/student-complaints'), ('ADMIN-A', '/admin/student-complaints')):
        client = _as(app, who)
        active = client.get(url).get_data(as_text=True)
        archived = client.get(url, query_string={'view': 'archived'}).get_data(as_text=True)
        assert _archived(app, in_term) == (False, 'pending')
        assert 'Fan in the archived semester' not in active, who
        assert 'Fan in the archived semester' in archived, who
        assert 'Active (1)' in active and 'Archived (1)' in active
        params = dict(view='archived', semester=1, department=1, academic_year_id=1, q='FAN')
        assert 'Fan in the archived semester' in client.get(url, query_string=params).text
        assert 'Fan in the archived semester' in _excel_text(client.get(url + '/export.xlsx', query_string=params))
        assert 'Fan in the archived semester' not in client.get(url, query_string=dict(params, q='other')).text
        assert 'Fan in the archived semester' not in client.get(url, query_string=dict(params, academic_year_id=2)).text
        assert 'Different semester stays active' in active, who
    with app.app_context():
        assert db.query('SELECT COUNT(*) AS n FROM student_complaints', one=True)['n'] == 2
        lc.restore_term(db.get_db(), lc.term_token(1, 1, 1), None, 'Correct a timetable')
    for role in ('admin', 'dean'):
        client = _as(app, role.upper() + '-A')
        active = client.get(f'/{role}/student-complaints').text
        assert 'Fan in the archived semester' in active and 'Active (2)' in active


def test_previous_semester_archive_timestamps_do_not_hide_open_suggestions(complaint_app):
    from test_bulk_complaint_status import _insert
    app = complaint_app
    pending = _insert(app, 10, 'pending', 'Pending fan repair')
    ongoing = _insert(app, 11, 'in_progress', 'Ongoing lamp repair')
    with app.app_context():
        db.execute("UPDATE student_complaints SET archived_at='2025-01-01' WHERE id IN (?,?)",
                   (pending, ongoing))
    for who, url in (('DEAN-A', '/dean/student-complaints'), ('ADMIN-A', '/admin/student-complaints')):
        client = _as(app, who)
        active = client.get(url).get_data(as_text=True)
        archived = client.get(url, query_string={'view': 'archived'}).get_data(as_text=True)
        assert 'Active (2)' in active and 'Archived (0)' in active
        export = _excel_text(client.get(url + '/export.xlsx'))
        for text in ('Pending fan repair', 'Ongoing lamp repair'):
            assert text in active and text not in archived and text in export, who
    assert _archived(app, ongoing) == (True, 'in_progress')


def test_restore_keeps_resolved_archived_and_returns_in_progress(complaint_app):
    from feedback_system import semester_lifecycle as lc
    from test_bulk_complaint_status import _insert
    app = complaint_app
    ongoing = _insert(app, 10, 'in_progress', 'Ventilation 50% complete')
    resolved = _insert(app, 11, 'resolved', 'Repaired lights')
    token = lc.term_token(1, 1, 1)
    with app.app_context():
        db.execute("UPDATE student_complaints SET archived_at='2025-01-01' WHERE id=?", (resolved,))
        result = lc.archive_terms(db.get_db(), [token], None, acknowledge_warnings=True)
        assert result[0]['suggestions_archived'] == 1
    for role in ('admin', 'dean'):
        client = _as(app, role.upper() + '-A')
        url = f'/{role}/student-complaints'
        page = client.get(url, query_string={'view': 'archived', 'q': '%'}).text
        assert 'Ventilation 50% complete' in page and 'Repaired lights' not in page
        assert 'Archived (2)' in page
    with app.app_context():
        lc.restore_term(db.get_db(), token, None, 'Restore the term')
    assert _archived(app, ongoing) == (False, 'in_progress')
    assert _archived(app, resolved) == (True, 'resolved')
    for role in ('admin', 'dean'):
        client = _as(app, role.upper() + '-A')
        url = f'/{role}/student-complaints'
        assert 'Ventilation 50% complete' in client.get(url).text
        archived = client.get(url + '?view=archived').text
        assert 'Repaired lights' in archived and 'Ventilation 50% complete' not in archived
