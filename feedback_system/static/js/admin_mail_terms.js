// Admin > Student e-mails: keep each department's "All semesters" box in step with its semesters.
(function () {
  function groupBoxes(group) {
    return Array.prototype.slice.call(document.querySelectorAll('.mail-term-box[data-group="' + group + '"]'));
  }
  function syncAll(group) {
    var boxes = groupBoxes(group);
    var all = document.querySelector('.mail-all[data-group="' + group + '"]');
    if (all && boxes.length) all.checked = boxes.every(function (b) { return b.checked; });
  }
  document.addEventListener('change', function (e) {
    var t = e.target;
    if (t.classList.contains('mail-all')) {
      groupBoxes(t.getAttribute('data-group')).forEach(function (b) { b.checked = t.checked; });
    } else if (t.classList.contains('mail-term-box')) {
      syncAll(t.getAttribute('data-group'));
    }
  });
})();
