"""Admin changes a teacher's Employee ID; only unused IDs are accepted."""
from feedback_system import db
from tests.helpers import login, token_from
from tests.test_hod_semester_import import _book, _hod, _send, app  # noqa: F401


def test_change_employee_id(app):
    _, hod = _hod(app)
    rows = [('T1', 'E1', 'R1'), ('T2', 'E2', 'R2')]
    assert _send(hod, _book({'CSE': rows})).status_code == 200
    admin = app.test_client()
    login(admin, '/admin/login', {'email': 'admin@college.edu', 'password': 'admin123'})

    def codes():
        with app.app_context():
            return {r[0]: r[1] for r in db.get_db().execute(
                "SELECT emp_code, username FROM users WHERE role='teacher'").fetchall()}

    with app.app_context():
        uid = db.get_db().execute("SELECT id FROM users WHERE emp_code='E1'").fetchone()[0]
    url = f'/admin/people/teachers/{uid}'

    def change(value):
        return admin.post(url + '/employee-id', data={
            '_csrf': token_from(admin, url), 'employee_id': value}, follow_redirects=True)

    assert b'already used' in change('e2').data
    assert set(codes()) >= {'E1', 'E2'}
    assert b'Employee ID changed' in change('E9').data
    assert codes()['E9'] == 'E9' and 'E1' not in codes()


def test_edit_name_and_id_on_photo_page(app):
    _, hod = _hod(app)
    rows = [('T1', 'E1', 'R1'), ('T2', 'E2', 'R2')]
    assert _send(hod, _book({'CSE': rows})).status_code == 200
    admin = app.test_client()
    login(admin, '/admin/login', {'email': 'admin@college.edu', 'password': 'admin123'})

    def save(code, new, name):
        page = f'/photos/manage/{code}'
        return admin.post(page + '/details', data={
            '_csrf': token_from(admin, page), 'employee_id': new, 'name': name},
            follow_redirects=True)

    def person(code):
        with app.app_context():
            row = db.get_db().execute('SELECT name FROM users WHERE emp_code=?', (code,)).fetchone()
            return row and row[0]

    before = person('E1')
    assert b'already used' in save('E1', 'E2', 'Changed').data
    assert person('E1') == before                          # refused: name untouched too
    assert b'Details saved' in save('E1', 'E7', 'New  Name').data
    assert person('E7') == 'New Name' and person('E1') is None
    open('/tmp/page.html', 'w').write(admin.get('/photos/manage/E7').get_data(as_text=True))
