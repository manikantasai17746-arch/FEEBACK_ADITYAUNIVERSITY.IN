/* Excel summary: "Download" first opens a box listing the columns; the file then holds
   only the ticked ones. Without <dialog> support the form downloads every column. */
(function () {
  var form = document.getElementById('sx-form');
  var dialog = document.getElementById('sx-columns');
  if (!form || !dialog || typeof dialog.showModal !== 'function') return;
  var boxes = dialog.querySelectorAll('input[name="cols"]');
  var confirmButton = dialog.querySelector('[data-sx-confirm]');
  var count = dialog.querySelector('[data-sx-count]');

  function refresh() {
    var n = dialog.querySelectorAll('input[name="cols"]:checked').length;
    count.textContent = n + ' of ' + boxes.length + ' selected';
    confirmButton.disabled = n === 0;
  }
  function setAll(on) {
    boxes.forEach(function (box) { box.checked = on; });
    refresh();
  }

  form.addEventListener('submit', function (e) {
    if (!dialog.open) {              // first click: show the columns
      e.preventDefault();
      refresh();
      dialog.showModal();
    } else {                         // confirmed: let the download start, then close
      setTimeout(function () { dialog.close(); }, 0);
    }
  });
  dialog.addEventListener('change', refresh);
  dialog.querySelector('[data-sx-all]').addEventListener('click', function () { setAll(true); });
  dialog.querySelector('[data-sx-none]').addEventListener('click', function () { setAll(false); });
  dialog.querySelector('[data-sx-cancel]').addEventListener('click', function () { dialog.close(); });
})();
