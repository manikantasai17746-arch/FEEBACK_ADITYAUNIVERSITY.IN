# Module A Handoff — Main Faculty Feedback (HOD)

The Theory picker and overview now require active faculty and a current timetable. Deploy hod.py, hod_feedback.py and hod_feedback_main.js together. An isolated SQLite check with two teachers verified picker and overview counts, successful preview and a scoped error after deactivation. No live roster was inspected.
**Date:** 2026-11-13
**Schema:** v24 (no migration)
Routes under `/hod/feedback/main` (+ api/sessions, api/preview, api/create).
Files: feedback_system/hod_feedback.py, templates/hod_feedback/*, static/css/hod_feedback.css, static/js/hod_feedback_main.js, tests/test_hod_feedback_main.py.
Tests: 7 passed for Module A.
