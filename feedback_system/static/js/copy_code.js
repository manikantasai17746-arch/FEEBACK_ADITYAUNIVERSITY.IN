/* Shows the code from the link (the part after "#", which is never sent to the server) and
   copies it on request. Digits only, written with textContent so nothing can inject markup. */
(function () {
  var match = /(?:^#|&)c=(\d{4,10})(?:&|$)/.exec(window.location.hash || '');
  var codeEl = document.getElementById('code');
  var btn = document.getElementById('copy');
  var note = document.getElementById('note');
  if (!match || !codeEl || !btn) { return; }
  var code = match[1];
  codeEl.textContent = code;
  document.getElementById('has-code').hidden = false;
  document.getElementById('no-code').hidden = true;
  // Keep the code out of this device's history and out of anything copied from the address bar.
  try { window.history.replaceState(null, '', window.location.pathname); } catch (e) {}

  function done() {
    btn.textContent = 'Copied \u2713';
    btn.classList.add('done');
    note.textContent = 'Copied. Now go back and paste it.';
    setTimeout(function () { btn.textContent = 'Copy code'; btn.classList.remove('done'); }, 2500);
  }
  function fallback() {
    var range = document.createRange();
    range.selectNodeContents(codeEl);
    var sel = window.getSelection();
    sel.removeAllRanges();
    sel.addRange(range);
    var ok = false;
    try { ok = document.execCommand('copy'); } catch (e) {}
    if (ok) { done(); } else { note.textContent = 'Select the code above and copy it.'; }
  }
  btn.addEventListener('click', function () {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(code).then(done, fallback);
    } else {
      fallback();
    }
  });
})();
