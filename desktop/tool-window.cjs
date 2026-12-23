// The matting workshop (SG-02) and the timing editor (SG-06) each run in a sandboxed window and session of their own
// (docs/desktop.md, section 抠图工坊与节拍台接口). Studio serves the verified tool folder at h3tool://<name>/, hands it one ZIP over the tool's protocol,
// and imports the ZIP it sends back.
const { BrowserWindow, dialog, ipcMain, session, shell } = require('electron');
const { randomUUID } = require('node:crypto');
const { mkdtemp, readFile, rm, writeFile } = require('node:fs/promises');
const { tmpdir } = require('node:os');
const path = require('node:path');

// `extra` goes to the page with the ZIP; `take` imports its result and returns what the renderer should know.
const TOOLS = {
  matting: {
    window: 'matting.windowTitle', dialog: 'matte.title',
    give: (call, job, folder) => call('source.matte_export', {project: job.project, source: job.source, folder}),
    // The tool name and version come from the verified tool.json, not from the page.
    take: async (call, job, file, tool) => ({source: (await call('source.matte_import', {project: job.project, source: job.source,
      path: file, tool: {name: tool.name, version: tool.version}})).source}),
  },
  cadence: {
    window: 'cadence.windowTitle', dialog: 'cadence.windowTitle',
    give: (call, job, folder) => call('cadence.export', {project: job.project, render: job.render, size: job.size, folder}),
    take: async (call, job, file) => {await call('cadence.import', {project: job.project, render: job.render, path: file}); return {};},
    extra: job => ({rate: job.rate}),
  },
};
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

function webTool(name, {call, text, preload}) {
  const kind = TOOLS[name];
  const PROTOCOL = `h3studio.${name}/1`;
  const ORIGIN = `h3tool://${name}/`;
  const PARTITION = `persist:h3-${name}`;
  let active;
  let opening = false;
  let root;
  const tools = session.fromPartition(PARTITION);
  tools.protocol.handle('h3tool', async request => {
    try {
      const url = new URL(request.url);
      if (request.method !== 'GET' || url.host !== name || !root) return new Response(null, {status: 404});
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
      finish({status: 'imported', ...await kind.take(call, current.request, file, current.tool)});
    } catch (error) {
      current.importing = false;
      if (current.window.isDestroyed()) return;
      const issue = error.issue ?? {key: 'error.operation', detail: error.message};
      await dialog.showMessageBox(current.window, {type: 'error', title: text(kind.dialog),
        message: text(issue.key) ?? text('error.operation'), detail: issue.detail ?? ''});
    }
  }

  ipcMain.on('tool:message', (event, message) => {
    const current = active;
    if (!current || current.window.isDestroyed() || event.sender !== current.window.webContents ||
        event.senderFrame !== current.window.webContents.mainFrame || !message || message.protocol !== PROTOCOL) return;
    if (message.type === 'hello') {
      // Also after a reload of the tool page.
      current.window.webContents.send('tool:message', {protocol: PROTOCOL, type: 'load', job_id: current.job, ...kind.extra?.(current.request),
        label: current.label, zip: current.zip.buffer.slice(current.zip.byteOffset, current.zip.byteOffset + current.zip.byteLength)});
    } else if (message.job_id !== current.job || current.importing) {
      return;
    } else if (message.type === 'cancel') {
      finish({status: 'cancelled'});
    } else if (message.type === 'result') {
      void importResult(current, message);
    }
  });

  async function open(request) {
    // The checks and the export below take time; a second request in between must not open another window.
    if (active || opening) {
      active?.window.focus();
      return {status: 'busy'};
    }
    opening = true;
    try {return await start(request);} finally {opening = false;}
  }

  async function start(request) {
    // Keep to the newest workshop; offline the cached copy still opens.
    await call(`${name}.update`, {quiet: true, max_age: RECHECK_SECONDS}).catch(() => {});
    const tool = await call(`${name}.path`, {});
    const folder = await mkdtemp(path.join(tmpdir(), `h3-${name}-`));
    let window;
    try {
      const exported = await kind.give(call, request, folder);
      const zip = await readFile(exported.zip);
      root = path.resolve(tool.path);
      window = new BrowserWindow({width: 1360, height: 900, minWidth: 900, minHeight: 640, show: false,
        title: `${text(kind.window)} · ${tool.version}`, autoHideMenuBar: true,
        webPreferences: {preload, sandbox: true, contextIsolation: true, nodeIntegration: false, webSecurity: true,
          partition: PARTITION}});
      window.webContents.setWindowOpenHandler(({url}) => {
        if (url.startsWith('https://')) void shell.openExternal(url);
        return {action: 'deny'};
      });
      window.webContents.on('will-navigate', (event, url) => {if (!url.startsWith(ORIGIN)) event.preventDefault();});
      window.once('ready-to-show', () => window.show());
      const done = new Promise(resolve => {
        active = {window, folder, zip, tool, request, label: String(request.label ?? '').slice(0, 120),
          job: randomUUID(), resolve, finished: false, importing: false};
      });
      window.on('closed', () => {if (active?.window === window) finish({status: 'cancelled'});});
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

module.exports = {webTool};
