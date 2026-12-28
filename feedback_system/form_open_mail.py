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
                   t.branch_id AS branch_id,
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
              AND (f.deadline_at IS NULL OR f.deadline_at='' OR f.deadline_at>?)
              AND u.role='student' AND u.is_active=1
              AND (NOT EXISTS (SELECT 1 FROM form_eligible_students e WHERE e.form_id=f.id)
                   OR EXISTS (SELECT 1 FROM form_eligible_students e WHERE e.form_id=f.id
                              AND e.student_user_id=ss.student_user_id))
              AND NOT EXISTS (SELECT 1 FROM submissions s WHERE s.form_id=f.id
                              AND s.student_user_id=u.id)""", (*part, services._utc_now_iso()))
    people = {}
    allowed = mailer.mail_branch_ids()
    for r in rows:
        if allowed is not None and r['branch_id'] not in allowed:
            continue
        if only_pairs is not None and (r['form_id'], r['student_id']) not in only_pairs:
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


def _deliver_once(person, send, to, link, lease=None):
    """Reserve phases atomically before SMTP, even across different workers."""
    message = mailer.forms_opened_email(
        person['roll'], person['semester'], services.format_deadline_date(person['deadline']), link)
    conn = db.get_db()
    claimed = []
    try:
        # A bulk publish can include both phases. Keep one message for that action.
        for key, fid in sorted(person['claims'].items()):
            args = (*key, fid, lease)
            cur = conn.execute("""
                INSERT INTO form_open_mail_claims
                    (student_id, year_id, semester_number, phase, form_id, pending_lease)
                VALUES(?,?,?,?,?,?) ON CONFLICT DO NOTHING""", args)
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
        if accepted and lease:
            db.execute('UPDATE form_open_mail_claims SET pending_lease=NULL WHERE pending_lease=?',
                       (lease,))
        elif not accepted and lease:
            db.execute('DELETE FROM form_open_mail_claims WHERE pending_lease=?', (lease,))
        elif not accepted:
            db.executemany("""DELETE FROM form_open_mail_claims
                WHERE student_id=? AND year_id=? AND semester_number=? AND phase=? AND form_id=?""",
                           [args[:5] for args in claimed])


def _send(form_ids, only_pairs=None, lease=None):
    if not mailer.student_mails_enabled():
        return {'status': 'disabled', 'recipients': 0, 'sent': 0, 'failed': 0,
                'no_email': 0, 'left': 0}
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
            accepted = _deliver_once(person, send, to, link, lease)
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


def notify_opened(form_ids, *, only_pairs=None, lease=None):
    """E-mail the eligible students of the forms that were just opened.

    Returns a summary of counts only (``{}`` when no form was opened).  Never raises: the
    forms are already published, and a mail problem must not turn that into an error.
    """
    form_ids = [i for i in (form_ids or []) if i]
    if not form_ids or not mailer.student_mails_enabled():
        return {}
    try:
        if lease:
            return _send(form_ids, lease=lease)
        return _send(form_ids) if only_pairs is None else _send(form_ids, only_pairs)
    except Exception as exc:      # noqa: BLE001 - publishing already succeeded
        # Log the type only: error text from the mail server can contain addresses.
        log.warning('Opened-forms e-mail failed type=%s', type(exc).__name__)
        return {'status': 'error', 'recipients': 0, 'sent': 0, 'failed': 0, 'no_email': 0,
                'left': 0}


def enqueue(conn, form_id, publisher_id, batch_key):
    """Commit with the form. A delayed start also recovers interrupted batches."""
    if not mailer.student_mails_enabled():
        return
    conn.execute("""INSERT INTO form_open_jobs(form_id,publisher_id,batch_key,ready_at)
                    VALUES(?,?,?,?)""", (form_id, publisher_id, batch_key, int(time.time()) + 180))


def release_batch(batch_key):
    """Let workers start once the last category has finished publishing."""
    if not mailer.student_mails_enabled():
        return False
    try:
        return db.execute("UPDATE form_open_jobs SET ready_at=? WHERE batch_key=? AND lease IS NULL",
                          (int(time.time()), batch_key)).rowcount > 0
    except Exception:
        db.get_db().rollback()
        log.exception('Mail release delayed. Jobs will become ready automatically.')
        return True


def process_queue(publisher_id=None):
    """Claim a single batch. A failed or interrupted worker leaves a retryable job."""
    if not mailer.student_mails_enabled():
        return {'status': 'disabled'}
    from uuid import uuid4

    now = int(time.time())
    owner = '' if publisher_id is None else ' AND publisher_id=?'
    args = () if publisher_id is None else (publisher_id,)
    lease = uuid4().hex
    conn = db.get_db()
    try:
        jobs = conn.execute(f"""UPDATE form_open_jobs SET lease=?, ready_at=?
            WHERE ready_at<=? {owner} AND batch_key=(
                SELECT batch_key FROM form_open_jobs WHERE ready_at<=? {owner}
                ORDER BY ready_at, batch_key LIMIT 1)
            RETURNING form_id, failures""",
            (lease, now + 180, now, *args, now, *args)).fetchall()
        if jobs:
            # An interrupted worker may have reserved a recipient before SMTP.
            # Completed claims have no lease and survive recovery.
            conn.execute("""DELETE FROM form_open_mail_claims WHERE pending_lease IS NOT NULL
                          AND form_id IN (SELECT form_id FROM form_open_jobs WHERE lease=?)""",
                         (lease,))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    if jobs:
        result = notify_opened([job['form_id'] for job in jobs], lease=lease)
        # A student with no e-mail address is not a mail failure, so it must not slow the queue.
        failed = result['status'] != 'ok' or result['failed']
        if failed or result['left']:
            failures = 0 if result['sent'] or not result['failed'] else jobs[0]['failures'] + 1
            delay = 0 if not failures else min(3600, 5 * 2 ** min(7, failures - 1))
            db.execute("""UPDATE form_open_jobs SET lease=NULL,ready_at=?,failures=?
                          WHERE lease=?""", (int(time.time()) + delay, failures, lease))
        else:
            db.execute('DELETE FROM form_open_jobs WHERE lease=?', (lease,))
    next_job = db.query('SELECT MIN(ready_at) AS due FROM form_open_jobs WHERE 1=1' + owner,
                        args, one=True)['due']
    return {'processed': len(jobs), 'retry_in': None if next_job is None
            else max(1, next_job - int(time.time()))}
