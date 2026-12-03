/* Native navigation without JS; progressively enhanced mutually exclusive tabs. */
(() => {
  const root = document.querySelector('[data-transfer-mode]');
  if (!root) return;
  const nav = root.querySelector('[data-transfer-tabs]');
  const tabs = Array.from(nav.querySelectorAll('[data-transfer-tab]'));
  const valid = mode => mode === 'export' || mode === 'import';
  const initialMode = root.dataset.transferMode === 'export' ? 'export' : 'import';
  const current = () => {
    const hash = location.hash.slice(1);
    if (valid(hash)) return hash;
    const mode = new URL(location.href).searchParams.get('mode');
    return valid(mode) ? mode : initialMode;
  };
  nav.setAttribute('role', 'tablist');
  const select = (mode, push = false, focus = false) => {
    if (!valid(mode)) return;
    root.dataset.transferMode = mode;
    for (const tab of tabs) {
      const active = tab.dataset.transferTab === mode;
      const panel = root.querySelector('#' + tab.dataset.transferTab);
      tab.setAttribute('role', 'tab');
      tab.setAttribute('aria-selected', String(active));
      tab.removeAttribute('aria-current');
      tab.tabIndex = active ? 0 : -1;
      panel.setAttribute('role', 'tabpanel');
      panel.setAttribute('aria-labelledby', tab.id);
      panel.hidden = !active;
      if (active && focus) tab.focus();
    }
    if (push) {
      const url = new URL(location.href);
      url.searchParams.set('mode', mode);
      url.hash = mode;
      history.pushState(null, '', url);
    }
  };
  tabs.forEach(tab => {
    tab.addEventListener('click', event => {
      if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      select(tab.dataset.transferTab, true, true);
    });
    tab.addEventListener('keydown', event => {
      if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
      event.preventDefault();
      const index = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1 : (tabs.indexOf(tab) + 1) % tabs.length;
      select(tabs[index].dataset.transferTab, true, true);
    });
  });
  window.addEventListener('popstate', () => select(current()));
  window.addEventListener('hashchange', () => select(current()));
  select(current());
})();
