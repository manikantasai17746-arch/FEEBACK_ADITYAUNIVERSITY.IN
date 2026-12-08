document.querySelectorAll('[data-release]').forEach(function (b) {
  b.addEventListener('click', function () { document.getElementById(b.getAttribute('data-release')).showModal(); });
});
