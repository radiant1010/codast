const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('app/web/static/theme.js', 'utf8');

function boot(storage = new Map()) {
  const documentElement = { dataset: {} };
  const context = {
    window: {},
    document: {
      readyState: 'complete',
      documentElement,
      querySelector: () => null,
      getElementById: () => null,
      addEventListener() {},
    },
    localStorage: {
      getItem: (k) => storage.get(k) ?? null,
      setItem: (k, v) => storage.set(k, v),
    },
  };
  vm.createContext(context);
  vm.runInContext(source, context);
  return { api: context.window.codastTheme, dataset: documentElement.dataset, storage };
}

test('defaults to dark theme and exposes all four themes', () => {
  const { api, dataset } = boot();
  assert.equal(api.current(), 'dark');
  assert.equal(dataset.codastTheme, 'dark');
  assert.equal(dataset.bsTheme, 'dark');
  assert.deepEqual(
    Array.from(api.list(), (item) => item.id),
    ['dark', 'light', 'swiss-red', 'matte-yellow'],
  );
});

test('switching themes updates both data-codast-theme and data-bs-theme and persists', () => {
  const storage = new Map();
  const { api, dataset } = boot(storage);

  api.set('swiss-red');
  assert.equal(dataset.codastTheme, 'swiss-red');
  assert.equal(dataset.bsTheme, 'light');
  assert.equal(storage.get('codast.theme.v1'), 'swiss-red');

  api.set('matte-yellow');
  assert.equal(dataset.codastTheme, 'matte-yellow');
  assert.equal(dataset.bsTheme, 'dark');
  assert.equal(storage.get('codast.theme.v1'), 'matte-yellow');

  const reloaded = boot(storage);
  assert.equal(reloaded.api.current(), 'matte-yellow');
  assert.equal(reloaded.dataset.bsTheme, 'dark');
});

test('invalid stored theme falls back safely to dark', () => {
  const storage = new Map([['codast.theme.v1', 'unknown-neon']]);
  const { api, dataset } = boot(storage);
  assert.equal(api.current(), 'dark');
  assert.equal(dataset.codastTheme, 'dark');
  assert.equal(dataset.bsTheme, 'dark');
});
