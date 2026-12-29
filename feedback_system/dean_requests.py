"""Dean -> HOD request mails and the "were all the forms created?" count check.

Only ``record()`` writes the request and applies its deadline to matching drafts. Everything else is read-only. The count
check shows active-term data only; archived records remain stored.

What a HOD is expected to create follows ``feedback_categories``:
Main = every taught non-Lab-subject session (a published Lab form on the same session also counts, because
the Lab wizard covers "theory faculty lab teaching"); Lab = sessions marked Lab Available (keyed
on the session, as CRITICAL_RULES requires; ``lab_faculty_assignments`` is still used
elsewhere for display and setup counts, not for this check);
Second = confirmed Second Faculty on a Lab Available session.
"""
import hashlib

from . import db, services
from . import semester_lifecycle as lifecycle

PHASES = (('phase1', 'Phase I'), ('phase2', 'Phase II'))
TYPES = (('main', 'Theory'), ('lab', 'Lab'), ('second', 'Second'))
MAIL_STATUS = {'sent': 'Email sent', 'failed': 'Email failed', 'no_email': 'No email address'}


def _in(values):
    return ','.join('?' * len(values))


def record(dean_id, hod_id, phase, academic_year_id, semester_id, status,
           due_date=None, student_deadline_at=None):
    db.execute(
        'INSERT INTO dean_request_mails(dean_id, hod_id, phase, academic_year_id, semester_id, '
        'status, due_date, student_deadline_at) VALUES(?,?,?,?,?,?,?,?)',
        (dean_id, hod_id, phase if phase in services.PHASE_LABELS else None,
         academic_year_id, semester_id, status, due_date, student_deadline_at))
    if status == 'sent' and student_deadline_at:
        # A replacement request also covers drafts waiting for publication.
        db.execute("""UPDATE feedback_forms SET deadline_at=? WHERE created_by=? AND phase=?
                      AND academic_year_id=? AND semester_id=? AND status='draft' AND is_deleted=0""",
                   (student_deadline_at, hod_id, phase, academic_year_id, semester_id))


def deadlines(hod_id):
    """Latest successfully sent deadline per term and phase, in UTC."""
    rows = db.query("""SELECT academic_year_id, semester_id, phase, student_deadline_at
                       FROM dean_request_mails WHERE hod_id=? AND status='sent'
                       AND student_deadline_at IS NOT NULL ORDER BY id""", (hod_id,))
    return {(r['academic_year_id'], r['semester_id'], r['phase']): r['student_deadline_at']
            for r in rows}


def local_deadlines(hod_id):
    return {f'{ay}-{sem}-{phase}': services.deadline_input_value(value)
            for (ay, sem, phase), value in deadlines(hod_id).items()}


def locked_forms(hod_id, forms):
    """Protect the creator's deadlines even when another HOD manages the department."""
    creators = {f['created_by'] for f in forms if f['created_by']}
    if not forms:
        return set()
    creators.add(hod_id)
    rows = db.query(f"""SELECT DISTINCT hod_id, academic_year_id, semester_id, phase
                        FROM dean_request_mails WHERE hod_id IN ({_in(creators)})
                        AND status='sent' AND student_deadline_at IS NOT NULL""", tuple(creators))
    keys = {(r['hod_id'], r['academic_year_id'], r['semester_id'], r['phase']) for r in rows}
    return {f['id'] for f in forms if any(
        (uid, f['academic_year_id'], f['semester_id'], f['phase']) in keys
        for uid in (hod_id, f['created_by']))}


def parse_term(raw):
    """'2-3' -> (academic_year_id, semester_id); anything else -> None."""
    try:
        ay, sem = (int(p) for p in str(raw or '').split('-'))
    except ValueError:
        return None
    return ay, sem


def _term(ay, sem, year, number):
    return {'key': f'{ay}-{sem}', 'ids': (ay, sem), 'label': f'{year} · Semester {number}'}


def active_terms(branch_ids):
    """Terms in these departments that are not archived, newest first."""
    if not branch_ids:
        return []
    rows = db.query(
        f"""SELECT DISTINCT t.academic_year_id AS ay, t.semester_id AS sem,
                   y.name AS year, s.number AS number
            FROM timetables t
            JOIN academic_years y ON y.id = t.academic_year_id
            JOIN semesters s ON s.id = t.semester_id
            WHERE t.is_deleted=0 AND t.branch_id IN ({_in(branch_ids)})
              AND NOT {lifecycle.archived_term_clause('t')}
            ORDER BY y.name DESC, s.number DESC""", tuple(branch_ids))
    return [_term(r['ay'], r['sem'], r['year'], r['number']) for r in rows]


def active_term_options(branch_ids):
    """One option per (year, semester, department) that is not archived, for the request form.

    Key is ``ay-sem-branch``; ``ids`` is (ay, sem) which is what a request is recorded against.
    """
    if not branch_ids:
        return []
    rows = db.query(
        f"""SELECT DISTINCT t.academic_year_id AS ay, t.semester_id AS sem, t.branch_id AS br,
                   b.name AS bname, b.code AS bcode, y.name AS year, s.number AS number
            FROM timetables t
            JOIN branches b ON b.id = t.branch_id
            JOIN academic_years y ON y.id = t.academic_year_id
            JOIN semesters s ON s.id = t.semester_id
            WHERE t.is_deleted=0 AND t.branch_id IN ({_in(branch_ids)})
              AND NOT {lifecycle.archived_term_clause('t')}
            ORDER BY y.name DESC, s.number DESC, b.code""", tuple(branch_ids))
    return [{'key': f"{r['ay']}-{r['sem']}-{r['br']}", 'ids': (r['ay'], r['sem']), 'branch_id': r['br'],
             'branch_name': r['bname'] or r['bcode'],
             'label': f"{r['year']} · SEM {r['number']} · {r['bname'] or r['bcode']}"}
            for r in rows]


def request_targets(hod_ids, targets):
    """Intersect the Dean's active choices with each HOD's actual timetable scope."""
    if not hod_ids:
        return {}
    marks = _in(hod_ids)
    rows = db.query(
        f"""SELECT DISTINCT a.hod_user_id AS hod, t.branch_id, t.academic_year_id, t.semester_id
            FROM hod_allocations a JOIN timetables t ON t.id=a.timetable_id
            WHERE a.hod_user_id IN ({marks}) AND t.is_deleted=0
              AND a.branch_id=t.branch_id AND a.academic_year_id=t.academic_year_id
              AND a.semester_id=t.semester_id""", tuple(hod_ids))
    assigned = {(r['hod'], r['branch_id'], r['academic_year_id'], r['semester_id']) for r in rows}
    # Whole-department scope only applies when there are no timetable allocations.
    scopes = db.query(
        f"""SELECT user_id, branch_id FROM user_department_scopes s
            WHERE user_id IN ({marks}) AND NOT EXISTS (
                SELECT 1 FROM hod_allocations a WHERE a.hod_user_id=s.user_id)""", tuple(hod_ids))
    whole = {(r['user_id'], r['branch_id']) for r in scopes}
    return {uid: [t for t in targets if (uid, t['branch_id']) in whole
                  or (uid, t['branch_id'], *t['ids']) in assigned] for uid in hod_ids}


def _hod_timetables(hod_id, ay, sem, branch_id=None):
    """The HOD's active sections in one term: claims, else whole departments."""
    if db.query('SELECT 1 FROM hod_allocations WHERE hod_user_id=? LIMIT 1', (hod_id,), one=True):
        own = 't.id IN (SELECT timetable_id FROM hod_allocations WHERE hod_user_id=?)'
    else:
        own = 't.branch_id IN (SELECT branch_id FROM user_department_scopes WHERE user_id=?)'
    rows = db.query(
        f"""SELECT t.id, t.branch_id, b.code AS department, b.name AS department_name
            FROM timetables t JOIN branches b ON b.id=t.branch_id
            WHERE t.is_deleted=0 AND t.academic_year_id=? AND t.semester_id=? AND {own}
              AND NOT {lifecycle.archived_term_clause('t')}""",
        (ay, sem, hod_id))
    return [r for r in rows if branch_id is None or r['branch_id'] == branch_id]


def _assignments(tt_ids):
    """{category: [assignment]} for these timetables.  ``key`` is what a form points at."""
    out = {'main': [], 'second': [], 'lab': []}
    if not tt_ids:
        return out
    sessions = db.query(
        f"""SELECT cs.id AS session_id, cs.subject_code, cs.subject_name, t.code AS section,
                   u.name AS teacher, u.emp_code, u.is_active AS active, ts.lab_status, cs.course_type
            FROM class_sessions cs
            JOIN timetables t ON t.id = cs.timetable_id
            JOIN users u ON u.id = cs.teacher_user_id
            LEFT JOIN teacher_subject_settings ts ON ts.session_id = cs.id
            WHERE cs.is_deleted=0 AND cs.timetable_id IN ({_in(tt_ids)})
            ORDER BY t.code, cs.subject_code, u.name""", tuple(tt_ids))
    for r in sessions:
        item = dict(r, key=r['session_id'])
        # Pure Lab subjects (course_type 'L') never get a Theory form: the HOD Theory wizard
        # leaves them out, so they must not be counted as missing Theory forms either.
        if (r['course_type'] or '') != 'L':
            out['main'].append(item)
        if r['lab_status'] == 'available':
            out['lab'].append(item)
    seconds = db.query(
        f"""SELECT sfa.id AS key, cs.id AS session_id, cs.subject_code, cs.subject_name,
                   t.code AS section, u.name AS teacher, u.emp_code, u.is_active AS active
            FROM second_faculty_assignments sfa
            JOIN class_sessions cs ON cs.id = sfa.session_id
            JOIN timetables t ON t.id = cs.timetable_id
            JOIN users u ON u.id = sfa.second_teacher_user_id
            JOIN teacher_subject_settings ts ON ts.session_id = cs.id
            WHERE sfa.status='confirmed' AND ts.lab_status='available' AND cs.is_deleted=0
              AND sfa.second_teacher_user_id <> COALESCE(cs.teacher_user_id, 0)
              AND (sfa.main_teacher_user_id IS NULL OR sfa.main_teacher_user_id = cs.teacher_user_id)
              AND cs.timetable_id IN ({_in(tt_ids)})
            ORDER BY t.code, cs.subject_code, u.name""", tuple(tt_ids))
    out['second'] = [dict(r) for r in seconds]
    return out


def _published(tt_ids):
    """{(phase, category, key)} covered by a published form.  Drafts never count."""
    if not tt_ids:
        return set()
    rows = db.query(
        f"""SELECT f.phase, f.category, fs.session_id, f.second_faculty_assignment_id AS sfa
            FROM feedback_forms f
            JOIN form_sessions fs ON fs.form_id = f.id
            JOIN class_sessions cs ON cs.id = fs.session_id
            JOIN timetables t ON t.id = cs.timetable_id
            WHERE f.is_deleted=0 AND f.status IN ('open','closed')
              AND f.phase IN ('phase1','phase2') AND f.category IN ('main','second','lab')
              AND NOT {lifecycle.archived_term_clause('t')}
              AND cs.timetable_id IN ({_in(tt_ids)})""", tuple(tt_ids))
    return {(r['phase'], r['category'],
             r['sfa'] if r['category'] == 'second' else r['session_id']) for r in rows}


def _check(tt_ids, requested=None):
    """Count rows per phase. ``requested`` = the phase keys the Dean asked for (None = all)."""
    assignments, done = _assignments(tt_ids), _published(tt_ids)
    phases = []
    for phase, phase_label in PHASES:
        if requested is not None and phase not in requested:
            continue
        types = []
        for category, label in TYPES:
            total, missing = 0, []
            for a in assignments[category]:
                # A Theory row is also satisfied by a Lab form on the same session: the Lab wizard
                # lists "theory faculty lab teaching" sections, so the HOD may have made that
                # faculty's form there instead of in the Theory wizard.
                covered_by = (category,) if category != 'main' else ('main', 'lab')
                if any((phase, c, a['key']) in done for c in covered_by):
                    total += 1
                elif a['active']:            # no form can be made for an inactive teacher
                    total += 1
                    missing.append(a)
            types.append({'label': label, 'total': total, 'published': total - len(missing),
                          'missing': missing})
        phases.append({'label': phase_label, 'types': types})
    return phases


def _requested_phases(mails):
    """Phase keys asked for in these request mails; None (show both) for old mails with no phase."""
    phases = {m['phase'] for m in mails}
    if not phases or None in phases:
        return None
    return phases


def report(dean_id, hods, raw_term, branch_id=None):
    """(active terms, selected term, active rows) for the HODs this Dean mailed."""
    names = {h['id']: h['name'] for h in hods}
    codes = {h['id']: dict(h).get('emp_code') for h in hods}
    if not names:
        return [], None, []
    mails = db.query(
        f"""SELECT m.hod_id, m.status, m.sent_at, m.phase AS phase, m.academic_year_id AS ay,
                   m.semester_id AS sem, y.name AS year, s.number AS number
            FROM dean_request_mails m
            JOIN academic_years y ON y.id = m.academic_year_id
            JOIN semesters s ON s.id = m.semester_id
            WHERE m.dean_id=? AND m.hod_id IN ({_in(list(names))})
            ORDER BY m.id DESC""", (dean_id, *names))
    if not mails:
        return [], None, []
    active_timetables = {}
    active_mails = []
    for m in mails:
        key = (m['hod_id'], m['ay'], m['sem'])
        if key not in active_timetables:
            active_timetables[key] = _hod_timetables(
                m['hod_id'], m['ay'], m['sem'], branch_id)
        if active_timetables[key]:
            active_mails.append(m)
    mails = active_mails
    if not mails:
        return [], None, []
    terms = {}
    for m in mails:
        terms.setdefault((m['ay'], m['sem']), _term(m['ay'], m['sem'], m['year'], m['number']))
    offered = list(terms.values())
    if len(offered) > 1:
        offered = [{'key': 'all', 'ids': None, 'label': 'All semesters'}] + offered
    picked = terms.get(parse_term(raw_term)) or offered[0]
    grouped = {}
    for m in mails:
        if picked['ids'] and (m['ay'], m['sem']) != picked['ids']:
            continue
        grouped.setdefault((m['hod_id'], m['ay'], m['sem']), []).append(m)

    rows = []
    for key, requests in grouped.items():
        hod_id, ay, sem = key
        latest = requests[0]
        departments = {}
        for t in active_timetables[key]:
            departments.setdefault(t['branch_id'], []).append(t)
        for bid, sections in departments.items():
            branch = sections[0]
            rows.append({
                'name': names[hod_id], 'emp_code': codes[hod_id],
                'term': terms[ay, sem], 'branch_id': bid,
                'department': branch['department'] or branch['department_name'],
                'status': MAIL_STATUS.get(latest['status'], latest['status']),
                'sent_at': str(latest['sent_at'])[:10],
                'phases': _check([t['id'] for t in sections], _requested_phases(requests)),
            })
    order = {term['key']: i for i, term in enumerate(offered)}
    rows.sort(key=lambda r: (order[r['term']['key']], r['department'], (r['name'] or '').lower()))
    return offered, picked, rows


def pending_state(rows):
    """Fingerprint of what is still pending; it changes once any of those forms is published."""
    items = sorted((r['semester_id'], r['branch_id'], r['phase'], a['type'], a['key'])
                   for r in rows for a in r['forms'])
    return hashlib.sha256(repr(items).encode()).hexdigest()


def hod_pending(hod_id):
    """Forms a Dean asked this HOD for that are still not published (drafts count as pending).

    One row per term, department and requested phase that has something missing.
    A phase drops out once its latest student deadline has passed.
    """
    mails = db.query(
        """SELECT m.phase, m.academic_year_id AS ay, m.semester_id AS sem,
                  y.name AS year, s.number AS number
           FROM dean_request_mails m
           JOIN academic_years y ON y.id = m.academic_year_id
           JOIN semesters s ON s.id = m.semester_id
           WHERE m.hod_id=? ORDER BY y.name DESC, s.number DESC""", (hod_id,))
    terms = {}
    for m in mails:
        terms.setdefault((m['ay'], m['sem']), []).append(m)
    due = deadlines(hod_id)
    out = []
    for (ay, sem), requests in terms.items():
        asked = _requested_phases(requests) or {key for key, _ in PHASES}
        live = {p for p in asked
                if not services.deadline_passed({'deadline_at': due.get((ay, sem, p))})}
        departments = {}
        for t in _hod_timetables(hod_id, ay, sem):
            departments.setdefault((t['branch_id'], t['department']), []).append(t['id'])
        for (branch_id, department), tt_ids in sorted(departments.items(), key=lambda d: d[0][1]):
            for phase in _check(tt_ids, live):
                missing = [(t['label'], len(t['missing'])) for t in phase['types'] if t['missing']]
                if missing:
                    out.append({'phase': phase['label'], 'year': requests[0]['year'],
                                'semester': requests[0]['number'], 'semester_id': sem,
                                'branch_id': branch_id, 'department': department,
                                'missing': missing, 'total': sum(n for _, n in missing),
                                'forms': [dict(a, type=t['label']) for t in phase['types']
                                          for a in t['missing']]})
    return out
