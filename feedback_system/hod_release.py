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
