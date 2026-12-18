"""Dean -> Teacher Reports: the HOD module, scoped to the Dean's departments."""
import pytest

from feedback_system import db, dean, teacher_report
from test_teacher_report import _form, _text, _user, NEW, app, data  # noqa: F401  (fixtures)

BRANCHES = {'a': ('AAA', 'A'), 'b': ('BBB', 'B')}


def _dean_client(app, data, monkeypatch, which=('a',)):
    with app.app_context():
        dean_id = _user('dean', 'D1')
    rows = [{'id': data[k], 'code': BRANCHES[k][0], 'name': BRANCHES[k][1]} for k in which]
    monkeypatch.setattr(dean, '_dean_branches', lambda user, all_departments=False: rows)
    client = app.test_client()
    with client.session_transaction() as session:
        session['uid'] = dean_id
        session['role'] = 'dean'
    return client


def test_dean_sees_only_teachers_of_their_departments(app, data, monkeypatch):
    client = _dean_client(app, data, monkeypatch, which=('a',))
    page = client.get('/dean/teacher-reports').get_data(as_text=True)
    assert 'Name E100' in page and 'Name E200' in page
    assert 'Department' in page and 'AAA' in page and 'BBB' not in page
    # the other department's form never reaches the report
    one = _text(client.get(f"/dean/teacher-reports/{data['t']}.pdf").data)
    assert 'Maths' in one and 'OtherDeptSubject' not in one and 'Access code' not in one


def test_dean_page_has_one_faculty_list_button_and_no_back_to_performance(app, data, monkeypatch):
    client = _dean_client(app, data, monkeypatch)
    page = client.get('/dean/teacher-reports').get_data(as_text=True)
    assert 'Back to performance' not in page
    # one "Faculty list" button; its dialog offers both downloads
    assert page.count('js-faculty-list') == 1
    assert 'Faculty list (PDF)' not in page and 'Faculty list (Excel)' not in page
    assert 'data-download-xlsx=' in page and 'data-preview=' in page
    js = client.get('/static/js/faculty_excel_picker.js').get_data(as_text=True)
    assert 'Download PDF' in js and 'js-faculty-list' in js


def test_dean_scope_with_both_departments_lists_both(app, data, monkeypatch):
    client = _dean_client(app, data, monkeypatch, which=('a', 'b'))
    page = client.get('/dean/teacher-reports').get_data(as_text=True)
    assert 'AAA, BBB' in page
    one = _text(client.get(f"/dean/teacher-reports/{data['t']}.pdf").data)
    assert 'OtherDeptSubject' in one


def test_teacher_outside_scope_is_404(app, data, monkeypatch):
    client = _dean_client(app, data, monkeypatch, which=('b',))
    page = client.get('/dean/teacher-reports').get_data(as_text=True)
    assert 'Name E100' in page and 'Name E200' not in page
    assert client.get(f"/dean/teacher-reports/{data['other']}.pdf").status_code == 404
    assert client.get(f"/dean/teacher-reports/{data['other']}/average.pdf").status_code == 404


def test_average_view_and_download(app, data, monkeypatch):
    client = _dean_client(app, data, monkeypatch)
    shown = client.get(f"/dean/teacher-reports/{data['t']}/average.pdf?view=1")
    assert shown.status_code == 200 and shown.headers['Content-Disposition'].startswith('inline')
    saved = client.get(f"/dean/teacher-reports/{data['t']}/average.pdf")
    assert saved.headers['Content-Disposition'].startswith('attachment')
    assert 'Overall Average' in _text(saved.data)


@pytest.mark.parametrize('route', ('all.pdf', 'all-averages.pdf', 'all-with-average.pdf'))
def test_bulk_downloads_respect_the_type_filter(app, data, monkeypatch, route):
    client = _dean_client(app, data, monkeypatch)
    both = _text(client.get(f'/dean/teacher-reports/{route}').data)
    lab_only = client.get(f'/dean/teacher-reports/{route}?filtered=1&types=lab')
    assert lab_only.status_code == 200
    assert 'Question of main' in both or 'Overall Average' in both
    assert 'Question of main' not in _text(lab_only.data)


def test_filter_with_nothing_ticked_goes_back_with_a_message(app, data, monkeypatch):
    client = _dean_client(app, data, monkeypatch)
    response = client.get('/dean/teacher-reports/all.pdf?filtered=1')
    assert response.status_code == 302 and response.headers['Location'].endswith(
        '/dean/teacher-reports')


def test_comments_pdf(app, data, monkeypatch):
    client = _dean_client(app, data, monkeypatch)
    text = _text(client.get('/dean/teacher-reports/all-comments.pdf').data)
    assert 'Nice classes' in text


def test_dean_report_page_omits_teacher_link_controls(app, data, monkeypatch):
    client = _dean_client(app, data, monkeypatch)
    page = client.get('/dean/teacher-reports').get_data(as_text=True)
    assert 'Teacher report link' not in page and '/dean/teacher-reports/access' not in page
    assert 'trp-copy' not in page and 'trp-url' not in page
    assert 'id="trp-search"' in page and 'Download all teachers' in page


def test_dean_switch_turns_the_public_link_on_and_off(app, data, monkeypatch):
    client = _dean_client(app, data, monkeypatch, which=('a',))
    with app.app_context():
        assert not teacher_report.enabled_branch_ids()
    from helpers import get_csrf
    token = get_csrf(client.get('/dean/teacher-reports').get_data(as_text=True))
    client.post('/dean/teacher-reports/access', data={'_csrf': token, 'enabled': '1'})
    with app.app_context():
        assert teacher_report.enabled_branch_ids() == {data['a']}   # only the Dean's scope
    client.post('/dean/teacher-reports/access', data={'_csrf': token, 'enabled': '0'})
    with app.app_context():
        assert not teacher_report.enabled_branch_ids()


def test_dean_pdf_does_not_print_the_access_code(app, data, monkeypatch):
    client = _dean_client(app, data, monkeypatch)
    with app.app_context():
        code = teacher_report.teacher_code(data['t'], 'E100', [data['a']])
    text = _text(client.get(f"/dean/teacher-reports/{data['t']}.pdf").data)
    assert code not in text and 'Access code' not in text


def test_other_roles_and_anonymous_are_refused(app, data, monkeypatch):
    anon = app.test_client()
    assert anon.get('/dean/teacher-reports').status_code != 200
    assert anon.get('/dean/teacher-reports/all.pdf').status_code != 200
    hod_client = app.test_client()
    with hod_client.session_transaction() as session:
        session['uid'] = data['hod']
        session['role'] = 'hod'
    assert hod_client.get('/dean/teacher-reports').status_code != 200


def test_teacher_reports_nav_returns_to_overview(app, data, monkeypatch):
    client = _dean_client(app, data, monkeypatch)
    page = client.get('/dean/teacher-reports').get_data(as_text=True)
    header = page.split('</header>', 1)[0]
    assert 'href="/dean/"' in header
    assert 'href="/dean/teacher-reports"' not in header


def test_dean_teacher_reports_hides_excel_summary_button(app, data, monkeypatch):
    from flask import url_for
    client = _dean_client(app, data, monkeypatch)
    page = client.get('/dean/teacher-reports').get_data(as_text=True)
    with app.test_request_context():
        href = url_for('summary_excel.dean_page')
    assert 'Excel summary' not in page and f'href="{href}"' not in page
    assert client.get(href).status_code == 200


def test_department_dropdown_only_when_dean_has_several_departments(app, data, monkeypatch):
    one = _dean_client(app, data, monkeypatch, which=('a',))
    assert 'name="branch_id"' not in one.get('/dean/teacher-reports').get_data(as_text=True)
    rows = [{'id': data[k], 'code': BRANCHES[k][0], 'name': BRANCHES[k][1]} for k in ('a', 'b')]
    monkeypatch.setattr(dean, '_dean_branches', lambda user, all_departments=False: rows)
    page = one.get('/dean/teacher-reports').get_data(as_text=True)
    assert 'name="branch_id"' in page and 'All my departments' in page
    assert 'AAA — A' in page and 'BBB — B' in page


@pytest.mark.parametrize('route', ('all.pdf', 'all-averages.pdf', 'all-with-average.pdf'))
def test_bulk_download_for_one_department(app, data, monkeypatch, route):
    client = _dean_client(app, data, monkeypatch, which=('a', 'b'))
    everything = _text(client.get(f'/dean/teacher-reports/{route}').data)
    only_a = client.get(f"/dean/teacher-reports/{route}?branch_id={data['a']}")
    assert only_a.status_code == 200
    assert '_AAA.pdf' in only_a.headers['Content-Disposition']
    assert 'OtherDeptSubject' not in _text(only_a.data)
    if route != 'all-averages.pdf':
        assert 'OtherDeptSubject' in everything


def test_department_download_cannot_reach_another_deans_department(app, data, monkeypatch):
    client = _dean_client(app, data, monkeypatch, which=('a',))
    for bad in (data['b'], 'abc', 99999):
        r = client.get(f'/dean/teacher-reports/all.pdf?branch_id={bad}')
        assert r.status_code == 302 and r.headers['Location'].endswith('/dean/teacher-reports')



# --- Working department: picked once on the Dean dashboard, followed everywhere ---
def _real_dean(app, data, which=('a', 'b')):
    """A Dean whose departments come from the real scope table (no monkeypatching)."""
    with app.app_context():
        dean_id = _user('dean', 'D9')
        for k in which:
            db.execute('INSERT INTO user_department_scopes(user_id, branch_id) VALUES(?,?)',
                       (dean_id, data[k]))
    client = app.test_client()
    with client.session_transaction() as session:
        session['uid'] = dean_id
        session['role'] = 'dean'
    return client, dean_id


def _pick(client, branch_id, next_url=''):
    from helpers import get_csrf
    token = get_csrf(client.get('/dean/').get_data(as_text=True))
    return client.post('/dean/department', data={'_csrf': token, 'branch_id': branch_id,
                                                 'next': next_url})


def _dashboard(client, app):
    from flask import template_rendered
    seen = []

    def grab(sender, template, context, **extra):
        if template.name == 'dean_dashboard.html':
            seen.append(context)
    template_rendered.connect(grab, app)
    try:
        html = client.get('/dean/').get_data(as_text=True)
    finally:
        template_rendered.disconnect(grab, app)
    return html, seen[-1]


def test_dashboard_shows_the_department_picker(app, data):
    client, _ = _real_dean(app, data)
    page, ctx = _dashboard(client, app)
    assert 'All departments (overall)' in page and 'action="/dean/department"' in page
    assert {r['code'] for r in ctx['dash']['rows']} == {'AAA', 'BBB'}


def test_picked_department_is_followed_by_every_dean_page(app, data):
    client, _ = _real_dean(app, data)
    r = _pick(client, data['a'])
    assert r.status_code == 302 and r.headers['Location'].endswith('/dean/')
    page, ctx = _dashboard(client, app)
    assert {r['code'] for r in ctx['dash']['rows']} == {'AAA'}
    assert 'Department shown' in page and 'of 2 authorised' in page
    assert f'value="{data["a"]}" selected' in page
    # Teacher Reports follow it: banner shown, and a download holds only A's forms
    reports = client.get('/dean/teacher-reports').get_data(as_text=True)
    assert 'Showing only' in reports and 'Show all departments' in reports
    assert 'Name E100' in reports and 'Name E200' in reports      # both teach in A
    pdf = _text(client.get('/dean/teacher-reports/all.pdf').data)
    assert 'Maths' in pdf and 'OtherDeptSubject' not in pdf
    # the other department takes over when picked (only E100 teaches in B)
    _pick(client, data['b'])
    _page, ctx = _dashboard(client, app)
    assert {r['code'] for r in ctx['dash']['rows']} == {'BBB'}
    reports = client.get('/dean/teacher-reports').get_data(as_text=True)
    assert 'Name E100' in reports and 'Name E200' not in reports
    pdf = _text(client.get('/dean/teacher-reports/all.pdf').data)
    assert 'OtherDeptSubject' in pdf and 'Maths' not in pdf


def test_show_all_departments_clears_the_choice(app, data):
    client, _ = _real_dean(app, data)
    _pick(client, data['b'])
    assert 'Name E200' not in client.get('/dean/teacher-reports').get_data(as_text=True)
    r = _pick(client, '', '/dean/teacher-reports')
    assert r.headers['Location'].endswith('/dean/teacher-reports')
    reports = client.get('/dean/teacher-reports').get_data(as_text=True)
    assert 'Name E100' in reports and 'Name E200' in reports and 'Showing only' not in reports


def test_working_department_cannot_widen_or_leak(app, data):
    client, _ = _real_dean(app, data, which=('a',))            # this Dean owns A only
    for bad in (data['b'], 'abc', '99999', '-1'):
        _pick(client, bad)
        _page, ctx = _dashboard(client, app)
        assert {r['code'] for r in ctx['dash']['rows']} == {'AAA'}
    # a saved choice that belongs to another user id is ignored
    with client.session_transaction() as session:
        session['dean_dept'] = [999999, data['b']]
    _page, ctx = _dashboard(client, app)
    assert {r['code'] for r in ctx['dash']['rows']} == {'AAA'}
    # redirects only go to Dean pages of this site
    r = _pick(client, '', 'https://evil.example/')
    assert r.headers['Location'].endswith('/dean/')
    r = _pick(client, '', '//evil.example/dean/')
    assert r.headers['Location'].endswith('/dean/')


def test_only_deans_can_set_a_department(app, data):
    anon = app.test_client()
    assert anon.post('/dean/department', data={'branch_id': '1'}).status_code in (302, 400, 401, 403)
    hod_client = app.test_client()
    with hod_client.session_transaction() as session:
        session['uid'] = data['hod']
        session['role'] = 'hod'
    assert hod_client.post('/dean/department', data={'branch_id': str(data['a'])}).status_code != 200


def test_hod_page_download_options_are_tucked_away_until_clicked(app, data, monkeypatch):
    from feedback_system import hod
    monkeypatch.setattr(hod, '_hod_branches',
                        lambda user: [{'id': data['b'], 'code': 'BBB', 'name': 'B'}])
    client = app.test_client()
    with client.session_transaction() as session:
        session['uid'] = data['hod']
        session['role'] = 'hod'
    page = client.get('/hod/teacher-reports').get_data(as_text=True)
    # no "Back to results", and one "Faculty list" button whose dialog offers PDF and Excel
    assert 'Back to results' not in page
    assert page.count('js-faculty-list') == 1
    assert 'Faculty list (PDF)' not in page and 'Faculty list (Excel)' not in page
    assert 'data-download-xlsx=' in page and 'data-download-pdf=' in page
    # no Download toggle; the three PDF downloads are always shown
    assert 'id="trp-dl-toggle"' not in page          # the extra Download toggle button is gone
    assert 'id="trp-dl-panel">' in page and 'id="trp-dl-panel" hidden' not in page   # panel always visible
    for text in ('Download all teachers', 'Download all averages', 'Full reports + overall average'):
        assert f'⬇ {text}</button>' in page            # three buttons, each a direct PDF download
    assert '/hod/teacher-reports/all' not in ''.join(l for l in page.splitlines() if '.xlsx' in l)
    assert '⬇ Excel' not in page and '⬇ PDF' not in page   # no format choice any more
    for stem in ('all', 'all-averages', 'all-with-average'):
        assert page.count(f'formaction="/hod/teacher-reports/{stem}.pdf"') == 1
