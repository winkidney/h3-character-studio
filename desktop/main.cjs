const { app, BrowserWindow, dialog, ipcMain, nativeTheme, net, protocol, shell } = require('electron');
const { spawn } = require('node:child_process');
const { createReadStream, createWriteStream, existsSync, mkdirSync, statSync } = require('node:fs');
const os = require('node:os');
const { Readable } = require('node:stream');
const path = require('node:path');
const readline = require('node:readline');
const { pathToFileURL } = require('node:url');
const { preferences, textFor } = require('./preferences.cjs');
const { PROBE_CHILD, moveUserData } = require('./legacy-migration.cjs');
const { commandLineTool } = require('./cli-install.cjs');
const { webTool } = require('./tool-window.cjs');
const postprocess = require('./postprocess-host.cjs');

// The downloads anchor slassgear.com publishes for SG-01; links to it are already out in the wild.
const offlineDownloads = 'https://slassgear.com/downloads/#h3-character-studio';
const slassgearOrigin = 'https://slassgear.com';
const nativeThemeSource = theme => theme === 'slassgear' ? 'dark' : theme;
const windowBackground = theme => theme === 'slassgear' ? '#14171d' : nativeTheme.shouldUseDarkColors ? '#09090b' : '#fafafa';

const ops = new Set([
  'state', 'project.open', 'project.new', 'project.sample', 'project.save', 'project.position',
  'image.check', 'image.import', 'image.identity', 'image.master', 'image.clearMaster', 'image.fit', 'image.ownCharacter', 'h3.enqueueNodes', 'h3.recipe', 'h3.details', 'h3.previewPrompt', 'h3.check', 'source.import',
  'pixels.enqueue', 'pixels.edge_failure', 'sprites.export', 'queue.pause', 'queue.cancel', 'queue.retry', 'queue.restart', 'queue.history', 'queue.archive', 'project.hide', 'take.delete',
  'native.open', 'native.resume', 'models.select', 'models.download', 'pack.install', 'runtime.select', 'runtime.auto',
  'bundle.inspect', 'bundle.install', 'h3.prepare', 'engine.select', 'tela.install', 'api.key', 'api.tools', 'setup.cancel', 'setup.sources', 'source.matte_export', 'source.matte_import',
  'matting.update', 'cadence.update', 'update.check',
  'cadence.set', 'cadence.override', 'cadence.frames', 'cadence.export', 'cadence.import',
  'library.refresh', 'library.open', 'library.export', 'library.cancel', 'library.save', 'library.import', 'library.update', 'library.remove',
  'motionRef.import', 'motionRef.update', 'motionRef.extract', 'motionRef.approve', 'motionRef.remove', 'motionRef.retryPreview',
  'models.groups', 'models.optionalDownload', 'models.optionalChoose',
  ...postprocess.ops,
]);

// `stream` lets <video> seek in clip previews; see videoResponse.
protocol.registerSchemesAsPrivileged([{scheme: 'studio-asset', privileges: {standard: true, secure: true, stream: true}},
  // The matting workshop and the timing editor need fetch, module workers and WASM from its own origin.
  {scheme: 'h3tool', privileges: {standard: true, secure: true, supportFetchAPI: true, stream: true}}]);
app.setName('Rift Frame');
let win, worker, prefs, exitFlow, matting, timing, commandLine;

// net.fetch of a file: URL ignores Range, and a video element cannot seek without it.
function videoResponse(file, request) {
  const size = statSync(file).size;
  const headers = {'Content-Type': 'video/webm', 'Accept-Ranges': 'bytes'};
  const match = /^bytes=(\d*)-(\d*)$/.exec(request.headers.get('range') ?? '');
  if (!match || (match[1] === '' && match[2] === ''))
    return new Response(Readable.toWeb(createReadStream(file)), {status: 200, headers: {...headers, 'Content-Length': String(size)}});
  const start = match[1] === '' ? Math.max(0, size - Number(match[2])) : Number(match[1]);
  const end = match[1] === '' || match[2] === '' ? size - 1 : Math.min(Number(match[2]), size - 1);
  if (start > end || start >= size) return new Response(null, {status: 416, headers: {'Content-Range': `bytes */${size}`}});
  return new Response(Readable.toWeb(createReadStream(file, {start, end})), {status: 206,
    headers: {...headers, 'Content-Range': `bytes ${start}-${end}/${size}`, 'Content-Length': String(end - start + 1)}});
}
// Only paths this session's exports returned can be shown in the file manager.
const revealable = new Set();
let readyToQuit = false;
// Requests wait here until the worker has said it is ready, also across a retry after a failed start.
let workerReady;
const started = new Promise(resolve => {workerReady = resolve;});
let pendingEdits = null;
let invalidRaw = false;
let next = 0;
const pending = new Map();
const maxRequest = 4 * 1024**2;
const tooLarge = Symbol('oversized workspace');
const wireRequest = (id, method, params) => JSON.stringify({id, method, params}) + '\n';

class StudioError extends Error {
  constructor(key, detail, values) {
    super(detail ?? key);
    this.issue = {key, detail, values};
  }
}

const windows = process.platform === 'win32';
const repo = path.resolve(__dirname, '..');
const bundle = path.join(process.resourcesPath, 'studio');
const executable = app.isPackaged ? path.join(bundle, 'python', windows ? 'python.exe' : 'bin/python3') :
  process.env.RIFT_FRAME_PYTHON || path.join(repo, '.venv', windows ? 'Scripts/python.exe' : 'bin/python');

function launchWorker() {
  const home = path.join(app.getPath('userData'), 'workshop');
  try {
    mkdirSync(home, {recursive: true});
  } catch (error) {
    void startupFailed({key: 'startup.homeUnusable', values: {path: home, reason: error.message}});
    return;
  }
  const args = ['-s', '-B', '-u', '-m', 'rift_frame.studio.worker', '--owned-process-tree', '--home', home,
    '--sample', app.isPackaged ? path.join(bundle, 'sample') : path.join(repo, 'examples', 'desktop'),
    '--presets', app.isPackaged ? path.join(bundle, 'presets') : path.join(repo, 'examples', 'presets')];
  // Tests (also of the installed binary) supply their own workshop copy and keep the update check local.
  // Either way the workshop is only used after its SHA-256 matches its manifest.
  for (const name of ['matting', 'cadence']) {
    const tool = process.env[`RIFT_FRAME_${name.toUpperCase()}_TOOL`] || (app.isPackaged ? path.join(bundle, name) : '');
    if (tool && existsSync(path.join(tool, 'studio-manifest.json'))) args.push(`--${name}-tool`, tool);
    const url = process.env[`RIFT_FRAME_${name.toUpperCase()}_URL`];
    if (url) args.push(`--${name}-url`, url);
  }
  if (process.env.RIFT_FRAME_UPDATE_URL) args.push('--update-url', process.env.RIFT_FRAME_UPDATE_URL);
  if (process.env.RIFT_FRAME_NO_ONLINE_LIBRARY === '1') args.push('--no-online-library');
  if (app.isPackaged) args.push('--runtime-pin', path.join(bundle, 'runtime-pin.txt'));
  else {
    args.push('--dev-root', repo);
    // A request field the command line does not know fails here, and so in the desktop tests.
    args.push('--strict-params');
    if (process.env.RIFT_FRAME_DEV_RUNTIME) args.push('--dev-runtime', process.env.RIFT_FRAME_DEV_RUNTIME);
  }
  const env = {...process.env, PYTHONPATH: app.isPackaged ? path.join(bundle, 'source') : path.join(repo, 'src'),
    PYTHONUTF8: '1', PYTHONNOUSERSITE: '1', PYTHONIOENCODING: 'utf-8'};
  for (const key of ['PYTHONHOME', 'PYTHONSTARTUP', 'VIRTUAL_ENV', 'CONDA_PREFIX']) delete env[key];
  const child = worker = spawn(executable, args, {cwd: home, env, stdio: ['pipe', 'pipe', 'pipe'], windowsHide: true, detached: !windows});
  const log = createWriteStream(path.join(home, 'worker.log'), {flags: 'a'});
  child.stderr.pipe(log);
  log.on('error', () => {});
  let ready = false, failure, recent = '';
  child.stderr.on('data', data => {if (!ready) recent = (recent + data).slice(-1200);});
  child.stdin.on('error', offline);
  child.on('error', error => {
    // Without a process there is no 'close' to report it.
    if (!child.pid) void startupFailed({key: 'startup.failed', detail: error.message});
    offline();
  });
  child.on('close', code => {
    if (!ready && child.pid) void startupFailed(failure ?? {key: 'startup.failed', detail: recent.trim() || `exit ${code}`});
  });
  child.on('exit', () => {
    // On Linux a fault can kill the worker before its own cleanup. Group
    // membership is established at spawn, not reconstructed from a PID file.
    if (process.platform !== 'win32') forceTree();
    offline();
  });
  readline.createInterface({input: child.stdout}).on('line', line => {
    try {
      const msg = JSON.parse(line);
      if (msg.event === 'ready') {
        ready = true;
        workerReady();
        return;
      }
      if (msg.event === 'startup_failed') {
        failure = msg;
        return;
      }
      const waiter = pending.get(msg.id);
      if (!waiter) return;
      pending.delete(msg.id);
      clearTimeout(waiter.timer);
      if ('error' in msg) waiter.reject(new StudioError(msg.notice?.key ?? 'error.operation', msg.error, msg.notice?.values));
      else waiter.resolve(msg.result);
    } catch (error) {
      log.write(`Invalid worker response: ${error.name}\n`);
    }
  });
}

// The worker did not start: say why, and let the user try again once the cause is gone.
async function startupFailed({key, detail, values = {}}) {
  if (exitFlow || readyToQuit) return;
  const time = values.started ? new Date(values.started * 1000).toLocaleTimeString(prefs.get().locale, {hour: '2-digit', minute: '2-digit'}) : '';
  const message = (prefs.text(key) ?? prefs.text('startup.failed'))
    .replace(/\{(\w+)\}/g, (_all, name) => name === 'started' ? time : String(values[name] ?? ''));
  const options = {type: 'error', title: 'Rift Frame', message, detail: key === 'startup.failed' ?
    [detail, prefs.text('startup.log').replace('{path}', path.join(app.getPath('userData'), 'workshop', 'worker.log'))].filter(Boolean).join('\n\n') : '',
    buttons: [prefs.text('startup.retry'), prefs.text('startup.quit')], defaultId: 0, cancelId: 1, noLink: true};
  const {response} = await (win && !win.isDestroyed() ? dialog.showMessageBox(win, options) : dialog.showMessageBox(options));
  if (exitFlow || readyToQuit) return;
  if (response === 0) launchWorker();
  else app.quit();
}

function offline() {
  for (const waiter of pending.values()) {
    clearTimeout(waiter.timer);
    waiter.reject(new StudioError('error.offline'));
  }
  pending.clear();
}

function alive() {
  return worker?.pid && worker.exitCode === null && worker.signalCode === null;
}

async function call(method, params, controlTimeout = 0) {
  // Closing must not wait for a worker that never became ready.
  if (!controlTimeout) await started;
  const id = ++next;
  if (!alive() || !worker.stdin.writable) return Promise.reject(new StudioError('error.offline'));
  if (exitFlow && !controlTimeout) {
    return Promise.reject(new StudioError('exit.wait'));
  }
  const request = wireRequest(id, method, params);
  if (Buffer.byteLength(request) > maxRequest) return Promise.reject(new StudioError('error.requestTooLarge'));
  const timeout = controlTimeout || (/^(models\.|pack\.|bundle\.install$|h3\.prepare$)/.test(method) ? 12 * 60 * 60 * 1000 :
    ['sprites.export','library.open','library.export','library.save','library.import'].includes(method) ? 60 * 60 * 1000 :
    /^(source\.matte_|cadence\.(export|import)$)/.test(method) ? 10 * 60 * 1000 : 1000 * 150);
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      pending.delete(id);
      reject(new StudioError('error.timeout'));
    }, timeout);
    pending.set(id, {resolve, reject, timer});
    worker.stdin.write(request);
  });
}

function forceTree() {
  if (!worker?.pid) return;
  try {
    if (process.platform === 'win32') {
      if (alive()) worker.kill();
    } else {
      process.kill(-worker.pid, 'SIGKILL');
    }
  } catch (error) {
    if (error.code !== 'ESRCH') console.error('Studio process group cleanup failed:', error.code);
  }
}

function waitForWorker(milliseconds) {
  if (!alive()) return Promise.resolve(true);
  return new Promise(resolve => {
    const exited = () => {clearTimeout(timer); resolve(true);};
    const timer = setTimeout(() => {worker.off('exit', exited); resolve(!alive());}, milliseconds);
    worker.once('exit', exited);
  });
}

async function stopWorker(unresponsive, confirmed) {
  matting?.close();
  timing?.close();
  if (win && !win.isDestroyed()) win.webContents.send('studio:closing');
  if (alive()) {
    if (unresponsive) {
      forceTree();
      await waitForWorker(4_000);
    } else {
      const exited = waitForWorker(10_000);
      if (worker.stdin.writable) worker.stdin.end(JSON.stringify({method:'shutdown.commit',confirmed})+'\n');
      if (!await exited) {
        forceTree();
        await waitForWorker(4_000);
      }
    }
  }
  readyToQuit = true;
  app.quit();
}

function requestExit() {
  if (exitFlow) return;
  exitFlow = (async () => {
    if (invalidRaw && win && !win.isDestroyed() && !win.webContents.isCrashed()) {
      const {response} = await dialog.showMessageBox(win, {
        type:'warning', title:'Rift Frame', message:prefs.text('prompt.exitInvalid'),
        buttons:[prefs.text('prompt.keepEditing'), prefs.text('edit.discard')], defaultId:0, cancelId:0, noLink:true,
      });
      if (response !== 1) return;
    }
    if (pendingEdits && win && !win.isDestroyed() && !win.webContents.isCrashed()) {
      const choice = await confirmEdits();
      if (choice === 'cancel') return;
      if (choice === 'save') {
        if (pendingEdits === tooLarge) {
          await dialog.showMessageBox(win, {type:'error', message:prefs.text('error.requestTooLarge')});
          return;
        }
        try {
          await call('project.save', pendingEdits, 10_000);
          pendingEdits = null;
          win.webContents.send('studio:saved-on-close');
        } catch {
          await dialog.showMessageBox(win, {type:'error', message:prefs.text('error.saveBeforeClose')});
          return;
        }
      }
    }
    const activity = await call('shutdown.prepare', {}, 1900).catch(() => ({busy: Boolean(alive()), unresponsive:true}));
    let confirmed = false;
    if (activity.busy && win && !win.isDestroyed()) {
      const lease = setInterval(() => {void call('shutdown.renew', {}, 1500).catch(() => {});}, 2000);
      let response;
      try {
        ({response} = await dialog.showMessageBox(win, {
          type: 'warning', title: 'Rift Frame', message: prefs.text('exit.title'),
          detail: prefs.text('exit.detail'), buttons: [prefs.text('exit.keep'), prefs.text('exit.stop')],
          defaultId: 0, cancelId: 0, noLink: true,
        }));
      } finally {
        clearInterval(lease);
      }
      if (response !== 1) {
        await call('shutdown.abort', {}, 1800).catch(() => {});
        return;
      }
      confirmed = true;
    }
    await stopWorker(activity.unresponsive,confirmed);
  })().catch(async error => {
    console.error('Studio exit failed:', error.name);
    await call('shutdown.abort', {}, 1800).catch(() => {});
  }).finally(() => {exitFlow = undefined;});
}

async function confirmEdits() {
  const {response} = await dialog.showMessageBox(win, {
    type:'question', title:'Rift Frame', message:prefs.text('edit.unsavedQuestion'),
    buttons:[prefs.text('edit.save'), prefs.text('edit.discard'), prefs.text('edit.cancel')],
    defaultId:0, cancelId:2, noLink:true,
  });
  return ['save','discard','cancel'][response] ?? 'cancel';
}

function checkSender(event) {
  if (!win || event.sender !== win.webContents || event.senderFrame !== win.webContents.mainFrame) {
    throw new Error('Invalid Studio window');
  }
}

function startApp() {
  prefs = preferences(path.join(app.getPath('userData'), 'studio-preferences.json'),
    app.getPreferredSystemLanguages()[0] ?? app.getLocale());
  nativeTheme.themeSource = nativeThemeSource(prefs.get().theme);
  launchWorker();
  protocol.handle('studio-asset', async request => {
    try {
      const url = new URL(request.url);
      if (request.method !== 'GET' || url.pathname !== '/preview' || !['project','preset','sample','library','intake', ...postprocess.hosts].includes(url.host)) return new Response(null, {status: 403});
      const id = url.searchParams.get('id');
      const file = await postprocess.asset(url, call) ?? (
        url.host === 'project' ? await call('asset.path', {project:id, path:url.searchParams.get('path')}) :
        url.host === 'sample' ? await call('sample.asset', {id}) :
        url.host === 'intake' ? await call('intake.asset', {id, kind:url.searchParams.get('kind')}) :
        url.host === 'library' ? await call('library.preview', url.searchParams.get('mine') === '1' ? {id, mine:true} :
          {id, revision:Number(url.searchParams.get('revision'))}) :
        await call('preset.asset', {id, role:url.searchParams.get('role')}));
      if (file.endsWith('.webm')) return videoResponse(file, request);
      return await net.fetch(pathToFileURL(file).href);
    } catch {
      return new Response(null, {status: 404});
    }
  });
  ipcMain.handle('studio:read', async (event, method, args) => {
    checkSender(event);
    if (!ops.has(method) || !args || typeof args !== 'object') throw new Error('Invalid Studio request');
    try {
      if (method === 'runtime.select') {
        if (app.isPackaged) throw new StudioError('error.runtimeRequired');
        if (exitFlow) throw new StudioError('exit.wait');
        let options;
        if (args.kind === 'folder') options = {title: prefs.text('settings.chooseRuntimeFolder'), properties: ['openDirectory']};
        else if (args.kind === 'json') options = {properties: ['openFile'], filters: [{name: prefs.text('picker.devRuntime'), extensions: ['json']}]};
        else throw new StudioError('h3Setup.invalidRuntime');
        const picked = await dialog.showOpenDialog(win, options);
        if (picked.canceled || !picked.filePaths[0]) return {ok: true, result: null};
        args = {path: picked.filePaths[0]};
      }
      if (postprocess.picks.has(method)) {
        if (exitFlow) throw new StudioError('exit.wait');
        args = await postprocess.prepare(method, args, {dialog, win, text: key => prefs.text(key)});
        if (!args) return {ok: true, result: null};
      }
      const result = await call(method, args);
      if (method === 'sprites.export' && result) {
        for (const item of [result.folder, result.zip]) if (typeof item === 'string') revealable.add(item);
      }
      if ((method === 'source.matte_export' || method === 'cadence.export') && typeof result?.zip === 'string') revealable.add(result.zip);
      if (method === 'library.export' && typeof result === 'string') revealable.add(result);
      if (method === 'native.open') {
        const url = new URL(result);
        const permitted = url.protocol === 'http:' && url.hostname === '127.0.0.1' && !!url.port;
        if (!permitted || url.username || url.password) throw new Error('Unexpected external URL');
        if (!exitFlow) await shell.openExternal(url.href);
        return {ok: true, result: !exitFlow};
      }
      return {ok: true, result};
    } catch (error) {
      return {ok: false, issue: error.issue ?? {key: 'error.operation', detail: error.message}};
    }
  });
  const toolHost = {call, text: key => prefs.text(key), preload: path.join(__dirname, 'tool-preload.cjs')};
  matting = webTool('matting', toolHost);
  timing = webTool('cadence', toolHost);
  ipcMain.handle('studio:matting', async (event, args) => {
    checkSender(event);
    if (exitFlow) return {ok: false, issue: {key: 'exit.wait'}};
    if (!args || typeof args.project !== 'string' || typeof args.source !== 'string') throw new Error('Invalid matting request');
    try {
      return {ok: true, result: await matting.open({project: args.project, source: args.source, label: args.label})};
    } catch (error) {
      return {ok: false, issue: error.issue ?? {key: 'error.operation', detail: error.message}};
    }
  });
  ipcMain.handle('studio:cadence', async (event, args) => {
    checkSender(event);
    if (exitFlow) return {ok: false, issue: {key: 'exit.wait'}};
    if (!args || typeof args.project !== 'string' || typeof args.render !== 'string' || !Number.isInteger(args.size)) {
      throw new Error('Invalid timing editor request');
    }
    try {
      return {ok: true, result: await timing.open({project: args.project, render: args.render, size: args.size,
        rate: args.rate, label: args.label})};
    } catch (error) {
      return {ok: false, issue: error.issue ?? {key: 'error.operation', detail: error.message}};
    }
  });
  commandLine = commandLineTool({userData: app.getPath('userData'), version: app.getVersion(), bundle,
    dev: app.isPackaged ? undefined : {python: executable, source: path.join(repo, 'src')},
    pathScript: path.join(app.isPackaged ? process.resourcesPath : __dirname, 'cli-path.ps1')});
  // Not before the worker holds the data folder: until then a command may still be running on the files this replaces.
  void started.then(() => commandLine.refresh()).catch(error => console.error('Command-line tool:', error.message));
  ipcMain.handle('studio:cli', async (event, action) => {
    checkSender(event);
    if (!['status', 'install', 'remove'].includes(action)) throw new Error('Invalid command-line tool request');
    if (exitFlow) return {ok: false, issue: {key: 'exit.wait'}};
    try {
      return {ok: true, result: await commandLine[action]()};
    } catch (error) {
      return {ok: false, issue: error.issue ?? {key: 'cliTool.failed', values: {reason: error.message}}};
    }
  });
  ipcMain.handle('studio:reveal', (event, target) => {
    checkSender(event);
    if (typeof target !== 'string' || !revealable.has(target)) return false;
    shell.showItemInFolder(target);
    return true;
  });
  ipcMain.handle('studio:offline-downloads', async event => {
    checkSender(event);
    if (exitFlow) return false;
    await shell.openExternal(offlineDownloads);
    return true;
  });
  ipcMain.handle('studio:open-slassgear', async (event, pathSuffix = '') => {
    checkSender(event);
    if (exitFlow) return false;
    const raw = typeof pathSuffix === 'string' ? pathSuffix : '';
    const target = new URL(raw.startsWith('/') || raw.startsWith('#') || raw === '' ? raw : '/' + raw, slassgearOrigin);
    if (target.origin !== slassgearOrigin) throw new Error('Unexpected SlassGear URL');
    await shell.openExternal(target.href);
    return true;
  });
  ipcMain.handle('studio:licenses', event => {
    checkSender(event);
    // The folder, not the file: LICENSE has no extension, and THIRD_PARTY.md and the upstream texts sit beside it.
    shell.showItemInFolder(app.isPackaged ? path.join(bundle, 'licenses', 'LICENSE') : path.join(repo, 'LICENSE'));
    return true;
  });
  ipcMain.handle('studio:confirm-edits', async event => {
    checkSender(event);
    return exitFlow ? 'cancel' : confirmEdits();
  });
  ipcMain.on('studio:pending-edits', (event, draft) => {
    if (!win || event.senderFrame !== win.webContents.mainFrame || event.sender !== win.webContents) return;
    if (draft === null) pendingEdits = null;
    else if (draft && typeof draft === 'object' && typeof draft.project === 'string') {
      pendingEdits = Buffer.byteLength(wireRequest(Number.MAX_SAFE_INTEGER, 'project.save', draft)) > maxRequest ? tooLarge : draft;
    }
  });
  ipcMain.on('studio:invalid-raw', (event, value) => {
    if (!win || event.senderFrame !== win.webContents.mainFrame || event.sender !== win.webContents) return;
    if (typeof value === 'boolean') invalidRaw = value;
  });
  ipcMain.handle('studio:preferences', (event, change) => {
    checkSender(event);
    if (!change) return prefs.get();
    const current = prefs.set(change);
    nativeTheme.themeSource = nativeThemeSource(current.theme);
    win.setBackgroundColor(windowBackground(current.theme));
    return current;
  });
  ipcMain.handle('studio:choose', async (event, kind) => {
    checkSender(event);
    if (exitFlow) return [];
    const options = {
      folder: {properties: ['openDirectory', 'createDirectory']},
      png: {properties: ['openFile'], filters: [{name: prefs.text('picker.png'), extensions: ['png']}]},
      frames: {properties: ['openFile', 'multiSelections'], filters: [{name: prefs.text('picker.frames'), extensions: ['png']}]},
      graph: {properties: ['openFile'], filters: [{name: prefs.text('picker.graph'), extensions: ['json']}]},
      runtime: {properties: ['openFile'], filters: [{name: prefs.text('picker.runtime'), extensions: ['json']}]},
      bundle: {properties: ['openFile'], filters: [{name: prefs.text('picker.bundle'), extensions: ['json']}]},
      beatcel: {properties: ['openFile'], filters: [{name: 'Beat Cel', extensions: ['beatcel', 'zip']}]},
      matte: {properties: ['openFile'], filters: [{name: prefs.text('picker.matte'), extensions: ['zip']}]},
      share: {properties: ['openFile'], filters: [{name: prefs.text('picker.share'), extensions: ['zip']}]},
      video: {properties: ['openFile'], filters: [{name: prefs.text('picker.video'), extensions: ['mp4', 'mov', 'webm', 'mkv', 'm4v']}]},
      weights: {properties: ['openFile'], filters: [{name: prefs.text('picker.weights'), extensions: ['safetensors']}]},
    }[kind];
    if (!options || !Object.hasOwn(options, 'properties')) throw new Error('Unknown picker');
    const picked = await dialog.showOpenDialog(win, options);
    return picked.canceled ? [] : picked.filePaths;
  });
  win = new BrowserWindow({width: 1470, height: 960, minWidth: 1040, minHeight: 720,
    backgroundColor: windowBackground(prefs.get().theme), show: false,
    icon: path.join(__dirname, 'branding', 'icons', '256x256.png'), title: 'Rift Frame', autoHideMenuBar: true,
    webPreferences: {preload: path.join(__dirname, 'preload.cjs'), sandbox: true, contextIsolation: true,
      nodeIntegration: false, webSecurity: true}});
  win.webContents.setWindowOpenHandler(() => ({action: 'deny'}));
  win.webContents.on('will-navigate', event => event.preventDefault());
  win.on('close', event => {
    if (readyToQuit) return;
    event.preventDefault();
    requestExit();
  });
  win.on('closed', () => {win = undefined;});
  win.once('ready-to-show', () => win?.show());
  win.loadFile(path.join(__dirname, 'dist', 'index.html'));
}

// Before requestSingleInstanceLock: asking for the userData path creates the new folder.
// Without RunAsNode the move's ComfyUI probe would start the whole app again; that copy leaves at once.
const probeChild = process.env[PROBE_CHILD] === '1';
const userDataMove = probeChild ? {status: 'none'} : moveUserData({appData: app.getPath('appData')});
if (probeChild) app.exit(0);
else if (['busy', 'comfy', 'failed'].includes(userDataMove.status)) {
  // Leave both folders as they are so the next start tries again; Chromium gets a scratch folder meanwhile.
  app.setPath('userData', path.join(os.tmpdir(), `rift-frame-move-pending-${os.userInfo().username}`));
  app.whenReady().then(() => {
    const text = textFor(app.getPreferredSystemLanguages()[0] ?? app.getLocale());
    const reason = userDataMove.status !== 'failed' ? '' : `\n\n${userDataMove.error?.code ?? ''} ${userDataMove.error?.message ?? ''}`;
    return dialog.showMessageBox({type: 'error', title: 'Rift Frame',
      message: text(`userDataMove.${userDataMove.status}`).replace('{url}', userDataMove.url ?? ''),
      detail: text('userDataMove.detail').replace('{from}', userDataMove.from).replace('{to}', userDataMove.to) + reason});
  }).catch(error => console.error(error)).finally(() => app.exit(1));
} else if (!app.requestSingleInstanceLock()) app.quit();
else {
  app.whenReady().then(startApp).catch(error => {console.error(error); app.quit();});
  app.on('window-all-closed', () => app.quit());
  app.on('before-quit', event => {
    if (readyToQuit || !worker) return;
    event.preventDefault();
    requestExit();
  });
  app.on('second-instance', () => {if (win) {win.restore(); win.focus();}});
}
