"""Admin sees and decides the form tickets of every department."""
import pytest

from feedback_system import db, mailer, services
from helpers import future_deadline, login, token_from
from test_deadline_and_pending import pending_setup, _row  # noqa: F401
from test_form_deadline_change import manager  # noqa: F401


@pytest.fixture(autouse=True)
def mail(monkeypatch):
    sent = []
    monkeypatch.setenv('DELETE_OTP_EMAIL', 'admin@outlook.com')
    monkeypatch.setattr(mailer, 'is_configured', lambda: True)
    monkeypatch.setattr(mailer, 'send_email', lambda *a, **k: sent.append(a) is None)
    return sent


def _raise(setup, action, reason='Extra time for students'):
    hod, fid = setup['hod'], setup['fid']
    r = hod.post(f'/hod/forms/{fid}/ticket', data={
        '_csrf': token_from(hod, '/hod/'), 'action': action, 'deadline_at': '', 'reason': reason})
    assert r.status_code == 302


def _pending_id(app, fid):
    with app.app_context():
        return db.query("SELECT id FROM form_tickets WHERE form_id=? AND status='pending'",
                        (fid,), one=True)['id']


def _decide(admin, app, tid, decision='approved', deadline=None):
    data = {'_csrf': token_from(admin, '/admin/form-tickets'), 'decision': decision,
            'note': 'Admin checked it'}
    if deadline:
        data['deadline_at'] = deadline
    if decision == 'approved':
        with app.app_context():
            data['form_id'] = [r['form_id'] for r in db.query(
                "SELECT form_id FROM form_tickets WHERE COALESCE(batch_id,id)=? AND status='pending'",
                (tid,))]
    return admin.post(f'/admin/form-tickets/{tid}', data=data)


def test_admin_sees_every_department_ticket_and_the_button(app, admin, pending_setup):
    _raise(pending_setup, 'close', 'Admin should see this')
    tid = _pending_id(app, pending_setup['fid'])
    page = admin.get('/admin/form-tickets')
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert f'#{tid}' in html and 'Admin should see this' in html
    assert 'Back to Feedback forms' in html and f'/admin/form-tickets/{tid}' in html
    assert 'Approve selected' in html
    forms = admin.get('/admin/forms').get_data(as_text=True)
    assert 'Form tickets (' in forms and '/admin/form-tickets' in forms


def test_admin_approves_close_and_hod_is_told(app, admin, pending_setup, mail):
    fid = pending_setup['fid']
    _raise(pending_setup, 'close')
    tid = _pending_id(app, fid)
    r = _decide(admin, app, tid)
    assert r.status_code == 302 and r.headers['Location'].endswith('/admin/form-tickets')
    assert _row(app, fid)['status'] == 'closed'
    with app.app_context():
        t = db.query('SELECT status, note FROM form_tickets WHERE id=?', (tid,), one=True)
    assert t['status'] == 'approved' and t['note'] == 'Admin checked it'
    assert any(m[1] == f'Ticket #{tid} approved: Close form' and 'Admin ' in m[2] for m in mail)
    assert 'Admin’s note' in pending_setup['hod'].get('/hod/form-tickets').get_data(as_text=True)


def test_admin_sets_new_deadline_for_a_reopen_request(app, admin, pending_setup):
    fid = pending_setup['fid']
    _raise(pending_setup, 'close'); assert _decide(admin, app, _pending_id(app, fid)).status_code == 302
    _raise(pending_setup, 'reopen')
    tid = _pending_id(app, fid)
    new = future_deadline(20)
    assert _decide(admin, app, tid, deadline=new).status_code == 302
    row = _row(app, fid)
    assert row['status'] == 'open' and row['deadline_at'] == services.parse_deadline_input(new)


def test_admin_can_reject_and_form_is_unchanged(app, admin, pending_setup):
    fid = pending_setup['fid']
    _raise(pending_setup, 'close')
    assert _decide(admin, app, _pending_id(app, fid), 'rejected').status_code == 302
    assert _row(app, fid)['status'] == 'open'


def test_dean_decision_is_not_open_to_other_roles_and_admin_page_is_admin_only(
        app, admin, pending_setup, manager):
    _raise(pending_setup, 'close')
    tid = _pending_id(app, pending_setup['fid'])
    assert manager.get('/admin/form-tickets').status_code == 403
    assert pending_setup['hod'].get('/admin/form-tickets').status_code == 403
    assert manager.post(f'/admin/form-tickets/{tid}', data={'decision': 'rejected'}).status_code in (400, 403)
    anon = app.test_client()
    assert anon.get('/admin/form-tickets').status_code == 302          # sent to the admin login


def test_dean_still_reviews_and_sees_admins_decision(app, admin, pending_setup, manager):
    fid = pending_setup['fid']
    _raise(pending_setup, 'close')
    tid = _pending_id(app, fid)
    assert 'Approve selected' in manager.get('/dean/form-tickets').get_data(as_text=True)
    _decide(admin, app, tid)
    html = manager.get('/dean/form-tickets').get_data(as_text=True)
    assert 'Admin’s note' in html and 'Approved' in html
