"""HOD "Email pending students" button (synthetic data, no real mail)."""
import pytest

from feedback_system import db as db_module
from feedback_system import mailer
from helpers import login
from test_hod_department_progress import app, world  # noqa: F401  (fixtures)


@pytest.fixture
def outbox(monkeypatch):
    sent = []
    monkeypatch.delenv('MAIL_USER', raising=False)
    monkeypatch.setattr(mailer, 'send_email',
                        lambda to, *a, **k: sent.append(to) or True)
    return sent


def _post(app, client, query=''):
    with client.session_transaction() as s:
        token = s['token']
    return client.post('/hod/pending/remind' + query, data={'_csrf': token})


@pytest.fixture
def client(app, world):  # noqa: F811
    c = app.test_client()
    login(c, '/hod/login', {'emp_code': 'HODP', 'password': 'pass12345'})
    return c


def test_only_pending_students_in_scope_are_mailed(app, client, outbox):
    assert _post(app, client, '?pg_phase=phase2').status_code == 302
    assert sorted(outbox) == ['cs2@adityauniversity.in', 'me0@adityauniversity.in',
                              'me1@adityauniversity.in']


def test_department_filter(app, world, client, outbox):  # noqa: F811
    _post(app, client, f"?pg_phase=phase2&branch_id={world['MECH']}")
    assert sorted(outbox) == ['me0@adityauniversity.in', 'me1@adityauniversity.in']


def test_closed_forms_send_nothing(app, world, client, outbox):  # noqa: F811
    with app.app_context():
        db_module.execute("UPDATE feedback_forms SET status='closed'")
    try:
        _post(app, client, '?pg_phase=phase2')
        assert outbox == []
    finally:
        with app.app_context():
            db_module.execute("UPDATE feedback_forms SET status='open'")


def test_csrf_required(client, outbox):
    assert client.post('/hod/pending/remind').status_code != 302 or outbox == []
    assert outbox == []


def test_non_hod_cannot_send(app, world, outbox):  # noqa: F811
    c = app.test_client()
    c.post('/hod/pending/remind')
    assert outbox == []


def test_button_shown_to_hod(client):
    assert b'Email pending students' in client.get('/hod/pending').data


@pytest.mark.parametrize('change', ["status='closed'", "deadline_at='2000-01-01T00:00'"])
def test_button_hidden_when_forms_are_closed(app, client, change):
    with app.app_context():
        db_module.execute(f'UPDATE feedback_forms SET {change}')
    try:
        assert b'Email pending students' not in client.get('/hod/pending').data
    finally:
        with app.app_context():
            db_module.execute("UPDATE feedback_forms SET status='open', deadline_at=NULL")


def test_student_without_stored_email_gets_roll_address(app, world, client, outbox):  # noqa: F811
    with app.app_context():
        db_module.execute("UPDATE users SET email=NULL WHERE username='ME0'")
    try:
        _post(app, client, f"?pg_phase=phase2&branch_id={world['MECH']}")
        assert 'me0@adityauniversity.in' in outbox
    finally:
        with app.app_context():
            db_module.execute("UPDATE users SET email='me0@t.edu' WHERE username='ME0'")
