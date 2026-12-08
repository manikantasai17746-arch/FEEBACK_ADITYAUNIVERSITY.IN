document.addEventListener('submit', function (event) {
  if (event.target.matches('form[data-publish-results]') &&
      !window.confirm('Publish these results to the HODs in this department?')) {
    event.preventDefault();
  }
});
