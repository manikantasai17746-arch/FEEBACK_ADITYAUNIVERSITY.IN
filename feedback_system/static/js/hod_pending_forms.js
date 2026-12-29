// Reminder for forms the Dean requested that are not published yet.
(function () {
  var box = document.getElementById('pending-forms-dialog');
  if (!box || !box.showModal) return;
  box.showModal();
  // Fires for "Remind me later" and Escape: stay quiet for the rest of this login.
  box.addEventListener('close', function () {
    fetch(box.getAttribute('data-later-url'), {
      method: 'POST', credentials: 'same-origin', keepalive: true,
      headers: { 'X-CSRF-Token': document.querySelector('meta[name="csrf-token"]').content }
    });
  });
  box.querySelector('[data-close]').addEventListener('click', function () { box.close(); });
}());
