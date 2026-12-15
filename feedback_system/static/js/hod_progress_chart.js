/* Clear dependent filters when the department or semester changes. */
document.querySelectorAll('select[data-pg-autosubmit]').forEach(function (select) {
  select.addEventListener('change', function () {
    var form = select.form;
    if (select.name === 'branch_id') form.elements.pg_sem.value = 'all';
    if (select.name === 'branch_id' || select.name === 'pg_sem') form.elements.pg_tt.value = 'all';
    form.submit();
  });
});
