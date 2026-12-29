// Reminder for forms the Dean requested that are not published yet.
(function () {
  var box = document.getElementById('pending-forms-dialog');
  if (!box || !box.showModal) return;
  box.showModal();
  box.querySelector('[data-close]').addEventListener('click', function () { box.close(); });
}());
