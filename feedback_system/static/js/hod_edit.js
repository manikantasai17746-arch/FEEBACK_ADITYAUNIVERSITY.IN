(function () {
  'use strict';
  var overlay = document.getElementById('hodEditOverlay');
  if (!overlay) return;
  var form = overlay.querySelector('form');

  function close() { overlay.classList.remove('show'); overlay.setAttribute('aria-hidden', 'true'); }

  document.addEventListener('click', function (event) {
    var btn = event.target.closest('[data-hod-edit]');
    if (btn) {
      document.getElementById('hedPending').hidden = btn.dataset.pending !== '1';
      form.elements.resend_login.checked = false;
      form.action = btn.getAttribute('data-action');
      form.elements.employee_id.value = btn.getAttribute('data-emp') || '';
      form.elements.full_name.value = btn.getAttribute('data-name') || '';
      form.elements.official_email.value = btn.getAttribute('data-email') || '';
      form.elements.designation.value = btn.getAttribute('data-des') || '';
      document.getElementById('hedWho').textContent = btn.getAttribute('data-name') || '';
      var have = (btn.getAttribute('data-depts') || '').split(',')
        .map(function (c) { return c.trim().toUpperCase(); });
      form.querySelectorAll('input[name=department_codes]').forEach(function (box) {
        box.checked = have.indexOf(box.value.toUpperCase()) > -1;
      });
      overlay.classList.add('show');
      overlay.setAttribute('aria-hidden', 'false');
      form.elements.full_name.focus();
      return;
    }
    if (event.target === overlay || event.target.closest('[data-hod-edit-cancel]')) close();
  });

  document.addEventListener('keydown', function (event) {
    if (event.key === 'Escape') close();
  });
})();
