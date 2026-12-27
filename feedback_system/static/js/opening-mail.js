// A separate request delivers queued notifications without holding up publication.
// Only a resume flag is stored locally. The server owns all recipients and claims.
(function () {
  'use strict';
  const config = document.currentScript.dataset;
  const key = 'openingMailPending:' + config.owner;
  const csrf = document.querySelector('meta[name="csrf-token"]').content;
  let timer, busy = false, again = false;
  function mark(pending) {
    try {
      if (pending) localStorage.setItem(key, '1');
      else localStorage.removeItem(key);
    } catch (_) { /* Storage may be disabled. */ }
  }
  async function deliver() {
    clearTimeout(timer);
    if (busy) { again = true; return; }
    busy = true;
    let delay = 30;
    try {
      const response = await fetch(config.url, {
        method: 'POST', keepalive: true, redirect: 'error',
        headers: {'X-CSRF-Token': csrf, 'X-Requested-With': 'XMLHttpRequest'}
      });
      if (response.ok) delay = (await response.json()).retry_in;
    } catch (_) { /* Resume after network failure or navigation. */ }
    busy = false;
    if (again) { again = false; delay = 1; }
    if (delay === null) mark(false);
    else timer = setTimeout(deliver, Math.min(delay || 30, 30) * 1000);
  }
  window.addEventListener('opening-mail-queued', function () { mark(true); deliver(); });
  try { if (localStorage.getItem(key)) deliver(); } catch (_) {}
})();
