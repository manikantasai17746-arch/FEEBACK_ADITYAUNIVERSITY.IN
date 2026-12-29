"""Import the timetable workbook into the database.

Builds, from the real source data:

* ``assignments``  - unchanged legacy shape, plus timetable/period/semester/year
* ``branches``, ``semesters``, ``academic_years``, ``timetables``
* ``users`` (teachers + students), ``class_sessions``, ``enrollments``

Everything is idempotent: re-running only inserts what is missing.
"""
import hashlib
import json
import os
from datetime import date
import re
import secrets
import time
from collections import defaultdict
from io import BytesIO

import openpyxl
from werkzeug.security import generate_password_hash

from . import db
from . import semester_lifecycle as lifecycle


def _row_id(row):
    """Return the primary-key value from a sqlite3.Row or mapping."""
    if row is None:
        return None
    try:
        return row["id"]
    except Exception:
        return row[0]


HEADER_ROWS = 4  # rows 1..4 are titles/headers in the source workbook


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _branch_name(title, row3):
    """Best-effort human readable branch name from the sheet title row."""
    if row3:
        text = str(row3)
        if ',' in text:
            tail = text.split(',', 1)[1].strip()
            if tail:
                return tail
    return title


def ensure_reference_data(conn, semester_number, academic_year_name):
    conn.execute('INSERT OR IGNORE INTO academic_years(name) VALUES(?)', (academic_year_name,))
    # Semesters 1-8 always exist; later ones (5- and 6-year programmes) are created when used.
    for n in sorted(set(range(1, 9)) | {int(semester_number)}):
        conn.execute('INSERT OR IGNORE INTO semesters(number, label) VALUES(?,?)',
                     (n, f'Semester {n}'))
    ay = conn.execute('SELECT id FROM academic_years WHERE name=?',
                      (academic_year_name,)).fetchone()[0]
    sem = conn.execute('SELECT id FROM semesters WHERE number=?',
                       (semester_number,)).fetchone()[0]
    return ay, sem


def ensure_admin(conn, email, password):
    """Create the first admin only when none exists. Never overwrites an existing admin.

    Returns the admin user id, or None when credentials are missing and no admin
    has been created yet (caller decides whether to raise).
    """
    row = conn.execute("SELECT id FROM users WHERE role='admin' LIMIT 1").fetchone()
    if row:
        return _row_id(row)
    if not email or not password:
        return None
    email = email.strip().lower()
    conn.execute(
        'INSERT INTO users(role, username, email, name, password_hash, is_active, '
        'must_change_password) VALUES(?, ?, ?, ?, ?, 1, 0)',
        ('admin', email, email, 'Administrator', generate_password_hash(password)))
    row = conn.execute("SELECT id FROM users WHERE role='admin' LIMIT 1").fetchone()
    return _row_id(row)


def set_admin_credentials(conn, email, password):
    """Explicitly create or replace the first admin's login credentials.

    Safe to re-run: updates username, email, and password_hash for the first
    admin row, or creates one when the table has no admin yet.
    """
    if not email or not password:
        raise RuntimeError(
            'Set ADMIN_EMAIL and ADMIN_PASSWORD in the environment before syncing admin credentials.')
    email = email.strip().lower()
    row = conn.execute(
        "SELECT id FROM users WHERE role='admin' ORDER BY id LIMIT 1").fetchone()
    if row:
        admin_id = _row_id(row)
        conn.execute(
            'UPDATE users SET username=?, email=?, password_hash=?, is_active=1, '
            'must_change_password=0 WHERE id=?',
            (email, email, generate_password_hash(password), admin_id))
    else:
        admin_id = ensure_admin(conn, email, password)
        if admin_id is None:
            raise RuntimeError('Failed to create admin account.')
    conn.commit()
    return admin_id


def reset_student_teacher_passwords(conn, teacher_password, student_password):
    """Reset all student and teacher accounts to their configured defaults."""
    if not teacher_password or not student_password:
        raise RuntimeError(
            'Set DEFAULT_TEACHER_PASSWORD and DEFAULT_STUDENT_PASSWORD before resetting accounts.')
    teacher_hash = generate_password_hash(teacher_password)
    student_hash = generate_password_hash(student_password)
    try:
        teacher_count = conn.execute(
            "SELECT COUNT(*) FROM users WHERE role='teacher'").fetchone()[0]
        student_count = conn.execute(
            "SELECT COUNT(*) FROM users WHERE role='student'").fetchone()[0]
        conn.execute(
            "UPDATE users SET password_hash=?, must_change_password=1 WHERE role='teacher'",
            (teacher_hash,))
        conn.execute(
            "UPDATE users SET password_hash=? WHERE role='student'",
            (student_hash,))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return teacher_count, student_count


# --------------------------------------------------------------------------- #
# Reading + validating a timetable workbook
# --------------------------------------------------------------------------- #
REQUIRED_HEADERS = {
    'timetable': ('time table', 'timetable'),
    'course_code': ('course code',),
    'course_name': ('course name',),
    'emp_code': ('emp.code', 'emp code', 'empcode'),
    'emp_name': ('emp.name', 'emp name', 'empname'),
    'roll': ('roll.no', 'roll no', 'rollno', 'roll'),
}
# Optional columns.  Teachers no longer log in to set these, so when the workbook
# carries them the import records lab availability, room and Second Faculty.
OPTIONAL_HEADERS = {
    'lab': ('lab', 'lab available', 'lab?'),
    'course_type': ('course type', 'coursetype'),
    'second_emp_code': ('second emp.code', 'second emp code', 'second empcode',
                        'second faculty emp.code', 'second faculty code'),
    'second_emp_name': ('second emp.name', 'second emp name', 'second empname',
                        'second faculty emp.name', 'second faculty name'),
    'room': ('room no', 'room no.', 'room', 'room number', 'lab room no'),
}
_YES = {'yes', 'y', 'true', '1', 'available'}
ACADEMIC_YEAR_RE = re.compile(r'^\d{4}-\d{2}$')


class ImportErrorReport(ValueError):
    """Raised when a workbook cannot be imported; ``problems`` lists why."""

    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__('; '.join(self.problems[:5]))


def read_upload(upload):
    """Validate an uploaded .xlsx and parse it: ``(raw, branch_names, report)``."""
    if not upload or not upload.filename:
        raise ImportErrorReport(['Choose an Excel (.xlsx) file first.'])
    if not upload.filename.lower().endswith('.xlsx'):
        raise ImportErrorReport(['Only .xlsx files are accepted. In Excel use '
                                 'File → Save As → Excel Workbook (.xlsx).'])
    data = upload.read()
    if not data.startswith(b'PK\x03\x04'):      # real .xlsx files are zip archives
        raise ImportErrorReport(['The file is not a valid .xlsx workbook.'])
    return read_workbook(BytesIO(data))


def run_upload_import(app, raw, branch_names, report, semester, year, filename,
                      before_commit=None):
    """Import a parsed upload once. Returns ``(http_status, problems, stats)``."""
    extras = report.get('extras') or {}
    if before_commit is None:
        from .department_years import routes, remap
        destinations = routes(db.get_db(), semester)
        mapping = {code: destinations.get(code, code) for code in branch_names}
        if not all(mapping.values()):
            return 422, ['No assigned HOD for this department and semester.'], None
        raw, branch_names, extras = remap(raw, branch_names, extras, mapping)
    payload = [branch_names, raw]
    if extras:       # old workbooks keep their old fingerprint; lab/room/second changes count
        payload.append(sorted([list(k), v] for k, v in extras.items()))
    fingerprint_data = json.dumps(payload, ensure_ascii=False, separators=(',', ':'))
    fingerprint = hashlib.sha256(fingerprint_data.encode('utf-8')).hexdigest()
    conn = db.get_db()
    import_id = None
    try:
        state, import_id = claim_timetable_import(conn, fingerprint, semester, year, filename)
        if state == 'completed' and len(branch_names) == 1:
            # A HOD may have removed this department's entire term. Only reclaim
            # the exact upload, never another department's import history.
            retry = conn.execute(
                """UPDATE timetable_imports SET status='importing', started_ts=?, filename=?
                   WHERE fingerprint=? AND semester=? AND academic_year=? AND status='completed'
                   AND NOT EXISTS (
                       SELECT 1 FROM timetables t JOIN branches b ON b.id=t.branch_id
                       JOIN semesters s ON s.id=t.semester_id
                       JOIN academic_years ay ON ay.id=t.academic_year_id
                       WHERE b.code=? AND s.number=? AND ay.name=?)
                   RETURNING id""",
                (int(time.time()), filename, fingerprint, semester, year,
                 next(iter(branch_names)), semester, year)).fetchone()
            if retry:
                state, import_id = 'claimed', retry[0]
                conn.commit()
        if state == 'completed':
            return 409, [f'This workbook has already been imported for semester {semester}, '
                         f'{year}. No changes were made.'], None
        if state == 'importing':
            return 409, ['This workbook is already being imported for the selected semester '
                         'and academic year. Please wait for the current import to finish.'], None

        def note(message):
            if message.startswith('Warning:'):
                report['warnings'].append(message)
        stats = import_timetable(app, semester, year, progress=note,
                                 raw_data=(raw, branch_names, extras),
                                 before_commit=before_commit)
        complete_timetable_import(conn, import_id)
    except ImportErrorReport as exc:           # refused by validation: nothing was written
        conn.rollback()
        if import_id is not None:
            release_timetable_import(conn, import_id)
        return 422, list(exc.problems) + ['Nothing was imported.'], None
    except Exception as exc:
        app.logger.exception('Excel import failed')
        conn.rollback()
        if import_id is not None:
            release_timetable_import(conn, import_id)
        return 500, [f'Import failed and nothing was saved: {exc}'], None
    return 200, [], stats


def claim_timetable_import(conn, fingerprint, semester, academic_year, filename,
                           now=None, stale_after=3600):
    """Atomically claim an import, returning (state, import_id)."""
    now = int(time.time() if now is None else now)
    row = conn.execute(
        """INSERT INTO timetable_imports(
               fingerprint, semester, academic_year, filename, status, started_ts)
           VALUES(?,?,?,?, 'importing', ?)
           ON CONFLICT(fingerprint, semester, academic_year) DO NOTHING
           RETURNING id""",
        (fingerprint, semester, academic_year, filename, now)).fetchone()
    if row:
        conn.commit()
        return 'claimed', row[0]

    existing = conn.execute(
        """SELECT id, status, started_ts FROM timetable_imports
           WHERE fingerprint=? AND semester=? AND academic_year=?""",
        (fingerprint, semester, academic_year)).fetchone()
    if not existing:
        raise RuntimeError('Could not determine the status of the workbook import.')
    if existing[1] == 'completed':
        return 'completed', None
    if existing[2] < now - stale_after:
        row = conn.execute(
            """UPDATE timetable_imports SET filename=?, started_ts=?
               WHERE id=? AND status='importing' AND started_ts < ?
               RETURNING id""",
            (filename, now, existing[0], now - stale_after)).fetchone()
        if row:
            conn.commit()
            return 'claimed', row[0]
    return 'importing', None


def complete_timetable_import(conn, import_id):
    conn.execute("UPDATE timetable_imports SET status='completed' WHERE id=?",
                 (import_id,))
    conn.commit()


def release_timetable_import(conn, import_id):
    conn.execute("DELETE FROM timetable_imports WHERE id=? AND status='importing'",
                 (import_id,))
    conn.commit()


# --------------------------------------------------------------------------- #
# Reviewing and deleting imported timetable data
#
# The import is additive and does NOT tag rows with the file that produced them, so
# several workbooks imported for the same semester + academic year cannot be told
# apart afterwards.  Deletion is therefore scoped to a (semester, academic year)
# pair: it removes everything the imports for that pair created.
# --------------------------------------------------------------------------- #
_SCOPE_TIMETABLES = (
    "SELECT t.id FROM timetables t "
    "JOIN semesters s ON s.id = t.semester_id "
    "JOIN academic_years ay ON ay.id = t.academic_year_id "
    "WHERE s.number = ? AND ay.name = ?")
_SCOPE_SESSIONS = (
    f"SELECT cs.id FROM class_sessions cs WHERE cs.timetable_id IN ({_SCOPE_TIMETABLES})")

# Data that other features build on top of an import.  If any of it exists for the
# scope the import is locked: deleting it would orphan feedback, results or HOD work.
# (label, SQL counting the dependent rows; each takes (semester, year) twice or once)
# HOD allocations that an HOD's own semester import created (see hod.import_semester).
# They are part of the import, so they neither lock it nor survive its deletion.
_IMPORT_ALLOCATION = (
    "EXISTS (SELECT 1 FROM allocation_history h WHERE h.reason = 'semester_import' "
    "AND h.timetable_id = hod_allocations.timetable_id "
    "AND h.new_hod_user_id = hod_allocations.hod_user_id)")

_BLOCKERS = (
    ('feedback form(s), including archived ones',
     f"SELECT COUNT(*) FROM feedback_forms WHERE timetable_id IN ({_SCOPE_TIMETABLES}) "
     f"OR session_id IN ({_SCOPE_SESSIONS})", 4),
    ('form-to-session link(s)',
     f"SELECT COUNT(*) FROM form_sessions WHERE session_id IN ({_SCOPE_SESSIONS})", 2),
    ('student submission(s)',
     f"SELECT COUNT(*) FROM submissions WHERE session_id IN ({_SCOPE_SESSIONS})", 2),
    ('feedback response(s)',
     f"SELECT COUNT(*) FROM feedback_responses WHERE session_id IN ({_SCOPE_SESSIONS})", 2),
    ('published result(s)',
     f"SELECT COUNT(*) FROM result_publications WHERE session_id IN ({_SCOPE_SESSIONS})", 2),
    ('second-faculty assignment(s)',
     f"SELECT COUNT(*) FROM second_faculty_assignments WHERE timetable_id IN "
     f"({_SCOPE_TIMETABLES}) OR session_id IN ({_SCOPE_SESSIONS})", 4),
    ('lab faculty assignment(s)',
     f"SELECT COUNT(*) FROM lab_faculty_assignments WHERE session_id IN ({_SCOPE_SESSIONS})", 2),
    ('teacher room/lab setting(s)',
     f"SELECT COUNT(*) FROM teacher_subject_settings WHERE session_id IN ({_SCOPE_SESSIONS})", 2),
    ('HOD allocation(s)',
     f"SELECT COUNT(*) FROM hod_allocations WHERE timetable_id IN ({_SCOPE_TIMETABLES}) "
     f"AND NOT {_IMPORT_ALLOCATION}", 2),
    ('teacher replacement record(s)',
     f"SELECT COUNT(*) FROM class_replacements WHERE old_session_id IN ({_SCOPE_SESSIONS})", 2),
    ('student complaint(s)',
     f"SELECT COUNT(*) FROM student_complaints WHERE timetable_id IN ({_SCOPE_TIMETABLES})", 2),
    ('archived semester(s) - archived data is never deleted',
     "SELECT COUNT(*) FROM semester_lifecycle sl "
     "JOIN semesters s ON s.id = sl.semester_id "
     "JOIN academic_years ay ON ay.id = sl.academic_year_id "
     "WHERE sl.status = 'archived' AND s.number = ? AND ay.name = ?", 2),
)

# Every (table, column) that points at users.id.  A student/teacher account created by
# an import is only removed when none of these still reference it.  A test compares this
# list with the live schema so a future table cannot be forgotten.
USER_REFERENCES = (
    ('allocation_history', 'actor_user_id'), ('audit_log', 'actor_user_id'),
    ('class_replacements', 'changed_by'), ('class_replacements', 'ended_by'),
    ('class_replacements', 'new_teacher_user_id'),
    ('class_replacements', 'old_teacher_user_id'),
    ('class_sessions', 'teacher_user_id'),
    ('dean_hod_assignments', 'created_by'), ('dean_hod_assignments', 'hod_user_id'),
    ('dean_hod_assignments', 'dean_user_id'),
    ('dean_hod_exclusions', 'dean_user_id'), ('dean_hod_exclusions', 'hod_user_id'),
    ('email_codes', 'user_id'), ('employee_photos', 'uploaded_by'),
    ('enrollments', 'student_user_id'), ('feedback_forms', 'created_by'),
    ('feedback_requirements', 'created_by'), ('form_drafts', 'student_user_id'),
    ('form_eligible_students', 'student_user_id'),
    ('form_tickets', 'hod_id'), ('form_tickets', 'reviewed_by'),
    ('hod_allocations', 'created_by'), ('hod_allocations', 'hod_user_id'),
    ('historical_scores', 'imported_by'), ('historical_faculty_scores', 'imported_by'),
    ('improvement_action_log', 'actor_user_id'), ('improvement_actions', 'created_by'),
    ('improvement_actions', 'owner_user_id'), ('lab_batch_students', 'student_user_id'),
    ('lab_faculty_assignments', 'created_by'),
    ('lab_faculty_assignments', 'lab_teacher_user_id'),
    ('lab_faculty_assignments', 'main_teacher_user_id'),
    ('notifications', 'user_id'), ('question_sets', 'owner_user_id'),
    ('result_publications', 'unpublished_by'), ('result_publications', 'published_by'),
    ('semester_lifecycle', 'archived_by'), ('semester_lifecycle', 'restored_by'),
    ('second_faculty_assignments', 'second_teacher_user_id'),
    ('second_faculty_assignments', 'main_teacher_user_id'),
    ('second_faculty_import_batches', 'imported_by'),
    ('session_students', 'student_user_id'),
    ('student_authenticators', 'user_id'), ('student_backup_codes', 'user_id'),
    ('student_complaints', 'student_user_id'), ('student_trusted_devices', 'user_id'),
    ('submissions', 'student_user_id'),
    ('teacher_pending_access', 'changed_by'),
    ('teacher_report_access', 'changed_by'),
    ('teacher_subject_settings', 'updated_by'),
    ('teacher_subject_settings', 'teacher_user_id'),
    ('user_department_scopes', 'user_id'),
    ('user_status_history', 'changed_by'), ('user_status_history', 'user_id'),
)


def timetable_import_scope_counts(conn, semester, academic_year):
    """What an import for this semester + academic year put into the system."""
    p = (semester, academic_year)
    one = lambda sql, n=1: conn.execute(sql, p * n).fetchone()[0]    # noqa: E731
    return {
        'timetables': one(f"SELECT COUNT(*) FROM ({_SCOPE_TIMETABLES}) x"),
        'sessions': one(f"SELECT COUNT(*) FROM ({_SCOPE_SESSIONS}) x"),
        'students': one(
            f"SELECT COUNT(DISTINCT student_user_id) FROM enrollments "
            f"WHERE timetable_id IN ({_SCOPE_TIMETABLES})"),
        'teachers': one(
            f"SELECT COUNT(DISTINCT teacher_user_id) FROM class_sessions "
            f"WHERE timetable_id IN ({_SCOPE_TIMETABLES})"),
        'assignments': conn.execute(
            "SELECT COUNT(*) FROM assignments WHERE semester=? AND academic_year=?",
            p).fetchone()[0],
    }


def timetable_import_blockers(conn, semester, academic_year):
    """[(label, count)] of dependent data that makes this import un-deletable."""
    found = []
    for label, sql, times in _BLOCKERS:
        n = conn.execute(sql, (semester, academic_year) * (times // 2)).fetchone()[0]
        if n:
            found.append((label, n))
    return found


def list_timetable_imports(conn):
    """Every recorded workbook import (newest first) with what its semester holds now."""
    rows = conn.execute(
        """SELECT id, filename, semester, academic_year, status, started_ts
           FROM timetable_imports ORDER BY started_ts DESC, id DESC""").fetchall()
    cache, out = {}, []
    for r in rows:
        key = (r[2], r[3])
        if key not in cache:
            cache[key] = (timetable_import_scope_counts(conn, *key),
                          timetable_import_blockers(conn, *key))
        counts, blockers = cache[key]
        out.append({'id': r[0], 'filename': r[1], 'semester': r[2], 'academic_year': r[3],
                    'status': r[4], 'started_ts': r[5], 'counts': counts,
                    'stuck': r[4] == 'importing' and r[5] < time.time() - 3600,
                    'blockers': blockers,
                    'imported_at': time.strftime('%d %b %Y, %H:%M UTC', time.gmtime(r[5])),
                    'siblings': sum(1 for x in rows if (x[2], x[3]) == key) - 1})
    return out


def stuck_timetable_imports(conn):
    """Imports still unfinished after an hour (same limit as a retry claim)."""
    return [{'id': r[0], 'filename': r[1], 'semester': r[2], 'academic_year': r[3]}
            for r in conn.execute(
                """SELECT id, filename, semester, academic_year FROM timetable_imports
                   WHERE status='importing' AND started_ts < ? ORDER BY started_ts DESC""",
                (int(time.time()) - 3600,)).fetchall()]


def clear_stuck_timetable_import(conn, import_id):
    """Remove only the history row. Returns its filename, or None if not stuck."""
    row = conn.execute(
        """DELETE FROM timetable_imports
           WHERE id=? AND status='importing' AND started_ts < ? RETURNING filename""",
        (import_id, int(time.time()) - 3600)).fetchone()
    conn.commit()
    return row[0] if row else None


def unassigned_hod_terms(conn):
    """Timetables no HOD owns, grouped by term, with the HODs who need them assigned.

    Only HODs who already have assigned timetables are offered: an HOD with none sees
    the whole department, and giving them one would hide all the others.
    """
    from .semester_lifecycle import archived_term_clause
    rows = conn.execute(
        f"""SELECT t.branch_id, t.semester_id, t.academic_year_id, b.code, s.number, a.name,
                   COUNT(*)
            FROM timetables t JOIN branches b ON b.id=t.branch_id
            JOIN semesters s ON s.id=t.semester_id
            JOIN academic_years a ON a.id=t.academic_year_id
            WHERE t.is_deleted=0 AND NOT {archived_term_clause('t')}
              AND NOT EXISTS (SELECT 1 FROM hod_allocations h WHERE h.timetable_id=t.id)
            GROUP BY t.branch_id, t.semester_id, t.academic_year_id, b.code, s.number, a.name
            ORDER BY a.name DESC, b.code, s.number""").fetchall()
    out = []
    for r in rows:
        hods = [{'id': h[0], 'name': h[1], 'emp_code': h[2]} for h in conn.execute(
            """SELECT u.id, u.name, u.emp_code FROM users u
               WHERE u.role='hod' AND u.is_active=1
                 AND EXISTS (SELECT 1 FROM hod_allocations x WHERE x.hod_user_id=u.id)
                 AND u.id IN (SELECT user_id FROM user_department_scopes WHERE branch_id=?
                              UNION SELECT hod_user_id FROM hod_allocations WHERE branch_id=?)
               ORDER BY u.name""", (r[0], r[0])).fetchall()]
        if hods:
            out.append({'key': f'{r[2]}:{r[0]}:{r[1]}', 'branch': r[3], 'semester': r[4],
                        'academic_year': r[5], 'timetables': r[6], 'hods': hods})
    return out


def assign_term_to_hod(conn, key, hod_id):
    """Give a term's unowned timetables to an HOD. Returns (term, count) or None."""
    term = next((t for t in unassigned_hod_terms(conn) if t['key'] == key), None)
    if not term or hod_id not in {h['id'] for h in term['hods']}:
        return None
    ay, br, sem = (int(x) for x in key.split(':'))
    ids = [r[0] for r in conn.execute(
        """SELECT t.id FROM timetables t WHERE t.academic_year_id=? AND t.branch_id=?
             AND t.semester_id=? AND t.is_deleted=0
             AND NOT EXISTS (SELECT 1 FROM hod_allocations h WHERE h.timetable_id=t.id)""",
        (ay, br, sem)).fetchall()]
    for tid in ids:
        conn.execute(
            """INSERT INTO hod_allocations(hod_user_id, academic_year_id, branch_id,
                   semester_id, timetable_id, created_by) VALUES(?,?,?,?,?,?)""",
            (hod_id, ay, br, sem, tid, hod_id))
        conn.execute(
            """INSERT INTO allocation_history(allocation_key, academic_year_id, branch_id,
                   semester_id, timetable_id, new_hod_user_id, action, reason)
               VALUES(?,?,?,?,?,?,'admin_assign','admin_import_page')""",
            (f'{ay}:{br}:{sem}:{tid}', ay, br, sem, tid, hod_id))
    conn.commit()
    return term, len(ids)


def get_timetable_import(conn, import_id):
    row = conn.execute(
        "SELECT id, filename, semester, academic_year, status, started_ts "
        "FROM timetable_imports WHERE id=?", (import_id,)).fetchone()
    return None if row is None else {
        'id': row[0], 'filename': row[1], 'semester': row[2], 'academic_year': row[3],
        'status': row[4], 'started_ts': row[5]}


def delete_timetable_import(conn, semester, academic_year):
    """Remove all imported timetable data for one semester + academic year.

    Deletes the timetables, class sessions, enrollments, eligibility rows and legacy
    assignments, forgets the recorded files (so the workbook may be imported again) and
    removes student/teacher accounts that exist only because of the import (no other
    record references them).  Refuses when feedback/results depend on the data.

    The caller owns the transaction: commit on success, roll back on any exception.
    Returns a dict of what was removed.
    """
    blockers = timetable_import_blockers(conn, semester, academic_year)
    if blockers:
        raise ValueError('This import is in use: ' +
                         ', '.join(f'{n} {label}' for label, n in blockers))
    p = (semester, academic_year)
    # Accounts the import may have created; decided after their links are gone.
    candidates = sorted({r[0] for r in conn.execute(
        f"""SELECT student_user_id FROM enrollments WHERE timetable_id IN ({_SCOPE_TIMETABLES})
            UNION SELECT student_user_id FROM session_students
                  WHERE session_id IN ({_SCOPE_SESSIONS})
            UNION SELECT teacher_user_id FROM class_sessions
                  WHERE timetable_id IN ({_SCOPE_TIMETABLES}) AND teacher_user_id IS NOT NULL""",
        p * 3).fetchall()})

    removed = {}
    def run(name, sql, params):
        cur = conn.execute(sql, params)
        removed[name] = cur.rowcount if cur.rowcount is not None else 0

    run('allocations', f"DELETE FROM hod_allocations WHERE timetable_id IN "
        f"({_SCOPE_TIMETABLES}) AND {_IMPORT_ALLOCATION}", p)
    run('eligibility', f"DELETE FROM session_students WHERE session_id IN ({_SCOPE_SESSIONS})",
        p)
    run('enrollments', f"DELETE FROM enrollments WHERE timetable_id IN ({_SCOPE_TIMETABLES})", p)
    run('sessions', f"DELETE FROM class_sessions WHERE timetable_id IN ({_SCOPE_TIMETABLES})", p)
    run('timetables', f"DELETE FROM timetables WHERE id IN ({_SCOPE_TIMETABLES})", p)
    run('assignments', "DELETE FROM assignments WHERE semester=? AND academic_year=?", p)
    run('files', "DELETE FROM timetable_imports WHERE semester=? AND academic_year=?", p)

    unused = ' AND '.join(
        f'NOT EXISTS (SELECT 1 FROM {t} WHERE {c} = users.id)' for t, c in USER_REFERENCES)
    removed['accounts'] = 0
    for i in range(0, len(candidates), 500):
        chunk = candidates[i:i + 500]
        marks = ','.join('?' for _ in chunk)
        cur = conn.execute(
            f"DELETE FROM users WHERE role IN ('student','teacher') AND teacher_master=0 AND id IN ({marks}) "
            f"AND {unused}", tuple(chunk))
        removed['accounts'] += cur.rowcount or 0
    # A removed teacher's permanent access code (and the address it was emailed to) goes too.
    conn.execute('DELETE FROM teacher_access_codes WHERE user_id NOT IN (SELECT id FROM users)')
    return removed


def _norm_header(value):
    return re.sub(r'\s+', ' ', str(value or '')).strip().lower()


def _clean(value):
    """Cell -> trimmed string; whole-number floats lose the trailing '.0'."""
    if value is None:
        return ''
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).strip()


def _find_header(rows):
    """Return (index_in_rows, {field: column_index}) for the header row."""
    for i, row in enumerate(rows):
        cells = [_norm_header(c) for c in row]
        cols = {}
        for field, names in REQUIRED_HEADERS.items():
            for j, c in enumerate(cells):
                if c in names:
                    cols[field] = j
                    break
        if len(cols) == len(REQUIRED_HEADERS):
            for field, names in OPTIONAL_HEADERS.items():
                for j, c in enumerate(cells):
                    if c in names:
                        cols[field] = j
                        break
            return i, cols
    return None, {}


def split_second_faculty(codes, names=''):
    """Split a "Second Emp.Code" / "Second Emp.Name" cell pair into people.

    The college workbook may list several Second Faculty in one cell,
    separated by ``;`` (codes ``6470;6705`` with names ``A;B``).  Each code is
    one person.  Names are paired with codes by position; a missing name falls
    back to the code.  Blank pieces and repeated codes are dropped.
    Returns a list of ``(code, name)``.
    """
    code_list = [c.strip() for c in str(codes or '').split(';')]
    name_list = [n.strip() for n in str(names or '').split(';')]
    out, seen = [], set()
    for i, code in enumerate(code_list):
        if not code or code in seen:
            continue
        seen.add(code)
        name = name_list[i] if i < len(name_list) and name_list[i] else code
        out.append((code, name))
    return out


def _collect_extra(extras, warnings, key, vals):
    """Fold one row's Lab / Course Type / Room No / Second Emp into its session.

    Every student row of a session repeats the same values.  The first
    non-empty value wins; a different later value is reported, not applied.
    """
    lab = vals.get('lab', '').strip().lower()
    course_type = vals.get('course_type', '').strip().upper()
    new = {
        'lab': None if not lab else (lab in _YES),
        'course_type': course_type if course_type in ('I', 'L') else None,
        'room': vals.get('room', '').strip(),
        'second_code': vals.get('second_emp_code', '').strip(),
        'second_name': vals.get('second_emp_name', '').strip(),
    }
    cur = extras.setdefault(key, {'lab': None, 'course_type': None, 'room': '', 'second_code': '',
                                  'second_name': ''})
    for field, value in new.items():
        if value in (None, ''):
            continue
        if cur[field] in (None, ''):
            cur[field] = value
        elif cur[field] != value:
            msg = (f'{key[0]} / {key[1]} / {key[2]}: different {field.replace("_", " ")} '
                   f'values in the same section ({cur[field]!r} kept, {value!r} ignored).')
            if msg not in warnings and len(warnings) < 20:
                warnings.append(msg)


# Separate "Second Faculty" sheet (one row per timetable / course / theory teacher,
# not per student).  It lists only the lab sections: Lab is YES, with the Second
# Emp.Code(s) and the lab Room No.
SECOND_SHEET_HEADERS = {
    'timetable': ('time table', 'timetable'),
    'course_code': ('course code',),
    'emp_code': ('theory emp.code', 'theory emp code', 'theory empcode', 'emp.code', 'emp code'),
    'second_emp_code': ('second emp.code', 'second emp code', 'second empcode',
                        'second faculty emp.code', 'second faculty code'),
}
SECOND_SHEET_OPTIONAL = {
    'lab': OPTIONAL_HEADERS['lab'],
    'course_type': OPTIONAL_HEADERS['course_type'],
    'second_emp_name': OPTIONAL_HEADERS['second_emp_name'],
    'room': OPTIONAL_HEADERS['room'],
}


def _find_second_sheet_header(rows):
    """Header of a Second Faculty sheet, or ``(None, {})`` (student sheets have Roll.No)."""
    for i, row in enumerate(rows):
        cells = [_norm_header(c) for c in row]
        if any(c in REQUIRED_HEADERS['roll'] for c in cells):
            return None, {}
        cols = {}
        for field, names in {**SECOND_SHEET_HEADERS, **SECOND_SHEET_OPTIONAL}.items():
            for j, c in enumerate(cells):
                if c in names:
                    cols[field] = j
                    break
        if all(f in cols for f in SECOND_SHEET_HEADERS) and 'theory emp.code' in cells \
                or all(f in cols for f in SECOND_SHEET_HEADERS) and 'lab' in cols:
            return i, cols
    return None, {}


def _student_sheet_for(second_title, student_titles):
    """The student sheet a "<name> Second Faculty" sheet belongs to."""
    stem = re.sub(r'(?i)\bsecond\s*faculty\b', '', second_title).strip().lower()
    if not stem:
        return None
    for title in student_titles:
        low = title.lower()
        if low == stem or low.startswith(stem + ' ') or stem.startswith(low + ' '):
            return title
    return None


def _apply_second_sheets(second_sheets, student_titles, extras, warnings):
    """Fold separate Second Faculty sheets into ``extras``.

    Sessions of the matching student sheet that the Second Faculty sheet does not list
    have no lab; the listed ones get Lab YES, the Second Emp.Code(s) and the lab room.
    """
    for title, rows, cols in second_sheets:
        target = _student_sheet_for(title, student_titles)
        if target is None:
            warnings.append(f'Sheet "{title}" skipped: no matching student sheet '
                            f'(its name should start with the student sheet name).')
            continue
        for key, ex in extras.items():            # not listed below -> no lab
            if key[0] == target and ex['lab'] is None:
                ex['lab'] = False
        for r in rows:
            if not r or all(c is None or _clean(c) == '' for c in r):
                continue
            vals = {f: _clean(r[j]) if j < len(r) else '' for f, j in cols.items()}
            if not all(vals.get(f) for f in ('timetable', 'course_code', 'emp_code')):
                continue
            key = (target, vals['timetable'], vals['course_code'], vals['emp_code'])
            if key not in extras:
                warnings.append(f'{title}: {key[1]} / {key[2]} / {key[3]} is not in the '
                                f'student sheet and was ignored.')
                continue
            course_type = (vals.get('course_type') or '').strip().upper()
            if course_type in ('I', 'L'):
                current = extras[key].get('course_type')
                if not current:
                    extras[key]['course_type'] = course_type
                elif current != course_type:
                    msg = (f'{key[0]} / {key[1]} / {key[2]}: different course type '
                           f'values in the same section ({current!r} kept, {course_type!r} ignored).')
                    if msg not in warnings and len(warnings) < 20:
                        warnings.append(msg)
            lab = vals.get('lab', '') or 'YES'     # a listed row is a lab section
            if lab.strip().lower() in _YES:
                extras[key]['lab'] = True
            elif extras[key]['lab'] is None or extras[key]['lab'] is False:
                extras[key]['lab'] = False
            for field, name in (('second_code', 'second_emp_code'),
                                ('second_name', 'second_emp_name'), ('room', 'room')):
                if vals.get(name):
                    extras[key][field] = vals[name]


def read_workbook(source):
    """Parse a timetable workbook (path or file-like object).

    Returns ``(raw, branch_names, report)`` where ``raw`` is a list of
    ``(dept, timetable, course_code, course_name, emp_code, emp_name, roll)``
    tuples.  ``report`` carries ``sheets``, ``skipped_rows`` and ``warnings``.
    Raises :class:`ImportErrorReport` if nothing usable is found.
    """
    try:
        wb = openpyxl.load_workbook(source, read_only=True, data_only=True)
    except Exception as exc:
        raise ImportErrorReport(
            [f'This is not a readable .xlsx workbook ({type(exc).__name__}).'])

    raw, branch_names = [], {}
    report = {'sheets': [], 'skipped_rows': 0, 'warnings': [], 'extras': {}}
    extras = report['extras']          # (dept, timetable, course, emp) -> lab/room/second
    second_sheets = []                 # (title, rows, header index, columns)
    try:
        for ws in wb:
            head = list(ws.iter_rows(min_row=1, max_row=12, values_only=True))
            hidx, cols = _find_header(head)
            if hidx is None:
                s_idx, s_cols = _find_second_sheet_header(head)
                if s_idx is not None:
                    second_sheets.append((ws.title, list(ws.iter_rows(
                        min_row=s_idx + 2, values_only=True)), s_cols))
                    continue
                report['warnings'].append(
                    f'Sheet "{ws.title}" skipped: no header row with '
                    f'Time Table / Course Code / Course Name / Emp.Code / '
                    f'Emp.Name / Roll.No.')
                continue
            title_row = head[2][0] if len(head) >= 3 and head[2] and hidx >= 3 else None
            branch_names[ws.title] = _branch_name(ws.title, title_row)
            count = 0
            for r in ws.iter_rows(min_row=hidx + 2, values_only=True):
                if not r or all(c is None or _clean(c) == '' for c in r):
                    continue
                vals = {f: _clean(r[j]) if j < len(r) else '' for f, j in cols.items()}
                if not all(vals[f] for f in ('roll', 'emp_code', 'course_code', 'timetable')):
                    report['skipped_rows'] += 1
                    continue
                if ('lab' in vals or 'course_type' in vals or 'room' in vals
                        or 'second_emp_code' in vals):
                    _collect_extra(extras, report['warnings'],
                                   (ws.title, vals['timetable'], vals['course_code'],
                                    vals['emp_code']), vals)
                raw.append((ws.title, vals['timetable'], vals['course_code'],
                            vals['course_name'] or vals['course_code'],
                            vals['emp_code'], vals['emp_name'] or vals['emp_code'],
                            vals['roll'].upper()))
                count += 1
            report['sheets'].append((ws.title, count))
        _apply_second_sheets(second_sheets, [t for t, _n in report['sheets']],
                             extras, report['warnings'])
    finally:
        wb.close()

    if not raw:
        raise ImportErrorReport(
            report['warnings'] or ['No timetable rows were found in this workbook.'])
    if report['skipped_rows']:
        report['warnings'].append(
            f"{report['skipped_rows']} row(s) skipped because Roll.No, Emp.Code, "
            f"Course Code or Time Table was empty.")
    return raw, branch_names, report


def summarize(raw, report):
    """Counts shown on the 'Check file' preview (nothing is written)."""
    extras = report.get('extras') or {}
    return {
        'rows': len(raw),
        'branches': len({r[0] for r in raw}),
        'timetables': len({(r[0], r[1]) for r in raw}),
        'subjects': len({r[2] for r in raw}),
        'teachers': len({r[4] for r in raw}),
        'students': len({r[6] for r in raw}),
        'sheets': report['sheets'],
        'warnings': report['warnings'],
        'lab_sessions': sum(1 for e in extras.values() if e['lab']),
        'no_lab_sessions': sum(1 for e in extras.values() if e['lab'] is False),
        'second_faculty': len({(k, code) for k, e in extras.items() if e['lab']
                               for code, _n in split_second_faculty(
                                   e['second_code'], e['second_name'])
                               if code != k[3]}),   # k[3] = the main Emp.Code
        'rooms': sum(1 for e in extras.values() if e['room']),
        'course_type_integrated': sum(1 for e in extras.values() if e.get('course_type') == 'I'),
        'course_type_lab_only': sum(1 for e in extras.values() if e.get('course_type') == 'L'),
        'has_extras': bool(extras),
    }


def validate_semester_year(semester_number, academic_year):
    try:
        semester_number = int(semester_number)
    except (TypeError, ValueError):
        raise ImportErrorReport(['Semester must be a number from 1 to 12.'])
    if not 1 <= semester_number <= 12:
        raise ImportErrorReport(['Semester must be a number from 1 to 12.'])
    academic_year = (academic_year or '').strip()
    if not ACADEMIC_YEAR_RE.match(academic_year):
        raise ImportErrorReport(['Academic year must look like 2025-26.'])
    return semester_number, academic_year


def validate_import_lifecycle(conn, raw, semester_number, academic_year,
                              enforce_archive_first=False, second_codes=()):
    """Checks that must pass before any row is written.  Returns ``(problems, warnings)``.

    * the import may not write into an archived semester;
    * a student may appear in only one timetable of the workbook;
    * only active HODs and Deans with a matching employee code can share
      their login identifier with a separate teaching profile;
    * students still active in an EARLIER, un-archived semester produce a warning, or
      block the import when ``enforce_archive_first`` is set (archive that semester
      first) - this is how promotion is made explicit.
    """
    problems, warnings = [], []
    depts = sorted({r[0] for r in raw})
    for label in lifecycle.archived_conflicts_for_import(conn, semester_number,
                                                          academic_year, depts):
        problems.append(f'{label} is archived. Archived semesters are read-only; restore '
                        'it first if it really must be changed.')

    tts = defaultdict(set)
    for dept, tt, _cc, _cn, _emp, _en, roll in raw:
        tts[roll].add((dept, tt))
    multi = sorted(r for r, v in tts.items() if len(v) > 1)
    if multi:
        problems.append(f'{len(multi)} student(s) appear in more than one timetable '
                        f'(e.g. {", ".join(multi[:5])}). Each student must belong to '
                        'exactly one timetable.')

    rolls = sorted(tts)
    emps = sorted({r[4] for r in raw}.union(second_codes))
    clash = []
    for names, role in ((rolls, 'student'), (emps, 'teacher')):
        for i in range(0, len(names), 500):
            chunk = names[i:i + 500]
            marks = ','.join('?' * len(chunk))
            for username, existing_role, code, active in conn.execute(
                    f"SELECT username, role, emp_code, is_active FROM users "
                    f"WHERE username IN ({marks}) AND role <> ?", (*chunk, role)):
                if (role == 'teacher' and existing_role in ('hod', 'dean')
                        and active and code == username):
                    continue
                clash.append(f'{username} ({existing_role})')
            if role == 'student':
                # A staff login may have a role-specific username instead of its employee code.
                clash.extend(f'{code} ({staff_role})' for code, staff_role in conn.execute(
                    f"SELECT emp_code, role FROM users WHERE emp_code IN ({marks}) "
                    "AND role IN ('teacher','hod','dean') AND username<>emp_code", tuple(chunk)))
    both = sorted(set(rolls) & set(emps))
    if both:
        clash += [f'{x} (used as both roll number and employee code)' for x in both]
    if clash:
        problems.append('Identity conflict - student rolls and Main or Second Faculty '
                        'employee codes must belong to distinct accounts: '
                        + ', '.join(clash[:8]) + ('...' if len(clash) > 8 else ''))

    this = (academic_year, semester_number)
    earlier, other = defaultdict(set), defaultdict(set)
    for i in range(0, len(rolls), 500):
        chunk = rolls[i:i + 500]
        for roll, ay, sem, br, ay_id, sem_id, br_id, tt in conn.execute(
                f"""SELECT u.roll, ay.name, s.number, b.code, t.academic_year_id,
                           t.semester_id, t.branch_id, t.code AS timetable_code
                    FROM enrollments e
                    JOIN users u ON u.id = e.student_user_id
                    JOIN timetables t ON t.id = e.timetable_id
                    JOIN academic_years ay ON ay.id = t.academic_year_id
                    JOIN semesters s ON s.id = t.semester_id
                    JOIN branches b ON b.id = t.branch_id
                    WHERE e.is_deleted = 0 AND t.is_deleted = 0
                      AND u.roll IN ({','.join('?' * len(chunk))})""", tuple(chunk)):
            term = (ay, sem)
            if term == this:
                if (br, tt) not in tts[roll]:
                    problems.append(
                        f'{roll} is already enrolled in {br} / {tt} for Semester {sem}, '
                        f'{ay}. A student cannot join another timetable in the same term.')
                continue
            label = f'Semester {sem}, {ay}, {br}'
            if term < this:
                if not lifecycle.is_term_archived(conn, ay_id, sem_id, br_id):
                    earlier[label].add(roll)
            else:
                other[label].add(roll)
    for label, who in sorted(earlier.items()):
        msg = (f'{len(who)} student(s) are still active in {label}, which is not archived. '
               'Archive that semester before importing their next one.')
        (problems if enforce_archive_first else warnings).append(msg)
    for label, who in sorted(other.items()):
        warnings.append(f'{len(who)} student(s) already have enrolments in {label}, which '
                        f'is not before Semester {semester_number}, {academic_year}.')
    return problems, warnings


# --------------------------------------------------------------------------- #
# Main import
# --------------------------------------------------------------------------- #
def import_timetable(app, semester_number=3, academic_year=None, progress=print,
                     source=None, raw_data=None, before_commit=None):
    """Import a timetable workbook as ONE transaction: it is committed only when every
    step succeeds, and any failure rolls the whole import back before re-raising."""
    try:
        return _import_timetable(app, semester_number, academic_year, progress,
                                 source, raw_data, before_commit)
    except BaseException:
        try:
            db.get_db().rollback()
        except Exception:
            pass
        raise


def _import_timetable(app, semester_number, academic_year, progress,
                      source, raw_data, before_commit=None):
    """Import a timetable workbook for one semester / academic year.

    ``source`` is a path or file-like object (defaults to the configured
    workbook).  Callers that already parsed the file may pass ``raw_data`` as
    the ``(raw, branch_names)`` pair to avoid reading it twice.
    """
    academic_year = academic_year or os.environ.get('ACADEMIC_YEAR') or '2025-26'
    semester_number, academic_year = validate_semester_year(semester_number, academic_year)
    conn = db.get_db()

    # --- 1. read workbook -------------------------------------------------- #
    extras = {}
    if raw_data is not None:
        raw, branch_names = raw_data[0], raw_data[1]
        extras = raw_data[2] if len(raw_data) > 2 and raw_data[2] else {}
        label = 'uploaded workbook'
    else:
        source = source or app.config['XLSX_PATH']
        if isinstance(source, str) and not os.path.exists(source):
            raise FileNotFoundError(f'Timetable workbook not found: {source}')
        raw, branch_names, _report = read_workbook(source)
        extras = _report.get('extras') or {}
        label = os.path.basename(source) if isinstance(source, str) else 'uploaded workbook'
    progress(f'Read {len(raw)} timetable rows from {label}')

    # --- 1b. lifecycle / identity validation (nothing has been written yet) -- #
    second_teachers = {}
    for ex in extras.values():
        if ex['lab']:
            for code, name in split_second_faculty(ex['second_code'], ex['second_name']):
                second_teachers.setdefault(code, name)
    # Serialize validation and insertion across imports, including first enrolments
    # for which there is no existing row to lock.
    lifecycle.lock_lifecycle(conn)
    from .department_years import routes
    destinations = routes(conn, semester_number)
    for code in branch_names:
        if destinations.get(code, code) != code:
            raise ImportErrorReport(['This department is not assigned to the selected semester.'])
    problems, warnings = validate_import_lifecycle(
        conn, raw, semester_number, academic_year,
        enforce_archive_first=bool(app.config.get('ENFORCE_ARCHIVE_BEFORE_PROMOTION')),
        second_codes=second_teachers)
    for w in warnings:
        progress(f'Warning: {w}')
    if problems:
        conn.rollback()
        raise ImportErrorReport(problems)

    # --- 2. period index per student (position within their own timetable) -- #
    subject_period = {}                       # (dept, roll, cc) -> 1-based period
    seen_order = defaultdict(dict)            # (dept, roll) -> {cc: period}
    for dept, tt, cc, cn, emp, empname, roll in raw:
        bucket = seen_order[(dept, roll)]
        if cc not in bucket:
            bucket[cc] = len(bucket) + 1
    for (dept, roll), bucket in seen_order.items():
        for cc, p in bucket.items():
            subject_period[(dept, roll, cc)] = p

    # --- 3. reference rows ------------------------------------------------- #
    ay_id, sem_id = ensure_reference_data(conn, semester_number, academic_year)
    progress(f'Academic year: {academic_year} (id={ay_id}), semester {semester_number}')

    # 3a. branches
    branch_id = {}
    for dept, name in branch_names.items():
        conn.execute('INSERT OR IGNORE INTO branches(code, name) VALUES(?,?)', (dept, name))
        branch_id[dept] = conn.execute('SELECT id FROM branches WHERE code=?',
                                       (dept,)).fetchone()[0]

    # 3b. legacy assignments (original shape + new columns)
    progress('Importing assignments...')
    conn.executemany(
        """INSERT OR IGNORE INTO assignments(
               roll, dept, course_code, course_name, emp_code, emp_name,
               timetable, period_no, semester, academic_year)
           VALUES(?,?,?,?,?,?,?,?,?,?)""",
        [(roll, dept, cc, cn, emp, empname, tt,
          subject_period.get((dept, roll, cc)), semester_number, academic_year)
         for (dept, tt, cc, cn, emp, empname, roll) in raw])

    # 3c. teacher users
    teacher_hash = generate_password_hash(app.config['DEFAULT_TEACHER_PASSWORD'])
    teacher_users = {}
    for dept, tt, cc, cn, emp, empname, roll in raw:
        teacher_users.setdefault(emp, empname)
    for code, name in second_teachers.items():
        teacher_users.setdefault(code, name)
    # A staff login owns its username and credentials. Class sessions always
    # reference a teacher row, even when staff were registered before teaching.
    existing = {code for (code,) in conn.execute("SELECT emp_code FROM users WHERE role='teacher'")}
    staff = {}
    for uid, code, name, active in conn.execute(
            "SELECT id, emp_code, name, is_active FROM users WHERE role IN ('hod','dean')"):
        if code not in teacher_users or code in existing:
            continue
        if not active or code in staff:
            raise ImportErrorReport([f'Identity conflict - inactive or ambiguous staff code: {code}'])
        staff[code] = (f'teacher:staff:{uid}', name)
    disabled_hash = generate_password_hash(secrets.token_urlsafe(32)) if staff else None
    new_teachers = []
    for emp, name in teacher_users.items():
        if emp in existing:
            continue
        if emp in staff:
            username, official_name = staff[emp]
            new_teachers.append((username, official_name or name, emp, disabled_hash))
        else:
            new_teachers.append((emp, name, emp, teacher_hash))
    if new_teachers:
        conn.executemany(
            """INSERT OR IGNORE INTO users(role, username, name, emp_code, password_hash)
               VALUES('teacher', ?, ?, ?, ?)""", new_teachers)
    teacher_id = {row[0]: row[1] for row in
                  conn.execute("SELECT emp_code, id FROM users WHERE role='teacher'")}
    missing = sorted(set(teacher_users) - teacher_id.keys())
    if missing:
        raise ImportErrorReport(['Identity conflict - cannot create teaching profile for '
                                 + ', '.join(missing[:8])])
    progress(f'Teachers: {len(teacher_id)}')

    # 3d. student users
    student_hash = generate_password_hash(app.config['DEFAULT_STUDENT_PASSWORD'])
    students = sorted({roll for (*_, roll) in raw})
    existing_student_ids = {row[0]: row[1] for row in
                            conn.execute("SELECT roll, id FROM users WHERE role='student'")}
    new_student_accounts = sum(1 for roll in students if roll not in existing_student_ids)
    conn.executemany(
        """INSERT OR IGNORE INTO users(role, username, name, roll, password_hash)
           VALUES('student', ?, ?, ?, ?)""",
        [(roll, roll, roll, student_hash) for roll in students])
    student_id = {row[0]: row[1] for row in
                  conn.execute("SELECT roll, id FROM users WHERE role='student'")}
    progress(f'Students: {len(student_id)}')

    # 3e. timetables
    tt_pairs = sorted({(dept, tt) for dept, tt, *_ in raw})
    timetable_id = {}
    for dept, tt in tt_pairs:
        conn.execute(
            """INSERT OR IGNORE INTO timetables(
                   branch_id, semester_id, academic_year_id, code, name)
               VALUES(?,?,?,?,?)""", (branch_id[dept], sem_id, ay_id, tt, tt))
        timetable_id[(dept, tt)] = conn.execute(
            'SELECT id FROM timetables WHERE branch_id=? AND semester_id=? AND '
            'academic_year_id=? AND code=?', (branch_id[dept], sem_id, ay_id, tt)).fetchone()[0]
    progress(f'Timetables: {len(timetable_id)}')

    # A teacher still marked "on leave" who is named in a NEW semester's file is back.
    # Re-importing a term that already has classes changes nobody's status, and a
    # teacher marked "left" is never reactivated here.
    new_depts = {dept for dept, bid in branch_id.items() if not conn.execute(
        'SELECT 1 FROM class_sessions cs JOIN timetables t ON t.id=cs.timetable_id '
        'WHERE t.academic_year_id=? AND t.semester_id=? AND t.branch_id=? LIMIT 1',
        (ay_id, sem_id, bid)).fetchone()}
    named = {r[4] for r in raw if r[0] in new_depts}
    returning = [(r[0], r[1]) for r in conn.execute(
        "SELECT id, emp_code FROM users WHERE role='teacher' AND status='on_leave'")
        if r[1] in named]
    for uid, _emp in returning:
        conn.execute('UPDATE users SET status=NULL, status_date=?, is_active=1 WHERE id=?',
                     (date.today().isoformat(), uid))
        conn.execute(
            'INSERT INTO user_status_history(user_id, old_status, new_status, effective_date, '
            "reason, changed_by) VALUES(?, 'on_leave', 'active', ?, ?, NULL)",
            (uid, date.today().isoformat(), 'Named in the new semester import'))
    if returning:
        progress(f'Teacher(s) back from leave, marked active: '
                 f'{", ".join(sorted(emp for _, emp in returning)[:20])}')

    # 3f. class sessions (timetable + subject + teacher) with a stable period
    sess_period, sess_names = {}, {}
    for dept, tt, cc, cn, emp, empname, roll in raw:
        k = (dept, tt, cc, emp)
        p = subject_period.get((dept, roll, cc))
        if p is not None and (k not in sess_period or p < sess_period[k]):
            sess_period[k] = p
        sess_names[k] = cn
    conn.executemany(
        """INSERT OR IGNORE INTO class_sessions(
               timetable_id, subject_code, subject_name, teacher_user_id, period_no)
           VALUES(?,?,?,?,?)""",
        [(timetable_id[(dept, tt)], cc, sess_names[(dept, tt, cc, emp)],
          teacher_id[emp], period)
         for (dept, tt, cc, emp), period in sess_period.items()])
    # Rows for a class whose teacher was replaced go to the replacement (or nowhere
    # when no teacher is assigned), and removed students get nothing new.
    inactive_students = {r[0] for r in conn.execute(
        "SELECT roll FROM users WHERE role='student' AND is_active=0")}
    inactive_teachers = {r[0] for r in conn.execute(
        "SELECT emp_code FROM users WHERE role='teacher' AND is_active=0")}
    replaced = {r[0]: r[1] for r in conn.execute(
        'SELECT old_session_id, new_session_id FROM class_replacements WHERE ended_at IS NULL')}
    skipped_rolls = sorted(inactive_students & {r[6] for r in raw})
    skipped_teachers = sorted(inactive_teachers & set(teacher_users))
    if skipped_rolls:
        progress(f'Warning: {len(skipped_rolls)} removed/TC student(s) in this file were '
                 f'skipped: {", ".join(skipped_rolls[:20])}')
    if skipped_teachers:
        progress(f'Warning: teacher(s) on leave or left are still in this file and stay '
                 f'inactive: {", ".join(skipped_teachers[:20])}')

    def current_session(sid):
        seen = set()
        while sid in replaced and sid not in seen:
            seen.add(sid)
            sid = replaced[sid]
        return sid

    # Only this import's own timetables: timetable codes (e.g. "T1-General") are reused
    # across semesters and years, so an unscoped lookup would attach students to a
    # session of a different (possibly archived) term.
    this_tts = sorted(set(timetable_id.values()))
    session_id = {}
    for row in conn.execute(
            f"""SELECT cs.id, t.branch_id, t.code AS tt, cs.subject_code, u.emp_code
               FROM class_sessions cs
               JOIN timetables t ON t.id = cs.timetable_id
               LEFT JOIN users u ON u.id = cs.teacher_user_id
               WHERE cs.timetable_id IN ({','.join('?' * len(this_tts))})""", tuple(this_tts)):
        dept = next((d for d, n in branch_id.items() if n == row['branch_id']), None)
        session_id[(dept, row['tt'], row['subject_code'], row['emp_code'])] = row['id']
    vacant = {k for k, sid in session_id.items() if current_session(sid) is None}
    session_id = {k: current_session(sid) for k, sid in session_id.items() if k not in vacant}
    n_moved = sum(1 for (dept, tt, cc, emp) in sess_period
                  if (dept, tt, cc, emp) in vacant)
    if n_moved:
        progress(f'Warning: {n_moved} class(es) have no teacher assigned; '
                 f'their students were not added.')
    progress(f'Class sessions: {len(session_id)}')

    # Only I and L carry new category behavior. Blank, T, O and Z reset to
    # the legacy/default path so re-importing a changed workbook cannot leave
    # a stale I/L setting behind.
    for key, extra in extras.items():
        course_type = extra.get('course_type')
        sid = session_id.get(key)
        if sid:
            conn.execute('UPDATE class_sessions SET course_type=? WHERE id=?',
                         (course_type if course_type in ('I', 'L') else None, sid))

    # 3g. enrollments (each student belongs to exactly one timetable)
    student_tt = {}
    for dept, tt, cc, cn, emp, empname, roll in raw:
        student_tt[roll] = (dept, tt)
    existing_enrollments = {
        (row[0], row[1]) for row in conn.execute(
            f"SELECT student_user_id, timetable_id FROM enrollments "
            f"WHERE timetable_id IN ({','.join('?' * len(this_tts))})", tuple(this_tts))
    } if this_tts else set()
    enrollment_pairs = [
        (student_id[roll], timetable_id[key])
        for roll, key in student_tt.items() if roll not in inactive_students
    ]
    new_enrollment_pairs = [pair for pair in enrollment_pairs if pair not in existing_enrollments]
    conn.executemany(
        """INSERT OR IGNORE INTO enrollments(
               student_user_id, timetable_id, semester_id, academic_year_id)
           VALUES(?,?,?,?)""",
        [(student_id, timetable_id, sem_id, ay_id)
         for student_id, timetable_id in new_enrollment_pairs])
    progress(f'New student accounts: {new_student_accounts}; '
             f'new timetable enrollments: {len(new_enrollment_pairs)}')

    # 3h. eligible student population per teaching session.
    # A student is eligible for a session only when the timetable assigns that
    # exact (timetable, subject, teacher) triple to them.
    eligibility_pairs = {
        (session_id[(dept, tt, cc, emp)], student_id[roll])
        for (dept, tt, cc, _cn, emp, _empname, roll) in raw
        if (dept, tt, cc, emp) in session_id and roll not in inactive_students
    }
    existing_eligibility = {
        (row[0], row[1]) for row in conn.execute(
            f"""SELECT ss.session_id, ss.student_user_id FROM session_students ss
                 JOIN class_sessions cs ON cs.id=ss.session_id
                 WHERE cs.timetable_id IN ({','.join('?' * len(this_tts))})""",
            tuple(this_tts))
    } if this_tts else set()
    new_eligibility_pairs = sorted(eligibility_pairs - existing_eligibility)
    conn.executemany(
        'INSERT OR IGNORE INTO session_students(session_id, student_user_id) VALUES(?,?)',
        new_eligibility_pairs)
    progress(f'New session eligibility rows: {len(new_eligibility_pairs)}')

    # 3i. lab availability, room and Second Faculty straight from the workbook.
    # Existing values (set earlier) are never overwritten.
    n_lab = n_second = 0
    if extras:
        sess_info = {row['id']: row for row in conn.execute(
            """SELECT cs.id, cs.timetable_id, cs.subject_code, cs.subject_name,
                      cs.period_no, cs.teacher_user_id, t.branch_id
               FROM class_sessions cs JOIN timetables t ON t.id = cs.timetable_id""")}
        for (dept, tt, cc, emp), ex in extras.items():
            sid = session_id.get((dept, tt, cc, emp))
            info = sess_info.get(sid)
            if info is None or info['teacher_user_id'] is None or emp in inactive_teachers:
                continue
            if ex['lab'] is not None or ex['room']:
                status = None if ex['lab'] is None else ('available' if ex['lab'] else 'none')
                conn.execute(
                    """INSERT OR IGNORE INTO teacher_subject_settings(
                           session_id, teacher_user_id, room, lab_available, lab_status)
                       VALUES(?,?,?,?,?)""",
                    (sid, info['teacher_user_id'], ex['room'] or None,
                     1 if ex['lab'] else 0, status))
                if status:
                    conn.execute(
                        """UPDATE teacher_subject_settings SET lab_status=?, lab_available=?
                           WHERE session_id=? AND lab_status IS NULL""",
                        (status, 1 if ex['lab'] else 0, sid))
                if ex['room']:
                    conn.execute(
                        """UPDATE teacher_subject_settings SET room=?
                           WHERE session_id=? AND (room IS NULL OR room='')""",
                        (ex['room'], sid))
                n_lab += 1
            if ex['lab']:
                for second, _name in split_second_faculty(ex['second_code'],
                                                          ex['second_name']):
                    if (second == emp or second not in teacher_id
                            or second in inactive_teachers):
                        continue
                    conn.execute(
                        """INSERT OR IGNORE INTO second_faculty_assignments(
                               academic_year_id, semester_id, branch_id, timetable_id,
                               session_id, subject_code, subject_name, main_emp_code,
                               main_teacher_user_id, second_emp_code, second_teacher_user_id,
                               period_no, room, status, source)
                           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,'confirmed','import')""",
                        (ay_id, sem_id, info['branch_id'], info['timetable_id'], sid,
                         cc, info['subject_name'], emp, info['teacher_user_id'], second,
                         teacher_id[second], info['period_no'], ex['room'] or None))
                    n_second += 1
        progress(f'Lab/room settings: {n_lab}; Second Faculty assignments: {n_second}')

    if before_commit:
        before_commit(conn, timetable_id, ay_id, sem_id, branch_id, new_eligibility_pairs)
    conn.commit()
    return {
        'rows': len(raw), 'branches': len(branch_id), 'timetables': len(timetable_id),
        'sessions': len(session_id), 'teachers': len(teacher_users),
        'students': len(students), 'enrollments': len(student_tt),
        'new_student_accounts': new_student_accounts,
        'new_enrollments': len(new_enrollment_pairs),
        'new_session_eligibility': len(new_eligibility_pairs),
        'lab_settings': n_lab, 'second_faculty': n_second,
    }


def bootstrap_if_empty(app):
    """Create the admin account (if missing) and import the workbook on a fresh DB.

    Admin is only created when ADMIN_EMAIL and ADMIN_PASSWORD are set and no
    admin row exists yet. Existing admin passwords are never changed here —
    use ``scripts/sync_admin_credentials.py`` to reset them deliberately.
    """
    conn = db.get_db()
    # Fast path for every cold start after the first: one round trip tells us
    # an admin exists and data is already imported, so there is nothing to do.
    try:
        probe = conn.execute(
            "SELECT (SELECT 1 FROM users WHERE role='admin' LIMIT 1), "
            "(SELECT 1 FROM assignments LIMIT 1)").fetchone()
        if probe is not None and probe[0] and probe[1]:
            return
    except Exception:
        conn.rollback()
    admin_id = ensure_admin(conn, app.config.get('ADMIN_EMAIL'),
                            app.config.get('ADMIN_PASSWORD'))
    conn.commit()
    if admin_id is None:
        # No credentials and no admin: surface a clear operational message.
        # Do not crash the process — login will simply fail until credentials
        # are configured and the sync script (or a restart with env set) runs.
        app.logger.error(
            'No admin account exists and ADMIN_EMAIL/ADMIN_PASSWORD are not set. '
            'Set both environment variables and run: python scripts/sync_admin_credentials.py')
    count_row = conn.execute('SELECT COUNT(*) FROM assignments').fetchone()
    count = 0
    if count_row is not None:
        try:
            count = int(count_row[0])
        except Exception:
            count = int(list(count_row)[0])
    if count == 0 and os.path.exists(app.config['XLSX_PATH']):
        try:
            import_timetable(app)
        except Exception as exc:  # pragma: no cover - surface but don't crash boot
            app.logger.exception('Timetable import failed: %s', exc)
