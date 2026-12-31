"""HOD requests for one or more published forms, reviewed in the Dean's scope."""
from functools import lru_cache
import os

from flask import abort, current_app, flash, redirect, render_template, request, url_for

from . import admin, db, dean, hod, mailer, services, semester_lifecycle as lifecycle
from .email_copy import email_url
from .security import current_user, insert_audit, role_required, scoped_branches, timetable_scope_sql

LABELS = {'deadline': 'Change deadline', 'close': 'Close form', 'reopen': 'Reopen form'}

# Per-role wording and links for the shared ticket page.
_PAGE = {
    'hod': dict(reviewer='Dean', back_endpoint='hod.dashboard', back_label='Back to Overview',
                decide_endpoint=None),
    'dean': dict(reviewer='Dean', back_endpoint='dean.dashboard', back_label='Back to Overview',
                 decide_endpoint='dean.decide_ticket'),
    'admin': dict(reviewer='Admin', back_endpoint='admin.forms', back_label='Back to Feedback forms',
                  decide_endpoint='admin.decide_ticket'),
}


# A ticket e-mail with more forms than this shows a short preview and a "View all" button.
MAIL_FULL_LIST_MAX = 30
MAIL_PREVIEW_ROWS = 10


def _mail_preview(items):
    return items if len(items) <= MAIL_FULL_LIST_MAX else items[:MAIL_PREVIEW_ROWS]


def _portal_link(endpoint):
    base = os.environ.get('APP_BASE_URL', '').strip()
    return email_url(base, endpoint) if base else url_for(endpoint, _external=True)


def _view_more(total, shown, endpoint):
    """(plain-text lines, HTML) pointing to the full list; empty when nothing was left out."""
    if shown >= total:
        return [], ''
    link = _portal_link(endpoint)
    note = f'Showing {shown} of {total} forms.'
    return ([note, f'View all {total} forms: {link}'],
            mailer.para(note) + mailer.button(link, f'View all {total} forms'))


def _forms_table(items, teachers, deadline_label='Deadline'):
    """HTML table: one row per form. ``items`` are dicts with id, department, semester_number,
    timetable, ticket_subject, title and deadline_text. Same columns as the HOD ticket page."""
    from html import escape
    head_style = ('padding:9px 5px;border-bottom:2px solid #0A1F3D;text-align:left;'
                  'font-size:11px;text-transform:uppercase;letter-spacing:.04em;background:#F3F6FB')
    headers = ['Department', 'Semester', 'Timetable', 'Teacher name', 'Subject', 'Form', deadline_label]
    thead = ''.join(f'<th style="{head_style}">{h}</th>' for h in headers)
    cell_style = 'padding:9px 5px;border-bottom:1px solid #E3E9F2;vertical-align:top'
    rows = ''
    for it in items:
        rows += ('<tr>'
                 f'<td style="{cell_style}">{escape(str(it["department"] or "—"))}</td>'
                 f'<td style="{cell_style}">{escape(str(it["semester_number"] or "—"))}</td>'
                 f'<td style="{cell_style}">{escape(str(it["timetable"] or "—"))}</td>'
                 f'<td style="{cell_style}">{escape(", ".join(teachers.get(it["id"], [])) or "—")}</td>'
                 f'<td style="{cell_style}">{escape(it["ticket_subject"] or "—")}</td>'
                 f'<td style="{cell_style}">{escape(it["title"] or "")}<br>'
                 f'<span style="color:#5b6b84;font-size:12px">Form #{it["id"]}</span></td>'
                 f'<td style="{cell_style}">{escape(it["deadline_text"])}</td>'
                 '</tr>')
    return ('<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
            'style="border-collapse:collapse;font-size:13px;overflow-wrap:anywhere;color:#0A1F3D;margin:6px 0 4px">'
            f'<thead><tr>{thead}</tr></thead><tbody>{rows}</tbody></table>')


def _notify_hod_decision(tid, rows, decision, note, dean_name, reviewer='Dean'):
    """Send one decision email containing only the forms with that outcome."""
    from html import escape
    if not rows or not mailer.is_configured():
        return
    hod = db.query('SELECT name, email FROM users WHERE id=?', (rows[0]['hod_id'],), one=True)
    if not hod or not hod['email'] or not mailer.is_valid_email(hod['email']):
        return
    action = rows[0]['action']
    applied = decision == 'approved' and action in ('deadline', 'reopen')
    items = [dict(id=t['form_id'], department=t['department'], semester_number=t['semester_number'],
                  timetable=t['timetable'], ticket_subject=t['ticket_subject'], title=t['title'],
                  deadline_text=services.format_deadline(
                      t['proposed_deadline'] if applied
                      else t['deadline_at']))
             for t in rows]
    teachers = services.form_teachers_map([t['form_id'] for t in rows])
    verdict = decision
    count = len(items)
    forms = '1 form' if count == 1 else f'{count} forms'
    outcome = {
        ('approved', 'close'): 'The listed forms are now closed.',
        ('approved', 'reopen'): 'The listed forms have reopened with the new deadline below.',
        ('approved', 'deadline'): 'The new deadline applies to the listed forms.',
    }.get((decision, action), 'No changes were made to the listed forms.')
    head = f"{reviewer} {dean_name} {verdict} {forms} for ticket #{tid} ({LABELS[action]})."
    subject = f'Ticket #{tid} {verdict}: {LABELS[action]}'
    lines = [head, outcome]
    shown = _mail_preview(items)
    more_lines, more_html = _view_more(count, len(shown), 'hod.form_tickets')
    for it in shown:
        lines.append(f"Form #{it['id']} - {it['title']} - {it['ticket_subject']} - Timetable: {it['timetable'] or '—'} - {it['deadline_text']}")
    lines.extend(more_lines)
    if note:
        lines.append(f"{reviewer}'s note: {note}")
    body = '\n'.join(lines)
    head_html = (f'{reviewer} <strong style="color:#0A1F3D">{escape(dean_name)}</strong> {verdict} {forms} for '
                 '<strong style="display:inline-block;background:#FFE9D6;color:#9A4513;'
                 'padding:2px 10px;border-radius:999px">' + escape(LABELS[action]) + '</strong>'
                 f' (ticket #{tid}).')
    inner = (mailer.para(head_html) + mailer.para(escape(outcome))
             + _forms_table(shown, teachers, 'New deadline' if applied else 'Current deadline')
             + more_html
             + (mailer.para(escape(f"{reviewer}'s note: {note}")) if note else ''))
    html = mailer.card('', inner)
    try:
        send = mailer.send_dean_email if reviewer == 'Dean' else mailer.send_email
        send(mailer.clean_email(hod['email']), subject, body, html=html)
    except Exception:
        current_app.logger.warning('HOD decision notification failed for ticket #%s', tid)


def _notify_admin(tid, forms, user, action, deadline, reason):
    """Email the admin inboxes and the Dean(s) linked to this HOD once the ticket is saved."""
    from html import escape
    from .admin import _delete_otp_recipients

    addresses = {mailer.clean_email(a).lower() for a in _delete_otp_recipients()} - {''}
    deans = db.query("""SELECT DISTINCT u.email FROM dean_hod_assignments a
                        JOIN users u ON u.id=a.dean_user_id
                        WHERE a.hod_user_id=? AND u.is_active=1""", (user['id'],))
    dean_addresses = set()
    for row in deans:
        if row['email'] and mailer.is_valid_email(row['email']):
            dean_addresses.add(mailer.clean_email(row['email']).lower())
    addresses |= dean_addresses
    addresses -= {''}
    if not addresses or not mailer.is_configured():
        current_app.logger.warning('Ticket email not configured for form ticket #%s', tid)
        return
    subject = f'Form ticket #{tid} - {LABELS[action]}'
    head = f"{user['name']} (HOD, {forms[0]['department']}) requested a form change."
    request_line = f"Request: {LABELS[action]}"
    teachers = services.form_teachers_map([f['id'] for f in forms])

    # Plain-text fallback
    lines = [head, request_line]
    shown = _mail_preview(forms)
    for form in shown:
        lines.extend([f"Form #{form['id']} - {form['title']} - {form['ticket_subject']}",
                      f"Timetable: {form['timetable'] or '—'}",
                      f"Current deadline: {services.format_deadline(form['deadline_at'])}"])
    before_more = len(lines)
    if deadline:
        lines.append(f"Requested deadline: {services.format_deadline(deadline)} (college time)")
    lines.extend([f"Reason: {reason}", "", "Pending Dean approval. No changes have been made."])
    # HTML: the same table columns as the HOD ticket page
    items = [dict(id=f['id'], department=f['department'], semester_number=f['semester_number'],
                  timetable=f['timetable'], ticket_subject=f['ticket_subject'], title=f['title'],
                  deadline_text=services.format_deadline(f['deadline_at'])) for f in shown]
    name_html = (f'<strong style="color:#0A1F3D">{escape(user["name"])}</strong>'
                 f' (HOD, {escape(str(forms[0]["department"]))}) requested a form change.')
    request_html = ('Request: <strong style="display:inline-block;background:#FFE9D6;color:#9A4513;'
                    'padding:2px 10px;border-radius:999px">' + escape(LABELS[action]) + '</strong>')
    after_table = (
             (mailer.para(escape(f"Requested deadline: {services.format_deadline(deadline)} (college time)"))
                if deadline else '')
             + mailer.para(escape(f"Reason: {reason}"))
             + mailer.para(escape("Pending Dean approval. No changes have been made.")))

    for address in addresses:
        endpoint = 'dean.form_tickets_review' if address in dean_addresses else 'admin.form_tickets_review'
        more_lines, more_html = _view_more(len(forms), len(shown), endpoint)
        body = '\n'.join(lines[:before_more] + more_lines + lines[before_more:])
        html = mailer.card('', mailer.para(name_html) + mailer.para(request_html)
                           + _forms_table(items, teachers, 'Current deadline')
                           + more_html + after_table)
        try:
            if mailer.send_email(address, subject, body, html=html):
                continue
        except Exception:
            # A mail failure must not make the HOD resubmit a saved ticket.
            pass
        current_app.logger.warning('Ticket notification failed for form ticket #%s', tid)

def _hod_forms(user, ids):
    scope, args = timetable_scope_sql(user, 'f.timetable_id')
    allowed = {b['id'] for b in scoped_branches(user)}
    rows = db.query(f"""SELECT f.*, b.code AS department,
                              COALESCE(NULLIF(TRIM(f.snapshot_subject_name), ''), NULLIF(TRIM(f.subject_name), ''), '—') AS ticket_subject,
                              COALESCE(s.number, f.snapshot_semester) AS semester_number,
                              COALESCE(tt.code, f.snapshot_timetable) AS timetable
                       FROM feedback_forms f JOIN branches b ON b.id=f.branch_id
                       LEFT JOIN semesters s ON s.id=f.semester_id
                       LEFT JOIN timetables tt ON tt.id=f.timetable_id
                       WHERE f.id IN ({','.join('?' * len(ids))}) AND f.is_deleted=0
                       AND f.status IN ('open','closed')
                       AND NOT {lifecycle.archived_form_clause('f')}{scope}
                       ORDER BY f.id""", (*ids, *args))
    if len(rows) != len(ids) or any(f['branch_id'] not in allowed for f in rows):
        abort(403)
    return rows


def _tickets(user, *, pending=False, tid=None):
    reviewing = user['role'] in ('dean', 'admin')
    branches = dean._dean_branches(user) if user['role'] == 'dean' else scoped_branches(user)
    ids = [b['id'] for b in branches]
    if not ids:
        return []
    where = [f"f.branch_id IN ({','.join('?' * len(ids))})", "f.is_deleted=0",
             "NOT " + lifecycle.archived_form_clause('f')]
    args = list(ids)
    if pending:
        where.append("t.status='pending'")
    if tid is not None:
        where.append('COALESCE(t.batch_id,t.id)=?')
        args.append(tid)
    if not reviewing:
        scope, tt = timetable_scope_sql(user, 'f.timetable_id')
        where.append('t.hod_id=?' + scope)
        args.extend((user['id'], *tt))
    rows = db.query(f"""SELECT t.*, COALESCE(t.batch_id,t.id) AS ticket_id, u.name AS requester, b.code AS department,
                        (SELECT r.role FROM users r WHERE r.id=t.reviewed_by) AS reviewer_role,
                        f.title, COALESCE(NULLIF(TRIM(f.snapshot_subject_name), ''), NULLIF(TRIM(f.subject_name), ''), '—') AS ticket_subject,
                        f.status AS form_status, f.deadline_at,
                        s.number AS semester_number, f.phase AS phase,
                        COALESCE(tt.code, f.snapshot_timetable) AS timetable
                        FROM form_tickets t JOIN feedback_forms f ON f.id=t.form_id
                        JOIN users u ON u.id=t.hod_id JOIN branches b ON b.id=f.branch_id
                        LEFT JOIN semesters s ON s.id=f.semester_id
                        LEFT JOIN timetables tt ON tt.id=f.timetable_id
                        WHERE {' AND '.join(where)}
                        ORDER BY CASE WHEN t.status='pending' THEN 0 ELSE 1 END, t.id DESC""",
                    tuple(args))
    if user['role'] == 'dean' and rows:
        allowed = {f['id']: f for f in dean._managed_forms(user, branches, tickets_only=True)}
        rows = [r for r in rows if r['form_id'] in allowed]
        if dean._dean_manages_hods(user):
            active = {h['id'] for h in dean._dean_hods(user, ids)}
            owners = {h['id']: h for h in dean._band_hods(user) if h['id'] in active}
            rows = [r for r in rows if r['hod_id'] in owners and
                    dean._hod_owns(owners[r['hod_id']], allowed[r['form_id']])]
    return rows


def _groups(user):
    groups = {}
    for item in _tickets(user):
        groups.setdefault(item['ticket_id'], []).append(item)
    return groups.values()


def _decision_summary(approved, rejected):
    if approved and rejected:
        return f'Partially approved ({approved} approved, {rejected} rejected)'
    return 'Approved' if approved else 'Rejected'


def _ticket_views(user):
    """Ticket groups plus each form's teacher names, for the table on the ticket pages."""
    groups = list(_groups(user))
    ids = [item['form_id'] for group in groups for item in group]
    summaries = {}
    for group in groups:
        approved = sum(item['status'] == 'approved' for item in group)
        rejected = sum(item['status'] == 'rejected' for item in group)
        summaries[group[0]['ticket_id']] = (
            'Pending' if approved + rejected < len(group) else _decision_summary(approved, rejected))
    return {'tickets': groups, 'summaries': summaries,
            'teachers': services.form_teachers_map(ids) if ids else {}}


@dean.bp.app_context_processor
def ticket_context():
    # Shared pages (e.g. Profile) also render the Dean navigation.
    @lru_cache(maxsize=1)
    def pending():
        user = current_user()
        if not user or user['role'] not in ('dean', 'hod', 'admin'):
            return []
        return _tickets(user, pending=True)

    def count():
        return len({item['ticket_id'] for item in pending()})

    return {'pending_form_tickets': pending, 'pending_ticket_count': count}


@hod.bp.get('/form-tickets')
@role_required('hod')
def form_tickets():
    return render_template('form_tickets.html', **_ticket_views(current_user()), labels=LABELS,
                           reviewing=False, **_PAGE['hod'])


@dean.bp.get('/form-tickets')
@role_required('dean')
def form_tickets_review():
    return render_template('form_tickets.html', **_ticket_views(current_user()), labels=LABELS,
                           reviewing=True, **_PAGE['dean'])


@admin.bp.get('/form-tickets', endpoint='form_tickets_review')
@role_required('admin')
def form_tickets_review_admin():
    """Admin reviews the tickets of every department in the university."""
    return render_template('form_tickets.html', **_ticket_views(current_user()), labels=LABELS,
                           reviewing=True, **_PAGE['admin'])


def _choices(form):
    if form['status'] == 'closed' or services.deadline_passed(form):
        return ('reopen',)
    return ('deadline', 'close')


@hod.bp.route('/form-tickets/new', methods=['GET', 'POST'])
@hod.bp.route('/forms/<int:fid>/ticket', methods=['GET', 'POST'])
@role_required('hod')
def raise_ticket(fid=None):
    user = current_user()
    if fid is None:
        raw = (request.args if request.method == 'GET' else request.form).getlist('form_id')
        # Room for every form of a department ("Select all visible").
        if len(raw) > 2000:
            flash('You can select up to 2,000 forms at a time. Please select fewer and try again.', 'error')
            return redirect(url_for('hod.dashboard', _anchor='sec-recent'))
        if not raw or any(not v.isdecimal() or len(v) > 18 for v in raw):
            abort(400)
        ids = sorted({int(v) for v in raw})
    else:
        ids = [fid]
        # The selection list also arrives by POST; only the second page submits.
    submitting = request.method == 'POST' and request.form.get('step') != 'select'
    conn = db.get_db()
    if submitting:
        lifecycle.lock_lifecycle(conn)
    forms = _hod_forms(user, ids)
    if db.query(f"""SELECT id FROM form_tickets WHERE hod_id=? AND status='pending'
                     AND form_id IN ({','.join('?' * len(ids))})""", (user['id'], *ids), one=True):
        flash('A selected form already has a pending ticket. No new ticket was created.', 'info')
        return redirect(url_for('hod.form_tickets'))
    choices = _choices(forms[0])
    if any(_choices(f) != choices for f in forms):
        flash('Select open forms or closed forms separately.', 'error')
        return redirect(url_for('hod.dashboard', _anchor='sec-recent'))
    departments = {}
    for form in forms:
        departments.setdefault(form['branch_id'], []).append(form)
    if submitting:
        action = request.form.get('action')
        reason = request.form.get('reason', '').strip()
        deadline = None
        error = None
        if action not in choices:
            error = 'Choose an available change for this form.'
        elif not 1 <= len(reason) <= 1000:
            error = 'Enter a reason of up to 1,000 characters.'
        if not error:
            created = {}
            now = services._utc_now_iso()
            # Deans can work in a single department. Keep each decision in that scope.
            for group in departments.values():
                batch_id = None
                for form in group:
                    item = db.insert_id("""INSERT INTO form_tickets
                        (form_id, hod_id, action, original_status, original_deadline,
                         proposed_deadline, reason, created_at, batch_id)
                        VALUES(?,?,?,?,?,?,?,?,?)""",
                        (form['id'], user['id'], action, form['status'], form['deadline_at'],
                         deadline, reason, now, batch_id))
                    batch_id = batch_id or item
                    insert_audit(conn, 'ticket.created', 'form_tickets', item,
                                 f"{action} form {form['id']} ticket #{batch_id}")
                created[batch_id] = group
            conn.commit()
            for tid, group in created.items():
                _notify_admin(tid, group, user, action, deadline, reason)
            numbers = ', '.join(f'#{tid}' for tid in created)
            flash(f'Success! Tickets raised for {len(forms)} form(s). Submitted {numbers} for Dean review.', 'success')
            return redirect(url_for('hod.form_tickets'))
        conn.rollback()
        flash(error, 'error')
    return render_template('form_ticket_new.html', forms=forms, choices=choices,
                           teachers=services.form_teachers_map(ids),
                           departments=len(departments), labels=LABELS)


def _approval_error(ticket):
    fid = ticket['form_id']
    action = ticket['action']
    form = dict(services.get_form(fid))
    expired = services.deadline_passed(form)
    auto_closed = (ticket['original_status'] == 'open' and form['status'] == 'closed'
                   and expired and action in ('reopen', 'deadline'))
    # A deadline request still stands if the deadline ran out while it waited for review.
    late = (action == 'deadline' and ticket['original_status'] == 'open' and expired
            and (form['status'] == 'open' or (auto_closed and bool(form['closed_at'])
                 and str(form['closed_at']) >= str(form['deadline_at']))))
    if action == 'deadline' and form['status'] == 'closed' and not late:
        auto_closed = False
    if (form['deadline_at'] != ticket['original_deadline'] or
            (form['status'] != ticket['original_status'] and not auto_closed) or
            (action not in _choices(form) and not late)):
        return 'The form has changed. Reject this ticket and ask for a new request.'
    if action != 'close':
        error = services.deadline_error(ticket['proposed_deadline'])
        if error:
            return error
    revive = late and form['status'] == 'closed'
    if revive:
        ticket['revive'] = True
    if action == 'reopen' or revive:
        form['deadline_at'] = ticket['proposed_deadline']
        errors = services.validate_form_for_publish(fid, form=form)
        if errors:
            return ' '.join(errors)


@dean.bp.post('/form-tickets/<int:tid>')
@role_required('dean')
def decide_ticket(tid):
    return _decide(current_user(), tid, url_for('dean.form_tickets_review'), 'Dean')


@admin.bp.post('/form-tickets/<int:tid>', endpoint='decide_ticket')
@role_required('admin')
def decide_ticket_admin(tid):
    return _decide(current_user(), tid, url_for('admin.form_tickets_review'), 'Admin')


def _decide(user, tid, back, reviewer):
    decision = request.form.get('decision')
    note = request.form.get('note', '').strip()
    if decision not in ('approved', 'rejected') or len(note) > 1000:
        abort(400)
    conn = db.get_db()
    lifecycle.lock_lifecycle(conn)
    if db.using_postgres():
        conn.execute("""SELECT id FROM feedback_forms WHERE id IN (
                        SELECT form_id FROM form_tickets WHERE COALESCE(batch_id,id)=?)
                        ORDER BY id FOR UPDATE""", (tid,))
    rows = _tickets(user, tid=tid, pending=True)
    if not rows:
        abort(403)
    target = None
    selected = set()
    if decision == 'approved':
        count = db.query("SELECT COUNT(*) AS n FROM form_tickets WHERE COALESCE(batch_id,id)=?",
                         (tid,), one=True)['n']
        if len(rows) != count:
            abort(403)
        # The Dean can approve only some forms; unchecked forms in the ticket are rejected.
        selected = {int(x) for x in request.form.getlist('form_id') if x.isdigit()}
        if not selected or not selected <= {r['form_id'] for r in rows}:
            conn.rollback()
            flash('Select at least one form to approve.', 'error')
            return redirect(back)
        target = {'reopen': 'open', 'close': 'closed'}.get(rows[0]['action'])
        if rows[0]['action'] in ('deadline', 'reopen'):
            # Only the Dean sets the new deadline for deadline and reopen requests.
            new_deadline = services.parse_deadline_input(request.form.get('deadline_at'))
            error = services.deadline_error(new_deadline)
            if error:
                conn.rollback()
                flash(error, 'error')
                return redirect(back)
            rows = [dict(r, proposed_deadline=new_deadline) if r['form_id'] in selected else r
                    for r in rows]
    now = services._utc_now_iso()
    try:
        for ticket in rows:
            fid = ticket['form_id']
            status = 'approved' if fid in selected else 'rejected'
            if status == 'approved':
                error = _approval_error(ticket)
                if error:
                    conn.rollback()
                    flash(f'Form #{fid}: {error} No changes applied.', 'error')
                    return redirect(back)
                if ticket['action'] != 'close':
                    conn.execute('UPDATE feedback_forms SET deadline_at=?, updated_at=? WHERE id=?',
                                 (ticket['proposed_deadline'], now, fid))
                    insert_audit(conn, 'form.deadline', 'feedback_forms', fid, f'Ticket #{tid}')
                status_to = target or ('open' if dict(ticket).get('revive') else None)
                if status_to:
                    services.write_form_status(conn, fid, status_to, preserve_snapshot=True)
            conn.execute("""UPDATE form_tickets SET status=?, reviewed_by=?, reviewed_at=?, note=?,
                            proposed_deadline=COALESCE(?, proposed_deadline)
                            WHERE id=? AND status='pending'""",
                         (status, user['id'], now, note, ticket['proposed_deadline'], ticket['id']))
            insert_audit(conn, 'ticket.' + status, 'form_tickets', ticket['id'],
                         f"{ticket['action']} form {fid} ticket #{tid}")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    for ticket in rows:
        status_to = target or ('open' if dict(ticket).get('revive') else None)
        if status_to and ticket['form_id'] in selected:
            services.after_form_status(ticket['form_id'], status_to, preserve_snapshot=True)
    approved = [r for r in rows if r['form_id'] in selected]
    rejected = [r for r in rows if r['form_id'] not in selected]
    for verdict, items in (('approved', approved), ('rejected', rejected)):
        if items:
            _notify_hod_decision(tid, items, verdict, note, user['name'], reviewer)
    summary = _decision_summary(len(approved), len(rejected))
    flash(f'Ticket #{tid} {summary.lower()}.', 'success')
    return redirect(back)
