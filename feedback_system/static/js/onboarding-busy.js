/* Setup pages: the button that was pressed shows its data-busy text and is locked until the next page opens. */
(function () {
  document.querySelectorAll('form').forEach(function (form) {
    form.addEventListener('submit', function (e) {
      var btn = e.submitter || form.querySelector('[type=submit]');
      if (!btn || !btn.getAttribute('data-busy')) return;
      if (form.getAttribute('data-sent')) { e.preventDefault(); return; }
      form.setAttribute('data-sent', '1');
      window.setTimeout(function () { btn.textContent = btn.getAttribute('data-busy'); btn.disabled = true; }, 0);
    });
  });
  window.addEventListener('pageshow', function (e) {
    if (e.persisted) location.reload();
  });
})();
