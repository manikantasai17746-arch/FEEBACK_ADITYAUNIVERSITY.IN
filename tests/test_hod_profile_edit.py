"""An HOD changes their own name and email from the Profile page."""
from feedback_system import db, mailer, verification
from helpers import get_csrf, login_as_test_user
from test_dean_add_one_hod import _form
from test_dean_school_import import _dean_client, _setup


def _hod(app, monkeypatch):
    sent = []
    monkeypatch.setattr(mailer, 'send_email', lambda to, s, b, h=None, *a, **k: sent.append((to, b)) or True)
    dean = _dean_client(app, 'SD001')
    _form(dean)
    with app.app_context():
        db.execute("UPDATE users SET must_change_password=0, onboarding_complete=1, "
                   "email_verified=1 WHERE emp_code='SH010'")
        uid = db.query("SELECT id FROM users WHERE emp_code='SH010'", one=True)['id']
    sent.clear()   # drop the account-created e-mail
    c = app.test_client()
    login_as_test_user(c, 'hod', 'SH010')
    return c, uid, sent


def _post(c, url, **data):
    tok = get_csrf(c.get('/profile').get_data(as_text=True))
    return c.post(url, data={'_csrf': tok, **data})


def test_name_only_change_is_saved_at_once(monkeypatch):
    app = _setup(monkeypatch)
    c, uid, sent = _hod(app, monkeypatch)
    _post(c, '/hod/profile/details', full_name='New Name', official_email='single@college.edu')
    with app.app_context():
        assert db.query('SELECT name FROM users WHERE id=?', (uid,), one=True)['name'] == 'New Name'
    assert not sent


def test_new_email_waits_for_code(monkeypatch):
    app = _setup(monkeypatch)
    c, uid, sent = _hod(app, monkeypatch)
    _post(c, '/hod/profile/details', full_name='Single Hod', official_email='fresh@college.edu')
    with app.app_context():
        assert db.query('SELECT email FROM users WHERE id=?', (uid,), one=True)['email'] == 'single@college.edu'
        assert verification.pending(uid, 'change_email')['email'] == 'fresh@college.edu'
    assert sent and sent[0][0] == 'fresh@college.edu'
    page = c.get('/profile').get_data(as_text=True)
    assert 'fresh@college.edu' in page and 'hpCode' in page


def test_correct_code_switches_email(monkeypatch):
    app = _setup(monkeypatch)
    c, uid, sent = _hod(app, monkeypatch)
    _post(c, '/hod/profile/details', full_name='Single Hod', official_email='fresh@college.edu')
    code = [w for w in sent[0][1].split() if w.isdigit() and len(w) == 6][0]
    _post(c, '/hod/profile/email/verify', code=code)
    with app.app_context():
        r = db.query('SELECT email, email_verified FROM users WHERE id=?', (uid,), one=True)
        assert r['email'] == 'fresh@college.edu' and r['email_verified'] == 1


def test_wrong_code_keeps_old_email(monkeypatch):
    app = _setup(monkeypatch)
    c, uid, sent = _hod(app, monkeypatch)
    _post(c, '/hod/profile/details', full_name='Single Hod', official_email='fresh@college.edu')
    _post(c, '/hod/profile/email/verify', code='000000')
    with app.app_context():
        assert db.query('SELECT email FROM users WHERE id=?', (uid,), one=True)['email'] == 'single@college.edu'


def test_email_used_by_someone_else_is_rejected(monkeypatch):
    app = _setup(monkeypatch)
    c, uid, sent = _hod(app, monkeypatch)
    _post(c, '/hod/profile/details', full_name='Single Hod', official_email='d1@college.edu')
    with app.app_context():
        assert not verification.pending(uid, 'change_email')
    assert not sent
