(function () {
  var buttons = document.querySelectorAll('[data-copy]');
  function textOf(btn) {
    var box = btn.closest('.prompt, .code');
    var code = box && box.querySelector('pre code');
    return code ? code.innerText.replace(/\n$/, '') : '';
  }
  function fallbackCopy(text) {
    var ta = document.createElement('textarea');
    ta.value = text; ta.setAttribute('readonly', ''); ta.style.position = 'fixed'; ta.style.opacity = '0';
    document.body.appendChild(ta); ta.select();
    var ok = false;
    try { ok = document.execCommand('copy'); } catch (e) {}
    document.body.removeChild(ta);
    return ok;
  }
  function flash(btn, msg) {
    var old = btn.getAttribute('data-label') || btn.textContent;
    btn.setAttribute('data-label', old);
    btn.textContent = msg; btn.classList.add('done');
    setTimeout(function () { btn.textContent = old; btn.classList.remove('done'); }, 1800);
  }
  buttons.forEach(function (btn) {
    btn.addEventListener('click', function () {
      var text = textOf(btn);
      if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(text).then(function () { flash(btn, 'Copied'); },
          function () { flash(btn, fallbackCopy(text) ? 'Copied' : 'Press Ctrl+C'); });
      } else {
        flash(btn, fallbackCopy(text) ? 'Copied' : 'Press Ctrl+C');
      }
    });
  });
})();
