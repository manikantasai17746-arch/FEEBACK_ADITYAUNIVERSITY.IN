"""E-mail students when their Head of Department opens feedback forms.

One opening email per student, academic year, semester and phase across publish actions
(a semester has a form per subject and category, so a mail per form would flood the inbox).
The message greets the student by ROLL NUMBER, never by name (see
``mailer.forms_opened_email``).

Who gets a mail is decided exactly like the in-app "new form" notice
(``services.notify_form_published``): active students of the form's sessions, limited to the
frozen eligible list when the form has one, and never a student who already submitted it.

Safety rules:

* Publishing never fails because of e-mail.  :func:`notify_opened` is called AFTER the forms
  are committed and never raises.
* The caller (and the audit log) only ever sees counts, never who the students are.
* Sending stops after ``_MAIL_SECONDS`` so a large department cannot run a serverless request
  out of time.  Students left over are counted in ``left``; the HOD's existing "Email pending
  students" reminder reaches them.
"""
import logging
import os
import time

from flask import current_app, url_for

from . import db, mailer, services
from .security import audit, student_college_email

log = logging.getLogger(__name__)

_MAIL_SECONDS = 25            # the reminder button allows 40 s; publishing needs headroom
_MAX_FAILURES_IN_A_ROW = 5    # a broken mail account should not be hammered student by student
_CHUNK = 500                  # keeps the IN (...) list under every database's parameter limit


def _recipients(form_ids, only_pairs=None):
    """One entry per (student, semester): roll, stored e-mail, semester label, earliest deadline."""
    ids = sorted({int(i) for i in form_ids})
    rows = []
    for start in range(0, len(ids), _CHUNK):
        part = ids[start:start + _CHUNK]
        ph = ','.join('?' * len(part))
        rows += db.query(f"""
            SELECT DISTINCT u.id AS student_id, u.roll, u.email, f.id AS form_id, f.deadline_at,
                   COALESCE(sm.number, f.snapshot_semester, 0) AS semester_number,
                   COALESCE(f.academic_year_id, t.academic_year_id, 0) AS year_id,
                   COALESCE(NULLIF(f.phase, ''), 'custom') AS mail_phase
            FROM feedback_forms f
            JOIN form_sessions fs ON fs.form_id=f.id
            JOIN session_students ss ON ss.session_id=fs.session_id
            JOIN users u ON u.id=ss.student_user_id
            JOIN class_sessions cs ON cs.id=fs.session_id
            JOIN timetables t ON t.id=cs.timetable_id
            LEFT JOIN semesters sm ON sm.id=COALESCE(f.semester_id, t.semester_id)
            LEFT JOIN form_open_mail_claims m ON m.student_id=u.id
              AND m.year_id=COALESCE(f.academic_year_id, t.academic_year_id, 0)
              AND m.semester_number=COALESCE(sm.number, f.snapshot_semester, 0)
              AND m.phase=COALESCE(NULLIF(f.phase, ''), 'custom')
            WHERE m.student_id IS NULL AND f.id IN ({ph}) AND f.is_deleted=0 AND f.status='open'
              AND u.role='student' AND u.is_active=1
              AND (NOT EXISTS (SELECT 1 FROM form_eligible_students e WHERE e.form_id=f.id)
                   OR EXISTS (SELECT 1 FROM form_eligible_students e WHERE e.form_id=f.id
                              AND e.student_user_id=ss.student_user_id))
              AND NOT EXISTS (SELECT 1 FROM submissions s WHERE s.form_id=f.id
                              AND s.student_user_id=u.id)""", tuple(part))
    people = {}
    for r in rows:
        if only_pairs is not None and ((r['form_id'], r['student_id']) not in only_pairs
                                       or services.deadline_passed(r)):
            continue
        key = (r['student_id'], r['year_id'], r['semester_number'])
        person = people.setdefault(key, {
            'student_id': r['student_id'], 'roll': r['roll'], 'email': r['email'],
            'semester': (f"Semester {r['semester_number']}"
                         if r['semester_number'] else ''),
            'deadline': None, 'claims': {}})
        person['claims'].setdefault((*key, r['mail_phase']), r['form_id'])
        deadline = r['deadline_at']
        # Several forms can differ in deadline: promise the earliest one, never a later date.
        if deadline and (person['deadline'] is None or deadline < person['deadline']):
            person['deadline'] = deadline
    return sorted(people.values(), key=lambda p: (p['student_id'], p['semester']))


def _deliver_once(person, send, to, link):
    """Reserve phases atomically before SMTP, even across different workers."""
    message = mailer.forms_opened_email(
        person['roll'], person['semester'], services.format_deadline_date(person['deadline']), link)
    conn = db.get_db()
    claimed = []
    try:
        # A bulk publish can include both phases. Keep one message for that action.
        for key, fid in sorted(person['claims'].items()):
            args = (*key, fid)
            cur = conn.execute("""
                INSERT INTO form_open_mail_claims
                    (student_id, year_id, semester_number, phase, form_id)
                VALUES(?,?,?,?,?) ON CONFLICT DO NOTHING""", args)
            if cur.rowcount == 1:
                claimed.append(args)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    if not claimed:
        return None
    accepted = False
    try:
        accepted = bool(send(to, *message))
        return accepted
    finally:
        if not accepted:
            db.executemany("""DELETE FROM form_open_mail_claims
                WHERE student_id=? AND year_id=? AND semester_number=? AND phase=? AND form_id=?""",
                           claimed)


def _send(form_ids, only_pairs=None):
    if not current_app.testing and os.environ.get('VERCEL') and not mailer.is_configured():
        return {'status': 'not_configured', 'recipients': 0, 'sent': 0, 'failed': 0,
                'no_email': 0, 'left': 0}
    people = _recipients(form_ids) if only_pairs is None else _recipients(form_ids, only_pairs)
    link = url_for('auth.landing', _external=True)
    sent = failed = no_email = done = streak = duplicates = 0
    started = time.monotonic()
    with mailer.import_sender() as send:
        for person in people:
            if time.monotonic() - started > _MAIL_SECONDS or streak >= _MAX_FAILURES_IN_A_ROW:
                break
            done += 1
            # A student's college address is their roll number; the stored address is only
            # used when there is no roll number (same rule as the pending-feedback reminder).
            to = (mailer.clean_email(student_college_email(person['roll']))
                  or mailer.clean_email(person['email']))
            if not to:
                no_email += 1
                continue
            accepted = _deliver_once(person, send, to, link)
            if accepted is None:
                duplicates += 1
            elif accepted:
                sent += 1
                streak = 0
            else:
                failed += 1
                streak += 1
    left = len(people) - done
    recipients = len(people) - duplicates
    audit('hod.forms.open_mail', 'feedback_forms', None,
          f'Opened-forms e-mail: students {recipients}, sent {sent}, failed {failed}, '
          f'no email {no_email}, left {left}')
    return {'status': 'ok', 'recipients': recipients, 'sent': sent, 'failed': failed,
            'no_email': no_email, 'left': left}


def notify_opened(form_ids, *, only_pairs=None):
    """E-mail the eligible students of the forms that were just opened.

    Returns a summary of counts only (``{}`` when no form was opened).  Never raises: the
    forms are already published, and a mail problem must not turn that into an error.
    """
    form_ids = [i for i in (form_ids or []) if i]
    if not form_ids:
        return {}
    try:
        return _send(form_ids) if only_pairs is None else _send(form_ids, only_pairs)
    except Exception as exc:      # noqa: BLE001 - publishing already succeeded
        # Log the type only: error text from the mail server can contain addresses.
        log.warning('Opened-forms e-mail failed type=%s', type(exc).__name__)
        return {'status': 'error', 'recipients': 0, 'sent': 0, 'failed': 0, 'no_email': 0,
                'left': 0}
