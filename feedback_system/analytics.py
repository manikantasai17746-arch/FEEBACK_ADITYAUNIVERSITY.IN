"""Subject-wise, multi-round teacher feedback comparison.

For every teacher this groups the *closed* feedback rounds by subject and shows
how the score moved from round to round.  Subjects are never mixed: each
subject keeps its own average and its own trend, so an unrelated subject can
never pull another one up or down.

The same data feeds the HOD and Dean comparison pages and the PDF download.
"""
from typing import Any, Dict, List, Optional

from . import db, scoring
from . import semester_lifecycle as lifecycle

CLOSED_STATUSES = ('closed', 'archived')

# A change smaller than this (in percentage points) is reported as "No change".
TREND_EPSILON = 0.05


def trend_label(change: Optional[float]) -> str:
    """'Improved' / 'Declined' / 'No change' for a score change (None -> '—')."""
    if change is None:
        return '—'
    if change > TREND_EPSILON:
        return 'Improved'
    if change < -TREND_EPSILON:
        return 'Declined'
    return 'No change'


def band_for(score: Optional[float]) -> Optional[Dict[str, str]]:
    """The score band (same bands as the Performance page) a percentage falls in."""
    if score is None:
        return None
    from .hod import SCORE_BANDS  # lazy: hod imports this module's helpers lazily too
    for key, label, lo, hi in SCORE_BANDS:
        if (lo is None or score > lo) and (hi is None or score <= hi):
            return {'key': key, 'label': label}
    return None


def _date_part(value) -> str:
    return str(value)[:10] if value else ''


def _without_archived_scores(rows):
    if not rows:
        return []
    form_ids = list(dict.fromkeys(r.get('form_id') for r in rows if r.get('form_id')))
    if not form_ids:
        return []
    ph = ','.join('?' * len(form_ids))
    active_ids = {
        r['id'] for r in db.query(
            f"""SELECT f.id FROM feedback_forms f
                WHERE f.id IN ({ph})
                  AND NOT {lifecycle.archived_form_clause('f')}""",
            tuple(form_ids))
    }
    return [r for r in rows if r.get('form_id') in active_ids]


def _subject_block(subject_code: str, subject_name: str, forms: List[dict]) -> Dict[str, Any]:
    """One subject: its rounds in date order, step changes and the net change."""
    forms = sorted(forms, key=lambda f: (_date_part(f.get('published_at')), f['form_id']))
    rounds = []
    previous = None
    for f in forms:
        score = round(float(f['overall_score']), 2)
        step = None if previous is None else round(score - previous, 2)
        rounds.append({
            'form_id': f['form_id'],
            'phase': f.get('phase'),
            'title': f.get('title') or f"Form #{f['form_id']}",
            'round_date': _date_part(f.get('published_at')),
            'score': score,
            'responses': f.get('valid_responses') or 0,
            'step_change': step,
            'step_trend': trend_label(step),
        })
        previous = score

    average = round(sum(r['score'] for r in rounds) / len(rounds), 2)
    net = None
    if len(rounds) >= 2:
        net = round(rounds[-1]['score'] - rounds[0]['score'], 2)
    return {
        'subject_code': subject_code,
        'subject_name': subject_name,
        'round_count': len(rounds),
        'average_score': average,
        'first_score': rounds[0]['score'],
        'latest_score': rounds[-1]['score'],
        'net_change': net,
        'net_trend': trend_label(net),
        'latest_date': rounds[-1]['round_date'] or None,
        'band': band_for(average),
        'rounds': rounds,
    }


def build_teacher_profiles(
    branch_ids: List[int],
    *,
    teacher_user_id: Optional[int] = None,
    academic_year_id: Optional[int] = None,
    semester_id: Optional[int] = None,
    q: str = '',
    phase_releases: Optional[Dict[int, set]] = None,
    exclude_archived: bool = False,
    comparison_category: Optional[str] = None,
    timetable_code: Optional[str] = None,
    separate_classes: bool = False,
    teacher_search: str = '',
    row_filter=None,
    allowed_timetable_ids=None,
) -> List[Dict[str, Any]]:
    """Comparison profile for every teacher that has closed, scored rounds.

    Each profile: teacher_user_id / teacher_name / teacher_emp_code, ``subjects``
    (see :func:`_subject_block`), plus ``subject_count``, ``round_count`` and
    ``overall_average`` (mean of the subject averages, for sorting only).
    Only forms inside ``branch_ids`` are ever read, so the caller's scope is
    the only data that can appear.
    """
    if not branch_ids:
        return []
    rows = scoring.faculty_scores_for_branches(
        branch_ids,
        academic_year_id=academic_year_id,
        semester_id=semester_id,
        teacher_user_id=teacher_user_id,
        min_responses=1,
        phase_releases=phase_releases,
    )
    if exclude_archived:
        rows = _without_archived_scores(rows)

    if timetable_code:
        from .hod import _restrict_rows_to_timetable, _timetable_ids_for_code
        ids = _timetable_ids_for_code(branch_ids, semester_id, timetable_code)
        if allowed_timetable_ids is not None:
            ids = ids.intersection(allowed_timetable_ids)
        rows = _restrict_rows_to_timetable(rows, ids)
    if row_filter is not None:
        rows = [r for r in rows if row_filter(r)]

    teacher_key = ' '.join(teacher_search.casefold().split())
    by_teacher: Dict[int, Dict[str, Any]] = {}
    for r in rows:
        if r.get('status') not in CLOSED_STATUSES:
            continue
        if r.get('overall_score') is None or not r.get('teacher_user_id'):
            continue
        if teacher_key:
            emp = (r.get('teacher_emp_code') or '').strip().casefold()
            name = ' '.join((r.get('teacher_name') or '').casefold().split())
            if teacher_key != emp and teacher_key not in name:
                continue
        # HOD comparisons separate roles. None preserves the other portals' grouping.
        role = (r.get('category') or '') if comparison_category is not None else ''
        if comparison_category and role != comparison_category:
            continue
        t = by_teacher.setdefault(r['teacher_user_id'], {
            'teacher_user_id': r['teacher_user_id'],
            'teacher_name': r.get('teacher_name'),
            'teacher_emp_code': r.get('teacher_emp_code'),
            'subjects': {},
        })
        code = (r.get('subject_code') or '').strip() or '—'
        name = r.get('subject_name') or ''
        section = (r.get('timetable_id') or 0, r.get('class_code') or '') if separate_classes else None
        if teacher_key and section:
            # A class code can recur across departments, especially in imported forms.
            section += (r.get('branch_id') or 0, r.get('academic_year_id') or 0, r.get('semester_id') or 0)
        subj = t['subjects'].setdefault((code, role, section), {'name': name, 'forms': []})
        if not subj['name'] and name:
            subj['name'] = name
        subj['forms'].append(r)

    needle = (q or '').strip().lower()
    profiles = []
    for t in by_teacher.values():
        subjects = []
        for (code, role, section), item in sorted(t['subjects'].items()):
            subject = _subject_block(code, item['name'], item['forms'])
            if section:
                subject['section'] = section[1]
                if teacher_key:
                    subject['assignment'] = {key: item['forms'][0].get(key) for key in
                                             ('branch_id', 'branch_code', 'timetable_id', 'academic_year_id', 'semester_id')}
            if comparison_category == '':
                subject['role_label'] = role.title() or 'Unspecified'
            subjects.append(subject)
        profile = {
            'teacher_user_id': t['teacher_user_id'],
            'teacher_name': t['teacher_name'],
            'teacher_emp_code': t['teacher_emp_code'],
            'subjects': subjects,
            'subject_count': len(subjects),
            'round_count': sum(s['round_count'] for s in subjects),
            'overall_average': round(
                sum(s['average_score'] for s in subjects) / len(subjects), 2),
        }
        if needle:
            hay = ' '.join([
                (profile['teacher_name'] or ''), (profile['teacher_emp_code'] or ''),
                ' '.join(f"{s['subject_code']} {s['subject_name']}" for s in subjects),
            ]).lower()
            if needle not in hay:
                continue
        profiles.append(profile)

    profiles.sort(key=lambda p: ((p['teacher_name'] or '').lower(), p['teacher_user_id']))
    return profiles


def profile_for_teacher(
    branch_ids: List[int],
    teacher_user_id: int,
    *,
    academic_year_id: Optional[int] = None,
    semester_id: Optional[int] = None,
    phase_releases: Optional[Dict[int, set]] = None,
    exclude_archived: bool = False,
    comparison_category: Optional[str] = None,
    timetable_code: Optional[str] = None,
    separate_classes: bool = False,
) -> Optional[Dict[str, Any]]:
    """One teacher's profile, or an empty one (no subjects) if there are no closed rounds.

    Returns None when the user is not a teacher/HOD at all.
    """
    found = build_teacher_profiles(
        branch_ids, teacher_user_id=teacher_user_id,
        academic_year_id=academic_year_id, semester_id=semester_id,
        phase_releases=phase_releases, exclude_archived=exclude_archived,
        comparison_category=comparison_category, timetable_code=timetable_code,
        separate_classes=separate_classes)
    if found:
        return found[0]
    user = db.query(
        "SELECT id, name, emp_code FROM users WHERE id=? AND role IN ('teacher','hod')",
        (teacher_user_id,), one=True)
    if not user:
        return None
    return {
        'teacher_user_id': user['id'],
        'teacher_name': user['name'],
        'teacher_emp_code': user['emp_code'],
        'subjects': [], 'subject_count': 0, 'round_count': 0, 'overall_average': None,
    }


# --------------------------------------------------------------------------- #
# Historical (cross-semester) view
# --------------------------------------------------------------------------- #
def term_history(
    branch_ids: List[int],
    *,
    academic_year_id: Optional[int] = None,
    semester_id: Optional[int] = None,
    teacher_user_id: Optional[int] = None,
    subject_code: Optional[str] = None,
    term_status: Optional[str] = None,
    category: Optional[str] = 'main',
    phase_releases: Optional[Dict[int, set]] = None,
) -> List[Dict[str, Any]]:
    """Faculty results laid out term by term, for the HOD and Dean history pages.

    A *term* is one department's semester in one academic year.  Per faculty member
    (the permanent ``users`` row, i.e. employee code) the result lists each term
    with its subjects and rounds, the term average, the change from the previous
    term, and per-subject trends across terms.  Rounds are never mixed across terms,
    and the term a form belongs to is the one stored on the form, so later imports
    cannot move old feedback.  Only closed/archived forms with a computed score are
    used; ``term_status`` ('active' / 'archived') narrows to terms in that state.
    Scope is exactly ``branch_ids``.
    """
    if not branch_ids:
        return []
    from . import semester_lifecycle as lifecycle
    rows = scoring.faculty_scores_for_branches(
        branch_ids, academic_year_id=academic_year_id, semester_id=semester_id,
        teacher_user_id=teacher_user_id, subject_code=subject_code,
        category=category, min_responses=1, phase_releases=phase_releases)
    rows = [r for r in rows
            if r.get('status') in CLOSED_STATUSES and r.get('overall_score') is not None
            and r.get('teacher_user_id') and r.get('academic_year_id')
            and r.get('semester_id')]
    if not rows:
        return []

    years = {r['id']: r['name'] for r in db.query('SELECT id, name FROM academic_years')}
    sems = {r['id']: r['number'] for r in db.query('SELECT id, number FROM semesters')}
    branches = {r['id']: r['code'] for r in db.query('SELECT id, code FROM branches')}
    archived = lifecycle.archived_keys(db.get_db())

    teachers: Dict[int, Dict[str, Any]] = {}
    for r in rows:
        key = (r['academic_year_id'], r['semester_id'], r['branch_id'])
        status = 'archived' if key in archived else 'active'
        if term_status in ('active', 'archived') and status != term_status:
            continue
        t = teachers.setdefault(r['teacher_user_id'], {
            'teacher_user_id': r['teacher_user_id'], 'teacher_name': r.get('teacher_name'),
            'teacher_emp_code': r.get('teacher_emp_code'), 'terms': {}})
        term = t['terms'].setdefault(key, {
            'academic_year_id': key[0], 'semester_id': key[1], 'branch_id': key[2],
            'academic_year': years.get(key[0], '?'), 'semester': sems.get(key[1]),
            'branch_code': branches.get(key[2], '?'), 'status': status, 'subjects': {}})
        code = (r.get('subject_code') or '').strip() or '—'
        subj = term['subjects'].setdefault(code, {'name': r.get('subject_name') or '', 'forms': []})
        subj['forms'].append(r)

    out = []
    for t in teachers.values():
        terms = []
        for term in t['terms'].values():
            subjects = [_subject_block(c, s['name'], s['forms'])
                        for c, s in sorted(term['subjects'].items())]
            terms.append(dict(
                {k: v for k, v in term.items() if k != 'subjects'},
                subjects=subjects, subject_count=len(subjects),
                label=f"Semester {term['semester']}, {term['academic_year']}, {term['branch_code']}",
                average_score=round(sum(s['average_score'] for s in subjects) / len(subjects), 2),
                responses=sum(rd['responses'] for s in subjects for rd in s['rounds'])))
        terms.sort(key=lambda x: (x['academic_year'], x['semester'] or 0, x['branch_code']))
        previous = None
        for term in terms:
            change = None if previous is None else round(term['average_score'] - previous, 2)
            term['change'], term['trend'] = change, trend_label(change)
            previous = term['average_score']

        series: Dict[str, List[Dict[str, Any]]] = {}
        for term in terms:
            for s in term['subjects']:
                series.setdefault(s['subject_code'], []).append(
                    {'term': term['label'], 'subject_name': s['subject_name'],
                     'score': s['average_score']})
        subject_trends = []
        for code, points in sorted(series.items()):
            if len(points) < 2:
                continue
            net = round(points[-1]['score'] - points[0]['score'], 2)
            subject_trends.append({'subject_code': code, 'subject_name': points[-1]['subject_name'],
                                   'points': points, 'net_change': net,
                                   'net_trend': trend_label(net)})
        net = (round(terms[-1]['average_score'] - terms[0]['average_score'], 2)
               if len(terms) >= 2 else None)
        out.append({
            'teacher_user_id': t['teacher_user_id'], 'teacher_name': t['teacher_name'],
            'teacher_emp_code': t['teacher_emp_code'], 'terms': terms,
            'term_count': len(terms), 'net_change': net, 'net_trend': trend_label(net),
            'subject_trends': subject_trends,
        })
    out.sort(key=lambda p: ((p['teacher_name'] or '').lower(), p['teacher_user_id']))
    return out


def history_filter_options(branch_ids: List[int]) -> Dict[str, Any]:
    """Dropdown contents for the history pages, limited to ``branch_ids``."""
    if not branch_ids:
        return {'teachers': [], 'subjects': []}
    ph = ','.join('?' * len(branch_ids))
    teachers = db.query(
        f"""SELECT DISTINCT u.id, u.name, u.emp_code FROM users u
            JOIN class_sessions cs ON cs.teacher_user_id = u.id
            JOIN timetables t ON t.id = cs.timetable_id
            WHERE t.branch_id IN ({ph}) ORDER BY u.name""", tuple(branch_ids))
    subjects = db.query(
        f"""SELECT DISTINCT snapshot_subject_code AS code, snapshot_subject_name AS name
            FROM feedback_forms WHERE branch_id IN ({ph}) AND is_deleted = 0
              AND snapshot_subject_code IS NOT NULL AND snapshot_subject_code <> ''
            ORDER BY snapshot_subject_code""", tuple(branch_ids))
    return {'teachers': teachers, 'subjects': subjects}


def history_args(src) -> Dict[str, Any]:
    """Parse and sanitise the shared history filters from a request's query string."""
    from .feedback_categories import CATEGORIES

    def _int(key):
        try:
            return int(src.get(key)) if src.get(key) else None
        except (TypeError, ValueError):
            return None
    category = (src.get('category') if 'category' in src else 'main') or ''
    category = category.strip().lower()
    status = (src.get('term_status') or '').strip().lower()
    return {
        'academic_year_id': _int('academic_year_id'), 'semester_id': _int('semester_id'),
        'teacher_user_id': _int('teacher_id'),
        'subject_code': (src.get('subject_code') or '').strip() or None,
        'term_status': status if status in ('active', 'archived') else None,
        'category': category if category in CATEGORIES else None,
    }
