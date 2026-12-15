"""The standalone pending page uses the same filters as the dashboard chart."""
import pytest

from helpers import login
from test_hod_department_progress import app, world  # noqa: F401


@pytest.fixture
def pending_page(app, world):
    client = app.test_client()
    login(client, '/hod/login', {'emp_code': 'HODP', 'password': 'pass12345'})

    def get(qs=''):
        response = client.get('/hod/pending' + qs)
        assert response.status_code == 200
        return response.get_data(as_text=True)
    return get


def test_default_scoped_options(pending_page):
    html = pending_page()
    assert 'CSE-A' in html and 'MECH-A' in html and 'EEE-A' not in html
    assert 'Form C1' not in html and 'All Forms' not in html
    assert html.index('name="branch_id"') < html.index('name="pg_sem"')
    options = html.split('name="pg_phase"')[1].split('</select>')[0]
    assert options.count('<option') == 3
    assert '>Phase 1</option>' in options and '>Phase 2</option>' in options
    assert 'progress.xlsx' in html and 'students.pdf' not in html
    for label in ('All my departments', 'All semesters', 'All timetables', 'All phases'):
        assert f'value="all" selected>{label}</option>' in html
    assert 'Select ' not in html.split('id="pgFilters"')[1].split('</form>')[0]
    assert 'CSE: 3 eligible, 2 submitted, 1 pending' in html
    assert 'pd_form_name' not in html


def test_compare_timetables(pending_page):
    html = pending_page('?branch_id=all&pg_sem=all&pg_tt=compare&pg_phase=phase2')
    assert 'CSE · CSE-A: 3 eligible, 2 submitted, 1 pending' in html
    assert 'MECH · MECH-A: 2 eligible, 0 submitted, 2 pending' in html
    assert 'pg_tt=compare' in html


def test_empty_semester_has_no_download(pending_page):
    html = pending_page('?branch_id=all&pg_sem=99999&pg_tt=all&pg_phase=phase2')
    assert 'No published feedback forms' in html
    assert 'progress.xlsx' not in html


def test_foreign_form_is_ignored(pending_page, world):
    html = pending_page(f"?pg_form={world['eee_f1']}")
    assert 'Form E1' not in html and 'CSE: 3 eligible' in html


def test_old_form_id_alone_uses_defaults(pending_page, world):
    html = pending_page(f"?form_id={world['cse_f2']}")
    assert 'pg-chart' in html and 'pg_phase=all' in html
    assert 'MECH:' in html
