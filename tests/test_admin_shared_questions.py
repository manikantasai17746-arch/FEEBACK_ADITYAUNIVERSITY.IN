from feedback_system import db, services
from feedback_system.hod_feedback import _questions_from_set
from helpers import token_from
from test_photo_import_no_limit import _admin
from test_semester_lifecycle import app
from test_question_sets import _login, _seed_hod


def test_shared_questions_publish_and_permissions(app):
    admin = _admin(app)
    path = '/admin/question-sets'
    assert path in admin.get('/admin/').text
    token = token_from(admin, path)
    with app.app_context():
        db.execute("INSERT INTO branches(code,name) VALUES('DEMO','Demo')")
    first = _seed_hod(app, 'HODONE')
    second = _seed_hod(app, 'HODTWO')
    hod = app.test_client()
    _login(app, hod, 'HODONE')
    key = 'shared-phase1'
    with app.app_context():
        private, error = services.customise_shared_set(first, key)
        assert not error
        original = _questions_from_set(first, private)
    data = dict(key=key, ratings='First?\nSecond?', comments='Suggestions?', revision=0)
    assert admin.post(path, data=data).status_code >= 400
    assert hod.get(path).status_code in (302, 403)
    assert hod.post(path, data=dict(data, _csrf=token_from(hod, '/hod/question-sets'))).status_code in (302, 403)
    data['_csrf'] = token
    assert admin.post(path, data=dict(data, ratings=' ')).status_code == 400
    assert admin.post(path, data=dict(data, key='private')).status_code == 404
    assert admin.post(path, data=data).status_code == 302
    assert admin.post(path, data=data).status_code == 409
    assert 'First?' in admin.get(path).text
    assert 'First?' in hod.get('/hod/forms/new').text
    with app.app_context():
        for uid in (first, second):
            questions = _questions_from_set(uid, key)
            assert [q['text'] for q in questions] == ['First?', 'Second?', 'Suggestions?']
            assert len(questions[0]['options']) == 5
            assert not questions[-1]['is_required']
        assert _questions_from_set(first, private) == original
    assert admin.post(path, data=dict(data, revision=1, ratings='Updated?', comments='')).status_code == 302
    with app.app_context():
        assert [q['text'] for q in _questions_from_set(second, key)] == ['Updated?']
        assert _questions_from_set(first, private) == original


def test_create_publish_and_revise_custom_set(app):
    admin = _admin(app)
    path = '/admin/question-sets'
    assert '+ Add question set' in admin.get(path).text
    assert 'Question set name' in admin.get(path + '?key=new').text
    with app.app_context():
        db.execute("INSERT INTO branches(code,name) VALUES('DEMO','Demo')")
    uid = _seed_hod(app, 'HODNEW')
    data = dict(key='new', name='Project review', category='main', revision=0,
                ratings='Clear guidance?', comments='', _csrf=token_from(admin, path))
    for invalid in [dict(name=' '), dict(category='invalid'), dict(name='Phase 1 Questions')]:
        assert admin.post(path, data={**data, **invalid}).status_code == 400
    result = admin.post(path, data=data)
    assert result.status_code == 302
    assert admin.post(path, data=dict(data, name='PROJECT review')).status_code == 400
    with app.app_context():
        key = services.shared_question_sets()[-1]['id']
        assert _questions_from_set(uid, key, 'main')[0]['text'] == 'Clear guidance?'
        assert not _questions_from_set(uid, key, 'lab')
        private, error = services.customise_shared_set(uid, key)
        assert not error and not _questions_from_set(uid, private, 'second')
    edit = dict(data, key=key, revision=1)
    assert admin.post(path, data=edit).status_code == 400
    edit.update(ratings='Updated guidance?')
    assert admin.post(path, data=edit).status_code == 302
    assert admin.post(path, data=edit).status_code == 409
    assert admin.post(path, data=dict(data, name='General', category='all')).status_code == 302
    with app.app_context():
        assert _questions_from_set(uid, private, 'main')[0]['text'] == 'Clear guidance?'
        assert _questions_from_set(uid, key, 'main')[0]['text'] == 'Updated guidance?'
        general = next(s['id'] for s in services.shared_question_sets() if s['name'] == 'General')
        for kind in ('main', 'lab', 'second'):
            assert _questions_from_set(uid, general, kind)
