(function () {
  var dialog = document.getElementById('suggestDialog');
  var input = document.getElementById('suggestImages');
  var error = document.getElementById('suggestError');
  document.getElementById('suggestOpen').addEventListener('click', function () { dialog.showModal(); });
  document.getElementById('suggestClose').addEventListener('click', function () { dialog.close(); });
  input.addEventListener('change', function () {
    var files = Array.prototype.slice.call(input.files);
    var bad = files.length > 3 || files.some(function (f) { return f.size > 1300 * 1024; });
    error.textContent = bad ? 'Choose up to 3 images of at most 1.3 MB each.' : '';
    error.hidden = !bad;
    if (bad) input.value = '';
  });
})();
