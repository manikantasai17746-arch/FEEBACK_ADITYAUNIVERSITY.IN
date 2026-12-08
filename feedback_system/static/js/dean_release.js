document.querySelectorAll('[data-release]').forEach(function (b) {
  b.addEventListener('click', function () { document.getElementById(b.getAttribute('data-release')).showModal(); });
});
// Cancel only closes the popup: it is not a form submit, so no loading screen appears.
document.querySelectorAll('[data-close]').forEach(function (b) {
  b.addEventListener('click', function () { b.closest('dialog').close(); });
});
