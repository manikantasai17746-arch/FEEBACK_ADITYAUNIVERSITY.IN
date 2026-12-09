"""HOD pending page filters: Feedback form (Main/Second/Lab) and Form name (Phase 1 ...).

Stand-in data, so it needs no seeded timetable: the page's own queries are stubbed."""
import re

import pytest

from feedback_system import hod, teacher_report

FORMS = [
    {'id': 1, 'title': 'Phase 1', 'status': 'open', 'category': 'main', 'deadline_at': None,
     'subject_code': 'A', 'subject_name': 'A', 'semester': 1},
    {'id': 2, 'title': 'Phase 2', 'status': 'open', 'category': 'main', 'deadline_at': None,
     'subject_code': 'A', 'subject_name': 'A', 'semester': 1},
    {'id': 3, 'title': 'Phase 1', 'status': 'open', 'category': 'lab', 'deadline_at': None,
     'subject_code': 'A', 'subject_name': 'A', 'semester': 1},
    {'id': 4, 'title': 'Mid Review', 'status': 'open', 'category': 'second', 'deadline_at': None,
     'subject_code': 'B', 'subject_name': 'B', 'semester': 2},
]
ENTRY = {1: ('T-main-p1', '101'), 2: ('T-main-p2', '102'), 3: ('T-lab-p1', '103'),
         4: ('T-second', '104')}


@pytest.fixture()
def pending_page(app, monkeypatch):
    def entries(fid):
        name, emp = ENTRY[fid]
        return [{'teacher_user_id': fid, 'teacher_name': name, 'emp_code': emp,
                 'subjects': ['S'], 'eligible': 5, 'submitted': 4, 'pending': 1,
                 'pending_rolls': ['R1']}]
    monkeypatch.setattr(hod, '_hod_branches', lambda u: [{'id': 1}])
    monkeypatch.setattr(hod.db, 'query', lambda *a, **k: [dict(f) for f in FORMS])
    monkeypatch.setattr(hod.services, 'pending_by_teacher', entries)
    monkeypatch.setattr(hod.services, 'deadline_passed', lambda f: False)
    monkeypatch.setattr(teacher_report, 'teacher_code', lambda *args, **kwargs: 'TESTCODE')
    monkeypatch.setattr(teacher_report, 'enabled_branch_ids', lambda: set())
    monkeypatch.setattr(hod, '_hod_form_or_403',
                        lambda fid: next(f for f in FORMS if f['id'] == fid))
    monkeypatch.setattr(hod, 'current_user', lambda: {'name': 'HOD', 'role': 'hod', 'id': 1})

    def get(qs=''):
        with app.test_request_context('/hod/pending' + qs):
            html = hod.pending.__wrapped__()
        teachers = re.findall(r'<strong>(T-[a-z0-9-]+)</strong>', html)
        names = re.findall(r'<option value="([^"]+)"[^>]*>([^<]+)</option>',
                           html.split('id="pd_form_name"')[1].split('</select>')[0]) \
            if 'id="pd_form_name"' in html else []
        return html, teachers, [v for v, _l in names]
    return get


def test_default_lists_every_open_form_and_all_names(pending_page):
    html, teachers, names = pending_page()
    assert teachers == ['T-lab-p1', 'T-main-p1', 'T-main-p2', 'T-second']
    assert names == ['Mid Review', 'Phase 1', 'Phase 2']
    assert 'name="category"' in html and 'name="form_id"' not in html


def test_feedback_form_filter_limits_form_names_and_rows(pending_page):
    _html, teachers, names = pending_page('?category=main')
    assert teachers == ['T-main-p1', 'T-main-p2'] and names == ['Phase 1', 'Phase 2']
    _html, teachers, names = pending_page('?category=second')
    assert teachers == ['T-second'] and names == ['Mid Review']


def test_form_name_filter_combines_with_feedback_form(pending_page):
    _html, teachers, _n = pending_page('?form_name=Phase+1')
    assert teachers == ['T-lab-p1', 'T-main-p1']
    html, teachers, _n = pending_page('?category=main&form_name=Phase+2')
    assert teachers == ['T-main-p2']
    assert re.search(r'<option value="Phase 2" selected', html)


def test_form_name_that_does_not_exist_for_the_category_is_ignored(pending_page):
    # "Phase 2" has no Lab form: the filter falls back to all names instead of an empty page
    _html, teachers, _n = pending_page('?category=lab&form_name=Phase+2')
    assert teachers == ['T-lab-p1']
    _html, teachers, _n = pending_page('?form_name=Nope')
    assert len(teachers) == 4


def test_old_form_id_links_still_show_that_one_form(pending_page):
    _html, teachers, names = pending_page('?form_id=2')
    assert teachers == ['T-main-p2'] and names == ['Phase 2']
