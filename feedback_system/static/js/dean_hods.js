(function () {
  'use strict';

  var departments = document.getElementById('hod-departments');
  var add = document.getElementById('add-department');
  if (departments && add) {
    var template = departments.firstElementChild.cloneNode(true);
    add.hidden = false;
    add.addEventListener('click', function () {
      var row = template.cloneNode(true);
      row.querySelector('[data-remove-department]').hidden = false;
      departments.appendChild(row);
      row.querySelector('input').focus();
    });
    departments.addEventListener('click', function (event) {
      if (!event.target.matches('[data-remove-department]')) return;
      var row = event.target.closest('.hod-department');
      var next = row.nextElementSibling;
      row.remove();
      (next ? next.querySelector('input') : add).focus();
    });
  }

  document.addEventListener('submit', function (event) {
    var form = event.target;
    if (!form.matches('form[data-hod-removal]')) return;

    var expected = form.getAttribute('data-name') || '';
    var entered = window.prompt(
      'To remove this HOD, type their name exactly as shown: ' + expected
    );
    if (entered === null) {
      event.preventDefault();
      return;
    }
    if (entered.trim().toLowerCase() !== expected.trim().toLowerCase()) {
      event.preventDefault();
      window.alert('The name does not match. The HOD was not removed.');
      return;
    }

    var confirmation = form.elements.namedItem('confirm_name');
    if (confirmation) confirmation.value = entered;
  });
})();
