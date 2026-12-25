"""Student dashboard and feedback submission."""
from uuid import uuid4

from flask import (Blueprint, current_app, flash, redirect, render_template, request,
                   session, url_for)

from . import authenticator, complaints, db, photos, services, verification
from .security import (audit, current_user, is_safe_next, logout_user, role_required,
                       student_college_email)

bp = Blueprint('student', __name__, url_prefix='/student')


def _enrollment_context(user_id):
    """Prefer the latest live timetable. Keep archived history clearly labelled."""
    row = db.query("""SELECT t.code AS timetable, b.code AS branch, b.name AS branch_name,
            s.number AS semester, ay.name AS academic_year, t.is_btech,
            sl.status AS term_status, sl.graduated
        FROM enrollments e
        JOIN timetables t ON t.id=e.timetable_id
        JOIN department_labels b ON b.id=t.branch_id
        JOIN semesters s ON s.id=t.semester_id
        LEFT JOIN academic_years ay ON ay.id=t.academic_year_id
        LEFT JOIN semester_lifecycle sl ON sl.academic_year_id=t.academic_year_id
            AND sl.semester_id=t.semester_id AND sl.branch_id=t.branch_id
        WHERE e.student_user_id=? AND e.is_deleted=0 AND t.is_deleted=0
        ORDER BY CASE WHEN sl.status='archived' THEN 1 ELSE 0 END,
                 COALESCE(ay.name, '') DESC, s.number DESC, e.id DESC LIMIT 1""",
        (user_id,), one=True)
    if not row:
        return None
    ctx = dict(row)
    n = ctx['semester']
    btech = (ctx['branch'] or '').upper().startswith('BTECH')
    if (btech or ctx['is_btech'] or ctx['graduated']) and 1 <= n <= 8:
        year = _year_from_semester(n)
        ctx['study'] = f"{'I II III IV'.split()[year-1]} Year · Semester {'I II III IV V VI VII VIII'.split()[n-1]} ({year}-{1+(n-1)%2})"
        start = (ctx['academic_year'] or '')[:4]
        if start.isdigit():
            batch = int(start) - year + 1
            ctx['batch'] = f'{batch}–{batch+4}'
    return ctx


def _year_from_semester(semester):
    if not semester:
        return None
    return (int(semester) + 1) // 2


def _deadline_ticker(pending):
    """One deadline per phase (the soonest open, unsubmitted one) for the scrolling ticker."""
    from datetime import datetime
    now = datetime.utcnow()
    items = []
    for f in pending:
        raw = f.get('deadline_at')
        if not raw:
            continue
        try:
            left = (datetime.fromisoformat(str(raw)[:19]) - now).total_seconds()
        except ValueError:
            continue
        if left <= 0:
            continue
        phase = _phase_of(f)
        items.append({'phase': phase, 'title': PHASE_TITLES[phase], 'deadline_at': raw,
                      'level': 'urgent' if left < 86400 else ('soon' if left < 3 * 86400 else 'ok'),
                      'left': left})
    soonest = {}
    for item in sorted(items, key=lambda i: i['left']):
        soonest.setdefault(item['phase'], item)
    return [soonest[key] for key in PHASE_TITLES if key in soonest]


FINISHED_MESSAGE = 'Thank you! Your feedback is complete and you have been logged out.'


def _has_open_feedback(student_id):
    return any(f['status'] == 'open' and not f['submission_id']
               for f in services.student_forms(student_id))


def finish_session(message=FINISHED_MESSAGE):
    """End the student's login once all feedback (and the complaint step) is done."""
    logout_user()          # clears the whole session, including the anonymous-mode flags
    flash(message, 'success')
    return redirect(url_for('auth.landing'))


PHASE_TITLES = {'phase1': 'Phase 1 feedback', 'phase2': 'Phase 2 feedback',
                'other': 'Other feedback'}


def _phase_of(form):
    """'phase1' / 'phase2', or 'other' for a form with no phase."""
    return form.get('phase') if form.get('phase') in services.PHASE_LABELS else 'other'


def _phase_forms(student_id, phase_key, forms=None):
    """Open, unanswered forms of one phase in answering order.

    Each subject's theory (Main) form is followed straight away by its Lab form, subject by
    subject in timetable order. Second Faculty forms come last, after every theory and lab form.
    Anything else keeps the timetable order of student_forms().
    """
    forms = services.student_forms(student_id) if forms is None else forms
    items = [f for f in forms if f['status'] == 'open' and not f['submission_id']
             and _phase_of(f) == phase_key]

    def subject_key(f):
        return (f.get('timetable'), f.get('subject_code'))

    subject_no = {}
    for f in items:
        if f.get('category_key') in ('main', 'lab'):
            subject_no.setdefault(subject_key(f), len(subject_no))

    def sort_key(pair):
        pos, f = pair
        cat = f.get('category_key')
        if cat == 'second':
            return (1, pos, 0)
        side = 0 if cat == 'main' else 1
        return (0, subject_no.get(subject_key(f), len(subject_no)), side, pos)

    return [f for _, f in sorted(enumerate(items), key=sort_key)]


def _phase_groups(pending):
    """One entry per phase that still has forms waiting, for the dashboard buttons."""
    groups = []
    for key in PHASE_TITLES:
        items = [f for f in pending if _phase_of(f) == key]
        if not items:
            continue
        deadlines = [f['deadline_at'] for f in items if f.get('deadline_at')]
        counts = []
        for cat in services.CATEGORY_ORDER:
            n = sum(1 for f in items if f['category_key'] == cat)
            if n:
                counts.append({'label': services.CATEGORY_LABELS[cat], 'n': n})
        groups.append({'key': key, 'title': PHASE_TITLES[key], 'count': len(items),
                       'counts': counts, 'deadline': min(deadlines) if deadlines else None})
    return groups


@bp.route('/')
@role_required('student')
def dashboard():
    user = current_user()
    # An archived semester's forms are hidden so the counts start afresh each semester.
    forms = services.student_forms(user['id'], include_archived=False)
    services.add_student_feedback_reminders(user['id'], forms)
    ctx = _enrollment_context(user['id'])
    pending = [f for f in forms if f['status'] == 'open' and not f['submission_id']]
    submitted = [f for f in forms if f['submission_id']]
    closed = [f for f in forms if f['status'] in ('closed', 'archived') and not f['submission_id']]
    # Pending feedback is offered as one button per phase (see phase_feedback), not form by form.
    phase_groups = _phase_groups(pending)
    sections = [{'key': 'all', 'pending': pending, 'submitted': submitted, 'closed': closed}] \
        if forms else []
    # The selected category filters only the history.
    history = []
    for key in services.CATEGORY_ORDER:
        in_cat = [f for f in forms if f['category_key'] == key]
        if in_cat:
            history.append({
                'key': key, 'label': services.CATEGORY_LABELS[key], 'hint': services.CATEGORY_HINTS[key],
                'pending': [f for f in in_cat if f in pending],
                'submitted': [f for f in in_cat if f in submitted],
                'closed': [f for f in in_cat if f in closed]})
    chosen = request.args.get('cat')
    active_cat = next((h for h in history if h['key'] == chosen), history[0] if history else None)
    return render_template('student_dashboard.html', user=user, ctx=ctx,
                           history=history, active_cat=active_cat,
                           pending=pending, submitted=submitted, closed=closed,
                           sections=sections, phase_groups=phase_groups,
                           deadline_ticker=_deadline_ticker(pending),
                           total=len(forms), year=_year_from_semester(ctx['semester'] if ctx else None))


@bp.post('/complaints')
@role_required('student')
def report_issue():
    return complaints.submit(current_user()['id'])


# --------------------------------------------------------------------------- #
# Step C: authenticator code before feedback forms marked "Authentication Required"
# --------------------------------------------------------------------------- #
# The verified state lives in the signed session. It lasts for this login session only:
# logout, a new login, the idle timeout (30 min) or the session maximum (8 h) clear it.
FEEDBACK_CODE_KEY = 'feedback_code_ok'
DONE_FORMS_KEY = 'feedback_done_forms'     # forms submitted in this sitting, in order
ID_SEEN_KEY = 'feedback_id_ok'            # the anonymous ID was shown in this login session


def _needs_code(form_id):
    row = db.query('SELECT auth_required FROM feedback_forms WHERE id=?', (form_id,), one=True)
    return bool(row and row['auth_required'])


def _feedback_gate(user, form_id, next_url=None):
    """A redirect before a feedback form: the authenticator code if the form needs it,
    otherwise the anonymous ID reveal (once per login session, like the code)."""
    if _needs_code(form_id):
        if session.get(FEEDBACK_CODE_KEY):
            return None
        if not authenticator.is_active(user['id']):
            flash('Set up your authenticator app before giving this feedback.', 'warning')
            return redirect(url_for('auth.setup_authenticator'))
        return redirect(url_for('student.verify_code',
                                next=next_url or url_for('student.view_form', form_id=form_id)))
    if session.get(ID_SEEN_KEY):
        return None
    return redirect(url_for('student.anonymous_id',
                            next=next_url or url_for('student.view_form', form_id=form_id)))


@bp.route('/anonymous-id')
@role_required('student')
def anonymous_id():
    """Show the random anonymous ID before a feedback form that needs no authenticator code."""
    user = current_user()
    nxt = request.args.get('next') or url_for('student.dashboard')
    if not is_safe_next(nxt):
        nxt = url_for('student.dashboard')
    session[ID_SEEN_KEY] = True
    return render_template('feedback_verify.html', user=user, next=nxt,
                           can_email=False, email_mode=False, id_only=True)


@bp.route('/verify-code', methods=['GET', 'POST'])
@role_required('student')
def verify_code():
    """Ask for the current code from the student's authenticator app."""
    user = current_user()
    nxt = request.values.get('next') or url_for('student.dashboard')
    if not is_safe_next(nxt):
        nxt = url_for('student.dashboard')
    if not authenticator.is_active(user['id']):
        return redirect(url_for('auth.setup_authenticator'))
    email = student_college_email(user['roll'])
    can_email = bool(email and user.get('email_verified') and email == (user['email'] or '').lower())
    action = request.form.get('action', 'authenticator')
    email_mode = action in ('send_email', 'verify_email') and can_email

    def page():
        return render_template('feedback_verify.html', user=user, next=nxt,
                               can_email=can_email, email_mode=email_mode)

    if request.method == 'POST':
        if action in ('send_email', 'verify_email'):
            if not can_email:
                flash('A verified college email is required for this option.', 'error')
                return page()
            if action == 'send_email':
                error = verification.send_student_code(user, email, verification.STUDENT_FEEDBACK)
                flash(error or 'Check your college inbox. The code expires in 10 minutes.',
                      'error' if error else 'info')
                return page()
            challenge = session.get('feedback_email_challenge')
            code = request.form.get('code', '').strip()
            ok = (challenge and code.isascii() and code.isdigit() and len(code) == 6
                  and verification.feedback_email_code(user['id'], email, challenge, code))
            if not ok:
                flash('That email code is invalid or expired. Enter the latest code from this browser.', 'error')
                return page()
        else:
            try:
                ok, reason = authenticator.verify_second_factor(user['id'], request.form.get('code'))
            except authenticator.AuthenticatorConfigError:
                # TOTP_ENCRYPTION_KEY is missing, malformed, or not the key this student's
                # secret was saved with. Show a message instead of a 500 page.
                current_app.logger.exception('Authenticator secret could not be read for user %s',
                                             user['id'])
                flash('Authenticator verification is not available right now. '
                      'Please contact the administrator.', 'error')
                return page()
        if ok:
            session.pop('feedback_email_challenge', None)
            session[FEEDBACK_CODE_KEY] = True
            # Recorded without any form, so the audit trail does not link a student to feedback.
            audit('user.feedback_code_verified', 'users', user['id'],
                  'Email code accepted for feedback' if email_mode else 'Authenticator code accepted for feedback')
            return redirect(nxt)
        if reason == 'locked':
            flash('Too many incorrect codes. Please wait a few minutes and try again.', 'error')
        else:
            flash('That code is not correct. Check your authenticator app and try again.', 'error')
    return page()


@bp.route('/form/<int:form_id>')
@role_required('student')
def view_form(form_id):
    user = current_user()
    form = services.student_form(user['id'], form_id)
    if not form:
        flash('That feedback form is not available to you.', 'error')
        return redirect(url_for('student.dashboard'))
    if form.get('locked'):
        flash('Please finish your earlier feedback for this course first.', 'warning')
        return redirect(url_for('student.dashboard'))
    already = db.query('SELECT * FROM submissions WHERE form_id=? AND student_user_id=?',
                       (form_id, user['id']), one=True)
    # The authenticator code protects filling in a form. A form already submitted only shows
    # "Feedback already submitted" (no answers), so View needs no code.
    gate = None if already else _feedback_gate(user, form_id)
    if gate:
        return gate
    questions = services.form_questions(form_id)
    # After the code, an open form is shown on its own page without the student's details.
    anon = bool(_needs_code(form_id) and not already and form['status'] == 'open')
    # Reached with "Previous": show the form you already submitted, read-only, still in the
    # anonymous layout (no name or roll number in the top bar). Answers are stored without any
    # student id, so they cannot be shown or changed.
    review = bool(already and request.args.get('review') == '1')
    if review and _needs_code(form_id):
        anon = True
    # The button says "Next feedback form" while other open forms are still waiting for this
    # student, and "Submit feedback" on the last one (same rule submit() uses to finish).
    has_next = (not already) and any(
        f['status'] == 'open' and not f['submission_id'] and f['id'] != form_id
        for f in services.student_forms(user['id']))
    # "Previous" returns to the form the student just submitted in this sitting, so the first
    # form of a sitting has none (forms from earlier logins do not count).
    done = list(session.get(DONE_FORMS_KEY, []))
    if form_id in done:
        pos = done.index(form_id)
        prev_form_id = done[pos - 1] if pos > 0 else None
        later = done[pos + 1] if pos + 1 < len(done) else None
    else:
        prev_form_id = done[-1] if done else None
        later = None
    forward_url = None
    if review:
        if later:
            forward_url = url_for('student.view_form', form_id=later, review=1)
        else:
            pending = [f for f in services.student_forms(user['id'])
                       if f['status'] == 'open' and not f['submission_id'] and not f.get('locked')]
            if pending:
                forward_url = url_for('student.view_form', form_id=pending[0]['id'], from_feedback=1)
            elif anon:
                forward_url = url_for('student.anonymous_submitted')
            else:
                forward_url = url_for('student.dashboard')
    # Every open form is anonymous now (the ID is shown first), so hide the name and roll number
    # in the top bar. The flow variable `anon` above is unchanged.
    show_anon = anon or (not already and form['status'] == 'open')
    return render_template('student_form.html', user=user, form=form, questions=questions,
                           default_instructions=services.DEFAULT_INSTRUCTIONS, anon=show_anon,
                           prev_form_id=prev_form_id, review=review, forward_url=forward_url,
                           has_next=has_next, already=already, teacher_has_photo=photos.has_any_photo(form.get('teacher_emp')),
                           feedback_arrival=request.args.get('from_feedback') == '1')


@bp.route('/form/<int:form_id>/submit', methods=['POST'])
@role_required('student')
def submit(form_id):
    user = current_user()
    gate = _feedback_gate(user, form_id)
    if gate:
        return gate
    anon = _needs_code(form_id)
    ok, message = services.submit_feedback(user['id'], form_id, request.form)
    if ok:
        session[DONE_FORMS_KEY] = [i for i in session.get(DONE_FORMS_KEY, []) if i != form_id] + [form_id]
        # Auto-open the next pending form after submit. For a protected (anonymous) form the
        # authenticator code was already accepted for this login session, so the student
        # is taken straight to the next form without being asked for a code again.
        forms = services.student_forms(user['id'])
        pending = [f for f in forms
                   if f['status'] == 'open' and not f['submission_id']
                   and f['id'] != form_id and not f.get('locked')]
        # The complaint form is offered only once the student has finished a feedback phase
        # and has not yet used that phase's single complaint.
        if (not any(f['status'] == 'open' and not f['submission_id'] for f in forms)
                and complaints.eligible_phase(user['id'], forms=forms)):
            session['final_complaint_key'] = uuid4().hex
        else:
            session.pop('final_complaint_key', None)
        if anon:
            if pending:
                return redirect(url_for('student.view_form', form_id=pending[0]['id'],
                                        from_feedback=1))
            # Nothing left to fill in: show the "submitted" page with the Log out option.
            return redirect(url_for('student.anonymous_submitted'))
        if pending:
            flash(message, 'success')
            flash('Opening your next pending form…', 'info')
            return redirect(url_for('student.view_form', form_id=pending[0]['id'], from_feedback=1))
        if session.get(ID_SEEN_KEY) and not any(
                f['status'] == 'open' and not f['submission_id'] for f in forms):
            return redirect(url_for('student.anonymous_submitted'))
        if session.get('final_complaint_key'):
            flash(message, 'success')
            return redirect(url_for('student.completed_complaint'))
        if not any(f['status'] == 'open' and not f['submission_id'] for f in forms):
            # Everything done and no complaint to offer: progress, then the anonymous-ID logout.
            flash(message, 'success')
            return redirect(url_for('student.progress'))
        flash(message, 'success')
        return redirect(url_for('student.dashboard'))
    flash(message, 'error')
    # Re-render preserving the student's answers so nothing is lost.
    form = services.student_form(user['id'], form_id)
    if not form:
        return redirect(url_for('student.dashboard'))
    questions = services.form_questions(form_id)
    return render_template('student_form.html', user=user, form=form, questions=questions,
                           default_instructions=services.DEFAULT_INSTRUCTIONS,
                           already=None, form_data=request.form,
                           anon=anon and form['status'] == 'open',
                           teacher_has_photo=photos.has_any_photo(form.get('teacher_emp')))


def _form_name(form):
    parts = [form.get('subject_name') or form.get('subject_code'), form.get('teacher_name')]
    return ' · '.join([form.get('category_label') or 'Feedback'] + [p for p in parts if p])


def _render_phase(user, phase_key, items, form_data=None, start=0):
    panels = [{'form': f, 'questions': services.form_questions(f['id']),
               'has_photo': photos.has_any_photo(f.get('teacher_emp'))} for f in items]
    anon = any(_needs_code(f['id']) for f in items)
    # Phase forms are always anonymous (ID first), so the top bar never shows the roll number.
    return render_template('student_phase.html', user=user, phase_key=phase_key,
                           title=PHASE_TITLES[phase_key], panels=panels, anon=True,
                           default_instructions=services.DEFAULT_INSTRUCTIONS,
                           form_data=form_data, start=start)


def _phase_context(user, phase_key):
    """(items, redirect): the forms of this phase, or where to send the student instead."""
    if phase_key not in PHASE_TITLES:
        flash('That feedback phase was not found.', 'error')
        return None, redirect(url_for('student.dashboard'))
    items = _phase_forms(user['id'], phase_key)
    if not items:
        flash('You have no pending feedback in this phase.', 'info')
        return None, redirect(url_for('student.dashboard'))
    # One authenticator code covers every protected form of the phase.
    next_url = url_for('student.phase_feedback', phase_key=phase_key)
    for f in items:
        gate = _feedback_gate(user, f['id'], next_url)
        if gate:
            return None, gate
    return items, None


@bp.route('/phase/<phase_key>')
@role_required('student')
def phase_feedback(phase_key):
    """All pending forms of one phase, one after another (Main, Second Faculty, Lab)."""
    user = current_user()
    items, other = _phase_context(user, phase_key)
    if other:
        return other
    return _render_phase(user, phase_key, items)


@bp.post('/phase/<phase_key>/submit')
@role_required('student')
def submit_phase(phase_key):
    """Save every form of the phase from one Submit, in the same order they were shown."""
    user = current_user()
    items, other = _phase_context(user, phase_key)
    if other:
        return other
    anon = any(_needs_code(f['id']) for f in items)
    # Check every form first, so a missing answer on the last one saves nothing.
    for index, f in enumerate(items):
        error = services.check_answers(f['id'], request.form)
        if error:
            flash(f'{_form_name(f)}: {error}', 'error')
            return _render_phase(user, phase_key, items, form_data=request.form, start=index)
    done, message = [], ''
    # Shown as Theory, Lab, ..., Second Faculty last, but saved as Theory, Second, Lab:
    # the lock rule (services.feedback_locked) only opens a Lab after its Second Faculty form.
    save_order = {'second': 1, 'lab': 2}
    for f in sorted(items, key=lambda form: save_order.get(form.get('category'), 0)):
        ok, message = services.submit_feedback(user['id'], f['id'], request.form)
        if not ok:
            if done:
                flash(f'{len(done)} of {len(items)} forms were saved. '
                      'Please finish the rest below.', 'warning')
            flash(f'{_form_name(f)}: {message}', 'error')
            session[DONE_FORMS_KEY] = [i for i in session.get(DONE_FORMS_KEY, []) if i not in done] + done
            left = _phase_forms(user['id'], phase_key)
            if left:
                return _render_phase(user, phase_key, left, form_data=request.form)
            return redirect(url_for('student.dashboard'))
        done.append(f['id'])
    session[DONE_FORMS_KEY] = [i for i in session.get(DONE_FORMS_KEY, []) if i not in done] + done
    return _after_phase_submit(user, anon, message)


def _after_phase_submit(user, anon, message):
    """Where the student goes once a whole phase is saved (same rules as submit())."""
    forms = services.student_forms(user['id'])
    waiting = any(f['status'] == 'open' and not f['submission_id'] for f in forms)
    if not waiting and complaints.eligible_phase(user['id'], forms=forms):
        session['final_complaint_key'] = uuid4().hex
    else:
        session.pop('final_complaint_key', None)
    if anon:
        if waiting:
            return redirect(url_for('student.progress'))
        return redirect(url_for('student.anonymous_submitted'))
    if session.get(ID_SEEN_KEY) and not waiting:
        return redirect(url_for('student.anonymous_submitted'))
    if session.get('final_complaint_key'):
        flash(message, 'success')
        return redirect(url_for('student.completed_complaint'))
    if not waiting:
        flash(message, 'success')
        return redirect(url_for('student.progress'))
    flash(message, 'success')
    return redirect(url_for('student.dashboard'))


@bp.route('/anonymous/submitted')
@role_required('student')
def anonymous_submitted():
    """First page after the last form: "Feedback submitted" with the anonymous ID.

    Holds no student, form or answer details.
    """
    if not (session.get(FEEDBACK_CODE_KEY) or session.get(ID_SEEN_KEY)):
        return redirect(url_for('student.progress'))
    return render_template('anonymous_submitted.html')


@bp.route('/anonymous/report')
@role_required('student')
def anonymous_complaint():
    """Second page: the optional college-issue complaint. With none to offer, go to progress."""
    if not (session.get(FEEDBACK_CODE_KEY) or session.get(ID_SEEN_KEY)):
        return redirect(url_for('student.progress'))
    report = complaints.final_report(current_user()['id'])
    if not report:
        return redirect(url_for('student.progress'))
    return render_template('anonymous_complaint.html', report=report)


@bp.route('/anonymous/logout-id', methods=['GET', 'POST'])
@role_required('student')
def anonymous_logout_page():
    """Log out of the anonymous ID, after the complaint step and before the progress page."""
    if not (session.get(FEEDBACK_CODE_KEY) or session.get(ID_SEEN_KEY)):
        return redirect(url_for('student.dashboard'))
    return render_template('anonymous_logout.html')


@bp.get('/completed/complaint')
@role_required('student')
def completed_complaint():
    report = complaints.final_report(current_user()['id'])
    if not report:
        return redirect(url_for('student.dashboard'))
    return render_template('student_complaint.html', report=report)


@bp.post('/anonymous/logout')
@role_required('student')
def anonymous_logout():
    """Leave anonymous mode, then show progress (the dashboard while forms are pending).

    The student stays logged in to their account. The next form asks for a new code or ID.
    """
    session.pop('final_complaint_key', None)
    session.pop(FEEDBACK_CODE_KEY, None)
    session.pop(ID_SEEN_KEY, None)
    session.pop(DONE_FORMS_KEY, None)
    flash('You have logged out of your anonymous ID.', 'success')
    if _has_open_feedback(current_user()['id']):
        return redirect(url_for('student.dashboard'))
    return redirect(url_for('student.progress'))


@bp.post('/finish')
@role_required('student')
def finish():
    """Skip on the complaint step: nothing more to do, so log the student out."""
    if _has_open_feedback(current_user()['id']):
        flash('You still have feedback to complete.', 'warning')
        return redirect(url_for('student.dashboard'))
    return finish_session()


@bp.route('/progress', methods=['GET', 'POST'])
@role_required('student')
def progress():
    """How many feedback forms are submitted and how many are still pending.

    With nothing pending, an anonymous session logs out of the ID first (step 5), then sees this.
    """
    user = current_user()
    forms = services.student_forms(user['id'], include_archived=False)
    submitted = [f for f in forms if f['submission_id']]
    pending = [f for f in forms if f['status'] == 'open' and not f['submission_id']]
    next_form = next((f for f in pending if not f.get('locked')), None)
    if not pending and (session.get(FEEDBACK_CODE_KEY) or session.get(ID_SEEN_KEY)):
        return redirect(url_for('student.anonymous_logout_page'))
    return render_template('student_progress.html', user=user, submitted=submitted,
                           pending=pending, next_form=next_form)


@bp.route('/notifications')
@role_required('student')
def notifications():
    """Change 4: in-app notification inbox."""
    user = current_user()
    services.add_student_feedback_reminders(user['id'])
    # Reconcile completions saved before automatic read tracking was enabled.
    conn = db.get_db()
    services.mark_submitted_notices_read(conn, user['id'])
    conn.commit()
    rows = db.query(
        """SELECT n.*, f.deadline_at, f.status AS form_status, f.is_deleted AS form_deleted
           FROM notifications n LEFT JOIN feedback_forms f ON f.id=n.form_id
           WHERE n.user_id=? AND n.is_read=0 ORDER BY n.created_at DESC, n.id DESC LIMIT 100""",
        (user['id'],))
    unread = db.query(
        'SELECT COUNT(*) c FROM notifications WHERE user_id=? AND is_read=0',
        (user['id'],), one=True)['c']
    return render_template('student_notifications.html', user=user, rows=rows, unread=unread)


@bp.route('/notifications/<int:nid>/read', methods=['POST'])
@role_required('student')
def notification_read(nid):
    user = current_user()
    conn = db.get_db()
    conn.execute('UPDATE notifications SET is_read=1 WHERE id=? AND user_id=?',
                 (nid, user['id']))
    conn.commit()
    return redirect(url_for('student.notifications'))


@bp.route('/notifications/read-all', methods=['POST'])
@role_required('student')
def notifications_read_all():
    user = current_user()
    conn = db.get_db()
    conn.execute('UPDATE notifications SET is_read=1 WHERE user_id=? AND is_read=0',
                 (user['id'],))
    conn.commit()
    flash('All notifications marked as read.', 'success')
    return redirect(url_for('student.notifications'))
