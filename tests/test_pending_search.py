"""The pending chart replaces the searchable teacher list."""
from test_hod_feedback_second_and_results import app, client  # noqa: F401
from test_pending_all_categories import _three_forms  # noqa: F401


def test_pending_chart_replaces_search(app, client):
    c, _, _ = _three_forms(app, client)
    for path in ('/hod/', '/hod/pending'):
        html = c.get(path).get_data(as_text=True)
        assert 'hod_pending_search' not in html and 'pd-row' not in html
        assert 'id="pdQ"' not in html and 'id="pdMount"' not in html
        assert 'name="pg_tt"' in html and 'hod_progress_chart.js' in html
        if path == '/hod/':
            assert html.index('id="sec-pending"') < html.index('id="progress"')
