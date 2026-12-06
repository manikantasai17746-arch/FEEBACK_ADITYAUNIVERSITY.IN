"""Directory provisioning and Microsoft-only first sign-in with synthetic users."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import Mock
import uuid

import pytest

from feedback_system import db, mailer, provision_students as provision, sso
from helpers import microsoft_claims
from test_student_microsoft_login import DOMAIN, MID, TENANT, _start, ms_env


@pytest.fixture
def roster(app, ms_env):
    with app.app_context():
        for roll in ('DIRECT01', 'DIRECT02'):
            db.execute("INSERT OR IGNORE INTO users(role,username,roll,name,password_hash) "
                       "VALUES('student',?,?,?,'unused')", (roll, roll, roll))
            db.execute("UPDATE users SET microsoft_identity=NULL, microsoft_provisioned_roll=NULL, "
                       "email=NULL, is_active=1 WHERE username=?", (roll,))
        return {row['roll']: row['id'] for row in db.query(
            "SELECT id,roll FROM users WHERE roll IN ('DIRECT01','DIRECT02')")}


def account(upn):
    if not upn.startswith('direct'):
        return None
    return dict(userPrincipalName=upn, userType='Member', accountEnabled=True,
                id=str(uuid.uuid5(uuid.NAMESPACE_URL, upn)))


def test_provisioned_first_login_on_shared_wifi(app, roster, monkeypatch):
    with app.app_context():
        batch = provision.preview(TENANT, account)
        assert sum(i['status'] == 'ready' for i in batch[1]) == 2
        assert db.query("SELECT microsoft_identity FROM users WHERE id=?",
                        (roster['DIRECT01'],), one=True)[0] is None
        with pytest.raises(provision.ProvisioningError):
            provision.apply_reviewed(batch, 'wrong')
        provision.apply_reviewed(provision.preview(TENANT, account), batch[2])
        again = provision.preview(TENANT, account)
        assert sum(i['status'] == 'verified' for i in again[1]) == 2
        provision.apply_reviewed(again, again[2])

    gate = Barrier(2)
    claims = {}
    monkeypatch.setattr(sso, 'fetch_claims', lambda provider, code, uri: claims[code])
    send = Mock(side_effect=AssertionError('Login must not send mail'))
    monkeypatch.setattr(mailer, 'send_email', send)

    def login(roll):
        browser = app.test_client()
        browser.environ_base['REMOTE_ADDR'] = '192.0.2.44'
        params = _start(browser)
        upn = roll.lower() + '@' + DOMAIN
        token = microsoft_claims('unrelated@example.invalid', params['nonce'][0], MID, TENANT)
        token['oid'] = account(upn)['id']
        claims[roll] = token
        gate.wait(timeout=20)
        result = browser.get('/student/sso/callback',
                             query_string={'state': params['state'][0], 'code': roll})
        assert result.location.endswith('/student/')
        assert browser.get('/student/').status_code == 200
        with browser.session_transaction() as session:
            assert session['uid'] == roster[roll]

    with ThreadPoolExecutor(2) as pool:
        list(pool.map(login, roster))
    send.assert_not_called()


@pytest.mark.parametrize('change', [{'userType': 'Guest'}, {'accountEnabled': False},
                                    {'userPrincipalName': 'different@' + DOMAIN}, {'id': 'bad'}])
def test_directory_mismatch_requires_review(app, roster, change):
    with app.app_context():
        batch = provision.preview(TENANT, lambda upn: {**account(upn), **change} if account(upn) else None)
        assert all(item['status'] == 'directory-review' for item in batch[1] if item['id'] in roster.values())


def test_duplicate_object_and_changed_roster_are_refused(app, roster):
    with app.app_context():
        oid = str(uuid.uuid4())
        duplicate = provision.preview(TENANT, lambda upn: dict(account(upn), id=oid) if account(upn) else None)
        assert all(item['status'] == 'conflict' for item in duplicate[1] if item['id'] in roster.values())
        batch = provision.preview(TENANT, account)
        db.execute('UPDATE users SET is_active=0 WHERE id=?', (roster['DIRECT02'],))
        with pytest.raises(provision.ProvisioningError):
            provision.apply_reviewed(batch, batch[2])
        assert db.query('SELECT microsoft_identity FROM users WHERE id=?',
                        (roster['DIRECT01'],), one=True)[0] is None


def test_exact_graph_lookup(monkeypatch, ms_env):
    monkeypatch.setenv('MS_PROVISION_CLIENT_ID', 'separate-test-client')
    monkeypatch.setenv('MS_PROVISION_CLIENT_SECRET', 'synthetic')
    upn = 'direct01@' + DOMAIN
    request = Mock(side_effect=[{'access_token': 'test-token'}, account(upn)])
    monkeypatch.setattr(provision, '_request', request)
    assert provision.directory_lookup(TENANT)(upn) == account(upn)
    token, user = [call.args[0] for call in request.call_args_list]
    assert token.full_url == f'https://login.microsoftonline.com/{TENANT}/oauth2/v2.0/token'
    assert user.full_url.startswith('https://graph.microsoft.com/v1.0/users/direct01%40adityauniversity.in?')
    assert user.get_header('Authorization') == 'Bearer test-token'


def test_existing_binding_requires_matching_directory_object(app, roster):
    with app.app_context():
        first = 'direct01@' + DOMAIN
        existing = TENANT + '/' + account(first)['id']
        replaced = TENANT + '/' + str(uuid.uuid4())
        for roll, identity in [('DIRECT01', existing), ('DIRECT02', replaced)]:
            db.execute('UPDATE users SET microsoft_identity=? WHERE id=?',
                       (identity, roster[roll]))
        batch = provision.preview(TENANT, account)
        provision.apply_reviewed(batch, batch[2])
        rows = db.query("SELECT roll, microsoft_identity, microsoft_provisioned_roll FROM users "
                        "WHERE roll IN ('DIRECT01','DIRECT02') ORDER BY roll")
        assert rows[0]['microsoft_provisioned_roll'] == 'DIRECT01'
        assert rows[1]['microsoft_provisioned_roll'] is None
        assert rows[1]['microsoft_identity'] == replaced


def test_cli_rechecks_preview_before_writing(app, roster, monkeypatch, capsys):
    import sys

    monkeypatch.setenv('DATABASE_URL', db.database_target(app))
    monkeypatch.setattr(provision, 'directory_lookup', lambda tenant: account)
    monkeypatch.setattr(sys, 'argv', ['provision_students'])
    provision.main()
    digest = capsys.readouterr().out.split('Review fingerprint ')[1].splitlines()[0]
    with app.app_context():
        assert db.query('SELECT microsoft_identity FROM users WHERE id=?',
                        (roster['DIRECT01'],), one=True)[0] is None
    monkeypatch.setattr(sys, 'argv', ['provision_students', '--apply', digest])
    provision.main()
    with app.app_context():
        row = db.query('SELECT microsoft_identity, microsoft_provisioned_roll FROM users WHERE id=?',
                       (roster['DIRECT01'],), one=True)
        assert row['microsoft_identity'] == TENANT + '/' + account('direct01@' + DOMAIN)['id']
        assert row['microsoft_provisioned_roll'] == 'DIRECT01'
