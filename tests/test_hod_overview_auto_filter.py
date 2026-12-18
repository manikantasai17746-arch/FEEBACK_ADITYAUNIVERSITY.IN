"""HOD Overview: the Department and Semester filters apply as soon as they are changed."""
import re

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
