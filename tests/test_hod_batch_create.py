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
    assert 'hod_feedback.main_create' in dash
    cards = _read('templates', '_feedback_cards.html')
    assert '{% if not hide_card_create %}' in cards
    # admin department page keeps its per-card buttons
    assert 'feedback_' in cards and 'Create Form for' in cards


def test_batch_routes_and_publish_only_drafts_with_one_notice():
    src = _read('hod_feedback.py')
    assert "@_creation_route('/batch')" not in src
    assert "@_creation_route('/batch/api/publish', methods=['POST'])" in src
    assert "notify_inapp=False" in src
    assert 'services.notify_batch_published(conn, published)' in src
    assert "status='draft' AND branch_id IN" in src


def test_publish_many_can_skip_per_form_notice():
    cf = _read('category_forms.py')
    assert 'def publish_many(actor, form_ids, max_forms=None, notify_inapp=True):' in cf
    assert 'if notify_inapp:\n            services.notify_form_published' in cf
    assert 'def notify_batch_published' in _read('services.py')


def test_wizard_publishes_once_from_preview_and_has_no_drafts():
    js = _read('static', 'js', 'hod_feedback_main.js')
    assert '/batch/api/create-publish' in js and 'Publish all ' in js
    assert 'Publish & Next' not in js and 'hfSaveDraft' not in js
    assert "@_creation_route('/batch/api/create-publish'" in _read('hod_feedback.py')
    for name in ('main_create.html', '_create_wizard.html'):
        html = _read('templates', 'hod_feedback', name)
        assert 'Save as draft' not in html and 'data-owner=' in html


def test_wizard_keeps_its_place_when_the_page_is_refreshed():
    """A refresh on Preview/Questions/Confirm (or the final preview) must not drop back to Select."""
    js = _read('static', 'js', 'hod_feedback_main.js')
    # progress is saved per feedback type in this browser tab, and only restored on a reload
    assert "var draftKey = 'ffDraft:'" in js and "n.type === 'reload'" in js
    assert 'function saveDraft()' in js and 'function restoreDraft()' in js
    # everything the HOD chose is saved: sections, step, question set, form name, deadline, extras
    for field in ('ids: ids', 'step: curStep', 'setId:', 'excluded: excluded', 'extras: extras',
                  'phase: val(', 'deadline: val(', 'auth:'):
        assert field in js, field
    # opening the page from a link starts clean; finishing or publishing clears the saved draft
    assert 'clearDraft(); store(reviewKey, null);' in js
    assert js.count('clearDraft();') >= 3
    # the final preview of a guided run survives a refresh too
    assert "store(reviewKey, '1')" in js and 'showReview(); }' in js
