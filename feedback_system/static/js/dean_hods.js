(function () {
  'use strict';

  var departments = document.getElementById('hod-departments');
  var add = document.getElementById('add-department');
  function syncYears(row) {
    var hidden = row.querySelector('input[name=department_years]');
    if (!hidden) return;
    hidden.value = Array.prototype.map.call(
      row.querySelectorAll('[data-dept-year]:checked'), function (c) { return c.value; }).join('|');
  }
  if (departments) departments.addEventListener('change', function (e) {
    if (e.target.matches('[data-dept-year]')) syncYears(e.target.closest('.hod-department'));
  });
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
      'For an HOD exclusively in your directly assigned departments, this permanently deletes the HOD login and private question sets. Shared or out-of-scope accounts are only unlinked. Teaching accounts stay unchanged.\n\n' +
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
