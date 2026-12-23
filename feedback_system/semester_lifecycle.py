"""Semester lifecycle: archive / restore a cohort term and enforce the result.

A **term** is one department's semester in one academic year, identified by
``(academic_year_id, semester_id, branch_id)``.  Every timetable, class session,
enrollment and feedback form already belongs to exactly one term, so a term is the
natural "student cohort" unit: several terms can be active at the same time (for
example Semester 3 and Semester 1 of the same department in the same year) and
each one is archived on its own.

Status lives in ``semester_lifecycle`` (migration v35).  **A term with no row is
active**, so databases that predate the lifecycle behave exactly as before.

What archiving does -- and does not do
--------------------------------------
* It only flips the term's status.  No form, response, submission, score, session,
  enrollment or assignment is deleted or rewritten, and form statuses are left alone
  (closed forms stay ``closed``) so every existing report keeps counting them.
* Afterwards the application refuses to open, create or answer feedback for the term
  (see the ``assert_*`` / ``*_archived`` guards below, called from the services that
  publish forms and accept submissions) and the timetable import refuses to write
  into it.
* An archived term can be restored by an administrator (audited, reason required).

All functions take an explicit ``conn`` (the request's connection) and use only the
``?`` placeholder dialect shared by SQLite and the PostgreSQL adapter.
"""
import json
from datetime import datetime

from . import db
from .security import insert_audit

ACTIVE = 'active'
ARCHIVED = 'archived'

ARCHIVED_MESSAGE = ('This semester has been archived, so its feedback can no longer be '
                    'opened, created or answered.')


class LifecycleError(ValueError):
    """A lifecycle action was refused.  ``problems`` lists every reason."""

    def __init__(self, message, problems=None):
        self.problems = list(problems or [])
        super().__init__(message)


class SemesterArchived(LifecycleError):
    """Raised by the guards when feedback work targets an archived term."""


# --------------------------------------------------------------------------- #
# Term keys
# --------------------------------------------------------------------------- #
def term_token(academic_year_id, semester_id, branch_id):
    """Stable text form of a term key, used in form fields and URLs."""
    return f'{int(academic_year_id)}-{int(semester_id)}-{int(branch_id)}'


def parse_term(token):
    """``'2-3-5'`` -> ``(2, 3, 5)``; raises :class:`LifecycleError` if malformed."""
    try:
        parts = [int(p) for p in str(token).strip().split('-')]
    except (TypeError, ValueError):
        parts = []
    if len(parts) != 3 or any(p <= 0 for p in parts):
        raise LifecycleError('That semester selection is not valid.')
    return tuple(parts)


def _now():
    return datetime.utcnow().isoformat(timespec='seconds')


def _in(n):
    return ','.join('?' * n)


# --------------------------------------------------------------------------- #
# Cheap status checks (used by guards on hot paths)
# --------------------------------------------------------------------------- #
def any_archived(conn):
    """True when at least one term is archived (lets guards short-circuit)."""
    return conn.execute(
        "SELECT 1 FROM semester_lifecycle WHERE status='archived' LIMIT 1").fetchone() is not None


def archived_term_clause(alias='t'):
    """SQL predicate: the timetable ``alias`` belongs to an archived term.

    Usable in any query that already joins ``timetables``; adds no parameters.
    """
    return ("EXISTS (SELECT 1 FROM semester_lifecycle sl WHERE sl.status='archived' "
            f"AND sl.academic_year_id={alias}.academic_year_id "
            f"AND sl.semester_id={alias}.semester_id "
            f"AND sl.branch_id={alias}.branch_id)")


def archived_form_clause(alias='f'):
    """SQL predicate: form ``alias`` is associated with any archived term."""
    return (
        "(EXISTS (SELECT 1 FROM semester_lifecycle sl "
        f"WHERE sl.status='archived' AND sl.academic_year_id={alias}.academic_year_id "
        f"AND sl.semester_id={alias}.semester_id AND sl.branch_id={alias}.branch_id) "
        "OR EXISTS (SELECT 1 FROM class_sessions cs "
        "JOIN timetables t ON t.id=cs.timetable_id "
        f"WHERE cs.id={alias}.session_id AND {archived_term_clause('t')}) "
        "OR EXISTS (SELECT 1 FROM form_sessions fs "
        "JOIN class_sessions cs ON cs.id=fs.session_id "
        "JOIN timetables t ON t.id=cs.timetable_id "
        f"WHERE fs.form_id={alias}.id AND {archived_term_clause('t')}))"
    )


def archived_keys(conn):
    """Set of ``(academic_year_id, semester_id, branch_id)`` that are archived."""
    return {(r[0], r[1], r[2]) for r in conn.execute(
        "SELECT academic_year_id, semester_id, branch_id FROM semester_lifecycle "
        "WHERE status='archived'").fetchall()}


def branches_with_active_terms(conn, branch_ids):
    """The subset of ``branch_ids`` still worth offering in a Department picker.

    A department drops out only when it has timetables and every one of them belongs
    to an archived term.  A department with no timetables yet stays (nothing is
    archived there), and so does one with at least one active term.
    """
    ids = [int(b) for b in dict.fromkeys(branch_ids or [])]
    if not ids or not any_archived(conn):
        return set(ids)
    ph = _in(len(ids))
    live = {r[0] for r in conn.execute(
        f"""SELECT DISTINCT t.branch_id FROM timetables t
            WHERE t.is_deleted = 0 AND t.branch_id IN ({ph})
              AND NOT {archived_term_clause('t')}""", ids).fetchall()}
    has_any = {r[0] for r in conn.execute(
        f"""SELECT DISTINCT t.branch_id FROM timetables t
            WHERE t.is_deleted = 0 AND t.branch_id IN ({ph})""", ids).fetchall()}
    return {b for b in ids if b in live or b not in has_any}


def is_term_archived(conn, academic_year_id, semester_id, branch_id):
    return conn.execute(
        "SELECT 1 FROM semester_lifecycle WHERE status='archived' AND academic_year_id=? "
        "AND semester_id=? AND branch_id=?",
        (academic_year_id, semester_id, branch_id)).fetchone() is not None


def term_label(conn, academic_year_id, semester_id, branch_id):
    row = conn.execute(
        """SELECT s.number, ay.name, b.code FROM semesters s, academic_years ay, branches b
           WHERE s.id=? AND ay.id=? AND b.id=?""",
        (semester_id, academic_year_id, branch_id)).fetchone()
    return (f'Semester {row[0]}, {row[1]}, {row[2]}' if row
            else f'term {term_token(academic_year_id, semester_id, branch_id)}')


def sessions_in_archived_terms(conn, session_ids):
    """The subset of ``session_ids`` whose class session is in an archived term."""
    ids = [int(s) for s in dict.fromkeys(session_ids or []) if s]
    if not ids or not any_archived(conn):
        return set()
    found = set()
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        found.update(r[0] for r in conn.execute(
            f"""SELECT cs.id FROM class_sessions cs
                JOIN timetables t ON t.id = cs.timetable_id
                WHERE cs.id IN ({_in(len(chunk))}) AND {archived_term_clause('t')}""",
            tuple(chunk)).fetchall())
    return found


def session_is_archived(conn, session_id):
    return bool(session_id) and bool(sessions_in_archived_terms(conn, [session_id]))


# A form's term(s): where its covered sessions live, where its own session lives and
# the academic context stored on the form row.  The three sources agree for every
# form the application creates; taking the union means an older form with a missing
# column is still found.  ``%s`` is replaced by the WHERE filter for each branch.
_FORM_TERMS = """
SELECT f.id AS form_id, f.status AS status, f.phase AS phase, f.category AS category,
       f.title AS title, t.academic_year_id AS ay, t.semester_id AS sem, t.branch_id AS br
  FROM feedback_forms f
  JOIN form_sessions fs ON fs.form_id = f.id
  JOIN class_sessions cs ON cs.id = fs.session_id
  JOIN timetables t ON t.id = cs.timetable_id
 WHERE {where}
UNION
SELECT f.id, f.status, f.phase, f.category, f.title,
       t.academic_year_id, t.semester_id, t.branch_id
  FROM feedback_forms f
  JOIN class_sessions cs ON cs.id = f.session_id
  JOIN timetables t ON t.id = cs.timetable_id
 WHERE {where}
UNION
SELECT f.id, f.status, f.phase, f.category, f.title,
       f.academic_year_id, f.semester_id, f.branch_id
  FROM feedback_forms f
 WHERE {where} AND f.academic_year_id IS NOT NULL
   AND f.semester_id IS NOT NULL AND f.branch_id IS NOT NULL
"""


def form_archived_term(conn, form_id):
    """``(academic_year_id, semester_id, branch_id)`` of an archived term this form
    belongs to, else ``None``."""
    if not form_id or not any_archived(conn):
        return None
    sql = ("SELECT sl.academic_year_id, sl.semester_id, sl.branch_id "
           "FROM semester_lifecycle sl WHERE sl.status='archived' AND EXISTS ("
           "SELECT 1 FROM (" + _FORM_TERMS.format(where='f.id = ?') + ") x "
           "WHERE x.ay = sl.academic_year_id AND x.sem = sl.semester_id "
           "AND x.br = sl.branch_id) LIMIT 1")
    row = conn.execute(sql, (form_id, form_id, form_id)).fetchone()
    return (row[0], row[1], row[2]) if row else None


def form_is_archived(conn, form_id):
    return form_archived_term(conn, form_id) is not None


def assert_form_not_archived(conn, form_id):
    """Raise :class:`SemesterArchived` when the form belongs to an archived term."""
    key = form_archived_term(conn, form_id)
    if key:
        raise SemesterArchived(
            f'{ARCHIVED_MESSAGE} ({term_label(conn, *key)})')


def assert_sessions_not_archived(conn, session_ids):
    hit = sessions_in_archived_terms(conn, session_ids)
    if hit:
        row = conn.execute(
            """SELECT t.academic_year_id, t.semester_id, t.branch_id FROM class_sessions cs
               JOIN timetables t ON t.id = cs.timetable_id WHERE cs.id = ?""",
            (sorted(hit)[0],)).fetchone()
        raise SemesterArchived(f'{ARCHIVED_MESSAGE} ({term_label(conn, *row)})')


def archived_conflicts_for_import(conn, semester_number, academic_year, branch_codes):
    """Labels of archived terms an import would write into (empty list = fine)."""
    codes = [c for c in dict.fromkeys(branch_codes or []) if c]
    if not codes or not any_archived(conn):
        return []
    rows = conn.execute(
        f"""SELECT DISTINCT archived.code FROM semester_lifecycle sl
            JOIN semesters s ON s.id = sl.semester_id
            JOIN academic_years ay ON ay.id = sl.academic_year_id
            JOIN department_labels archived ON archived.id = sl.branch_id
            JOIN department_labels target ON target.code = archived.code
            JOIN branches b ON b.id = target.id
            WHERE sl.status='archived' AND s.number=? AND ay.name=?
              AND b.code IN ({_in(len(codes))}) ORDER BY archived.code""",
        (semester_number, academic_year, *codes)).fetchall()
    return [f'Semester {semester_number}, {academic_year}, {r[0]}' for r in rows]


# --------------------------------------------------------------------------- #
# Listing terms with their numbers and readiness
# --------------------------------------------------------------------------- #
def _form_term_rows(conn):
    return conn.execute(_FORM_TERMS.format(where='f.is_deleted = 0')).fetchall()


def list_terms(conn, branch_ids=None, academic_year_id=None, semester_id=None):
    """Every term that has timetables, newest first, with counts and readiness.

    Each item: identifying ids/labels, ``status``, ``timetables``, ``sessions``,
    ``students``, ``forms`` (count per status), ``submissions``, the archive
    metadata, plus ``blockers`` (stop archiving), ``warnings`` (need an explicit
    acknowledgement) and ``ready`` (active with no blockers).  Soft-deleted
    timetables and forms are ignored.
    """
    where, args = ['t.is_deleted = 0', 't.academic_year_id IS NOT NULL'], []
    if branch_ids is not None:
        if not branch_ids:
            return []
        where.append(f't.branch_id IN ({_in(len(branch_ids))})')
        args.extend(branch_ids)
    if academic_year_id:
        where.append('t.academic_year_id = ?')
        args.append(academic_year_id)
    if semester_id:
        where.append('t.semester_id = ?')
        args.append(semester_id)
    wh = ' AND '.join(where)

    base = conn.execute(
        f"""SELECT t.academic_year_id, ay.name AS academic_year, t.semester_id, s.number, t.branch_id,
                   b.code, b.name AS branch_name, COUNT(*)
            FROM timetables t
            JOIN academic_years ay ON ay.id = t.academic_year_id
            JOIN semesters s ON s.id = t.semester_id
            JOIN branches b ON b.id = t.branch_id
            WHERE {wh}
            GROUP BY t.academic_year_id, ay.name, t.semester_id, s.number,
                     t.branch_id, b.code, b.name
            ORDER BY ay.name DESC, s.number DESC, b.code""", tuple(args)).fetchall()

    sessions = {(r[0], r[1], r[2]): r[3] for r in conn.execute(
        """SELECT t.academic_year_id, t.semester_id, t.branch_id, COUNT(*)
           FROM class_sessions cs JOIN timetables t ON t.id = cs.timetable_id
           WHERE cs.is_deleted = 0 AND t.is_deleted = 0
           GROUP BY t.academic_year_id, t.semester_id, t.branch_id""").fetchall()}
    students = {(r[0], r[1], r[2]): r[3] for r in conn.execute(
        """SELECT t.academic_year_id, t.semester_id, t.branch_id,
                  COUNT(DISTINCT e.student_user_id)
           FROM enrollments e JOIN timetables t ON t.id = e.timetable_id
           WHERE e.is_deleted = 0 AND t.is_deleted = 0
           GROUP BY t.academic_year_id, t.semester_id, t.branch_id""").fetchall()}

    subs = {r[0]: r[1] for r in conn.execute(
        "SELECT form_id, COUNT(*) FROM submissions GROUP BY form_id").fetchall()}
    by_term = {}
    for r in _form_term_rows(conn):
        by_term.setdefault((r['ay'], r['sem'], r['br']), {})[r['form_id']] = r

    reqs = {}
    for r in conn.execute(
            """SELECT fr.id, fr.title, fr.academic_year_id, fr.semester_id, fr.branch_id,
                      ff.status
               FROM feedback_requirements fr
               LEFT JOIN feedback_forms ff ON ff.id = fr.matched_form_id AND ff.is_deleted = 0
               WHERE fr.status = 'required' AND fr.academic_year_id IS NOT NULL
                 AND fr.semester_id IS NOT NULL AND fr.branch_id IS NOT NULL""").fetchall():
        reqs.setdefault((r[2], r[3], r[4]), []).append((r[1], r[5]))

    meta = {(r[0], r[1], r[2]): r for r in conn.execute(
        """SELECT sl.academic_year_id, sl.semester_id, sl.branch_id, sl.status,
                  sl.archived_at, COALESCE(NULLIF(a.name, ''), a.username) AS archive_actor,
                  sl.archive_note, sl.archive_summary, sl.restored_at,
                  COALESCE(NULLIF(r.name, ''), r.username) AS restore_actor, sl.restore_reason, sl.graduated
           FROM semester_lifecycle sl
           LEFT JOIN users a ON a.id = sl.archived_by
           LEFT JOIN users r ON r.id = sl.restored_by""").fetchall()}

    out = []
    for ay_id, ay_name, sem_id, sem_no, br_id, br_code, br_name, n_tt in base:
        key = (ay_id, sem_id, br_id)
        forms = by_term.get(key, {})
        counts = {'draft': 0, 'open': 0, 'closed': 0, 'archived': 0}
        phases_closed = {'phase1': 0, 'phase2': 0}
        for f in forms.values():
            counts[f['status']] = counts.get(f['status'], 0) + 1
            if f['status'] in ('closed', 'archived') and f['phase'] in phases_closed:
                phases_closed[f['phase']] += 1
        m = meta.get(key)
        status = ARCHIVED if m and m[3] == ARCHIVED else ACTIVE

        blockers, warnings = [], []
        if status == ACTIVE:
            if counts['open']:
                blockers.append(f"{counts['open']} feedback form(s) are still open - "
                                'close them first.')
            if counts['draft']:
                blockers.append(f"{counts['draft']} draft form(s) have not been published "
                                'or discarded.')
            for title, form_status in reqs.get(key, []):
                if form_status not in ('closed', 'archived'):
                    blockers.append(f'Required feedback "{title}" has no closed form yet.')
            closed_total = counts['closed'] + counts['archived']
            if closed_total == 0:
                warnings.append('No feedback has been collected for this semester.')
            else:
                for ph, label in (('phase1', 'Phase 1'), ('phase2', 'Phase 2')):
                    if not phases_closed[ph]:
                        warnings.append(f'No closed {label} form exists for this semester.')
        out.append({
            'token': term_token(*key), 'key': key,
            'academic_year_id': ay_id, 'academic_year': ay_name,
            'semester_id': sem_id, 'semester': sem_no,
            'branch_id': br_id, 'branch_code': br_code, 'branch_name': br_name,
            'label': f'Semester {sem_no}, {ay_name}, {br_code}',
            'status': status, 'timetables': n_tt,
            'sessions': sessions.get(key, 0), 'students': students.get(key, 0),
            'forms': counts, 'form_total': len(forms),
            'phases_closed': dict(phases_closed),
            'submissions': sum(subs.get(fid, 0) for fid in forms),
            'archived_at': m[4] if m and status == ARCHIVED else None,
            'archived_by': m[5] if m and status == ARCHIVED else None,
            'archive_note': m[6] if m and status == ARCHIVED else None,
            'graduated': bool(m and status == ARCHIVED and m[11]),
            'archive_summary': m[7] if m and status == ARCHIVED else None,
            'restored_at': m[8] if m else None, 'restored_by': m[9] if m else None,
            'restore_reason': m[10] if m else None,
            'blockers': blockers, 'warnings': warnings,
            'ready': status == ACTIVE and not blockers,
        })
    return out


# --------------------------------------------------------------------------- #
# Archive / restore
# --------------------------------------------------------------------------- #
def lock_lifecycle(conn):
    """Acquire before validation and before form/term row locks. Held to commit."""
    if db.using_postgres():
        conn.execute('SELECT pg_advisory_xact_lock(?)', (0x5F0BAD,))
    elif not conn.in_transaction:
        conn.execute('BEGIN IMMEDIATE')


def _lock_archive_forms(conn, keys):
    if not db.using_postgres():
        return
    # Resolve all three historical form-to-term representations. Lock base rows
    # once in id order, then read readiness/counts in a fresh READ COMMITTED statement.
    membership = _FORM_TERMS.format(where='f.is_deleted = 0')
    tuples = ','.join('(?,?,?)' for _ in keys)
    conn.execute(
        f'SELECT id FROM feedback_forms WHERE id IN (SELECT form_id FROM ({membership}) m '
        f'WHERE (ay,sem,br) IN ({tuples})) ORDER BY id FOR NO KEY UPDATE',
        tuple(value for key in keys for value in key)).fetchall()


def archive_terms(conn, term_tokens, actor, note='', acknowledge_warnings=False, *, graduate=False):
    """Archive one or more terms atomically (all of them, or none).

    Re-checks readiness inside the transaction, so a form opened since the page was
    rendered is caught.  Returns ``[{'label', 'token', 'summary'}, ...]``.
    Raises :class:`LifecycleError` (``problems`` lists every refused term).
    """
    keys = list(dict.fromkeys(parse_term(t) for t in (term_tokens or [])))
    if not keys:
        raise LifecycleError('Select at least one semester to archive.')
    note = (note or '').strip()[:500]
    try:
        lock_lifecycle(conn)
        _lock_archive_forms(conn, keys)
        terms = {t['key']: t for t in list_terms(conn)}
        problems = []
        for key in keys:
            t = terms.get(key)
            label = t['label'] if t else term_token(*key)
            if t is None:
                problems.append(f'{label}: this semester has no timetables.')
            elif graduate and t['semester'] != 8:
                problems.append(f'{label}: only Semester 8 can be marked as graduated.')
            elif t['status'] == ARCHIVED:
                problems.append(f'{label}: already archived.')
            elif t['blockers']:
                problems.append(f"{label}: {' '.join(t['blockers'])}")
            elif t['warnings'] and not acknowledge_warnings:
                problems.append(f"{label}: {' '.join(t['warnings'])} Tick the "
                                'acknowledgement box to archive it anyway.')
        if problems:
            raise LifecycleError('Nothing was archived.', problems)

        now = _now()
        archived = {}
        for key in sorted(keys):
            t = terms[key]
            summary = json.dumps({
                'timetables': t['timetables'], 'sessions': t['sessions'],
                'students': t['students'], 'forms': t['forms'],
                'submissions': t['submissions'], 'warnings': t['warnings']},
                separators=(',', ':'))
            conn.execute(
                'INSERT OR IGNORE INTO semester_lifecycle('
                'academic_year_id, semester_id, branch_id, status) VALUES(?,?,?,?)',
                (*key, ACTIVE))
            cur = conn.execute(
                """UPDATE semester_lifecycle SET status='archived', archived_at=?,
                       archived_by=?, archive_note=?, archive_summary=?, graduated=?, updated_at=?
                   WHERE academic_year_id=? AND semester_id=? AND branch_id=?
                     AND status='active'""",
                (now, actor['id'] if actor else None, note or None, summary, int(graduate), now, *key))
            if cur.rowcount != 1:       # a concurrent request archived it first
                raise LifecycleError('Nothing was archived.',
                                     [f"{t['label']}: already archived."])
            # The staff tabs follow term status. Count newly archived suggestions
            # without changing resolution status or individual archive timestamps.
            moved = conn.execute(
                "SELECT COUNT(*) FROM student_complaints WHERE status<>'resolved' "
                "AND timetable_id IN (SELECT id FROM timetables WHERE academic_year_id=? "
                "AND semester_id=? AND branch_id=?)", key).fetchone()[0]
            archived[key] = {'label': t['label'], 'token': t['token'],
                             'summary': json.loads(summary), 'suggestions_archived': moved}
        done = [archived[key] for key in keys]
        for d in done:
            s = d['summary']
            insert_audit(
                conn, 'semester.archive', 'semester_lifecycle', None,
                f"{d['label']} archived: {s['sessions']} sessions, {s['students']} students, "
                f"{sum(s['forms'].values())} forms, {s['submissions']} submissions"
                + (f", {d['suggestions_archived']} suggestions" if d['suggestions_archived'] else '')
                + (f'. Note: {note}' if note else ''), actor=actor)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return done


def restore_term(conn, term_token_text, actor, reason):
    """Make an archived term active again.  A reason is required and audited."""
    key = parse_term(term_token_text)
    reason = (reason or '').strip()
    if len(reason) < 5:
        raise LifecycleError('Give a reason of at least 5 characters for restoring a '
                             'semester.')
    reason = reason[:500]
    try:
        lock_lifecycle(conn)
        # A transfer changes future permissions, never the archived branch ID.
        if conn.execute("""SELECT 1 FROM semesters s WHERE s.id=?
                AND EXISTS (SELECT 1 FROM department_years y WHERE y.branch_id=?)
                AND NOT EXISTS (SELECT 1 FROM department_years y WHERE y.branch_id=?
                    AND s.number BETWEEN y.study_year*2-1 AND y.study_year*2)""",
                (key[1], key[2], key[2])).fetchone():
            raise LifecycleError('Restore this study year to its original department allocation '
                                 'before reopening the archived semester.')
        now = _now()
        cur = conn.execute(
            """UPDATE semester_lifecycle SET status='active', restored_at=?, restored_by=?,
                   restore_reason=?, graduated=0, updated_at=?
               WHERE academic_year_id=? AND semester_id=? AND branch_id=?
                 AND status='archived'""",
            (now, actor['id'] if actor else None, reason, now, *key))
        if cur.rowcount != 1:
            raise LifecycleError('That semester is not archived.')
        label = term_label(conn, *key)
        insert_audit(conn, 'semester.restore', 'semester_lifecycle', None,
                     f'{label} restored to active. Reason: {reason}', actor=actor)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return label
