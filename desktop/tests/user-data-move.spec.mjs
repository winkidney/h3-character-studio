import { test, expect } from '@playwright/test';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { mkdir, mkdtemp, readdir, readFile, rm, symlink, writeFile } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { hostname, tmpdir } from 'node:os';
import path from 'node:path';

const { inUse, moveUserData } = createRequire(import.meta.url)('../legacy-migration.cjs');
const noComfy = () => false;

async function appData(t) {
  const root = await mkdtemp(path.join(tmpdir(), 'rift-frame-move-unit-'));
  t.cleanup = () => rm(root, {recursive: true, force: true});
  return root;
}

async function oldProfile(root) {
  const old = path.join(root, 'H3 Character Studio');
  await mkdir(path.join(old, 'workshop', 'runtimes', 'pack'), {recursive: true});
  await writeFile(path.join(old, 'studio-preferences.json'), '{"locale":"zh-CN"}');
  await writeFile(path.join(old, 'workshop', 'runtimes', 'pack', 'installed.json'), '{}');
  return old;
}

const box = {};
test.afterEach(async () => { await box.cleanup?.(); box.cleanup = undefined; });

test('moves the old folder in one rename and points its own paths at the new place', async () => {
  const root = await appData(box);
  const old = await oldProfile(root);
  await writeFile(path.join(old, 'workshop', 'recent.json'),
    JSON.stringify([path.join(old, 'workshop', 'examples', 'acheng'), '/projects/mine']));
  await writeFile(path.join(old, 'workshop', 'local-runtime.json'), JSON.stringify({path: path.join(old, 'workshop', 'rt')}));
  const result = moveUserData({appData: root, argv: ['electron', '.'], probe: noComfy});
  const fresh = path.join(root, 'Rift Frame');
  expect(result).toEqual({status: 'moved', from: old, to: fresh});
  expect(await readdir(root)).toEqual(['Rift Frame']);
  expect(await readFile(path.join(fresh, 'workshop', 'runtimes', 'pack', 'installed.json'), 'utf8')).toBe('{}');
  expect(JSON.parse(await readFile(path.join(fresh, 'workshop', 'recent.json'), 'utf8')))
    .toEqual([path.join(fresh, 'workshop', 'examples', 'acheng'), '/projects/mine']);
  expect(JSON.parse(await readFile(path.join(fresh, 'workshop', 'local-runtime.json'), 'utf8')))
    .toEqual({path: path.join(fresh, 'workshop', 'rt')});
  expect(moveUserData({appData: root, argv: []}).status).toBe('none');
});

test('leaves both folders alone when the new one already exists and notes it once', async () => {
  const root = await appData(box);
  const old = await oldProfile(root);
  const fresh = path.join(root, 'Rift Frame');
  await mkdir(fresh);
  expect(moveUserData({appData: root, argv: []}).status).toBe('both');
  expect(moveUserData({appData: root, argv: []}).status).toBe('both');
  expect(await readFile(path.join(old, 'studio-preferences.json'), 'utf8')).toBe('{"locale":"zh-CN"}');
  expect(await readdir(fresh)).toEqual(['user-data-move.log']);
  expect((await readFile(path.join(fresh, 'user-data-move.log'), 'utf8')).trim().split('\n')).toHaveLength(1);
});

test('a failed rename changes nothing and creates no new folder', async () => {
  const root = await appData(box);
  const old = await oldProfile(root);
  let calls = 0;
  const rename = () => {
    calls++;
    throw Object.assign(new Error('in use'), {code: 'EBUSY'});
  };
  const result = moveUserData({appData: root, argv: [], rename, attempts: 3});
  expect(result.status).toBe('failed');
  expect(result.error.code).toBe('EBUSY');
  expect(calls).toBe(3);
  expect(await readdir(root)).toEqual(['H3 Character Studio']);
  expect(await readFile(path.join(old, 'studio-preferences.json'), 'utf8')).toBe('{"locale":"zh-CN"}');
});

test('waits for a running old app and ignores a lock left by a crash', async () => {
  const root = await appData(box);
  const old = await oldProfile(root);
  await symlink(`${hostname()}-4242`, path.join(old, 'SingletonLock'));
  const elsewhere = {platform: 'win32'};
  expect(moveUserData({appData: root, argv: [], probe: noComfy, lock: {...elsewhere, isAlive: () => true}}).status).toBe('busy');
  expect(await readdir(root)).toEqual(['H3 Character Studio']);
  expect(moveUserData({appData: root, argv: [], probe: noComfy, lock: {...elsewhere, isAlive: () => false}}).status).toBe('moved');
});

test('on Linux the lock counts only when its pid really is the old app, whatever the host is now', async () => {
  test.skip(process.platform !== 'linux', 'reads /proc');
  const root = await appData(box);
  const lock = path.join(root, 'lock-dir');
  await mkdir(lock);
  // A live process that is not Electron: a reused pid.
  const other = spawn(process.execPath, ['-e', 'setTimeout(() => {}, 30000)']);
  const started = once(other, 'spawn');
  // A live process whose executable is called "electron", as when the old app runs from a checkout.
  const fake = path.join(root, 'electron');
  await symlink(process.execPath, fake);
  const electron = spawn(fake, ['-e', 'setTimeout(() => {}, 30000)']);
  try {
    await Promise.all([started, once(electron, 'spawn')]);
    await symlink(`${hostname()}-${other.pid}`, path.join(lock, 'SingletonLock'));
    expect(inUse(lock)).toBe(false);
    await rm(path.join(lock, 'SingletonLock'));
    await symlink(`renamed-host-${electron.pid}`, path.join(lock, 'SingletonLock'));
    expect(inUse(lock)).toBe(true);
    // Never this process or one that started it, such as the Electron of a development checkout.
    expect(inUse(lock, {self: electron.pid})).toBe(false);
  } finally {
    other.kill();
    electron.kill();
  }
});

test('on Linux an Electron that started this process is not taken for the old app', async () => {
  test.skip(process.platform !== 'linux', 'reads /proc');
  const root = await appData(box);
  const lock = path.join(root, 'lock-dir');
  await mkdir(lock);
  const fake = path.join(root, 'electron');
  await symlink(process.execPath, fake);
  // "electron" starts a child and reports its pid, as a development Electron starts its helpers.
  const parent = spawn(fake, ['-e', `const c = require('node:child_process').spawn(process.execPath,
    ['-e', 'setTimeout(() => {}, 30000)']); c.on('spawn', () => process.stdout.write(String(c.pid)));
    setTimeout(() => c.kill(), 30000);`]);
  try {
    const [child] = await once(parent.stdout, 'data');
    await symlink(`${hostname()}-${parent.pid}`, path.join(lock, 'SingletonLock'));
    expect(inUse(lock, {self: Number(String(child))})).toBe(false);
    expect(inUse(lock)).toBe(true);
  } finally {
    parent.kill();
  }
});

test('a ComfyUI the old app left running blocks the move; a stale record does not', async () => {
  const root = await appData(box);
  const old = await oldProfile(root);
  const instance = 'a'.repeat(32);
  // Its own process: the probe blocks this one's event loop while it waits for the answer.
  const server = spawn(process.execPath, ['-e', `require('node:http').createServer((req, res) =>
    res.end(JSON.stringify(req.url === '/h3-studio/identity' ? {instance: '${instance}', mode: 'studio'} : {})))
    .listen(0, '127.0.0.1', function () { process.stdout.write(String(this.address().port)); });`]);
  const [port] = await once(server.stdout, 'data');
  const url = `http://127.0.0.1:${String(port).trim()}`;
  const base = path.join(old, 'workshop', 'comfy', instance);
  const record = {instance, url, base, refs: {}, layout: {python: path.join(old, 'workshop', 'runtimes', 'pack', 'python')}};
  await writeFile(path.join(old, 'workshop', 'comfy-active.json'), JSON.stringify(record));
  try {
    // The real probe, as Electron runs it.
    expect(moveUserData({appData: root, argv: []})).toEqual({status: 'comfy', from: old, to: path.join(root, 'Rift Frame'), url});
    expect(await readdir(root)).toEqual(['H3 Character Studio']);
  } finally {
    server.kill();
  }
  await once(server, 'exit');
  expect(moveUserData({appData: root, argv: []}).status).toBe('moved');
  const fresh = path.join(root, 'Rift Frame');
  expect(JSON.parse(await readFile(path.join(fresh, 'workshop', 'comfy-active.json'), 'utf8'))).toEqual({...record,
    base: path.join(fresh, 'workshop', 'comfy', instance), layout: {python: path.join(fresh, 'workshop', 'runtimes', 'pack', 'python')}});
});

test('an explicit --user-data-dir or a missing old folder means nothing to do', async () => {
  const root = await appData(box);
  await oldProfile(root);
  expect(moveUserData({appData: root, argv: ['electron', '--user-data-dir=/elsewhere']}).status).toBe('none');
  expect(moveUserData({appData: root, argv: ['electron', '--user-data-dir', '/elsewhere']}).status).toBe('none');
  expect(await readdir(root)).toEqual(['H3 Character Studio']);
  const empty = await mkdtemp(path.join(root, 'empty-'));
  expect(moveUserData({appData: empty, argv: []}).status).toBe('none');
  expect(await readdir(empty)).toEqual([]);
});

test('a launch that lost the race to another one still uses the moved folder', async () => {
  const root = await appData(box);
  const old = await oldProfile(root);
  const fresh = path.join(root, 'Rift Frame');
  const { renameSync } = await import('node:fs');
  const rename = () => {
    renameSync(old, fresh);
    throw Object.assign(new Error('gone'), {code: 'ENOENT'});
  };
  expect(moveUserData({appData: root, argv: [], rename}).status).toBe('moved');
  expect(await readdir(root)).toEqual(['Rift Frame']);
});
