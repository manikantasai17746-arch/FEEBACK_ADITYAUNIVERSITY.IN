"""Recent Forms lives on its own Dean page, reached from a button at the top of the dashboard."""
from test_dean_band_downloads import _login, app, world  # noqa: F401


def test_dashboard_links_to_recent_forms_and_no_longer_embeds_it(app, world):
    c = _login(app, 'PDEAN1')
    html = c.get('/dean/').get_data(as_text=True)
    assert 'href="/dean/recent-forms"' in html
    assert 'Recent Forms' in html
    assert 'id="rfForm"' not in html  # the table moved off the dashboard


def test_recent_forms_page_renders_the_forms_table(app, world):
    c = _login(app, 'PDEAN1')
    resp = c.get('/dean/recent-forms')
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert 'Recent Forms' in html
    assert 'id="rfForm"' in html
    assert 'js/hod_overview.js' in html
    assert 'href="/dean/"' in html  # back link to the dashboard


def _set_dean_email(app):
    from feedback_system import db

    with app.app_context():
        db.execute("UPDATE users SET email='dean@example.com' WHERE role='dean'")


def test_dean_delete_requires_approval(app, world, monkeypatch):
    import re
    from helpers import token_from
    from feedback_system import mailer, services

    manager = _login(app, 'PDEAN1')
    sent = []
    monkeypatch.setenv('DELETE_OTP_EMAIL', 'approval@example.com')
    monkeypatch.setattr(mailer, 'send_email', lambda to, subject, text, html: (to == 'dean@example.com') and (sent.append(text) or True))
    fid = world['forms']['TA1']
    _set_dean_email(app)
    path = f'/dean/forms/{fid}/delete'
    recent = '/dean/recent-forms'
    assert path in manager.get(recent).text
    token = token_from(manager, recent)
    with app.app_context():
        before = services.response_count(fid)
        assert before > 0
    other = world['forms']['TM1']
    assert manager.post(f'/dean/forms/{other}/delete', data={'_csrf': token}).status_code == 403
    assert manager.post(path, data={'_csrf': token, 'scope': 'phase'}).status_code == 400
    assert not sent
    assert manager.post(path, data={'_csrf': token, 'scope': 'current'}).status_code == 302
    assert 'Forms: CSE / ' in sent[0] and f'#{fid}' not in sent[0] and 'Dean' in sent[0]
    code = re.search(r'\b(\d{6})\b', sent[0].split('Confirmation code:')[1]).group(1)
    assert 'Delete 1 feedback form?' in manager.get(path).text
    assert manager.post(path, data={'_csrf': token, 'code': 'wrong'}).status_code == 302
    with app.app_context():
        assert services.get_form(fid)
    assert manager.post(path, data={'_csrf': token, 'code': code}).location.endswith(recent)
    assert path not in manager.get(recent).text
    with app.app_context():
        assert services.get_form(fid, include_deleted=True)['is_deleted']
        assert services.response_count(fid) == before


def test_dean_bulk_delete_exact_selection(app, world, monkeypatch):
    import re
    from helpers import token_from
    from feedback_system import mailer, services

    manager = _login(app, 'PDEAN1')
    recent = '/dean/recent-forms'
    path = '/dean/forms/delete-selected'
    page = manager.get(recent).text
    assert path in page and 'Select all visible' in page and 'Delete selected (0)' in page
    token = token_from(manager, recent)
    sent = []
    monkeypatch.setenv('DELETE_OTP_EMAIL', 'approval@example.com')
    monkeypatch.setattr(mailer, 'send_email', lambda to, subject, text, html: (to == 'dean@example.com') and (sent.append(text) or True))
    _set_dean_email(app)
    a, b, other = (world['forms'][key] for key in ('TA3', 'TB1', 'TM1'))

    def submit(ids, **fields):
        return manager.post(path, data={'_csrf': token, 'form_ids': ids, **fields})

    assert submit([]).status_code == 400
    assert submit([a, other]).status_code == 403
    assert not sent
    review = submit([a, b, a])
    assert review.status_code == 200 and 'Delete 2 feedback forms?' in review.text
    assert len(sent) == 1 and 'soft-delete 2' in sent[0].lower() and f'#{a}' not in sent[0]
    code = re.search(r'\b(\d{6})\b', sent[0].split('Confirmation code:')[1]).group(1)
    submit([a], code=code)
    with app.app_context():
        assert services.get_form(a) and services.get_form(b)
        before = [services.response_count(i) for i in (a, b)]
    assert submit([b, a], code=code).location.endswith(recent)
    with app.app_context():
        assert not services.get_form(a) and not services.get_form(b)
        assert services.get_form(other) and services.get_form(world['lab'])
        assert before == [services.response_count(i) for i in (a, b)]
