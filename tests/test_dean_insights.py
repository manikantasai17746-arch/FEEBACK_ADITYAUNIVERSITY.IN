"""Dean-only performance trends with synthetic data."""
import json
import re

from helpers import login
from test_dean_performance_interactions import app, world, _login  # noqa: F401

URL = '/dean/performance/insights'


def test_scoped_scores_and_navigation(app, world):
    for dean, expected in [('PDEAN1', {'TA1', 'TA3', 'TB1'}), ('PDEAN2', {'TM1'})]:
        page = _login(app, dean).get(URL)
        assert page.status_code == 200
        html = page.text
        assert html.index('>Comparison</a>') < html.index('>Analytics</a>') < html.index('>Actions</a>')
        payload = json.loads(re.search(r'id="insights-data"[^>]*>(.*?)</script>', html, re.S)[1])
        assert 'id=semester aria-label="Semester"' in html
        assert {r['semester'] for r in payload['records']} == {'Semester 3'}
        assert {r['code'] for r in payload['records']} == expected
        assert all(r['year'] == '2026-27' and r['score'] is not None for r in payload['records'])
        assert not any('email' in r or 'criteria' in r for r in payload['records'])


def test_hod_and_anonymous_cannot_access(app, world):
    client = app.test_client()
    assert client.get(URL).status_code == 302
    login(client, '/hod/login', {'emp_code': 'PHODA', 'password': 'pass12345'})
    assert client.get(URL).status_code == 403


def test_empty_scores(app, world, monkeypatch):
    from feedback_system import scoring
    monkeypatch.setattr(scoring, 'faculty_scores_for_branches', lambda *args, **kwargs: [])
    assert 'No scored feedback' in _login(app, 'PDEAN1').get(URL).text
