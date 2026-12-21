"""E-mail to students when the HOD opens feedback forms (synthetic data, no real mail).

The message greets the student by ROLL NUMBER (never the name), goes out once per student per
semester however many forms were opened, skips students who already submitted, and can never
make publishing fail.
"""
import pytest

from feedback_system import category_forms, db as db_module, form_open_mail, mailer, services
from helpers import login
from test_hod_department_progress import app, world  # noqa: F401  (fixtures)


@pytest.fixture(autouse=True)
def clear_open_mail_claims(app):
    # The synthetic department database is module-scoped.
    with app.app_context():
        db_module.execute('DELETE FROM form_open_mail_claims')


@pytest.fixture
def outbox(monkeypatch):
    """Every message the app tries to send: (to, subject, text, html)."""
    sent = []
    monkeypatch.delenv('MAIL_USER', raising=False)
    monkeypatch.setattr(
        mailer, 'send_email',
        lambda to, subject, text, html=None, *a, **k: sent.append((to, subject, text, html)) or True)
    return sent


def _open_form_ids(app):  # noqa: F811
    with app.app_context():
        return [r['id'] for r in db_module.query(
            "SELECT id FROM feedback_forms WHERE status='open' AND is_deleted=0 ORDER BY id")]


def _notify(app, ids):  # noqa: F811
    with app.test_request_context('/'):
        return form_open_mail.notify_opened(ids)


# --------------------------------------------------------------------------- #
# The message itself
# --------------------------------------------------------------------------- #
def test_email_greets_by_roll_number_and_has_every_part():
    subject, text, html, attachments, images = mailer.forms_opened_email(
        '23b21a0512', 'Semester 5', '30 Dec 2026', 'https://feedback.example/')
    assert subject == 'Your feedback forms are now open - Semester 5'
    assert text.startswith('Dear 23B21A0512,')
    for body in (text, html):
        assert 'Semester 5' in body
        assert 'feedback forms for' in body and 'are now open.' in body
        assert 'Head of Department' not in body and 'HOD' not in body   # who opened them is private
        assert 'genuine and' in body and 'honest' in body
        assert '30 Dec 2026' in body
        assert 'anonymous' in body
        assert 'you can ignore this e-mail' in body
        assert 'Aditya University - Faculty Feedback System' in body
    assert 'Dear 23B21A0512,' in html
    assert 'Your feedback matters' in html
    assert 'Please submit before' in html
    assert 'href="https://feedback.example/"' in html and 'Give feedback' in html
    assert attachments is None and images and images[0][0] == 'feedback-sun'


def test_email_without_a_deadline_has_no_deadline_line():
    _subject, text, html, *_ = mailer.forms_opened_email('CS1', 'Semester 3', '', 'https://x/')
    assert 'Please submit before' not in text and 'Please submit before' not in html


def test_email_without_roll_or_semester_still_reads_well():
    subject, text, html, *_ = mailer.forms_opened_email('', '', '', 'https://x/')
    assert subject == 'Your feedback forms are now open'
    assert text.startswith('Dear Student,')
    assert 'for your current semester' in text and 'your current semester' in html


def test_email_escapes_html_in_every_field():
    _s, _t, html, *_ = mailer.forms_opened_email('<script>x</script>', '<b>S</b>', '<i>d</i>', 'https://x/')
    assert '<script>' not in html and '<b>S</b>' not in html and '<i>d</i>' not in html


# --------------------------------------------------------------------------- #
# Who gets it
# --------------------------------------------------------------------------- #
def test_one_mail_per_student_skipping_those_who_already_submitted(app, world, outbox):  # noqa: F811
    summary = _notify(app, _open_form_ids(app))
    # CS0 answered both CSE forms; CS1 answered one (the other is still pending); the outsider
    # is in no session. Everyone else is mailed exactly once even with several forms.
    assert sorted(to for to, *_ in outbox) == sorted([
        'cs1@adityauniversity.in', 'cs2@adityauniversity.in', 'me0@adityauniversity.in',
        'me1@adityauniversity.in', 'ee0@adityauniversity.in'])
    assert summary == {'status': 'ok', 'recipients': 5, 'sent': 5, 'failed': 0,
                       'no_email': 0, 'left': 0}


def test_mail_uses_roll_number_never_the_name(app, world, outbox):  # noqa: F811
    with app.app_context():
        db_module.execute("UPDATE users SET name='Ravi Kumar' WHERE username='CS2'")
    try:
        _notify(app, _open_form_ids(app))
        to, subject, text, html = next(m for m in outbox if m[0] == 'cs2@adityauniversity.in')
        assert text.startswith('Dear CS2,') and 'Dear CS2,' in html
        assert not any('Ravi' in part for part in (subject, text, html))
    finally:
        with app.app_context():
            db_module.execute("UPDATE users SET name='CS2' WHERE username='CS2'")


def test_semester_comes_from_the_form_and_earliest_deadline_is_shown_in_local_time(
        app, world, outbox):  # noqa: F811
    # 2026-12-29 20:00 UTC is 30 Dec 01:30 in India (+05:30): the mail must say 30 Dec.
    with app.app_context():
        db_module.execute("UPDATE feedback_forms SET deadline_at='2027-01-10T10:00:00'")
        db_module.execute("UPDATE feedback_forms SET deadline_at='2026-12-29T20:00:00' "
                          "WHERE id=?", (world['cse_f2'],))
    try:
        _notify(app, [world['cse_f1'], world['cse_f2']])
        _to, subject, text, _html = next(m for m in outbox if m[0] == 'cs1@adityauniversity.in')
        assert 'Semester 3' in subject and 'Semester 3' in text
        assert 'Please submit before 30 Dec 2026.' in text      # earliest of the two, local date
    finally:
        with app.app_context():
            db_module.execute('UPDATE feedback_forms SET deadline_at=NULL')


def test_student_without_stored_email_is_mailed_at_the_roll_address(app, world, outbox):  # noqa: F811
    with app.app_context():
        db_module.execute("UPDATE users SET email=NULL WHERE username='ME0'")
    try:
        _notify(app, [world['mech_f1']])
        assert 'me0@adityauniversity.in' in [m[0] for m in outbox]
    finally:
        with app.app_context():
            db_module.execute("UPDATE users SET email='me0@t.edu' WHERE username='ME0'")


@pytest.mark.parametrize('change', ["status='closed'", "status='draft'", 'is_deleted=1'])
def test_forms_that_are_not_open_send_nothing(app, world, outbox, change):  # noqa: F811
    with app.app_context():
        db_module.execute(f'UPDATE feedback_forms SET {change} WHERE id=?', (world['eee_f1'],))
    try:
        assert _notify(app, [world['eee_f1']])['recipients'] == 0
        assert outbox == []
    finally:
        with app.app_context():
            db_module.execute("UPDATE feedback_forms SET status='open', is_deleted=0 WHERE id=?",
                              (world['eee_f1'],))


def test_inactive_students_are_not_mailed(app, world, outbox):  # noqa: F811
    with app.app_context():
        db_module.execute("UPDATE users SET is_active=0 WHERE username='EE0'")
    try:
        _notify(app, [world['eee_f1']])
        assert outbox == []
    finally:
        with app.app_context():
            db_module.execute("UPDATE users SET is_active=1 WHERE username='EE0'")


def test_no_forms_means_no_mail_and_no_work(app, world, outbox):  # noqa: F811
    assert _notify(app, []) == {} and _notify(app, [None]) == {}
    assert outbox == []


# --------------------------------------------------------------------------- #
# Failure handling
# --------------------------------------------------------------------------- #
def test_a_failing_mail_account_stops_after_five_in_a_row(app, world, monkeypatch):  # noqa: F811
    monkeypatch.delenv('MAIL_USER', raising=False)
    calls = []
    monkeypatch.setattr(mailer, 'send_email', lambda to, *a, **k: calls.append(to) and False)
    summary = _notify(app, _open_form_ids(app))
    assert summary['sent'] == 0 and summary['failed'] == 5
    assert summary['recipients'] == 5 and summary['left'] == 0     # 5 recipients: all attempted


def test_sending_stops_at_the_time_budget_and_reports_who_is_left(app, world, outbox, monkeypatch):  # noqa: F811
    monkeypatch.setattr(form_open_mail, '_MAIL_SECONDS', -1)
    summary = _notify(app, _open_form_ids(app))
    assert summary['sent'] == 0 and summary['left'] == summary['recipients'] == 5
    assert outbox == []


def test_an_unexpected_error_never_escapes(app, world, monkeypatch):  # noqa: F811
    def boom(_ids):
        raise RuntimeError('smtp exploded for someone@example.com')
    monkeypatch.setattr(form_open_mail, '_send', boom)
    summary = _notify(app, [world['cse_f1']])
    assert summary['status'] == 'error'


def test_audit_log_has_counts_only(app, world, outbox):  # noqa: F811
    _notify(app, _open_form_ids(app))
    with app.app_context():
        row = db_module.query("SELECT detail FROM audit_log WHERE action='hod.forms.open_mail' "
                              'ORDER BY id DESC', one=True)
    assert row and 'sent 5' in row['detail']
    assert not any(token in row['detail'].lower() for token in ('cs1', 'cs2', 'me0', '@'))


# --------------------------------------------------------------------------- #
# Wiring: HOD routes
# --------------------------------------------------------------------------- #
@pytest.fixture
def hod_client(app, world):  # noqa: F811
    c = app.test_client()
    login(c, '/hod/login', {'emp_code': 'HODP', 'password': 'pass12345'})
    return c


@pytest.fixture
def opened(monkeypatch):
    """Record what the routes hand to the notifier; make publishing itself trivial."""
    calls = []
    monkeypatch.setattr(form_open_mail, 'notify_opened',
                        lambda ids: calls.append(list(ids)) or {'status': 'ok'})
    monkeypatch.setattr(services, 'validate_form_for_publish', lambda *a, **k: [])
    monkeypatch.setattr(
        category_forms, 'change_status',
        lambda actor, fid, status: db_module.execute(
            'UPDATE feedback_forms SET status=? WHERE id=?', (status, fid)))
    return calls


def _post_status(client, fid, status):
    with client.session_transaction() as s:
        token = s['token']
    return client.post(f'/hod/forms/{fid}/status', data={'_csrf': token, 'status': status},
                       headers={'X-Requested-With': 'XMLHttpRequest'})


def test_first_opening_of_a_draft_tells_the_students(app, world, hod_client, opened):  # noqa: F811
    fid = world['cse_f1']
    with app.app_context():
        db_module.execute("UPDATE feedback_forms SET status='draft' WHERE id=?", (fid,))
    try:
        r = _post_status(hod_client, fid, 'open')
        assert r.status_code == 200 and r.get_json()['mail'] == {'status': 'ok'}
        assert opened == [[fid]]
    finally:
        with app.app_context():
            db_module.execute("UPDATE feedback_forms SET status='open' WHERE id=?", (fid,))


def test_reopening_a_closed_form_does_not_mail_again(app, world, hod_client, opened):  # noqa: F811
    fid = world['cse_f1']
    with app.app_context():
        db_module.execute("UPDATE feedback_forms SET status='closed' WHERE id=?", (fid,))
    try:
        assert _post_status(hod_client, fid, 'open').status_code == 403
        assert opened == []
    finally:
        with app.app_context():
            db_module.execute("UPDATE feedback_forms SET status='open' WHERE id=?", (fid,))


def test_closing_a_form_does_not_mail(app, world, hod_client, opened):  # noqa: F811
    fid = world['cse_f1']
    try:
        assert _post_status(hod_client, fid, 'closed').status_code == 403
        assert opened == []
    finally:
        with app.app_context():
            db_module.execute("UPDATE feedback_forms SET status='open' WHERE id=?", (fid,))


def test_bulk_publish_mails_the_published_forms_once(app, world, hod_client, monkeypatch):  # noqa: F811
    calls = []
    monkeypatch.setattr(form_open_mail, 'notify_opened',
                        lambda ids: calls.append(list(ids)) or {'status': 'ok'})
    monkeypatch.setattr(
        category_forms, 'publish_many',
        lambda actor, ids, max_forms=None: {
            'published': [{'form_id': i} for i in ids[:2]],
            'failed': [{'form_id': i, 'errors': ['x'], 'code': 'x'} for i in ids[2:]],
            'skipped': []})
    with hod_client.session_transaction() as s:
        token = s['token']
    ids = [world['cse_f1'], world['cse_f2'], world['mech_f1']]
    r = hod_client.post('/hod/forms/publish-selected', json={'form_ids': ids},
                        headers={'X-CSRF-Token': token})
    if r.status_code in (400, 403):         # this app takes the token as a form field
        r = hod_client.post('/hod/forms/publish-selected',
                            data={'_csrf': token, 'form_ids': [str(i) for i in ids]})
    assert r.status_code == 207, r.data
    assert r.get_json()['mail'] == {'status': 'ok'}
    assert calls == [ids[:2]]                # only what really got published


def test_separate_categories_and_next_phase(app, world, outbox):
    first, other = world['cse_f1'], world['cse_f2']
    try:
        assert _notify(app, [first])['sent'] == 1
        for category, expected in [('lab', 1), ('second', 0)]:
            with app.app_context():
                db_module.execute("UPDATE feedback_forms SET category=?, phase='phase2' WHERE id=?",
                                  (category, other))
            # Only CS1, who already submitted the first form, is new on Lab.
            assert _notify(app, [other])['sent'] == expected
        assert len(outbox) == len({m[0] for m in outbox}) == 2
        assert _notify(app, [first, other])['recipients'] == 0
    finally:
        with app.app_context():
            db_module.execute("UPDATE feedback_forms SET category='main', phase='phase1' WHERE id=?",
                              (other,))
    assert _notify(app, [other])['sent'] == 2


def test_failed_delivery_can_retry(app, world, outbox, monkeypatch):
    ids = [world['cse_f1']]
    with monkeypatch.context() as patch:
        patch.setattr(mailer, 'send_email', lambda *a, **kw: False)
        assert _notify(app, ids)['failed'] == 1
    assert _notify(app, ids)['sent'] == 1
    assert _notify(app, ids)['sent'] == 0


def test_stale_recipient_list_cannot_send_twice(app, world, outbox, monkeypatch):
    ids = [world['cse_f2']]
    with app.app_context():
        people = form_open_mail._recipients(ids)
    monkeypatch.setattr(form_open_mail, '_recipients', lambda ids: people)
    assert _notify(app, ids)['sent'] == 2
    assert _notify(app, ids)['recipients'] == 0
    assert len(outbox) == 2
