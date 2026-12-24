(function () {
  var root = document.getElementById('hfBatch');
  if (!root) return;
  var btn = document.getElementById('hfBatchPublish');
  var msg = document.getElementById('hfBatchMsg');
  var deadline = document.getElementById('hfBatchDeadline');

  function say(text, kind) { msg.textContent = text; msg.className = 'hfb-msg ' + (kind || ''); }

  btn.addEventListener('click', function () {
    var ids = Array.prototype.map.call(document.querySelectorAll('.hfb-pick:checked'),
      function (c) { return parseInt(c.value, 10); });
    if (!ids.length) { say('Select at least one form.', 'error'); return; }
    if (!deadline.value) { say('Set one deadline for all forms.', 'error'); return; }
    btn.disabled = true;
    say('Publishing…');
    fetch(root.getAttribute('data-api-publish'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'same-origin',
      body: JSON.stringify({
        form_ids: ids,
        deadline_at: deadline.value,
        branch_id: root.getAttribute('data-branch-id') || null
      })
    }).then(function (r) {
      return r.json().then(function (d) { return { ok: r.ok && d.ok !== false, data: d }; });
    }).then(function (res) {
      if (res.ok) {
        var n = res.data.published.length, f = (res.data.failed || []).length;
        say('Published ' + n + ' form(s)' + (f ? ', ' + f + ' could not be published' : '') + '.', f ? '' : 'ok');
        if (!f) {
          setTimeout(function () { window.location.href = root.getAttribute('data-overview-url'); }, 1200);
        } else {
          btn.disabled = false;
        }
        return;
      }
      btn.disabled = false;
      say(res.data.error || 'Could not publish. Check the forms and try again.', 'error');
    }).catch(function () {
      btn.disabled = false;
      say('Network error. Try again.', 'error');
    });
  });
})();
