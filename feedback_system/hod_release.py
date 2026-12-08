"""Dean -> HOD release: score bands and results stay hidden until the Dean publishes."""
from flask import g

from . import db
from .security import scoped_branches


def released_ids():
    return {r['branch_id'] for r in db.query('SELECT branch_id FROM dean_hod_releases')}


def limit_scope(user):
    """For this request, narrow the HOD's departments to the published ones and return them."""
    done = released_ids()
    published = [b for b in scoped_branches(user) if b['id'] in done]
    g.setdefault('_scoped_branches', {})[user['id']] = published
    return published
