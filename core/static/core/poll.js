// Reload the submission page once judging finishes (no inline script: CSP script-src 'self').
(function () {
  var el = document.getElementById('poll');
  if (!el) return;
  var url = el.dataset.url, q = document.getElementById('queue-pos');
  function tick() {
    fetch(url, {credentials: 'same-origin'}).then(function (r) { return r.json(); }).then(function (d) {
      if (d.status !== 'queued' && d.status !== 'running') { location.reload(); return; }
      if (q) q.textContent = d.status === 'running' ? 'กำลังตรวจ…' : 'ลำดับในคิว: ' + d.queue;
      setTimeout(tick, 3000);
    }).catch(function () { setTimeout(tick, 10000); });
  }
  setTimeout(tick, 2000);
})();
