/* Adds one discoverability link to the original demo. No existing markup,
   styling or behaviour is changed; the original app.js remains untouched. */
(function () {
  function addLink() {
    var actions = document.querySelector('.top-actions');
    if (!actions || document.getElementById('role-portal-link')) return;
    var link = document.createElement('a');
    link.id = 'role-portal-link';
    link.href = '/portal';
    link.className = 'badge';
    link.title = 'Open the role-based admin, citizen and volunteer panels';
    link.textContent = 'ROLE PORTAL ↗';
    actions.insertBefore(link, actions.firstChild);
  }
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', addLink);
  } else {
    addLink();
  }
})();
