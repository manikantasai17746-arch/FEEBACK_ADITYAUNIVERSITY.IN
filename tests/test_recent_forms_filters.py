"""HOD Recent Forms: Semester / Feedback form / Form name filter row.

Stand-in data: the shared macro is rendered directly, no seeded timetable needed."""
import re

import pytest

FORMS = [
    {'id': 1, 'title': 'Phase 1', 'status': 'open', 'category': 'main', 'semester': 1, 'phase': 'phase1',
     'teachers': ['A'], 'sections': 1, 'students': 5, 'deadline_at': None,
     'deadline_passed': False, 'snapshot_subject_code': 'X', 'snapshot_subject_name': 'X'},
    {'id': 2, 'title': 'Phase 2', 'status': 'draft', 'category': 'main', 'semester': 1,
     'teachers': ['A'], 'sections': 1, 'students': 5, 'deadline_at': None,
     'deadline_passed': False, 'snapshot_subject_code': 'X', 'snapshot_subject_name': 'X'},
    {'id': 3, 'title': 'Phase 1', 'status': 'open', 'category': 'lab', 'semester': 2,
     'teachers': ['B'], 'sections': 1, 'students': 5, 'deadline_at': None,
     'deadline_passed': False, 'snapshot_subject_code': 'Y', 'snapshot_subject_name': 'Y'},
    {'id': 4, 'title': 'Mid Review', 'status': 'closed', 'category': None, 'semester': None, 'phase': 'phase1',
     'teachers': [], 'sections': 1, 'students': 5, 'deadline_at': None,
     'deadline_passed': False, 'snapshot_subject_code': None, 'snapshot_subject_name': None},
]


def _render(app, forms):
    with app.test_request_context('/hod/dashboard'):
        tpl = app.jinja_env.from_string(
            "{% from '_hod_recent_forms.html' import hod_recent_forms with context %}"
            "{{ hod_recent_forms(forms, '/hod/dashboard') }}")
        return tpl.render(forms=forms, csrf_token=lambda: 'x')


def _opts(html, sel_id):
    block = html.split(f'id="{sel_id}"')[1].split('</select>')[0]
    return re.findall(r'<option value="([^"]*)"', block)


def test_filter_row_has_all_three_filters(app):
    html = _render(app, FORMS)
    assert _opts(html, 'rfSem') == ['', '1', '2']
    # a form with no category counts as Main; only categories that exist are offered
    assert _opts(html, 'rfCat') == ['', 'main', 'lab']
    assert _opts(html, 'rfName') == ['', 'Mid Review', 'Phase 1', 'Phase 2']
    for label in ('Semester', 'Feedback form', 'Form name'):
        assert f'>{label}</label>' in html


def test_rows_carry_category_and_name_for_the_filters(app):
    html = _render(app, FORMS)
    rows = re.findall(r'<tr data-status="[^"]*"[^>]*data-cat="([^"]*)" data-name="([^"]*)"', html)
    assert rows == [('main', 'Phase 1'), ('main', 'Phase 2'), ('lab', 'Phase 1'),
                    ('main', 'Mid Review')]


def test_existing_controls_still_present(app):
    html = _render(app, FORMS)
    for needle in ('data-flt="all"', 'data-flt="draft"', 'id="rfQ"', 'data-act="open"'):
        assert needle in html


def test_bulk_publish_is_gone_but_row_buttons_stay(app):
    html = _render(app, FORMS)
    for gone in ('rfPubSel', 'Publish selected', 'Select all drafts', 'name="form_ids"', 'rfAll'):
        assert gone not in html
    assert html.count('Publish to students') == 1      # the one draft row keeps its own button


def test_no_forms_shows_empty_message_and_no_filters(app):
    html = _render(app, [])
    assert 'No forms yet' in html and 'id="rfCat"' not in html


def test_hod_cannot_manage_existing_forms(app):
    html = _render(app, FORMS)
    for control in ('Change deadline', 'Close feedback', 'Reopen', 'rfDlForm', 'rfScopePh'):
        assert control not in html


def test_timetable_filter_lists_natural_sorted_timetables_and_tags_rows(app):
    forms = [dict(FORMS[0], id=11, timetable='Time Table-10'),
             dict(FORMS[1], id=12, timetable='Time Table-2'),
             dict(FORMS[2], id=13, timetable='Time Table-2'),
             dict(FORMS[3], id=14, timetable=None)]
    html = _render(app, forms)
    assert '>Timetable</label>' in html
    # unique, and 2 sorts before 10 (not alphabetically)
    assert _opts(html, 'rfTT') == ['', 'Time Table-2', 'Time Table-10']
    assert re.findall(r'data-name="[^"]*" data-tt="([^"]*)"', html) == [
        'Time Table-10', 'Time Table-2', 'Time Table-2', '']


def test_timetable_filter_hidden_when_no_form_has_a_timetable(app):
    assert 'id="rfTT"' not in _render(app, FORMS)
