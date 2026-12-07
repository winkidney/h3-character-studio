// The matting workshop runs in its own sandboxed window and session (ADR 0007).
// Studio serves the verified tool folder at h3tool://matting/, hands it one PNG sequence
// ZIP over the h3studio.matting/1 protocol, and imports the ZIP it sends back.
const { BrowserWindow, dialog, ipcMain, session, shell } = require('electron');
const { randomUUID } = require('node:crypto');
const { mkdtemp, readFile, rm, writeFile } = require('node:fs/promises');
const { tmpdir } = require('node:os');
const path = require('node:path');

const PROTOCOL = 'h3studio.matting/1';
const PARTITION = 'persist:h3-matting';
const ORIGIN = 'h3tool://matting/';
const MAX_RESULT = 512 * 1024 * 1024;
const RECHECK_SECONDS = 6 * 60 * 60;
const TYPES = {
  '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.mjs': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8', '.wasm': 'application/wasm', '.json': 'application/json', '.png': 'image/png',
  '.svg': 'image/svg+xml', '.webp': 'image/webp', '.ico': 'image/x-icon', '.woff2': 'font/woff2', '.txt': 'text/plain; charset=utf-8',
};

function asBuffer(value) {
  if (value instanceof ArrayBuffer) return Buffer.from(value);
  if (ArrayBuffer.isView(value)) return Buffer.from(value.buffer, value.byteOffset, value.byteLength);
  return null;
}

function mattingTool({call, text, preload}) {
  let active;
  let root;
  const tools = session.fromPartition(PARTITION);
  tools.protocol.handle('h3tool', async request => {
    try {
      const url = new URL(request.url);
      if (request.method !== 'GET' || url.host !== 'matting' || !root) return new Response(null, {status: 404});
      const file = path.resolve(root, decodeURIComponent(url.pathname).replace(/^\/+/, '') || 'index.html');
      if (!file.startsWith(root + path.sep)) return new Response(null, {status: 403});
      const type = TYPES[path.extname(file).toLowerCase()];
      if (!type) return new Response(null, {status: 404});
      return new Response(await readFile(file), {headers: {'content-type': type, 'cache-control': 'no-cache'}});
    } catch {
      return new Response(null, {status: 404});
    }
  });
  tools.setPermissionRequestHandler((_contents, _permission, allow) => allow(false));

  function finish(result) {
    const current = active;
    if (!current || current.finished) return;
    current.finished = true;
    active = undefined;
    if (!current.window.isDestroyed()) current.window.destroy();
    void rm(current.folder, {recursive: true, force: true});
    current.resolve(result);
  }

  async function importResult(current, message) {
    const zip = asBuffer(message.zip);
    if (!zip || !zip.length || zip.length > MAX_RESULT) return;
    current.importing = true;
    try {
      const file = path.join(current.folder, 'result.zip');
      await writeFile(file, zip);
      // The tool name and version come from the verified tool.json, not from the page.
      const reply = await call('source.matte_import', {project: current.project, source: current.source, path: file,
        tool: {name: current.tool.name, version: current.tool.version}});
      finish({status: 'imported', source: reply.source});
    } catch (error) {
      current.importing = false;
      if (current.window.isDestroyed()) return;
      const issue = error.issue ?? {key: 'error.operation', detail: error.message};
      await dialog.showMessageBox(current.window, {type: 'error', title: text('matte.title'),
        message: text(issue.key) ?? text('error.operation'), detail: issue.detail ?? ''});
    }
  }

  ipcMain.on('matting:message', (event, message) => {
    const current = active;
    if (!current || current.window.isDestroyed() || event.sender !== current.window.webContents ||
        event.senderFrame !== current.window.webContents.mainFrame || !message || message.protocol !== PROTOCOL) return;
    if (message.type === 'hello') {
      // Also after a reload of the tool page.
      current.window.webContents.send('matting:message', {protocol: PROTOCOL, type: 'load', job_id: current.job,
        label: current.label, zip: current.zip.buffer.slice(current.zip.byteOffset, current.zip.byteOffset + current.zip.byteLength)});
    } else if (message.job_id !== current.job || current.importing) {
      return;
    } else if (message.type === 'cancel') {
      finish({status: 'cancelled'});
    } else if (message.type === 'result') {
      void importResult(current, message);
    }
  });

  async function open({project, source, label}) {
    if (active) {
      active.window.focus();
      return {status: 'busy'};
    }
    // Keep to the newest workshop; offline the cached copy still opens.
    await call('matting.update', {quiet: true, max_age: RECHECK_SECONDS}).catch(() => {});
    const tool = await call('matting.path', {});
    const folder = await mkdtemp(path.join(tmpdir(), 'h3-matting-'));
    let window;
    try {
      const exported = await call('source.matte_export', {project, source, folder});
      const zip = await readFile(exported.zip);
      root = path.resolve(tool.path);
      window = new BrowserWindow({width: 1360, height: 900, minWidth: 900, minHeight: 640, show: false,
        title: `${text('matting.windowTitle')} · ${tool.version}`, autoHideMenuBar: true,
        webPreferences: {preload, sandbox: true, contextIsolation: true, nodeIntegration: false, webSecurity: true,
          partition: PARTITION}});
      window.webContents.setWindowOpenHandler(({url}) => {
        if (url.startsWith('https://')) void shell.openExternal(url);
        return {action: 'deny'};
      });
      window.webContents.on('will-navigate', (event, url) => {if (!url.startsWith(ORIGIN)) event.preventDefault();});
      window.once('ready-to-show', () => window.show());
      const done = new Promise(resolve => {
        active = {window, folder, zip, tool, project, source, label: String(label ?? '').slice(0, 120),
          job: randomUUID(), resolve, finished: false, importing: false};
      });
      window.on('closed', () => finish({status: 'cancelled'}));
      await window.loadURL(ORIGIN + 'index.html#host=h3studio');
      return await done;
    } catch (error) {
      if (active?.window === window) finish({status: 'cancelled'});
      else {
        if (window && !window.isDestroyed()) window.destroy();
        await rm(folder, {recursive: true, force: true});
      }
      throw error;
    }
  }

  return {open, close: () => active && finish({status: 'cancelled'})};
}

module.exports = {mattingTool, PROTOCOL};
