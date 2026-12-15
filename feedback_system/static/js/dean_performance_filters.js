// Also handle filters inserted into the Dean Overview Quick Actions panel.
document.addEventListener('change', function (event) {
  const field = event.target;
  if (!field.matches('[data-performance-filters] select')) return;
  const form = field.form;
  if (field.name === 'hod_id') form.elements.branch_id.value = '';
  if (field.name === 'hod_id' || field.name === 'branch_id') form.elements.semester_id.value = '';
  const results = form.closest('.dz').querySelector('[data-performance-results]');
  if (results) results.hidden = true;
  form.requestSubmit();
});
