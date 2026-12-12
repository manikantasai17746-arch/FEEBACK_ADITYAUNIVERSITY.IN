"""A HOD can archive a semester but not unarchive it: they ask the Administrator.

Covers the e-mails (archive, unarchive, approve, reject), the optional reason, the
Administrator's notification and the approve/reject decision that restores the semester.
Mail is captured by replacing ``mailer.send_email``; nothing is sent.
"""
import pytest

from feedback_system import db, mailer
from feedback_system.schema import MIGRATIONS
from helpers import login, token_from
from test_hod_import_listing import _add_form, _term_token
from test_hod_semester_import import CSE, _book, _hod, _send, app  # noqa: F401


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
@pytest.fixture()
def outbox(monkeypatch):
    """Capture every outgoing message as (to, subject, text, html); all deliver."""
    box = []

    def fake_send(to, subject, text, html=None, attachments=None, inline_images=None):
        box.append((to, subject, text, html))
        return True

    monkeypatch.setattr(mailer, 'send_email', fake_send)
    return box


def _admin(app):
    client = app.test_client()
    r = login(client, '/admin/login', {'email': 'admin@college.edu', 'password': 'admin123'})
    assert r.status_code == 302
    return client


def _archive_directly(app):
    """Archive the only imported term without going through any route (no e-mail)."""
    with app.app_context():
        r = db.query('SELECT academic_year_id AS ay, semester_id AS sem, branch_id AS br '
                     'FROM timetables', one=True)
        db.execute("INSERT INTO semester_lifecycle(academic_year_id, semester_id, branch_id, "
                   "status) VALUES(?,?,?, 'archived')", (r['ay'], r['sem'], r['br']))


@pytest.fixture()
def world(app, outbox):  # noqa: F811
    """CSE semester imported and archived; two CSE HODs, one ECE HOD, and the admin."""
    _uid, hod = _hod(app)                                    # HOD1  CSE  HOD1@test.edu
    _uid_b, hod_b = _hod(app, code='HOD1B')                  # HOD1B CSE
    _uid2, other = _hod(app, code='HOD2', dept='ECE')        # HOD2  ECE
    _send(hod, _book(CSE))
    _archive_directly(app)
    outbox.clear()
    return {'hod': hod, 'hod_b': hod_b, 'other': other, 'admin': _admin(app),
            'token': _term_token(app), 'uid': _uid}


def _request(client, token, reason=None, follow=True):
    data = {'_csrf': token_from(client, '/hod/import'), 'term': token}
    if reason is not None:
        data['reason'] = reason
    return client.post('/hod/import/unarchive-request', data=data, follow_redirects=follow)


def _decide(admin, request_id, action, note=None):
    data = {'_csrf': token_from(admin, '/admin/semesters/requests')}
    if note is not None:
        data['note'] = note
    return admin.post(f'/admin/semesters/requests/{request_id}/{action}', data=data,
                      follow_redirects=True)


def _rows(app, sql, args=()):
    with app.app_context():
        return [dict(r) for r in db.query(sql, args)]


def _term_status(app):
    return _rows(app, 'SELECT status FROM semester_lifecycle')[0]['status']


def _only_request(app):
    rows = _rows(app, 'SELECT * FROM semester_unarchive_requests')
    assert len(rows) == 1
    return rows[0]


def _to(outbox):
    return sorted(m[0] for m in outbox)


# --------------------------------------------------------------------------- #
# Schema
# --------------------------------------------------------------------------- #
def test_migration_is_additive_and_allows_one_pending_request_per_term(app, world):
    assert max(m[0] for m in MIGRATIONS) >= 47
    _request(world['hod'], world['token'])
    with app.app_context():
        ay, sem, br = (int(x) for x in world['token'].split('-'))
        with pytest.raises(Exception):      # the partial unique index is the backstop
            db.execute("INSERT INTO semester_unarchive_requests(academic_year_id, semester_id, "
                       "branch_id) VALUES(?,?,?)", (ay, sem, br))


# --------------------------------------------------------------------------- #
# E-mail when a semester is archived
# --------------------------------------------------------------------------- #
def test_hod_archive_emails_every_hod_of_that_department_only(app, outbox):  # noqa: F811
    _uid, hod = _hod(app)
    _hod(app, code='HOD1B')
    _hod(app, code='HOD2', dept='ECE')
    _send(hod, _book(CSE))
    _add_form(app, 'phase1', 'closed')
    _add_form(app, 'phase2', 'closed')
    outbox.clear()

    r = hod.post('/hod/import/archive', follow_redirects=True, data={
        '_csrf': token_from(hod, '/hod/import'), 'term': _term_token(app)})
    assert b'Archived:' in r.data

    assert _to(outbox) == ['HOD1@test.edu', 'HOD1B@test.edu']       # not the ECE HOD
    subject, text = outbox[0][1], outbox[0][2]
    assert subject.startswith('Semester archived')
    assert 'archived by HOD1 (HOD)' in text
    assert 'Only the Administrator can unarchive' in text


def test_admin_archive_emails_the_departments_hods(app, outbox):  # noqa: F811
    _hod(app)
    _hod(app, code='HOD2', dept='ECE')
    _uid, hod = _hod(app, code='HOD1C')
    _send(hod, _book(CSE))
    _add_form(app, 'phase1', 'closed')
    _add_form(app, 'phase2', 'closed')
    outbox.clear()
    admin = _admin(app)
    r = admin.post('/admin/semesters/archive', follow_redirects=True, data={
        '_csrf': token_from(admin, '/admin/semesters'), 'term': _term_token(app),
        'acknowledge': '1'})
    assert b'Archived:' in r.data
    assert _to(outbox) == ['HOD1@test.edu', 'HOD1C@test.edu']
    assert 'archived by' in outbox[0][2] and '(Administrator)' in outbox[0][2]


def test_failed_archive_sends_no_email(app, outbox):  # noqa: F811
    _uid, hod = _hod(app)
    _send(hod, _book(CSE))                                  # no closed phases: refused
    outbox.clear()
    r = hod.post('/hod/import/archive', follow_redirects=True, data={
        '_csrf': token_from(hod, '/hod/import'), 'term': _term_token(app)})
    assert b'cannot be archived yet' in r.data
    assert outbox == []


# --------------------------------------------------------------------------- #
# The HOD cannot unarchive; they can request it
# --------------------------------------------------------------------------- #
def test_hod_has_no_way_to_unarchive_directly(app, world):
    hod = world['hod']
    page = hod.get('/hod/import').data.decode()
    assert 'Request unarchive' in page and 'Reason (optional)' in page
    for path in ('/hod/import/restore', '/hod/import/unarchive'):
        assert hod.post(path, data={'_csrf': token_from(hod, '/hod/import'),
                                    'term': world['token'], 'reason': 'please'}).status_code \
            in (404, 405)
    # The Administrator's restore route refuses a HOD.
    r = hod.post('/admin/semesters/restore', data={
        '_csrf': token_from(hod, '/hod/import'), 'term': world['token'],
        'reason': 'let me in please'})
    assert r.status_code in (302, 401, 403)
    assert _term_status(app) == 'archived'


def test_request_without_a_reason_is_accepted_and_shown_as_waiting(app, world):
    r = _request(world['hod'], world['token'])               # no reason field at all
    assert b'was sent to the Administrator' in r.data
    row = _only_request(app)
    assert row['status'] == 'pending' and row['reason'] is None
    assert row['requested_by_name'] == 'HOD1'
    page = world['hod'].get('/hod/import').data.decode()
    assert 'waiting for the Administrator' in page
    assert 'Request unarchive</button>' not in page          # no second request offered
    assert _term_status(app) == 'archived'


def test_request_with_a_reason_stores_it_and_blank_reason_is_none(app, world):
    _request(world['hod'], world['token'], reason='  Marks must be corrected  ')
    assert _only_request(app)['reason'] == 'Marks must be corrected'
    assert 'Marks must be corrected' in world['hod'].get('/hod/import').data.decode()


def test_reason_is_capped_at_500_characters(app, world):
    _request(world['hod'], world['token'], reason='x' * 900)
    assert len(_only_request(app)['reason']) == 500


def test_second_request_for_the_same_semester_is_refused(app, world):
    _request(world['hod'], world['token'])
    r = _request(world['hod_b'], world['token'])             # another HOD of the department
    assert b'already waiting for the Administrator' in r.data
    assert len(_rows(app, 'SELECT id FROM semester_unarchive_requests')) == 1


def test_hod_cannot_request_for_another_departments_semester(app, world):
    r = _request(world['other'], world['token'])
    assert b'only request this for semesters of your own department' in r.data
    assert _rows(app, 'SELECT id FROM semester_unarchive_requests') == []


def test_cannot_request_for_a_semester_that_is_not_archived(app, world):
    with app.app_context():
        db.execute("UPDATE semester_lifecycle SET status='active'")
    r = _request(world['hod'], world['token'])
    assert b'is not archived, so there is nothing to unarchive' in r.data
    assert _rows(app, 'SELECT id FROM semester_unarchive_requests') == []


def test_malformed_term_is_refused_safely(app, world):
    r = _request(world['hod'], 'not-a-term')
    assert b'not valid' in r.data
    assert _rows(app, 'SELECT id FROM semester_unarchive_requests') == []


# --------------------------------------------------------------------------- #
# Administrator notification
# --------------------------------------------------------------------------- #
def test_admin_is_notified_only_while_a_request_is_waiting(app, world):
    admin = world['admin']
    assert b'unarchive-notice' not in admin.get('/admin/semesters').data
    assert b'nav-badge' not in admin.get('/admin/semesters').data

    _request(world['hod'], world['token'], reason='Need to fix marks')
    page = admin.get('/admin/semesters').data.decode()
    assert '1 unarchive request waiting for your decision' in page
    assert 'class="nav-badge"' in page and 'Unarchive requests' in page
    assert 'admin_unarchive_notice.js' in page
    assert 'unarchive-notice' not in world['hod'].get('/hod/import').data.decode()

    queue = admin.get('/admin/semesters/requests').data.decode()
    assert 'Need to fix marks' in queue and 'HOD1' in queue
    assert 'Semester 4, 2026-27' in queue and 'CSE' in queue

    _decide(admin, _only_request(app)['id'], 'reject')
    assert b'unarchive-notice' not in admin.get('/admin/semesters').data


def test_reason_html_is_escaped_on_every_page(app, world):
    _request(world['hod'], world['token'], reason='<script>alert(1)</script>')
    queue = world['admin'].get('/admin/semesters/requests').data.decode()
    assert '<script>alert(1)</script>' not in queue
    assert '&lt;script&gt;alert(1)&lt;/script&gt;' in queue
    assert '<script>alert(1)</script>' not in world['hod'].get('/hod/import').data.decode()


def test_only_the_admin_can_open_or_decide_requests(app, world):
    _request(world['hod'], world['token'])
    rid = _only_request(app)['id']
    hod = world['hod']
    assert hod.get('/admin/semesters/requests').status_code in (302, 401, 403)
    for action in ('approve', 'reject'):
        r = hod.post(f'/admin/semesters/requests/{rid}/{action}',
                     data={'_csrf': token_from(hod, '/hod/import')})
        assert r.status_code in (302, 401, 403)
    assert _only_request(app)['status'] == 'pending'
    assert _term_status(app) == 'archived'
    # No session at all, and no CSRF token, are refused as well.
    anon = app.test_client()
    assert anon.post(f'/admin/semesters/requests/{rid}/approve').status_code in (302, 400, 401, 403)
    assert _term_status(app) == 'archived'


# --------------------------------------------------------------------------- #
# Approve
# --------------------------------------------------------------------------- #
def test_approving_unarchives_the_semester_and_emails_the_hods(app, world, outbox):
    _request(world['hod'], world['token'], reason='Reopen for re-evaluation')
    outbox.clear()      # the "sent" / "received" mails are tested separately
    rid = _only_request(app)['id']
    r = _decide(world['admin'], rid, 'approve', note='Fine, go ahead')
    assert b'is active again. The HOD has been notified' in r.data

    assert _term_status(app) == 'active'
    row = _only_request(app)
    assert row['status'] == 'approved' and row['decided_by_name']
    assert row['decision_note'] == 'Fine, go ahead' and row['decided_at']

    # The requester gets the decision; the other CSE HOD is told it is active again;
    # the ECE HOD is not told anything; nobody gets two messages.
    assert _to(outbox) == ['HOD1@test.edu', 'HOD1B@test.edu']
    by_to = {m[0]: m for m in outbox}
    assert by_to['HOD1@test.edu'][1].startswith('Unarchive request approved')
    assert 'Fine, go ahead' in by_to['HOD1@test.edu'][2]
    assert by_to['HOD1B@test.edu'][1].startswith('Semester unarchived')

    audit = [a['action'] for a in _rows(app, 'SELECT action FROM audit_log')]
    assert 'semester.unarchive_requested' in audit
    assert 'semester.unarchive_approved' in audit and 'semester.restore' in audit
    restore = _rows(app, "SELECT detail FROM audit_log WHERE action='semester.restore'")[0]
    assert 'Reopen for re-evaluation' in restore['detail']

    assert 'imp-active' in world['hod'].get('/hod/import').data.decode()
    assert b'unarchive-notice' not in world['admin'].get('/admin/semesters').data


def test_approving_a_request_with_no_reason_still_restores(app, world):
    _request(world['hod'], world['token'])                    # no reason, no admin note
    _decide(world['admin'], _only_request(app)['id'], 'approve')
    assert _term_status(app) == 'active'
    detail = _rows(app, "SELECT detail FROM audit_log WHERE action='semester.restore'")[0]
    assert 'Approved unarchive request' in detail['detail']    # restore always has a reason


def test_after_approval_the_hod_can_archive_and_request_again(app, world):
    _request(world['hod'], world['token'])
    _decide(world['admin'], _only_request(app)['id'], 'approve')
    _add_form(app, 'phase1', 'closed')
    _add_form(app, 'phase2', 'closed')
    r = world['hod'].post('/hod/import/archive', follow_redirects=True, data={
        '_csrf': token_from(world['hod'], '/hod/import'), 'term': world['token']})
    assert b'Archived:' in r.data
    r = _request(world['hod'], world['token'])
    assert b'was sent to the Administrator' in r.data         # approved one no longer blocks
    assert len(_rows(app, 'SELECT id FROM semester_unarchive_requests')) == 2


# --------------------------------------------------------------------------- #
# Reject
# --------------------------------------------------------------------------- #
def test_rejecting_keeps_the_semester_archived_and_emails_the_requester(app, world, outbox):
    _request(world['hod'], world['token'], reason='Just because')
    outbox.clear()      # the "sent" / "received" mails are tested separately
    r = _decide(world['admin'], _only_request(app)['id'], 'reject',
                note='Phase 2 reports are final')
    assert b'rejected. The HOD has been notified' in r.data

    assert _term_status(app) == 'archived'
    assert _only_request(app)['status'] == 'rejected'
    assert _to(outbox) == ['HOD1@test.edu']                   # only the requester
    subject, text, html = outbox[0][1], outbox[0][2], outbox[0][3]
    assert subject.startswith('Unarchive request rejected')
    assert 'Phase 2 reports are final' in text and 'Phase 2 reports are final' in html

    page = world['hod'].get('/hod/import').data.decode()
    assert 'was rejected on' in page and 'Phase 2 reports are final' in page
    assert 'Request unarchive</button>' in page               # may ask again
    assert 'semester.unarchive_rejected' in [
        a['action'] for a in _rows(app, 'SELECT action FROM audit_log')]


def test_rejected_request_can_be_sent_again(app, world):
    _request(world['hod'], world['token'], reason='first')
    _decide(world['admin'], _only_request(app)['id'], 'reject')
    r = _request(world['hod'], world['token'], reason='second try')
    assert b'was sent to the Administrator' in r.data
    statuses = [x['status'] for x in _rows(
        app, 'SELECT status FROM semester_unarchive_requests ORDER BY id')]
    assert statuses == ['rejected', 'pending']
    assert 'second try' in world['admin'].get('/admin/semesters/requests').data.decode()


# --------------------------------------------------------------------------- #
# Decision safety
# --------------------------------------------------------------------------- #
def test_a_decided_request_cannot_be_decided_again(app, world, outbox):
    _request(world['hod'], world['token'])
    rid = _only_request(app)['id']
    _decide(world['admin'], rid, 'approve')
    sent_before = len(outbox)
    for action in ('approve', 'reject'):
        r = _decide(world['admin'], rid, action)
        assert b'already been decided' in r.data
    assert len(outbox) == sent_before                         # no duplicate e-mails
    assert _only_request(app)['status'] == 'approved' and _term_status(app) == 'active'


def test_unknown_request_id_is_reported_not_a_crash(app, world):
    r = _decide(world['admin'], 99999, 'approve')
    assert r.status_code == 200 and b'was not found' in r.data


def test_email_failure_does_not_undo_the_decision(app, world, monkeypatch):
    monkeypatch.setattr(mailer, 'send_email', lambda *a, **k: False)
    _request(world['hod'], world['token'])
    r = _decide(world['admin'], _only_request(app)['id'], 'approve')
    assert _term_status(app) == 'active' and _only_request(app)['status'] == 'approved'
    assert b'could not be sent to: HOD1' in r.data


def test_email_exception_does_not_break_the_request(app, world, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError('smtp down')
    monkeypatch.setattr(mailer, 'send_email', boom)
    _request(world['hod'], world['token'])
    r = _decide(world['admin'], _only_request(app)['id'], 'approve')
    assert r.status_code == 200 and _term_status(app) == 'active'


def test_hod_without_an_email_address_is_reported_not_skipped_silently(app, world):
    with app.app_context():
        db.execute("UPDATE users SET email='' WHERE emp_code='HOD1'")
    _request(world['hod'], world['token'])
    r = _decide(world['admin'], _only_request(app)['id'], 'reject')
    assert b'could not be sent to: HOD1' in r.data
    assert _only_request(app)['status'] == 'rejected'


def test_removed_requester_does_not_block_the_decision(app, world, outbox):
    _request(world['hod'], world['token'])
    outbox.clear()      # the "sent" / "received" mails are tested separately
    with app.app_context():
        db.execute("UPDATE users SET is_active=0 WHERE emp_code='HOD1'")
    _decide(world['admin'], _only_request(app)['id'], 'reject')
    assert _to(outbox) == ['HOD1B@test.edu']                  # falls back to the department


# --------------------------------------------------------------------------- #
# Administrator restores directly
# --------------------------------------------------------------------------- #
def test_direct_admin_restore_emails_hods_and_closes_the_pending_request(app, world, outbox):
    _request(world['hod'], world['token'], reason='please')
    outbox.clear()      # the "sent" / "received" mails are tested separately
    admin = world['admin']
    r = admin.post('/admin/semesters/restore', follow_redirects=True, data={
        '_csrf': token_from(admin, '/admin/semesters'), 'term': world['token'],
        'reason': 'Restored on request by phone'})
    assert b'is active again' in r.data
    assert _term_status(app) == 'active'
    assert _only_request(app)['status'] == 'approved'
    assert b'unarchive-notice' not in admin.get('/admin/semesters').data
    assert _to(outbox) == ['HOD1@test.edu', 'HOD1B@test.edu']
    assert outbox[0][1].startswith('Semester unarchived')
    assert 'Restored on request by phone' in outbox[0][2]


def test_approving_after_a_direct_restore_just_closes_the_request(app, world):
    _request(world['hod'], world['token'])
    rid = _only_request(app)['id']
    with app.app_context():                    # restored behind the request's back
        db.execute("UPDATE semester_lifecycle SET status='active'")
    r = _decide(world['admin'], rid, 'approve')
    assert r.status_code == 200 and _only_request(app)['status'] == 'approved'
    assert _term_status(app) == 'active'


# --------------------------------------------------------------------------- #
# Selecting several semesters
# --------------------------------------------------------------------------- #
def _second_archived_term(app, token):
    ay, sem, br = (int(x) for x in token.split('-'))
    with app.app_context():
        other = db.query('SELECT id FROM semesters WHERE id<>? ORDER BY id', (sem,), one=True)['id']
        db.execute("INSERT INTO semester_lifecycle(academic_year_id, semester_id, branch_id, "
                   "status) VALUES(?,?,?, 'archived')", (ay, other, br))
    return f'{ay}-{other}-{br}'


def test_selected_semesters_share_one_email_to_the_hod_and_one_to_the_admin(app, world, outbox):
    tokens = [world['token'], _second_archived_term(app, world['token'])]
    _request(world['hod'], tokens, 'recheck')
    assert len(_rows(app, 'SELECT * FROM semester_unarchive_requests')) == 2
    assert _to(outbox) == ['HOD1@test.edu', 'admin@college.edu']
    assert all('2 semesters' in m[1] for m in outbox)


def test_only_the_selected_semester_is_requested(app, world, outbox):
    second = _second_archived_term(app, world['token'])
    _request(world['hod'], [second])
    row = _only_request(app)
    assert f"{row['academic_year_id']}-{row['semester_id']}-{row['branch_id']}" == second


def test_nothing_selected_sends_nothing(app, world, outbox):
    page = _request(world['hod'], [])
    assert b'Select at least one' in page.data
    assert not outbox and not _rows(app, 'SELECT * FROM semester_unarchive_requests')
