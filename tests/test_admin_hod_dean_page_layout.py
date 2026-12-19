"""Admin HOD & Dean accounts page: separate HOD / Dean views, no hidden actions."""
from test_photo_import_no_limit import _admin, _app
from feedback_system import db


def _page(admin):
    r = admin.get('/admin/accounts/hod-dean')
    assert r.status_code == 200
    return r.get_data(as_text=True)


def test_hod_and_dean_accounts_are_separate_tabs_with_actions():
    app = _app()
    admin = _admin(app)
    with app.app_context():
        db.insert_id("""INSERT INTO users(role, username, emp_code, name, email, password_hash,
                        is_active, onboarding_complete) VALUES('hod','LH1','LH1','Layout Hod',
                        'lh1@t.edu','x',1,0)""")
        db.insert_id("""INSERT INTO users(role, username, emp_code, name, email, password_hash,
                        is_active, onboarding_complete, school_code, school_name)
                        VALUES('dean','LD1','LD1','Layout Dean','ld1@t.edu','x',1,1,'SOC','School of Computing')""")
        db.get_db().commit()
    html = _page(admin)
    for tab in ('hods', 'deans', 'allocations', 'assignments', 'import'):
        assert f'data-tab="{tab}"' in html and f'data-pane="{tab}"' in html
    hod_pane = html.split('data-pane="hods"')[1].split('data-pane="deans"')[0]
    dean_pane = html.split('data-pane="deans"')[1].split('data-pane="allocations"')[0]
    assert 'Layout Hod' in hod_pane and 'Layout Dean' not in hod_pane
    assert 'Layout Dean' in dean_pane and 'Layout Hod' not in dean_pane
    assert 'data-hod-edit' in hod_pane and 'data-hod-edit' not in dean_pane   # only HODs are editable
    for text in ('Reset onboarding', 'Deactivate', 'Delete'):
        assert text in hod_pane and text in dean_pane                         # kept, inside the More menu
    assert 'Not onboarded' in hod_pane
    assert 'SOC' in dean_pane and 'School of Computing' in dean_pane
    assert 'hodEditOverlay' in html


def test_import_tab_has_template_and_upload():
    app = _app()
    html = _page(_admin(app))
    assert 'Download CSV template' in html and 'name="csv_file"' in html
