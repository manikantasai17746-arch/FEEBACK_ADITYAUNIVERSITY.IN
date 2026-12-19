"""HOD requests for individual published forms, reviewed in the Dean's scope."""
from flask import abort, current_app, flash, redirect, render_template, request, url_for

from . import db, dean, hod, mailer, services, semester_lifecycle as lifecycle
from .security import current_user, insert_audit, role_required, scoped_branches, timetable_scope_sql

LABELS = {'deadline': 'Change deadline', 'close': 'Close form', 'reopen': 'Reopen form'}


def _notify_admin(tid, form, user, action, deadline, reason):
    """Notify the configured admin inboxes after the ticket is durable."""
    from .admin import _delete_otp_recipients

    addresses = {mailer.clean_email(a).lower() for a in _delete_otp_recipients()} - {''}
    if not addresses or not mailer.is_configured():
        current_app.logger.warning('Admin email not configured for form ticket #%s', tid)
        return
    subject = f'Form ticket #{tid} - {LABELS[action]}'
    lines = [f"{user['name']} (HOD, {form['department']}) requested a form change.",
             f"Form #{form['id']} - {form['title']}", f"Request: {LABELS[action]}",
             f"Current deadline: {services.format_deadline(form['deadline_at'])}"]
    if deadline:
        lines.append(f"Requested deadline: {services.format_deadline(deadline)} (college time)")
    lines.extend([f"Reason: {reason}", "", "Pending Dean approval. No changes have been made."])
    for address in addresses:
        try:
            if mailer.send_email(address, subject, '\n'.join(lines)):
                continue
        except Exception:
            # A mail failure must not make the HOD resubmit a saved ticket.
            pass
        current_app.logger.warning('Admin notification failed for form ticket #%s', tid)


def _hod_form(user, fid):
    scope, args = timetable_scope_sql(user, 'f.timetable_id')
    form = db.query(f"""SELECT f.*, b.code AS department FROM feedback_forms f
                       JOIN branches b ON b.id=f.branch_id WHERE f.id=? AND f.is_deleted=0
                       AND f.status IN ('open','closed')
                       AND NOT {lifecycle.archived_form_clause('f')}{scope}""",
                    (fid, *args), one=True)
    if not form or form['branch_id'] not in {b['id'] for b in scoped_branches(user)}:
        abort(403)
    return form


def _tickets(user, *, pending=False, tid=None):
    reviewing = user['role'] == 'dean'
    branches = dean._dean_branches(user) if reviewing else scoped_branches(user)
    ids = [b['id'] for b in branches]
    if not ids:
        return []
    where = [f"f.branch_id IN ({','.join('?' * len(ids))})", "f.is_deleted=0",
             "NOT " + lifecycle.archived_form_clause('f')]
    args = list(ids)
    if pending:
        where.append("t.status='pending'")
    if tid is not None:
        where.append('t.id=?')
        args.append(tid)
    if not reviewing:
        scope, tt = timetable_scope_sql(user, 'f.timetable_id')
        where.append('t.hod_id=?' + scope)
        args.extend((user['id'], *tt))
    rows = db.query(f"""SELECT t.*, u.name AS requester, b.code AS department,
                        f.title, f.snapshot_subject_code, f.status AS form_status, f.deadline_at
                        FROM form_tickets t JOIN feedback_forms f ON f.id=t.form_id
                        JOIN users u ON u.id=t.hod_id JOIN branches b ON b.id=f.branch_id
                        WHERE {' AND '.join(where)}
                        ORDER BY CASE WHEN t.status='pending' THEN 0 ELSE 1 END, t.id DESC""",
                    tuple(args))
    if reviewing and rows:
        allowed = {f['id']: f for f in dean._managed_forms(user, branches, tickets_only=True,
                   fid=rows[0]['form_id'] if tid is not None else None)}
        rows = [r for r in rows if r['form_id'] in allowed]
        if dean._dean_manages_hods(user):
            active = {h['id'] for h in dean._dean_hods(user, ids)}
            owners = {h['id']: h for h in dean._band_hods(user) if h['id'] in active}
            rows = [r for r in rows if r['hod_id'] in owners and
                    dean._hod_owns(owners[r['hod_id']], allowed[r['form_id']])]
    return rows


@hod.bp.context_processor
@dean.bp.context_processor
def ticket_context():
    return {'pending_form_tickets': lambda: _tickets(current_user(), pending=True)}


@hod.bp.get('/form-tickets')
@role_required('hod')
def form_tickets():
    return render_template('form_tickets.html', tickets=_tickets(current_user()), labels=LABELS,
                           reviewing=False)


@dean.bp.get('/form-tickets')
@role_required('dean')
def form_tickets_review():
    return render_template('form_tickets.html', tickets=_tickets(current_user()), labels=LABELS,
                           reviewing=True)


def _choices(form):
    if form['status'] == 'closed' or services.deadline_passed(form):
        return ('reopen',)
    return ('deadline', 'close')


@hod.bp.route('/forms/<int:fid>/ticket', methods=['GET', 'POST'])
@role_required('hod')
def raise_ticket(fid):
    user = current_user()
    conn = db.get_db()
    if request.method == 'POST':
        lifecycle.lock_lifecycle(conn)
    form = _hod_form(user, fid)
    if db.query("SELECT id FROM form_tickets WHERE form_id=? AND hod_id=? AND status='pending'",
                (fid, user['id']), one=True):
        flash('You already have a pending ticket for this form.', 'info')
        return redirect(url_for('hod.form_tickets'))
    choices = _choices(form)
    if request.method == 'POST':
        action = request.form.get('action')
        reason = request.form.get('reason', '').strip()
        deadline = None
        error = None
        if action not in choices:
            error = 'Choose an available change for this form.'
        elif not 1 <= len(reason) <= 1000:
            error = 'Enter a reason of up to 1,000 characters.'
        elif action != 'close':
            deadline = services.parse_deadline_input(request.form.get('deadline_at'))
            error = services.deadline_error(deadline)
            if not error and action == 'deadline' and deadline == form['deadline_at']:
                error = 'Choose a different deadline.'
        if not error:
            tid = db.insert_id("""INSERT INTO form_tickets
                (form_id, hod_id, action, original_status, original_deadline, proposed_deadline,
                 reason, created_at) VALUES(?,?,?,?,?,?,?,?)""",
                (fid, user['id'], action, form['status'], form['deadline_at'], deadline,
                 reason, services._utc_now_iso()))
            insert_audit(conn, 'ticket.created', 'form_tickets', tid, f'{action} form {fid}')
            conn.commit()
            _notify_admin(tid, form, user, action, deadline, reason)
            flash(f'Ticket #{tid} submitted for Dean review.', 'success')
            return redirect(url_for('hod.form_tickets'))
        conn.rollback()
        flash(error, 'error')
    return render_template('form_ticket_new.html', form=form, choices=choices, labels=LABELS)


def _approval_error(ticket):
    fid = ticket['form_id']
    action = ticket['action']
    form = dict(services.get_form(fid))
    expired = services.deadline_passed(form)
    auto_closed = (ticket['original_status'] == 'open' and form['status'] == 'closed'
                   and expired and action == 'reopen')
    if (form['deadline_at'] != ticket['original_deadline'] or
            (form['status'] != ticket['original_status'] and not auto_closed) or
            action not in _choices(form)):
        return 'The form has changed. Reject this ticket and ask for a new request.'
    if action != 'close':
        error = services.deadline_error(ticket['proposed_deadline'])
        if error:
            return error
    if action == 'reopen':
        form['deadline_at'] = ticket['proposed_deadline']
        errors = services.validate_form_for_publish(fid, form=form)
        if errors:
            return ' '.join(errors)


@dean.bp.post('/form-tickets/<int:tid>')
@role_required('dean')
def decide_ticket(tid):
    decision = request.form.get('decision')
    note = request.form.get('note', '').strip()
    if decision not in ('approved', 'rejected') or len(note) > 1000:
        abort(400)
    user = current_user()
    conn = db.get_db()
    lifecycle.lock_lifecycle(conn)
    if db.using_postgres():
        conn.execute("""SELECT id FROM feedback_forms WHERE id=(
                        SELECT form_id FROM form_tickets WHERE id=?) FOR UPDATE""", (tid,))
    rows = _tickets(user, tid=tid, pending=True)
    if not rows:
        abort(403)
    ticket = rows[0]
    fid, action = ticket['form_id'], ticket['action']
    back = url_for('dean.form_tickets_review')
    if decision == 'approved':
        error = _approval_error(ticket)
        if error:
            conn.rollback()
            flash(error, 'error')
            return redirect(back)
    now = services._utc_now_iso()
    conn.execute("""UPDATE form_tickets SET status=?, reviewed_by=?, reviewed_at=?, note=?
                    WHERE id=? AND status='pending'""", (decision, user['id'], now, note, tid))
    insert_audit(conn, 'ticket.' + decision, 'form_tickets', tid, f'{action} form {fid}')
    if decision == 'approved' and action != 'close':
        conn.execute('UPDATE feedback_forms SET deadline_at=?, updated_at=? WHERE id=?',
                     (ticket['proposed_deadline'], now, fid))
        insert_audit(conn, 'form.deadline', 'feedback_forms', fid, f'Ticket #{tid}')
    if decision == 'approved' and action in ('reopen', 'close'):
        # The status service commits the decision, deadline and status together.
        services.set_form_status(fid, 'open' if action == 'reopen' else 'closed',
                                 preserve_snapshot=True)
    else:
        conn.commit()
    flash(f'Ticket #{tid} {decision}.', 'success')
    return redirect(back)
