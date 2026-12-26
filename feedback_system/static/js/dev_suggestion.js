(function () {
  var MAX_IMAGES = 10;
  var TARGET_BYTES = 380 * 1024;   // 10 photos stay under Vercel's 4.5 MB body limit
  var dialog = document.getElementById('suggestDialog');
  var input = document.getElementById('suggestImages');
  var error = document.getElementById('suggestError');
  var list = document.getElementById('suggestPreviews');
  var send = document.getElementById('suggestSend');
  var picked = [];
  var bot = document.getElementById('suggestBot');
  // Keep the floating button outside the profile cards' stacking contexts.
  document.body.appendChild(bot);
  bot.hidden = false;
  bot.classList.add('show-prompt');
  function hidePrompt() { bot.classList.remove('show-prompt'); }
  window.setTimeout(hidePrompt, 6500);
  function openSuggestion() {
    hidePrompt();
    dialog.showModal();
    document.getElementById('suggestText').focus();
  }
  bot.addEventListener('click', openSuggestion);
  document.getElementById('suggestOpen').addEventListener('click', openSuggestion);
  document.getElementById('suggestClose').addEventListener('click', function () { dialog.close(); });

  function say(message) {
    error.textContent = message;
    error.hidden = !message;
  }

  // Phone photos are large, so each one is resized and saved as JPEG before upload.
  function shrink(file) {
    return new Promise(function (resolve, reject) {
      var url = URL.createObjectURL(file);
      var img = new Image();
      img.onerror = function () { URL.revokeObjectURL(url); reject(); };
      img.onload = function () {
        URL.revokeObjectURL(url);
        var canvas = document.createElement('canvas');
        function attempt(side, quality) {
          var scale = Math.min(1, side / Math.max(img.width, img.height));
          canvas.width = Math.max(1, Math.round(img.width * scale));
          canvas.height = Math.max(1, Math.round(img.height * scale));
          var ctx = canvas.getContext('2d');
          ctx.fillStyle = '#fff';
          ctx.fillRect(0, 0, canvas.width, canvas.height);
          ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
          canvas.toBlob(function (blob) {
            if (!blob) return reject();
            if (blob.size > TARGET_BYTES && side > 400) return attempt(side * 0.8, 0.75);
            resolve(new File([blob], file.name.replace(/\.\w+$/, '') + '.jpg', { type: 'image/jpeg' }));
          }, 'image/jpeg', quality);
        }
        attempt(1600, 0.85);
      };
      img.src = url;
    });
  }

  // Put the chosen photos back into the file input, then redraw the thumbnails.
  function render() {
    var data = new DataTransfer();
    list.textContent = '';
    picked.forEach(function (item) {
      data.items.add(item.file);
      var box = document.createElement('div');
      var img = document.createElement('img');
      var remove = document.createElement('button');
      box.style.cssText = 'position:relative';
      img.src = item.url;
      img.alt = item.file.name;
      img.style.cssText = 'width:72px;height:72px;object-fit:cover;border-radius:8px;display:block';
      remove.type = 'button';
      remove.textContent = '\u00d7';
      remove.setAttribute('aria-label', 'Remove ' + item.file.name);
      remove.style.cssText = 'position:absolute;top:2px;right:2px;width:24px;height:24px;' +
        'border:0;border-radius:50%;background:#071e3d;color:#fff;cursor:pointer;line-height:1';
      remove.addEventListener('click', function () {
        URL.revokeObjectURL(item.url);
        picked.splice(picked.indexOf(item), 1);
        say('');
        render();
      });
      box.appendChild(img);
      box.appendChild(remove);
      list.appendChild(box);
    });
    input.files = data.files;
  }

  input.addEventListener('change', function () {
    var files = Array.prototype.slice.call(input.files);
    var room = MAX_IMAGES - picked.length;
    var message = files.length > room ? 'You can attach up to ' + MAX_IMAGES + ' photos.' : '';
    say('');
    input.disabled = send.disabled = true;
    files.slice(0, room).reduce(function (chain, file) {
      return chain.then(function () {
        return shrink(file).then(function (small) {
          picked.push({ file: small, url: URL.createObjectURL(small) });
        }, function () { message = 'Could not read ' + file.name + '. Use a JPG or PNG photo.'; });
      });
    }, Promise.resolve()).then(function () {
      input.disabled = send.disabled = false;
      render();
      say(message);
    });
  });
})();
