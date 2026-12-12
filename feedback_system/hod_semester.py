"""The HOD's working semester, chosen with "Apply filter" on the Overview.

Once picked it is remembered in the signed session and narrows every HOD page,
download and bulk action to that semester.  It only ever narrows what the HOD may
already see, and it has no effect on Admin, Dean, Teacher or Student requests.
"""
from flask import has_request_context, session

from . import db
from . import semester_lifecycle as lifecycle
from .security import current_user

_KEY = 'hod_semester'


def current():
    """The chosen ``semesters.id``, or None (all semesters / not an HOD)."""
    if not has_request_context():
        return None
    saved = session.get(_KEY)
    if not saved:
        return None
    user = current_user()
    if not user or user['role'] != 'hod' or saved[0] != user['id']:
        return None
    return int(saved[1])


def remember(user, raw):
    """Store the Overview's ``semester_id`` value; blank or unknown means all."""
    row = None
    if str(raw or '').isdigit():
        row = db.query('SELECT id FROM semesters WHERE id=?', (int(raw),), one=True)
    if row:
        session[_KEY] = [user['id'], row['id']]
    else:
        session.pop(_KEY, None)


def _other_term(alias):
    sem = current()
    return None if sem is None else f'COALESCE({alias}.semester_id, 0) <> {sem}'


def _other_form(alias):
    sem = current()
    if sem is None:
        return None
    # Older forms carry only the semester number in their snapshot.
    return (f'COALESCE({alias}.semester_id, (SELECT sm.id FROM semesters sm '
            f'WHERE sm.number={alias}.snapshot_semester LIMIT 1), 0) <> {sem}')


def hidden_term(alias='t'):
    """SQL predicate: timetable is archived or outside the chosen semester."""
    base, other = lifecycle.archived_term_clause(alias), _other_term(alias)
    return f'({base} OR {other})' if other else base


def hidden_form(alias='f'):
    """SQL predicate: form is archived or outside the chosen semester."""
    base, other = lifecycle.archived_form_clause(alias), _other_form(alias)
    return f'({base} OR {other})' if other else base


def term_filter(alias='t'):
    """'' or an ``AND ...`` fragment for queries that keep archived terms."""
    other = _other_term(alias)
    return f' AND NOT ({other})' if other else ''


def form_filter(alias='f'):
    other = _other_form(alias)
    return f' AND NOT ({other})' if other else ''


def only(semesters):
    """Cut a list of semester rows down to the chosen one."""
    sem = current()
    return semesters if sem is None else [s for s in semesters if s['id'] == sem]
