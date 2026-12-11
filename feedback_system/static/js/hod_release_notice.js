// Shows the "Dean published results" banner only once per publication.
// It is marked as seen as soon as it appears, so a refresh or another page does
// not show it again. A re-publish or a new phase has a new key, so it shows once more.
(function () {
  var box = document.querySelector('.release-notice');
  if (!box) return;
  var key = 'ffs_release_notice:' + (box.getAttribute('data-notice-key') || '');
  var seen = false;
  try { seen = localStorage.getItem(key) === '1'; } catch (e) {}
  if (seen) return;
  box.hidden = false;
  try { localStorage.setItem(key, '1'); } catch (e) {}
  function dismiss() { box.hidden = true; }
  var close = box.querySelector('.release-notice-close');
  if (close) close.addEventListener('click', dismiss);
  var go = box.querySelector('.release-notice-go');
  if (go) go.addEventListener('click', dismiss);
})();
