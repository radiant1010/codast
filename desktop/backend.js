// Python setup, port choice and the server process. No Electron here, so tests can run it with plain Node.
'use strict';
const { spawn, execFile } = require('node:child_process');
const fs = require('node:fs');
const net = require('node:net');
const path = require('node:path');

const LOCAL = '127.0.0.1';
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const exited = (child) => child.exitCode !== null || child.signalCode !== null;
const serverUrl = (port) => `http://${LOCAL}:${port}`;
const python = (root) => path.join(root, '.venv', 'Scripts', 'python.exe');
const sourceVersion = (root) => path.join(root, '.local', 'source-version');

function run(file, args, options = {}) {
  return new Promise((resolve) => {
    execFile(file, args, { windowsHide: true, timeout: 30000, ...options }, (error, stdout) => resolve({ ok: !error, stdout }));
  });
}

/** The nearest parent folder that is a CODAST checkout. */
function findRoot(start) {
  for (let folder = path.resolve(start); ; folder = path.dirname(folder)) {
    if (['start.py', 'codast.ps1', 'app/main.py'].every((name) => fs.existsSync(path.join(folder, name)))) return folder;
    if (folder === path.dirname(folder)) return null;
  }
}

/** Where an installed app runs: a copy of its source next to the packages and records, outside the program folder. */
const dataFolder = () => path.join(process.env.LOCALAPPDATA, 'CODAST');

/** Puts the files that came with the app into the data folder, unless this exact installation already did. */
async function installSource(source, root, version) {
  const stamp = sourceVersion(root);
  const wanted = `${version} ${fs.statSync(source).mtimeMs}`;
  if (fs.existsSync(stamp) && fs.readFileSync(stamp, 'utf8') === wanted) return;
  await fs.promises.rm(stamp, { force: true }); // An interrupted copy must run again.
  for (const name of await fs.promises.readdir(source)) {
    await fs.promises.rm(path.join(root, name), { recursive: true, force: true, maxRetries: 5 });
    await fs.promises.cp(path.join(source, name), path.join(root, name), { recursive: true });
  }
  await fs.promises.mkdir(path.dirname(stamp), { recursive: true });
  await fs.promises.writeFile(stamp, wanted);
}

/** An installed app keeps its Python and downloads to itself, so that removing it removes them too. */
function setupEnvironment(root) {
  const env = { ...process.env, UV_PROJECT_ENVIRONMENT: path.join(root, '.venv') };
  if (!fs.existsSync(sourceVersion(root))) return env;
  const local = path.join(root, '.local');
  return { ...env, UV_MANAGED_PYTHON: '1', UV_PYTHON_INSTALL_DIR: path.join(local, 'uv-python'), UV_CACHE_DIR: path.join(local, 'uv-cache') };
}

async function environmentReady(root) {
  if (!fs.existsSync(python(root))) return false;
  const local = path.join(root, '.local', 'uv', 'uv.exe');
  return (await run(fs.existsSync(local) ? local : 'uv', ['sync', '--locked', '--inexact', '--check'],
    { cwd: root, env: setupEnvironment(root) })).ok;
}

/** Same uv, Python and package policy as `codast.cmd start`, because it is the same script. */
function startSetup(root, logFd) {
  const command = '[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false); & .\\codast.ps1 setup; exit $LASTEXITCODE';
  return spawn(path.join(process.env.SystemRoot, 'System32/WindowsPowerShell/v1.0/powershell.exe'),
    ['-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-Command', command],
    { cwd: root, env: setupEnvironment(root), windowsHide: true, stdio: ['ignore', logFd, logFd] });
}

function finished(child) {
  return new Promise((resolve, reject) => {
    const done = (code) => (code === 0 ? resolve() : reject(new Error(`종료 코드 ${code}`)));
    if (exited(child)) done(child.exitCode);
    child.once('exit', done);
    child.once('error', reject);
  });
}

function portFree(port) {
  return new Promise((resolve) => {
    const probe = net.createServer().once('error', () => resolve(false));
    probe.listen(port, LOCAL, () => probe.close(() => resolve(true)));
  });
}

/** Ports are tried in order: theme and drafts are stored per address, so a random port would look like a reset. */
async function choosePort(first) {
  for (let port = first; port < first + 20 && port <= 65535; port++) if (await portFree(port)) return port;
  throw new Error(`${first}번부터 20개 포트를 모두 다른 프로그램이 사용하고 있습니다.`);
}

/** The server start.py recorded, only while that exact process still listens on that exact port. */
async function previousServer(root) {
  let record;
  try {
    record = JSON.parse(fs.readFileSync(path.join(root, '.local', 'server.json'), 'utf8'));
  } catch {
    return null;
  }
  if (!Number.isInteger(record?.pid) || !Number.isInteger(record?.port)) return null;
  const { stdout } = await run('netstat', ['-ano', '-p', 'TCP']);
  const listening = (stdout || '').split('\n').map((line) => line.trim().split(/\s+/))
    .some((row) => row[1] === `${LOCAL}:${record.port}` && row[2] === '0.0.0.0:0' && Number(row.at(-1)) === record.pid);
  return listening ? { pid: record.pid, port: record.port } : null;
}

/** Work that stopping this server would interrupt, or null when the server does not answer. */
async function runningJobs(port, timeout = 10000) {
  try {
    const response = await fetch(`${serverUrl(port)}/api/session-overview`, { signal: AbortSignal.timeout(timeout) });
    if (!response.ok) return null;
    return (await response.json()).running.filter((run) => run.cancellable).map(({ id, project }) => ({ id, project }));
  } catch {
    return null;
  }
}

const killTree = (pid) => run('taskkill', ['/PID', String(pid), '/T', '/F']);

async function replaceServer({ pid, port }, jobs) {
  if (jobs) {
    await Promise.allSettled(jobs.map((job) => fetch(
      `${serverUrl(port)}/api/projects/${encodeURIComponent(job.project)}/runs/${encodeURIComponent(job.id)}/cancel`,
      { method: 'POST', signal: AbortSignal.timeout(15000) })));
    // Not the tree: an IDE opened from CODAST is a child of the server and would lose unsaved work.
    process.kill(pid);
  } else {
    await killTree(pid);
  }
  for (let i = 0; i < 50; i++) {
    try {
      process.kill(pid, 0);
    } catch {
      return;
    }
    await sleep(100);
  }
  throw new Error(`이전 CODAST 서버(PID ${pid})를 종료하지 못했습니다.`);
}

function startServer(root, port, logFd) {
  return spawn(python(root), ['-X', 'utf8', '-u', 'start.py', '--port', String(port), '--stop-with-stdin'],
    { cwd: root, windowsHide: true, stdio: ['pipe', logFd, logFd] });
}

async function waitReady(port, child) {
  let failure;
  child.once('error', (error) => { failure = error; });
  for (;;) {
    if (failure) throw failure;
    if (exited(child)) throw new Error(`서버가 시작 중에 종료되었습니다(종료 코드 ${child.exitCode}).`);
    try {
      const response = await fetch(`${serverUrl(port)}/api/projects`, { signal: AbortSignal.timeout(5000) });
      await response.body?.cancel();
      if (response.ok) return;
    } catch { /* Not listening yet. */ }
    await sleep(150);
  }
}

/** Closing stdin lets start.py record interrupted runs; the tree is killed only when that takes too long. */
async function stop(child, limit = 8000) {
  if (!child.pid || exited(child)) return;
  const exit = new Promise((resolve) => child.once('exit', () => resolve(true)));
  if (child.stdin) {
    child.stdin.on('error', () => {});
    child.stdin.end();
    if (await Promise.race([exit, sleep(limit)])) return;
  }
  await killTree(child.pid);
  await Promise.race([exit, sleep(3000)]);
}

function lastLine(file) {
  try {
    const text = fs.readFileSync(file, 'utf8').slice(-4000).replace(/\u001b\[[0-9;]*m/g, '');
    return text.split(/\r?\n/).map((line) => line.trim()).filter(Boolean).at(-1) || '';
  } catch {
    return '';
  }
}

module.exports = {
  choosePort, dataFolder, environmentReady, findRoot, finished, installSource, killTree, lastLine, previousServer,
  replaceServer, runningJobs, serverUrl, startServer, startSetup, stop, waitReady,
};
