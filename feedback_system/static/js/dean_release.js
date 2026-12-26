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

// The dialog stays on top of the page during navigation, so show progress there.
document.addEventListener('submit', function (event) {
  var form = event.target;
  if (!form.matches('form[data-publish-semester]') || event.defaultPrevented) return;
  var button = form.querySelector('.rel-yes');
  if (button.disabled) {
    event.preventDefault();
    return;
  }
  var label = button.textContent;
  var cancel = form.querySelector('[data-close]');
  button.disabled = cancel.disabled = true;
  button.setAttribute('aria-busy', 'true');
  button.textContent = 'Publishing…';

  function reset() {
    button.disabled = cancel.disabled = false;
    button.removeAttribute('aria-busy');
    button.textContent = label;
    window.removeEventListener('pageshow', reset);
  }
  window.addEventListener('pageshow', reset);
  setTimeout(function () { if (event.defaultPrevented) reset(); }, 0);
});
