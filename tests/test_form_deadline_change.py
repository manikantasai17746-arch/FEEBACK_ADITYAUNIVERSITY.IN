"""Dean Form Management / Recent Forms: 'Change deadline' button and dialog."""
import re
import pytest

from feedback_system import services
from helpers import future_deadline, token_from
from test_deadline_and_pending import _row, _sql, pending_setup  # noqa: F401


@pytest.fixture()
def manager(app, pending_setup):
    from feedback_system import db
    from feedback_system.security import hash_password
    from helpers import login
    branch = _row(app, pending_setup['fid'])['branch_id']
    with app.app_context():
        code = 'DEANFORMS' + str(pending_setup['fid'])
        uid = db.insert_id("""INSERT INTO users(role, username, emp_code, name, password_hash,
                           is_active, onboarding_complete, email_verified)
                           VALUES('dean',?,?, 'Dean', ?,1,1,1)""", (code, code, hash_password('pass12345')))
        db.execute('INSERT INTO user_department_scopes(user_id,branch_id) VALUES(?,?)', (uid, branch))
    client = app.test_client()
    assert login(client, '/dean/login', {'emp_code': code, 'password': 'pass12345'}).status_code == 302
    return client


def _forms_row(html, fid):
    i = html.find('/dean/forms/%d/deadline' % fid)
    assert i != -1, 'Change deadline button not rendered for the form'
    return html[html.rfind('<tr', 0, i):html.find('</tr>', i)]


def test_row_shows_deadline_and_change_button(app, pending_setup, manager):
    fid = pending_setup['fid']
    _sql(app, "UPDATE feedback_forms SET deadline_at='2030-05-01T04:00:00' WHERE id=?", (fid,))
    html = manager.get('/dean/recent-forms').get_data(as_text=True)
    row = _forms_row(html, fid)
    assert '01 May 2030' in row and 'No deadline' not in row
    assert 'Change deadline' in row
    # 04:00 UTC is 09:30 college time (+05:30): the dialog is pre-filled with local time
    assert 'data-val="2030-05-01T09:30"' in row
    # the dialog has its own <form>, outside the table form (forms cannot nest)
    assert 'id="rfDlForm"' in html and 'name="deadline_at"' in html
    assert html.index('id="rfDlForm"') > html.index('id="rfForm"')
    assert html.index('id="rfDlForm"') > html.rindex('</form>', 0, html.index('id="rfDlForm"'))


def test_dean_can_change_deadline_from_dashboard(app, pending_setup, manager):
    fid = pending_setup['fid']
    tok = token_from(manager, '/dean/recent-forms')
    new_local = future_deadline(10)
    r = manager.post('/dean/forms/%d/deadline' % fid,
                 data={'_csrf': tok, 'deadline_at': new_local, 'next': '/dean/'})
    assert r.status_code == 302 and r.headers['Location'].endswith('/dean/recent-forms')
    assert _row(app, fid)['deadline_at'] == services.parse_deadline_input(new_local)
    # the new deadline is what the table now shows
    html = manager.get('/dean/recent-forms').get_data(as_text=True)
    assert re.search(r'data-val="%s"' % re.escape(new_local), _forms_row(html, fid))


def test_past_deadline_is_refused(app, pending_setup, manager):
    fid = pending_setup['fid']
    before = _row(app, fid)['deadline_at']
    tok = token_from(manager, '/dean/recent-forms')
    manager.post('/dean/forms/%d/deadline' % fid,
             data={'_csrf': tok, 'deadline_at': '2001-01-01T00:00', 'next': '/dean/'})
    assert _row(app, fid)['deadline_at'] == before


# ---------------------------------------------------------------- whole phase
def _phase_forms(app, admin, pending_setup):
    """Phase 1: open + draft + closed; Phase 2: draft; Phase 1 in ANOTHER department."""
    from helpers import make_form
    sid, base = pending_setup['sid'], pending_setup['fid']
    ids = {'open': base,
           'draft': make_form(admin, sid, title='Phase 1 draft'),
           'closed': make_form(admin, sid, title='Phase 1 closed'),
           'p2': make_form(admin, sid, title='Phase 2 draft'),
           'other': make_form(admin, sid, title='Phase 1 other dept')}
    with app.app_context():
        from feedback_system import db
        branch = db.query('SELECT branch_id FROM feedback_forms WHERE id=?', (base,), one=True)['branch_id']
        other_branch = db.query('SELECT id FROM branches WHERE id<>? LIMIT 1', (branch,), one=True)['id']
    for k in ('open', 'draft', 'closed', 'other'):
        _sql(app, "UPDATE feedback_forms SET phase='phase1' WHERE id=?", (ids[k],))
    _sql(app, "UPDATE feedback_forms SET phase='phase2' WHERE id=?", (ids['p2'],))
    _sql(app, "UPDATE feedback_forms SET status='closed' WHERE id=?", (ids['closed'],))
    _sql(app, "UPDATE feedback_forms SET branch_id=? WHERE id=?", (other_branch, ids['other']))
    return ids


def test_change_whole_phase_deadline(app, admin, pending_setup, manager):
    ids = _phase_forms(app, admin, pending_setup)
    before = {k: _row(app, v) for k, v in ids.items()}
    new_local = future_deadline(20)
    tok = token_from(manager, '/dean/recent-forms')
    r = manager.post(f"/dean/forms/{ids['open']}/deadline", follow_redirects=True,
                 data={'_csrf': tok, 'scope': 'phase', 'deadline_at': new_local, 'next': '/dean/'})
    want = services.parse_deadline_input(new_local)
    assert _row(app, ids['open'])['deadline_at'] == want            # published Phase 1: changed
    assert _row(app, ids['draft'])['deadline_at'] == want           # draft Phase 1: changed
    assert _row(app, ids['closed'])['deadline_at'] == want          # closed Phase 1: changed too
    assert _row(app, ids['p2'])['deadline_at'] == before['p2']['deadline_at']           # other phase
    assert _row(app, ids['other'])['deadline_at'] == before['other']['deadline_at']     # other department
    page = r.get_data(as_text=True)
    assert 'Updated ' in page and 'feedback form(s)' in page


def test_phase_change_refuses_past_deadline_and_bad_phase(app, admin, pending_setup, manager):
    ids = _phase_forms(app, admin, pending_setup)
    before = _row(app, ids['open'])['deadline_at']
    tok = token_from(manager, '/dean/recent-forms')
    manager.post(f"/dean/forms/{ids['open']}/deadline",
             data={'_csrf': tok, 'scope': 'phase', 'deadline_at': '2001-01-01T00:00', 'next': '/dean/'})
    assert _row(app, ids['open'])['deadline_at'] == before
    _sql(app, 'UPDATE feedback_forms SET phase=NULL WHERE id=?', (ids['open'],))
    r = manager.post(f"/dean/forms/{ids['open']}/deadline",
                 data={'_csrf': tok, 'scope': 'phase', 'deadline_at': future_deadline(5)})
    assert r.status_code == 400


def test_dialog_offers_current_and_phase_scope(app, admin, pending_setup, manager):
    ids = _phase_forms(app, admin, pending_setup)
    html = manager.get('/dean/recent-forms').get_data(as_text=True)
    assert 'This form only (current)' in html and 'name="scope" value="phase"' in html
    assert f"/dean/forms/{ids['open']}/deadline" in html
    row = _forms_row(html, ids['open'])
    assert 'data-phase="phase1"' in row and 'data-phase-label="Phase 1"' in row


def test_whole_phase_change_reopens_every_closed_form(app, admin, pending_setup, manager):
    ids = _phase_forms(app, admin, pending_setup)
    # Earlier tests leave forms on this session; they would block publishing as duplicates.
    _sql(app, "UPDATE feedback_forms SET is_deleted=1 WHERE id NOT IN (?,?)", (ids['open'], ids['closed']))
    _sql(app, "DELETE FROM form_sessions WHERE form_id=?", (ids['closed'],))
    _sql(app, "UPDATE feedback_forms SET status='closed', deadline_at='2020-01-01T10:00:00', "
              "closed_at='2020-01-01T10:00:30' WHERE id=?", (ids['open'],))
    _sql(app, "UPDATE feedback_forms SET deadline_at='2030-01-01T10:00:00', "
              "closed_at='2020-01-01T09:00:00' WHERE id=?", (ids['closed'],))
    new_local = future_deadline(20)
    tok = token_from(manager, '/dean/recent-forms')
    manager.post(f"/dean/forms/{ids['open']}/deadline",
                 data={'_csrf': tok, 'scope': 'phase', 'deadline_at': new_local})
    row = _row(app, ids['open'])
    assert row['deadline_at'] == services.parse_deadline_input(new_local) and row['status'] == 'open'
    closed = _row(app, ids['closed'])                          # closed by hand: included
    assert closed['deadline_at'] == services.parse_deadline_input(new_local)


def test_admin_can_change_an_expired_deadline(app, pending_setup):
    from helpers import login
    fid = pending_setup['fid']
    _sql(app, "UPDATE feedback_forms SET status='closed', deadline_at='2020-01-01T10:00:00' WHERE id=?", (fid,))
    _sql(app, "UPDATE feedback_forms SET is_deleted=1 WHERE id<>?", (fid,))
    client = app.test_client()
    login(client, '/admin/login', {'email': 'admin@college.edu', 'password': 'admin123'})
    new_local = future_deadline(8)
    r = client.post(f'/admin/forms/{fid}/deadline',
                    data={'_csrf': token_from(client, '/admin/forms'), 'deadline_at': new_local})
    assert r.status_code == 302
    row = _row(app, fid)
    assert row['status'] == 'open' and row['deadline_at'] == services.parse_deadline_input(new_local)


def test_whole_phase_change_reopens_a_form_closed_by_hand(app, admin, pending_setup, manager):
    fid = pending_setup['fid']
    _sql(app, "UPDATE feedback_forms SET is_deleted=1 WHERE id<>?", (fid,))
    _sql(app, "UPDATE feedback_forms SET phase='phase1', status='closed', "
              "deadline_at='2030-01-01T10:00:00', closed_at='2020-01-01T09:00:00' WHERE id=?", (fid,))
    tok = token_from(manager, '/dean/recent-forms')
    manager.post(f'/dean/forms/{fid}/deadline',
                 data={'_csrf': tok, 'scope': 'phase', 'deadline_at': future_deadline(12)})
    assert _row(app, fid)['status'] == 'open'
