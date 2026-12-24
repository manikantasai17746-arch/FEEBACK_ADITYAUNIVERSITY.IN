"""One create screen for Main, Second and Lab; one Create Form button on the HOD overview."""
import os

ROOT = os.path.join(os.path.dirname(__file__), '..', 'feedback_system')


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as fh:
        return fh.read()


def test_overview_has_one_create_button_and_hides_card_buttons_on_hod_page():
    dash = _read('templates', 'hod_dashboard.html')
    # one button text per branch (admin portal / HOD portal), both in the batch bar
    assert dash.count('>Create Form</a>') == 2
    assert 'batch-create-bar' in dash
    assert 'hod_feedback.batch_page' in dash
    cards = _read('templates', '_feedback_cards.html')
    assert '{% if not hide_card_create %}' in cards
    # admin department page keeps its per-card buttons
    assert 'feedback_' in cards and 'Create Form for' in cards


def test_batch_routes_and_publish_only_drafts_with_one_notice():
    src = _read('hod_feedback.py')
    assert "@_creation_route('/batch')" in src
    assert "@_creation_route('/batch/api/publish', methods=['POST'])" in src
    assert "notify_inapp=False" in src
    assert 'services.notify_batch_published(conn, published)' in src
    assert "status='draft' AND branch_id IN" in src


def test_publish_many_can_skip_per_form_notice():
    cf = _read('category_forms.py')
    assert 'def publish_many(actor, form_ids, max_forms=None, notify_inapp=True):' in cf
    assert 'if notify_inapp:\n            services.notify_form_published' in cf
    assert 'def notify_batch_published' in _read('services.py')


def test_batch_script_posts_to_batch_api():
    js = _read('static', 'js', 'hod_batch_create.js')
    assert "getAttribute('data-api-publish')" in js
    assert 'deadline_at: deadline.value' in js
