"""Dean -> HOD release: score bands and results stay hidden until the Dean publishes."""
from collections import defaultdict

from flask import g

from . import db
from .security import scoped_branches


def sem_token(phase, semester_number):
    """Set entry for one semester's phase, e.g. ``phase1@3``."""
    return f'{phase}@{int(semester_number)}'


def form_released(phases, phase, semester_number=None):
    """Is a form of this phase and semester published, given a department's entry set?"""
    if '*' in phases or phase in phases:
        return True
    return (semester_number is not None
            and sem_token(phase, semester_number) in phases)


def phase_published(phases, phase):
    """True when the phase is published for the whole department or any semester."""
    return ('*' in phases or phase in phases
            or any(str(p).startswith(phase + '@') for p in phases))


def released_phase_map():
    """Return what is published to HODs, keyed by department id.

    Each set holds ``'phase1'`` (every semester), ``'phase1@3'`` (semester 3 only)
    and ``'*'`` (legacy department-wide).
    """
    releases = defaultdict(set)
    for row in db.query(
            'SELECT branch_id, phase FROM dean_hod_phase_releases'):
        releases[row['branch_id']].add(row['phase'])
    for row in db.query(
            'SELECT branch_id, phase, semester_number FROM dean_hod_semester_releases'):
        releases[row['branch_id']].add(sem_token(row['phase'], row['semester_number']))

    # Rows written by older app versions (or retained by compatibility fixtures)
    # represented a department-wide release. Migrations translate production rows.
    for row in db.query(
            'SELECT branch_id FROM dean_hod_releases WHERE legacy_migrated=0'):
        releases[row['branch_id']].add('*')
    return dict(releases)


def released_ids():
    return set(released_phase_map())


def is_phase_released(branch_id, phase, semester_number=None):
    """With a semester: that form is published.  Without: the phase is published
    for the department or for at least one of its semesters."""
    phases = released_phase_map().get(branch_id, set())
    if semester_number is None:
        return phase_published(phases, phase)
    return form_released(phases, phase, semester_number)


def phase_predicate(alias, branch_ids, releases=None):
    """SQL fragment and bound args restricting a form alias to published phases."""
    releases = released_phase_map() if releases is None else releases
    clauses, args = [], []
    for branch_id in branch_ids:
        entries = sorted(releases.get(branch_id, ()))
        if '*' in entries:
            clauses.append(f'{alias}.branch_id=?')
            args.append(branch_id)
            continue
        phases = [p for p in entries if '@' not in p]
        by_sem = [p.split('@') for p in entries if '@' in p]
        if phases:
            clauses.append(
                f"({alias}.branch_id=? AND {alias}.phase IN ({','.join('?' * len(phases))}))")
            args.extend([branch_id, *phases])
        for phase, number in by_sem:
            if phase in phases:
                continue
            clauses.append(
                f"({alias}.branch_id=? AND {alias}.phase=? AND "
                f"COALESCE((SELECT sm.number FROM semesters sm WHERE sm.id={alias}.semester_id), "
                f"{alias}.snapshot_semester)=?)")
            args.extend([branch_id, phase, int(number)])
    return ('(' + ' OR '.join(clauses) + ')' if clauses else '0'), args


def unrelease_for_reopen(conn, form_id):
    """A reopened form means its results are no longer final: withdraw every
    publication to the HOD that covers it.  Runs in the caller's transaction and
    returns True if anything was withdrawn.  The Dean publishes again after closing."""
    form = conn.execute(
        """SELECT f.branch_id, f.phase, COALESCE(sm.number, f.snapshot_semester) AS semester_number
             FROM feedback_forms f LEFT JOIN semesters sm ON sm.id=f.semester_id
            WHERE f.id=?""", (form_id,)).fetchone()
    if not form:
        return False
    removed = conn.execute('DELETE FROM dean_hod_releases WHERE branch_id=?',
                           (form['branch_id'],)).rowcount
    if form['phase']:
        removed += conn.execute(
            'DELETE FROM dean_hod_phase_releases WHERE branch_id=? AND phase=?',
            (form['branch_id'], form['phase'])).rowcount
        if form['semester_number'] is not None:
            removed += conn.execute(
                """DELETE FROM dean_hod_semester_releases
                   WHERE branch_id=? AND phase=? AND semester_number=?""",
                (form['branch_id'], form['phase'], form['semester_number'])).rowcount
    return removed > 0


def limit_scope(user):
    """For this request, narrow the HOD's departments to the published ones and return them."""
    done = released_ids()
    published = [b for b in scoped_branches(user) if b['id'] in done]
    g.setdefault('_scoped_branches', {})[user['id']] = published
    return published


_PHASE_LABELS = {'phase1': 'Phase 1', 'phase2': 'Phase 2'}


def release_notices(user):
    """Phase results the Dean has published to this HOD's departments, newest first.

    Drives the top-of-page notification in the HOD portal.  Only the per-phase
    release rows count; the legacy department-wide marker has no phase to name.
    """
    if not user or user['role'] != 'hod':
        return []
    mine = {b['id']: b for b in scoped_branches(user)}
    if not mine:
        return []
    ph = ','.join('?' * len(mine))
    rows = db.query(
        f"""SELECT branch_id, phase, published_at FROM dean_hod_phase_releases
            WHERE branch_id IN ({ph}) ORDER BY published_at DESC""", tuple(mine))
    notices = [{
        'branch_id': r['branch_id'],
        'branch_code': mine[r['branch_id']]['code'],
        'phase': r['phase'],
        'label': _PHASE_LABELS.get(r['phase'], r['phase']),
        'published_at': r['published_at'],
        'date': (r['published_at'] or '')[:10],
        # Changes when the Dean unpublishes and publishes again, so the banner returns.
        'key': f"{r['branch_id']}:{r['phase']}:{r['published_at']}",
    } for r in rows]
    sem_rows = db.query(
        f"""SELECT branch_id, phase, semester_number, published_at
            FROM dean_hod_semester_releases
            WHERE branch_id IN ({ph}) ORDER BY published_at DESC""", tuple(mine))
    notices += [{
        'branch_id': r['branch_id'],
        'branch_code': mine[r['branch_id']]['code'],
        'phase': r['phase'],
        'label': f"{_PHASE_LABELS.get(r['phase'], r['phase'])} · Semester {r['semester_number']}",
        'published_at': r['published_at'],
        'date': (r['published_at'] or '')[:10],
        'key': f"{r['branch_id']}:{r['phase']}@{r['semester_number']}:{r['published_at']}",
    } for r in sem_rows]
    notices.sort(key=lambda n: n['published_at'] or '', reverse=True)
    return notices
