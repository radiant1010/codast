'use strict';
const { app, BrowserWindow, Menu, dialog, ipcMain, screen, session, shell } = require('electron');
const fs = require('node:fs');
const path = require('node:path');
const backend = require('./backend');
const { restoreBounds, sameOrigin, webLink } = require('./window');

const DARK = '#0e0e0e';
const FIRST_PORT = Number(process.env.CODAST_PORT) || 8765;
const WEB_PREFERENCES = {
  preload: path.join(__dirname, 'preload.js'),
  contextIsolation: true,
  nodeIntegration: false,
  sandbox: true,
  spellcheck: false, // Chromium would download dictionaries.
};

let splash = null;
let main = null;
let child = null; // The running setup or server process.
let logFd = null;
let answer = null; // Resolves the question the splash window is showing.
let state = {};
let stopping = false;

const userFile = (...names) => path.join(app.getPath('userData'), ...names);
const logPath = () => userFile('logs', 'desktop.log');

function openLog() {
  if (logFd !== null) fs.closeSync(logFd);
  fs.mkdirSync(userFile('logs'), { recursive: true });
  if (fs.existsSync(logPath())) fs.renameSync(logPath(), userFile('logs', 'desktop.previous.log'));
  logFd = fs.openSync(logPath(), 'a');
}

function sendState() {
  if (!splash) return;
  const seconds = Math.round((Date.now() - state.since) / 1000);
  splash.webContents.send('splash:state', { ...state, seconds, line: backend.lastLine(logPath()), log: logPath() });
}

function report(step, title, detail = '', mode = 'busy') {
  state = { step, title, detail, mode, since: Date.now() };
  sendState();
}

async function showSplash() {
  if (splash) return;
  splash = new BrowserWindow({
    width: 600, height: 460, resizable: false, maximizable: false, show: false,
    title: 'CODAST', backgroundColor: DARK, webPreferences: WEB_PREFERENCES,
  });
  splash.setMenu(null);
  const timer = setInterval(sendState, 500);
  splash.once('ready-to-show', () => splash?.show());
  splash.once('closed', () => {
    clearInterval(timer);
    splash = null;
    answer?.('cancel');
  });
  await splash.loadFile(path.join(__dirname, 'splash.html'));
}

function ask(title, detail, mode) {
  report(state.step, title, detail, mode);
  return new Promise((resolve) => { answer = resolve; }).finally(() => { answer = null; });
}

async function replacePrevious(root) {
  const previous = await backend.previousServer(root);
  if (!previous) return true;
  const jobs = await backend.runningJobs(previous.port);
  if (jobs === null || jobs.length) {
    const reply = await ask('이전 CODAST 서버가 실행 중입니다', jobs
      ? `계속하면 진행 중인 작업 ${jobs.length}개가 중단됩니다. 중단한 작업은 실행 기록에 남습니다.`
      : '서버가 응답하지 않아 진행 중인 작업을 확인할 수 없습니다. 계속하면 그 작업과 CODAST에서 연 IDE도 함께 닫힙니다.', 'confirm');
    if (reply !== 'replace') return false;
  }
  report('check', '이전 서버를 종료하는 중입니다');
  await backend.replaceServer(previous, jobs);
  return true;
}

/** Runs setup and the server once. Returns false when the user chose to keep the previous server. */
async function start() {
  report('check', '실행 환경을 확인하는 중입니다');
  const checkout = backend.findRoot(process.env.CODAST_HOME || (app.isPackaged ? path.dirname(app.getPath('exe')) : __dirname));
  const root = checkout || (app.isPackaged && !process.env.CODAST_HOME ? backend.dataFolder() : null);
  if (!root) throw new Error('CODAST 폴더를 찾지 못했습니다. 앱을 CODAST 저장소 폴더 안에서 실행하세요.');
  if (!(await replacePrevious(root))) return false;
  if (!checkout) await backend.installSource(path.join(process.resourcesPath, 'codast'), root, app.getVersion());
  if (!(await backend.environmentReady(root))) {
    if (stopping) return false;
    report('install', 'Python과 패키지를 설치하는 중입니다', '처음 실행하거나 패키지가 바뀌었을 때만 진행하며 몇 분 걸릴 수 있습니다.');
    child = backend.startSetup(root, logFd);
    try {
      await backend.finished(child);
    } catch (error) {
      throw Object.assign(error, {
        title: 'Python과 패키지를 설치하지 못했습니다',
        hint: '인터넷 연결을 확인한 뒤 다시 시도하세요. 이미 내려받은 항목은 다시 사용합니다.',
      });
    }
  }
  if (stopping) return false;
  report('server', 'CODAST 서버를 시작하는 중입니다');
  const port = await backend.choosePort(FIRST_PORT);
  const server = backend.startServer(root, port, logFd);
  child = server;
  await backend.waitReady(port, server);
  if (stopping) return false;
  server.once('exit', (code) => {
    if (!stopping) void boot(new Error(`서버가 예기치 않게 종료되었습니다(종료 코드 ${code}).`));
  });
  openMain(backend.serverUrl(port));
  return true;
}

/** Shows the splash window until a server is up. A given error is shown first, waiting for a retry. */
async function boot(error = null) {
  await showSplash();
  if (main) {
    saveBounds();
    main.destroy();
  }
  for (;;) {
    if (!error) {
      try {
        openLog();
        if (!(await start())) app.quit();
        return;
      } catch (failure) {
        error = failure;
        if (child) await backend.stop(child);
      }
    }
    if (stopping || !splash) return;
    const reply = await ask(error.title || 'CODAST를 시작하지 못했습니다', [error.message, error.hint].filter(Boolean).join(' '), 'error');
    if (reply !== 'retry') return;
    error = null;
  }
}

function saveBounds() {
  if (!main) return;
  try {
    fs.writeFileSync(userFile('window.json'), JSON.stringify({ ...main.getNormalBounds(), maximized: main.isMaximized() }));
  } catch { /* The next start uses the default size. */ }
}

function savedBounds() {
  try {
    return JSON.parse(fs.readFileSync(userFile('window.json'), 'utf8'));
  } catch {
    return null;
  }
}

function openMain(origin) {
  const { maximized, ...bounds } = restoreBounds(savedBounds(), screen.getAllDisplays().map((display) => display.workArea));
  main = new BrowserWindow({
    ...bounds, minWidth: 480, minHeight: 500, show: false, title: 'CODAST', backgroundColor: DARK, webPreferences: WEB_PREFERENCES,
  });
  main.setMenuBarVisibility(false);
  const page = main.webContents;
  main.once('ready-to-show', () => {
    if (maximized) main.maximize();
    main.show();
    splash?.destroy();
  });
  main.on('close', saveBounds);
  main.once('closed', () => { main = null; });
  const stayLocal = (event) => { if (!sameOrigin(event.url, origin)) event.preventDefault(); };
  page.on('will-navigate', stayLocal);
  page.on('will-redirect', stayLocal);
  page.setWindowOpenHandler(({ url }) => {
    if (webLink(url) && !sameOrigin(url, origin)) void shell.openExternal(url).catch(() => {});
    return { action: 'deny' };
  });
  // Electron silently keeps the window open when a page has unsaved changes, so ask here.
  page.on('will-prevent-unload', (event) => {
    const choice = dialog.showMessageBoxSync(main, {
      type: 'warning', title: 'CODAST', message: '저장하지 않은 변경사항이 있습니다.',
      detail: '나가면 변경사항이 사라집니다.', buttons: ['나가기', '계속 편집'], defaultId: 1, cancelId: 1, noLink: true,
    });
    if (choice === 0) event.preventDefault();
  });
  void main.loadURL(`${origin}/`);
}

function ready() {
  const allowed = (permission) => permission === 'clipboard-sanitized-write';
  session.defaultSession.setPermissionRequestHandler((_page, permission, reply) => reply(allowed(permission)));
  session.defaultSession.setPermissionCheckHandler((_page, permission) => allowed(permission));
  // Never shown: it only provides the reload and developer tool shortcuts.
  Menu.setApplicationMenu(Menu.buildFromTemplate([{
    label: 'CODAST', submenu: [{ role: 'reload' }, { role: 'forceReload' }, { role: 'toggleDevTools' }],
  }]));
  ipcMain.on('splash:act', (event, name) => { if (event.sender === splash?.webContents) answer?.(name); });
  void boot();
}

if (app.requestSingleInstanceLock()) {
  app.on('second-instance', () => {
    if (stopping) {
      app.relaunch();
      return;
    }
    const window = splash || main;
    if (!window) return;
    if (window.isMinimized()) window.restore();
    window.show();
    window.focus();
  });
  app.on('window-all-closed', () => app.quit());
  // After every window agreed to close. Quitting resumes once the server has stopped.
  app.on('will-quit', (event) => {
    event.preventDefault();
    if (stopping) return;
    stopping = true;
    void (child ? backend.stop(child) : Promise.resolve()).finally(() => app.exit(0));
  });
  void app.whenReady().then(ready);
} else {
  app.exit(0);
}
