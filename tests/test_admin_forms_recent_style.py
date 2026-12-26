"""Admin "Feedback forms" uses the same layout as the Dean's Recent Forms page."""
import re

from feedback_system import services
from helpers import make_form, set_status
from test_semester_lifecycle import app, load, session_of


def _session(app):
    load(app, 1, '2026-27', [('A', 'MATH', 'T1', 'R1')])
    return session_of(app, 1, '2026-27')


def _row(html, fid):
    m = re.search(rf'<tr data-status="[^"]*"[^>]*data-fid="{fid}".*?</tr>', html, re.S)
    assert m, f'row for form {fid} not found'
    return m.group(0)


def test_admin_forms_page_has_recent_forms_layout(admin, app):
    fid = make_form(admin, _session(app), title='Style check form')
    html = admin.get('/admin/forms').get_data(as_text=True)
    assert 'id="rfForm"' in html and 'id="rfQ"' in html
    for chip in ('all', 'draft', 'open', 'closed', 'archived'):
        assert f'data-flt="{chip}"' in html
    for ctrl in ('rfDepartment', 'rfSem', 'rfCat', 'rfName'):
        assert f'id="{ctrl}"' in html
    assert 'Bulk create' in html and 'Create feedback form' in html
    row = _row(html, fid)
    assert 'data-status="draft"' in row and 'style check form' in row   # searchable text
    assert f'/admin/forms/{fid}/edit' not in row and '>Edit<' not in row   # no Edit option
    assert f'data-url="/admin/forms/{fid}/status"' in row and 'data-act="open"' in row
    assert f'data-dl="/admin/forms/{fid}/deadline"' in row
    assert f'/admin/forms/{fid}/delete' in row
    assert 'form="bulk-delete-forms"' in row and 'id="bulk-delete-forms"' in html


def test_status_buttons_follow_the_form_status(admin, app):
    fid = make_form(admin, _session(app), title='Status buttons form')
    assert set_status(admin, fid, 'open').status_code == 302
    row = _row(admin.get('/admin/forms').get_data(as_text=True), fid)
    assert 'data-status="open"' in row and 'data-act="closed"' in row and 'data-act="archived"' in row
    set_status(admin, fid, 'closed')
    row = _row(admin.get('/admin/forms').get_data(as_text=True), fid)
    assert 'data-status="closed"' in row and 'data-reopen="1"' in row
    set_status(admin, fid, 'archived')
    row = _row(admin.get('/admin/forms').get_data(as_text=True), fid)
    assert 'data-status="archived"' in row and 'data-act="archived"' not in row
    assert 'Change deadline' not in row


def test_deleted_forms_hidden_until_requested_then_restorable(admin, app):
    fid = make_form(admin, _session(app), title='Deleted listing form')
    with app.app_context():
        services.bulk_soft_delete_forms([fid])
    assert f'data-fid="{fid}"' not in admin.get('/admin/forms').get_data(as_text=True)
    html = admin.get('/admin/forms?include_deleted=1').get_data(as_text=True)
    row = _row(html, fid)
    assert 'Deleted' in row and f'/admin/forms/{fid}/restore' in row
    assert 'form="bulk-purge"' in row and 'form="bulk-delete-forms"' not in row
    assert 'Hide deleted forms' in html


def test_status_change_still_posts_to_admin_endpoint(admin, app):
    fid = make_form(admin, _session(app), title='Publish through page form')
    r = set_status(admin, fid, 'open')
    assert r.status_code == 302 and r.headers['Location'].endswith('/admin/forms')
