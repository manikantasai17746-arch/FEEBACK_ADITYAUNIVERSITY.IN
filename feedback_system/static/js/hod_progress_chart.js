/* A different semester can invalidate both dependent selections. */
document.querySelectorAll('select[data-pg-autosubmit]').forEach(function (select) {
  select.addEventListener('change', function () {
    var form = select.form;
    if (select.name === 'pg_sem') form.elements.pg_tt.value = '';
    if (select.name !== 'pg_form') form.elements.pg_form.value = '';
    form.submit();
  });
});
