import re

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
    monkeypatch.setattr(mailer, 'send_email', lambda *args, **kwargs: messages.append(args) is None)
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


def _ticket_mails(sent):
    """Only the ticket notifications to admin and Dean; HOD decision mails are separate."""
    return [m for m in sent if m[1].startswith('Form ticket')]


def _decide(manager, tid, decision='approved', deadline=None):
    data = {'_csrf': token_from(manager, '/dean/form-tickets'), 'decision': decision,
            'note': 'Reviewed today'}
    if deadline:
        data['deadline_at'] = deadline  # reopen approvals carry the Dean's new deadline
    if decision == 'approved':
        # The review card checks every form by default; tests approve the whole batch.
        with manager.application.app_context():
            data['form_id'] = [r['form_id'] for r in db.query(
                "SELECT form_id FROM form_tickets WHERE COALESCE(batch_id,id)=? AND status='pending'",
                (tid,))]
    return manager.post(f'/dean/form-tickets/{tid}', data=data)


def _badge_count(html):
    badge = re.search(r'class="ticket-count"[^>]*>([0-9]+)</span>', html)
    return int(badge.group(1)) if badge else 0


def test_ticket_lifecycle(app, pending_setup, manager, admin_mail):
    fid, hod = pending_setup['fid'], pending_setup['hod']
    before = _row(app, fid)
    initial = _badge_count(manager.get('/dean/').text)
    assert 'Raise ticket' in hod.get('/hod/').text
    new = future_deadline(18)
    tid = _raise(app, pending_setup, 'deadline', new)
    assert _row(app, fid)['deadline_at'] == before['deadline_at']
    assert 'Ticket pending' in hod.get('/hod/').text
    recent = manager.get('/dean/recent-forms').text
    assert f'{initial + 1} pending' in recent
    assert _badge_count(recent) == initial + 1
    assert 'Extra time for students' in manager.get('/dean/form-tickets').text
    assert _raise(app, pending_setup, 'close') == tid
    assert len(_ticket_mails(admin_mail)) == 1
    address, subject, body = admin_mail[0]
    assert address == 'admin@outlook.com' and f'#{tid}' in subject
    assert 'Change deadline' in subject and 'Extra time for students' in body
    assert services.format_deadline(before['deadline_at']) in body
    assert 'Requested deadline' not in body
    assert _decide(manager, tid, deadline=new).status_code == 302
    assert _row(app, fid)['deadline_at'] == services.parse_deadline_input(new)
    overview = manager.get('/dean/').text
    assert _badge_count(overview) == initial
    if not initial:
        assert 'class="ticket-count"' not in overview
    assert _decide(manager, tid, 'rejected').status_code == 403
    assert 'Reviewed today' in hod.get('/hod/form-tickets').text
    tid = _raise(app, pending_setup, 'close')
    assert _row(app, fid)['status'] == 'open'
    assert _decide(manager, tid, 'rejected').status_code == 302
    assert _row(app, fid)['status'] == 'open'
    tid = _raise(app, pending_setup, 'close')
    assert _decide(manager, tid).status_code == 302
    assert _row(app, fid)['status'] == 'closed'
    tid = _raise(app, pending_setup, 'reopen')
    assert _decide(manager, tid, deadline=future_deadline(20)).status_code == 302
    assert _row(app, fid)['status'] == 'open'


def test_invalid_stale_and_scope(app, pending_setup, manager):
    fid, hod = pending_setup['fid'], pending_setup['hod']
    url = f'/hod/forms/{fid}/ticket'
    assert hod.post(url, data={'action': 'close'}).status_code in (400, 403)
    for action in ('reopen', 'bogus'):  # a deadline request is valid; the Dean sets the date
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
    expired = '2001-01-01T00:00'
    _sql(app, "UPDATE feedback_forms SET status='closed', deadline_at=? WHERE id=?",
         (services.parse_deadline_input(expired), fid))
    page = hod.get(f'/hod/forms/{fid}/ticket').text
    assert 'Reopen form' in page and 'Close form' not in page
    new = future_deadline(30)
    tid = _raise(app, pending_setup, 'reopen')  # the HOD sends no deadline for a reopen
    # The Dean's approval with an expired deadline is refused.
    assert _decide(manager, tid, deadline=expired).status_code == 302
    assert _row(app, fid)['status'] == 'closed'
    _sql(app, "UPDATE feedback_forms SET title='Test', snapshot_teacher='Original' WHERE id=?", (fid,))
    assert _decide(manager, tid, deadline=new).status_code == 302
    result = _row(app, fid)
    assert result['status'] == 'open' and result['snapshot_teacher'] == 'Original'
    assert result['deadline_at'] == services.parse_deadline_input(new)


def test_mail_failure_keeps_ticket(app, pending_setup, monkeypatch):
    def fail(*args, **kwargs):
        raise OSError('unavailable')

    monkeypatch.setattr(mailer, 'send_email', fail)
    tid = _raise(app, pending_setup, 'close')
    assert tid and _row(app, pending_setup['fid'])['status'] == 'open'


def test_multi_form_ticket(app, admin, pending_setup, manager, admin_mail):
    from helpers import make_form, publish_form

    hod, first = pending_setup['hod'], pending_setup['fid']
    second = make_form(admin, pending_setup['sid'], title='Second selection')
    publish_form(admin, second)
    page = hod.get('/hod/').text
    assert 'id="rfSelectAll"' in page
    assert f'value="{first}" form="rfTickets"' in page
    url = '/hod/form-tickets/new'
    initial = _badge_count(manager.get('/dean/form-tickets').text)
    ids = [first, second, first]
    review = hod.get(url, query_string={'form_id': ids})
    assert review.status_code == 200 and review.text.count('name="form_id"') == 2
    with app.app_context():
        form = services.get_form(first)
        teacher = services.form_teachers_map([first])[first][0]
    assert review.text.count('<td class="faculty">') == 2
    assert f'<td class="faculty">{teacher}</td>' in review.text
    assert f'<td>{form["semester"]}</td>' in review.text
    assert f'<td>{form["branch"]}</td>' in review.text
    assert f'Form #{first}' in review.text and f'Form #{second}' in review.text
    data = {'_csrf': token_from(hod, '/hod/'), 'form_id': ids, 'action': 'close', 'reason': 'Finished'}
    assert hod.post(url, data=dict(data, form_id=[first, 999999999])).status_code == 403
    assert hod.post(url, data=data).status_code == 302
    assert len(_ticket_mails(admin_mail)) == 1 and 'Second selection' in admin_mail[0][2]
    with app.app_context():
        tid = db.query("SELECT id FROM form_tickets WHERE form_id=?", (first,), one=True)['id']
    review_page = manager.get('/dean/form-tickets').text
    assert _badge_count(review_page) == initial + 1
    assert 'Approve selected' in review_page and review_page.count('name="form_id"') >= 2
    assert all(_row(app, fid)['status'] == 'open' for fid in ids)
    assert _decide(manager, tid + 1).status_code == 403
    old = _row(app, first)['deadline_at']
    _sql(app, "UPDATE feedback_forms SET deadline_at='2040-01-01T01:00:00' WHERE id=?", (first,))
    assert _decide(manager, tid).status_code == 302
    assert _row(app, second)['status'] == 'open'
    _sql(app, 'UPDATE feedback_forms SET deadline_at=? WHERE id=?', (old, first))
    assert _decide(manager, tid).status_code == 302
    assert all(_row(app, fid)['status'] == 'closed' for fid in ids)
    data.update(action='reopen', deadline_at=future_deadline(16))
    assert hod.post(url, data=data).status_code == 302
    with app.app_context():
        tid = db.query("SELECT id FROM form_tickets WHERE form_id=? AND status='pending'",
                       (first,), one=True)['id']
    assert _decide(manager, tid, deadline=future_deadline(16)).status_code == 302
    assert all(_row(app, fid)['status'] == 'open' for fid in ids)

    data.update(action='deadline')  # the HOD sends no deadline; the Dean sets it
    assert hod.post(url, data=data).status_code == 302
    with app.app_context():
        tid = db.query("SELECT id FROM form_tickets WHERE form_id=? AND status='pending'",
                       (first,), one=True)['id']
    new_dl = future_deadline(22)
    assert _decide(manager, tid, deadline=new_dl).status_code == 302
    expected = services.parse_deadline_input(new_dl)
    assert all(_row(app, fid)['deadline_at'] == expected for fid in ids)
    _sql(app, "UPDATE feedback_forms SET status='closed' WHERE id=?", (first,))
    assert hod.post(url, data=data).status_code == 302
    assert len(_ticket_mails(admin_mail)) == 3


def test_close_retry_hides_deadline(app, pending_setup, admin_mail):
    hod, fid = pending_setup['hod'], pending_setup['fid']
    url = f'/hod/forms/{fid}/ticket'
    data = {'_csrf': token_from(hod, url), 'action': 'close'}
    retry = hod.post(url, data=data)
    assert 'newDeadline' not in retry.text  # the HOD form has no deadline field
    assert 'name="deadline_at"' not in retry.text
    assert hod.post(url, data=dict(data, reason='Completed')).status_code == 302
    assert 'Requested deadline' not in admin_mail[0][2]


def test_ticket_email_is_a_table_without_title(app, pending_setup, monkeypatch, manager):
    fid = pending_setup['fid']
    _sql(app, "UPDATE feedback_forms SET snapshot_subject_code='CS109', snapshot_subject_name='Data & Algorithms' WHERE id=?", (fid,))
    with app.app_context():
        timetable = db.query("""SELECT t.code FROM feedback_forms f JOIN timetables t ON t.id=f.timetable_id
                                WHERE f.id=?""", (fid,), one=True)['code']
    sent = []
    monkeypatch.setattr(mailer, 'is_configured', lambda: True)
    monkeypatch.setattr(mailer, 'send_email', lambda *a, **k: sent.append((a, k)) is None)
    tid = _raise(app, pending_setup, 'close')
    assert sent
    html = sent[0][1]['html']
    for header in ('Department', 'Semester', 'Timetable', 'Teacher name', 'Subject', 'Form', 'Current deadline'):
        assert f'>{header}</th>' in html
    assert '<table' in html and '<h1' not in html
    assert _decide(manager, tid).status_code == 302
    assert any(args[1].startswith('Ticket #') for args, kwargs in sent)
    for args, kwargs in sent:
        assert f'Timetable: {timetable}' in args[2]
        assert f'>{timetable}</td>' in kwargs['html']
        assert kwargs['html'].index('>Semester</th>') < kwargs['html'].index('>Timetable</th>') < kwargs['html'].index('>Teacher name</th>')
        assert 'Data & Algorithms' in args[2] and 'CS109' not in args[2]
        assert 'Data &amp; Algorithms' in kwargs['html'] and 'CS109' not in kwargs['html']


def test_ticket_page_shows_the_forms_timetable_and_a_wide_frame(app, pending_setup, manager):
    fid, hod = pending_setup['fid'], pending_setup['hod']
    with app.app_context():
        code = db.query("""SELECT t.code FROM feedback_forms f JOIN timetables t ON t.id=f.timetable_id
                           WHERE f.id=?""", (fid,), one=True)['code']
    _sql(app, """UPDATE feedback_forms SET snapshot_subject_name='', subject_name='Networks',
                 snapshot_subject_code='CS109', subject_code='CS109' WHERE id=?""", (fid,))
    new_page = hod.get(f'/hod/forms/{fid}/ticket').text
    assert '<td>Networks</td>' in new_page and 'CS109' not in new_page
    _raise(app, pending_setup, 'close')
    for client, url in ((manager, '/dean/form-tickets'), (hod, '/hod/form-tickets')):
        page = client.get(url).get_data(as_text=True)
        assert '<th scope="col">Timetable</th>' in page
        assert '<th scope="col">Subject</th>' in page
        assert '<td>Networks</td>' in page and 'CS109' not in page
        assert f'<td class="timetable">{code}</td>' in page
        assert 'class="tickets-page"' in page and 'max-width:56rem' not in page


def test_more_than_fifty_forms_are_listed_and_can_be_ticketed(app, pending_setup):
    hod, fid = pending_setup['hod'], pending_setup['fid']
    with app.app_context():
        cols = [r['name'] for r in db.query('PRAGMA table_info(feedback_forms)') if r['name'] != 'id']
        row = db.query('SELECT * FROM feedback_forms WHERE id=?', (fid,), one=True)
        sql = f"INSERT INTO feedback_forms ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})"
        copies = []
        for n in range(55):
            values = dict(row)
            # Columns that must stay unique per form get no value on the copy.
            for key in ('public_id', 'token', 'slug'):
                if key in values:
                    values[key] = f'{values[key]}-{n}'
            copies.append(db.insert_id(sql, tuple(values[c] for c in cols)))
        db.get_db().commit()
    try:
        page = hod.get('/hod/').get_data(as_text=True)
        listed = {int(i) for i in re.findall(r'data-fid="(\d+)"', page)}
        assert set(copies) <= listed
        review = hod.get('/hod/form-tickets/new', query_string={'form_id': copies})
        assert review.status_code == 200
        assert review.text.count('name="form_id"') == 55
    finally:
        with app.app_context():
            db.execute(f"DELETE FROM feedback_forms WHERE id IN ({','.join('?' * len(copies))})", tuple(copies))


def test_long_ticket_mail_shows_a_preview_and_view_all_link(app):
    from feedback_system import form_tickets

    with app.test_request_context():
        assert len(form_tickets._mail_preview(list(range(30)))) == 30
        assert len(form_tickets._mail_preview(list(range(31)))) == 10
        assert form_tickets._view_more(30, 30, 'hod.form_tickets') == ([], '')
        lines, html = form_tickets._view_more(315, 10, 'dean.form_tickets_review')
        assert lines[0] == 'Showing 10 of 315 forms.'
        assert 'View all 315 forms' in html and '/dean/form-tickets' in html


@pytest.mark.parametrize('by_deadline', [True, False])
def test_deadline_ticket_after_the_deadline_passed(app, pending_setup, manager, by_deadline):
    fid = pending_setup['fid']
    _sql(app, "UPDATE feedback_forms SET deadline_at='2035-01-01T00:00:00' WHERE id=?", (fid,))
    tid = _raise(app, pending_setup, 'deadline')
    # The deadline runs out while the ticket is waiting.
    past = '2020-01-01T10:00:00'
    closed_at = '2020-01-01T10:00:30' if by_deadline else '2019-12-31T09:00:00'
    _sql(app, "UPDATE form_tickets SET original_deadline=? WHERE id=?", (past, tid))
    _sql(app, "UPDATE feedback_forms SET status='closed', deadline_at=?, closed_at=? WHERE id=?",
         (past, closed_at, fid))
    new = future_deadline(9)
    assert _decide(manager, tid, deadline=new).status_code == 302
    row = _row(app, fid)
    if by_deadline:
        assert row['status'] == 'open' and row['deadline_at'] == services.parse_deadline_input(new)
    else:
        assert row['status'] == 'closed' and row['deadline_at'] == past
