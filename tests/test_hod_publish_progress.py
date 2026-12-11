"""The HOD create wizard (Main, Second, Lab) shows that publishing is in progress."""
import os

STATIC = os.path.join(os.path.dirname(__file__), '..', 'feedback_system', 'static')


def _read(*parts):
    with open(os.path.join(STATIC, *parts), encoding='utf-8') as fh:
        return fh.read()


def test_publish_button_turns_into_publishing_and_locks_the_rest():
    js = _read('js', 'hod_feedback_main.js')
    assert 'function setBusyUi(' in js
    assert 'Publishing…' in js and 'do not click again' in js
    # busy is switched on before the request and released on every failure path
    assert 'busy = true; setBusyUi(true, publish, ids.length);' in js
    assert js.count('setBusyUi(false, publish, 0)') >= 3
    # after a success the buttons stay locked until the next page opens
    assert 'busy = true;\n      alertBox(n' in js
    css = _read('css', 'hod_feedback.css')
    assert '.hf-spin' in css and '.hf-publish-note' in css and 'is-working' in css
