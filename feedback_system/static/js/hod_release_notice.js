// Shows the "Dean published results" banner until the HOD dismisses it.
// The dismissal is remembered per publication, so a re-publish shows it again.
(function () {
  var box = document.querySelector('.release-notice');
  if (!box) return;
  var key = 'ffs_release_notice:' + (box.getAttribute('data-notice-key') || '');
  var dismissed = false;
  try { dismissed = localStorage.getItem(key) === '1'; } catch (e) {}
  if (!dismissed) box.hidden = false;
  var close = box.querySelector('.release-notice-close');
  if (close) close.addEventListener('click', function () {
    box.hidden = true;
    try { localStorage.setItem(key, '1'); } catch (e) {}
  });
})();
