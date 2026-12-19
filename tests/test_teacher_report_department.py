"""Department filter of the HOD Teacher Reports downloads (HODs with several departments)."""
from werkzeug.datastructures import MultiDict

from feedback_system import hod, teacher_report
from test_teacher_report import _hod_client, _pdf_text, app, data  # noqa: F401

ALL = '/hod/teacher-reports/all.pdf'
BASE = ('filtered=1&types=main&types=second&types=lab&phase_filtered=1'
        '&phases=phase1&phases=phase2&branch_filtered=1')


def _two_departments(app, data, monkeypatch):
    """An HOD who handles both AAA (the Maths forms) and BBB (OtherDeptSubject)."""
    monkeypatch.setattr(hod, '_hod_branches', lambda user: [
        {'id': data['a'], 'code': 'AAA', 'name': 'A'},
        {'id': data['b'], 'code': 'BBB', 'name': 'B'}])
    client = app.test_client()
    with client.session_transaction() as session:
        session['uid'] = data['hod']
        session['role'] = 'hod'
    return client


def test_request_branches_parsing():
    parse = teacher_report.request_branches
    assert parse(MultiDict([]), [1, 2]) == (None, None)                    # plain link
    assert parse(MultiDict([('branches', '2')]), [1, 2]) == ([2], None)
    assert parse(MultiDict([('branches', '1'), ('branches', '2')]), [1, 2]) == (None, None)
    # an id outside the HOD's own departments is never honoured
    assert parse(MultiDict([('branches', '9'), ('branches', '2')]), [1, 2]) == ([2], None)
    assert parse(MultiDict([('branches', '9')]), [1, 2]) == (None, None)
    assert parse(MultiDict([('branches', 'x')]), [1, 2]) == (None, None)
    # the form sends branch_filtered=1, so nothing valid ticked is an error
    for args in ([('branch_filtered', '1')], [('branch_filtered', '1'), ('branches', '9')]):
        branches, error = parse(MultiDict(args), [1, 2])
        assert branches is None and 'department' in error


def test_page_shows_department_chips_only_for_several_departments(app, data, monkeypatch):
    page = _two_departments(app, data, monkeypatch).get('/hod/teacher-reports').get_data(as_text=True)
    assert f'name="branches" value="{data["a"]}"' in page
    assert f'name="branches" value="{data["b"]}"' in page
    assert 'name="branch_filtered"' in page
    single = _hod_client(app, data, monkeypatch).get('/hod/teacher-reports').get_data(as_text=True)
    assert 'name="branches"' not in single and 'name="branch_filtered"' not in single


def test_download_keeps_only_the_ticked_department(app, data, monkeypatch):
    client = _two_departments(app, data, monkeypatch)
    only_a = client.get(f'{ALL}?{BASE}&branches={data["a"]}')
    text = _pdf_text(only_a.data)
    assert only_a.status_code == 200
    assert 'Maths' in text and 'OtherDeptSubject' not in text
    assert '_AAA' in only_a.headers['Content-Disposition']
    only_b = _pdf_text(client.get(f'{ALL}?{BASE}&branches={data["b"]}').data)
    assert 'OtherDeptSubject' in only_b and 'Maths' not in only_b


def test_all_departments_ticked_or_old_link_is_unrestricted(app, data, monkeypatch):
    client = _two_departments(app, data, monkeypatch)
    both = client.get(f'{ALL}?{BASE}&branches={data["a"]}&branches={data["b"]}')
    text = _pdf_text(both.data)
    assert 'Maths' in text and 'OtherDeptSubject' in text
    assert '_AAA' not in both.headers['Content-Disposition']
    assert 'OtherDeptSubject' in _pdf_text(client.get(ALL).data)


def test_no_department_or_a_foreign_one_is_refused(app, data, monkeypatch):
    client = _two_departments(app, data, monkeypatch)
    assert client.get(f'{ALL}?{BASE}').status_code == 302                 # nothing ticked
    assert client.get(f'{ALL}?{BASE}&branches=99999').status_code == 302  # not this HOD's
    page = client.get('/hod/teacher-reports').get_data(as_text=True)
    assert 'Tick at least one department before downloading.' in page


def test_department_filter_applies_to_the_other_all_teacher_downloads(app, data, monkeypatch):
    client = _two_departments(app, data, monkeypatch)
    for route in ('all-averages.pdf', 'all-with-average.pdf'):
        r = client.get(f'/hod/teacher-reports/{route}?{BASE}&branches={data["b"]}')
        text = _pdf_text(r.data)
        assert r.status_code == 200 and 'OtherDeptSubject' in text and 'Maths' not in text, route


def test_overview_limits_embedded_and_downloaded_reports(app, data):
    from feedback_system import db
    with app.app_context():
        for bid in (data['a'], data['b']):
            db.execute('INSERT INTO user_department_scopes(user_id, branch_id) VALUES(?,?)',
                       (data['hod'], bid))
    client = app.test_client()
    with client.session_transaction() as session:
        session.update(uid=data['hod'], role='hod')
    bid = data['b']
    page = client.get(f'/hod/?branch_id={bid}').get_data(as_text=True)
    assert f'data-src="/hod/teacher-reports?branch_id={bid}"' in page
    frame = client.get(f'/hod/teacher-reports?embed=1&branch_id={bid}').get_data(as_text=True)
    assert 'E100' in frame and 'E200' not in frame
    for url in (ALL, f"/hod/teacher-reports/{data['t']}.pdf?branch_id={bid}"):
        text = _pdf_text(client.get(url).data)
        assert 'OtherDeptSubject' in text and 'Maths' not in text
    client.get(f"/hod/?branch_id={data['a']}")
    assert client.get(f'{ALL}?branch_id={bid}').status_code == 403
    text = _pdf_text(client.get(ALL).data)
    assert 'Maths' in text and 'OtherDeptSubject' not in text
