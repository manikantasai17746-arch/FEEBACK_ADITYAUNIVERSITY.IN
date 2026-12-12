// Admin "unarchive requests waiting" banner.
// Shows once per browser session for a given number of waiting requests, so it does not
// nag on every page; a new request changes the count and brings it back. The nav badge
// on the Semester pages always shows the live count.
(function () {
  var box = document.querySelector('.unarchive-notice');
  if (!box) return;
  var key = 'ffs_unarchive_notice:' + (box.getAttribute('data-notice-key') || '');
  var seen = false;
  try { seen = sessionStorage.getItem(key) === '1'; } catch (e) {}
  if (seen) return;
  box.hidden = false;
  try { sessionStorage.setItem(key, '1'); } catch (e) {}
  function dismiss() { box.hidden = true; }
  var close = box.querySelector('.unarchive-notice-close');
  if (close) close.addEventListener('click', dismiss);
  var go = box.querySelector('.unarchive-notice-go');
  if (go) go.addEventListener('click', dismiss);
})();
