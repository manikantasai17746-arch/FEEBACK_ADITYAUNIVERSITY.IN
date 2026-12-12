"""Teacher Reports is reached from the Overview card, not the top menu."""
from test_teacher_report import _hod_client, app, data  # noqa: F401


def test_hod_menu_has_no_teacher_reports_link(app, data, monkeypatch):
    client = _hod_client(app, data, monkeypatch)
    for url in ('/hod/', '/hod/teacher-reports'):
        page = client.get(url).get_data(as_text=True)
        assert 'href="/hod/teacher-reports">Teacher Reports</a>' not in page


def test_overview_card_is_teacher_reports_not_feedback_results(app, data, monkeypatch):
    client = _hod_client(app, data, monkeypatch)
    page = client.get('/hod/').get_data(as_text=True)
    assert 'class="sec-tab" href="/hod/teacher-reports"' in page
    assert 'Feedback Results' not in page and 'id="sec-results"' not in page
