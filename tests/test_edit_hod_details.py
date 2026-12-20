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

def test_pending_hod_password_delivery_and_retry(monkeypatch):
    from feedback_system import mailer
    from feedback_system.security import verify_password
    app = _setup(monkeypatch)
    dean = _dean_client(app, 'SD001')
    _form(dean)
    hid = _hod_id(app)
    url = f'/dean/hods/{hid}/edit'
    sent = []
    def capture(to, subject, text, html):
        sent.append((to, text.split('Temporary password: ')[1].splitlines()[0]))
        return len(sent) > 1
    monkeypatch.setattr(mailer, 'send_email', capture)
    def account():
        with app.app_context():
            return db.query('SELECT * FROM users WHERE id=?', (hid,), one=True)
    old = account()['password_hash']
    assert 'data-pending="1"' in dean.get('/dean/hods').get_data(as_text=True)
    _edit(dean, '/dean/hods', url, official_email=' Corrected@College.edu ')
    assert len(sent) == 1 and sent[0][0] == 'corrected@college.edu'
    assert account()['password_hash'] != old
    assert account()['must_change_password'] and not account()['email_verified']
    page = dean.get('/dean/hods').get_data(as_text=True)
    assert 'could not be sent' in page and sent[0][1] not in page
    _edit(dean, '/dean/hods', url, official_email='corrected@college.edu')
    assert len(sent) == 1
    admin = _admin(app)
    _edit(admin, '/admin/accounts/hod-dean', f'/admin/accounts/hod-dean/{hid}/edit',
          official_email='corrected@college.edu', resend_login='1')
    assert len(sent) == 2 and sent[1][0] == 'corrected@college.edu'
    assert verify_password(account()['password_hash'], sent[1][1])
    assert not verify_password(account()['password_hash'], sent[0][1])
    tok = get_csrf(admin.get('/photos/manage/SH010').get_data(as_text=True))
    admin.post('/photos/manage/SH010/email', data={'_csrf': tok, 'email': 'other@college.edu'})
    assert len(sent) == 3 and sent[2][0] == 'other@college.edu'
    assert verify_password(account()['password_hash'], sent[2][1])


def test_personal_password_preserved_before_email_verification(monkeypatch):
    from feedback_system import mailer
    app = _setup(monkeypatch)
    dean = _dean_client(app, 'SD001')
    _form(dean)
    hid = _hod_id(app)
    with app.app_context():
        db.execute('UPDATE users SET must_change_password=0 WHERE id=?', (hid,))
        old = db.query('SELECT password_hash FROM users WHERE id=?', (hid,), one=True)['password_hash']
    sent = []
    monkeypatch.setattr(mailer, 'send_email', lambda *args: sent.append(args))
    _edit(dean, '/dean/hods', f'/dean/hods/{hid}/edit', official_email='new@college.edu', resend_login='1')
    with app.app_context():
        h = db.query('SELECT * FROM users WHERE id=?', (hid,), one=True)
        assert h['email'] == 'new@college.edu' and h['password_hash'] == old and not sent
