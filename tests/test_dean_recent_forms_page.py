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
