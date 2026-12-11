"""Dean -> HOD release: score bands and results stay hidden until the Dean publishes."""
from collections import defaultdict

from flask import g

from . import db
from .security import scoped_branches


def released_phase_map():
    """Return the phases published to HODs, keyed by department id."""
    releases = defaultdict(set)
    for row in db.query(
            'SELECT branch_id, phase FROM dean_hod_phase_releases'):
        releases[row['branch_id']].add(row['phase'])

    # Rows written by older app versions (or retained by compatibility fixtures)
    # represented a department-wide release. Migrations translate production rows.
    for row in db.query(
            'SELECT branch_id FROM dean_hod_releases WHERE legacy_migrated=0'):
        releases[row['branch_id']].add('*')
    return dict(releases)


def released_ids():
    return set(released_phase_map())


def is_phase_released(branch_id, phase):
    phases = released_phase_map().get(branch_id, set())
    return phase in phases or '*' in phases


def phase_predicate(alias, branch_ids, releases=None):
    """SQL fragment and bound args restricting a form alias to published phases."""
    releases = released_phase_map() if releases is None else releases
    clauses, args = [], []
    for branch_id in branch_ids:
        phases = sorted(releases.get(branch_id, ()))
        if '*' in phases:
            clauses.append(f'{alias}.branch_id=?')
            args.append(branch_id)
        elif phases:
            clauses.append(
                f"({alias}.branch_id=? AND {alias}.phase IN ({','.join('?' * len(phases))}))")
            args.extend([branch_id, *phases])
    return ('(' + ' OR '.join(clauses) + ')' if clauses else '0'), args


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
    return [{
        'branch_id': r['branch_id'],
        'branch_code': mine[r['branch_id']]['code'],
        'phase': r['phase'],
        'label': _PHASE_LABELS.get(r['phase'], r['phase']),
        'published_at': r['published_at'],
        'date': (r['published_at'] or '')[:10],
        # Changes when the Dean unpublishes and publishes again, so the banner returns.
        'key': f"{r['branch_id']}:{r['phase']}:{r['published_at']}",
    } for r in rows]
