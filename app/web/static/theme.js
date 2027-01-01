/* 4-theme switcher: Clean Dark, Clean Light, Crisp White + Signal Red, Matte Black + Industrial Yellow. */
(() => {
  const storageKey = 'codast.theme.v1';
  const themes = [
    { id: 'dark', label: '다크', bsTheme: 'dark', swatch: '#2563eb' },
    { id: 'light', label: '라이트', bsTheme: 'light', swatch: '#2563eb' },
    { id: 'swiss-red', label: '화이트 레드', bsTheme: 'light', swatch: '#d91e18' },
    { id: 'matte-yellow', label: '블랙 옐로우', bsTheme: 'dark', swatch: '#facc15' },
  ];
  const validIds = new Set(themes.map((item) => item.id));

  function readSavedTheme() {
    try {
      const value = localStorage.getItem(storageKey);
      if (value && validIds.has(value)) return value;
    } catch {
      // Ignore storage access failures in private/restricted browsers.
    }
    return 'dark';
  }

  function applyTheme(id, persist = true) {
    const chosen = themes.find((item) => item.id === id) || themes[0];
    const classes = document.documentElement.classList;
    classes?.add('codast-theme-switching');
    document.documentElement.dataset.codastTheme = chosen.id;
    document.documentElement.dataset.bsTheme = chosen.bsTheme;
    if (persist) {
      try {
        localStorage.setItem(storageKey, chosen.id);
      } catch {
        // Ignore storage write failures.
      }
    }
    syncButtons(chosen);
    if (typeof requestAnimationFrame === 'function') {
      requestAnimationFrame(() => classes?.remove('codast-theme-switching'));
    } else {
      classes?.remove('codast-theme-switching');
    }
    return chosen.id;
  }

  function syncButtons(chosen) {
    const inlineGroup = document.getElementById('theme-switcher');
    if (inlineGroup) {
      for (const node of inlineGroup.querySelectorAll('button[data-theme-choice]')) {
        node.setAttribute('aria-pressed', String(node.dataset.themeChoice === chosen.id));
      }
    }
    const trigger = document.getElementById('theme-menu-toggle');
    if (trigger) {
      trigger.dataset.activeTheme = chosen.id;
      trigger.title = '테마 변경: ' + chosen.label;
      trigger.setAttribute('aria-label', '테마 변경, 현재 ' + chosen.label);
    }
    const menu = document.getElementById('theme-menu');
    if (menu) {
      for (const node of menu.querySelectorAll('button[data-theme-choice]')) {
        node.setAttribute('aria-pressed', String(node.dataset.themeChoice === chosen.id));
      }
    }
  }

  function mountSwitcher() {
    const actions = document.querySelector('#app-bar .app-bar-actions');
    if (!actions || document.getElementById('theme-switcher')) return;

    const inlineGroup = document.createElement('div');
    inlineGroup.id = 'theme-switcher';
    inlineGroup.className = 'theme-switcher';
    inlineGroup.setAttribute('role', 'group');
    inlineGroup.setAttribute('aria-label', '화면 테마 선택');

    const menu = document.createElement('section');
    menu.id = 'theme-menu';
    menu.className = 'shell-menu theme-menu';
    menu.setAttribute('popover', 'auto');
    menu.setAttribute('aria-label', '화면 테마 선택');
    const heading = document.createElement('h2');
    heading.textContent = '화면 테마';
    menu.append(heading);

    const trigger = document.createElement('button');
    trigger.id = 'theme-menu-toggle';
    trigger.type = 'button';
    trigger.className = 'btn btn-outline-secondary theme-menu-toggle';
    trigger.setAttribute('popovertarget', 'theme-menu');
    trigger.setAttribute('aria-expanded', 'false');
    trigger.setAttribute('aria-controls', 'theme-menu');
    const dot = document.createElement('span');
    dot.className = 'theme-swatch-dot';
    dot.setAttribute('aria-hidden', 'true');
    trigger.append(dot);

    menu.addEventListener('beforetoggle', (event) => {
      trigger.setAttribute('aria-expanded', String(event.newState === 'open'));
    });

    for (const item of themes) {
      const inlineBtn = document.createElement('button');
      inlineBtn.type = 'button';
      inlineBtn.className = 'theme-option-btn';
      inlineBtn.dataset.themeChoice = item.id;
      inlineBtn.textContent = item.label;
      inlineBtn.onclick = () => applyTheme(item.id, true);
      inlineGroup.append(inlineBtn);

      const menuBtn = document.createElement('button');
      menuBtn.type = 'button';
      menuBtn.className = 'shell-menu-item theme-menu-item';
      menuBtn.dataset.themeChoice = item.id;
      const swatch = document.createElement('span');
      swatch.className = 'theme-menu-swatch';
      swatch.dataset.themePreview = item.id;
      swatch.setAttribute('aria-hidden', 'true');
      const label = document.createElement('strong');
      label.textContent = item.label;
      menuBtn.append(swatch, label);
      menuBtn.onclick = () => {
        applyTheme(item.id, true);
        if (menu.matches(':popover-open')) menu.hidePopover();
      };
      menu.append(menuBtn);
    }

    actions.prepend(inlineGroup, trigger);
    document.getElementById('app-bar')?.append(menu);
    syncButtons(themes.find((item) => item.id === document.documentElement.dataset.codastTheme) || themes[0]);
  }

  applyTheme(readSavedTheme(), false);

  window.codastTheme = {
    list: () => themes.map((item) => ({ ...item })),
    current: () => document.documentElement.dataset.codastTheme || 'dark',
    set: (id) => applyTheme(id, true),
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', mountSwitcher);
  } else {
    mountSwitcher();
  }
})();
