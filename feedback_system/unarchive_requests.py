"""HOD -> Administrator requests to unarchive a semester, and the e-mails around them.

A HOD may archive a semester of their own department but cannot restore it: only the
Administrator can (``semester_lifecycle.restore_term``).  So the HOD files a request here
(reason optional), the Administrator is notified in the portal, and the decision is e-mailed
back.  **Approving a request restores the semester itself**, in the same transaction that
marks the request approved, so the two can never disagree.

Rules this module keeps
-----------------------
* Restoring always goes through ``lifecycle.restore_term`` (same locking, same audit entry,
  same "term is not archived" check); nothing here writes ``semester_lifecycle`` directly.
* One pending request per semester (checked under the lifecycle lock; a partial unique
  index is the backstop).  A rejected request may be sent again.
* E-mail is sent only **after** the database change has been committed, never raises, and a
  failed delivery never undoes the change: callers receive the names that were not reached.
* The request table keeps no foreign key to ``users`` (see migration 47), so removing a HOD
  or admin account is unaffected; names are stored with each row.

All functions take the request's ``conn`` and use only the ``?`` placeholder dialect shared
by SQLite and the PostgreSQL adapter.
"""
import logging

from . import db, mailer
from . import semester_lifecycle as lifecycle
from .security import insert_audit

log = logging.getLogger(__name__)

PENDING, APPROVED, REJECTED = 'pending', 'approved', 'rejected'
MAX_TEXT = 500

_SELECT = """
    SELECT r.id, r.academic_year_id, r.semester_id, r.branch_id, r.requested_by,
           r.requested_by_name, r.reason, r.status, r.requested_at, r.decided_by,
           r.decided_by_name, r.decided_at, r.decision_note,
           b.code AS branch_code, b.name AS branch_name,
           s.number AS semester, ay.name AS academic_year
      FROM semester_unarchive_requests r
      JOIN branches b ON b.id = r.branch_id
      JOIN semesters s ON s.id = r.semester_id
      JOIN academic_years ay ON ay.id = r.academic_year_id
"""


def _clean(text):
    return (text or '').strip()[:MAX_TEXT]


def _key(row):
    return (row['academic_year_id'], row['semester_id'], row['branch_id'])


def _actor_name(actor):
    return ((actor['name'] or actor['username']) if actor else None) or None


# --------------------------------------------------------------------------- #
# Reading
# --------------------------------------------------------------------------- #
def pending_count(conn):
    """Number of requests waiting for the Administrator (drives the admin notification)."""
    return conn.execute(
        "SELECT COUNT(*) FROM semester_unarchive_requests WHERE status='pending'"
    ).fetchone()[0]


def list_pending(conn):
    """Requests waiting for a decision, oldest first."""
    return conn.execute(
        _SELECT + " WHERE r.status='pending' ORDER BY r.requested_at, r.id").fetchall()


def list_decided(conn, limit=50):
    """The most recently decided requests, newest first."""
    return conn.execute(
        _SELECT + " WHERE r.status<>'pending' "
        "ORDER BY r.decided_at DESC, r.id DESC LIMIT ?", (int(limit),)).fetchall()


def latest_by_term(conn, branch_ids):
    """``{(year_id, semester_id, branch_id): newest request}`` for these departments.

    Lets the HOD page show "waiting" / "rejected: note" next to each archived semester
    with one query.
    """
    ids = [int(b) for b in dict.fromkeys(branch_ids or [])]
    if not ids:
        return {}
    rows = conn.execute(
        _SELECT + f" WHERE r.branch_id IN ({','.join('?' * len(ids))}) ORDER BY r.id",
        tuple(ids)).fetchall()
    return {_key(r): r for r in rows}      # ascending id, so the newest request wins


def hods_for_branch(conn, branch_id):
    """Active HOD accounts responsible for a department: ``[{'id','name','email'}]``.

    Same department link the Dean's publication mail uses (claimed allocations or the
    department scope), so the people mailed here are the people who see the department.
    """
    rows = conn.execute(
        """SELECT u.id, u.name, u.email FROM users u
            WHERE u.role='hod' AND u.is_active=1 AND u.id IN (
                  SELECT hod_user_id FROM hod_allocations WHERE branch_id=?
                  UNION SELECT user_id FROM user_department_scopes WHERE branch_id=?)
            ORDER BY u.name, u.id""", (branch_id, branch_id)).fetchall()
    return [{'id': r['id'], 'name': r['name'] or 'HOD', 'email': r['email']}
            for r in rows]


# --------------------------------------------------------------------------- #
# HOD: file a request
# --------------------------------------------------------------------------- #
def create_requests(conn, term_tokens, actor, reason=''):
    """Record that ``actor`` (a HOD) asks to unarchive the selected semesters.

    The caller has already checked that every semester belongs to the HOD's department.
    All requests commit together.  A semester that is not archived, or already has a
    pending request, is left out and explained instead of blocking the others.
    Returns ``(created, skipped)``: ``[{'id', 'label', 'key'}]`` and a list of messages.
    """
    keys = list(dict.fromkeys(lifecycle.parse_term(t) for t in term_tokens))
    reason = _clean(reason)
    created, skipped = [], []
    try:
        lifecycle.lock_lifecycle(conn)
        for key in keys:
            label = lifecycle.term_label(conn, *key)
            if not lifecycle.is_term_archived(conn, *key):
                skipped.append(f'{label} is not archived, so there is nothing to unarchive.')
                continue
            if conn.execute(
                    "SELECT 1 FROM semester_unarchive_requests WHERE status='pending' AND "
                    "academic_year_id=? AND semester_id=? AND branch_id=?", key).fetchone():
                skipped.append(f'An unarchive request for {label} is already waiting for '
                               'the Administrator.')
                continue
            request_id = db.insert_id(
                """INSERT INTO semester_unarchive_requests(
                       academic_year_id, semester_id, branch_id, requested_by,
                       requested_by_name, reason) VALUES(?,?,?,?,?,?)""",
                (*key, actor['id'], _actor_name(actor), reason or None))
            insert_audit(conn, 'semester.unarchive_requested', 'semester_unarchive_requests',
                         request_id, f'{label}: unarchive requested'
                         + (f'. Reason: {reason}' if reason else ''), actor=actor)
            created.append({'id': request_id, 'label': label, 'key': key})
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return created, skipped


# --------------------------------------------------------------------------- #
# Administrator: decide
# --------------------------------------------------------------------------- #
def decide(conn, request_id, actor, approve, note=''):
    """Approve (restoring the semester) or reject one pending request.

    Approval and the restore commit together, or neither does.  If the semester was
    already restored some other way, approving simply closes the request.
    Returns ``{'request': row-as-dict, 'label', 'approved', 'restored', 'note'}``.
    Raises :class:`~semester_lifecycle.LifecycleError` when the request is missing or
    was already decided.
    """
    note = _clean(note)
    try:
        lifecycle.lock_lifecycle(conn)
        row = conn.execute(_SELECT + ' WHERE r.id=?', (request_id,)).fetchone()
        if row is None:
            raise lifecycle.LifecycleError('That request was not found.')
        req = dict(row)
        if req['status'] != PENDING:
            raise lifecycle.LifecycleError('That request has already been decided.')
        key = _key(req)
        label = lifecycle.term_label(conn, *key)
        cur = conn.execute(
            """UPDATE semester_unarchive_requests
                  SET status=?, decided_by=?, decided_by_name=?, decided_at=?,
                      decision_note=?
                WHERE id=? AND status='pending'""",
            (APPROVED if approve else REJECTED, actor['id'], _actor_name(actor),
             lifecycle._now(), note or None, request_id))
        if cur.rowcount != 1:               # decided by someone else a moment ago
            raise lifecycle.LifecycleError('That request has already been decided.')
        restored = False
        insert_audit(conn, 'semester.unarchive_approved' if approve
                     else 'semester.unarchive_rejected',
                     'semester_unarchive_requests', request_id,
                     f'{label}: request by {req["requested_by_name"] or "a HOD"} '
                     f'{"approved" if approve else "rejected"}'
                     + (f'. Note: {note}' if note else ''), actor=actor)
        if approve and lifecycle.is_term_archived(conn, *key):
            why = (f'Approved unarchive request #{request_id} from '
                   f'{req["requested_by_name"] or "the HOD"}')
            if req['reason']:
                why += f': {req["reason"]}'
            # Commits this transaction (the decision, its audit entry and the restore).
            lifecycle.restore_term(conn, lifecycle.term_token(*key), actor, why)
            restored = True
        else:
            conn.commit()
    except Exception:
        conn.rollback()
        raise
    return {'request': req, 'label': label, 'approved': bool(approve),
            'restored': restored, 'note': note}


def close_pending_for_term(conn, key, actor, note=''):
    """Mark pending requests for ``key`` approved because the semester was restored
    directly by the Administrator.  Returns how many were closed."""
    note = _clean(note) or 'Semester was unarchived directly by the Administrator.'
    try:
        cur = conn.execute(
            """UPDATE semester_unarchive_requests
                  SET status='approved', decided_by=?, decided_by_name=?, decided_at=?,
                      decision_note=?
                WHERE status='pending' AND academic_year_id=? AND semester_id=?
                  AND branch_id=?""",
            (actor['id'] if actor else None, _actor_name(actor), lifecycle._now(),
             note, *key))
        conn.commit()
        return cur.rowcount
    except Exception:
        conn.rollback()
        log.exception('Could not close pending unarchive requests for %s', key)
        return 0


# --------------------------------------------------------------------------- #
# E-mail (always after the change is committed; never raises)
# --------------------------------------------------------------------------- #
def _deliver(recipient, build):
    """Send one message built by ``build() -> (subject, text, html)``. True on success."""
    address = (recipient['email'] or '').strip()
    if not mailer.is_valid_email(address):
        return False
    try:
        subject, text, html = build()
        return bool(mailer.send_email(address, subject, text, html))
    except Exception:
        log.exception('Could not send a semester notice to user %s', recipient['id'])
        return False


def notify_request(conn, labels, actor, reason='', hod_link=None, admin_link=None):
    """E-mail the HOD a "request sent" confirmation and every active Administrator a
    "request received" notice, each listing all the selected semesters.

    Returns the names of the people who could not be reached.
    """
    reason = _clean(reason)
    hod_name = _actor_name(actor) or 'HOD'
    hod = conn.execute('SELECT id, name, email FROM users WHERE id=?',
                       (actor['id'],)).fetchone()
    failed = []
    if hod is None or not _deliver(hod, lambda: mailer.unarchive_request_sent_email(
            hod_name, labels, reason, hod_link)):
        failed.append(hod_name)
    admins = conn.execute("SELECT id, name, email, username FROM users "
                          "WHERE role='admin' AND is_active=1 ORDER BY id").fetchall()
    reached = False
    for admin in admins:
        # The bootstrap admin keeps its address in ``username`` as well as ``email``.
        recipient = {'id': admin['id'], 'email': admin['email'] or admin['username']}
        name = admin['name'] or 'Administrator'
        if _deliver(recipient, lambda: mailer.unarchive_request_received_email(
                name, hod_name, labels, reason, admin_link)):
            reached = True
    if not reached:
        failed.append('the Administrator')
    return failed


def notify_status(conn, keys, action, actor, link=None, reason=None, exclude_ids=()):
    """E-mail every HOD of the affected departments that semester(s) were archived or
    restored (``action`` = ``'archived'`` / ``'restored'``).

    One message per HOD, listing that HOD's semesters.  ``exclude_ids`` skips HODs who
    are told some other way (the requester of an approved request).  Returns the names
    of HODs who could not be reached, so the caller can tell the person who acted.
    """
    per_hod = {}
    for key in dict.fromkeys(keys):
        label = lifecycle.term_label(conn, *key)
        for hod in hods_for_branch(conn, key[2]):
            if hod['id'] in exclude_ids:
                continue
            entry = per_hod.setdefault(hod['id'], (hod, []))
            entry[1].append(label)
    actor_name = _actor_name(actor)
    actor_role = actor['role'] if actor else 'admin'
    failed = []
    for hod, labels in per_hod.values():
        if not _deliver(hod, lambda: mailer.semester_status_email(
                hod['name'], labels, action, actor_name, actor_role, link, reason)):
            failed.append(hod['name'])
    return failed


def notify_decision(conn, result, actor, link=None):
    """Tell the HOD who asked how the request went; on approval also tell the department's
    other HODs the semester is active again.  Returns names that could not be reached."""
    req, label = result['request'], result['label']
    requester = conn.execute(
        "SELECT id, name, email FROM users WHERE id=? AND role='hod' AND is_active=1",
        (req['requested_by'],)).fetchone() if req['requested_by'] else None
    recipients = ([{'id': requester['id'], 'name': requester['name'] or 'HOD',
                    'email': requester['email']}] if requester
                  else hods_for_branch(conn, req['branch_id']))   # requester is gone
    failed = [h['name'] for h in recipients if not _deliver(
        h, lambda h=h: mailer.unarchive_decision_email(
            h['name'], label, result['approved'], _actor_name(actor), result['note'],
            link))]
    if result['restored']:
        failed += notify_status(conn, [_key(req)], 'restored', actor, link,
                                reason=result['note'] or None,
                                exclude_ids={h['id'] for h in recipients})
    return failed
