// Bulk status controls for the Student Complaints table (Dean and Admin pages share this).
function bindComplaintBulk() {
  var form = document.getElementById('complaint-bulk');
  if (!form) return;
  var all = document.getElementById('complaint-select-all');
  var count = document.getElementById('complaint-bulk-count');
  var boxes = function () {
    return Array.prototype.slice.call(document.querySelectorAll('input[name="complaint_ids"]'));
  };
  var refresh = function () {
    var n = boxes().filter(function (b) { return b.checked; }).length;
    if (count) count.textContent = n ? n + ' selected' : '';
    if (all) all.checked = n > 0 && n === boxes().length;
  };
  if (all) {
    all.addEventListener('change', function () {
      boxes().forEach(function (b) { b.checked = all.checked; });
      refresh();
    });
  }
  boxes().forEach(function (b) { b.addEventListener('change', refresh); });
  form.addEventListener('submit', function (event) {
    var button = event.submitter;
    if (!button) return;
    if (button.value === 'selected' && !boxes().some(function (b) { return b.checked; })) {
      event.preventDefault();
      alert('Select at least one complaint first.');
    } else if (button.value === 'filtered' &&
               !confirm('Change every complaint that matches these filters?')) {
      event.preventDefault();
    }
  });
  refresh();
}
bindComplaintBulk();
