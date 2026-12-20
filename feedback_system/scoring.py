"""Central faculty performance scoring service.

One source of truth for overall marks (out of 100), criterion-wise scores,
rating distributions, and historical comparison. Used by HOD dashboard,
Dean dashboard, API endpoints and PDF exports so all numbers always agree.

Rules (Change 11 / 12):
- Score = (earned points / maximum possible points) * 100
- Scale prefers option labels (Excellent=5 … Poor=1); falls back to
  question_options.value when the label is not a known rating.
- Unanswered / text-only items are excluded from both numerator and denominator.
- Zero valid responses → overall = None ("N/A"), never 0.
- Minimum response threshold (default 5) hides aggregates below the threshold.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from . import db

# Default rating scale labels → points (used only when option.value is NULL)
DEFAULT_SCALE = {
    'excellent': 5,
    'very good': 4,
    'verygood': 4,
    'good': 3,
    'average': 2,
    'poor': 1,
    'very poor': 1,
    'verypoor': 1,
    'bad': 1,
    'fair': 2,
    'satisfactory': 3,
    'unsatisfactory': 1,
}

MIN_RESPONSE_THRESHOLD = 1

# The rating scale used by NEW forms (college report format).  "Good" and
# "Average" mean one step higher here than on the older scale (Excellent, Very
# Good, Good, Average, Poor), so a question is recognised by its "Below average"
# option.  Weights are the same position by position on both scales.
FIVE_POINT_SCALE = (('Excellent', 5), ('Good', 4), ('Average', 3),
                    ('Below average', 2), ('Poor', 1))
_NEW_POINTS = {label.lower(): value for label, value in FIVE_POINT_SCALE}
# Simple 5-4-3-2-1 marking: share = points / 5
# (Excellent 100%, Good 80%, Average 60%, Below average 40%, Poor 20%).
_NEW_SHARE = {label: points / 5.0 for label, points in _NEW_POINTS.items()}
_LABEL_ORDER = ('excellent', 'very good', 'good', 'average', 'below average',
                'fair', 'poor', 'bad', 'very poor')


def five_point_options() -> List[dict]:
    return [{'label': label, 'value': value} for label, value in FIVE_POINT_SCALE]


def is_new_scale(options) -> bool:
    return any((o.get('label') or '').strip().lower() == 'below average'
               for o in options or [])


def new_scale_points(label) -> Optional[int]:
    return _NEW_POINTS.get((label or '').strip().lower())


def rating_rank(label) -> int:
    """Sort key for rating labels, best first (exact match, then substring)."""
    lab = (label or '').strip().lower()
    if lab in _LABEL_ORDER:
        return _LABEL_ORDER.index(lab)
    return next((i for i, o in enumerate(_LABEL_ORDER) if o in lab), 99)


def _form_is_closed(status: Optional[str], deadline_at: Optional[str]) -> bool:
    """True once a form no longer accepts feedback.

    That is status 'closed' / 'archived', or an 'open' form whose deadline has
    already passed (the status flip happens lazily on web requests, so the
    deadline is checked here too and the numbers never depend on that sweep).
    """
    if status in ('closed', 'archived'):
        return True
    if status == 'open' and deadline_at:
        return str(deadline_at) <= datetime.utcnow().isoformat(timespec='seconds')
    return False


def _option_points(opt: dict) -> Optional[int]:
    """Return numeric points for an option, or None if it is not scoreable.

    Prefer label-based scale (Excellent=5 … Poor=1) so older forms that stored
    sequential values (Excellent=1, Good=2, …) still score correctly.
    """
    label = (opt.get('label') or '').strip().lower()
    if label == 'below average':
        return _NEW_POINTS[label]
    if label in DEFAULT_SCALE:
        return DEFAULT_SCALE[label]
    first = label.split()[0] if label else ''
    if first in DEFAULT_SCALE:
        return DEFAULT_SCALE[first]
    for key, pts in DEFAULT_SCALE.items():
        if key in label:
            return pts
    if opt.get('value') is not None:
        try:
            return int(opt['value'])
        except (TypeError, ValueError):
            pass
    return None


def _answer_share(a: dict, max_pts: Optional[int]) -> Optional[float]:
    """Fraction (0..1) of a question's marks earned by one answer.

    This is the ONE scale used everywhere: the Score / 100 and the marks both
    come from it, so they can never disagree.  Known rating labels use
    ``RATING_SHARE`` (Excellent 100%, Very Good 75%, Good 50%, Average 37.5%,
    Poor 25%); any other option falls back to its points out of the question's
    best option.  Returns None when the answer cannot be scored.
    """
    label = (a.get('label') or str(a.get('value') or '')).strip()
    if a.get('new_scale') and label.lower() in _NEW_SHARE:
        return _NEW_SHARE[label.lower()]
    share = rating_share(label)
    if share is not None:
        return share
    pts = _option_points(a)
    if pts is None or not max_pts:
        return None
    return min(1.0, pts / max_pts)


def _question_max_points(options: List[dict]) -> Optional[int]:
    pts = [p for p in (_option_points(o) for o in options) if p is not None]
    return max(pts) if pts else None


def form_rating_questions(form_id: int) -> List[dict]:
    """Return scoreable (rating / single_choice with numeric options) questions."""
    return _load_form_data([form_id], with_answers=False)['questions'].get(form_id, [])


def _session_filter(session_ids, alias='s'):
    """SQL fragment + args limiting submissions to given teaching sessions."""
    ids = [int(i) for i in (session_ids or [])]
    if not ids:
        return '', ()
    return f' AND {alias}.session_id IN ({",".join("?" * len(ids))})', tuple(ids)


_CHUNK = 400   # max form ids per SQL statement (keeps parameter lists small)


def _chunks(ids):
    for i in range(0, len(ids), _CHUNK):
        yield ids[i:i + _CHUNK]


def _load_form_data(form_ids, session_ids=None, with_answers=True) -> Dict[str, Any]:
    """Fetch everything the scoring maths needs for MANY forms in a few queries.

    Before, every form cost one query for its questions, one more per question
    for the options, one for the submission count and one for the answers
    (~13 round trips per form, run twice per row on the performance pages).
    Now the whole set costs 4 queries regardless of how many forms there are:
    questions, options, submission counts, and answers pre-counted by the
    database (GROUP BY) so no per-answer row ever crosses the network.

    Returns {'questions': {fid: [scoreable question dicts with options]},
             'sub_count': {fid: int},
             'answers':   {fid: [ {question_id,label,value,position,n} ... ]},
             'closed':    {fid: bool}  (feedback no longer accepted)}
    """
    ids = list(dict.fromkeys(int(i) for i in form_ids if i))
    out: Dict[str, Any] = {'questions': {i: [] for i in ids},
                           'sub_count': {i: 0 for i in ids},
                           'answers': {i: [] for i in ids},
                           'closed': {i: False for i in ids}}
    if not ids:
        return out

    for chunk in _chunks(ids):
        ph = ','.join('?' * len(chunk))
        qrows = db.query(
            f'SELECT * FROM form_questions WHERE form_id IN ({ph}) '
            f'ORDER BY form_id, position, id', tuple(chunk))
        opts_by_q: Dict[int, List[dict]] = defaultdict(list)
        for o in db.query(
                f"""SELECT qo.* FROM question_options qo
                    JOIN form_questions fq ON fq.id = qo.question_id
                    WHERE fq.form_id IN ({ph})
                    ORDER BY qo.question_id, qo.position, qo.id""", tuple(chunk)):
            opts_by_q[o['question_id']].append(dict(o))
        for q in qrows:
            q = dict(q)
            opts = opts_by_q.get(q['id'], [])
            q['options'] = opts
            if q['qtype'] in ('rating', 'single_choice') and _question_max_points(opts) is not None:
                out['questions'][q['form_id']].append(q)
        if not with_answers:
            continue

        sf, sargs = _session_filter(session_ids, 'submissions')
        for r in db.query(
                f'SELECT form_id, COUNT(*) AS c FROM submissions '
                f'WHERE form_id IN ({ph}){sf} GROUP BY form_id',
                tuple(chunk) + sargs):
            out['sub_count'][r['form_id']] = r['c']

        for r in db.query(
                f'SELECT id, status, deadline_at FROM feedback_forms '
                f'WHERE id IN ({ph})', tuple(chunk)):
            out['closed'][r['id']] = _form_is_closed(r['status'], r['deadline_at'])

        sf2, sargs2 = _session_filter(session_ids, 's')
        for r in db.query(
                f"""SELECT s.form_id, a.question_id, qo.label, qo.value, qo.position,
                           COUNT(*) AS n
                    FROM answers a
                    JOIN submissions s ON s.id = a.submission_id
                    LEFT JOIN question_options qo ON qo.id = a.option_id
                    WHERE s.form_id IN ({ph}) AND a.option_id IS NOT NULL{sf2}
                    GROUP BY s.form_id, a.question_id, a.option_id,
                             qo.label, qo.value, qo.position
                    ORDER BY MIN(a.id)""",
                tuple(chunk) + sargs2):
            out['answers'][r['form_id']].append(dict(r))

        # Phase 5B: answers stored in the anonymous feedback_responses table
        # (no student / submission column).  Same row shape as above; the scoring
        # maths sums `n`, so legacy + 5B rows of one form combine correctly.
        sf3, sargs3 = _session_filter(session_ids, 'r')
        for r in db.query(
                f"""SELECT r.form_id, r.question_id, qo.label, qo.value, qo.position,
                           COUNT(*) AS n
                    FROM feedback_responses r
                    LEFT JOIN question_options qo ON qo.id = r.option_id
                    WHERE r.form_id IN ({ph}) AND r.option_id IS NOT NULL{sf3}
                    GROUP BY r.form_id, r.question_id, r.option_id,
                             qo.label, qo.value, qo.position
                    ORDER BY MIN(r.id)""",
                tuple(chunk) + sargs3):
            out['answers'][r['form_id']].append(dict(r))
    new_ids = {q['id'] for qs in out['questions'].values() for q in qs
               if is_new_scale(q['options'])}
    for rows in out['answers'].values():
        for r in rows:
            r['new_scale'] = r['question_id'] in new_ids
    return out


def _scores_from_data(form_id: int, min_responses: int, data: Dict[str, Any]) -> Dict[str, Any]:
    """Overall / per-criterion scores for one form from pre-loaded data."""
    questions = data['questions'].get(form_id, [])
    if not questions:
        return {
            'form_id': form_id,
            'overall_score': None,
            'valid_responses': 0,
            'criteria': [],
            'distribution': {},
            'hidden': True,
            'reason': 'No scoreable questions',
        }

    sub_count = data['sub_count'].get(form_id, 0)
    if sub_count < min_responses:
        return {
            'form_id': form_id,
            'overall_score': None,
            'valid_responses': sub_count,
            'criteria': [],
            'distribution': {},
            'hidden': True,
            'reason': f'Fewer than {min_responses} responses',
        }

    qids = {q['id'] for q in questions}
    by_q: Dict[int, List[dict]] = defaultdict(list)
    for r in data['answers'].get(form_id, []):
        if r['question_id'] in qids:
            by_q[r['question_id']].append(r)

    criteria = []
    total_earned = 0.0
    total_max = 0.0
    distribution: Dict[int, dict] = {}

    for q in questions:
        opts = q['options']
        max_pts = _question_max_points(opts)
        if max_pts is None:
            continue
        answers = by_q.get(q['id'], [])
        earned = 0.0
        scored_n = 0
        # Rating distribution: label → count
        dist_counts: Dict[str, int] = {o['label']: 0 for o in opts}
        for a in answers:
            share = _answer_share(a, max_pts)
            if share is None:
                continue
            n = a['n']
            earned += share * n
            scored_n += n
            lbl = a.get('label') or str(a.get('value'))
            dist_counts[lbl] = dist_counts.get(lbl, 0) + n

        if scored_n == 0:
            crit_score = None
        else:
            crit_score = round((earned / scored_n) * 100, 2)
            total_earned += earned
            total_max += scored_n

        pct_dist = {}
        for lbl, cnt in dist_counts.items():
            pct_dist[lbl] = {
                'count': cnt,
                'pct': round((cnt / scored_n) * 100, 1) if scored_n else 0.0,
            }

        criteria.append({
            'question_id': q['id'],
            'text': q['text'],
            'position': q['position'],
            'score': crit_score,
            'valid_answers': scored_n,
            'max_points': max_pts,
            'distribution': pct_dist,
        })
        distribution[q['id']] = pct_dist

    overall = None
    if total_max > 0:
        overall = round((total_earned / total_max) * 100, 2)

    return {
        'form_id': form_id,
        'overall_score': overall,
        'valid_responses': sub_count,
        'criteria': criteria,
        'distribution': distribution,
        'hidden': False,
        'reason': None,
    }


def compute_form_scores(form_id: int, min_responses: int = MIN_RESPONSE_THRESHOLD,
                        session_ids=None) -> Dict[str, Any]:
    """Aggregate scores for one feedback form.

    Returns dict with:
      overall_score (float|None), valid_responses (int),
      criteria (list of criterion dicts), distribution (per-question),
      hidden (bool) — True when below min_responses threshold.
    """
    data = _load_form_data([form_id], session_ids)
    return _scores_from_data(form_id, min_responses, data)


def compute_form_scores_bulk(form_ids, min_responses: int = MIN_RESPONSE_THRESHOLD,
                             data=None) -> Dict[int, Dict[str, Any]]:
    """:func:`compute_form_scores` for many forms in 4 queries total."""
    ids = list(dict.fromkeys(int(i) for i in form_ids if i))
    data = data or _load_form_data(ids)
    return {fid: _scores_from_data(fid, min_responses, data) for fid in ids}


def faculty_scores_for_branches(
    branch_ids: List[int],
    *,
    academic_year_id: Optional[int] = None,
    semester_id: Optional[int] = None,
    subject_code: Optional[str] = None,
    form_id: Optional[int] = None,
    teacher_user_id: Optional[int] = None,
    timetable_ids: Optional[List[int]] = None,
    subject_codes: Optional[List[str]] = None,
    teacher_user_ids: Optional[List[int]] = None,
    min_responses: int = MIN_RESPONSE_THRESHOLD,
    category: Optional[str] = None,
    phase: Optional[str] = None,
    phase_releases: Optional[dict] = None,
) -> List[dict]:
    """Marks-sheet rows for faculty in the given branches.

    Each row: teacher info, form info, overall_score, valid_responses, criteria summary.
    """
    if not branch_ids:
        return []

    ph = ','.join('?' * len(branch_ids))
    sql = f"""
        SELECT ff.id AS form_id, ff.title, ff.status, ff.published_at,
               ff.snapshot_subject_code AS subject_code,
               ff.snapshot_subject_name AS subject_name,
               ff.snapshot_branch AS branch_code,
               ff.category,
               ff.phase,
               ff.academic_year_id, ff.semester_id, ff.branch_id, ff.timetable_id,
               COALESCE(NULLIF(ff.snapshot_timetable, ''),
                        (SELECT tt.code FROM timetables tt WHERE tt.id=ff.timetable_id)) AS class_code,
               u.id AS teacher_user_id,
               u.name AS teacher_name, u.emp_code AS teacher_emp_code,
               (SELECT COUNT(*) FROM submissions s WHERE s.form_id = ff.id) AS response_count
        FROM feedback_forms ff
        LEFT JOIN class_sessions cs ON cs.id = ff.session_id
        LEFT JOIN second_faculty_assignments sfa
               ON sfa.id = ff.second_faculty_assignment_id AND ff.category = 'second'
        LEFT JOIN users u ON u.id = (CASE WHEN ff.category = 'second'
                                          THEN sfa.second_teacher_user_id
                                          ELSE cs.teacher_user_id END)
        WHERE ff.branch_id IN ({ph})
          AND ff.is_deleted = 0
          AND ff.status IN ('open', 'closed', 'archived')
    """
    params: list = list(branch_ids)
    if phase_releases is not None:
        allowed = [(branch, sorted(phases)) for branch, phases in phase_releases.items()
                   if branch in branch_ids and phases]
        if not allowed:
            sql += ' AND 0'
        else:
            clauses = []
            for branch, phases in allowed:
                if '*' in phases:
                    clauses.append('(ff.branch_id=?)')
                    params.append(branch)
                    continue
                whole = [p for p in phases if '@' not in p]
                if whole:
                    clauses.append(
                        f"(ff.branch_id=? AND ff.phase IN ({','.join('?' * len(whole))}))")
                    params.extend([branch, *whole])
                for entry in phases:
                    if '@' not in entry:
                        continue
                    released_phase, number = entry.split('@')
                    if released_phase in whole:
                        continue
                    clauses.append(
                        "(ff.branch_id=? AND ff.phase=? AND COALESCE("
                        "(SELECT sm.number FROM semesters sm WHERE sm.id=ff.semester_id), "
                        "ff.snapshot_semester)=?)")
                    params.extend([branch, released_phase, int(number)])
            sql += ' AND (' + ' OR '.join(clauses) + ')'
    if academic_year_id:
        sql += ' AND ff.academic_year_id = ?'
        params.append(academic_year_id)
    if semester_id:
        sql += ' AND ff.semester_id = ?'
        params.append(semester_id)
    if category:
        sql += ' AND ff.category = ?'
        params.append(category)
    if phase:
        sql += ' AND ff.phase = ?'
        params.append(phase)
    if subject_code:
        sql += ' AND (ff.subject_code = ? OR ff.snapshot_subject_code = ?)'
        params.extend([subject_code, subject_code])
    if form_id:
        sql += ' AND ff.id = ?'
        params.append(form_id)
    if teacher_user_id:
        sql += ' AND u.id = ?'
        params.append(teacher_user_id)
    if teacher_user_ids:
        sql += ' AND u.id IN (' + ','.join('?' * len(teacher_user_ids)) + ')'
        params.extend(teacher_user_ids)
    if subject_codes:
        _sph = ','.join('?' * len(subject_codes))
        sql += (f' AND (ff.subject_code IN ({_sph})'
                f' OR ff.snapshot_subject_code IN ({_sph}))')
        params.extend(subject_codes)
        params.extend(subject_codes)
    if timetable_ids:
        sql += ' AND ff.timetable_id IN (' + ','.join('?' * len(timetable_ids)) + ')'
        params.extend(timetable_ids)
    sql += ' ORDER BY u.name, ff.id'

    forms = db.query(sql, tuple(params))
    all_scores = compute_form_scores_bulk([f['form_id'] for f in forms],
                                          min_responses=min_responses)
    rows = []
    for f in forms:
        f = dict(f)
        scores = all_scores[f['form_id']]
        f['overall_score'] = scores['overall_score']
        f['valid_responses'] = scores['valid_responses']
        f['hidden'] = scores['hidden']
        f['criteria'] = scores['criteria']
        f['reason'] = scores.get('reason')
        rows.append(f)
    return rows


def compare_periods(
    teacher_user_id: int,
    form_id_a: int,
    form_id_b: int,
    min_responses: int = MIN_RESPONSE_THRESHOLD,
) -> Dict[str, Any]:
    """Historical comparison between any two distinct forms for the same teacher.

    Questions are matched by stable question text (normalised) when IDs differ.
    Incompatible scales → N/A for that criterion.
    """
    if form_id_a == form_id_b:
        return {'error': 'Identical periods are not allowed', 'ok': False}

    sa = compute_form_scores(form_id_a, min_responses=min_responses)
    sb = compute_form_scores(form_id_b, min_responses=min_responses)

    # Build text → criterion maps
    def by_text(criteria):
        m = {}
        for c in criteria:
            key = (c['text'] or '').strip().lower()
            if key:
                m[key] = c
        return m

    ma, mb = by_text(sa['criteria']), by_text(sb['criteria'])
    all_keys = sorted(set(ma) | set(mb))

    criterion_changes = []
    for key in all_keys:
        ca, cb = ma.get(key), mb.get(key)
        score_a = ca['score'] if ca else None
        score_b = cb['score'] if cb else None
        change = None
        status = 'ok'
        if score_a is None or score_b is None:
            status = 'n/a'
            reason = 'Missing in one period or below threshold'
        elif ca and cb and ca.get('max_points') != cb.get('max_points'):
            status = 'n/a'
            reason = 'Incompatible scale'
        else:
            change = round(score_b - score_a, 2)
            reason = None
        criterion_changes.append({
            'text': (ca or cb or {}).get('text') or key,
            'score_a': score_a,
            'score_b': score_b,
            'change': change,
            'status': status,
            'reason': reason if status == 'n/a' else None,
        })

    overall_change = None
    if sa['overall_score'] is not None and sb['overall_score'] is not None:
        overall_change = round(sb['overall_score'] - sa['overall_score'], 2)

    return {
        'ok': True,
        'teacher_user_id': teacher_user_id,
        'period_a': sa,
        'period_b': sb,
        'overall_a': sa['overall_score'],
        'overall_b': sb['overall_score'],
        'overall_change': overall_change,
        'responses_a': sa['valid_responses'],
        'responses_b': sb['valid_responses'],
        'criterion_changes': criterion_changes,
    }


def department_average(
    branch_ids: List[int],
    *,
    academic_year_id: Optional[int] = None,
    semester_id: Optional[int] = None,
    min_responses: int = MIN_RESPONSE_THRESHOLD,
) -> Optional[float]:
    """Average overall score across forms in the branches (non-hidden only)."""
    rows = faculty_scores_for_branches(
        branch_ids,
        academic_year_id=academic_year_id,
        semester_id=semester_id,
        min_responses=min_responses,
    )
    scores = [r['overall_score'] for r in rows
              if not r.get('hidden') and r.get('overall_score') is not None]
    if not scores:
        return None
    return round(sum(scores) / len(scores), 2)


# ---------------------------------------------------------------------------
# New 10-marks-per-student marking rule (each student contributes 10 marks
# total, split equally across scoreable questions).
# ---------------------------------------------------------------------------

# Share of a question's marks by rating label (Excellent = full marks, etc.)
RATING_SHARE = {
    'excellent': 1.0,
    'very good': 0.75,
    'verygood': 0.75,
    'good': 0.5,
    'average': 0.375,
    'fair': 0.375,
    'poor': 0.25,
    'very poor': 0.25,
    'verypoor': 0.25,
    'bad': 0.25,
    'unsatisfactory': 0.25,
    'satisfactory': 0.5,
}


def marks_per_question(n: int) -> float:
    """Marks allocated to each scoreable question (10 / n), rounded to 2 dp."""
    if not n or n <= 0:
        return 0.0
    return round(10.0 / n, 2)


def rating_share(label: Optional[str]) -> Optional[float]:
    """Return the fraction of question marks for a rating label, or None."""
    if not label:
        return None
    lab = label.strip().lower()
    if lab in RATING_SHARE:
        return RATING_SHARE[lab]
    first = lab.split()[0] if lab else ''
    if first in RATING_SHARE:
        return RATING_SHARE[first]
    for key, share in RATING_SHARE.items():
        if key in lab:
            return share
    return None


def form_marks(form_id: int, eligible: int, session_ids=None) -> Dict[str, Any]:
    """Compute obtained / maximum marks under the 10-marks-per-student rule.

    Returns:
      questions          – scoreable question list
      marks_per_question – float (10 / n)
      students           – distinct submissions count
      eligible           – eligible students (passed in)
      closed             – True once the form no longer accepts feedback
      max_students       – students the maximum is based on: every eligible
                           student while the form is OPEN, only the students
                           who responded once it is CLOSED
      obtained           – sum of marks over every answer (2 dp)
      maximum            – 10 * max_students (2 dp)
      score_pct          – obtained / maximum * 100 (2 dp), None when maximum is 0.
                           Open form: out of EVERY eligible student, so a lone
                           response of 9.58 / 720 shows 1.33.  Closed form: out of
                           the students who responded only.
      rating_breakdown   – list of {label, count, marks_each, total_marks}
      answer_count       – total rating answers across all questions
    """
    data = _load_form_data([form_id], session_ids)
    return _marks_from_data(form_id, eligible, data)


def _marks_from_data(form_id: int, eligible: int, data: Dict[str, Any]) -> Dict[str, Any]:
    questions = data['questions'].get(form_id, [])
    n = len(questions)
    mpq = marks_per_question(n)              # rounded: for display only
    exact_mpq = 10.0 / n if n else 0.0       # used for every calculation
    qmax = {q['id']: _question_max_points(q['options']) for q in questions}

    sub_count = data['sub_count'].get(form_id, 0)

    eligible = int(eligible or 0)
    # Maximum marks: while the form is open every eligible student counts
    # (10 marks each).  Once it is closed, students who never responded are
    # dropped, so the teacher is judged only on the feedback actually given.
    # The per-question split (10 / number of questions) is NOT affected.
    closed = bool(data.get('closed', {}).get(form_id))
    max_students = sub_count if closed else eligible
    maximum = round(10.0 * max_students, 2)

    if not questions:
        return {
            'questions': [],
            'marks_per_question': 0.0,
            'question_count': 0,
            'students': sub_count,
            'eligible': eligible,
            'closed': closed,
            'max_students': max_students,
            'obtained': 0.0,
            'maximum': maximum,
            'score_pct': None,
            'rating_breakdown': [],
            'answer_count': 0,
        }

    qids = {q['id'] for q in questions}
    rows = [r for r in data['answers'].get(form_id, []) if r['question_id'] in qids]

    # Aggregate by rating label
    buckets: Dict[str, dict] = {}
    obtained = 0.0
    answer_count = 0

    for r in rows:
        label = (r['label'] or str(r.get('value') or '')).strip()
        share = _answer_share(r, qmax.get(r['question_id']))
        if share is None:
            continue
        cnt = r['n']
        earned = exact_mpq * share * cnt          # exact; rounded only for display
        obtained += earned
        answer_count += cnt
        key = label or 'Option'
        if key not in buckets:
            buckets[key] = {
                'label': key,
                'count': 0,
                'marks_each': round(exact_mpq * share, 2),
                'total_marks': 0.0,
            }
        buckets[key]['count'] += cnt
        buckets[key]['total_marks'] += earned

    breakdown = sorted(buckets.values(), key=lambda it: rating_rank(it['label']))
    for b in breakdown:
        b['total_marks'] = round(b['total_marks'], 2)

    obtained_exact = obtained                 # the percentage uses this, never the rounded value
    obtained = round(obtained, 2)             # display only

    return {
        'questions': questions,
        'marks_per_question': mpq,
        'question_count': n,
        'students': sub_count,
        'eligible': eligible,
        'closed': closed,
        'max_students': max_students,
        'obtained': obtained,
        'maximum': maximum,
        'score_pct': (round(obtained_exact / maximum * 100.0, 2) if maximum else None),
        'rating_breakdown': breakdown,
        'answer_count': answer_count,
    }


def form_marks_bulk(form_ids, eligible_map, data=None) -> Dict[int, Dict[str, Any]]:
    """:func:`form_marks` for many forms in 4 queries total.

    ``eligible_map`` is {form_id: eligible_count} (missing → 0).
    """
    ids = list(dict.fromkeys(int(i) for i in form_ids if i))
    data = data or _load_form_data(ids)
    return {fid: _marks_from_data(fid, (eligible_map or {}).get(fid, 0), data)
            for fid in ids}
