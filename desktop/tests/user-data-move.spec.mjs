import { test, expect } from '@playwright/test';
import { mkdir, mkdtemp, readdir, readFile, rm, symlink, writeFile } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { hostname, tmpdir } from 'node:os';
import path from 'node:path';

const { moveUserData } = createRequire(import.meta.url)('../legacy-migration.cjs');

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
  const result = moveUserData({appData: root, argv: ['electron', '.']});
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
  expect(moveUserData({appData: root, argv: [], lock: {isAlive: () => true}}).status).toBe('busy');
  expect(await readdir(root)).toEqual(['H3 Character Studio']);
  expect(moveUserData({appData: root, argv: [], lock: {isAlive: () => false}}).status).toBe('moved');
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
