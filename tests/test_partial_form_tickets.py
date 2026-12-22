"""Mixed decisions must be visible per form and separated in HOD emails."""

import pytest

from feedback_system import db, mailer, services
from helpers import future_deadline, token_from
from test_deadline_and_pending import _row
from test_form_deadline_change import manager
from test_hod_feedback_main import _login_hod, _seed_hod
from test_semester_lifecycle import app, load, make_form


@pytest.fixture
def pending_setup(app):
    load(app, 3, '2025-26', [('T1', f'CS{i}', 'T1', 'R1') for i in range(3)])
    seed = _seed_hod(app)
    with app.app_context():
        db.execute("UPDATE users SET email='hod@example.test' WHERE id=?", (seed['hod_id'],))
        sessions = db.query('SELECT id FROM class_sessions ORDER BY id')
    ids = [make_form(app, s['id'], title=f'Class {i}') for i, s in enumerate(sessions)]
    return dict(fid=ids[0], ids=ids, hod=_login_hod(app.test_client()))


@pytest.mark.parametrize('action', ['close', 'deadline'])
def test_partial_decision(app, pending_setup, manager, monkeypatch, action):
    hod, ids = pending_setup['hod'], pending_setup['ids']
    first, second, last = ids
    sent = []
    monkeypatch.setattr(mailer, 'is_configured', lambda: False)
    response = hod.post('/hod/form-tickets/new', data={
        '_csrf': token_from(hod, '/hod/'), 'form_id': ids, 'action': action, 'reason': 'Schedule'})
    assert response.status_code == 302
    with app.app_context():
        tid = db.query('SELECT MIN(id) FROM form_tickets', one=True)[0]
    before = _row(app, last)
    monkeypatch.setattr(mailer, 'is_configured', lambda: True)
    def capture(to, subject, body, html, inline_images=None):
        assert to == 'hod@example.test'
        sent.append((subject, body, html, inline_images))
        return True
    monkeypatch.setattr(mailer, 'send_email', capture)
    deadline = future_deadline(14)
    response = manager.post(f'/dean/form-tickets/{tid}', data={
        '_csrf': token_from(manager, '/dean/form-tickets'), 'form_id': [first, second],
        'decision': 'approved', 'note': 'Reviewed', 'deadline_at': deadline})
    assert response.status_code == 302
    for client, role in ((hod, 'hod'), (manager, 'dean')):
        page = client.get(f'/{role}/form-tickets').text
        assert 'Partially approved (2 approved, 1 rejected)' in page
        for fid in ids:
            row = page.split(f'Form #{fid}</small>', 1)[1].split('</tr>', 1)[0]
            assert ('Rejected' if fid == last else 'Approved') in row
    assert len(sent) == 2
    for subject, text, html, images in sent:
        assert 'cid:dean-contact' in html and images[0][0] == 'dean-contact'
        assert 'Reviewed' in text and 'Reviewed' in html
        approved = 'approved' in subject
        assert approved or 'rejected' in subject
        for fid in ids:
            expected = (fid != last) == approved
            assert (f'Form #{fid} -' in text) == expected
            assert (f'Form #{fid}</span>' in html) == expected
    assert sum('approved' in subject for subject, _, _, _ in sent) == 1
    assert _row(app, last)['deadline_at'] == before['deadline_at']
    assert _row(app, last)['status'] == 'open'
    for fid in (first, second):
        if action == 'close':
            assert _row(app, fid)['status'] == 'closed'
        else:
            assert _row(app, fid)['deadline_at'] == services.parse_deadline_input(deadline)
