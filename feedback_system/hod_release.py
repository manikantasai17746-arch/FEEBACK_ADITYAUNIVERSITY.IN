"""Dean -> HOD release: score bands and results stay hidden until the Dean publishes."""
from . import db
from .security import scoped_branches


def released_ids():
    return {r['branch_id'] for r in db.query('SELECT branch_id FROM dean_hod_releases')}


def hod_released(user):
    """True only when EVERY department of this HOD is released (no URL can mix them)."""
    done = released_ids()
    return all(b['id'] in done for b in scoped_branches(user))
