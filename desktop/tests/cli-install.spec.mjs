// The launchers the desktop app writes for the `rift-frame` command, without starting Electron.
import { test, expect } from '@playwright/test';
import { spawnSync } from 'node:child_process';
import { chmod, mkdir, mkdtemp, readdir, readFile, rm, symlink, writeFile } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { tmpdir } from 'node:os';
import path from 'node:path';

const { commandLineTool, cmdLauncher, MARK } = createRequire(import.meta.url)('../cli-install.cjs');
const linux = process.platform === 'linux';

// A stand-in bundle whose "Python" prints what it was started with.
async function sandbox(name = 'plain') {
  const root = await mkdtemp(path.join(tmpdir(), 'rift-frame-cli-'));
  const bundle = path.join(root, name);
  await mkdir(path.join(bundle, 'python', 'bin'), {recursive: true});
  await mkdir(path.join(bundle, 'source'));
  await writeFile(path.join(bundle, 'python', 'bin', 'python3.12'), '#!/bin/sh\nprintf "%s\\n" "$0" "$PYTHONPATH" "$@"\nexit 7\n');
  await chmod(path.join(bundle, 'python', 'bin', 'python3.12'), 0o755);
  if (linux) await symlink('python3.12', path.join(bundle, 'python', 'bin', 'python3'));
  const tool = (version, extra = {}, more = {}) => commandLineTool({userData: path.join(root, 'data'), version, bundle, pathScript: '',
    env: {PATH: '/usr/bin', RIFT_FRAME_CLI_DIR: path.join(root, 'bin'), ...extra}, ...more});
  return {root, bundle, tool, file: path.join(root, 'bin', 'rift-frame'), done: () => rm(root, {recursive: true, force: true})};
}

test('the launcher passes arguments and the exit code through, from any path', async () => {
  test.skip(!linux, 'the shell launcher');
  const box = await sandbox("it's $HOME & more");
  try {
    const tool = box.tool('1.0.0');
    expect((await tool.status()).state).toBe('missing');
    expect(await tool.install()).toMatchObject({state: 'installed', file: box.file, onPath: false});
    expect((await box.tool('1.0.0', {PATH: `/usr/bin:${box.root}/bin/`}).status()).onPath).toBe(true);
    const ran = spawnSync(box.file, ['project', 'new', 'a b', '$x'], {encoding: 'utf8'});
    expect(ran.status).toBe(7);
    expect(ran.stdout.trimEnd().split('\n')).toEqual([path.join(box.bundle, 'python/bin/python3'), path.join(box.bundle, 'source'),
      '-s', '-B', '-P', '-m', 'rift_frame', 'project', 'new', 'a b', '$x']);
    await rm(box.bundle, {recursive: true});
    const gone = spawnSync(box.file, ['status'], {encoding: 'utf8'});
    expect([gone.status, gone.stderr]).toEqual([2, expect.stringContaining('Open the desktop app')]);
    expect((await tool.remove()).state).toBe('missing');
    expect(await readdir(path.dirname(box.file))).toEqual([]);
  } finally { await box.done(); }
});

test('a file or link of the same name that is not ours is left alone', async () => {
  test.skip(!linux, 'links need rights on Windows');
  const box = await sandbox();
  try {
    await mkdir(path.dirname(box.file));
    for (const occupy of [() => writeFile(box.file, '#!/bin/sh\necho other\n'), () => symlink('/nowhere', box.file)]) {
      await occupy();
      const tool = box.tool('1.0.0');
      expect((await tool.status()).state).toBe('foreign');
      await expect(tool.install()).rejects.toMatchObject({issue: {key: 'cliTool.foreign', values: {path: box.file}}});
      await tool.refresh();
      expect((await tool.remove()).state).toBe('foreign');
      await rm(box.file);
    }
  } finally { await box.done(); }
});

test('an AppImage gives the command its own copy and replaces it after an upgrade', async () => {
  test.skip(!linux, 'AppImage');
  const box = await sandbox();
  const appImage = {APPIMAGE: '/opt/Rift-Frame.AppImage'};
  const copies = path.join(box.root, 'data', 'cli');
  try {
    await box.tool('1.0.0', appImage).refresh();
    expect((await box.tool('1.0.0', appImage).status()).state).toBe('missing');
    await box.tool('1.0.0', appImage).install();
    expect(spawnSync(box.file, {encoding: 'utf8'}).stdout).toContain(path.join(copies, '1.0.0', 'python/bin/python3'));
    await box.tool('1.1.0', appImage).refresh();
    expect(await readdir(copies)).toEqual(['1.1.0']);
    await rm(box.bundle, {recursive: true});
    expect(spawnSync(box.file, {encoding: 'utf8'}).stdout).toContain(path.join(copies, '1.1.0', 'source'));
    await box.tool('1.1.0', appImage).remove();
    expect(await readdir(path.join(box.root, 'data'))).toEqual([]);
  } finally { await box.done(); }
});

test('after the app moved its launcher follows, but a development checkout does not take it over', async () => {
  const box = await sandbox();
  try {
    const old = box.tool('1.0.0', {}, {bundle: path.join(box.root, 'old')});
    await old.install();
    const file = (await old.status()).file;
    const before = await readFile(file, 'utf8');
    await box.tool('1.0.0', {}, {dev: {python: '/dev/python', source: '/dev/src'}}).refresh();
    expect(await readFile(file, 'utf8')).toBe(before);
    await box.tool('1.0.0').refresh();
    expect(await readFile(file, 'utf8')).toContain('plain');
  } finally { await box.done(); }
});

test('the batch file keeps a user name out of its text and restores the code page when it cannot', () => {
  const local = 'C:\\Users\\王\\AppData\\Local';
  const plain = cmdLauncher({python: `${local}\\Programs\\Rift Frame\\python.exe`, source: `${local}\\Programs\\Rift Frame\\source`}, local);
  expect(plain).toContain('"%LOCALAPPDATA%\\Programs\\Rift Frame\\python.exe" -s -B -P -m rift_frame %*\r\n');
  expect(plain).toContain(MARK);
  expect(plain).not.toMatch(/chcp|王/);
  const other = cmdLauncher({python: 'D:\\工具 100%\\python.exe', source: 'D:\\工具 100%\\source'}, local);
  expect(other).toContain('"D:\\工具 100%%\\python.exe" -s');
  expect(other).toContain('chcp %RIFT_FRAME_CP% >nul\r\nexit /b %RIFT_FRAME_EXIT%');
});
