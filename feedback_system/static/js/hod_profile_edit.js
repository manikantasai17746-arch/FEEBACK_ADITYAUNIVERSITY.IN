(function () {
  'use strict';
  var edit = document.getElementById('hpEdit');
  var code = document.getElementById('hpCode');
  if (!edit || !code) return;

  function closeAll() {
    [edit, code].forEach(function (o) { o.classList.remove('show'); o.setAttribute('aria-hidden', 'true'); });
  }
  function open(o) { closeAll(); o.classList.add('show'); o.setAttribute('aria-hidden', 'false'); }

  document.addEventListener('click', function (event) {
    var btn = event.target.closest('[data-hp-edit]');
    if (btn) {
      document.getElementById('hpName').value = btn.getAttribute('data-name') || '';
      document.getElementById('hpEmail').value = btn.getAttribute('data-email') || '';
      open(edit);
      document.getElementById('hpName').focus();
      return;
    }
    if (event.target.closest('[data-hp-code]')) { open(code); document.getElementById('hpCodeIn').focus(); return; }
    if (event.target === edit || event.target === code || event.target.closest('[data-hp-cancel]')) closeAll();
  });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') closeAll(); });
})();
