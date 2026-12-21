// One-time move of the user data that releases up to 0.8.0 kept under "H3 Character Studio".
// It must run before anything asks Electron for the userData path: app.getPath('userData') creates the folder,
// and an existing new folder means "already moved".
const { spawnSync } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const OLD_NAME = 'H3 Character Studio';
const NEW_NAME = 'Rift Frame';
const LOG = 'user-data-move.log';
// Set on the probe child; main.cjs exits at once when it sees it, should the child start as the whole app.
const PROBE_CHILD = 'RIFT_FRAME_USER_DATA_PROBE';
// Config files that name folders inside the user data; their paths follow the move.
const PATH_FILES = ['recent.json', 'local-runtime.json', 'comfy-active.json'].map(name => path.join('workshop', name));
// Executable names of the old desktop app: the packaged build, or Electron when run from a checkout.
const OLD_APP = /^(h3-character-studio-desktop|H3 Character Studio(\.exe)?|electron|chrome|chromium)$/i;
// Asks the ComfyUI the old app started for its identity, the same check Studio itself uses.
const PROBE = `const [url, instance] = process.argv.slice(1);
fetch(url + '/h3-studio/identity', {signal: AbortSignal.timeout(1500)}).then(r => r.json())
  .then(d => console.log(d && d.instance === instance ? 'alive' : 'other'), () => console.log('gone'));`;

function isDirectory(target) {
  try {
    return fs.statSync(target).isDirectory();
  } catch {
    return false;
  }
}

function present(target) {
  try {
    fs.lstatSync(target);
    return true;
  } catch {
    return false;
  }
}

function alive(pid) {
  try {
    process.kill(pid, 0);
    return true;
  } catch (error) {
    return error.code === 'EPERM';
  }
}

// This process and the ones that started it, e.g. the Electron of a development checkout running this app.
function ancestry(self, procRoot) {
  const seen = new Set();
  for (let pid = self; pid > 1 && !seen.has(pid);) {
    seen.add(pid);
    try {
      // Field 4 of stat, after the parenthesised command name that may itself contain spaces.
      pid = Number(fs.readFileSync(path.join(procRoot, String(pid), 'stat'), 'utf8').split(') ').pop().split(' ')[1]);
    } catch {
      break;
    }
  }
  return seen;
}

// On Linux the pid in a lock may since belong to another program; /proc says which program it is.
// Returns undefined where /proc cannot tell.
function linuxOldApp(pid, procRoot) {
  const names = [];
  try {
    names.push(path.basename(fs.readlinkSync(path.join(procRoot, String(pid), 'exe')).replace(/ \(deleted\)$/, '')));
  } catch {}
  try {
    names.push(path.basename(fs.readFileSync(path.join(procRoot, String(pid), 'cmdline'), 'utf8').split('\0')[0]));
  } catch {}
  return names.length ? names.some(name => OLD_APP.test(name)) : undefined;
}

// A running Chromium keeps a SingletonLock symlink "<host>-<pid>" in its user data (Linux and macOS).
// Windows holds the folder open instead, so the rename itself fails there.
function inUse(dir, {platform = process.platform, hostname = os.hostname(), isAlive = alive, procRoot = '/proc',
  self = process.pid} = {}) {
  let target;
  try {
    target = fs.readlinkSync(path.join(dir, 'SingletonLock'));
  } catch {
    return false;
  }
  const at = target.lastIndexOf('-');
  const pid = Number(target.slice(at + 1));
  if (at <= 0 || !Number.isInteger(pid) || pid <= 0 || !isAlive(pid)) return false;
  if (platform === 'linux') {
    if (ancestry(self, procRoot).has(pid)) return false;
    // The process itself decides, so a renamed host still counts and a reused pid does not.
    const identified = linuxOldApp(pid, procRoot);
    if (identified !== undefined) return identified;
  }
  return target.slice(0, at) === hostname;
}

function probeComfy(url, instance) {
  const result = spawnSync(process.execPath, ['-e', PROBE, url, instance],
    {env: {...process.env, ELECTRON_RUN_AS_NODE: '1', NODE_OPTIONS: '', [PROBE_CHILD]: '1'}, encoding: 'utf8', timeout: 5000, windowsHide: true});
  return /^alive$/m.test(result.stdout ?? '');
}

// The ComfyUI the old app started may outlive it. Moving its folder underneath it would make it recreate the old
// path, and Studio would not recognise it and would load the weights a second time.
function comfyRunning(dir, probe) {
  let state;
  try {
    state = JSON.parse(fs.readFileSync(path.join(dir, 'workshop', 'comfy-active.json'), 'utf8'));
  } catch {
    return null;
  }
  const url = state?.url, instance = state?.instance;
  if (typeof url !== 'string' || !/^http:\/\/127\.0\.0\.1:[1-9][0-9]{0,4}$/.test(url)
      || typeof instance !== 'string' || !/^[0-9a-f]{32}$/.test(instance)) return null;
  return probe(url, instance) ? url : null;
}

// Each distinct event is written once, so a launch with both folders present does not grow the log every time.
function note(dir, line) {
  const file = path.join(dir, LOG);
  try {
    if (present(file) && fs.readFileSync(file, 'utf8').includes(line)) return;
    fs.appendFileSync(file, `${new Date().toISOString()} ${line}\n`);
  } catch {
    // The note is for diagnosis only.
  }
}

function retarget(to, from) {
  const swap = value => typeof value === 'string' ? value.startsWith(from + path.sep) ? to + value.slice(from.length) : value :
    Array.isArray(value) ? value.map(swap) :
    value && typeof value === 'object' ? Object.fromEntries(Object.entries(value).map(([key, item]) => [key, swap(item)])) : value;
  for (const rel of PATH_FILES) {
    const file = path.join(to, rel);
    try {
      const data = JSON.parse(fs.readFileSync(file, 'utf8'));
      const next = swap(data);
      if (JSON.stringify(next) === JSON.stringify(data)) continue;
      const temporary = `${file}.${process.pid}.tmp`;
      fs.writeFileSync(temporary, JSON.stringify(next));
      fs.renameSync(temporary, file);
    } catch {
      // Missing or unreadable: the app treats a stale path as not found.
    }
  }
}

// Windows antivirus or indexing can hold a handle for a moment; a running old app holds it for good.
function renameWithRetry(from, to, rename, attempts) {
  for (let attempt = 1; ; attempt++) {
    try {
      return rename(from, to);
    } catch (error) {
      if (attempt >= attempts || !['EPERM', 'EBUSY', 'EACCES'].includes(error.code)) throw error;
      Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 200);
    }
  }
}

// Returns {status}: 'none' (nothing to move, or --user-data-dir given), 'moved', 'both' (both exist: the new one is
// used, the old one is left alone), 'busy' (the old app is running), 'comfy' (a ComfyUI it started still runs, at
// `url`) or 'failed' (with `error`). Nothing is copied or deleted, so a refused or failed move leaves the old folder
// exactly as it was.
function moveUserData({appData, argv = process.argv, rename = fs.renameSync, attempts = 5, lock, probe = probeComfy} = {}) {
  if (!appData || argv.some(arg => arg === '--user-data-dir' || arg.startsWith('--user-data-dir='))) return {status: 'none'};
  const from = path.join(appData, OLD_NAME);
  const to = path.join(appData, NEW_NAME);
  if (!isDirectory(from)) return {status: 'none', from, to};
  if (present(to)) {
    note(to, `Both "${from}" and "${to}" exist: using "${to}", "${from}" was left untouched.`);
    return {status: 'both', from, to};
  }
  if (inUse(from, lock)) return {status: 'busy', from, to};
  const url = comfyRunning(from, probe);
  if (url) return {status: 'comfy', from, to, url};
  try {
    renameWithRetry(from, to, rename, attempts);
  } catch (error) {
    // A second launch may have moved it a moment earlier.
    if (!present(from) && isDirectory(to)) return {status: 'moved', from, to};
    return {status: 'failed', from, to, error};
  }
  retarget(to, from);
  note(to, `Moved "${from}" to "${to}".`);
  return {status: 'moved', from, to};
}

module.exports = {NEW_NAME, OLD_NAME, PROBE_CHILD, inUse, moveUserData};
