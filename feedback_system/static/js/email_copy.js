(() => {
  let [kind, token] = location.hash.slice(1).split('.');
  history.replaceState(null, '', location.pathname);
  const buttons = document.querySelectorAll('[data-field]');
  const status = document.querySelector('[role=status]');
  const hint = document.querySelector('#hint');
  const clear = document.querySelector('#clear');
  let request, expiry, closed = false;
  function finish(message) {
    closed = true;
    token = '';
    request = null;
    clear.hidden = true;
    hint.hidden = true;
    document.querySelectorAll('input').forEach(input => { input.value = ''; });
    buttons.forEach(button => { button.parentElement.hidden = true; });
    status.textContent = message;
  }
  const unavailable = 'This link is invalid, expired or already used. Copy the text directly from your email.';
  if (!['login', 'otp'].includes(kind) || !token) return finish(unavailable);
  if (kind === 'otp') document.querySelector('h1').textContent = 'Copy verification code';

  async function load() {
    const response = await fetch(location.pathname, {
      method: 'POST', cache: 'no-store', redirect: 'error',
      body: new URLSearchParams({key: token, _csrf: document.querySelector('meta[name=csrf-token]').content})
    });
    if (!response.ok) throw new Error();
    token = '';
    const data = await response.json();
    expiry = Date.now() + data.remaining * 1000;
    setTimeout(() => finish(unavailable), Math.max(0, expiry - Date.now()));
    return data.values;
  }
  for (const button of buttons) {
    const field = button.dataset.field;
    if ((field === 'otp') !== (kind === 'otp')) continue;
    button.parentElement.hidden = false;
    button.addEventListener('click', async () => {
      const input = button.nextElementSibling;
      status.textContent = 'Copying…';
      request ||= load();
      let values;
      try { values = await request; } catch { return finish(unavailable); }
      if (closed || Date.now() >= expiry || !values[field]) return finish(unavailable);
      clear.hidden = false;
      try {
        await navigator.clipboard.writeText(values[field]);
        if (closed) return;
        input.value = '';
        input.hidden = true;
        status.textContent = input.getAttribute('aria-label') + ' copied.';
      } catch {
        if (closed) return;
        input.value = values[field];
        input.hidden = false;
        input.focus();
        input.select();
        status.textContent = 'Choose Copy on the selected text, or press Ctrl+C or ⌘C.';
      }
    });
  }
  clear.onclick = () => finish('Details cleared from this page. You can close this tab.');
  window.addEventListener('hashchange', () => { if (location.hash) location.reload(); });
  window.addEventListener('pagehide', () => finish(unavailable));
})();
