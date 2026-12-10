(function () {
  'use strict';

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
