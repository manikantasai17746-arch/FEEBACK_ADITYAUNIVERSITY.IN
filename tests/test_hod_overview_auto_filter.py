"""HOD Overview: the Department and Semester filters apply as soon as they are changed."""
import re

from feedback_system import hod
from test_teacher_report import _hod_client, app, data  # noqa: F401


def test_overview_filters_apply_on_change_without_buttons(app, data, monkeypatch):
    page = _hod_client(app, data, monkeypatch).get('/hod/').get_data(as_text=True)
    form = re.search(r'<form[^>]*dept-pick.*?</form>', page, re.S).group(0)
    assert 'id="deptPick"' in form and 'id="semPick"' in form
    # Changing the department clears the semester (its list differs per department), then submits.
    assert re.search(r'id="deptPick"[^>]*onchange="this\.form\.semester_id\.value=\'\';this\.form\.submit\(\)"', form)
    assert re.search(r'id="semPick"[^>]*onchange="this\.form\.submit\(\)"', form)
    # No visible Apply / Reset buttons (a no-JavaScript fallback lives inside <noscript>).
    visible = re.sub(r'<noscript>.*?</noscript>', '', form, flags=re.S)
    assert 'Apply filter' not in visible and 'Reset' not in visible


def test_semester_filter_lists_semesters_of_unpublished_departments(app, data, monkeypatch):
    """The Semester list follows the selected departments, not only the Dean-published ones."""
    monkeypatch.setattr(hod.hod_release, 'released_phase_map', lambda *a, **k: {})   # nothing published
    page = _hod_client(app, data, monkeypatch).get('/hod/').get_data(as_text=True)
    select = re.search(r'<select id="semPick".*?</select>', page, re.S).group(0)
    values = re.findall(r'<option value="(\d*)"', select)
    assert values[0] == '' and len(values) > 1, select
