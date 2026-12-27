"""Phase 5A - lifecycle of Main / Second / Lab feedback forms.

draft --publish--> open --close--> closed --(archive: existing admin flow)--> archived

Rules enforced here (never in the browser):

* the assignment is looked up in the DATABASE (``feedback_categories.resolve_scope``);
* only an admin, or an HOD whose department scope contains the assignment's
  branch, may create / edit / publish / close a category form;
* only DRAFT forms can be edited; once a form is open, closed or archived its
  category, assignment and questions are locked (no answers can be orphaned);
* a form cannot be published with zero eligible students, with an invalid
  question set, with an expired deadline or while another live form covers
  the same category + assignment;
* publishing freezes the eligible students (``form_eligible_students``) and
  opens the form in ONE transaction, and a concurrent second publish loses.
"""
from datetime import datetime

from . import db, services
from . import semester_lifecycle as lifecycle
from .feedback_categories import (LAB, MAIN, SECOND, ScopeError, conflicting_forms,
                                  eligible_count, expected_categories, has_snapshot,
                                  is_session_scoped, normalize_category, resolve_scope, scope_for_form,
                                  snapshot_eligibility)
from .scoring import five_point_options
from .security import audit, scoped_branch_ids_or_none


# --------------------------------------------------------------------------- #
# Default question sets - the three forms have DIFFERENT purposes/questions
# --------------------------------------------------------------------------- #
_SCALE = five_point_options()


def _rating(text):
    return {'text': text, 'qtype': 'rating', 'is_required': True,
            'options': [dict(o) for o in _SCALE]}


def _comment(text):
    return {'text': text, 'qtype': 'text', 'is_required': False, 'options': []}


DEFAULT_QUESTIONS = {
    # Theory Faculty: regular subject teaching.
    MAIN: [
        _rating('How clearly does the faculty explain the subject concepts?'),
        _rating('How well is the syllabus covered and the class time used?'),
        _rating('How approachable is the faculty for doubts in class?'),
        _rating('How regular and punctual are the classes?'),
        _comment('Suggestions to improve the subject teaching'),
    ],
    # Second Faculty: lab ASSISTANCE.
    SECOND: [
        _rating('How well does the faculty observe and monitor students during the lab?'),
        _rating('How carefully does the faculty check your practical work?'),
        _rating('How helpful is the faculty in coding and debugging during the lab?'),
        _rating('How well does the faculty clear your doubts in the lab?'),
        _comment('Suggestions to improve the lab assistance'),
    ],
    # Lab feedback: the MAIN faculty's lab / practical teaching.
    LAB: [
        _rating('How clearly does the faculty explain the lab experiments and procedures?'),
        _rating('How well does the faculty demonstrate and guide the practical work?'),
        _rating('How useful are the lab sessions for understanding the theory?'),
        _rating('How fairly and promptly are your lab records and work evaluated?'),
        _comment('Suggestions to improve the lab sessions'),
    ],
}


def default_questions(category):
    """A fresh copy of the default question set of one category."""
    return [dict(q, options=[dict(o) for o in q['options']])
            for q in DEFAULT_QUESTIONS[normalize_category(category)]]


def default_title(sc):
    who = sc.get('faculty_name') or sc.get('faculty_emp_code') or ''
    label = {MAIN: 'Theory Faculty feedback', SECOND: 'Second Faculty feedback (lab assistance)',
             LAB: 'Lab feedback'}[sc['category']]
    if sc.get('course_type') == 'L':
        label = 'Lab Feedback - Second Faculty' if sc['category'] == SECOND else 'Lab Feedback - Theory Faculty'
    return f'{label} - {who} - {sc["subject_name"] or sc["subject_code"]}'.strip()[:200]


# --------------------------------------------------------------------------- #
# Authorization
# --------------------------------------------------------------------------- #
def actor_may_manage(actor, sc):
    """Admin: any scope.  HOD: only branches in their allocation/scope.
    Teachers, students and everyone else: never."""
    if not actor:
        return False
    role = actor['role']
    if role == 'admin':
        return True
    if role == 'hod':
        allowed = scoped_branch_ids_or_none(actor) or []
        return sc['branch_id'] in allowed
    return False


def _require_actor(actor, sc):
    if not actor_may_manage(actor, sc):
        raise ScopeError('forbidden', 'You are not allowed to manage this feedback form.', 403)


def _load_form(form_id):
    form = services.get_form(form_id)
    if not form:
        raise ScopeError('form_not_found', 'That feedback form does not exist.', 404)
    return form


def _category_of(form):
    try:
        return normalize_category(form['category'])
    except ScopeError:
        raise ScopeError('legacy_form',
                         'This is a legacy form that is not in one of the three categories; '
                         'it cannot be managed here.', 409)


# --------------------------------------------------------------------------- #
# Create / update (drafts only)
# --------------------------------------------------------------------------- #
def _payload_with_auth(sc, auth_required, *args):
    """_payload plus the Authentication Required setting (None = default)."""
    p = _payload(sc, *args)
    if auth_required is not None:
        p['auth_required'] = auth_required
    return p


def _payload(sc, title, instructions, deadline_at):
    p = dict(
        title=title, instructions=instructions, category=sc['category'],
        academic_year_id=sc['academic_year_id'], semester_id=sc['semester_id'],
        branch_id=sc['branch_id'], timetable_id=sc['timetable_id'],
        session_id=sc['session_id'], scope='session',
        subject_code=sc['subject_code'], subject_name=sc['subject_name'],
        second_faculty_assignment_id=sc['second_faculty_assignment_id'],
        lab_faculty_assignment_id=sc['lab_faculty_assignment_id'],
        category_basis='declared')
    if deadline_at is not None:
        p['deadline_at'] = deadline_at
    return p


def _check_questions(questions):
    if not isinstance(questions, list) or not questions:
        raise ScopeError('no_questions', 'Add at least one question.', 400)
    for i, q in enumerate(questions, 1):
        if not isinstance(q, dict) or not (q.get('text') or '').strip():
            raise ScopeError('invalid_question', f'Question {i} has no text.', 400)
        if q.get('qtype', 'rating') not in ('rating', 'text', 'single_choice', 'multiple_choice'):
            raise ScopeError('invalid_question', f'Question {i} has an unknown type.', 400)


def _refuse_archived(form_id=None, session_ids=None):
    """Turn the lifecycle guard into this module's ScopeError (HTTP 409)."""
    conn = db.get_db()
    try:
        if form_id:
            lifecycle.assert_form_not_archived(conn, form_id)
        if session_ids:
            lifecycle.assert_sessions_not_archived(conn, session_ids)
    except lifecycle.SemesterArchived as exc:
        raise ScopeError('semester_archived', str(exc), 409)


def create_form(actor, category, assignment_id, title, questions, instructions='',
                deadline_at=None, auth_required=None, phase=None):
    """Create a DRAFT form for one assignment.  Returns the new form id.

    ``phase`` ('phase1' / 'phase2' / None) applies the same per-phase rules as the
    HOD form builder: one live form per assignment and phase, and Phase 2 only after
    Phase 1 is closed.  ``None`` keeps the original behaviour."""
    sc = resolve_scope(category, assignment_id)
    _require_actor(actor, sc)
    _refuse_archived(session_ids=[sc['session_id']])
    _check_questions(questions)
    if phase not in services.PHASE_LABELS:
        phase = None
    if conflicting_forms(sc['category'], sc['assignment_id'], phase=phase):
        raise ScopeError('duplicate_form',
                         'A draft or open form already exists for this assignment.', 409)
    if phase:
        errs = services.phase_rule_errors(
            phase, [sc['session_id']], category=sc['category'],
            second_assignment_id=sc.get('second_faculty_assignment_id'))
        if errs:
            raise ScopeError('phase_rule', errs[0], 409)
    payload = _payload_with_auth(sc, auth_required, title, instructions, deadline_at)
    if phase:
        payload['phase'] = phase
    form_id = services.save_form(payload, questions,
                                 actor['id'], session_ids=[sc['session_id']])
    audit('form.category_created', 'feedback_forms', form_id,
          f'{sc["category"]} form for assignment {sc["assignment_id"]}', actor=actor)
    return form_id


def update_draft(actor, form_id, title=None, questions=None, instructions=None,
                 deadline_at=None, category=None, assignment_id=None, auth_required=None):
    """Edit a draft.  Category and assignment are immutable (a different
    category/assignment must be a NEW form); questions are locked after publish."""
    form = _load_form(form_id)
    cat = _category_of(form)
    if form['status'] != 'draft':
        raise ScopeError('form_locked',
                         'Only draft forms can be edited; this form is already '
                         f'{form["status"]}.', 409)
    if category is not None and normalize_category(category) != cat:
        raise ScopeError('category_locked', 'The category of a form cannot be changed.', 409)
    sc = scope_for_form(form)
    if assignment_id is not None and int(assignment_id) != int(sc['assignment_id']):
        raise ScopeError('assignment_locked',
                         'The faculty assignment of a form cannot be changed.', 409)
    _require_actor(actor, sc)
    if db.query('SELECT 1 FROM submissions WHERE form_id=? LIMIT 1', (form_id,), one=True):
        raise ScopeError('form_locked', 'This form already has submissions.', 409)
    qs = questions if questions is not None else _existing_questions(form_id)
    _check_questions(qs)
    services.save_form(
        _payload_with_auth(sc, auth_required, title if title is not None else form['title'],
                 instructions if instructions is not None else form['instructions'],
                 deadline_at if deadline_at is not None else form['deadline_at']),
        qs, actor['id'], form_id=form_id, session_ids=[sc['session_id']])
    return form_id


def _existing_questions(form_id):
    return [{'text': q['text'], 'qtype': q['qtype'], 'is_required': q['is_required'],
             'options': [{'label': o['label'], 'value': o['value']} for o in q['options']]}
            for q in services.form_questions(form_id)]


# --------------------------------------------------------------------------- #
# Publish / close
# --------------------------------------------------------------------------- #
def validate_for_publish(form_id, form=None, sc=None):
    """List of human-readable problems; empty list = ready to publish.

    Optional ``form`` / ``sc`` reuse work already done by the caller (e.g. publish)
    so get_form / resolve_scope / eligible_count / conflicting_forms run once.
    All validation rules are still applied; category-layer checks are not
    repeated inside ``services.validate_form_for_publish``.
    """
    if form is None:
        form = services.get_form(form_id)
    if not form:
        return ['Form not found.']
    form = dict(form) if not isinstance(form, dict) else form
    try:
        cat = _category_of(form)
        if sc is None:
            sc = scope_for_form(form)
    except ScopeError as exc:
        return [exc.message]
    errors = []
    if form['status'] != 'draft':
        errors.append(f'Only draft forms can be published (this one is {form["status"]}).')
    if eligible_count(sc) == 0:
        errors.append('No eligible students exist for this assignment, so the form cannot '
                      'be published.')
    # Main keeps historical behaviour: several live Main forms per session are
    # allowed. Second/Lab allow one live form per assignment + phase.
    if cat != MAIN:
        for c in conflicting_forms(cat, sc['assignment_id'], exclude_form_id=form_id,
                                   phase=form['phase']):
            errors.append(
                f'Another {c["status"]} form (#{c["id"]}) already covers this assignment.')
    # Shared checks (title, deadline, phase, questions, session link). Category
    # eligible/conflict/scope already done above → skip_category_checks=True.
    errors.extend(services.validate_form_for_publish(
        form_id, form=form, skip_category_checks=True,
        session_ids=[sc['session_id']] if sc.get('session_id') else None))
    seen, out = set(), []
    for e in errors:                      # de-duplicate while keeping order
        if e not in seen:
            seen.add(e)
            out.append(e)
    return out


def publish(actor, form_id, *, mail_batch=None):
    """Validate, freeze eligibility and open the form atomically.  Returns the
    number of eligible students frozen into the form."""
    form = _load_form(form_id)
    form = dict(form)
    _category_of(form)
    sc = scope_for_form(form)
    _require_actor(actor, sc)
    # Reuse form + scope: one resolve, one eligibility count, one conflict check.
    problems = validate_for_publish(form_id, form=form, sc=sc)
    if problems:
        raise ScopeError('not_publishable', ' '.join(problems), 422)
    return _open_with_snapshot(actor, form_id, sc, mail_batch=mail_batch)


def publish_many(actor, form_ids, max_forms=None, notify_inapp=True):
    """Publish many draft forms with partial success.

    * Authorization is checked per form (HOD branch / admin).
    * Each successful publish still freezes eligibility and opens the form in
      its own transaction (same guarantees as ``publish`` / ``_open_with_snapshot``).
    * Failures do not roll back earlier successes.
    * Within this request, scope resolution is cached by ``(category, assignment_id)``
      and eligible counts by ``session_id`` (eligibility is session-based for all
      three categories). Conflict checks stay live so publishing form A then
      form B for the same assignment still detects the conflict.

    Returns ``{'published': [...], 'failed': [...], 'skipped': [...]}`` where
    each entry is a dict with at least ``form_id``.
    """
    ids = []
    seen = set()
    for raw in form_ids or []:
        try:
            fid = int(raw)
        except (TypeError, ValueError):
            continue
        if fid <= 0 or fid in seen:
            continue
        seen.add(fid)
        ids.append(fid)
    if max_forms is not None and len(ids) > max_forms:
        raise ScopeError('too_many', f'At most {max_forms} forms can be published at once.', 400)

    published, failed, skipped = [], [], []
    if not ids:
        return {'published': published, 'failed': failed, 'skipped': skipped}

    # Request-scoped caches (not cross-request; process-local only for this call).
    scope_cache = {}       # (category, assignment_id) -> sc dict
    eligible_cache = {}    # session_id -> int count

    def _scope_for(form):
        cat = normalize_category(form['category'])
        if cat == MAIN:
            aid = form['session_id']
        elif cat == SECOND:
            aid = form['second_faculty_assignment_id']
        else:
            aid = form['session_id']
        if not aid:
            raise ScopeError('assignment_missing',
                             'This form is not linked to a faculty assignment.')
        key = (cat, int(aid))
        if key not in scope_cache:
            scope_cache[key] = resolve_scope(cat, aid)
        sc = scope_cache[key]
        if form['session_id'] and form['session_id'] != sc['session_id']:
            raise ScopeError('scope_mismatch',
                             'The form\'s teaching session does not match its assignment.', 409)
        return sc

    def _eligible(sc):
        sid = sc['session_id']
        if sid not in eligible_cache:
            eligible_cache[sid] = eligible_count(sc)
        return eligible_cache[sid]

    # Prefetch form rows in one query when possible.
    ph = ','.join('?' * len(ids))
    rows = {r['id']: dict(r) for r in db.query(
        f'SELECT * FROM feedback_forms WHERE id IN ({ph}) AND is_deleted=0', tuple(ids))}

    for fid in ids:
        form = rows.get(fid)
        if not form:
            failed.append({'form_id': fid, 'errors': ['Form not found.'], 'code': 'form_not_found'})
            continue
        try:
            cat = _category_of(form)
        except ScopeError as exc:
            # Legacy forms: fall back to services validation + set_form_status path
            # is not used here; bulk publish is for category forms.
            failed.append({'form_id': fid, 'errors': [exc.message], 'code': exc.code})
            continue

        if form['status'] != 'draft':
            skipped.append({
                'form_id': fid, 'status': form['status'],
                'reason': f'Only draft forms can be published (this one is {form["status"]}).'})
            continue

        try:
            sc = _scope_for(form)
            _require_actor(actor, sc)
        except ScopeError as exc:
            failed.append({'form_id': fid, 'errors': [exc.message], 'code': exc.code})
            continue

        errors = []
        elig = _eligible(sc)
        if elig == 0:
            errors.append('No eligible students exist for this assignment, so the form cannot '
                          'be published.')
        # Main: several live forms per session allowed (matches _category_publish_errors).
        if cat != MAIN:
            for c in conflicting_forms(cat, sc['assignment_id'], exclude_form_id=fid,
                                       phase=form['phase']):
                errors.append(
                    f'Another {c["status"]} form (#{c["id"]}) already covers this assignment.')
        errors.extend(services.validate_form_for_publish(
            fid, form=form, skip_category_checks=True,
            session_ids=[sc['session_id']] if sc.get('session_id') else None))
        # de-dupe
        seen_e, uniq = set(), []
        for e in errors:
            if e not in seen_e:
                seen_e.add(e)
                uniq.append(e)
        if uniq:
            failed.append({'form_id': fid, 'errors': uniq, 'code': 'not_publishable'})
            continue

        try:
            frozen = _open_with_snapshot(actor, fid, sc, notify_inapp=notify_inapp)
            published.append({
                'form_id': fid, 'eligible_count': frozen,
                'category': cat, 'title': form.get('title')})
            # After a successful open, a later form for the same assignment must
            # see the conflict — conflicting_forms reads DB, so no cache to bust.
            # Eligible count for the session is unchanged by publish.
        except ScopeError as exc:
            failed.append({
                'form_id': fid,
                'errors': getattr(exc, 'errors', None) or [exc.message],
                'code': exc.code})
        except Exception:
            failed.append({'form_id': fid, 'errors': ['Could not publish this form.'],
                           'code': 'publish_failed'})

    return {'published': published, 'failed': failed, 'skipped': skipped}


def unrelease_for_new_phase(conn, form_id):
    """Revoke a phase release when a newly opened form falls outside its snapshot.
    Runs in the caller's transaction; returns True if a release was removed."""
    form = conn.execute(
        """SELECT f.branch_id, f.phase, f.published_at,
                  COALESCE(sm.number, f.snapshot_semester) AS semester_number
             FROM feedback_forms f LEFT JOIN semesters sm ON sm.id=f.semester_id
            WHERE f.id=?""", (form_id,)).fetchone()
    if not form or not form['phase']:
        return False
    removed = False
    if form['semester_number'] is not None:
        sem_rel = conn.execute(
            """SELECT published_at FROM dean_hod_semester_releases
               WHERE branch_id=? AND phase=? AND semester_number=?""",
            (form['branch_id'], form['phase'], form['semester_number'])).fetchone()
        if sem_rel and form['published_at'] and (
                form['published_at'][:19] >= sem_rel['published_at'][:19]):
            conn.execute(
                """DELETE FROM dean_hod_semester_releases
                   WHERE branch_id=? AND phase=? AND semester_number=?""",
                (form['branch_id'], form['phase'], form['semester_number']))
            removed = True
    phase_rel = conn.execute(
        'SELECT published_at FROM dean_hod_phase_releases WHERE branch_id=? AND phase=?',
        (form['branch_id'], form['phase'])).fetchone()
    if phase_rel and form['published_at'] and (
            form['published_at'][:19] >= phase_rel['published_at'][:19]):
        conn.execute('DELETE FROM dean_hod_phase_releases WHERE branch_id=? AND phase=?',
                     (form['branch_id'], form['phase']))
        return True

    rel = conn.execute('SELECT published_at FROM dean_hod_releases WHERE branch_id=?',
                       (form['branch_id'],)).fetchone()
    if not rel:
        return removed
    covered = conn.execute(
        """SELECT 1 FROM feedback_forms
           WHERE branch_id=? AND phase=? AND id<>? AND is_deleted=0
             AND published_at IS NOT NULL
             AND SUBSTR(published_at,1,19) <= SUBSTR(?,1,19)
           LIMIT 1""",
        (form['branch_id'], form['phase'], form_id, rel['published_at'])).fetchone()
    if covered:
        return removed
    conn.execute('DELETE FROM dean_hod_releases WHERE branch_id=?', (form['branch_id'],))
    return True


def _open_with_snapshot(actor, form_id, sc, notify_inapp=True, mail_batch=None):
    """The ONE place a draft category form becomes open: snapshot the eligible
    students and flip draft -> open in a single transaction (a concurrent second
    publish loses).  Callers validate first and have already authorised ``actor``."""
    conn = db.get_db()
    now = datetime.utcnow().isoformat(timespec='seconds')
    try:
        lifecycle.lock_lifecycle(conn)
        if lifecycle.form_is_archived(conn, form_id):      # last line of defence
            raise ScopeError('semester_archived', lifecycle.ARCHIVED_MESSAGE, 409)
        frozen = snapshot_eligibility(conn, form_id, sc)
        if frozen == 0:
            raise ScopeError('no_eligible_students',
                             'No eligible students exist for this assignment.', 422)
        cur = conn.execute(
            """UPDATE feedback_forms SET status='open', published_at=COALESCE(published_at, ?),
                   updated_at=?, eligible_count_at_publish=?, eligibility_snapshot_at=?,
                   category_basis='declared'
               WHERE id=? AND status='draft'""", (now, now, frozen, now, form_id))
        if cur.rowcount != 1:                       # someone else published/closed it first
            raise ScopeError('form_locked', 'This form is no longer a draft.', 409)
        unrelease_for_new_phase(conn, form_id)
        if mail_batch:
            from .form_open_mail import enqueue
            enqueue(conn, form_id, actor['id'], mail_batch)
        if notify_inapp:
            services.notify_form_published(conn, form_id)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    # Human-readable history snapshot (same helper the legacy publish uses); for
    # second/lab forms the "teacher" is the category's faculty, not the main one.
    services._snapshot(form_id)
    db.execute('UPDATE feedback_forms SET snapshot_teacher=? WHERE id=?',
               (sc['faculty_name'], form_id))
    audit('form.open', 'feedback_forms', form_id,
          f'Published {sc["category"]} form to {frozen} eligible students', actor=actor)
    services.link_form_to_requirement(form_id)
    return frozen


def _refuse_manual_close_after_deadline(form):
    """An open form whose deadline has passed is closed by the system, never by hand."""
    if form['status'] == 'open' and services.deadline_passed(form):
        raise ScopeError('deadline_passed',
                         'The deadline has passed, so this form closes automatically.', 409)


def close(actor, form_id):
    """open -> closed.  Closed forms accept no submissions; history is kept.

    Allowed only before the deadline; after it the form closes itself
    (``services.close_expired_forms``)."""
    form = _load_form(form_id)
    _category_of(form)
    _refuse_manual_close_after_deadline(form)
    _require_actor(actor, scope_for_form_lenient(form))
    now = datetime.utcnow().isoformat(timespec='seconds')
    cur = db.get_db().execute(
        "UPDATE feedback_forms SET status='closed', closed_at=?, updated_at=? "
        "WHERE id=? AND status='open'", (now, now, form_id))
    db.get_db().commit()
    if cur.rowcount != 1:
        raise ScopeError('invalid_transition', 'Only an open form can be closed.', 409)
    audit('form.closed', 'feedback_forms', form_id, 'Closed', actor=actor)
    from . import teacher_report
    teacher_report.switch_off_if_all_closed(form_id)


def change_status(actor, form_id, status):
    """Entry point for the legacy HOD/Admin ``/forms/<id>/status`` routes.

    It adds no lifecycle of its own: transitions that already exist here are
    delegated (draft -> open for Second/Lab = ``publish``; open -> closed =
    ``close``), and everything else (re-open, archive, draft -> closed) stays on
    ``services.set_form_status``.  New rule: a form that has submissions can
    never go back to ``draft``.

    Main forms keep their historical validation (``services.validate_form_for_publish``,
    which allows several Main forms per session); only the transaction that
    freezes the eligible students and opens the form is shared with ``publish``.
    """
    if status not in ('draft', 'open', 'closed', 'archived'):
        raise ScopeError('invalid_status', 'Unknown form status.', 400)
    form = _load_form(form_id)
    current = form['status']
    if status == current:                    # already there: nothing to change or re-freeze
        return
    if status == 'open':                     # opening or re-opening needs an active semester
        _refuse_archived(form_id=form_id)
    if status == 'closed':                   # covers legacy (non-managed) forms too
        _refuse_manual_close_after_deadline(form)
    try:
        category = _category_of(form)
        managed = is_session_scoped(form)
    except ScopeError:                       # legacy form outside the three categories
        category, managed = None, False

    if status == 'draft' and current != 'draft' \
            and services.form_has_submissions(form_id):
        raise ScopeError('invalid_transition',
                         'This form already has submissions, so it cannot be returned '
                         'to draft. Close it instead.', 409)

    if managed and status == 'open' and current == 'draft':
        form = dict(form)
        sc = scope_for_form(form)
        _require_actor(actor, sc)
        if category == MAIN:
            # Main: full services validation (allows several Main forms per session).
            problems = services.validate_form_for_publish(
                form_id, form=form, scope=sc,
                session_ids=[sc['session_id']] if sc.get('session_id') else None)
            if problems:
                err = ScopeError('not_publishable', ' '.join(problems), 422)
                err.errors = problems
                raise err
            _open_with_snapshot(actor, form_id, sc)
        else:
            # Second/Lab: reuse form+scope (no second get_form / resolve_scope).
            problems = validate_for_publish(form_id, form=form, sc=sc)
            if problems:
                err = ScopeError('not_publishable', ' '.join(problems), 422)
                err.errors = problems
                raise err
            _open_with_snapshot(actor, form_id, sc)
        return
    if managed and status == 'closed' and current == 'open':
        close(actor, form_id)
        return
    if managed:                              # remaining moves still need the same authority
        _require_actor(actor, scope_for_form_lenient(form))
    services.set_form_status(form_id, status)


def scope_for_form_lenient(form):
    """Authorization scope for close(): the branch comes from the form itself so a
    later-removed assignment can never make a published form un-closable."""
    return {'branch_id': form['branch_id']}


# --------------------------------------------------------------------------- #
# Read helpers
# --------------------------------------------------------------------------- #
def eligible_count_for(form_id):
    """Eligible count: frozen number for published forms, live number for drafts."""
    form = _load_form(form_id)
    _category_of(form)
    if form['eligible_count_at_publish'] is not None:
        # Students removed / given TC after publishing drop out unless they answered.
        gone = db.query(
            """SELECT COUNT(*) AS c FROM form_eligible_students e
               JOIN users u ON u.id=e.student_user_id AND u.is_active=0
               WHERE e.form_id=? AND NOT EXISTS (SELECT 1 FROM submissions s
                   WHERE s.form_id=e.form_id AND s.student_user_id=e.student_user_id)""",
            (form_id,), one=True)['c']
        return form['eligible_count_at_publish'] - gone
    return eligible_count(scope_for_form(form))


def create_forms_for_session(actor, session_id, deadline_at=None, phase=None):
    """Create the DRAFT forms a session needs, from the database state:

    No Lab -> main; Lab Available -> main + lab; with confirmed Second Faculty
    -> + one second form per Second Faculty.  Categories that already have a live
    form for the same phase are skipped.  Returns ``[{'category', 'form_id'|None,
    'skipped'}]``.  Each form uses its own category's default questions."""
    _refuse_archived(session_ids=[session_id])
    exp = expected_categories(session_id)
    wanted = ([(MAIN, session_id)] if exp['main'] else []) \
        + ([(LAB, session_id)] if exp['lab'] else []) \
        + [(SECOND, a) for a in exp['second']]
    if not wanted:
        raise ScopeError('nothing_to_create',
                         'This session has no active Theory Faculty, so no forms apply.', 409)
    out = []
    for cat, aid in wanted:
        sc = resolve_scope(cat, aid)
        _require_actor(actor, sc)
        if conflicting_forms(cat, aid, phase=phase):
            out.append({'category': cat, 'form_id': None, 'skipped': 'already exists'})
            continue
        payload = _payload(sc, default_title(sc), '', deadline_at)
        if phase:
            payload['phase'] = phase
        question_category = LAB if cat == SECOND and sc.get('course_type') == 'L' else cat
        fid = services.save_form(payload, default_questions(question_category), actor['id'],
                                 session_ids=[sc['session_id']])
        audit('form.category_created', 'feedback_forms', fid,
              f'{cat} form for assignment {aid}', actor=actor)
        out.append({'category': cat, 'form_id': fid, 'skipped': None})
    return out

