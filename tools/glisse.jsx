import { createRoot } from 'react-dom/client';
import { createPortal } from 'react-dom';
import { useLayoutEffect } from 'react';
import { TabBar, SegmentedControl } from 'glisse';

// Keep the existing anchors and theme inputs as the source of truth. No settings
// forms, credentials, or unsaved group changes are managed by this React root.
const html = document.documentElement;
const originalNav = document.querySelector('.nav-list');
const originalTheme = document.getElementById('theme-switch');
const links = [...originalNav.querySelectorAll('[data-view-link]')];
const items = links.map(link => ({
  label: link.lastChild.textContent.trim(), value: link.dataset.viewLink, href: link.hash,
}));
const icons = {
  light: <><circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.4 1.4m11.2 11.2L19 19M5 19l1.4-1.4M17.6 6.4 19 5"/></>,
  dark: <path d="M20.5 15A9 9 0 0 1 9 3.5 9 9 0 1 0 20.5 15Z"/>,
  auto: <><circle cx="12" cy="12" r="9"/><path fill="currentColor" d="M12 3a9 9 0 0 0 0 18Z"/></>,
};
const radios = [...originalTheme.querySelectorAll('input')];
const themes = radios.map(input => {
  const title = input.getAttribute('aria-label');
  return { value: input.value, label: <span className="glisse-icon" title={title}>
    <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round">{icons[input.value]}</svg>
    <span className="glisse-label">{title}</span>
  </span> };
});
const navHost = document.createElement('div');
const themeHost = document.createElement('div');
navHost.className = 'glisse-nav';
themeHost.className = 'glisse-appearance';
originalNav.after(navHost);
originalTheme.after(themeHost);
const root = createRoot(navHost);

function Controls({ view, theme }) {
  useLayoutEffect(() => {
    html.classList.add('glisse-ready');
    return () => html.classList.remove('glisse-ready');
  }, []);
  return <>
    <TabBar aria-label="管理分区" items={items} value={view}
      onClick={event => {
        const link = event.target.closest('a');
        if (!link || event.defaultPrevented || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        links.find(source => source.hash === link.hash)?.click();
      }}/>
    {createPortal(<SegmentedControl aria-label="管理页外观" items={themes} size="lg" value={theme}
      onValueChange={value => radios.find(input => input.value === value)?.click()}/>, themeHost)}
  </>;
}

function sync() {
  root.render(html.dataset.pageStyle === 'glisse'
    ? <Controls view={links.find(link => link.hasAttribute('aria-current'))?.dataset.viewLink} theme={originalTheme.dataset.value}/>
    : null);
}
const watcher = new MutationObserver(sync);
watcher.observe(html, { attributes: true, attributeFilter: ['data-page-style'] });
watcher.observe(originalTheme, { attributes: true, attributeFilter: ['data-value'] });
watcher.observe(originalNav, { attributes: true, subtree: true, attributeFilter: ['aria-current'] });
sync();
