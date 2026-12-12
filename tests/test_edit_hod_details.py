"""Dean and Admin can edit HOD details from the Edit pop-up."""
from feedback_system import db
from helpers import get_csrf
from test_dean_add_one_hod import _form
from test_dean_school_import import _dean_client, _setup
from test_photo_import_no_limit import _admin


def _hod_id(app, emp='SH010'):
    with app.app_context():
        return db.query('SELECT id FROM users WHERE emp_code=?', (emp,), one=True)['id']


def _edit(client, page, url, **over):
    data = {'_csrf': get_csrf(client.get(page).get_data(as_text=True)),
            'employee_id': 'SH010', 'full_name': 'Renamed Hod',
            'official_email': 'single@college.edu', 'designation': 'Professor',
            'department_codes': ['CSE']}
    data.update(over)
    return client.post(url, data=data)


def test_dean_edits_own_hod(monkeypatch):
    app = _setup(monkeypatch)
    dean = _dean_client(app, 'SD001')
    _form(dean)
    hid = _hod_id(app)
    r = _edit(dean, '/dean/hods', f'/dean/hods/{hid}/edit')
    assert r.status_code == 302
    with app.app_context():
        h = db.query('SELECT name, designation, email_verified FROM users WHERE id=?',
                     (hid,), one=True)
        assert h['name'] == 'Renamed Hod' and h['designation'] == 'Professor'


def test_email_change_asks_for_verification(monkeypatch):
    app = _setup(monkeypatch)
    dean = _dean_client(app, 'SD001')
    _form(dean)
    hid = _hod_id(app)
    with app.app_context():
        db.execute('UPDATE users SET email_verified=1, onboarding_complete=1 WHERE id=?', (hid,))
    _edit(dean, '/dean/hods', f'/dean/hods/{hid}/edit', official_email='new@college.edu')
    with app.app_context():
        h = db.query('SELECT email, email_verified, onboarding_complete FROM users WHERE id=?',
                     (hid,), one=True)
        assert h['email'] == 'new@college.edu'
        assert h['email_verified'] == 0 and h['onboarding_complete'] == 0


def test_duplicate_employee_id_is_rejected(monkeypatch):
    app = _setup(monkeypatch)
    dean = _dean_client(app, 'SD001')
    _form(dean)
    _form(dean, employee_id='SH011', official_email='second@college.edu')
    hid = _hod_id(app, 'SH011')
    _edit(dean, '/dean/hods', f'/dean/hods/{hid}/edit', employee_id='SH010',
          official_email='second@college.edu')
    with app.app_context():
        assert db.query('SELECT emp_code FROM users WHERE id=?', (hid,), one=True)['emp_code'] == 'SH011'


def test_dean_cannot_edit_hod_of_another_dean(monkeypatch):
    app = _setup(monkeypatch)
    dean = _dean_client(app, 'SD001')
    _form(dean)
    hid = _hod_id(app)
    other = _dean_client(app, 'SD002')
    r = _edit(other, '/dean/hods', f'/dean/hods/{hid}/edit', full_name='Hacked')
    assert r.status_code == 404
    with app.app_context():
        assert db.query('SELECT name FROM users WHERE id=?', (hid,), one=True)['name'] == 'Single Hod'


def test_at_least_one_department_required(monkeypatch):
    app = _setup(monkeypatch)
    dean = _dean_client(app, 'SD001')
    _form(dean)
    hid = _hod_id(app)
    _edit(dean, '/dean/hods', f'/dean/hods/{hid}/edit', department_codes=[], full_name='Nope')
    with app.app_context():
        assert db.query('SELECT name FROM users WHERE id=?', (hid,), one=True)['name'] == 'Single Hod'


def test_admin_edits_any_hod(monkeypatch):
    app = _setup(monkeypatch)
    dean = _dean_client(app, 'SD001')
    _form(dean)
    hid = _hod_id(app)
    admin = _admin(app)
    r = _edit(admin, '/admin/accounts/hod-dean', f'/admin/accounts/hod-dean/{hid}/edit',
              full_name='Admin Renamed')
    assert r.status_code == 302
    with app.app_context():
        assert db.query('SELECT name FROM users WHERE id=?', (hid,), one=True)['name'] == 'Admin Renamed'
    page = admin.get('/admin/accounts/hod-dean').get_data(as_text=True)
    assert 'data-hod-edit' in page and 'hodEditOverlay' in page
