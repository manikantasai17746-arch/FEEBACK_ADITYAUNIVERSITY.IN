import pytest

from feedback_system import db, mailer, services
from helpers import future_deadline, token_from
from test_deadline_and_pending import pending_setup, _row, _sql  # noqa: F401
from test_form_deadline_change import manager  # noqa: F401


@pytest.fixture(autouse=True)
def admin_mail(monkeypatch):
    messages = []
    monkeypatch.setenv('DELETE_OTP_EMAIL', 'admin@outlook.com; ADMIN@outlook.com, invalid')
    monkeypatch.setattr(mailer, 'is_configured', lambda: True)
    monkeypatch.setattr(mailer, 'send_email', lambda *args: messages.append(args) is None)
    return messages


def _raise(app, setup, action, deadline=''):
    hod, fid = setup['hod'], setup['fid']
    url = f'/hod/forms/{fid}/ticket'
    data = {'_csrf': token_from(hod, '/hod/'), 'action': action,
            'deadline_at': deadline, 'reason': 'Extra time for students'}
    assert hod.post(url, data=data).status_code == 302
    with app.app_context():
        return db.query("SELECT id FROM form_tickets WHERE form_id=? AND status='pending'",
                        (fid,), one=True)['id']


def _decide(manager, tid, decision='approved'):
    return manager.post(f'/dean/form-tickets/{tid}', data={
        '_csrf': token_from(manager, '/dean/form-tickets'), 'decision': decision,
        'note': 'Reviewed today'})


def test_ticket_lifecycle(app, pending_setup, manager, admin_mail):
    fid, hod = pending_setup['fid'], pending_setup['hod']
    before = _row(app, fid)
    assert 'Raise ticket' in hod.get('/hod/').text
    new = future_deadline(18)
    tid = _raise(app, pending_setup, 'deadline', new)
    assert _row(app, fid)['deadline_at'] == before['deadline_at']
    assert 'Ticket pending' in hod.get('/hod/').text
    assert '1 pending' in manager.get('/dean/').text
    assert 'Extra time for students' in manager.get('/dean/form-tickets').text
    assert _raise(app, pending_setup, 'close') == tid
    assert len(admin_mail) == 1
    address, subject, body = admin_mail[0]
    assert address == 'admin@outlook.com' and f'#{tid}' in subject
    assert 'Change deadline' in subject and 'Extra time for students' in body
    assert services.format_deadline(services.parse_deadline_input(new)) in body
    assert _decide(manager, tid).status_code == 302
    assert _row(app, fid)['deadline_at'] == services.parse_deadline_input(new)
    assert _decide(manager, tid, 'rejected').status_code == 403
    assert 'Reviewed today' in hod.get('/hod/form-tickets').text
    tid = _raise(app, pending_setup, 'close')
    assert _row(app, fid)['status'] == 'open'
    assert _decide(manager, tid, 'rejected').status_code == 302
    assert _row(app, fid)['status'] == 'open'
    tid = _raise(app, pending_setup, 'close')
    assert _decide(manager, tid).status_code == 302
    assert _row(app, fid)['status'] == 'closed'
    tid = _raise(app, pending_setup, 'reopen', future_deadline(20))
    assert _decide(manager, tid).status_code == 302
    assert _row(app, fid)['status'] == 'open'


def test_invalid_stale_and_scope(app, pending_setup, manager):
    fid, hod = pending_setup['fid'], pending_setup['hod']
    url = f'/hod/forms/{fid}/ticket'
    assert hod.post(url, data={'action': 'close'}).status_code in (400, 403)
    for action in ('deadline', 'reopen', 'bogus'):
        response = hod.post(url, data={'_csrf': token_from(hod, '/hod/'), 'action': action,
                            'deadline_at': '2000-01-01T00:00', 'reason': 'Test'})
        assert response.status_code == 200
    tid = _raise(app, pending_setup, 'close')
    _sql(app, "UPDATE feedback_forms SET deadline_at='2040-01-01T01:00:00' WHERE id=?", (fid,))
    assert _decide(manager, tid).status_code == 302
    assert _row(app, fid)['status'] == 'open'
    _sql(app, 'UPDATE feedback_forms SET branch_id=(SELECT id FROM branches WHERE id<>? LIMIT 1) WHERE id=?',
         (_row(app, fid)['branch_id'], fid))
    assert hod.get(url).status_code == 403
    assert f'Form #{fid})' not in manager.get('/dean/form-tickets').text
    assert _decide(manager, tid).status_code == 403


def test_reopen_expired_requires_future_deadline_and_valid_form(app, pending_setup, manager):
    fid, hod = pending_setup['fid'], pending_setup['hod']
    expired = '2001-01-01T00:00:00'
    _sql(app, "UPDATE feedback_forms SET status='closed', deadline_at=? WHERE id=?", (expired, fid))
    page = hod.get(f'/hod/forms/{fid}/ticket').text
    assert 'Reopen form' in page and 'Close form' not in page
    new = future_deadline(30)
    tid = _raise(app, pending_setup, 'reopen', new)
    _sql(app, "UPDATE form_tickets SET proposed_deadline=? WHERE id=?", (expired, tid))
    assert _decide(manager, tid).status_code == 302
    assert _row(app, fid)['status'] == 'closed'
    _sql(app, "UPDATE form_tickets SET proposed_deadline=? WHERE id=?",
         (services.parse_deadline_input(new), tid))
    _sql(app, "UPDATE feedback_forms SET title='' WHERE id=?", (fid,))
    assert _decide(manager, tid).status_code == 302
    assert _row(app, fid)['deadline_at'] == expired
    _sql(app, "UPDATE feedback_forms SET title='Test', snapshot_teacher='Original' WHERE id=?", (fid,))
    assert _decide(manager, tid).status_code == 302
    result = _row(app, fid)
    assert result['status'] == 'open' and result['snapshot_teacher'] == 'Original'
    assert result['deadline_at'] == services.parse_deadline_input(new)


def test_mail_failure_keeps_ticket(app, pending_setup, monkeypatch):
    def fail(*args):
        raise OSError('unavailable')

    monkeypatch.setattr(mailer, 'send_email', fail)
    tid = _raise(app, pending_setup, 'close')
    assert tid and _row(app, pending_setup['fid'])['status'] == 'open'
