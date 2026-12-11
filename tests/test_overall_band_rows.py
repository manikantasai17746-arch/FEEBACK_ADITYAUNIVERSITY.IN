"""Comparison front view: one card per teacher + subject, scored on the overall % of all phases."""
from feedback_system import hod


def _row(form_id, score, published, **kw):
    base = {'form_id': form_id, 'overall_score': score, 'published_at': published,
            'teacher_user_id': 7, 'subject_code': 'EC705', 'timetable_id': 57,
            'category': 'main', 'valid_responses': 4}
    base.update(kw)
    return base


def test_phases_collapse_to_one_overall_row():
    rows = hod._overall_rows([_row(1, 51.67, '2026-12-10 09:00'), _row(2, 75.71, '2026-12-10 10:00')])
    assert len(rows) == 1
    r = rows[0]
    assert r['overall_score'] == 63.69          # average of both phases, not phase 1 alone
    assert r['phase_count'] == 2 and r['form_id'] == 2 and r['valid_responses'] == 8


def test_other_subjects_and_categories_are_not_combined():
    rows = hod._overall_rows([
        _row(1, 50, '2026-12-10'), _row(2, 70, '2026-12-11'),
        _row(3, 90, '2026-12-10', subject_code='EC704'),
        _row(4, 80, '2026-12-10', category='lab'),
    ])
    assert len(rows) == 3
