document.querySelectorAll('[data-toggle]').forEach(function (b) {
  b.onclick = function () { var i = b.parentNode.querySelector('input'); i.type = i.type === 'password' ? 'text' : 'password'; b.textContent = i.type === 'password' ? 'Show' : 'Hide'; };
});
document.querySelectorAll('[data-confirm]').forEach(function (el) {
  el.addEventListener(el.tagName === 'FORM' ? 'submit' : 'click', function (e) { if (!confirm(el.dataset.confirm)) e.preventDefault(); });
});
var ef = document.getElementById('ef');
if (ef) {
  var set = function (id, v) { document.getElementById(id).value = v; };
  document.querySelectorAll('td.c').forEach(function (td) {
    function pick() {
      document.querySelectorAll('td.sel').forEach(function (x) { x.classList.remove('sel'); });
      td.classList.add('sel');
      set('f_id', td.dataset.id || ''); set('f_day', td.dataset.day); set('f_period', td.dataset.period);
      if (td.dataset.id) { set('f_subject', td.dataset.subject); set('f_faculty', td.dataset.faculty); set('f_room', td.dataset.room); }
      document.getElementById('ftitle').textContent = td.dataset.id ? 'Edit this session' : 'Add a session to this empty slot';
      ef.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
    td.onclick = pick;
    td.onkeydown = function (e) { if (e.key === 'Enter') pick(); };
  });
}
