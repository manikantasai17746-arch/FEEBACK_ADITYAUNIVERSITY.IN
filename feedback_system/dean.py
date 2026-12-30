"""Dean portal — publication monitoring and department analytics."""
from flask import (Blueprint, current_app, abort, flash, jsonify, redirect, render_template, request,
                   session, url_for, Response)

import re
from datetime import datetime, timezone
from . import hod_release
from . import complaints, db, dean_requests, services
from . import semester_lifecycle as lifecycle
from .security import (audit, current_user, dean_working_department, role_required,
                       scoped_branch_ids_or_none, scoped_branches,
                       set_dean_working_department)

bp = Blueprint('dean', __name__, url_prefix='/dean')


@bp.get('/student-complaints')
@role_required('dean')
def student_complaints():
    return complaints.staff_list(current_user())


@bp.get('/student-complaints/export.xlsx')
@role_required('dean')
def student_complaints_export():
    return complaints.export_xlsx(current_user())


def _dean_branches(user, all_departments=False):
    # One query (was: scope-ids query + branches query).  When the Dean picked a
    # working department on the dashboard this is just that department; pass
    # all_departments=True for the Dean's full list (the picker, HOD imports).
    return scoped_branches(user, all_departments=all_departments)


def _limit_hods_to_working_dept(user, rows, key='id'):
    """Keep only the HODs linked to the Dean's working department (all, if none picked)."""
    dept = dean_working_department(user)
    if not dept or not rows:
        return rows
    linked = {r['hod'] for r in db.query(
        """SELECT hod_user_id AS hod FROM hod_allocations WHERE branch_id=?
           UNION SELECT user_id AS hod FROM user_department_scopes WHERE branch_id=?""",
        (dept['id'], dept['id']))}
    return [r for r in rows if r[key] in linked]


def _in_clause(ids):
    return ','.join('?' * len(ids))


def _pct(part, whole):
    """Percentage rounded to 1 decimal; 0 when there is nothing to divide by."""
    if not whole:
        return 0.0
    return round(min(100.0, 100.0 * part / whole), 1)


def _fmt_date(value):
    """'2026-10-24 10:24:00' -> '24 Oct 2026' (None when missing/unparseable)."""
    from datetime import date
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10]).strftime('%d %b %Y')
    except ValueError:
        return str(value)[:10]


def _dean_hods(user, branch_ids):
    """Active HODs in the Dean's scope: assigned HODs first, else by branch."""
    rows = db.query(
        """SELECT u.id, u.name, u.emp_code, u.onboarding_complete
           FROM dean_hod_assignments dha
           JOIN users u ON u.id = dha.hod_user_id
           WHERE dha.dean_user_id=? AND u.role='hod' AND u.is_active=1
             AND NOT EXISTS (
                 SELECT 1 FROM dean_hod_exclusions e
                 JOIN users excluded_hod ON excluded_hod.id=e.hod_user_id
                 WHERE e.dean_user_id=dha.dean_user_id
                   AND (e.hod_user_id=u.id OR (
                       NULLIF(TRIM(excluded_hod.emp_code),'') IS NOT NULL
                       AND UPPER(TRIM(excluded_hod.emp_code))=UPPER(TRIM(u.emp_code))))
             )
           ORDER BY u.name""", (user['id'],))
    if rows:
        return _limit_hods_to_working_dept(user, rows)
    if not branch_ids:
        return rows
    ph = _in_clause(branch_ids)
    return db.query(
        f"""SELECT DISTINCT u.id, u.name, u.emp_code, u.onboarding_complete
            FROM users u
            WHERE u.role='hod' AND u.is_active=1 AND (
                  u.id IN (SELECT hod_user_id FROM hod_allocations
                           WHERE branch_id IN ({ph}))
               OR u.id IN (SELECT user_id FROM user_department_scopes
                           WHERE branch_id IN ({ph})))
              AND NOT EXISTS (
                  SELECT 1 FROM dean_hod_exclusions e
                  JOIN users excluded_hod ON excluded_hod.id=e.hod_user_id
                  WHERE e.dean_user_id=?
                    AND (e.hod_user_id=u.id OR (
                        NULLIF(TRIM(excluded_hod.emp_code),'') IS NOT NULL
                        AND UPPER(TRIM(excluded_hod.emp_code))=UPPER(TRIM(u.emp_code))))
              )
            ORDER BY u.name""", tuple(branch_ids) * 2 + (user['id'],))


def _active_scores(*args, **kwargs):
    """Faculty score rows minus forms of archived terms (history the HOD archived)."""
    from . import scoring
    from .hod import _hod_active_score_rows
    return _hod_active_score_rows(scoring.faculty_scores_for_branches(*args, **kwargs))


def _dean_manages_hods(user):
    """True once this Dean has added (or removed) at least one HOD of their own."""
    row = db.query(
        """SELECT 1 AS x FROM dean_hod_assignments WHERE dean_user_id=?
           UNION SELECT 1 FROM dean_hod_exclusions WHERE dean_user_id=? LIMIT 1""",
        (user['id'], user['id']), one=True)
    return row is not None


def _recent_filters():
    return {k: request.args[k] for k in ('academic_year_id', 'semester_id', 'hod_id', 'branch_id')
            if k in request.args}


def _managed_forms(user, branches, *, year=None, semester=None, hod=None, fid=None, phase_of=None, tickets_only=False):
    """The same active, allocated department scope for display and writes."""
    ids = [b['id'] for b in branches]
    if not ids:
        return []
    owners = [hod] if hod else _band_hods(user)
    if _dean_manages_hods(user):
        active = {h['id'] for h in _dean_hods(user, ids)}
        owners = [h for h in owners if h['id'] in active]
        if not owners:
            return []
    where = [f'f.branch_id IN ({_in_clause(ids)})', 'f.is_deleted=0',
             "f.status IN ('draft','open','closed')", 'NOT ' + lifecycle.archived_form_clause('f')]
    args = list(ids)
    for field, value in [('academic_year_id', year), ('semester_id', semester), ('id', fid)]:
        if value is not None:
            where.append(f'f.{field}=?')
            args.append(value)
    if tickets_only:
        where.append("EXISTS (SELECT 1 FROM form_tickets t WHERE t.form_id=f.id)")
    if phase_of:
        for field in ('branch_id', 'academic_year_id', 'semester_id', 'phase'):
            if phase_of[field] is None:
                abort(400)
            where.append(f'f.{field}=?')
            args.append(phase_of[field])
    rows = db.query(f"""SELECT f.id, f.title, f.branch_id, f.academic_year_id, f.semester_id,
                        f.timetable_id, f.phase, f.status, f.category, f.deadline_at, f.closed_at,
                        f.snapshot_subject_code, f.snapshot_subject_name, b.code AS department,
                        s.number AS semester,
                        COALESCE(ftt.code, f.snapshot_timetable) AS timetable,
                        (SELECT COUNT(*) FROM form_sessions fs WHERE fs.form_id=f.id) AS sections,
                        (SELECT COUNT(*) FROM form_eligible_students es WHERE es.form_id=f.id) AS students
                        FROM feedback_forms f JOIN department_labels b ON b.id=f.branch_id
                        LEFT JOIN semesters s ON s.id=f.semester_id
                        LEFT JOIN timetables ftt ON ftt.id=f.timetable_id
                        WHERE {' AND '.join(where)} ORDER BY f.created_at DESC, f.id DESC""", tuple(args))
    return [f for f in map(dict, rows) if not owners or any(_hod_owns(h, f) for h in owners)]


@bp.post('/forms/delete-selected', defaults={'fid': None})
@bp.route('/forms/<int:fid>/delete', methods=['GET', 'POST'])
@role_required('dean')
def delete_form(fid):
    from flask import g
    from . import mailer, verification
    from .admin import _mask_email

    user = current_user()
    bulk = fid is None
    if bulk:
        from hashlib import sha256
        values = request.form.getlist('form_ids')
        if not values or any(not re.fullmatch(r'[1-9][0-9]{0,18}', v) for v in values):
            abort(400)
        ids = sorted({int(v) for v in values})
        # Bind approval to the exact set, including across tabs and resends.
        purpose = 'dean_bulk:' + sha256(','.join(map(str, ids)).encode()).hexdigest()[:32]
    else:
        ids = [fid]
        purpose = f'dean_delete_form:{fid}'
    allowed = {r['id']: r for r in _managed_forms(user, _dean_branches(user), fid=fid)}
    if not all(i in allowed for i in ids) or getattr(g, 'report_period', None):
        abort(403)
    if request.form.get('scope') not in (None, 'current'):
        abort(400)
    uid = user['id']
    back = url_for('dean.recent_forms_page', **_recent_filters())
    confirm = url_for('dean.delete_form', fid=fid, **_recent_filters())
    descriptions = [' / '.join(str(v) for v in (form['department'], form['title'],
                    form['snapshot_subject_code'], form['timetable'], f"#{form['id']}") if v)
                    for form in (allowed[i] for i in ids)]
    description = ' | '.join(descriptions)

    def confirmation():
        if not bulk and request.method == 'POST':
            return redirect(confirm)
        pending = verification.pending(uid, purpose)
        if not pending:
            flash('Request a new deletion code from Recent Forms.', 'warning')
            return redirect(back)
        masked = ', '.join(_mask_email(e.strip()) for e in pending['email'].split(','))
        return render_template('dean_forms_delete.html', count=len(ids), masked=masked, user=user,
                               confirm_url=confirm, back_url=back,
                               selected_ids=ids if bulk else [], descriptions=descriptions)

    if request.method == 'GET':
        return confirmation()

    if 'code' in request.form:
        if not verification.check(uid, purpose, request.form['code']):
            audit('dean.form_delete_failed', 'feedback_forms', fid, 'Wrong or expired code')
            flash('Wrong or expired confirmation code.', 'error')
            return confirmation()
        deleted = services.bulk_soft_delete_forms(ids)
        flash(f'{deleted} form(s) deleted. Responses are preserved and Admin can restore the forms.', 'success')
        return redirect(back)

    # The code goes to the Dean who asked for the deletion.
    email = (user['email'] or '').strip()
    if '@' not in email:
        flash('Add an e-mail address to your account before deleting forms.', 'error')
        return redirect(back)
    try:
        code = verification.issue(uid, purpose, email)
    except verification.Cooldown as wait:
        flash(f'Use the existing code or wait {wait.seconds}s to resend.', 'warning')
        return confirmation()
    subject, text, html = mailer.delete_forms_code_email(
        code, len(ids), user['email'] or user['username'], verification.CODE_TTL_SECONDS // 60,
        dean_form=description)
    if not mailer.send_email(email, subject, text, html):
        verification.discard(uid, purpose)
        flash('Could not send the deletion code. Please try again.', 'error')
        return redirect(back)
    audit('dean.form_delete_requested', 'feedback_forms', fid, f'Deletion code sent for {len(ids)} form(s)')
    return confirmation()


@bp.post('/forms/<int:fid>/<action>')
@role_required('dean')
def manage_form(fid, action):
    user = current_user()
    branches = _dean_branches(user)
    rows = _managed_forms(user, branches, fid=fid)
    if not rows:
        abort(403)
    anchor = rows[0]
    bulk = request.form.get('scope') == 'phase'
    if bulk:
        selected = request.args.get('hod_id', type=int)
        hod = next((h for h in _band_hods(user) if h['id'] == selected), None)
        if selected and (not hod or not _hod_owns(hod, anchor)):
            abort(403)
        rows = _managed_forms(user, branches, phase_of=anchor, hod=hod)
    back = url_for('dean.recent_forms_page', **_recent_filters())
    if action == 'deadline':
        cutoff = services.parse_deadline_input(request.form.get('deadline_at'))
        error = services.deadline_error(cutoff)
        if error:
            flash(error, 'error')
            return redirect(back)
    elif action not in ('closed', 'open'):
        abort(400)
    changed = 0
    errors = []
    for row in rows:
        form_id = row['id']
        status = row['status']
        if action == 'deadline':
            # A whole-phase change reopens forms the deadline closed, not ones closed by hand.
            by_deadline = bool(row['closed_at'] and row['deadline_at']
                               and str(row['closed_at']) >= str(row['deadline_at']))
            if bulk and status == 'closed' and not by_deadline:
                continue
            services.set_form_deadline(form_id, cutoff)
            audit('dean.form.deadline', 'feedback_forms', form_id, f'Deadline -> {cutoff} UTC')
            changed += 1
            if status != 'closed':
                continue
        elif action == 'closed':
            if status != 'open' or services.deadline_passed(row):
                continue
        elif status != 'closed':
            continue
        target = 'closed' if action == 'closed' else 'open'
        if target == 'open':
            problems = services.validate_form_for_publish(form_id)
            if problems:
                errors.extend(problems)
                continue
        services.set_form_status(form_id, target)
        if action != 'deadline':
            changed += 1
    if changed:
        flash(f'Updated {changed} feedback form(s).', 'success')
    elif not errors:
        flash('No eligible forms to update.', 'warning')
    if errors:
        flash('Some forms stayed closed. ' + ' '.join(dict.fromkeys(errors)), 'warning')
    return redirect(back)


def _dashboard_data(user, branches, ay_id, sem_id, form_id, hod=None, *, scope_only=False):
    """Every number on the Dean dashboard, computed from real rows only."""
    from datetime import date, timedelta

    branch_ids = [b['id'] for b in branches]
    ph = _in_clause(branch_ids)
    data = {'branch_count': len(branches)}

    # ---- HODs -------------------------------------------------------------
    hods = _dean_hods(user, branch_ids)
    if hod:
        hods = [h for h in hods if h['id'] == hod['id']]
    hod_ids = [h['id'] for h in hods]
    data['hod_count'] = len(hods)
    data['hod_onboarded'] = sum(1 for h in hods if h['onboarding_complete'])
    hod_names = {h['id']: h['name'] for h in hods}

    # branch -> HOD names (allocations first, then explicit department scopes)
    branch_hods = {b['id']: [] for b in branches}
    if hod_ids:
        hph = _in_clause(hod_ids)
        pairs = db.query(
            f"""SELECT DISTINCT hod_user_id, branch_id FROM hod_allocations
                WHERE hod_user_id IN ({hph}) AND branch_id IN ({ph})""",
            tuple(hod_ids) + tuple(branch_ids))
        pairs += db.query(
            f"""SELECT DISTINCT user_id AS hod_user_id, branch_id
                FROM user_department_scopes
                WHERE user_id IN ({hph}) AND branch_id IN ({ph})""",
            tuple(hod_ids) + tuple(branch_ids))
        for p in pairs:
            lst = branch_hods.get(p['branch_id'])
            if lst is not None and p['hod_user_id'] not in lst:
                lst.append(p['hod_user_id'])

    # A Dean who manages HODs only sees departments that still have an active
    # HOD.  Without this, removing a HOD leaves their department behind (the
    # Dean's own department scopes still list it) as a row with no HOD.
    if _dean_manages_hods(user):
        branches = [b for b in branches if branch_hods[b['id']]]
        if not branches:
            return None
        branch_ids = [b['id'] for b in branches]
        ph = _in_clause(branch_ids)
        data['branch_count'] = len(branches)

    # ---- Forms (published ones only: open / closed / archived) ------------
    sql = f"""SELECT ff.id, ff.title, ff.status, ff.branch_id,
                     ff.academic_year_id, ff.semester_id, ff.timetable_id
              FROM feedback_forms ff
              WHERE ff.branch_id IN ({ph}) AND ff.is_deleted=0
                AND NOT {lifecycle.archived_form_clause('ff')}
                AND ff.status IN ('open','closed','archived')"""
    args = list(branch_ids)
    if ay_id:
        sql += ' AND ff.academic_year_id=?'
        args.append(ay_id)
    if sem_id:
        sql += ' AND ff.semester_id=?'
        args.append(sem_id)
    scope_forms = db.query(sql + ' ORDER BY ff.title', tuple(args))
    if hod:
        scope_forms = [f for f in scope_forms if _hod_owns(hod, dict(f))]
    data['progress_branches'] = branches
    data['progress_forms'] = {f['id'] for f in scope_forms}
    if scope_only:
        return data
    # Dropdown label "<emp id> (<department>) <title>" so forms that share the
    # same title (e.g. many "Phase 1") can be told apart.
    emp_by_form = {}
    if scope_forms:
        sph = _in_clause([f['id'] for f in scope_forms])
        for r in db.query(
                f"""SELECT DISTINCT fs.form_id, u.emp_code
                    FROM form_sessions fs
                    JOIN class_sessions cs ON cs.id=fs.session_id
                    JOIN users u ON u.id=cs.teacher_user_id
                    WHERE fs.form_id IN ({sph}) AND u.emp_code IS NOT NULL
                      AND u.emp_code != '' ORDER BY u.emp_code""",
                tuple(f['id'] for f in scope_forms)):
            emp_by_form.setdefault(r['form_id'], []).append(r['emp_code'])
    code_by_branch = {b['id']: b['code'] for b in branches}

    def _form_label(f):
        emp = ', '.join(emp_by_form.get(f['id'], []))
        dept = code_by_branch.get(f['branch_id'], '')
        head = ' '.join(x for x in (emp, f'({dept})' if dept else '') if x)
        return f"{head} {f['title']}".strip()

    data['form_options'] = [{'id': f['id'], 'title': _form_label(f)} for f in scope_forms]
    forms = [f for f in scope_forms if not form_id or f['id'] == form_id]
    fids = [f['id'] for f in forms]
    data['active_forms'] = sum(1 for f in forms if f['status'] == 'open')

    # Students are counted ONCE per department, however many feedback forms
    # (one per subject/teacher) they are eligible for.  Summing per-form counts
    # would count the same student once per form, so we work with sets of
    # student ids instead.  "Submitted" = the student has submitted at least
    # one of the in-scope forms they are eligible for.
    form_branch = {f['id']: f['branch_id'] for f in forms}
    elig_pairs, sub_pairs, last = set(), set(), {}
    if fids:
        fph = _in_clause(fids)
        for r in db.query(
                f"""SELECT DISTINCT fs.form_id, ss.student_user_id AS sid
                    FROM form_sessions fs
                    {services.FORM_STUDENT_JOIN}
                    JOIN users u ON u.id=ss.student_user_id AND u.is_active=1
                    WHERE fs.form_id IN ({fph})""",
                tuple(fids)):
            elig_pairs.add((r['form_id'], r['sid']))
        # Completion only - answers are never read, so anonymity is untouched.
        for r in db.query(
                f"""SELECT form_id, student_user_id AS sid, submitted_at
                    FROM submissions WHERE form_id IN ({fph})""",
                tuple(fids)):
            sub_pairs.add((r['form_id'], r['sid']))
            la = r['submitted_at']
            if la and (last.get(r['form_id']) is None or str(la) > str(last[r['form_id']])):
                last[r['form_id']] = la

    per = {b['id']: {'eligible': 0, 'submitted': 0, 'last': None,
                     'e_ids': set(), 's_ids': set()} for b in branches}
    all_e, all_s = set(), set()
    for (fid, sid) in elig_pairs:
        per[form_branch[fid]]['e_ids'].add(sid)
        all_e.add(sid)
    for (fid, sid) in sub_pairs:
        if (fid, sid) in elig_pairs:      # only students eligible for that form
            per[form_branch[fid]]['s_ids'].add(sid)
            all_s.add(sid)
    for f in forms:
        d = per[f['branch_id']]
        la = last.get(f['id'])
        if la and (d['last'] is None or str(la) > str(d['last'])):
            d['last'] = la
    for d in per.values():
        d['eligible'] = len(d['e_ids'])
        d['submitted'] = len(d['s_ids'])
    tot_e, tot_s = len(all_e), len(all_s)
    data['eligible'] = tot_e
    data['submitted'] = tot_s
    data['pending'] = max(tot_e - tot_s, 0)
    data['rate'] = _pct(tot_s, tot_e)

    # ---- Requirements / publication status --------------------------------
    sql = f"""SELECT fr.id, fr.branch_id, fr.title, fr.deadline, fr.status,
                     fr.academic_year_id, fr.semester_id,
                     fr.matched_form_id, ff.status AS form_status
              FROM feedback_requirements fr
              LEFT JOIN feedback_forms ff ON ff.id=fr.matched_form_id
              WHERE fr.branch_id IN ({ph}) AND fr.status != 'cancelled'
                AND NOT {lifecycle.archived_term_clause('fr')}"""
    args = list(branch_ids)
    if ay_id:
        sql += ' AND fr.academic_year_id=?'
        args.append(ay_id)
    if sem_id:
        sql += ' AND fr.semester_id=?'
        args.append(sem_id)
    reqs = db.query(sql, tuple(args))
    # ---- One row per (department, HOD) -------------------------------------
    # Two HODs can share a department (e.g. different semesters).  A HOD's
    # allocation rows say which (year, semester) slices of the department are
    # theirs; no allocation (department-scope fallback) means the whole
    # department.  Rows carry stable branch and HOD ids for the Performance link.
    alloc = {}
    if hod_ids:
        for r in db.query(
                f"""SELECT hod_user_id, branch_id, academic_year_id, semester_id, timetable_id
                    FROM hod_allocations
                    WHERE hod_user_id IN ({_in_clause(hod_ids)}) AND branch_id IN ({ph})""",
                tuple(hod_ids) + tuple(branch_ids)):
            alloc.setdefault((r['hod_user_id'], r['branch_id']), set()).add(
                (r['academic_year_id'], r['semester_id'], r['timetable_id']))
    sem_no = {x['id']: x['number'] for x in db.query('SELECT id, number FROM semesters')}

    def _in_scope(hod_id, branch_id, ay, sem, tt=None):
        # tt is None for requirements (they have no timetable): year/semester only.
        slices = alloc.get((hod_id, branch_id))
        if hod_id is None or not slices:
            return True
        return any((a is None or a == ay) and (s is None or s == sem)
                   and (tt is None or t is None or t == tt) for a, s, t in slices)

    elig_by_form, sub_by_form = {}, {}
    for (fid, sid) in elig_pairs:
        elig_by_form.setdefault(fid, set()).add(sid)
    for (fid, sid) in sub_pairs:
        if (fid, sid) in elig_pairs:
            sub_by_form.setdefault(fid, set()).add(sid)

    units = []
    for b in branches:
        ids = sorted((h for h in branch_hods[b['id']] if h in hod_names),
                     key=lambda h: (hod_names[h] or '', h))
        if ids:
            units.extend((b, h) for h in ids)
        else:
            units.append((b, None))
    per_branch_units = {}
    for b, h in units:
        per_branch_units[b['id']] = per_branch_units.get(b['id'], 0) + 1

    published_states = ('open', 'closed', 'archived')
    today = date.today()
    rows = []
    for i, (b, h) in enumerate(units, 1):
        bid = b['id']
        uforms = [f for f in forms if f['branch_id'] == bid
                  and _in_scope(h, bid, f['academic_year_id'], f['semester_id'],
                                f['timetable_id'])]
        e_ids, s_ids, last_at = set(), set(), None
        for f in uforms:
            e_ids |= elig_by_form.get(f['id'], set())
            s_ids |= sub_by_form.get(f['id'], set())
            la = last.get(f['id'])
            if la and (last_at is None or str(la) > str(last_at)):
                last_at = la
        total = required = pub = 0
        for r in reqs:
            if r['branch_id'] != bid or not _in_scope(
                    h, bid, r['academic_year_id'], r['semester_id']):
                continue
            total += 1
            is_pub = bool(r['matched_form_id']) and r['form_status'] in published_states
            if r['status'] == 'required':
                required += 1
                if is_pub:
                    pub += 1
        if required:
            published = pub == required
            detail = f"{pub}/{required}"
        else:
            published = bool(uforms)
            detail = ''
        label = b['code']
        if per_branch_units[bid] > 1 and h is not None:
            sems = sorted({sem_no[s] for (_a, s, _t) in alloc.get((h, bid), ()) if s in sem_no})
            if sems:
                label += ' \u00b7 Sem ' + ', '.join(str(n) for n in sems)
        elig, subm = len(e_ids), len(s_ids)
        fstat = {'open': 0, 'closed': 0, 'archived': 0}
        for f in uforms:
            fstat[f['status']] = fstat.get(f['status'], 0) + 1
        rows.append({
            'n': i, 'id': bid, 'hod_id': h, 'key': f"{bid}-{h or 0}",
            'code': b['code'], 'label': label, 'name': b['name'],
            'hod': hod_names[h] if h is not None else '\u2014',
            'hod_ids': [h] if h is not None else [],
            'configured': total > 0,
            'published': published, 'pub_detail': detail,
            'forms': fstat, 'form_total': sum(fstat.values()),
            'rate': _pct(subm, elig), 'has_rate': elig > 0,
            'last': _fmt_date(last_at),
            'eligible': elig, 'submitted': subm,
            'pending': max(elig - subm, 0),
        })
    # Two HODs on the same department AND semester would get identical labels:
    # add their timetable code(s) so the dashboard and chart tell them apart.
    from collections import Counter
    dup = {k for k, n in Counter((r['id'], r['label']) for r in rows).items() if n > 1}
    if dup:
        tt_code = {t['id']: t['code'] for t in db.query('SELECT id, code FROM timetables')}
        for r in rows:
            if (r['id'], r['label']) in dup and r['hod_id'] is not None:
                codes = sorted({tt_code[t] for (_a, _s, t) in alloc.get((r['hod_id'], r['id']), ())
                                if t in tt_code})
                if codes:
                    r['label'] += ' \u00b7 ' + ', '.join(codes)
    data['rows'] = rows

    # ---- Chart ------------------------------------------------------------
    peak = max([r['eligible'] for r in rows] + [1])
    step = 10000
    # tidy "nice" axis step so there are at most 5 gridlines
    for nice in (1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 5000, 10000):
        if peak / nice <= 5:
            step = nice
            break
    top = step * (-(-peak // step))
    data['chart_top'] = top
    data['chart_ticks'] = [top - i * step for i in range(int(top // step) + 1)]
    data['chart'] = [{
        'code': r['label'], 'eligible': r['eligible'], 'submitted': r['submitted'],
        'pending': r['pending'],
        'h_e': round(100.0 * r['eligible'] / top, 1) if top else 0,
        'h_s': round(100.0 * r['submitted'] / top, 1) if top else 0,
        'h_p': round(100.0 * r['pending'] / top, 1) if top else 0,
    } for r in rows]

    return data


@bp.route('/department', methods=['POST'])
@role_required('dean')
def set_department():
    """Choose the Dean's working department (blank = all). Every Dean page follows it."""
    user = current_user()
    raw = (request.form.get('branch_id') or '').strip()
    hod = next((h for h in _band_hods(user, all_departments=True)
                if h['id'] == request.form.get('hod_id', type=int)), None)
    if hod:
        choices = [b['id'] for b in _dean_branches(user, all_departments=True)
                   if b['id'] in hod['branch_ids']]
        if not (raw.isdigit() and int(raw) in choices):
            raw = str(choices[0]) if len(choices) == 1 else ''
    picked = set_dean_working_department(user, int(raw)) if raw.isdigit() else \
        set_dean_working_department(user, None)
    code = next((b['code'] for b in _dean_branches(user, all_departments=True)
                 if b['id'] == picked), None)
    audit('dean.working_department', 'branches', picked,
          f'Dean working department: {code or "all departments"}')
    back = request.form.get('next') or ''
    # Only come back to a Dean page of this site (never an outside address).
    if not (back.startswith('/dean/') or back == '/dean') or back.startswith('//'):
        back = url_for('dean.dashboard')
    if back == url_for('dean.dashboard'):
        extra = {'hod_id': hod['id'] if hod else None,
                 'semester_id': request.form.get('semester_id', type=int),
                 'academic_year_id': request.form.get('academic_year_id')}
        back = url_for('dean.dashboard', **extra)
    return redirect(back)


@bp.get('/admin-tools')
@role_required('dean')
def admin_tools():
    """The Dean's Admin tab: the administration tools a Dean may use."""
    return render_template('dean_admin.html', user=current_user())


@bp.route('/recent-forms')
@role_required('dean')
def recent_forms_page():
    """Recent Forms on their own page, linked from the top of the dashboard."""
    user = current_user()
    branches = _dean_branches(user)
    years = db.query('SELECT id, name, is_active FROM academic_years ORDER BY name DESC')
    if 'academic_year_id' in request.args:
        ay_id = request.args.get('academic_year_id', type=int)
    else:
        active = [y for y in years if y['is_active']]
        ay_id = active[0]['id'] if active else None
    sem_id = request.args.get('semester_id', type=int)
    form_id = request.args.get('form_id', type=int)
    recent = _managed_forms(user, branches, year=ay_id, semester=sem_id, fid=form_id) if branches else []
    teachers = services.form_teachers_map([f['id'] for f in recent])
    for f in recent:
        f.update(teachers=teachers.get(f['id'], []), deadline_passed=services.deadline_passed(f))
    return render_template('dean_recent_forms.html', recent_forms=recent, recent_filters=_recent_filters(), user=user)


@bp.route('/')
@role_required('dean')
def dashboard():
    return _dashboard_view()


@bp.get('/progress.xlsx')
@role_required('dean')
def progress_excel():
    return _dashboard_view(export='summary')


@bp.get('/pending/students')
@role_required('dean')
def pending_students():
    return redirect(url_for('dean.dashboard', _anchor='progress', **{
        k: request.args[k] for k in ('group', 'academic_year_id', 'semester_id', 'hod_id',
                                     'form_id', 'branch_id', 'pg_sem', 'pg_tt', 'pg_phase')
        if k in request.args}))


@bp.get('/pending/students.pdf')
@role_required('dean')
def pending_students_pdf():
    return _dashboard_view(export='pdf')


@bp.get('/pending/students.xlsx')
@role_required('dean')
def pending_students_excel():
    return _dashboard_view(export='xlsx')


def _pending_report(progress, groups, *, export):
    from flask import send_file
    from io import BytesIO
    from . import reports
    from .progress_excel import pending_workbook
    selected = request.args.get('group')
    if selected is not None:
        if selected not in groups:
            abort(404)
        groups = {selected: groups[selected]}
    # Resolve only pending IDs, and only for the requested chart groups.
    sections = [item for group in groups.values() for item in group if item[-1]]
    ids = sorted({sid for *_, pending in sections for sid in pending})
    if not ids:
        abort(404)
    rolls = {}
    for offset in range(0, len(ids), 500):
        batch = ids[offset:offset + 500]
        ph = ','.join('?' * len(batch))
        for row in db.query(f"SELECT id, roll FROM users WHERE role='student' AND is_active=1 AND id IN ({ph})",
                            tuple(batch)):
            rolls[row['id']] = row['roll']
    phase = progress['phases'][progress['phase']]
    blocks = []
    for dept, sem, tt, deadline, pending in sorted(sections, key=lambda item: (item[0], item[1] or 0, item[2])):
        numbers = sorted(rolls[sid] for sid in pending if rolls.get(sid))
        if numbers:
            blocks.append(dict(department=dept, semester=sem, section=tt, phase=phase,
                               deadline_text=deadline, rolls=numbers))
    if not blocks:
        abort(404)
    if export == 'preview':
        filters = {key: request.args[key] for key in (
            'academic_year_id', 'semester_id', 'hod_id', 'form_id', 'branch_id',
            'pg_sem', 'pg_tt', 'pg_phase') if key in request.args}
        return dict(blocks=blocks, phase=phase, group=selected, filters=filters)
    if export == 'pdf':
        stream = BytesIO(reports.build_pending_sections_pdf(blocks))
        filename = 'pending-students.pdf'
    else:
        rows = [(b['department'], b['semester'], b['section'], phase, roll)
                for b in blocks for roll in b['rolls']]
        stream = pending_workbook(rows)
        filename = 'pending-students.xlsx'
    response = send_file(stream, as_attachment=True, download_name=filename)
    response.headers['Cache-Control'] = 'private, no-store'
    return response


def _dashboard_view(*, export=None):
    from .hod import _progress_request
    user = current_user()
    branches = _dean_branches(user)          # just the working department, if one is picked
    branch_ids = [b['id'] for b in branches]

    years = db.query('SELECT id, name, is_active FROM academic_years ORDER BY name DESC')
    semesters = db.query('SELECT id, number, label FROM semesters ORDER BY number')

    # Filters: a missing parameter means "default"; an empty one means "All".
    if 'academic_year_id' in request.args:
        ay_id = request.args.get('academic_year_id', type=int)
    else:
        active = [y for y in years if y['is_active']]
        ay_id = active[0]['id'] if active else None
    sem_id = request.args.get('semester_id', type=int)
    form_id = request.args.get('form_id', type=int)

    # Picker order: HOD, then Department, then Semester.
    hods = _band_hods(user, all_departments=True)
    hod_pick = next((h for h in hods if h['id'] == request.args.get('hod_id', type=int)), None)
    dept_choices = scoped_branches(user, all_departments=True)
    if hod_pick:
        dept_choices = [b for b in dept_choices if b['id'] in hod_pick['branch_ids']]
        branches = [b for b in branches if b['id'] in hod_pick['branch_ids']]
        branch_ids = [b['id'] for b in branches]
    semester_ids = _filter_semester_ids(branch_ids, hod_pick, ay_id)
    if hod_pick and len(semester_ids) == 1:
        sem_id = next(iter(semester_ids))
    elif sem_id not in semester_ids:
        sem_id = None
    semester_choices = [x for x in semesters if x['id'] in semester_ids]

    dash = None
    progress = progress_filters = None
    preview = not export and 'group' in request.args
    fragment = preview and request.headers.get('X-Pending-Panel') == '1'
    pending_groups = {} if preview or export in ('pdf', 'xlsx') else None
    progress_dept = request.args.get('branch_id', type=int)
    if branch_ids:
        dash = _dashboard_data(user, branches, ay_id, sem_id, form_id, hod=hod_pick, scope_only=bool(export or fragment))
    if dash:
        progress, progress_filters = _progress_request(
            user, dash['progress_branches'], progress_dept, form_scope=dash['progress_forms'],
            pending_groups=pending_groups,
            timetable_scope=(hod_pick['timetable_ids'] or None) if hod_pick else None)
        progress['semester_options'] = [s for s in progress['semester_options'] if s['id'] in semester_ids
                                        and (not sem_id or s['id'] == sem_id)]
    panel = None
    if preview:
        if not progress:
            abort(404)
        panel = _pending_report(progress, pending_groups, export='preview')
        if fragment:
            return render_template('dean_pending_students.html', **panel), {
                'Cache-Control': 'private, no-store'}
    if export:
        from flask import send_file
        from .progress_excel import workbook
        if not progress or not progress['detail']:
            abort(404)
        if pending_groups is not None:
            return _pending_report(progress, pending_groups, export=export)
        return send_file(workbook(progress['detail']), as_attachment=True,
                         download_name='feedback-progress.xlsx')
    if dash:
        if form_id and form_id not in {f['id'] for f in dash['form_options']}:
            form_id = None  # stale selection after changing year/semester

    # First login / nothing linked yet: guide the Dean to import their HODs.
    has_hods = bool(db.query('SELECT 1 FROM dean_hod_assignments WHERE dean_user_id=? LIMIT 1',
                             (user['id'],), one=True))

    recent = _managed_forms(user, dash['progress_branches'], year=ay_id, semester=sem_id,
                            hod=hod_pick, fid=form_id) if dash else []
    teachers = services.form_teachers_map([f['id'] for f in recent])
    for f in recent:
        f.update(teachers=teachers.get(f['id'], []), deadline_passed=services.deadline_passed(f))
    page = render_template(
        'dean_dashboard.html', recent_forms=recent, recent_filters=_recent_filters(),
        pending_panel=panel, user=user, branches=branches, dash=dash,
        progress=progress, progress_filters=progress_filters, branch_id=progress_dept,
        progress_context=dict(academic_year_id=ay_id or '', semester_id=sem_id,
                              hod_id=hod_pick['id'] if hod_pick else None),
        years=years, hods=hods, hod_pick=hod_pick, dept_choices=dept_choices,
        semester_choices=semester_choices, new_hod_count=len(_available_hods(user)),
        has_hods=has_hods,
        filters={'academic_year_id': ay_id, 'semester_id': sem_id, 'form_id': form_id})
    if preview:
        return page, {'Cache-Control': 'private, no-store'}
    return page


def _release_back():
    """Return to the Performance page when the button was used there."""
    back = request.form.get('back', '')
    if back.startswith(url_for('dean.performance') + '?'):
        return back
    return url_for('dean.publication', hod_id=request.form.get('hod_id', type=int))


def _phase_options(branch_ids):
    """Feedback phases with result-bearing forms, grouped by department."""
    options = {branch_id: [] for branch_id in branch_ids}
    if not branch_ids:
        return options
    placeholders = ','.join('?' * len(branch_ids))
    rows = db.query(
        f"""SELECT DISTINCT branch_id, phase FROM feedback_forms
            WHERE branch_id IN ({placeholders}) AND phase IN ('phase1','phase2')
              AND is_deleted=0 AND status IN ('open','closed','archived')
              AND NOT {lifecycle.archived_form_clause('feedback_forms')}
            ORDER BY branch_id, phase""",
        tuple(branch_ids))
    for row in rows:
        options[row['branch_id']].append(row['phase'])
    return options


def _open_form_counts(branch_ids):
    """{"branch:phase:semester": n} (and "branch:phase:" for the whole department)
    of forms still open.  Results can be published only once none are left."""
    counts = {}
    if not branch_ids:
        return counts
    placeholders = ','.join('?' * len(branch_ids))
    rows = db.query(
        f"""SELECT f.branch_id, f.phase, COALESCE(sm.number, f.snapshot_semester) AS sem,
                   COUNT(*) AS n
              FROM feedback_forms f LEFT JOIN semesters sm ON sm.id=f.semester_id
             WHERE f.branch_id IN ({placeholders}) AND f.phase IN ('phase1','phase2')
               AND f.is_deleted=0 AND f.status='open'
               AND NOT {lifecycle.archived_form_clause('f')}
             GROUP BY f.branch_id, f.phase, sem""", tuple(branch_ids))
    for r in rows:
        for key in (f"{r['branch_id']}:{r['phase']}:", f"{r['branch_id']}:{r['phase']}:{r['sem']}"):
            counts[key] = counts.get(key, 0) + r['n']
    return counts


def _still_open(branch_id, phase, semester=None):
    key = f"{branch_id}:{phase}:{'' if semester is None else semester}"
    return _open_form_counts([branch_id]).get(key, 0)


def _semester_options(branch_ids):
    """{branch_id: {semester_number: [phases]}} for result-bearing, non-archived forms."""
    options = {branch_id: {} for branch_id in branch_ids}
    if not branch_ids:
        return options
    placeholders = ','.join('?' * len(branch_ids))
    rows = db.query(
        f"""SELECT DISTINCT f.branch_id, f.phase,
                   COALESCE(sm.number, f.snapshot_semester) AS semester_number
              FROM feedback_forms f LEFT JOIN semesters sm ON sm.id=f.semester_id
             WHERE f.branch_id IN ({placeholders}) AND f.phase IN ('phase1','phase2')
               AND f.is_deleted=0 AND f.status IN ('open','closed','archived')
               AND NOT {lifecycle.archived_form_clause('f')}
             ORDER BY f.branch_id, semester_number, f.phase""",
        tuple(branch_ids))
    for row in rows:
        if row['semester_number'] is None:
            continue
        options[row['branch_id']].setdefault(row['semester_number'], []).append(row['phase'])
    return options


@bp.route('/publication/<int:branch_id>/<phase>/semester/<int:semester>/release',
          methods=['POST'])
@role_required('dean')
def release_semester_to_hod(branch_id, phase, semester):
    user = current_user()
    if phase not in ('phase1', 'phase2'):
        abort(404)
    branch = next((b for b in _dean_branches(user) if b['id'] == branch_id), None)
    if not branch:
        abort(403)
    if phase not in _semester_options([branch_id])[branch_id].get(semester, []):
        abort(404)
    label = f'{phase.replace("phase", "Phase ").capitalize()} (Semester {semester})'
    open_n = _still_open(branch_id, phase, semester)
    if open_n:
        flash(f'{label} cannot be published yet: {open_n} form(s) are still open. '
              'Close them first.', 'warning')
        return redirect(_release_back())
    if phase in hod_release.released_phase_map().get(branch_id, set()):
        flash(f'{label} is already covered by the whole-department release.', 'success')
        return redirect(_release_back())
    inserted = db.execute(
        """INSERT INTO dean_hod_semester_releases(
               branch_id, semester_number, phase, published_by, published_at)
           VALUES(?,?,?,?,?) ON CONFLICT(branch_id, semester_number, phase) DO NOTHING""",
        (branch_id, semester, phase, user['id'],
         datetime.now(timezone.utc).isoformat())).rowcount
    if inserted:
        sent, not_sent, eligible = _notify_hods_of_phase_release(user, branch, label)
        flash(f'{label} results published to the HOD.', 'success')
        if sent:
            flash(f'Automatic result notice emailed to {sent} HOD(s).', 'success')
        if not_sent:
            flash('Could not email these HODs (missing or invalid email, or mail error): '
                  + ', '.join(not_sent), 'warning')
        if not eligible:
            flash(f'No active HOD is assigned to {branch["code"]} to notify.', 'warning')
    else:
        flash(f'{label} results are already published to the HOD.', 'success')
    return redirect(_release_back())


@bp.route('/publication/<int:branch_id>/<phase>/semester/<int:semester>/unrelease',
          methods=['POST'])
@role_required('dean')
def unrelease_semester_from_hod(branch_id, phase, semester):
    if phase not in ('phase1', 'phase2'):
        abort(404)
    if branch_id not in {b['id'] for b in _dean_branches(current_user())}:
        abort(403)
    db.execute(
        """DELETE FROM dean_hod_semester_releases
           WHERE branch_id=? AND phase=? AND semester_number=?""",
        (branch_id, phase, semester))
    flash(f'{phase.replace("phase", "Phase ").capitalize()} (Semester {semester}) results '
          'unpublished. The HOD can no longer see them.', 'success')
    return redirect(_release_back())


def _notify_hods_of_phase_release(user, branch, phase_label):
    from . import mailer

    hods = _dean_hods(user, [branch['id']])
    branch_hod_ids = {
        row['hod'] for row in db.query(
            """SELECT hod_user_id AS hod FROM hod_allocations WHERE branch_id=?
               UNION SELECT user_id AS hod FROM user_department_scopes WHERE branch_id=?""",
            (branch['id'], branch['id']))
    }
    hods = [hod for hod in hods if hod['id'] in branch_hod_ids]
    if not hods:
        return 0, [], 0

    link = url_for('hod.results', _external=True, branch_id=branch['id'])
    dean_name = dict(user).get('name') or 'Dean'
    subject = f'{phase_label} teacher feedback results published — {branch["code"]}'
    sent, not_sent = 0, []
    for hod in hods:
        account = db.query(
            "SELECT email FROM users WHERE id=? AND role='hod' AND is_active=1",
            (hod['id'],), one=True)
        recipient = ((account['email'] if account else '') or '').strip()
        body = (
            f"Dear {hod['name']},\n\n"
            f"{phase_label} teacher feedback results for {branch['code']} — "
            f"{branch['name']} have been published by {dean_name} and are now available "
            "in the HOD portal.")
        if not mailer.is_valid_email(recipient):
            not_sent.append(hod['name'])
            continue
        html = mailer.notice_html(subject, body, link, 'Open HOD results')
        body += f"\n\nReview the results: {link}\n\nThanks & Regards,"
        try:
            delivered = mailer.send_dean_email(recipient, subject, body, html)
        except Exception:
            delivered = False
        if delivered:
            sent += 1
        else:
            not_sent.append(hod['name'])
    return sent, not_sent, len(hods)


@bp.route('/publication/<int:branch_id>/<phase>/unrelease', methods=['POST'])
@role_required('dean')
def unrelease_phase_from_hod(branch_id, phase):
    if phase not in ('phase1', 'phase2'):
        abort(404)
    if branch_id not in {b['id'] for b in _dean_branches(current_user())}:
        abort(403)
    db.execute('DELETE FROM dean_hod_phase_releases WHERE branch_id=? AND phase=?',
               (branch_id, phase))
    flash(f'{phase.replace("phase", "Phase ").capitalize()} results unpublished. '
          'The HOD can no longer see them.', 'success')
    return redirect(_release_back())


@bp.route('/publication')
@role_required('dean')
def publication():
    user = current_user()
    branches = _dean_branches(user)
    hods = [h for h in _hod_choices(user, [b['id'] for b in branches]) if h['branches']]
    hod_id = request.args.get('hod_id', type=int)
    selected = next((h for h in hods if h['id'] == hod_id), None)
    if not selected:
        return render_template('dean_publication.html', hods=hods, selected=None)
    branches = [b for b in branches if b['id'] in selected['branches']]
    branch_ids = [b['id'] for b in branches]
    return render_template('dean_publication.html',
                           branches=branches, hods=hods, selected=selected,
                           semester_options=_semester_options(branch_ids),
                           open_counts=_open_form_counts(branch_ids),
                           released_phases=hod_release.released_phase_map())


@bp.route('/analytics')
@role_required('dean')
def analytics():
    user = current_user()
    branches = _dean_branches(user)
    branch_ids = [b['id'] for b in branches]
    # Real aggregates only — no fabricated scores.
    dept_stats = []
    if branch_ids:
        ph = ','.join('?' * len(branch_ids))
        dept_stats = db.query(
            f"""SELECT b.code, b.name,
                       COUNT(DISTINCT f.id) AS form_count,
                       SUM(CASE WHEN f.category='main' THEN 1 ELSE 0 END) AS main_forms,
                       SUM(CASE WHEN f.category='second' THEN 1 ELSE 0 END) AS second_forms,
                       (SELECT COUNT(*) FROM submissions s
                        JOIN feedback_forms ff ON ff.id=s.form_id
                        WHERE ff.branch_id=b.id AND ff.is_deleted=0) AS response_count
                FROM branches b
                LEFT JOIN feedback_forms f ON f.branch_id=b.id AND f.is_deleted=0
                  AND f.status IN ('open','closed','archived')
                WHERE b.id IN ({ph})
                GROUP BY b.id, b.code, b.name
                ORDER BY b.code""",
            tuple(branch_ids))
    return render_template('dean_analytics.html', dept_stats=dept_stats,
                           branches=branches)


@bp.route('/historical')
@role_required('dean')
def historical():
    """Faculty results term by term within the Dean's scope (archived semesters are hidden)."""
    from . import analytics
    user = current_user()
    branches = _dean_branches(user)
    branch_ids = [b['id'] for b in branches]
    args = analytics.history_args(request.args)
    args['term_status'] = 'active'      # archived semesters never reach the Dean
    branch_id = request.args.get('branch_id', type=int)
    scope_ids = [branch_id] if branch_id in branch_ids else branch_ids
    profiles = analytics.term_history(scope_ids, **args)
    return render_template(
        'dean_historical.html', user=user, branches=branches, profiles=profiles,
        years=db.query('SELECT id, name FROM academic_years ORDER BY name DESC'),
        semesters=db.query('SELECT id, number FROM semesters ORDER BY number'),
        options=analytics.history_filter_options(scope_ids), args=args,
        branch_id=branch_id if branch_id in branch_ids else None)


# --------------------------------------------------------------------------- #
# First-login onboarding: verify official email
# --------------------------------------------------------------------------- #
@bp.route('/onboarding', methods=['GET', 'POST'])
@role_required('dean')
def onboarding():
    from . import verification, mailer

    user = current_user()
    if user['onboarding_complete']:
        return redirect(url_for('dean.dashboard'))
    # A Dean returning from the old HOD-selection screen already verified email.
    session.pop('dean_onboard_staging', None)
    if user['email_verified']:
        db.execute('UPDATE users SET onboarding_complete=1 WHERE id=?', (user['id'],))
        audit('dean.onboarding_complete', 'users', user['id'])
        return redirect(url_for('dean.dashboard'))

    step = 'verify' if request.args.get('step') == 'verify' else 'email'
    sent_to = (session.get('dean_onboard_email') or user.get('email') or '').strip()   # where the code went
    if request.method == 'POST':
        action = request.form.get('action') or ''
        if action == 'send_code':
            # The address on record is fixed; it can only be typed when none is on file.
            email = ((user.get('email') or '').strip() or request.form.get('email') or '').strip().lower()
            if not email or '@' not in email:
                flash('Enter a valid official email.', 'error')
            else:
                try:
                    code = verification.issue(user['id'], 'verify_email', email)
                    subj, body, html = mailer.code_email(code, 'verify_email', 10)
                    mailer.send_email(email, subj, body, html)
                    flash('Verification code sent.', 'success')
                    step = 'verify'
                    sent_to = email
                    session['dean_onboard_email'] = email
                except verification.Cooldown as cd:
                    flash(f'Wait {cd.seconds}s before resending.', 'error')
                except Exception:
                    flash('Could not send code.', 'error')
        elif action == 'verify_code':
            verified = verification.check(user['id'], 'verify_email',
                                          (request.form.get('code') or '').strip())
            if verified:
                db.execute('UPDATE users SET email_verified=1, email=?, onboarding_complete=1 '
                           'WHERE id=?', (verified, user['id']))
                audit('dean.email_verified', 'users', user['id'])
                audit('dean.onboarding_complete', 'users', user['id'])
                flash('Email verified. Now choose a new password to replace the temporary one.'
                      if user['must_change_password'] else
                      'Email verified. You can now add your HODs from My HODs.', 'success')
                return redirect(url_for('dean.dashboard'))
            flash('Invalid or expired code.', 'error')
            step = 'verify'

    return render_template('dean_onboarding.html', step=step, user=user, sent_to=sent_to)


# ---------------------------------------------------------------------------
# My HODs: Dean manages HOD assignments after onboarding
# ---------------------------------------------------------------------------
def _hod_departments(hod_id):
    rows = db.query(
        """SELECT DISTINCT b.code FROM department_labels b
           WHERE b.id IN (SELECT branch_id FROM hod_allocations WHERE hod_user_id=?)
              OR b.id IN (SELECT branch_id FROM user_department_scopes WHERE user_id=?)
           ORDER BY b.code""", (hod_id, hod_id))
    return ', '.join(r['code'] for r in rows)


def _assigned_hods(user):
    rows = db.query(
        """SELECT u.id, u.name, u.emp_code, u.email, u.onboarding_complete, u.must_change_password, u.designation
           FROM dean_hod_assignments dha
           JOIN users u ON u.id = dha.hod_user_id
           WHERE dha.dean_user_id=? AND u.role='hod' AND u.is_active=1
             AND NOT EXISTS (
                 SELECT 1 FROM dean_hod_exclusions e
                 JOIN users excluded_hod ON excluded_hod.id=e.hod_user_id
                 WHERE e.dean_user_id=dha.dean_user_id
                   AND (e.hod_user_id=u.id OR (
                       NULLIF(TRIM(excluded_hod.emp_code),'') IS NOT NULL
                       AND UPPER(TRIM(excluded_hod.emp_code))=UPPER(TRIM(u.emp_code))))
             )
           ORDER BY u.name""", (user['id'],))
    rows = _limit_hods_to_working_dept(user, [dict(r) for r in rows])
    for r in rows:
        r['departments'] = _hod_departments(r['id'])
    return rows


def _available_hods(user, with_departments=False):
    """Active HODs that are not yet linked to this Dean (e.g. newly created)."""
    rows = db.query(
        """SELECT u.id, u.name, u.emp_code, u.email, u.onboarding_complete
           FROM users u
           WHERE u.role='hod' AND u.is_active=1
             AND NOT EXISTS (SELECT 1 FROM department_years y WHERE y.hod_id=u.id
                             AND (y.dean_id IS NULL OR y.dean_id<>?))
             AND (
                 NOT EXISTS (SELECT 1 FROM dean_hod_assignments dha
                             WHERE dha.dean_user_id=? AND dha.hod_user_id=u.id)
                 OR EXISTS (
                     SELECT 1 FROM dean_hod_exclusions e
                     JOIN users excluded_hod ON excluded_hod.id=e.hod_user_id
                     WHERE e.dean_user_id=? AND (e.hod_user_id=u.id OR (
                         NULLIF(TRIM(excluded_hod.emp_code),'') IS NOT NULL
                         AND UPPER(TRIM(excluded_hod.emp_code))=UPPER(TRIM(u.emp_code))))
                 ))
           ORDER BY u.name""", (user['id'], user['id'], user['id']))
    if with_departments:
        rows = [dict(r) for r in rows]
        for r in rows:
            r['departments'] = _hod_departments(r['id'])
    return rows


def _clear_hod_exclusions(conn, dean_id, hod_id):
    conn.execute(
        """DELETE FROM dean_hod_exclusions
           WHERE dean_user_id=? AND hod_user_id IN (
               SELECT candidate.id FROM users candidate
               JOIN users target ON target.id=?
               WHERE candidate.role='hod' AND (
                   candidate.id=target.id OR (
                       NULLIF(TRIM(target.emp_code),'') IS NOT NULL
                       AND UPPER(TRIM(candidate.emp_code))=UPPER(TRIM(target.emp_code))
                   )
               )
           )""", (dean_id, hod_id))


def _importable_branches(user):
    """{code: id} of the departments this Dean may create or remove HODs in."""
    rows = list(_dean_branches(user, all_departments=True)) + db.query(
        'SELECT b.id, b.code FROM user_department_scopes s '
        'JOIN department_labels b ON b.id = s.branch_id WHERE s.user_id=?', (user['id'],))
    return {r['code'].upper(): r['id'] for r in rows}


@bp.route('/hods/template.csv')
@role_required('dean')
def hod_template():
    user = current_user()
    if user['school_code']:
        # School Deans may name any department; new ones are created under their school.
        body = ('employee_id,full_name,official_email,designation,department_codes,'
                'department_names,active,allowed_years\n'
                'EMP001,Example HOD Name,hod.example@college.edu,Head of Department,'
                'CSE,Computer Science and Engineering,1,1|2|3|4\n')
    else:
        codes = sorted(_importable_branches(user))
        body = ('employee_id,full_name,official_email,designation,department_codes,active\n'
                'EMP001,Example HOD Name,hod.example@college.edu,Head of Department,'
                f'{codes[0] if codes else "CSE"},1\n')
    return Response(body, mimetype='text/csv', headers={
        'Content-Disposition': 'attachment; filename=hod_import_template.csv'})


def _removed_hod_finder(user):
    """emp_code -> id of a HOD THIS Dean removed earlier (and has not re-linked), else None."""
    def find(emp):
        row = db.query(
            """SELECT u.id FROM users u
               JOIN dean_hod_exclusions e ON e.hod_user_id=u.id AND e.dean_user_id=?
               WHERE u.role='hod' AND UPPER(TRIM(u.emp_code))=UPPER(TRIM(?))
                 AND NOT EXISTS (SELECT 1 FROM dean_hod_assignments d
                                 WHERE d.dean_user_id=? AND d.hod_user_id=u.id)
               ORDER BY u.id LIMIT 1""", (user['id'], emp, user['id']), one=True)
        return row['id'] if row else None
    return find


@bp.route('/hods/import', methods=['POST'])
@role_required('dean')
def import_hods():
    from .admin import run_account_import
    user = current_user()

    def link(conn, hod_id):
        _clear_hod_exclusions(conn, user['id'], hod_id)
        conn.execute('INSERT INTO dean_hod_assignments(dean_user_id, hod_user_id, created_by) '
                     'VALUES(?,?,?)', (user['id'], hod_id, user['id']))

    school = ({'code': user['school_code'], 'name': user['school_name'], 'dean_id': user['id']}
              if user['school_code'] else None)
    return run_account_import('hod', _importable_branches(user), url_for('dean.my_hods'),
                              'dean_hod_creds', after_create=link, school=school,
                              reuse_existing=_removed_hod_finder(user))


@bp.route('/hods/add-one', methods=['POST'])
@role_required('dean')
def add_one_hod():
    """Add a single HOD from the form. Uses the same checks as the CSV import."""
    import csv
    import io
    from .admin import run_account_import
    user = current_user()

    def link(conn, hod_id):
        _clear_hod_exclusions(conn, user['id'], hod_id)
        conn.execute('INSERT INTO dean_hod_assignments(dean_user_id, hod_user_id, created_by) '
                     'VALUES(?,?,?)', (user['id'], hod_id, user['id']))

    fields = ['employee_id', 'full_name', 'official_email', 'designation',
              'department_codes', 'department_names', 'active', 'allowed_years']
    values = {k: (request.form.get(k) or '').strip() for k in fields}
    row_years = request.form.getlist('department_years')   # one entry per department row
    values['allowed_years'] = '|'.join(request.form.getlist('allowed_years'))
    # Keep optional names aligned with their codes, including unnamed middle rows.
    codes = request.form.getlist('department_codes')
    names = request.form.getlist('department_names')
    departments = {}
    per_code_years = {}
    for index, raw_codes in enumerate(codes):
        row_codes = [c.strip().upper() for c in re.split(r'[,|]', raw_codes) if c.strip()]
        raw_names = names[index] if index < len(names) else ''
        row_names = [name.strip() for name in raw_names.split('|')]
        if not row_codes or (len(row_names) > 1 and len(row_names) != len(row_codes)):
            flash('Enter a code for each department and check that the names match the codes.', 'error')
            return redirect(url_for('dean.my_hods'))
        for position, code in enumerate(row_codes):
            name = row_names[position] if position < len(row_names) else ''
            if code in departments and name and departments[code] and name != departments[code]:
                flash(f'Enter only one name for department {code}.', 'error')
                return redirect(url_for('dean.my_hods'))
            departments[code] = name or departments.get(code, '')
            if index < len(row_years) and row_years[index].strip():
                per_code_years[code] = row_years[index].strip()
    if per_code_years:
        values['allowed_years'] = ';'.join(f'{c}:{y}' for c, y in per_code_years.items())
    values['department_codes'] = '|'.join(departments)
    values['department_names'] = '|'.join(departments.values())
    if not values['active']:
        values['active'] = '1'
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fields)
    writer.writeheader()
    writer.writerow(values)

    school = ({'code': user['school_code'], 'name': user['school_name'], 'dean_id': user['id']}
              if user['school_code'] else None)
    return run_account_import('hod', _importable_branches(user), url_for('dean.my_hods'),
                              'dean_hod_creds', after_create=link, school=school,
                              csv_text=buf.getvalue(),
                              reuse_existing=_removed_hod_finder(user))


@bp.route('/hods/<int:hod_id>/edit', methods=['POST'])
@role_required('dean')
def edit_hod(hod_id):
    """Edit the details of an HOD on this Dean's list (departments: this Dean's own only)."""
    from .admin import update_hod_details
    user = current_user()
    if hod_id not in {h['id'] for h in _assigned_hods(user)}:
        abort(404)
    return update_hod_details(hod_id, request.form, _importable_branches(user),
                              url_for('dean.my_hods'))


@bp.route('/hods/<int:hod_id>/remove', methods=['POST'])
@role_required('dean')
def remove_hod(hod_id):
    """Delete an exclusive HOD account, or unlink a shared one."""
    from .admin import _delete_staff_account
    user = current_user()
    if hod_id not in {h['id'] for h in _assigned_hods(user)}:
        abort(404)
    hod = db.query('SELECT name, emp_code FROM users WHERE id=? AND role=\'hod\'',
                   (hod_id,), one=True)
    typed = (request.form.get('confirm_name') or '').strip().lower()
    if not hod or typed != (hod['name'] or '').strip().lower():
        flash('The name did not match. The HOD was not removed.', 'error')
        return redirect(url_for('dean.my_hods'))
    removed_hod_ids = [hod_id]
    if hod['emp_code']:
        removed_hod_ids = [r['id'] for r in db.query(
            """SELECT id FROM users
               WHERE role='hod' AND UPPER(TRIM(emp_code))=UPPER(TRIM(?))""",
            (hod['emp_code'],))]
    if hod_id not in removed_hod_ids:
        removed_hod_ids.append(hod_id)
    conn = db.get_db()
    exclusions = [(user['id'], removed_id) for removed_id in removed_hod_ids]
    try:
        # Lock the account before checking for other owners and deleting links.
        lock = ' FOR UPDATE' if db.using_postgres() else ''
        current = conn.execute("SELECT name, emp_code FROM users WHERE id=? AND role='hod' "
                               "AND is_active=1" + lock, (hod_id,)).fetchone()
        if (not current or current['name'] != hod['name'] or current['emp_code'] != hod['emp_code']
                or hod_id not in {h['id'] for h in _assigned_hods(user)}):
            conn.rollback()
            return redirect(url_for('dean.my_hods'))
        # Linking an existing HOD can itself expand dashboard scope. Only direct
        # department grants establish authority to permanently delete a login.
        mine = {r['branch_id'] for r in db.query(
            'SELECT branch_id FROM user_department_scopes WHERE user_id=?', (user['id'],))}
        theirs = {r['branch_id'] for r in db.query(
            'SELECT branch_id FROM user_department_scopes WHERE user_id=? '
            'UNION SELECT branch_id FROM hod_allocations WHERE hod_user_id=?', (hod_id, hod_id))}
        shared = db.query('SELECT 1 FROM dean_hod_assignments WHERE hod_user_id=? AND dean_user_id<>?',
                          (hod_id, user['id']), one=True)
        exclusive = not shared and bool(theirs) and theirs <= mine
        conn.executemany('DELETE FROM dean_hod_assignments '
                         'WHERE dean_user_id=? AND hod_user_id=?', exclusions)
        conn.executemany(
            """INSERT INTO dean_hod_exclusions(dean_user_id, hod_user_id)
               VALUES(?,?)
               ON CONFLICT(dean_user_id, hod_user_id)
               DO UPDATE SET removed_at=CURRENT_TIMESTAMP""",
            exclusions)
        if exclusive:
            _delete_staff_account(conn, hod_id)
        conn.commit()
    except Exception:
        conn.rollback()
        current_app.logger.exception('HOD removal failed for account %s', hod_id)
        flash('Removal failed. No changes were saved. Contact the administrator.', 'error')
        return redirect(url_for('dean.my_hods'))
    if exclusive:
        flash('HOD account deleted. You can import the employee ID again.', 'success')
    else:
        flash('HOD unlinked from your list. The account remains active outside your direct scope or is shared.', 'success')
    audit('dean.hod_removed', 'users', hod_id,
          'Exclusive HOD account deleted' if exclusive else 'Shared HOD unlinked')
    return redirect(url_for('dean.my_hods'))


@bp.post('/hods/<int:hod_id>/years/<int:branch_id>')
@role_required('dean')
def set_hod_years(hod_id, branch_id):
    from . import department_years
    user = current_user()
    if (not user['school_code'] or hod_id not in {h['id'] for h in _assigned_hods(user)}
            or branch_id not in _importable_branches(user).values()):
        abort(403)
    conn = db.get_db()
    try:
        years = department_years.parse('|'.join(request.form.getlist('allowed_years')))
        department_years.configure(conn, user['id'], hod_id, branch_id, years)
        conn.commit()
    except ValueError as exc:
        conn.rollback()
        flash(str(exc), 'error')
    else:
        audit('dean.hod_years', 'users', hod_id, f'Branch {branch_id}, years {years}')
        flash('Study years saved. Archived feedback stays with its original department.', 'success')
    return redirect(url_for('dean.my_hods'))


@bp.route('/hods', methods=['GET', 'POST'])
@role_required('dean')
def my_hods():
    user = current_user()
    if request.method == 'POST':
        allowed = {h['id'] for h in _available_hods(user)}
        chosen = [i for i in request.form.getlist('hod_id', type=int) if i in allowed]
        if not chosen:
            flash('Select at least one HOD to add.', 'error')
        else:
            for hid in chosen:
                _clear_hod_exclusions(db.get_db(), user['id'], hid)
                db.execute(
                    """INSERT INTO dean_hod_assignments
                       (dean_user_id, hod_user_id, created_by)
                       VALUES(?,?,?)
                       ON CONFLICT(dean_user_id, hod_user_id) DO NOTHING""",
                    (user['id'], hid, user['id']))
            audit('dean.hods_added', 'users', user['id'], f'{len(chosen)} HODs')
            flash(f'{len(chosen)} HOD(s) added to your scope.', 'success')
        return redirect(url_for('dean.my_hods'))
    from . import department_years
    assigned = _assigned_hods(user)
    if user['school_code']:
        for h in assigned:
            h['year_scopes'] = department_years.describe(db.query(
                'SELECT b.id, b.code FROM branches b JOIN user_department_scopes s '
                'ON s.branch_id=b.id WHERE s.user_id=? ORDER BY b.code', (h['id'],)))
    from .department_years import MAX_STUDY_YEARS
    return render_template('dean_hods.html', user=user, max_study_years=MAX_STUDY_YEARS,
                           import_creds=session.pop('dean_hod_creds', None),
                           codes=sorted(_importable_branches(user)),
                           school=({'code': user['school_code'], 'name': user['school_name']}
                                   if user['school_code'] else None),
                           assigned=assigned,
                           available=_available_hods(user, with_departments=True))


# ---------------------------------------------------------------------------
# Change 12: Improvement Action Tracker + Faculty Performance (Dean)
# ---------------------------------------------------------------------------

@bp.route('/actions')
@role_required('dean')
def actions():
    user = current_user()
    branches = _dean_branches(user)
    branch_ids = [b['id'] for b in branches]
    rows = []
    if branch_ids:
        ph = ','.join('?' * len(branch_ids))
        rows = db.query(
            f"""SELECT ia.*, b.code AS branch_code, b.name AS branch_name,
                       tu.name AS teacher_name, tu.emp_code AS teacher_emp_code,
                       cu.name AS creator_name
                FROM improvement_actions ia
                LEFT JOIN department_labels b ON b.id = ia.branch_id
                LEFT JOIN users tu ON tu.id = ia.teacher_user_id
                LEFT JOIN users cu ON cu.id = ia.created_by
                WHERE ia.branch_id IN ({ph}) OR ia.branch_id IS NULL
                ORDER BY
                  CASE ia.status
                    WHEN 'in_progress' THEN 0
                    WHEN 'planned' THEN 1
                    WHEN 'completed' THEN 2
                    ELSE 3 END,
                  ia.due_date IS NULL, ia.due_date""",
            tuple(branch_ids))
    from datetime import date
    new_ids = set()
    for part in (request.args.get('new') or '').split(',')[:30]:
        if part.strip().isdigit():
            new_ids.add(int(part))
    dept = dean_working_department(user)
    terms, term, checks = dean_requests.report(
        user['id'], _dean_hods(user, branch_ids), request.args.get('term'),
        dept['id'] if dept else None)
    departments = {row['branch_id']: row['department'] for row in checks}
    selected_department = request.args.get('department', type=int)
    if selected_department in departments:
        checks = [row for row in checks if row['branch_id'] == selected_department]
    return render_template('dean_actions.html', departments=departments,
                           selected_department=selected_department, user=user, branches=branches, rows=rows,
                           terms=terms, term=term, checks=checks,
                           now_iso=date.today().isoformat(), new_ids=new_ids)


# --------------------------------------------------------------------------- #
# Bulk "feedback review" request: the Dean filters teachers by score band,
# ticks the ones he is not happy with and writes ONE letter.  An action is
# created per teacher and sent to that teacher's HOD, who checks it and replies
# with the improvement taken / planned.
# --------------------------------------------------------------------------- #
DEFAULT_REVIEW_MESSAGE = (
    "Dear {hod},\n\nI have reviewed the student feedback for {name} ({subject}). "
    "The score is {score}%, which is below what I expect.\n\n"
    "Please meet the teacher, check the feedback and the student comments, and reply "
    "to me with the improvement you will make.\n\nRegards,\n{dean}\nDean")


def _bulk_rows(user, band_key, filters):
    """Teacher rows for the bulk page: the chosen band, or everyone (lowest score first)."""
    bands, branches, hods = _dean_band_data(
        user, filters['branch_id'], filters['hod_id'],
        filters['academic_year_id'], filters['semester_id'], filters['category'])
    if band_key and band_key in {b['key'] for b in bands}:
        rows = next(b for b in bands if b['key'] == band_key)['rows']
    else:
        rows = sorted((r for b in bands for r in b['rows']), key=lambda r: r['overall_score'])
    return bands, branches, hods, rows


def _row_hod(row, hod_list, choices):
    """The HOD that owns this teacher's form: timetable-aware (two HODs can share a
    department and semester); HODs with an explicit allocation win over the
    department-scope fallback."""
    for h in sorted(hod_list, key=lambda h: h['whole_dept']):
        if _hod_owns(h, row):
            return h['id'], h['name']
    cands = [h for h in choices if row.get('branch_id') in h['branches']]
    if len(cands) == 1:
        return cands[0]['id'], cands[0]['name']
    return None, None


def _review_subject(r):
    return ' '.join(x for x in (r.get('subject_code'), r.get('subject_name')) if x) or 'your subject'


def _review_details(r):
    """Fact block appended to every review action (same lines the bulk flow always used)."""
    name = r.get('teacher_name') or 'Faculty'
    details = [f'Teacher: {name} ({r.get("teacher_emp_code") or "-"})',
               f'Subject: {_review_subject(r)}', f'Score: {r["overall_score"]:.1f} / 100',
               f'Responses: {r.get("valid_responses") or r.get("response_count") or 0}']
    low = sorted((c for c in (r.get('criteria') or []) if c.get('score') is not None),
                 key=lambda c: c['score'])[:3]
    if low:
        details.append('Lowest-rated areas: ' + '; '.join(
            f'{c["text"]} ({c["score"]:.1f})' for c in low))
    return details


def _insert_review_action(user, r, owner_id, owner_name, priority, due, letter, log_note, now=None):
    """Create ONE improvement action for a teacher's form (caller commits). Returns its id.

    The single place that writes a Dean 'feedback review' action: used by the bulk
    review requests, the band e-mail and the e-mail-the-HOD flow."""
    from datetime import datetime
    now = now or datetime.utcnow().isoformat(timespec='seconds')
    name = r.get('teacher_name') or 'Faculty'
    aid = db.insert_id(
        """INSERT INTO improvement_actions
           (branch_id, title, description, status, priority, owner_user_id, owner_name,
            due_date, created_by, created_at, updated_at, teacher_user_id, form_id)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (r.get('branch_id'), f'Feedback review: {name} - {_review_subject(r)}'[:200],
         (letter + '\n\n--- Details ---\n' + '\n'.join(_review_details(r)))[:4000],
         'planned', priority, owner_id, owner_name, due, user['id'], now, now,
         r.get('teacher_user_id'), r.get('form_id')))
    db.get_db().execute(
        """INSERT INTO improvement_action_log
           (action_id, actor_user_id, note, old_status, new_status) VALUES(?,?,?,?,?)""",
        (aid, user['id'], log_note, None, 'planned'))
    return aid


def _open_action_keys():
    """(teacher_user_id, form_id) pairs that already have an open (planned / in progress) action."""
    return {(a['teacher_user_id'], a['form_id']) for a in db.query(
        "SELECT teacher_user_id, form_id FROM improvement_actions "
        "WHERE teacher_user_id IS NOT NULL AND status IN ('planned','in_progress')")}



@bp.route('/actions/bulk')
@role_required('dean')
def actions_bulk():
    from . import mailer
    user = current_user()
    ay, sem, br, hod, category = _band_filters_from(request.args)
    band_key = (request.args.get('band') or '').strip()
    filters = {'academic_year_id': ay, 'semester_id': sem, 'branch_id': br, 'hod_id': hod, 'category': category}
    bands, branches, hods, rows = _bulk_rows(user, band_key, filters)
    if br not in [b['id'] for b in branches]:
        filters['branch_id'] = None
    if hod not in [h['id'] for h in hods]:
        filters['hod_id'] = None
    ids = sorted({r['teacher_user_id'] for r in rows if r.get('teacher_user_id')})
    open_pairs = set()
    if ids:
        for a in db.query(
                f"""SELECT teacher_user_id, form_id FROM improvement_actions
                    WHERE teacher_user_id IN ({_in_clause(ids)})
                      AND status IN ('planned','in_progress')""", tuple(ids)):
            open_pairs.add((a['teacher_user_id'], a['form_id']))
    for r in rows:
        r['open_action'] = (r.get('teacher_user_id'), r.get('form_id')) in open_pairs
    years = db.query('SELECT id, name FROM academic_years ORDER BY name DESC')
    active_ids = _filter_semester_ids([b['id'] for b in branches], None, None)   # archived terms are not offered
    semesters = [s for s in db.query('SELECT id, number FROM semesters ORDER BY number')
                 if s['id'] in active_ids]
    return render_template(
        'dean_actions_bulk.html', user=user, branches=branches, hods=hods, years=years,
        semesters=semesters, bands=bands, rows=rows, band_key=band_key, filters=filters,
        default_message=DEFAULT_REVIEW_MESSAGE, mail_ready=mailer.is_configured())


@bp.route('/actions/bulk/create', methods=['POST'])
@role_required('dean')
def actions_bulk_create():
    from datetime import datetime
    from . import mailer
    from html import escape
    user = current_user()
    f = request.form
    ay, sem, br, hod, category = _band_filters_from(f)
    band_key = (f.get('band') or '').strip()
    filters = {'academic_year_id': ay, 'semester_id': sem, 'branch_id': br, 'hod_id': hod, 'category': category}
    back = url_for('dean.actions_bulk', band=band_key, **{k: v for k, v in filters.items() if v})
    picked = set()
    for v in f.getlist('pick'):
        try:
            t, fm = v.split(':')
            picked.add((int(t), int(fm)))
        except ValueError:
            pass
    if not picked:
        flash('Tick at least one teacher.', 'error')
        return redirect(back)
    if len(picked) > 100:
        flash('Please select at most 100 teachers at a time.', 'error')
        return redirect(back)
    template = (f.get('message') or '').strip()[:4000] or DEFAULT_REVIEW_MESSAGE
    priority = f.get('priority') if f.get('priority') in ('low', 'medium', 'high', 'critical') else 'high'
    due = (f.get('due_date') or '').strip() or None
    _bands, branches, _hods, rows = _bulk_rows(user, band_key, filters)
    branch_ids = [b['id'] for b in branches]
    choices = _hod_choices(user, branch_ids)
    dean_name = dict(user).get('name') or 'Dean'
    existing = _open_action_keys()
    now = datetime.utcnow().isoformat(timespec='seconds')
    created, dup, no_hod = 0, 0, 0
    per_hod = {}
    for r in rows:
        key = (r.get('teacher_user_id'), r.get('form_id'))
        if key not in picked:
            continue
        if key in existing:
            dup += 1
            continue
        owner_id, owner_name = _row_hod(r, _hods, choices)
        if not owner_id:
            no_hod += 1
            continue
        subject = ' '.join(x for x in (r.get('subject_code'), r.get('subject_name')) if x) or 'your subject'
        name = r.get('teacher_name') or 'Faculty'
        score = f"{r['overall_score']:.1f}"
        letter = template
        for k, v in {'{hod}': owner_name, '{name}': name, '{score}': score,
                     '{subject}': subject, '{dean}': dean_name}.items():
            letter = letter.replace(k, v)
        _insert_review_action(user, r, owner_id, owner_name, priority, due, letter,
                              f'Review request sent to {owner_name}', now)
        existing.add(key)
        created += 1
        per_hod.setdefault(owner_id, []).append((name, subject, score))
    db.get_db().commit()
    mailed = 0
    if per_hod:
        link = url_for('hod.my_actions', _external=True)
        for oid, items in per_hod.items():
            u = db.query('SELECT name, email FROM users WHERE id=?', (oid,), one=True)
            to = ((u['email'] if u else '') or '').strip()
            if not mailer.is_valid_email(to):
                continue
            lines = '\n'.join(f'  - {n} ({s}): {sc}%' for n, s, sc in items)
            text = (f"Dear {u['name'] or 'HOD'},\n\n{dean_name} has sent you {len(items)} "
                    f"feedback review request(s):\n{lines}\n\nPlease check each one and reply "
                    f"with the improvement:\n{link}\n\nAditya University - Faculty Feedback")
            html = mailer.card(
                'New feedback review requests',
                mailer.para(f"Dear {escape(u['name'] or 'HOD')},")
                + mailer.para(f'{escape(dean_name)} has sent you {len(items)} feedback review request(s):')
                + mailer.details_box([(n, f'{s}: {sc}%') for n, s, sc in items])
                + mailer.para('Please check each one and reply with the improvement.')
                + mailer.button(link, 'Open the requests'))
            try:
                if mailer.send_dean_email(to, f'{len(items)} feedback review request(s) from the Dean',
                                     text, html):
                    mailed += 1
            except Exception:
                pass
    audit('dean.actions.bulk', 'improvement_actions', 0,
          f'Created {created}, duplicates {dup}, no HOD {no_hod}, HODs emailed {mailed}')
    if created:
        flash(f'{created} request(s) sent to the HOD(s)' +
              (f'; {mailed} HOD(s) emailed.' if mailed else '.'), 'success')
    if dup:
        flash(f'{dup} teacher(s) skipped: an open action already exists.', 'warning')
    if no_hod:
        flash(f'{no_hod} teacher(s) skipped: no HOD found for their department.', 'warning')
    return redirect(url_for('dean.actions') if created else back)


def _hod_branch_map(hod_ids, branch_ids):
    """hod_user_id -> set of branch ids (allocations + explicit scopes)."""
    out = {h: set() for h in hod_ids}
    if not hod_ids or not branch_ids:
        return out
    hph, bph = _in_clause(hod_ids), _in_clause(branch_ids)
    args = tuple(hod_ids) + tuple(branch_ids)
    for r in db.query(
            f"""SELECT DISTINCT hod_user_id AS uid, branch_id FROM hod_allocations
                WHERE hod_user_id IN ({hph}) AND branch_id IN ({bph})""", args):
        out[r['uid']].add(r['branch_id'])
    for r in db.query(
            f"""SELECT DISTINCT user_id AS uid, branch_id FROM user_department_scopes
                WHERE user_id IN ({hph}) AND branch_id IN ({bph})""", args):
        out[r['uid']].add(r['branch_id'])
    return out


def _hod_choices(user, branch_ids):
    """HODs a Dean may assign actions to, with the departments each one covers."""
    hods = _dean_hods(user, branch_ids)
    bmap = _hod_branch_map([h['id'] for h in hods], branch_ids)
    return [{'id': h['id'], 'name': h['name'], 'emp_code': h['emp_code'],
             'branches': sorted(bmap.get(h['id'], set()))} for h in hods]


def _action_owner(user, branch_ids, branch_id, form):
    """Resolve the 'assign to' field -> (owner_user_id, owner_name, error)."""
    owner_id = form.get('owner_user_id', type=int)
    typed = (form.get('owner_name') or '').strip()[:120]
    if not owner_id:
        return None, typed, None          # unassigned, or a free-text owner
    chosen = next((h for h in _hod_choices(user, branch_ids) if h['id'] == owner_id), None)
    if not chosen:
        return None, typed, 'Invalid HOD selected.'
    if branch_id and branch_id not in chosen['branches']:
        return None, typed, 'That HOD does not belong to the selected department.'
    return owner_id, chosen['name'], None


def _notify_hod_assigned(owner_id, title, description, priority, due_date, dean_name):
    """E-mail a HOD that the Dean assigned them an improvement action (best effort)."""
    from . import mailer
    from html import escape
    try:
        hod = db.query('SELECT name, email FROM users WHERE id=?', (owner_id,), one=True)
        to = ((hod['email'] if hod else '') or '').strip()
        if not mailer.is_valid_email(to):
            return False
        link = url_for('hod.my_actions', _external=True)
        text = (f"Dear {hod['name'] or 'HOD'},\n\n{dean_name} has assigned you a new "
                f"improvement action.\n\nTitle: {title}\nPriority: {priority}\n"
                f"Due date: {due_date or 'not set'}\n\n{description or ''}\n\n"
                f"Open your actions and update the progress here:\n{link}\n\n"
                "Aditya University - Faculty Feedback")
        html = mailer.card(
            'New improvement action assigned',
            mailer.para(f"Dear {escape(hod['name'] or 'HOD')},")
            + mailer.para(f'{escape(dean_name)} has assigned you a new improvement action.')
            + mailer.details_box([('Title', title), ('Priority', priority),
                                  ('Due date', due_date or 'not set')])
            + (mailer.para(escape(description)) if description else '')
            + mailer.button(link, 'Open my actions'))
        return mailer.send_dean_email(to, f'Action assigned: {title}', text, html)
    except Exception:
        return False


def _action_prefill(user, branch_ids, teacher_id, form_id):
    """Pre-fill a new action from a teacher's result (title, notes, dept, priority, HOD, due)."""
    from datetime import date, timedelta
    from . import scoring
    if not teacher_id or not branch_ids:
        return None
    rows = _active_scores(branch_ids, teacher_user_id=teacher_id)
    row = next((r for r in rows if r.get('form_id') == form_id), None) or (rows[0] if rows else None)
    if not row:
        return None
    score = None if (row.get('hidden') or row.get('overall_score') is None) else row['overall_score']
    name = row.get('teacher_name') or 'Faculty'
    subject = ' '.join(x for x in (row.get('subject_code'), row.get('subject_name')) if x)
    low = [c for c in (row.get('criteria') or []) if c.get('score') is not None]
    low.sort(key=lambda c: c['score'])
    lines = [f'Teacher: {name} ({row.get("teacher_emp_code") or "-"})',
             f'Subject: {subject or "-"}',
             f'Department: {row.get("branch_code") or "-"}',
             f'Feedback score: {score:.1f} / 100' if score is not None else 'Feedback score: N/A',
             f'Responses: {row.get("valid_responses") or row.get("response_count") or 0}']
    if low:
        lines.append('Lowest-rated areas:')
        lines += [f'  - {c["text"]} ({c["score"]:.1f})' for c in low[:3]]
    lines.append('\nRequested action: review the feedback with the teacher and agree an improvement plan.')
    if score is None:
        priority = 'medium'
    elif score <= 60:
        priority = 'critical'
    elif score <= 75:
        priority = 'high'
    elif score <= 85:
        priority = 'medium'
    else:
        priority = 'low'
    bid = row.get('branch_id')
    owner = None
    if bid:
        cands = [h for h in _hod_choices(user, branch_ids) if bid in h['branches']]
        if len(cands) == 1:
            owner = cands[0]['id']
    return {'title': f'Improve feedback: {name}' + (f' - {subject}' if subject else ''),
            'description': '\n'.join(lines), 'branch_id': bid, 'priority': priority,
            'owner_user_id': owner,
            'due_date': (date.today() + timedelta(days=14)).isoformat()}


@bp.route('/actions/new', methods=['GET', 'POST'])
@role_required('dean')
def action_new():
    user = current_user()
    branches = _dean_branches(user)
    branch_ids_list = [b['id'] for b in branches]
    if request.method == 'POST':
        title = (request.form.get('title') or '').strip()[:200]
        if not title:
            flash('Title is required.', 'error')
        else:
            branch_id = request.form.get('branch_id', type=int)
            allowed = {b['id'] for b in branches}
            owner_id, owner_name, owner_err = _action_owner(
                user, branch_ids_list, branch_id, request.form)
            if branch_id and branch_id not in allowed:
                flash('Invalid department.', 'error')
            elif owner_err:
                flash(owner_err, 'error')
            else:
                from datetime import datetime
                now = datetime.utcnow().isoformat(timespec='seconds')
                aid = db.insert_id(
                    """INSERT INTO improvement_actions
                       (branch_id, title, description, status, priority,
                        owner_user_id, owner_name, due_date, created_by,
                        created_at, updated_at, closed_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (branch_id,
                     title,
                     (request.form.get('description') or '').strip()[:2000],
                     request.form.get('status') or 'planned',
                     request.form.get('priority') or 'medium',
                     owner_id,
                     owner_name,
                     (request.form.get('due_date') or '').strip() or None,
                     user['id'], now, now,
                     now if request.form.get('status') == 'completed' else None))
                note = 'Created' + (f' and assigned to {owner_name}' if owner_id else '')
                db.get_db().execute(
                    """INSERT INTO improvement_action_log
                       (action_id, actor_user_id, note, old_status, new_status)
                       VALUES(?,?,?,?,?)""",
                    (aid, user['id'], note, None, request.form.get('status') or 'planned'))
                db.get_db().commit()
                msg = 'Action created.'
                if owner_id:
                    if _notify_hod_assigned(
                            owner_id, title,
                            (request.form.get('description') or '').strip()[:2000],
                            request.form.get('priority') or 'medium',
                            (request.form.get('due_date') or '').strip() or None,
                            dict(user).get('name') or 'The Dean'):
                        msg += f' {owner_name} was notified by email.'
                flash(msg, 'success')
                return redirect(url_for('dean.actions'))
    prefill = None
    if request.method == 'GET':
        prefill = _action_prefill(user, branch_ids_list,
                                  request.args.get('teacher_id', type=int),
                                  request.args.get('form_id', type=int))
    return render_template('dean_action_form.html', user=user, branches=branches,
                           action=None, prefill=prefill,
                           hods=_hod_choices(user, branch_ids_list))


@bp.route('/actions/<int:aid>/edit', methods=['GET', 'POST'])
@role_required('dean')
def action_edit(aid):
    user = current_user()
    branches = _dean_branches(user)
    branch_ids = {b['id'] for b in branches}
    action = db.query('SELECT * FROM improvement_actions WHERE id=?', (aid,), one=True)
    if not action:
        abort(404)
    if action['branch_id'] and action['branch_id'] not in branch_ids:
        abort(403)
    hods = _hod_choices(user, list(branch_ids))
    if request.method == 'POST':
        from datetime import datetime
        now = datetime.utcnow().isoformat(timespec='seconds')
        new_branch = request.form.get('branch_id', type=int) or action['branch_id']
        if new_branch and new_branch not in branch_ids:
            flash('Invalid department.', 'error')
            return redirect(url_for('dean.action_edit', aid=aid))
        owner_id, owner_name, owner_err = _action_owner(
            user, list(branch_ids), new_branch, request.form)
        if owner_err:
            flash(owner_err, 'error')
            return redirect(url_for('dean.action_edit', aid=aid))
        new_status = request.form.get('status') or action['status']
        old_status = action['status']
        completed_at = action['completed_at']
        if new_status == 'completed' and old_status != 'completed':
            completed_at = now
        elif new_status != 'completed':
            completed_at = None
        # Saving as 'completed' is the Dean closing the action; that also confirms an
        # action a HOD marked as resolved.  Any other status re-opens it.
        closed_at = (action['closed_at'] or now) if new_status == 'completed' else None
        conn = db.get_db()
        conn.execute(
            """UPDATE improvement_actions SET
               title=?, description=?, status=?, priority=?, owner_user_id=?,
               owner_name=?, due_date=?, branch_id=?, updated_at=?, completed_at=?,
               closed_at=?
               WHERE id=?""",
            ((request.form.get('title') or action['title']).strip()[:200],
             (request.form.get('description') or '').strip()[:2000],
             new_status,
             request.form.get('priority') or action['priority'],
             owner_id,
             owner_name,
             (request.form.get('due_date') or '').strip() or None,
             new_branch,
             now, completed_at, closed_at, aid))
        typed_note = (request.form.get('note') or '').strip()[:500]
        if new_status != old_status:
            conn.execute(
                """INSERT INTO improvement_action_log
                   (action_id, actor_user_id, note, old_status, new_status, kind)
                   VALUES(?,?,?,?,?,?)""",
                (aid, user['id'], 'Status changed', old_status, new_status, 'status'))
        if typed_note:      # the Dean's message in the discussion the HOD sees
            conn.execute(
                """INSERT INTO improvement_action_log
                   (action_id, actor_user_id, note, old_status, new_status, kind)
                   VALUES(?,?,?,?,?,?)""",
                (aid, user['id'], typed_note, new_status, new_status, 'reply'))
        if owner_id and owner_id != action['owner_user_id']:
            _notify_hod_assigned(
                owner_id, (request.form.get('title') or action['title']).strip()[:200],
                (request.form.get('description') or '').strip()[:2000],
                request.form.get('priority') or action['priority'],
                (request.form.get('due_date') or '').strip() or None,
                dict(user).get('name') or 'The Dean')
        if owner_id != action['owner_user_id']:
            conn.execute(
                """INSERT INTO improvement_action_log
                   (action_id, actor_user_id, note, old_status, new_status)
                   VALUES(?,?,?,?,?)""",
                (aid, user['id'],
                 (f'Assigned to {owner_name}' if owner_id else 'Unassigned from HOD'),
                 new_status, new_status))
        conn.commit()
        audit('dean.action_update', 'improvement_actions', aid,
              f'{old_status}->{new_status}' + (' +reply' if typed_note else ''))
        flash('Action updated.', 'success')
        return redirect(url_for('dean.actions'))
    logs = db.query(
        'SELECT * FROM improvement_action_log WHERE action_id=? ORDER BY created_at DESC, id DESC',
        (aid,))
    return render_template('dean_action_form.html', user=user, branches=branches,
                           action=action, logs=logs, hods=hods)


@bp.route('/actions/<int:aid>/delete', methods=['POST'])
@role_required('dean')
def action_delete(aid):
    """Delete an improvement action (including one a HOD raised) and its discussion log.

    Same scope as editing: the action must belong to one of the Dean's departments (or
    have no department).  POST only; CSRF is enforced for every POST by init_csrf()."""
    user = current_user()
    branch_ids = {b['id'] for b in _dean_branches(user)}
    action = db.query('SELECT id, title, branch_id, status, raised_by_role '
                      'FROM improvement_actions WHERE id=?', (aid,), one=True)
    if not action:
        abort(404)
    if action['branch_id'] and action['branch_id'] not in branch_ids:
        abort(403)
    conn = db.get_db()
    conn.execute('DELETE FROM improvement_action_log WHERE action_id=?', (aid,))
    conn.execute('DELETE FROM improvement_actions WHERE id=?', (aid,))
    conn.commit()
    audit('dean.action_delete', 'improvement_actions', aid,
          f'{action["status"]}; raised_by={action["raised_by_role"] or "dean"}; '
          f'title={(action["title"] or "")[:120]}')
    flash('Action deleted.', 'success')
    return redirect(url_for('dean.actions'))


@bp.route('/performance')
@role_required('dean')
def performance():
    """Dean faculty performance — reuses central scoring service."""
    from datetime import date
    from . import scoring
    from . import services
    user = current_user()
    branches = _dean_branches(user)
    branch_ids = [b['id'] for b in branches]
    academic_year_id = request.args.get('academic_year_id', type=int)
    semester_id = request.args.get('semester_id', type=int)
    category = _performance_category(request.args)
    phase = _performance_phase(request.args)
    # Optional department filter (the Publication page's "View" button).
    branch_id = request.args.get('branch_id', type=int)
    if branch_id not in branch_ids:
        branch_id = None
    scope_ids = [branch_id] if branch_id else branch_ids
    hod_id = request.args.get('hod_id', type=int)
    hods = _band_hods(user)
    hod_pick = next((h for h in hods if h['id'] == hod_id), None)
    if not hod_pick:
        hod_id = None
    # HOD comes first: it narrows Department, and both narrow Semester.
    dept_choices = branches
    if hod_pick:
        dept_choices = [b for b in branches if b['id'] in hod_pick['branch_ids']]
        if branch_id not in [b['id'] for b in dept_choices]:
            branch_id = None
        scope_ids = [branch_id] if branch_id else [b['id'] for b in dept_choices]
    semesters = db.query('SELECT id, number FROM semesters ORDER BY number')
    if hod_pick or branch_id:
        semester_ids = _filter_semester_ids(scope_ids, hod_pick, academic_year_id)
        semesters = [s for s in semesters if s['id'] in semester_ids]
    if semester_id not in {s['id'] for s in semesters}:
        semester_id = None

    # An explicit "all" is a choice. Missing, stale or invalid values stay unselected.
    filters = dict(category=category, phase=phase, hod_id=hod_id,
                   branch_id=branch_id, semester_id=semester_id)
    choices = {k: 'all' if request.args.get(k) == 'all' else v for k, v in filters.items()}
    ready = all(choices.values())
    filters['academic_year_id'] = academic_year_id
    choices['academic_year_id'] = academic_year_id
    dept = next((b for b in branches if b['id'] == branch_id), None)
    # The picked HOD / department has no active semester (e.g. its only term was archived).
    no_semesters = bool((hod_pick or branch_id) and not semesters)
    semester_notice = _no_semester_message(dept, hod_pick) if no_semesters else ''
    labels = (('hod_id', 'HOD'), ('branch_id', 'Department'), ('semester_id', 'Semester'),
              ('category', 'Faculty type'), ('phase', 'Phase'))
    missing = [label for key, label in labels if not choices.get(key)]
    view = dict(user=user, branches=dept_choices, semesters=semesters, hods=hods,
                hod_pick=hod_pick, filters=filters, choices=choices, ready=ready,
                dept=dept, no_semesters=no_semesters, semester_notice=semester_notice,
                missing=missing)
    if not ready:
        return render_template('dean_performance.html', **view)

    rows = []
    if branch_ids:
        rows = _active_scores(
            scope_ids,
            academic_year_id=academic_year_id,
            semester_id=semester_id, category=category, phase=phase)
        if hod_pick:
            rows = [r for r in rows if _hod_owns(hod_pick, r)]
        # Eligible counts and marks for ALL forms in a handful of queries
        # (was ~30 queries per row, one row after another).
        fids = [r['form_id'] for r in rows]
        elig_map = services.eligible_counts_for_forms(fids)
        fm_map = scoring.form_marks_bulk(fids, elig_map)
        enriched = []
        for r in rows:
            r = dict(r)
            eligible = elig_map.get(r['form_id'], 0)
            fm = fm_map[r['form_id']]
            r['eligible'] = eligible
            r['students'] = fm['students']
            r['obtained_marks'] = fm['obtained']
            r['max_marks'] = fm['maximum']
            enriched.append(r)
        rows = enriched
        _ri = services.round_info([r['form_id'] for r in rows])
        for r in rows:
            r['round_label'] = (_ri.get(r['form_id']) or {}).get('label')
    years = db.query('SELECT id, name FROM academic_years ORDER BY name DESC')
    scored = [r['overall_score'] for r in rows
              if not r.get('hidden') and r.get('overall_score') is not None]
    summary = {
        'forms': len(rows),
        'faculty': len({r.get('teacher_user_id') for r in rows if r.get('teacher_user_id')}),
        'avg': round(sum(scored) / len(scored), 1) if scored else None,
        'responded': sum((r.get('students') or 0) for r in rows),
    }
    # Score bands live on this same page (click a band to list its teachers).
    from . import mailer
    from .hod import DEFAULT_BAND_SUBJECT
    bands, _b, _h = _dean_band_data(user, branch_id, hod_id, academic_year_id, semester_id, category,
                                    phase=phase)
    band_key = (request.args.get('band') or '').strip()
    active = next((b for b in bands if b['key'] == band_key), None)
    if not active:
        band_key = ''
    if active:
        _annotate_card_owners(user, active['rows'], hods)
    released_phases = hod_release.released_phase_map().get(branch_id, set())
    return render_template(
        'dean_performance.html', released_phases=released_phases,
        phase_options=_phase_options([branch_id] if branch_id else []),
        rows=rows, years=years, summary=summary, bands=bands, active=active, band_key=band_key,
        default_subject=DEFAULT_BAND_SUBJECT,
        default_message=_dean_default_message(band_key) if active else '',
        mail_ready=mailer.is_configured(), today=date.today().isoformat(),
        hod_subject=DEFAULT_HOD_SUBJECT, hod_message=DEFAULT_HOD_MESSAGE,
        **view)


def _id_list(raw):
    """'3,5,x,7' -> [3, 5, 7]: the department ids ticked in the band download dialog."""
    return [int(x) for x in (raw or '').split(',') if x.strip().isdigit()]


@bp.route('/performance/bands/scope', defaults={'fmt': 'scope'})
@bp.route('/performance/bands/preview', defaults={'fmt': 'preview'})
@bp.route('/performance/bands/download.<fmt>')
@bp.route('/performance/bands/letters', defaults={'fmt': 'letters'})
@bp.route('/performance/bands/letters.pdf', defaults={'fmt': 'letterspdf'})
@role_required('dean')
def performance_bands_download(fmt):
    """Download the teachers of one score band (or all bands) as Excel or PDF.

    Same files as the HOD's "Teachers by Score Band" downloads.  It uses the same filters
    and the same ``_dean_band_data`` as the on-screen lists, so the file always matches what
    the Dean sees, and the Dean's own departments are enforced there.  No student identity
    or answer text is included.
    """
    from datetime import datetime
    from flask import Response
    from . import reports
    from .hod import BAND_CATEGORY_LABELS

    fmt = (fmt or '').lower()
    if fmt not in ('xlsx', 'pdf', 'preview', 'scope', 'docx',
                   'letters', 'letterspdf'):
        abort(404)
    user = current_user()
    academic_year_id = request.args.get('academic_year_id', type=int)
    semester_id = request.args.get('semester_id', type=int)
    branch_id = request.args.get('branch_id', type=int)
    hod_id = request.args.get('hod_id', type=int)
    category = _performance_category(request.args)
    # Phase 1 / Phase 2 narrow the file exactly as they narrow the page; no phase = both phases.
    phase = _performance_phase(request.args)
    picked_ids = _id_list(request.args.get('branch_ids'))
    bands, branches, hods = _dean_band_data(
        user, branch_id, hod_id, academic_year_id, semester_id, category, phase=phase,
        branch_ids=picked_ids)
    dept = next((b for b in branches if b['id'] == branch_id), None)
    dept_label = (dept['code'] if dept else
                  ', '.join(b['code'] for b in branches if b['id'] in picked_ids)
                  if picked_ids and not branch_id else '') or 'All departments'
    hod_pick = next((h for h in hods if h['id'] == hod_id), None)

    if fmt == 'scope':
        # What the "what do you want to download?" dialog offers: the bands, and the
        # departments inside this person's scope.  Nothing about teachers or students.
        from flask import jsonify
        resp = jsonify({
            'bands': [{'key': b['key'], 'label': b['label']} for b in bands],
            'departments': [{'id': b['id'], 'code': b['code'] or '', 'name': b['name'] or ''}
                            for b in branches],
            'selected_branch': branch_id or 0})
        resp.headers['Cache-Control'] = 'no-store'
        return resp
    # ``band`` is "all", one key, or several keys separated by commas.
    all_bands = bands                     # what the band filter below hides still fills a missing phase
    wanted = [k.strip() for k in (request.args.get('band') or 'all').split(',') if k.strip()]
    if not wanted or 'all' in wanted:
        band_key, band_name = 'all', 'All score bands'
    else:
        bands = [b for b in bands if b['key'] in wanted]
        if not bands:
            abort(404)
        band_key = '_'.join(b['key'] for b in bands)
        band_name = ' / '.join(b['label'] for b in bands)

    if fmt in ('docx', 'letters', 'letterspdf'):     # appreciation / need-improvement letters
        from . import appreciation
        return appreciation.respond(fmt, bands, phase, user['school_code'], 'dean',
                                    '.performance', all_bands=all_bands)

    sem_label = None
    if semester_id:
        sem = db.query('SELECT number, label FROM semesters WHERE id=?', (semester_id,), one=True)
        if sem:
            sem_label = sem['label'] or f"Semester {sem['number']}"
    year_label = None
    if academic_year_id:
        yr = db.query('SELECT name FROM academic_years WHERE id=?', (academic_year_id,), one=True)
        year_label = yr['name'] if yr else None
    scope = ', '.join(b['code'] for b in branches) or 'none'
    filter_lines = [
        f'Dean scope: {scope}',
        f'Score band: {band_name}',
        f"Category: {BAND_CATEGORY_LABELS.get(category, 'All')}",
        'Phase: ' + {'phase1': 'Phase 1', 'phase2': 'Phase 2'}.get(phase, 'Both phases'),
        f"Department: {dept_label}",
        f"HOD: {hod_pick['name'] if hod_pick else 'All HODs'}",
        f"Academic year: {year_label or 'All years'}",
        f"Semester: {sem_label or 'All semesters'}",
    ]
    title = f'Teachers by Score Band — {band_name}'
    # Optional notice from the Dean, printed in the PDF only (plain text, max 1000 chars).
    notice = ''.join(ch for ch in (request.args.get('notice') or '')
                     if ch == '\n' or ch >= ' ').strip()[:1000] if fmt == 'pdf' else ''
    if fmt == 'preview':
        # Same filters, scope and rows as the Excel download; JSON for the column picker.
        from flask import jsonify
        from .band_excel import preview_payload
        resp = jsonify(preview_payload(bands, title, request.args.getlist('cols'), context=all_bands))
        resp.headers['Cache-Control'] = 'no-store'
        return resp
    stamp = datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')

    if fmt == 'xlsx':
        from .band_excel import enrich_band_rows
        data = reports.build_band_list_xlsx(
            enrich_band_rows(bands), title, filter_lines + [f'Generated: {stamp}'],
            columns=request.args.getlist('cols'), context=all_bands)
        mime = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    elif request.args.getlist('cols'):
        # Column picker used for the PDF: the same table as the Excel's "All bands" sheet.
        from .band_excel import build_band_summary_pdf, enrich_band_rows
        data = build_band_summary_pdf(
            enrich_band_rows(bands), title, filter_lines, request.args.getlist('cols'), notice,
            stamp, 'Faculty Feedback System — score band list (Dean scope only; no student identities)', context=all_bands)
        mime = 'application/pdf'
    else:
        data = reports.build_band_list_pdf(
            bands, title, subtitle=f"Prepared for {user.get('name') or 'Dean'}",
            generated_at=stamp, filter_lines=filter_lines, notice=notice,
            footer='Faculty Feedback System — score band list (Dean scope only; no student identities)')
        mime = 'application/pdf'
    from .band_excel import download_disposition
    rows_total = sum(len(b['rows']) for b in bands)
    audit('dean.band.download', 'users', 0, f'Band {band_key}: {fmt}, {rows_total} row(s)')
    return Response(data, mimetype=mime, headers={
        'Content-Disposition': download_disposition(bands, title, fmt, all_bands),
        'Content-Length': str(len(data)),
        'Cache-Control': 'no-store',
    })


# --------------------------------------------------------------------------- #
# Teachers by score band (Dean) - same page as the HOD, plus Department and
# HOD-name filters because a Dean oversees several HODs and departments.
# --------------------------------------------------------------------------- #
def _band_hods(user, all_departments=False):
    """HODs assigned to this Dean.

    [{id, name, triples:{(year, branch, semester)}, branch_ids, timetable_ids,
      whole_dept}].  ``whole_dept`` is True for a HOD with no allocation rows
    (department-scope fallback, same rule as the dashboard): every form of the
    HOD's departments counts for that HOD.
    """
    rows = db.query(
        """SELECT u.id, u.name, ha.academic_year_id AS ay, ha.branch_id AS br,
                  ha.semester_id AS sem, ha.timetable_id AS tt
           FROM dean_hod_assignments dha
           JOIN users u ON u.id = dha.hod_user_id
           LEFT JOIN hod_allocations ha ON ha.hod_user_id = u.id
           WHERE dha.dean_user_id=? ORDER BY u.name, u.id""", (user['id'],))
    hods = {}
    for r in rows:
        h = hods.setdefault(r['id'], {'id': r['id'], 'name': r['name'] or 'HOD',
                                      'triples': set(), 'branch_ids': set(),
                                      'timetable_ids': set(), 'whole_dept': False})
        if r['br'] is not None:
            h['triples'].add((r['ay'], r['br'], r['sem']))
            h['branch_ids'].add(r['br'])
            if r['tt'] is not None:
                h['timetable_ids'].add(r['tt'])
    for h in hods.values():
        if not h['branch_ids']:
            for b in db.query('SELECT branch_id FROM user_department_scopes WHERE user_id=?',
                              (h['id'],)):
                h['branch_ids'].add(b['branch_id'])
            h['whole_dept'] = True
    dept = None if all_departments else dean_working_department(user)
    if dept:
        return [h for h in hods.values() if dept['id'] in h['branch_ids']]
    return list(hods.values())


def _hod_owns(hod, row):
    """True when a scoring row (one feedback form) belongs to this HOD.

    A form belongs to the HOD whose allocation names its timetable; a form
    with no timetable falls back to the (year, department, semester) slice.
    """
    if row.get('branch_id') not in hod['branch_ids']:
        return False
    if hod['whole_dept']:
        return True
    tt = row.get('timetable_id')
    if tt is not None and hod['timetable_ids']:
        return tt in hod['timetable_ids']
    return (row.get('academic_year_id'), row.get('branch_id'),
            row.get('semester_id')) in hod['triples']


@bp.get('/performance/insights')
@role_required('dean')
def performance_insights():
    """Annual teacher trends across accessible years, excluding archived terms."""
    from .hod import SCORE_BANDS

    user = current_user()
    departments = {b['id']: b['code'] or b['name'] for b in _dean_branches(user)}
    owners = _band_hods(user)
    restricted = _dean_manages_hods(user)
    if restricted:
        active = {h['id'] for h in _dean_hods(user, list(departments))} if departments else set()
        owners = [h for h in owners if h['id'] in active]
    years = {r['id']: r['name'] for r in db.query('SELECT id, name FROM academic_years')}
    semesters = {s['id']: f"Semester {s['number']}" for s in db.query('SELECT id, number FROM semesters')}
    records, unscored = [], []
    for row in _active_scores(list(departments), min_responses=1):
        if not row['teacher_user_id']:
            continue
        if restricted and not any(_hod_owns(h, row) for h in owners):
            continue
        score = row['overall_score']
        target = records if score is not None else unscored
        target.append(dict(
            section=row['class_code'] or 'Unspecified',
            dept=row['branch_id'], year=years.get(row['academic_year_id'], 'Undated'),
            semester=semesters.get(row['semester_id'], 'Unspecified semester'),
            teacher=row['teacher_user_id'], name=row['teacher_name'] or 'Unknown',
            code=row['teacher_emp_code'] or '', type=row['category'] or 'main',
            subject=' - '.join(filter(None, (row['subject_code'], row['subject_name']))) or 'Unspecified',
            phase=row['phase'], score=float(score) if score is not None else None))
    return render_template('dean_insights.html', user=user, data=dict(
        departments=departments, records=records, unscored=unscored,
        bands={key: upper for key, _, _, upper in SCORE_BANDS}))


def _dean_band_data(user, branch_id, hod_id, academic_year_id, semester_id, category, phase=None,
                    branch_ids=None):
    """Score bands for the Dean. Each row carries teacher email, department, HOD name(s)."""
    from . import scoring
    from .hod import SCORE_BANDS
    branches = _dean_branches(user)
    allowed = [b['id'] for b in branches]
    hods = _band_hods(user)
    scope_ids = [branch_id] if branch_id in allowed else allowed
    if branch_ids and not branch_id:             # several departments ticked in the download dialog
        scope_ids = [b for b in allowed if b in branch_ids] or allowed
    hod_pick = next((h for h in hods if h['id'] == hod_id), None)
    if hod_pick:
        scope_ids = [b for b in scope_ids if b in hod_pick['branch_ids']]
    rows = []
    if scope_ids:
        rows = _active_scores(
            scope_ids, academic_year_id=academic_year_id,
            semester_id=semester_id, min_responses=1, category=category, phase=phase)
    rows = [dict(r) for r in rows if r.get('overall_score') is not None]
    if hod_pick:
        rows = [r for r in rows if _hod_owns(hod_pick, r)]
    code_by_id = {b['id']: b['code'] for b in branches}
    for r in rows:
        r['branch_code'] = r.get('branch_code') or code_by_id.get(r.get('branch_id'))
        r['hod_names'] = ', '.join(h['name'] for h in hods if _hod_owns(h, r)) or '—'
    ids = sorted({r['teacher_user_id'] for r in rows if r.get('teacher_user_id')})
    emails = {}
    if ids:
        ph = _in_clause(ids)
        for u in db.query(f'SELECT id, email FROM users WHERE id IN ({ph})', tuple(ids)):
            emails[u['id']] = (u['email'] or '').strip()
    for r in rows:
        r['teacher_email'] = emails.get(r.get('teacher_user_id'), '')
    bands = []
    for key, label, lo, hi in SCORE_BANDS:
        members = [r for r in rows
                   if (lo is None or r['overall_score'] > lo)
                   and (hi is None or r['overall_score'] <= hi)]
        members.sort(key=lambda r: r['overall_score'])
        bands.append({'key': key, 'label': label, 'rows': members, 'count': len(members)})
    return bands, branches, hods


def _dean_default_message(band_key):
    from .hod import _default_message_for
    return (_default_message_for(band_key)
            .replace('{hod}\nHead of Department', '{dean}\nDean'))


def _filter_semester_ids(branch_ids, hod, academic_year_id=None):
    """Semesters that have feedback forms for these departments (and this HOD)."""
    if not branch_ids:
        return set()
    sql = f"""SELECT DISTINCT branch_id, semester_id, academic_year_id, timetable_id
              FROM feedback_forms
              WHERE branch_id IN ({_in_clause(branch_ids)}) AND is_deleted=0
                AND status IN ('open','closed','archived')
                AND NOT {lifecycle.archived_form_clause('feedback_forms')}"""
    args = list(branch_ids)
    if academic_year_id:
        sql += ' AND academic_year_id=?'
        args.append(academic_year_id)
    return {r['semester_id'] for r in db.query(sql, tuple(args))
            if r['semester_id'] is not None and (not hod or _hod_owns(hod, dict(r)))}


def _no_semester_message(dept, hod_pick):
    """Text shown when the picked HOD / department has no active semester to choose."""
    if dept:
        who = f"{dept['code']} ({dept['name']})"
    elif hod_pick:
        who = f"HOD {hod_pick['name']}"
    else:
        who = 'the selected department'
    return (f'No active semesters for {who}. Its semester has been archived, '
            'so there is nothing to show. Choose another department or HOD.')


def _performance_category(src):
    from .feedback_categories import CATEGORIES
    value = (src.get('category') or '').strip().lower()
    return value if value in CATEGORIES else None


def _performance_phase(src):
    value = (src.get('phase') or '').strip().lower()
    return value if value in ('phase1', 'phase2') else None


def _band_filters_from(src):
    def _i(k):
        try:
            return int(src.get(k)) if src.get(k) else None
        except (TypeError, ValueError):
            return None
    return (_i('academic_year_id'), _i('semester_id'), _i('branch_id'), _i('hod_id'), _performance_category(src))


def _annotate_card_owners(user, rows, hods):
    """Give each band card the HOD that owns it and the HODs it could be assigned to."""
    branch_ids = [b['id'] for b in _dean_branches(user)]
    choices = _hod_choices(user, branch_ids)
    for r in rows:
        r['hod_id'], r['hod_name'] = _row_hod(r, hods, choices)
        r['owner_options'] = [{'id': c['id'], 'name': c['name']} for c in choices
                              if r.get('branch_id') in c['branches']]


@bp.route('/performance/bands')
@role_required('dean')
def performance_bands():
    """Legacy URL: score bands now live on the Performance page."""
    args = {k: v for k, v in request.args.items() if v}
    return redirect(url_for('dean.performance', **args) + '#bands')


_PRIORITIES = ('low', 'medium', 'high', 'critical')
_MAIL_TOKENS_KEPT = 3


def _wants_json():
    """The band dialogs post with fetch() and read a JSON result; plain form posts redirect."""
    return request.headers.get('X-Requested-With') == 'fetch'


def _mail_replay(token):
    """Result of an identical earlier submission (double click / re-post), else None."""
    if not token:
        return None
    for tok, res in session.get('dean_mail_done') or []:
        if tok == token:
            return res
    return None


def _mail_remember(token, result):
    if not token:
        return
    keep = ('ok', 'level', 'message', 'sent', 'failed', 'no_email', 'actions_created',
            'actions_url', 'hods_notified', 'hod_notify_failed')
    slim = {k: result.get(k) for k in keep}
    kept = [t for t in (session.get('dean_mail_done') or []) if t[0] != token]
    kept.append([token, slim])
    session['dean_mail_done'] = kept[-_MAIL_TOKENS_KEPT:]


def _action_options(form):
    """Optional improvement action fields -> (opts, error). Validated, never trusted."""
    from datetime import date
    opts = {'create': (form.get('create_action') or '') in ('1', 'on', 'true'),
            'priority': 'high', 'due': None}
    if not opts['create']:
        return opts, None
    pr = (form.get('priority') or 'high').strip().lower()
    if pr not in _PRIORITIES:
        return opts, 'Choose a priority: low, medium, high or critical.'
    opts['priority'] = pr
    raw = (form.get('due_date') or '').strip()
    if raw:
        try:
            due = date.fromisoformat(raw)
        except ValueError:
            return opts, 'The due date is not a valid date.'
        if due < date.today():
            return opts, 'The due date cannot be in the past.'
        opts['due'] = due.isoformat()
    return opts, None


def _fill(tpl, values):
    for k, v in values.items():
        tpl = tpl.replace(k, str(v))
    return tpl


def _band_context(user, f, *, require_text, default_subject, default_message):
    """Shared validation + scope resolution for the two band mail routes.

    Returns (ctx, error).  Every row comes from the Dean's own scoring scope; ticked
    ids that are not in this band / scope are counted as ``ignored`` and never used."""
    academic_year_id, semester_id, branch_id, hod_id, category = _band_filters_from(f)
    band_key = (f.get('band') or '').strip()
    subject_tpl = ' '.join((f.get('subject') or '').split())[:150]
    message_tpl = (f.get('message') or '').strip()[:5000]
    if require_text:
        if not subject_tpl:
            return None, 'Enter a subject.'
        if not message_tpl:
            return None, 'Enter a message.'
    subject_tpl = subject_tpl or default_subject
    message_tpl = message_tpl or default_message(band_key)
    try:
        selected = {int(x) for x in f.getlist('form_id')}
    except ValueError:
        selected = set()
    if not selected:
        return None, 'Tick at least one teacher to send the email.'
    opts, err = _action_options(f)
    if err:
        return None, err
    bands, branches, hods = _dean_band_data(user, branch_id, hod_id, academic_year_id, semester_id, category)
    band = next((b for b in bands if b['key'] == band_key), None)
    if not band:
        return None, 'Unknown score band.'
    chosen = [r for r in band['rows'] if r.get('form_id') in selected]
    ignored = len(selected) - len(chosen)
    if not chosen:
        return None, 'None of the ticked teachers are in your current selection.'
    if len(chosen) > 100:
        return None, 'Please send at most 100 e-mails at a time.'
    branch_ids = [b['id'] for b in branches]
    return {'band_key': band_key, 'subject_tpl': subject_tpl, 'message_tpl': message_tpl,
            'chosen': chosen, 'ignored': ignored, 'opts': opts, 'hods': hods,
            'branch_ids': branch_ids, 'choices': _hod_choices(user, branch_ids),
            'filters': (academic_year_id, semester_id, branch_id, hod_id, category)}, None


def _create_actions_for(user, rows_owner, letter_for, log_note_for, opts):
    """Create the optional improvement actions for ``rows_owner`` = [(row, owner_id, owner_name)].

    Skips teachers that already have an open action. Returns
    (created=[{id, owner_id, row}], skipped_open, skipped_no_hod)."""
    existing = _open_action_keys()
    created, skipped_open, no_hod = [], 0, 0
    for r, owner_id, owner_name in rows_owner:
        key = (r.get('teacher_user_id'), r.get('form_id'))
        if key in existing:
            skipped_open += 1
            continue
        if not owner_id:
            no_hod += 1
            continue
        aid = _insert_review_action(
            user, r, owner_id, owner_name, opts['priority'], opts['due'],
            letter_for(r, owner_name), log_note_for(r, owner_name))
        created.append({'id': aid, 'owner_id': owner_id, 'row': r, 'letter': letter_for(r, owner_name)})
        existing.add(key)
    if created:
        db.get_db().commit()
    return created, skipped_open, no_hod


def _finish_band_mail(result, token, back, kind):
    """Common tail: summary text, audit, remember token, JSON or flash+redirect."""
    parts = result['parts']
    result['message'] = ' '.join(parts)
    result['level'] = ('error' if not result.get('delivered') else
                       'warning' if result.get('problems') else 'success')
    result['ok'] = bool(result.get('delivered'))
    result['actions_url'] = url_for('dean.actions', new=','.join(
        str(i) for i in (result.get('action_ids') or [])[:30])) if result.get('actions_created') else None
    audit(f'dean.band.{kind}', 'users', 0, result['message'][:1500])
    _mail_remember(token, result)
    if _wants_json():
        return jsonify(result)
    for part, lvl in result.get('flashes', []):
        flash(part, lvl)
    return redirect(back)


def _band_back(ctx_filters, band_key):
    ay, sem, br, hod, category = ctx_filters
    return url_for('dean.performance', band=band_key, academic_year_id=ay,
                   semester_id=sem, branch_id=br, hod_id=hod, category=category) + '#bands'


def _band_error(message, back, status=422):
    if _wants_json():
        return jsonify({'ok': False, 'level': 'error', 'message': message}), status
    flash(message, 'error')
    return redirect(back)


@bp.route('/performance/bands/send', methods=['POST'])
@role_required('dean')
def performance_bands_send():
    """E-mail the ticked teachers of one score band (Dean's own text or the default).

    Optional: also create one improvement action per delivered teacher (owner = the
    teacher's HOD, or the HOD picked in the single-teacher dialog)."""
    from . import mailer
    from .hod import DEFAULT_BAND_SUBJECT, _band_email_html, BAND_CATEGORY_LABELS
    user = current_user()
    f = request.form
    filt = _band_filters_from(f)
    band_key = (f.get('band') or '').strip()
    back = _band_back(filt, band_key)
    token = (f.get('submit_token') or '').strip()[:64]
    replay = _mail_replay(token)
    if replay is not None:
        return jsonify(dict(replay, duplicate=True)) if _wants_json() else redirect(back)
    ctx, err = _band_context(user, f, require_text=(f.get('require_text') == '1'),
                             default_subject=DEFAULT_BAND_SUBJECT,
                             default_message=_dean_default_message)
    if err:
        return _band_error(err, back)
    dean_name = dict(user).get('name') or 'Dean'
    sent_rows, failed, no_email = [], 0, 0
    for r in ctx['chosen']:
        to = (r.get('teacher_email') or '').strip()
        if not mailer.is_valid_email(to):
            no_email += 1
            continue
        score = round(float(r['overall_score']), 2)
        subject_label = (r.get('subject_name') or r.get('subject_code') or 'your subject').strip()
        values = {'{name}': r.get('teacher_name') or 'Faculty', '{score}': f'{score:.2f}',
                  '{subject}': subject_label, '{dean}': dean_name, '{hod}': r.get('hod_names') or ''}
        body = _fill(ctx['message_tpl'], values)
        mail_subject = _fill(ctx['subject_tpl'], values)
        html = _band_email_html(body, score, subject_label,
                                BAND_CATEGORY_LABELS.get(r.get('category'), ''), title=mail_subject)
        try:
            ok = mailer.send_dean_email(to, mail_subject, body, html)
        except Exception:
            ok = False
        if ok:
            sent_rows.append(r)
        else:
            failed += 1
    opts = ctx['opts']
    created, skipped_open, no_hod = [], 0, 0
    if opts['create'] and sent_rows:
        single_owner = None
        if len(ctx['chosen']) == 1 and f.get('owner_user_id', type=int):
            owner_id, owner_name, oerr = _action_owner(
                user, ctx['branch_ids'], ctx['chosen'][0].get('branch_id'), f)
            if oerr:
                return _band_error(oerr, back)
            single_owner = (owner_id, owner_name)
        pairs = []
        for r in sent_rows:
            oid, oname = single_owner or _row_hod(r, ctx['hods'], ctx['choices'])
            pairs.append((r, oid, oname))
        created, skipped_open, no_hod = _create_actions_for(
            user, pairs,
            lambda r, on: _fill(ctx['message_tpl'], {
                '{name}': r.get('teacher_name') or 'Faculty', '{hod}': on or '',
                '{score}': f"{r['overall_score']:.2f}", '{subject}': _review_subject(r),
                '{dean}': dean_name}),
            lambda r, on: f'Created from band e-mail to the teacher; assigned to {on}', opts)
    notified, notify_failed = 0, 0
    for c in created:        # existing service: tell the owning HOD about the new action
        r = c['row']
        if _notify_hod_assigned(
                c['owner_id'], f'Feedback review: {r.get("teacher_name") or "Faculty"} - {_review_subject(r)}',
                c['letter'], opts['priority'], opts['due'], dean_name):
            notified += 1
        else:
            notify_failed += 1
    res = _teacher_mail_result(sent_rows, failed, no_email, ctx, opts,
                               [c['id'] for c in created], skipped_open, no_hod)
    res['hods_notified'] = notified
    res['hod_notify_failed'] = notify_failed
    if notify_failed:
        # The action exists, but its HOD was not told: say so instead of reporting a clean success.
        res['problems'] = True
        msg = (f'{_plural(notify_failed, "HOD")} could not be notified about the new '
               f'{"action" if notify_failed == 1 else "actions"} by email. '
               'The action is saved; tell the HOD or check the mail settings.')
        res['parts'].append(msg)
        res['flashes'].append((msg, 'warning'))
    return _finish_band_mail(res, token, back, 'email')


def _plural(n, word):
    return f'{n} {word}' + ('' if n == 1 else 's')


def _teacher_mail_result(sent_rows, failed, no_email, ctx, opts, ids, skipped_open, no_hod):
    sent = len(sent_rows)
    parts, flashes = [], []
    problems = bool(failed or no_email or ctx['ignored'])
    if sent:
        parts.append(f'Email delivered to {_plural(sent, "teacher")}.')
        flashes.append((parts[-1], 'success'))
    else:
        parts.append('No email was delivered.')
    if no_email:
        parts.append(f'{_plural(no_email, "teacher")} have no valid email address on file and were skipped.'
                     if no_email != 1 else '1 teacher has no valid email address on file and was skipped.')
        flashes.append((parts[-1], 'warning'))
    if failed:
        parts.append(f'{_plural(failed, "email")} could not be sent. Check the mail settings.')
        flashes.append((parts[-1], 'error'))
    if ctx['ignored']:
        parts.append(f'{_plural(ctx["ignored"], "ticked item")} were outside your selection and ignored.')
        flashes.append((parts[-1], 'warning'))
    if opts['create']:
        if ids:
            parts.append(f'{_plural(len(ids), "improvement action")} created.')
            flashes.append((parts[-1], 'success'))
        if skipped_open:
            problems = True
            parts.append(f'{_plural(skipped_open, "action")} skipped: an open action already exists.')
            flashes.append((parts[-1], 'warning'))
        if no_hod:
            problems = True
            parts.append(f'{_plural(no_hod, "action")} skipped: no HOD found for the department.')
            flashes.append((parts[-1], 'warning'))
        if not sent:
            parts.append('No action was created because no email was delivered.')
    return {'sent': sent, 'failed': failed, 'no_email': no_email, 'ignored': ctx['ignored'],
            'delivered': sent, 'problems': problems, 'actions_requested': opts['create'],
            'actions_created': len(ids), 'actions_skipped_open': skipped_open,
            'actions_skipped_no_hod': no_hod, 'action_ids': ids, 'parts': parts,
            'flashes': flashes, 'duplicate': False}


DEFAULT_HOD_SUBJECT = 'Feedback review request - {count} teacher(s)'
DEFAULT_HOD_MESSAGE = (
    "Dear {hod},\n\nI have reviewed the latest student feedback results for the teachers "
    "listed below, who report to you:\n\n{teachers}\n\nPlease meet them, review the "
    "feedback and comments, and let me know what support or improvement you will arrange.\n\n"
    "Regards,\n{dean}\nDean")


def _request_hod_branches(hods):
    """{hod_id: {branch_id, ...}} so the request form can show each HOD under their departments."""
    ids = [h['id'] for h in hods]
    if not ids:
        return {}
    ph = _in_clause(ids)
    pairs = db.query(
        f"""SELECT DISTINCT hod_user_id AS uid, branch_id FROM hod_allocations
            WHERE hod_user_id IN ({ph})""", tuple(ids))
    pairs += db.query(
        f"""SELECT DISTINCT user_id AS uid, branch_id FROM user_department_scopes
            WHERE user_id IN ({ph})""", tuple(ids))
    out = {}
    for r in pairs:
        out.setdefault(r['uid'], set()).add(r['branch_id'])
    return out


@bp.route('/actions/request-form', methods=['GET', 'POST'])
@role_required('dean')
def request_feedback_form():
    """E-mail the chosen HODs asking them to create a Phase-I or Phase-II feedback form."""
    from datetime import date
    from html import escape
    from . import mailer
    user = current_user()
    branch_ids = [b['id'] for b in _dean_branches(user)]
    hods = _dean_hods(user, branch_ids)
    terms = dean_requests.active_term_options(branch_ids)  # archived terms are not offered
    if request.method == 'GET':
        departments = list({t['branch_id']: {'id': t['branch_id'], 'name': t['branch_name']}
                            for t in terms}.values())
        return render_template('dean_request_form.html', hods=hods, terms=terms,
                               departments=departments,
                               hod_branches=_request_hod_branches(hods))

    phase = {'phase1': 'Phase-I', 'phase2': 'Phase-II'}.get(request.form.get('phase'))
    picked = set(request.form.getlist('hod_id', type=int))
    chosen = [h for h in hods if h['id'] in picked]        # only this Dean's HODs
    if not phase or not chosen:
        flash('Choose a phase and at least one HOD.', 'error')
        return redirect(url_for('dean.request_feedback_form'))
    # A request must name one active (non-archived) term offered to this Dean.  Nothing
    # is mailed for an archived or missing term, so archived semesters stay read-only.
    raw_terms = request.form.getlist('term')
    if 'all' in raw_terms:
        targets = list(terms)
    else:
        # Accept both the per-department key and the older "year-semester" form.
        targets = [t for t in terms if t['key'] in raw_terms
                   or f"{t['ids'][0]}-{t['ids'][1]}" in raw_terms]
    # Phase-I asks which departments the request is for.  The form sends ``dept_scope`` only
    # with that question, so older clients that never ask it keep every department.
    if request.form.get('phase') == 'phase1' and request.form.get('dept_scope'):
        dept_ids = set(request.form.getlist('department', type=int))
        targets = [t for t in targets if t['branch_id'] in dept_ids]   # only offered departments
        if not targets:
            flash('Choose at least one department (and a current semester) for Phase-I.', 'error')
            return redirect(url_for('dean.request_feedback_form'))
    if not targets:
        flash('Choose at least one current semester. Archived semesters cannot be used for new requests.', 'error')
        return redirect(url_for('dean.request_feedback_form'))
    by_hod = dean_requests.request_targets([h['id'] for h in chosen], targets)
    skipped = [h['name'] for h in chosen if not by_hod[h['id']]]
    chosen = [h for h in chosen if by_hod[h['id']]]
    if not chosen:
        flash('No selected HOD is assigned to the selected departments and semesters.', 'error')
        return redirect(url_for('dean.request_feedback_form'))
    pairs = {uid: list(dict.fromkeys(t['ids'] for t in terms))
             for uid, terms in by_hod.items()}
    if request.form.get('phase') == 'phase2':
        chosen_ids = [h['id'] for h in chosen]
        placeholders = ','.join('?' for _ in chosen_ids)
        phase1_rows = db.query(
            f"""SELECT DISTINCT hod_id, academic_year_id, semester_id
                FROM dean_request_mails
                WHERE dean_id=? AND phase='phase1' AND status='sent'
                  AND hod_id IN ({placeholders})""",
            (user['id'], *chosen_ids))
        phase1_sent = {
            (r['hod_id'], r['academic_year_id'], r['semester_id'])
            for r in phase1_rows
        }
        missing_phase1 = any(
            (h['id'], ay_id, sem_id) not in phase1_sent
            for h in chosen for ay_id, sem_id in pairs[h['id']])
        if missing_phase1:
            flash(
                'Please create the Phase-I request first for every selected HOD and semester '
                'before requesting Phase-II.',
                'error')
            return redirect(url_for('dean.request_feedback_form'))
    try:
        creation = date.fromisoformat(request.form.get('due_date') or '')
        raw = request.form.get('student_due_date') or ''
        # Older date-only clients mean the end of the selected local day.
        if len(raw) == 10:
            raw += 'T23:59'
        cutoff = services.parse_deadline_input(raw)
        if (services.deadline_error(cutoff) or services.deadline_input_value(cutoff) != raw
                or creation.isoformat() > raw[:10]
                or services.deadline_error(services.parse_deadline_input(creation.isoformat() + 'T23:59:59'))):
            raise ValueError
    except (ValueError, OverflowError):
        flash('Both deadlines are required. Choose today or later for form creation and a future '
              'student deadline on or after the creation date.', 'error')
        return redirect(url_for('dean.request_feedback_form'))
    due = creation.strftime('%d %b %Y')
    student_due = services.format_deadline(cutoff)
    note = (request.form.get('note') or '').strip()[:1000]
    dean_name = dict(user).get('name') or 'Dean'
    link = url_for('hod.dashboard', _external=True, _anchor='sec-recent')
    subject = f'Request: create the {phase} feedback form'
    sent, missed = 0, []
    for h in chosen:
        term_labels = ', '.join(t['label'] for t in by_hod[h['id']])
        row = db.query('SELECT email FROM users WHERE id=?', (h['id'],), one=True)
        to = (row['email'] or '').strip() if row else ''
        body = '\n\n'.join(part for part in (
            f"Dear {h['name']},",
            f'Please create the {phase} faculty feedback form for your department'
            + f' for {term_labels}'
            + (f' by {due}.' if due else '.'),
            (f'Students must submit their feedback by {student_due}.' if student_due else ''),
            note, f'Regards,\n{dean_name}') if part)
        ok, status = False, 'no_email'
        if not mailer.is_valid_email(to):
            why = 'no valid email address on the HOD account'
        else:
            why = ''
            html = mailer.notice_html(subject, body, link, 'Open Recent Forms')
            try:
                ok = mailer.send_dean_email(to, subject, f'{body}\n\n{link}', html)
            except Exception:
                ok = False
            status = 'sent' if ok else 'failed'
            why = '' if ok else (mailer.last_failure() or 'the mail could not be sent')
        for ay_id, sem_id in pairs[h['id']]:
            dean_requests.record(user['id'], h['id'], request.form.get('phase'), ay_id, sem_id, status,
                                 creation.isoformat(), cutoff)
        if ok:
            sent += 1
        else:
            missed.append(f"{h['name']} ({why})")
    audit('dean.request_feedback_form', 'users', None,
          f'Requested the {phase} form from {sent} HOD(s)')
    if sent:
        flash(f'{phase} form request emailed to {sent} HOD(s).', 'success')
    if skipped:
        flash('Skipped HODs without a matching assignment: ' + ', '.join(skipped), 'warning')
    if missed:
        flash('Not sent (missing email or mail error): ' + ', '.join(missed), 'warning')
    return redirect(url_for('dean.actions'))


def _hod_review_html(subject, body, lines, rows, link):
    """The HOD review e-mail with the teacher list as a table: one block per teacher,
    names and percentages highlighted. The Dean's own wording stays around it."""
    from html import escape
    from . import mailer
    if lines not in body:
        return mailer.notice_html(subject, body, link, 'Open my actions')
    before, after = body.split(lines, 1)
    teachers = {}
    for r in sorted(rows, key=lambda r: r['overall_score']):
        key = r.get('teacher_user_id') or r.get('teacher_name')
        teachers.setdefault(key, []).append(r)
    cell = 'padding:10px 12px;border-top:1px solid #E3E9F2;font-size:14px;vertical-align:top'
    head = 'padding:9px 12px;font-size:12px;color:#FFFFFF;text-align:'
    kinds = {'main': 'Theory', 'lab': 'Lab', 'second': 'Second Faculty'}
    out = []
    for number, items in enumerate(teachers.values(), 1):
        name = escape(items[0].get('teacher_name') or 'Faculty')
        for i, r in enumerate(items):
            first = (f'<td rowspan="{len(items)}" style="{cell};font-weight:700;color:#04529C">'
                     f'{number}. {name}</td>' if i == 0 else '')
            kind = kinds.get(r.get('category'))
            tag = f'<br><span style="font-size:12px;color:#6B7A90">{kind}</span>' if kind else ''
            out.append(
                f'<tr>{first}<td style="{cell};color:#4A5A72">{escape(_review_subject(r))}{tag}</td>'
                f'<td align="right" style="{cell};white-space:nowrap">'
                '<span style="display:inline-block;background:#FDEBDD;color:#B4470E;'
                'font-weight:700;border-radius:6px;padding:3px 8px">'
                f"{r['overall_score']:.2f}%</span></td></tr>")
    table = ('<table width="100%" cellpadding="0" cellspacing="0" bgcolor="#FFFFFF" '
             'style="margin:0 0 18px;border:1px solid #E3E9F2;background:#FFFFFF">'
             f'<tr bgcolor="#04529C" style="background:#04529C"><th style="{head}left">Teacher</th>'
             f'<th style="{head}left">Subject</th><th style="{head}right">Score</th></tr>'
             + ''.join(out) + '</table>')
    inner = mailer.text_to_inner(before) + table + mailer.text_to_inner(after)
    return mailer.card(subject, inner + mailer.button(link, 'Open my actions'))


@bp.route('/performance/bands/email-hod', methods=['POST'])
@role_required('dean')
def performance_bands_email_hod():
    """E-mail each HOD about the ticked teachers who actually report to that HOD."""
    from . import mailer
    from html import escape
    user = current_user()
    f = request.form
    filt = _band_filters_from(f)
    band_key = (f.get('band') or '').strip()
    back = _band_back(filt, band_key)
    token = (f.get('submit_token') or '').strip()[:64]
    replay = _mail_replay(token)
    if replay is not None:
        return jsonify(dict(replay, duplicate=True)) if _wants_json() else redirect(back)
    ctx, err = _band_context(user, f, require_text=True,
                             default_subject=DEFAULT_HOD_SUBJECT,
                             default_message=lambda _k: DEFAULT_HOD_MESSAGE)
    if err:
        return _band_error(err, back)
    dean_name = dict(user).get('name') or 'Dean'
    groups, no_hod = {}, 0
    for r in ctx['chosen']:
        hid, hname = _row_hod(r, ctx['hods'], ctx['choices'])
        if not hid:
            no_hod += 1
            continue
        groups.setdefault(hid, {'id': hid, 'name': hname, 'rows': []})['rows'].append(r)
    emails = {}
    if groups:
        for u in db.query(f'SELECT id, email FROM users WHERE id IN ({_in_clause(list(groups))})',
                          tuple(groups)):
            emails[u['id']] = (u['email'] or '').strip()
    link = url_for('hod.my_actions', _external=True)
    out_groups, mailed_rows, hod_failed, hod_no_email = [], [], 0, 0
    for hid, g in groups.items():
        lines = '\n'.join(
            f"  - {r.get('teacher_name') or 'Faculty'} ({_review_subject(r)}): {r['overall_score']:.2f}%"
            for r in g['rows'])
        values = {'{hod}': g['name'] or 'HOD', '{dean}': dean_name,
                  '{count}': len(g['rows']), '{teachers}': lines}
        body = _fill(ctx['message_tpl'], values)
        if '{teachers}' not in ctx['message_tpl']:
            body += '\n\nTeachers:\n' + lines          # the HOD must always see who it is about
        subject = _fill(ctx['subject_tpl'], values)
        entry = {'hod': g['name'], 'teachers': [r.get('teacher_name') or 'Faculty' for r in g['rows']]}
        to = emails.get(hid, '')
        if not mailer.is_valid_email(to):
            hod_no_email += 1
            entry['status'] = 'no_email'
        else:
            html = _hod_review_html(subject, body, lines, g['rows'], link)
            try:
                ok = mailer.send_dean_email(to, subject, body, html)
            except Exception:
                ok = False
            entry['status'] = 'sent' if ok else 'failed'
            if ok:
                mailed_rows += [(r, hid, g['name']) for r in g['rows']]
            else:
                hod_failed += 1
        out_groups.append(entry)
        # Log the term and phase only when the mail is about exactly one (else the newest term).
        terms = {(r.get('academic_year_id'), r.get('semester_id')) for r in g['rows']}
        ay_id, sem_id = max(terms, key=lambda t: (t[0] or 0, t[1] or 0))
        form_ids = [r['form_id'] for r in g['rows']]
        phases = {x['phase'] for x in db.query(
            f'SELECT phase FROM feedback_forms WHERE id IN ({_in_clause(form_ids)})', tuple(form_ids))}
        dean_requests.record(user['id'], hid, phases.pop() if len(phases) == 1 else None,
                             ay_id, sem_id, entry['status'])
    opts = ctx['opts']
    created, skipped_open, no_hod_act = [], 0, 0
    if opts['create'] and mailed_rows:
        created, skipped_open, no_hod_act = _create_actions_for(
            user, mailed_rows,
            lambda r, on: _fill(ctx['message_tpl'], {
                '{hod}': on or '', '{dean}': dean_name, '{count}': 1,
                '{teachers}': f"  - {r.get('teacher_name') or 'Faculty'} ({_review_subject(r)}): "
                              f"{r['overall_score']:.2f}%"}),
            lambda r, on: f'Created from e-mail to HOD {on}', opts)
    ids = [c['id'] for c in created]
    sent_hods = sum(1 for e in out_groups if e['status'] == 'sent')
    parts, flashes = [], []
    problems = bool(hod_failed or hod_no_email or no_hod or ctx['ignored'])
    if sent_hods:
        n_t = len(mailed_rows)
        parts.append(f'Email delivered to {_plural(sent_hods, "HOD")} about {_plural(n_t, "teacher")}.')
        flashes.append((parts[-1], 'success'))
    else:
        parts.append('No email was delivered.')
    if hod_no_email:
        parts.append(f'{_plural(hod_no_email, "HOD")} have no valid email address on file and were skipped.'
                     if hod_no_email != 1 else '1 HOD has no valid email address on file and was skipped.')
        flashes.append((parts[-1], 'warning'))
    if hod_failed:
        parts.append(f'{_plural(hod_failed, "email")} could not be sent. Check the mail settings.')
        flashes.append((parts[-1], 'error'))
    if no_hod:
        parts.append(f'{_plural(no_hod, "teacher")} skipped: no HOD found for their department.')
        flashes.append((parts[-1], 'warning'))
    if ctx['ignored']:
        parts.append(f'{_plural(ctx["ignored"], "ticked item")} were outside your selection and ignored.')
        flashes.append((parts[-1], 'warning'))
    if opts['create']:
        if ids:
            parts.append(f'{_plural(len(ids), "improvement action")} created.')
            flashes.append((parts[-1], 'success'))
        if skipped_open:
            problems = True
            parts.append(f'{_plural(skipped_open, "action")} skipped: an open action already exists.')
            flashes.append((parts[-1], 'warning'))
        if not mailed_rows:
            parts.append('No action was created because no email was delivered.')
    result = {'sent': sent_hods, 'failed': hod_failed, 'no_email': hod_no_email,
              'no_hod': no_hod, 'ignored': ctx['ignored'], 'groups': out_groups,
              'delivered': sent_hods, 'problems': problems, 'actions_requested': opts['create'],
              'actions_created': len(ids), 'actions_skipped_open': skipped_open,
              'actions_skipped_no_hod': no_hod_act, 'action_ids': ids, 'parts': parts,
              'flashes': flashes, 'duplicate': False}
    return _finish_band_mail(result, token, back, 'email_hod')


def _comment_tag(stars):
    """Positive / Neutral / Needs improvement from the 1-5 star rating the writer gave
    (the same rule the teacher-facing results use). No stars -> not rated."""
    if not stars:
        return 'unrated', 'Not rated'
    if stars >= 4:
        return 'pos', 'Positive'
    if stars == 3:
        return 'neu', 'Neutral'
    return 'need', 'Needs improvement'


def _dean_result_report(teacher_id, form_id=None):
    """The HOD-style result report (counts per rating + percentage per question) for one
    teacher, limited to the Dean's own departments.

    ``form_id`` narrows it to one form; without it every in-scope form of the teacher is
    included.  A form that is outside the Dean's departments, or belongs to another
    teacher, is a 404, so a Dean cannot probe other departments."""
    from . import scoring
    from .hod import _result_report
    user = current_user()
    branch_ids = [b['id'] for b in _dean_branches(user)]
    if not branch_ids:
        abort(403)
    if form_id:
        active_form_ids = {
            row['form_id'] for row in _active_scores(
                branch_ids, teacher_user_id=teacher_id)
        }
        if form_id not in active_form_ids:
            abort(404)
        form_ids = [form_id]
    else:
        rows = _active_scores(
            branch_ids, teacher_user_id=teacher_id, min_responses=1)
        form_ids = list(dict.fromkeys(r['form_id'] for r in rows))
        if not form_ids:
            abort(404)
    entries, comments, first = [], [], None
    for fid in form_ids:
        rep = _result_report(fid, branch_ids=branch_ids)
        if rep['row'].get('teacher_user_id') != teacher_id:
            abort(404)
        first = first or rep
        entries += rep['entries']
        comments.append((fid, rep['session_ids']))
    return first, entries, comments


@bp.route('/performance/faculty/<int:teacher_id>/result')
@role_required('dean')
def performance_result(teacher_id):
    """Result popup body (HTML fragment) for one teacher, loaded by the Performance page.

    Same layout as the HOD popup (hod_result_modal.html): the teacher feedback report
    with Excellent / Good / Average / Below average / Poor counts per question, the
    No. of Students / Average row, anonymous Suggestions and a Download PDF button."""
    from .hod import _result_comments
    form_id = request.args.get('form_id', type=int)
    first, entries, per_form = _dean_result_report(teacher_id, form_id)
    comments = []
    for fid, session_ids in per_form:
        comments += _result_comments(fid, session_ids)
    return render_template(
        'hod_result_modal.html', entries=entries, comments=comments,
        teacher_name=first['teacher_name'], emp_code=first['emp_code'],
        pdf_url=url_for('dean.performance_result_pdf', teacher_id=teacher_id, form_id=form_id),
        # Dean-only extra: keep the shortcut that the old Dean popup had.
        action_url=url_for('dean.action_new', teacher_id=teacher_id,
                           form_id=form_id or per_form[0][0]),
        stats_url=url_for('dean.teacher_stats', uid=teacher_id))


@bp.route('/performance/faculty/<int:teacher_id>/result/pdf')
@role_required('dean')
def performance_result_pdf(teacher_id):
    """The popup's "Download PDF": the same one-page report format as the HOD / teacher report."""
    from . import teacher_report
    form_id = request.args.get('form_id', type=int)
    first, entries, _per_form = _dean_result_report(teacher_id, form_id)
    if not entries:
        abort(404)
    data = teacher_report.build_pdf([{
        'name': first['teacher_name'], 'emp_code': first['emp_code'], 'entries': entries}])
    audit('dean.result.pdf', 'users', teacher_id, 'Result PDF downloaded')
    return teacher_report.pdf_response(data, first['emp_code'] or first['teacher_name'])


@bp.route('/performance/faculty/<int:teacher_id>')
@role_required('dean')
def performance_detail(teacher_id):
    from . import scoring
    user = current_user()
    branches = _dean_branches(user)
    branch_ids = [b['id'] for b in branches]
    if not branch_ids:
        abort(403)
    rows = _active_scores(branch_ids, teacher_user_id=teacher_id)
    teacher = db.query(
        "SELECT id, name, emp_code FROM users WHERE id=? AND role IN ('teacher','hod')",
        (teacher_id,), one=True)
    if not teacher or not rows:
        abort(404)
    cards = _detail_cards(rows, teacher_id)
    profile = db.query(
        'SELECT id, name, emp_code, designation, email FROM users WHERE id=?',
        (teacher_id,), one=True)
    back_branch = next((r.get('branch_id') for r in rows if r.get('branch_id')), None)
    return render_template('dean_performance_detail.html', user=user, teacher=teacher,
                           profile=profile, rows=rows, cards=cards,
                           back_branch=back_branch, branches=branches)


def _all_comments(form_id, session_ids):
    """Every anonymous written comment of a form (this teacher's sessions only)."""
    from . import services
    return services.comments_with_stars(form_id, session_ids)


def _detail_cards(rows, teacher_id=None):
    """Per-form view model for the Dean's faculty page (same facts as the teacher's
    results page): eligible / responded / not submitted, marks, rating counts and
    per-question distributions.  Reads aggregate counts only - never individual
    answers or comments - so anonymity is untouched."""
    from . import scoring, services
    fids = [r['form_id'] for r in rows]
    if not fids:
        return []
    elig_map = services.eligible_counts_for_forms(fids)
    fm_map = scoring.form_marks_bulk(fids, elig_map)
    ph = _in_clause(fids)
    meta = {m['id']: m for m in db.query(
        f"""SELECT ff.id, b.name AS branch_name, b.code AS branch_code,
                   t.code AS timetable, s.number AS semester, ay.name AS academic_year
            FROM feedback_forms ff
            LEFT JOIN department_labels b ON b.id=ff.branch_id
            LEFT JOIN timetables t ON t.id=ff.timetable_id
            LEFT JOIN semesters s ON s.id=ff.semester_id
            LEFT JOIN academic_years ay ON ay.id=ff.academic_year_id
            WHERE ff.id IN ({ph})""", tuple(fids))}
    cards = []
    for r in rows:
        fid = r['form_id']
        eligible = elig_map.get(fid, 0)
        fm = fm_map.get(fid) or {}
        responded = fm.get('students') or r.get('response_count') or 0
        # Rating-wise answer counts across all rating questions.
        totals, order = {}, []
        for c in r.get('criteria') or []:
            for lbl, d in (c.get('distribution') or {}).items():
                if lbl not in totals:
                    totals[lbl] = 0
                    order.append(lbl)
                totals[lbl] += d.get('count') or 0
        grand = sum(totals.values())
        n = len(order)
        distribution = [{
            'label': lbl, 'count': totals[lbl],
            'pct': round(100.0 * totals[lbl] / grand, 1) if grand else 0.0,
            'rank': max(1, min(5, n - i)),
        } for i, lbl in enumerate(order)]
        score = None if (r.get('hidden') or r.get('overall_score') is None) else r['overall_score']
        tid = teacher_id or r.get('teacher_user_id')
        sids = services.teacher_form_session_ids(tid, fid) if tid else None
        comments = _all_comments(fid, sids) if sids else []
        cards.append({
            'comments': comments,
            'row': r, 'meta': meta.get(fid) or {}, 'eligible': eligible,
            'responded': responded, 'not_submitted': max(eligible - responded, 0),
            'score': score, 'distribution': distribution, 'answer_total': grand,
            'max_count': max([d['count'] for d in distribution] + [1]),
            'obtained': fm.get('obtained'), 'maximum': fm.get('maximum'),
            'closed': fm.get('closed'), 'max_students': fm.get('max_students'),
            'marks_per_question': fm.get('marks_per_question'),
            'question_count': fm.get('question_count') or len(r.get('criteria') or []),
        })
    return cards


# --------------------------------------------------------------------------- #
# Subject-wise multi-round teacher feedback comparison
# --------------------------------------------------------------------------- #
def _comparison_args():
    return (request.args.get('academic_year_id', type=int),
            request.args.get('semester_id', type=int),
            (request.args.get('q') or '').strip())


def _comparison_filter_args(extra=None):
    """Filters carried through every Dean comparison link (None values are dropped by url_for)."""
    ay, sem, q = _comparison_args()
    args = {'academic_year_id': ay, 'semester_id': sem, 'q': q or None,
            'branch_id': request.args.get('branch_id', type=int),
            'hod_id': request.args.get('hod_id', type=int),
            'category': _performance_category(request.args)}
    args.update(extra or {})
    return args


@bp.route('/teachers/<int:uid>/stats')
@role_required('dean')
def teacher_stats(uid):
    """The Admin teacher stats page, limited to teachers with forms in the Dean's branches."""
    from flask import url_for
    from . import scoring
    from .admin import _teacher_stats_page
    user = current_user()
    exact = _exact_employee_id() == uid
    branches = _comparison_branches(user) if exact else _dean_branches(user)
    branch_ids = [b['id'] for b in branches]
    if not branch_ids:
        abort(403)
    scores = scoring.faculty_scores_for_branches if exact else _active_scores
    if not scores(branch_ids, teacher_user_id=uid):
        abort(404)
    teacher = db.query("SELECT * FROM users WHERE id=? AND role='teacher'", (uid,), one=True)
    if not teacher:
        abort(404)
    return _teacher_stats_page(
        teacher, is_admin=False, branch_ids=branch_ids, exclude_archived=not exact,
        history_programs={v.strip().casefold() for b in branches for v in (b['code'], b['name']) if v}
        if exact else None,
        back_url=url_for('dean.comparison', teacher=_teacher_query()) if exact else url_for('dean.performance'),
        back_label='Comparison' if exact else 'Performance')


def _exact_employee_id():
    """Only a complete, unambiguous employee code can include archived terms."""
    code = _teacher_query()
    if not code:
        return None
    matches = db.query("SELECT id FROM users WHERE role='teacher' AND LOWER(TRIM(emp_code))=LOWER(?) LIMIT 2",
                       (code,))
    return matches[0]['id'] if len(matches) == 1 else None


def _teacher_query():
    return (request.args.get('teacher') or '').strip()


def _comparison_branches(user):
    return _dean_branches(user, all_departments=True) if _teacher_query() else _dean_branches(user)


def _dean_comparison_timetable(ids, semester, owner):
    from .hod import _comparison_timetable, _timetable_code_options
    if not owner or owner['whole_dept']:
        return _comparison_timetable(ids, semester)
    if not ids:
        return _comparison_timetable(ids, semester)
    allowed = owner['timetable_ids']
    if not allowed:
        # Legacy allocations can cover a semester without naming a timetable.
        allowed = {r['id'] for r in db.query(
            f"SELECT id, branch_id, semester_id, academic_year_id FROM timetables WHERE branch_id IN ({_in_clause(ids)})",
            tuple(ids)) if _hod_owns(owner, dict(r))}
    codes = _timetable_code_options(ids, semester, allowed_ids=allowed)
    code = (request.args.get('timetable') or '').strip()
    if code and code not in codes:
        abort(400, 'Choose a timetable assigned to this HOD.')
    return codes, code


def _comparison_profiles(ids, branches, hods, owner, **options):
    from . import analytics
    teacher = _teacher_query()
    exact_id = _exact_employee_id()
    if exact_id is not None:
        if options.get('teacher_user_id', exact_id) != exact_id:
            return []
        options.update(teacher_user_id=exact_id, exclude_archived=False)
    if owner:
        options['row_filter'] = lambda row: _hod_owns(owner, row)
        if owner['timetable_ids']:
            options['allowed_timetable_ids'] = owner['timetable_ids']
    profiles = analytics.build_teacher_profiles(ids, teacher_search=teacher, **options)
    if teacher:
        archived = lifecycle.archived_keys(db.get_db()) if exact_id is not None else set()
        codes = {b['id']: b['code'] for b in branches}
        for profile in profiles:
            for subject in profile['subjects']:
                row = subject['assignment']
                dept = codes.get(row['branch_id']) or row['branch_code']
                owners = ', '.join(h['name'] for h in hods if _hod_owns(h, row))
                term = (row['academic_year_id'], row['semester_id'], row['branch_id'])
                if term in archived:
                    dept = f'{dept} (Archived)'
                subject['section'] = ' \u00b7 '.join(filter(None, (
                    subject['section'], dept, 'HOD ' + owners if owners else '')))
    return profiles


def _comparison_departments(user, branches):
    branch_ids = [b['id'] for b in branches]
    branch_id = request.args.get('branch_id', type=int)
    if branch_id not in branch_ids:
        branch_id = None
    hods = _band_hods(user, all_departments=True) if _teacher_query() else _band_hods(user)
    hod_id = request.args.get('hod_id', type=int)
    hod_pick = next((h for h in hods if h['id'] == hod_id), None)
    if request.args.get('hod_id') and not hod_pick:
        abort(403)
    # HOD comes first: it narrows Department, and both narrow Semester.
    dept_choices = branches
    scope_ids = [branch_id] if branch_id else branch_ids
    if hod_pick:
        dept_choices = [b for b in branches if b['id'] in hod_pick['branch_ids']]
        if branch_id not in [b['id'] for b in dept_choices]:
            branch_id = dept_choices[0]['id'] if len(dept_choices) == 1 else None
        scope_ids = [branch_id] if branch_id else [b['id'] for b in dept_choices]
    return scope_ids, dept_choices, branch_id, hods, hod_pick, hod_id


@bp.route('/comparison')
@role_required('dean')
def comparison():
    """Every teacher with closed rounds, with subject-wise round-to-round change.

    Dean-level version of the HOD page: same semester / category pills and
    score-band cards, plus Department and HOD filters because a Dean oversees
    several departments.  Scope always comes from the Dean's own assignments.
    """
    from . import analytics
    user = current_user()
    branches = _comparison_branches(user)
    ay, sem, q = _comparison_args()
    category = _performance_category(request.args)
    from .hod import SCORE_BANDS, _attach_phase_scores
    scope_ids, dept_choices, branch_id, hods, hod_pick, hod_id = _comparison_departments(user, branches)
    semester_ids = _filter_semester_ids(scope_ids, hod_pick, ay)
    if hod_pick and len(semester_ids) == 1:
        sem = next(iter(semester_ids))
    elif sem not in semester_ids:
        sem = None
    codes, timetable = _dean_comparison_timetable(scope_ids, sem, hod_pick)
    if request.args.get('options_only') == '1':
        semesters = db.query('SELECT id, number FROM semesters ORDER BY number')
        return dict(departments=[dict(id=b['id'], code=b['code'], name=b['name']) for b in dept_choices],
                    branch_id=branch_id, semester_id=sem, timetables=codes,
                    semesters=[dict(s) for s in semesters if s['id'] in semester_ids])
    years = db.query('SELECT id, name FROM academic_years ORDER BY name DESC')
    show_results = bool(_teacher_query() or hod_id or branch_id or sem or timetable or any(y['id'] == ay for y in years))
    profiles = _comparison_profiles(
        scope_ids, branches, hods, hod_pick, academic_year_id=ay, semester_id=sem, q=q, timetable_code=timetable,
        exclude_archived=True, comparison_category=category or '', separate_classes=True) if scope_ids and show_results else []
    phase_columns = _attach_phase_scores(profiles)
    # Count each teacher once per band using the same assignments as the table.
    bands = [dict(key=key, label=label, teacher_count=sum(
        any((s.get('band') or {}).get('key') == key for s in p['subjects']) for p in profiles))
        for key, label, _, _ in SCORE_BANDS] if show_results else []
    semesters = db.query('SELECT id, number FROM semesters ORDER BY number')
    semesters = [x for x in semesters if x['id'] in semester_ids]
    no_semesters = bool((hod_pick or branch_id) and not semesters)
    semester_notice = _no_semester_message(
        next((b for b in branches if b['id'] == branch_id), None), hod_pick) if no_semesters else ''
    filters = {'academic_year_id': ay, 'semester_id': sem, 'q': q, 'teacher': _teacher_query(),
               'branch_id': branch_id, 'hod_id': hod_id, 'timetable': timetable or None}
    return render_template(
        'dean_comparison.html', user=user, branches=dept_choices, profiles=profiles,
        phase_columns=phase_columns, branch_id=branch_id, timetable_codes=codes, timetable=timetable,
        show_results=show_results,
        no_semesters=no_semesters, semester_notice=semester_notice,
        years=years, semesters=semesters, filters=filters,
        filters_args={k: v for k, v in filters.items() if v},
        bands=bands, category=category or '', hods=hods)


@bp.route('/comparison/rounds/<int:teacher_id>')
@role_required('dean')
def comparison_rounds(teacher_id):
    """Round-by-round comparison: one card per teacher + subject + class + category."""
    from . import round_comparison as rc
    from .hod import _round_rows, _chart_geometry, COMPARISON_ROLE_ORDER
    user = current_user()
    branches = _comparison_branches(user)
    branch_ids, _, branch_id, _, hod_pick, hod_id = _comparison_departments(user, branches)
    departments = {b['id']: b['code'] for b in branches}
    if not branch_ids:
        abort(403)
    ay, sem, _q = _comparison_args()
    rows = _round_rows(branch_ids, ay, sem)
    if _exact_employee_id() == teacher_id:
        from . import scoring
        # Keep the existing peer set. Only the requested teacher can add history.
        rows = [r for r in rows if r['teacher_user_id'] != teacher_id]
        rows.extend(scoring.faculty_scores_for_branches(
            branch_ids, teacher_user_id=teacher_id, academic_year_id=ay,
            semester_id=sem, min_responses=1))
    timetable = (request.args.get('timetable') or '').strip()
    category = _performance_category(request.args)
    rows = [r for r in rows if (not hod_pick or _hod_owns(hod_pick, r))
            and (not timetable or r.get('class_code') == timetable)
            and (not category or r.get('category') == category)]
    by_form = {r['form_id']: r for r in rows}
    all_series = rc.build_series(rows)
    mine = [s for s in all_series if s['teacher_user_id'] == teacher_id]
    teacher = db.query('SELECT id, name, emp_code FROM users WHERE id=?', (teacher_id,), one=True)
    if not teacher or not mine:
        abort(404)
    cards = []
    mine.sort(key=lambda s: COMPARISON_ROLE_ORDER.get(s['category'], 3))
    for s in mine:
        for result in s['rounds']:
            form = by_form[result['form_id']]
            result['label'] = services.PHASE_LABELS.get(form.get('phase')) or f"Round {result['round_no']}"
        latest = by_form[s['rounds'][-1]['form_id']]
        s['dept_average'] = rc.department_average_by_round(all_series, s)
        cards.append({
            'series': s,
            'department': departments.get(s['branch_id']) or latest.get('branch_code'),
            'timetable': latest.get('class_code') or f"Class {s['timetable_id'] or '-'}",
            'headline': rc.headline(s),
            'rank': rc.department_rank(all_series, s),
            'questions': rc.question_comparison(s),
            'chart': _chart_geometry(s),
        })
    return render_template(
        'dean_round_comparison.html', user=user, teacher=teacher, cards=cards,
        comparison_args=dict(academic_year_id=ay, semester_id=sem, q=_q or None,
                             teacher=_teacher_query() or None, branch_id=branch_id,
                             hod_id=hod_id, timetable=timetable or None, category=category))


@bp.route('/comparison/teacher/<int:teacher_id>')
@role_required('dean')
def comparison_teacher(teacher_id):
    from . import analytics
    user = current_user()
    branches = _comparison_branches(user)
    branch_ids, _, branch_id, hods, hod_pick, hod_id = _comparison_departments(user, branches)
    if not branch_ids:
        abort(403)
    ay, sem, q = _comparison_args()
    category = _performance_category(request.args)
    _, timetable = _dean_comparison_timetable(branch_ids, sem, hod_pick)
    profiles = _comparison_profiles(
        branch_ids, branches, hods, hod_pick, teacher_user_id=teacher_id, academic_year_id=ay, semester_id=sem,
        timetable_code=timetable, exclude_archived=True, comparison_category=category or '', separate_classes=True)
    if not profiles:
        abort(404)
    profile = profiles[0]
    from .hod import _prepare_teacher_charts
    _prepare_teacher_charts(profile, category)
    return render_template(
        'hod_comparison_teacher.html', user=user, profile=profile,
        comparison_args=dict(academic_year_id=ay, semester_id=sem, q=q, branch_id=branch_id,
                             hod_id=hod_id, category=category, timetable=timetable or None, teacher=_teacher_query() or None))


@bp.route('/comparison/pdf/<kind>')
@role_required('dean')
def comparison_pdf(kind):
    """PDF of one teacher (?teacher_id=) or of everyone in scope (kind='all')."""
    from datetime import datetime
    from flask import Response
    from . import analytics, reports
    user = current_user()
    from .hod import _filter_comparison_profiles, _attach_phase_scores
    branches = _comparison_branches(user)
    branch_ids, _, _, hods, hod_pick, _ = _comparison_departments(user, branches)
    if not branch_ids:
        abort(403)
    ay, sem, q = _comparison_args()
    _, timetable = _dean_comparison_timetable(branch_ids, sem, hod_pick)
    category = _performance_category(request.args) or ''
    options = dict(academic_year_id=ay, semester_id=sem, comparison_category=category,
                   timetable_code=timetable, separate_classes=True, exclude_archived=True)
    if kind == 'teacher':
        teacher_id = request.args.get('teacher_id', type=int)
        if not teacher_id:
            abort(400)
        profiles = _comparison_profiles(branch_ids, branches, hods, hod_pick, teacher_user_id=teacher_id, **options)
        if not profiles:
            abort(404)
        profile = profiles[0]
        title = 'Subject-wise feedback comparison - ' + (profile['teacher_name'] or 'Teacher')
        fname = f'comparison_teacher_{teacher_id}.pdf'
    elif kind == 'all':
        profiles = _comparison_profiles(branch_ids, branches, hods, hod_pick, q=q, **options)
        title = 'Subject-wise Feedback Comparison'
        fname = 'comparison_all_teachers.pdf'
    else:
        abort(404)
    _attach_phase_scores(profiles)
    for profile in profiles:
        for subject in profile['subjects']:
            subject.setdefault('role_label', {'main': 'Theory'}.get(category, category.title()) or 'Unspecified')
    if kind == 'all':
        profiles = _filter_comparison_profiles(profiles, request.args.get('band'), request.args.get('trend'))
    pdf = reports.build_comparison_pdf(
        profiles, title,
        generated_at=datetime.now().strftime('%d %b %Y %H:%M'))
    return Response(pdf, mimetype='application/pdf', headers={
        'Content-Disposition': f'inline; filename={fname}'})

# --------------------------------------------------------------------------- #
# Teacher Reports (same module as the HOD's, scoped to the Dean's departments)
# --------------------------------------------------------------------------- #
def _report_teachers(user):
    """Teachers with a closed form in this Dean's departments, each with an access
    code limited to those departments.  ``dept`` lists the Dean's departments the
    teacher has closed forms in (shown as a column, since a Dean sees several)."""
    from . import teacher_report
    branches = _dean_branches(user)
    branch_ids = [b['id'] for b in branches]
    codes = {b['id']: b['code'] for b in branches}
    teachers = teacher_report.teachers_with_reports(branch_ids, exclude_archived=True)
    for t in teachers:
        t['branch_ids'] = branch_ids
        t['access_code'] = (
            teacher_report.teacher_code(t['id'], t['emp_code'], branch_ids)
            if t['emp_code'] else None)
        t['dept'] = ', '.join(sorted(codes[b] for b in t['branches'] if b in codes))
    return teachers


def _report_types():
    """Feedback types ticked in the filter (Main / Second / Lab order).
    Returns (types, error); the filter form always sends ``filtered=1``, so
    ticking nothing is an error while plain links keep meaning "every type"."""
    from . import teacher_report
    picked = {(v or '').strip().lower() for v in request.args.getlist('types')}
    types = [k for k in teacher_report.CATEGORY_KEYS if k in picked]
    if request.args.get('filtered') == '1' and not types:
        return None, 'Tick at least one of Theory, Second or Lab before downloading.'
    return (types or list(teacher_report.CATEGORY_KEYS)), None


def _picked_branch():
    """(branch, error) for the Department dropdown of the download filter.
    Blank means every department in the Dean's scope (branch None); an id outside
    that scope is an error, never a way to read another department."""
    raw = (request.args.get('branch_id') or '').strip()
    if not raw:
        return None, None
    try:
        wanted = int(raw)
    except ValueError:
        return None, 'Choose a department from the list.'
    branch = next((b for b in _dean_branches(current_user()) if b['id'] == wanted), None)
    if not branch:
        return None, 'Choose a department from the list.'
    return branch, None


def _types_label(types):
    from . import teacher_report
    phases, _err = teacher_report.request_phases(request.args)
    branch, _berr = _picked_branch()
    dept = ('_' + re.sub(r'[^A-Za-z0-9]+', '', str(branch['code']))) if branch else ''
    return (('all' if len(types) == 3 else '_'.join(types))
            + teacher_report.phases_label(phases) + dept)


def _report_for(teacher, categories=None, phases=None):
    from . import teacher_report
    return {'name': teacher['name'], 'emp_code': teacher['emp_code'] or '—',
            'entries': teacher_report.report_entries(
                teacher['id'], teacher['branch_ids'], categories, phases,
                exclude_archived=True)}


def _report_teacher_or_404(teacher_id):
    teacher = next((t for t in _report_teachers(current_user())
                    if t['id'] == teacher_id), None)
    if not teacher:
        abort(404)
    return teacher


@bp.route('/teacher-reports')
@role_required('dean')
def teacher_reports():
    from flask import make_response
    user = current_user()
    response = make_response(render_template(
        'dean_teacher_reports.html', teachers=_report_teachers(user),
        branches=_dean_branches(user)))
    response.headers['Cache-Control'] = 'no-store'
    return response


@bp.route('/teacher-reports/access', methods=['POST'])
@role_required('dean')
def teacher_reports_access():
    """Dean switch: allow / stop teachers downloading their own report at the public
    link.  It covers every department in the Dean's scope (the HOD report switch of
    each of those departments is the same switch)."""
    from . import teacher_report
    user = current_user()
    branch_ids = [b['id'] for b in _dean_branches(user)]
    allow = (request.form.get('enabled') or '') == '1'
    teacher_report.set_download_enabled(branch_ids, allow, user['id'])
    audit('dean.teacher_report.access', 'branches', None,
          'Public teacher-report link ' + ('enabled' if allow else 'disabled'))
    flash('Teachers can now download their reports at the public link.' if allow
          else 'The public link is switched off. Teachers can no longer download their reports.',
          'success')
    return redirect(url_for('dean.teacher_reports'))


@bp.route('/teacher-reports/<int:teacher_id>.pdf')
@role_required('dean')
def teacher_report_pdf(teacher_id):
    from . import teacher_report
    teacher = _report_teacher_or_404(teacher_id)
    data = teacher_report.build_pdf([_report_for(teacher)])
    audit('dean.teacher_report.download', 'users', teacher_id, 'Dean downloaded teacher report')
    return teacher_report.pdf_response(data, teacher['emp_code'] or str(teacher_id))


@bp.route('/teacher-reports/<int:teacher_id>/average.pdf')
@role_required('dean')
def teacher_report_average(teacher_id):
    """Overall average summary: ``?view=1`` shows it in the browser, else it downloads."""
    from . import teacher_report
    teacher = _report_teacher_or_404(teacher_id)
    data = teacher_report.build_average_pdf(_report_for(teacher))
    view = request.args.get('view') == '1'
    audit('dean.teacher_report.average', 'users', teacher_id,
          f"Dean {'viewed' if view else 'downloaded'} teacher average summary")
    response = teacher_report.pdf_response(data, f"average_{teacher['emp_code'] or teacher_id}")
    if view:
        response.headers['Content-Disposition'] = response.headers[
            'Content-Disposition'].replace('attachment', 'inline', 1)
    return response


def _filtered_reports():
    """(reports, types, redirect) for the "all teachers" downloads: only the ticked
    feedback types, and only teachers who have at least one such form."""
    from . import teacher_report
    types, error = _report_types()
    phases, phase_error = teacher_report.request_phases(request.args)
    branch, branch_error = _picked_branch()
    if error or phase_error or branch_error:
        flash(error or phase_error or branch_error, 'error')
        return None, None, redirect(url_for('dean.teacher_reports'))
    teachers = _report_teachers(current_user())
    if branch:      # one department: its teachers, and only the forms of that department
        teachers = [dict(t, branch_ids=[branch['id']]) for t in teachers
                    if branch['id'] in t['branches']]
    reports = [r for r in (_report_for(t, types, phases) for t in teachers)
               if r['entries']]
    if not reports:
        names = ', '.join(t.title() for t in types)
        where = (' for ' + ' / '.join(teacher_report.PHASE_NAMES[k] for k in phases)
                 if phases else '')
        if branch:
            where += f" in {branch['code']}"
        flash(f'No closed {names} feedback forms{where} to download.', 'error')
        return None, None, redirect(url_for('dean.teacher_reports'))
    return reports, types, None


@bp.route('/teacher-reports/all-averages.pdf')
@role_required('dean')
def teacher_report_averages_all():
    from . import teacher_report
    reports, types, back = _filtered_reports()
    if back:
        return back
    data = teacher_report.build_average_pdf(*reports)
    audit('dean.teacher_report.average_all', 'users', None,
          f'Dean downloaded average summaries of {len(reports)} teacher(s) [{_types_label(types)}]')
    return teacher_report.pdf_response(data, f'all_teachers_average_{_types_label(types)}')


@bp.route('/teacher-reports/all-with-average.pdf')
@role_required('dean')
def teacher_reports_all_with_average():
    from . import teacher_report
    reports, types, back = _filtered_reports()
    if back:
        return back
    data = teacher_report.build_pdf(reports, with_average=True)
    audit('dean.teacher_report.download_all_with_average', 'users', None,
          f'Dean downloaded reports with averages of {len(reports)} teacher(s) [{_types_label(types)}]')
    return teacher_report.pdf_response(data, f'all_teachers_with_average_{_types_label(types)}')


@bp.route('/teacher-reports/all.pdf')
@role_required('dean')
def teacher_reports_all():
    from . import teacher_report
    reports, types, back = _filtered_reports()
    if back:
        return back
    data = teacher_report.build_pdf(reports)
    audit('dean.teacher_report.download_all', 'users', None,
          f'Dean downloaded reports of {len(reports)} teacher(s) [{_types_label(types)}]')
    return teacher_report.pdf_response(data, f'all_teachers_{_types_label(types)}')


@bp.route('/teacher-reports/all-comments.pdf')
@role_required('dean')
def teacher_reports_all_comments():
    """Written comments only, every teacher in the Dean's scope, ticked types only."""
    from . import teacher_report
    reports, types, back = _filtered_reports()
    if back:
        return back
    reports = [r for r in reports if any(e['comments'] for e in r['entries'])]
    if not reports:
        names = ', '.join(t.title() for t in types)
        flash(f'No written comments in the closed {names} feedback forms.', 'error')
        return redirect(url_for('dean.teacher_reports'))
    from . import management_suggestions
    data = management_suggestions.build_from_reports(reports)
    audit('dean.teacher_report.comments_all', 'users', None,
          f'Dean downloaded comments of {len(reports)} teacher(s) [{_types_label(types)}]')
    return teacher_report.pdf_response(data, f'suggestions_to_management_{_types_label(types)}')


def _suggestions_branches():
    """(branches, types, error_response) for the Suggestions-to-Management Excel."""
    from . import management_suggestions
    reports, types, back = _filtered_reports()
    if back:
        return None, None, back
    reports = [r for r in reports if any(e['comments'] for e in r['entries'])]
    if not reports:
        names = ', '.join(t.title() for t in types)
        flash(f'No written comments in the closed {names} feedback forms.', 'error')
        return None, None, redirect(url_for('dean.teacher_reports'))
    return management_suggestions.branches_from_reports(reports), types, None


@bp.route('/teacher-reports/suggestions-preview')
@role_required('dean')
def teacher_reports_suggestions_preview():
    """JSON for the column-picker dialog: the same rows the Excel will hold."""
    from . import management_suggestions
    branches, _types, back = _suggestions_branches()
    if back:
        return jsonify({'error': 'No written comments for the ticked feedback types.'}), 404
    cols = management_suggestions.pick_columns(request.args.get('cols'))
    return jsonify(management_suggestions.preview_data(branches, cols))


@bp.get('/teacher-reports/raw.xlsx')
@role_required('dean')
def teacher_reports_raw():
    from . import management_suggestions, raw_report, teacher_report
    types, error = _report_types()
    phases, phase_error = teacher_report.request_phases(request.args)
    branch, branch_error = _picked_branch()
    if error or phase_error or branch_error:
        flash(error or phase_error or branch_error, 'error')
        return redirect(url_for('dean.teacher_reports'))
    branches = [branch] if branch else _dean_branches(current_user())
    split = request.args.get('layout') == 'subject'
    data = raw_report.build([b['id'] for b in branches], types, phases, split,
                            merge=request.args.get('flat') != '1')
    if not data:
        flash('No responses on closed forms match the selected filters.', 'info')
        return redirect(url_for('dean.teacher_reports'))
    name = 'raw_report_' + ('by_subject_' if split else '') + _types_label(types)
    audit('dean.teacher_report.raw', 'users', None, name)
    return management_suggestions.xlsx_response(data, name)


@bp.route('/teacher-reports/suggestions.xlsx')
@role_required('dean')
def teacher_reports_suggestions_xlsx():
    """Suggestions to Management as Excel: ticked columns, one sheet per branch."""
    from . import management_suggestions
    branches, types, back = _suggestions_branches()
    if back:
        return back
    cols = management_suggestions.pick_columns(request.args.get('cols'))
    audit('dean.teacher_report.suggestions_xlsx', 'users', None,
          f'Dean downloaded Suggestions to Management Excel [{_types_label(types)}]')
    return management_suggestions.xlsx_response(
        management_suggestions.build_xlsx(branches, cols),
        f'suggestions_to_management_{_types_label(types)}')
