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
    assert 'data-dean-edit' in dean_pane and 'data-dean-edit' not in hod_pane   # Deans are editable too
    assert 'deanEditOverlay' in html
    assert '<table class="p-table">' in hod_pane and '<table class="p-table">' in dean_pane


def test_import_tab_has_template_and_upload():
    app = _app()
    html = _page(_admin(app))
    assert 'Download CSV template' in html and 'name="csv_file"' in html


def _dean(app, emp='ED1', email='ed1@t.edu', school=('SOC', 'School of Computing'), name='Edit Dean'):
    with app.app_context():
        uid = db.insert_id("""INSERT INTO users(role, username, emp_code, name, email, password_hash,
                        is_active, email_verified, onboarding_complete, school_code, school_name)
                        VALUES('dean',?,?,?,?,'x',1,1,1,?,?)""",
                           (emp, emp, name, email, school[0], school[1]))
        db.get_db().commit()
    return uid


def _edit_dean(admin, uid, **over):
    from helpers import get_csrf
    data = {'_csrf': get_csrf(admin.get('/admin/accounts/hod-dean').get_data(as_text=True)),
            'employee_id': 'ED1', 'full_name': 'Renamed Dean', 'official_email': 'ed1@t.edu',
            'designation': 'Dean of Computing', 'school_name': 'School of Computing'}
    data.update(over)
    return admin.post(f'/admin/accounts/hod-dean/{uid}/edit-dean', data=data)


def test_admin_edits_dean_details():
    app = _app()
    admin = _admin(app)
    uid = _dean(app)
    other = _dean(app, emp='ED2', email='ed2@t.edu', name='Second Dean')   # same school
    r = _edit_dean(admin, uid, school_name='School of Computer Science')
    assert r.status_code == 302 and r.headers['Location'].endswith('#deans')
    with app.app_context():
        d = db.query('SELECT name, designation, email_verified, school_code, school_name '
                     'FROM users WHERE id=?', (uid,), one=True)
        assert d['name'] == 'Renamed Dean' and d['designation'] == 'Dean of Computing'
        assert d['email_verified'] == 1 and d['school_code'] == 'SOC'      # code untouched, email unchanged
        assert d['school_name'] == 'School of Computer Science'
        assert db.query('SELECT school_name FROM users WHERE id=?', (other,),
                        one=True)['school_name'] == 'School of Computer Science'


def test_dean_email_change_needs_verification_and_duplicates_rejected():
    app = _app()
    admin = _admin(app)
    uid = _dean(app)
    _dean(app, emp='ED2', email='taken@t.edu', name='Second Dean')
    _edit_dean(admin, uid, official_email='taken@t.edu')                   # duplicate email
    _edit_dean(admin, uid, employee_id='ED2')                              # duplicate employee id
    _edit_dean(admin, uid, official_email='')                              # invalid email
    with app.app_context():
        d = db.query('SELECT name, email, emp_code FROM users WHERE id=?', (uid,), one=True)
        assert (d['name'], d['email'], d['emp_code']) == ('Edit Dean', 'ed1@t.edu', 'ED1')
    _edit_dean(admin, uid, official_email='new.dean@t.edu')
    with app.app_context():
        d = db.query('SELECT email, email_verified, onboarding_complete FROM users WHERE id=?',
                     (uid,), one=True)
        assert d['email'] == 'new.dean@t.edu' and d['email_verified'] == 0 and d['onboarding_complete'] == 0


def test_dean_edit_route_only_accepts_deans():
    app = _app()
    admin = _admin(app)
    with app.app_context():
        hid = db.insert_id("""INSERT INTO users(role, username, emp_code, name, email, password_hash,
                        is_active) VALUES('hod','EH1','EH1','A Hod','eh1@t.edu','x',1)""")
        db.get_db().commit()
    assert _edit_dean(admin, hid).status_code == 404
