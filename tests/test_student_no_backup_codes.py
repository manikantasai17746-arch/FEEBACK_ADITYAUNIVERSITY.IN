from test_lost_device_mailbox_b2 import hash_password, PW, db
from test_authenticator_enroll_cp2 import _enroll, _sign_in, _post, sent  # noqa

def test_student_is_not_asked_to_save_backup_codes(app, client, sent):
    with app.app_context():
        db.execute("INSERT INTO users(role,username,roll,name,email,password_hash,is_active,onboarding_complete) "
                   "VALUES('student','ZZ02','ZZ02','Z','ZZ02@adityauniversity.in',?,1,1)", (hash_password(PW),))
        uid = db.query("SELECT id FROM users WHERE username='ZZ02'", one=True)['id']
    a = {'role': 'student', 'uid': uid, 'ident': 'ZZ02', 'pw': PW}
    try:
        _sign_in(client, a)
        secret, r = _enroll(client, app, a, sent)
        assert r.status_code == 302 and r.headers['Location'].endswith('/student/')
        page = client.get('/account/security').text
        assert '<strong>set up</strong>' in page and 'backup' not in page.lower()
        with app.app_context():
            assert not db.query('SELECT 1 FROM student_backup_codes WHERE user_id=?', (uid,))
    finally:
        with app.app_context():
            for t in ('student_backup_codes', 'student_authenticators', 'email_codes'):
                db.execute(f'DELETE FROM {t} WHERE user_id=?', (uid,))
