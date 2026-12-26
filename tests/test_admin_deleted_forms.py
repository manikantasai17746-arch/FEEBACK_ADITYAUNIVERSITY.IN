from feedback_system import services
from helpers import get_csrf, login_as_test_user
from test_semester_lifecycle import app, load, make_form, session_of


def test_deleted_only_and_restore(app):
    load(app, 1, '2026-27', [('A', 'MATH', 'T1', 'R1')])
    sid = session_of(app, 1, '2026-27')
    fid = make_form(app, sid, title='Removed survey')
    client = app.test_client()
    login_as_test_user(client, 'admin', 'admin@college.edu')
    path = '/admin/forms'
    deleted = path + '?include_deleted=1'
    assert 'No deleted forms.' in client.get(deleted).text
    with app.app_context():
        services.bulk_soft_delete_forms([fid])
    assert 'Show deleted forms' in client.get(path).text
    make_form(app, sid, status='draft', title='Current survey', phase='phase2')
    html = client.get(deleted).text
    assert 'Removed survey' in html and 'Current survey' not in html
    assert '>Deleted<' in html and 'Hide deleted forms' in html and 'id="rfQ"' in html
    for control in ('Delete selected', 'bulk-delete-forms', 'data-act=', 'Change deadline',
                    'data-flt=', 'Create feedback form', 'Bulk create', '>Published<'):
        assert control not in html
    restore = f'/admin/forms/{fid}/restore'
    assert restore in html and client.post(restore).status_code == 400
    assert client.post(restore, data={'_csrf': get_csrf(html)}).status_code == 302
    assert 'No deleted forms.' in client.get(deleted).text
    assert 'Removed survey' in client.get(path).text


def test_permanent_delete_requires_matching_otp(app, monkeypatch):
    from feedback_system import db, mailer
    from test_semester_lifecycle import answer

    load(app, 1, '2026-27', [('A', 'MATH', 'T1', 'R1')])
    sid = session_of(app, 1, '2026-27')
    fid = make_form(app, sid, title='Remove me')
    answer(app, sid, fid, 'R1')
    client = app.test_client()
    login_as_test_user(client, 'admin', 'admin@college.edu')
    path = f'/admin/forms/{fid}/permanent-delete'
    assert client.get(path).status_code == 404
    with app.app_context():
        services.bulk_soft_delete_forms([fid])
    other = make_form(app, sid, status='draft', title='Keep me', phase='phase2')
    assert path in client.get('/admin/forms?include_deleted=1').text
    monkeypatch.delenv('DELETE_OTP_EMAIL', raising=False)
    page = client.get(path).text
    assert 'DELETE_OTP_EMAIL' in page and '1 submission' in page
    with app.app_context():
        digest = services.deleted_form_review(fid)['digest']
    data = dict(_csrf=get_csrf(page), digest=digest, action='send')
    assert client.post(path, data=data).status_code == 403
    monkeypatch.setenv('DELETE_OTP_EMAIL', 'approval@example.org')
    messages = []
    monkeypatch.setattr(mailer, 'send_email', lambda to, subject, body, html: messages.append(body) or True)
    assert client.post(path, data=dict(data, action='delete')).status_code == 400
    assert client.post(path, data=data).status_code == 302
    code = messages[0].splitlines()[-2]
    assert 'approval-code' in client.get(path).text
    data.update(action='delete', code=code)
    assert client.post(path, data=dict(data, code='bad')).status_code == 302
    assert client.post(path, data=dict(data, digest='stale')).status_code == 302
    assert client.get(path).status_code == 200
    assert client.post(path, data=data).status_code == 302
    assert client.get(path).status_code == 404
    with app.app_context():
        assert services.get_form(other)
        for table in ('feedback_forms', 'form_sessions', 'submissions', 'feedback_responses',
                      'form_eligible_students', 'form_questions'):
            column = 'id' if table == 'feedback_forms' else 'form_id'
            assert not db.query(f'SELECT 1 FROM {table} WHERE {column}=?', (fid,))


def test_bulk_purge_binds_otp_to_exact_deleted_selection(app, monkeypatch):
    from feedback_system import mailer
    load(app, 1, '2026-27', [('A', 'MATH', 'T1', 'R1')])
    sid = session_of(app, 1, '2026-27')
    a, b, other = [make_form(app, sid, status='draft', title=name)
                   for name in ('First', 'Second', 'Keep')]
    client = app.test_client()
    login_as_test_user(client, 'admin', 'admin@college.edu')
    with app.app_context():
        services.bulk_soft_delete_forms([a, b])
    path = f'/admin/forms/permanent-delete?form_ids={b}&form_ids={a}&form_ids={a}'
    assert client.get(path + f'&form_ids={other}').status_code == 302
    monkeypatch.setenv('DELETE_OTP_EMAIL', 'approval@example.org')
    messages = []
    monkeypatch.setattr(mailer, 'send_email', lambda *args: messages.append(args[2]) or True)
    page = client.get(path).text
    assert 'Delete 2 forms permanently?' in page and 'First' in page and 'Second' in page
    with app.app_context():
        digest = services.deleted_forms_review([a, b])['digest']
    data = dict(_csrf=get_csrf(page), action='send', digest=digest)
    assert client.post(path, data=data).status_code == 302
    data.update(action='delete', code=messages[0].splitlines()[-2])
    assert client.post(path + f'&form_ids={other}', data=data).status_code == 302
    assert client.post(path, data=dict(data, code='bad')).status_code == 302
    with app.app_context():
        assert services.deleted_forms_review([a, b])
    assert client.post(path, data=data).status_code == 302
    with app.app_context():
        assert not services.deleted_form_review(a) and not services.deleted_form_review(b)
        assert services.get_form(other)
