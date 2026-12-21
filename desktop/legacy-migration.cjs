// One-time move of the user data that releases up to 0.8.0 kept under "H3 Character Studio".
// It must run before anything asks Electron for the userData path: app.getPath('userData') creates the folder,
// and an existing new folder means "already moved".
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const OLD_NAME = 'H3 Character Studio';
const NEW_NAME = 'Rift Frame';
const LOG = 'user-data-move.log';
// Config files that name folders inside the user data; their paths follow the move.
const PATH_FILES = [path.join('workshop', 'recent.json'), path.join('workshop', 'local-runtime.json')];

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

// A running Chromium keeps a SingletonLock symlink "<host>-<pid>" in its user data (Linux and macOS).
// Windows holds the folder open instead, so the rename itself fails there.
function inUse(dir, {hostname = os.hostname(), isAlive = alive} = {}) {
  let target;
  try {
    target = fs.readlinkSync(path.join(dir, 'SingletonLock'));
  } catch {
    return false;
  }
  const at = target.lastIndexOf('-');
  const pid = Number(target.slice(at + 1));
  return at > 0 && target.slice(0, at) === hostname && Number.isInteger(pid) && pid > 0 && isAlive(pid);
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
  const swap = value => typeof value === 'string' && value.startsWith(from + path.sep) ? to + value.slice(from.length) : value;
  for (const rel of PATH_FILES) {
    const file = path.join(to, rel);
    try {
      const data = JSON.parse(fs.readFileSync(file, 'utf8'));
      const next = Array.isArray(data) ? data.map(swap) : data && typeof data === 'object' ? {...data, path: swap(data.path)} : data;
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
// used, the old one is left alone), 'busy' (the old app is running) or 'failed' (with `error`). Nothing is copied or
// deleted, so a failed rename leaves the old folder exactly as it was.
function moveUserData({appData, argv = process.argv, rename = fs.renameSync, attempts = 5, lock} = {}) {
  if (!appData || argv.some(arg => arg === '--user-data-dir' || arg.startsWith('--user-data-dir='))) return {status: 'none'};
  const from = path.join(appData, OLD_NAME);
  const to = path.join(appData, NEW_NAME);
  if (!isDirectory(from)) return {status: 'none', from, to};
  if (present(to)) {
    note(to, `Both "${from}" and "${to}" exist: using "${to}", "${from}" was left untouched.`);
    return {status: 'both', from, to};
  }
  if (inUse(from, lock)) return {status: 'busy', from, to};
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

module.exports = {NEW_NAME, OLD_NAME, moveUserData};
