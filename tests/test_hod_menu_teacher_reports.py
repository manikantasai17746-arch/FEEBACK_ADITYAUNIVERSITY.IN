"""The HOD menu links to Teacher Reports (and marks it active on that page)."""
from test_teacher_report import _hod_client, app, data  # noqa: F401


def test_hod_menu_has_teacher_reports(app, data, monkeypatch):
    client = _hod_client(app, data, monkeypatch)
    link = 'href="/hod/teacher-reports">Teacher Reports</a>'
    overview = client.get('/hod/').get_data(as_text=True)
    assert link in overview and 'aria-current="page" href="/hod/teacher-reports"' not in overview
    page = client.get('/hod/teacher-reports').get_data(as_text=True)
    assert 'class="active" aria-current="page" href="/hod/teacher-reports">Teacher Reports</a>' in page


def test_overview_card_is_teacher_reports_not_feedback_results(app, data, monkeypatch):
    client = _hod_client(app, data, monkeypatch)
    page = client.get('/hod/').get_data(as_text=True)
    assert 'class="sec-tab" href="/hod/teacher-reports"' in page
    assert 'Feedback Results' not in page and 'id="sec-results"' not in page
