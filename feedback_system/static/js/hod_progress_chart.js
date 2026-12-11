/* HOD Overview: the progress chart's filters apply as soon as one is changed. */
(function () {
  document.querySelectorAll('select[data-pg-autosubmit]').forEach(function (s) {
    s.addEventListener('change', function () { if (s.form) s.form.submit(); });
  });
})();
