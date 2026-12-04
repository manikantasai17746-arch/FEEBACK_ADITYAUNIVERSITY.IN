"""One overall score per subject and phase, pooled over all of a teacher's classes."""
from feedback_system import db, scoring


def test_pool_weights_by_answers_not_by_percent():
    # 60% over 5 answers and 80% over 50 answers: pooled is 78.2%, a plain average would be 70%
    rows = [{'earned': 3, 'possible': 5, 'valid_responses': 1},
            {'earned': 40, 'possible': 50, 'valid_responses': 9}]
    out = scoring.pool_scores(rows)
    assert out['overall_score'] == round(43 / 55 * 100, 2) and out['hidden'] is False


def test_pool_applies_threshold_to_total_responses():
    rows = [{'earned': 3, 'possible': 5, 'valid_responses': 2},
            {'earned': 2, 'possible': 3, 'valid_responses': 2}]
    out = scoring.pool_scores(rows)                 # 4 responses < 5
    assert out['overall_score'] is None and out['hidden'] is True
    assert scoring.pool_scores(rows, min_responses=4)['overall_score'] == round(5 / 8 * 100, 2)


def test_pool_with_no_scoreable_answers_is_none():
    out = scoring.pool_scores([{'earned': 0, 'possible': 0, 'valid_responses': 9}])
    assert out['overall_score'] is None and out['reason'] == 'No scoreable answers'


def test_stats_show_one_score_per_phase_across_classes(app, monkeypatch):
    from feedback_system import admin
    forms = [
        {'form_id': 1, 'subject_name': 'Agile', 'category': 'main', 'branch_id': 1,
         'academic_year_id': None, 'semester_id': None, 'timetable_id': 1,
         'valid_responses': 1, 'earned': 1, 'possible': 5},      # T1 phase1, superseded
        {'form_id': 4, 'subject_name': 'Agile', 'category': 'main', 'branch_id': 1,
         'academic_year_id': None, 'semester_id': None, 'timetable_id': 1,
         'valid_responses': 1, 'earned': 3, 'possible': 5},      # T1 phase1, newest
        {'form_id': 2, 'subject_name': 'Agile', 'category': 'main', 'branch_id': 1,
         'academic_year_id': None, 'semester_id': None, 'timetable_id': 3,
         'valid_responses': 9, 'earned': 36, 'possible': 50},    # T3 phase1
        {'form_id': 3, 'subject_name': 'Agile', 'category': 'main', 'branch_id': 1,
         'academic_year_id': None, 'semester_id': None, 'timetable_id': 6,
         'valid_responses': 10, 'earned': 40, 'possible': 50},   # T6 phase2
    ]
    phases = [{'id': 1, 'phase': 'phase1'}, {'id': 2, 'phase': 'phase1'},
              {'id': 3, 'phase': 'phase2'}, {'id': 4, 'phase': 'phase1'}]
    monkeypatch.setattr(scoring, 'faculty_scores_for_branches', lambda *a, **k: [dict(f) for f in forms])
    real = db.query
    monkeypatch.setattr(db, 'query', lambda sql, args=(), one=False:
                        phases if 'SELECT id, phase' in sql else real(sql, args, one))
    with app.app_context():
        rows = admin._current_phase_scores(1)
    assert len(rows) == 1, rows                       # one row for the subject, not one per class
    row = rows[0]
    assert row['phase1'] == '70.9'                    # (3 + 36) / (5 + 50), newest T1 form only
    assert row['phase2'] == '80.0'                    # single class in phase 2
    assert len(row['class_names']) == 3


def test_simple_overall_averages_the_two_phases():
    from feedback_system import admin
    assert admin._simple_overall(60.0, 80.0) == 70.0
    assert admin._simple_overall(60.0, None) == 60.0      # only one phase available
    assert admin._simple_overall(None, None) is None


def test_overall_by_year_covers_old_and_current_rows():
    from feedback_system import admin
    rows = [{'subject': 'DS', 'semester': 3, 'year': '2026-27', 'phase1': 81.0, 'phase2': 79.5}]
    current = [{'subject': 'ML', 'semester': 5, 'year': '2026-27', 'phase1': '64.2', 'phase2': 'No data'}]
    out = admin._overall_by_year(rows, current)
    by = {o['subject']: o for o in out}
    assert by['DS']['overall'] == 80.2 and by['DS']['source'] == 'Old data'
    assert by['ML']['overall'] == 64.2 and by['ML']['phase2'] is None
