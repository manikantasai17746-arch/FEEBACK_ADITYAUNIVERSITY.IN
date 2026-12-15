// Delegate so the dynamically loaded Overview panel uses the same controls.
document.addEventListener('change', function (event) {
  if (event.target.matches('[data-publication-filter] select')) {
    event.target.form.requestSubmit();
  }
});
document.addEventListener('click', function (event) {
  var button = event.target.closest('[data-release], .rel-dialog [data-close]');
  if (!button) return;
  if (button.dataset.release) document.getElementById(button.dataset.release).showModal();
  else button.closest('dialog').close();
});
