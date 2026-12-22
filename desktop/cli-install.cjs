// Puts the `rift-frame` command on the user's PATH: small launchers for the Python and code this app ships.
const { execFile } = require('node:child_process');
const { randomUUID } = require('node:crypto');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');

// Only files carrying this line are ever replaced or removed.
const MARK = 'Installed by the Rift Frame desktop app';
const NOTE = `${MARK}: Settings > Command-line tool. It rewrites this file.`;

const shQuote = text => `'${text.replaceAll("'", `'\\''`)}'`;

// Also written on Windows, with forward slashes: Git Bash, which agents use there, does not find a .cmd by its bare name.
function shLauncher({python, source}) {
  return `#!/bin/sh
# ${NOTE}
python=${shQuote(python)}
if [ ! -x "$python" ]; then
  echo "Rift Frame is no longer at $python. Open the desktop app and install the command-line tool again in Settings." >&2
  exit 2
fi
unset PYTHONHOME PYTHONSTARTUP
export PYTHONPATH=${shQuote(source)} PYTHONUTF8=1 PYTHONNOUSERSITE=1
exec "$python" -s -B -P -m rift_frame "$@"
`;
}

// Batch files are read in the console's code page. %LOCALAPPDATA% keeps a user name outside it out of the file; any other
// such path needs UTF-8, and the console gets its own code page back afterwards.
function cmdLauncher({python, source}, localAppData) {
  const literal = file => {
    const inside = localAppData && file.toLowerCase().startsWith(localAppData.toLowerCase() + '\\');
    return (inside ? '%LOCALAPPDATA%' : '') + (inside ? file.slice(localAppData.length) : file).replaceAll('%', '%%');
  };
  const [exe, code] = [literal(python), literal(source)];
  const utf8 = /[^\x20-\x7e]/.test(exe + code);
  return ['@echo off', `rem ${NOTE}`, 'setlocal DisableDelayedExpansion',
    ...(utf8 ? ['for /f "tokens=2 delims=:." %%a in (\'chcp\') do set "RIFT_FRAME_CP=%%a"', 'chcp 65001 >nul'] : []),
    `if not exist "${exe}" (`,
    '  echo Rift Frame has moved. Open the desktop app and install the command-line tool again in Settings. 1>&2',
    '  exit /b 2', ')',
    'set "PYTHONHOME="', 'set "PYTHONSTARTUP="', `set "PYTHONPATH=${code}"`, 'set "PYTHONUTF8=1"', 'set "PYTHONNOUSERSITE=1"',
    `"${exe}" -s -B -P -m rift_frame %*`,
    ...(utf8 ? ['set "RIFT_FRAME_EXIT=%ERRORLEVEL%"', 'chcp %RIFT_FRAME_CP% >nul', 'exit /b %RIFT_FRAME_EXIT%'] : ['exit /b %ERRORLEVEL%']),
    ''].join('\r\n');
}

class CliIssue extends Error {
  constructor(key, values) {
    super(key);
    this.issue = {key, values};
  }
}

/**
 * bundle: folder with `python` and `source`; dev: {python, source} instead of a bundle.
 * An AppImage is mounted somewhere else on every start, so there the command gets its own copy of the bundle.
 */
function commandLineTool({userData, version, bundle, dev, pathScript, env = process.env, platform = process.platform}) {
  const windows = platform === 'win32';
  const local = env.LOCALAPPDATA || path.join(os.homedir(), 'AppData', 'Local');
  // Tests name their own folder, and then PATH in the registry is not touched either.
  const isolated = env.RIFT_FRAME_CLI_DIR;
  const folder = isolated || (windows ? path.join(local, 'Rift Frame', 'bin') : path.join(os.homedir(), '.local', 'bin'));
  const names = windows ? ['rift-frame.cmd', 'rift-frame'] : ['rift-frame'];
  const file = path.join(folder, names[0]);
  const copies = !dev && !windows && env.APPIMAGE ? path.join(userData, 'cli') : '';

  function launchers() {
    const root = copies ? path.join(copies, version) : bundle;
    const target = dev ?? {python: path.join(root, 'python', windows ? 'python.exe' : 'bin/python3'), source: path.join(root, 'source')};
    if (!windows) return [shLauncher(target)];
    const slashes = {python: target.python.replaceAll('\\', '/'), source: target.source.replaceAll('\\', '/')};
    return [cmdLauncher(target, local), shLauncher(slashes)];
  }

  async function read(name) {
    try {
      return await fs.readFile(path.join(folder, name), 'utf8');
    } catch (error) {
      if (error.code === 'ENOENT') return null;
      throw error;
    }
  }

  // A link is somebody else's even when it leads to a launcher of ours, and a broken one still occupies the name.
  async function foreign(name) {
    const info = await fs.lstat(path.join(folder, name)).catch(error => {
      if (error.code === 'ENOENT') return null;
      throw error;
    });
    return !!info && (!info.isFile() || !(await read(name)).includes(MARK));
  }

  const registry = action => new Promise((resolve, reject) => {
    execFile('powershell.exe', ['-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', pathScript, action, folder],
      {windowsHide: true, timeout: 30_000}, (error, stdout) => error ? reject(error) : resolve(stdout.trim()));
  });

  async function onPath() {
    if (windows && !isolated) return await registry('has') === 'yes';
    const same = entry => path.resolve(entry) === path.resolve(folder);
    return (env.PATH ?? '').split(path.delimiter).some(entry => entry && same(entry));
  }

  async function status() {
    for (const name of names) if (await foreign(name)) return {state: 'foreign', file: path.join(folder, name), folder, onPath: false};
    const installed = await read(names[0]) !== null;
    return {state: installed ? 'installed' : 'missing', file, folder, onPath: installed && await onPath()};
  }

  async function copyBundle() {
    const target = path.join(copies, version);
    const temporary = path.join(copies, `.${version}-${randomUUID()}`);
    try {
      await fs.mkdir(copies, {recursive: true});
      await fs.cp(bundle, temporary, {recursive: true, verbatimSymlinks: true});
      await fs.rm(target, {recursive: true, force: true});
      await fs.rename(temporary, target);
    } finally {
      await fs.rm(temporary, {recursive: true, force: true});
    }
    // The copies of earlier releases, about 350 MB each. The app holds the data folder, so no command is running on them.
    for (const name of await fs.readdir(copies)) {
      if (name !== version) await fs.rm(path.join(copies, name), {recursive: true, force: true});
    }
  }

  async function write() {
    await fs.mkdir(folder, {recursive: true});
    const texts = launchers();
    for (const [index, name] of names.entries()) {
      const temporary = path.join(folder, `.${name}-${randomUUID()}`);
      try {
        await fs.writeFile(temporary, texts[index], {mode: 0o755, flag: 'wx'});
        await fs.rename(temporary, path.join(folder, name));
      } finally {
        await fs.rm(temporary, {force: true});
      }
    }
  }

  async function install() {
    const current = await status();
    if (current.state === 'foreign') throw new CliIssue('cliTool.foreign', {path: current.file});
    if (copies) await copyBundle();
    await write();
    if (windows && !isolated) await registry('add');
    return status();
  }

  async function remove() {
    for (const name of names) if (!await foreign(name)) await fs.rm(path.join(folder, name), {force: true});
    if (windows && !isolated) await registry('remove');
    if (copies) await fs.rm(copies, {recursive: true, force: true});
    return status();
  }

  // After an upgrade or a move the launcher still names the old place. A development checkout never takes it over.
  async function refresh() {
    if (dev || (await status()).state !== 'installed') return;
    const texts = launchers();
    const stale = (await Promise.all(names.map(read))).some((text, index) => text !== texts[index]);
    const incomplete = copies && !await fs.stat(path.join(copies, version)).catch(() => null);
    if (incomplete) await copyBundle();
    if (stale || incomplete) await write();
  }

  // One at a time: copying takes seconds, and the window may ask again meanwhile.
  let last = Promise.resolve();
  const queued = action => () => last = last.catch(() => {}).then(action);
  return {status: queued(status), install: queued(install), remove: queued(remove), refresh: queued(refresh)};
}

module.exports = {commandLineTool, cmdLauncher, shLauncher, MARK};
