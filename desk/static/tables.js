(() => {
  for (const form of document.querySelectorAll('form[data-live-table]')) {
    const body = form.querySelector('[data-table-results]');
    if (!body) continue;
    for (const panel of form.querySelectorAll('[popover]')) {
      const trigger = form.querySelector('[popovertarget="' + panel.id + '"]');
      const selected = () => panel.querySelector('input:checked')?.value || '';
      const refresh = () => {
        trigger.classList.toggle('active', Boolean(selected()));
        if (panel.id === 'choices-sort') {
          const direction = selected();
          trigger.closest('th').setAttribute('aria-sort', direction === 'oldest' ? 'ascending' : direction === 'newest' ? 'descending' : 'other');
          trigger.querySelector('span').textContent = direction === 'oldest' ? '↑' : direction === 'newest' ? '↓' : '↕';
        }
      };
      refresh();
      const positionPanel = () => {
        if (!panel.matches(':popover-open')) return;
        const rect = trigger.getBoundingClientRect();
        panel.style.left = Math.max(8, Math.min(rect.left, innerWidth - panel.offsetWidth - 8)) + 'px';
        panel.style.top = Math.max(8, Math.min(rect.bottom + 4, innerHeight - panel.offsetHeight - 8)) + 'px';
      };
      window.addEventListener('resize', positionPanel);
      panel.addEventListener('toggle', () => {
        trigger.setAttribute('aria-expanded', String(panel.matches(':popover-open')));
        positionPanel();
      });
      panel.addEventListener('change', () => {
        refresh();
        panel.hidePopover();
        trigger.focus();
      });
    }
    let timer, pending, sequence = 0;
    const update = () => {
      clearTimeout(timer);
      pending?.abort();
      const current = ++sequence;
      timer = setTimeout(async () => {
        const url = new URL(form.getAttribute('action'), location.href);
        url.search = new URLSearchParams(new FormData(form)).toString();
        const controller = new AbortController();
        pending = controller;
        try {
          const response = await fetch(url, {signal: controller.signal, headers: {Accept: 'text/html'}});
          if (!response.ok || response.redirected) throw new Error('Filter request failed');
          const parsed = new DOMParser().parseFromString(await response.text(), 'text/html');
          const fresh = parsed.querySelector(`#${form.id} [data-table-results]`);
          if (!fresh || current !== sequence || controller.signal.aborted) return;
          body.innerHTML = fresh.innerHTML;
          form.querySelector('[data-count]').textContent=parsed.querySelector('[data-count]').textContent;
          const download=document.querySelector('[data-export]');
          if (download) download.setAttribute('href', parsed.querySelector('[data-export]').getAttribute('href'));
          history.replaceState(null, '', url);
        } catch (error) {
          if (error.name !== 'AbortError') location.assign(url);
        } finally {
          if (pending === controller) pending = null;
        }
      }, 250);
    };
    form.addEventListener('input', event => {if (event.target.matches('input, select')) update();});
    form.addEventListener('change', event => {if (event.target.matches('select')) update();});
    form.addEventListener('submit', event => {event.preventDefault(); update();});
  }
})();
