const { app, BrowserWindow, dialog, ipcMain, net, protocol, shell } = require('electron');
const { spawn } = require('node:child_process');
const { createWriteStream, existsSync, mkdirSync } = require('node:fs');
const path = require('node:path');
const readline = require('node:readline');
const { pathToFileURL } = require('node:url');

const ops = new Set([
  'state', 'project.open', 'project.new', 'project.sample', 'project.template', 'project.edit', 'project.saveTemplate',
  'project.position', 'project.branch', 'image.import', 'image.select', 'image.master', 'image.generate', 'h3.enqueue', 'source.import',
  'pixels.enqueue', 'sprites.export', 'queue.pause', 'queue.cancel', 'queue.retry', 'native.open', 'native.resume', 'codex.status',
  'codex.login', 'models.register', 'models.download', 'pack.install',
]);

protocol.registerSchemesAsPrivileged([{scheme: 'studio-asset', privileges: {standard: true, secure: true}}]);
app.setName('H3 Character Studio');
let win, worker, quitting = false, readyToQuit = false;
let next = 0;
const pending = new Map();

function launchWorker() {
  const repo = path.resolve(__dirname, '..');
  const bundle = path.join(process.resourcesPath, 'studio');
  const windows = process.platform === 'win32';
  const executable = app.isPackaged ? path.join(bundle, 'python', windows ? 'python.exe' : 'bin/python3') :
    process.env.H3_STUDIO_PYTHON || path.join(repo, '.venv', windows ? 'Scripts/python.exe' : 'bin/python');
  const home = path.join(app.getPath('userData'), 'workshop');
  mkdirSync(home, {recursive: true});
  const args = ['-s', '-B', '-u', '-m', 'h3_character_studio.studio.worker', '--home', home,
    '--sample', app.isPackaged ? path.join(bundle, 'sample') : path.join(repo, 'examples', 'desktop')];
  const codex = path.join(bundle, 'codex', windows ? 'codex.exe' : 'codex');
  if (app.isPackaged && existsSync(codex)) args.push('--codex', codex);
  if (app.isPackaged) args.push('--runtime-pin', path.join(bundle, 'runtime-pin.txt'));
  if (!app.isPackaged && process.env.H3_STUDIO_DEV_RUNTIME) args.push('--dev-runtime', process.env.H3_STUDIO_DEV_RUNTIME);
  const env = {...process.env, PYTHONPATH: app.isPackaged ? path.join(bundle, 'source') : path.join(repo, 'src'),
    PYTHONUTF8: '1', PYTHONNOUSERSITE: '1', PYTHONIOENCODING: 'utf-8'};
  for (const key of ['PYTHONHOME', 'PYTHONSTARTUP', 'VIRTUAL_ENV', 'CONDA_PREFIX']) delete env[key];
  worker = spawn(executable, args, {cwd: home, env, stdio: ['pipe', 'pipe', 'pipe'], windowsHide: true});
  const log = createWriteStream(path.join(home, 'worker.log'), {flags: 'a'});
  worker.stderr.pipe(log);
  log.on('error', () => {});
  worker.stdin.on('error', offline);
  worker.on('error', offline);
  worker.on('exit', offline);
  readline.createInterface({input: worker.stdout}).on('line', line => {
    try {
      const msg = JSON.parse(line);
      const waiter = pending.get(msg.id);
      if (!waiter) return;
      pending.delete(msg.id);
      clearTimeout(waiter.timer);
      if ('error' in msg) waiter.reject(new Error(msg.error));
      else waiter.resolve(msg.result);
    } catch (error) {
      log.write(`Invalid worker response: ${error.name}\n`);
    }
  });
}

function offline() {
  for (const waiter of pending.values()) {
    clearTimeout(waiter.timer);
    waiter.reject(new Error('Studio worker stopped. Reopen Studio and check the local worker log.'));
  }
  pending.clear();
}

function call(method, params) {
  const id = ++next;
  if (!worker || worker.exitCode !== null || !worker.stdin.writable || quitting) {
    return Promise.reject(new Error('Studio worker is not available'));
  }
  const timeout = /^(models\.|pack\.)/.test(method) ? 12 * 60 * 60 * 1000 : 1000 * 150;
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      pending.delete(id);
      reject(new Error('Studio request timed out. Check the task or setup status before retrying.'));
    }, timeout);
    pending.set(id, {resolve, reject, timer});
    worker.stdin.write(JSON.stringify({id, method, params}) + '\n');
  });
}

function checkSender(event) {
  if (!win || event.sender !== win.webContents || event.senderFrame !== win.webContents.mainFrame) {
    throw new Error('Invalid Studio window');
  }
}

app.whenReady().then(() => {
  launchWorker();
  protocol.handle('studio-asset', async request => {
    try {
      const url = new URL(request.url);
      if (url.host !== 'project' || request.method !== 'GET') return new Response(null, {status: 403});
      const file = await call('asset.path', {project: url.searchParams.get('id'), path: url.searchParams.get('path')});
      return await net.fetch(pathToFileURL(file).href);
    } catch {
      return new Response(null, {status: 404});
    }
  });
  ipcMain.handle('studio:read', async (event, method, args) => {
    checkSender(event);
    if (!ops.has(method) || !args || typeof args !== 'object') throw new Error('Invalid Studio request');
    const result = await call(method, args);
    if (method === 'native.open' || method === 'codex.login') {
      const url = new URL(result);
      const permitted = method === 'native.open' ? url.protocol === 'http:' && url.hostname === '127.0.0.1' && !!url.port :
        url.protocol === 'https:' && ['auth.openai.com', 'chatgpt.com', 'auth0.openai.com'].includes(url.hostname);
      if (!permitted || url.username || url.password) throw new Error('Unexpected external URL');
      await shell.openExternal(url.href);
      return true;
    }
    return result;
  });
  ipcMain.handle('studio:choose', async (event, kind) => {
    checkSender(event);
    const options = {
      folder: {properties: ['openDirectory', 'createDirectory']},
      png: {properties: ['openFile'], filters: [{name: 'PNG images', extensions: ['png']}]},
      frames: {properties: ['openFile', 'multiSelections'], filters: [{name: 'PNG sequence', extensions: ['png']}]},
      graph: {properties: ['openFile'], filters: [{name: 'ComfyUI workflow', extensions: ['json']}]},
      runtime: {properties: ['openFile'], filters: [{name: 'H3 runtime manifest', extensions: ['json']}]},
    }[kind];
    if (!options || !Object.hasOwn(options, 'properties')) throw new Error('Unknown picker');
    const picked = await dialog.showOpenDialog(win, options);
    return picked.canceled ? [] : picked.filePaths;
  });
  win = new BrowserWindow({width: 1470, height: 960, minWidth: 1040, minHeight: 720,
    backgroundColor: '#151916', title: 'H3 Character Studio', autoHideMenuBar: true,
    webPreferences: {preload: path.join(__dirname, 'preload.cjs'), sandbox: true, contextIsolation: true,
      nodeIntegration: false, webSecurity: true}});
  win.webContents.setWindowOpenHandler(() => ({action: 'deny'}));
  win.webContents.on('will-navigate', event => event.preventDefault());
  win.loadFile(path.join(__dirname, 'dist', 'index.html'));
});

app.on('window-all-closed', () => app.quit());
app.on('before-quit', event => {
  if (readyToQuit || !worker || worker.exitCode !== null) return;
  event.preventDefault();
  if (quitting) return;
  quitting = true;
  worker.stdin.end('{"method":"shutdown"}\n');
  const finish = () => {
    readyToQuit = true;
    app.quit();
  };
  const timeout = setTimeout(() => {worker.kill(); finish();}, 60_000);
  worker.once('exit', () => {clearTimeout(timeout); finish();});
});

if (!app.requestSingleInstanceLock()) app.quit();
else app.on('second-instance', () => {if (win) {win.restore(); win.focus();}});
