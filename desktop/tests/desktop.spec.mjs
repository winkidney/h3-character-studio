import { test, expect, _electron as electron } from '@playwright/test';
import { mkdir, mkdtemp, readdir, readFile, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import path from 'node:path';

test('installed desktop opens offline, scrubs verified frames and exports after a rework', async ({}, testInfo) => {
  const root = await mkdtemp(path.join(tmpdir(), 'h3-studio-smoke-'));
  const folder = path.join(root, '匯出 folder');
  const data = path.join(root, 'studio data');
  await mkdir(folder);
  const executablePath = process.env.H3_TEST_EXECUTABLE;
  const options = {args: [...(executablePath ? [] : ['.']), `--user-data-dir=${data}`],
    ...(executablePath ? {executablePath} : {}), timeout: 45_000};
  let application;
  try {
    application = await electron.launch(options);
    let page = await application.firstWindow();
    const errors = [];
    page.on('pageerror', error => errors.push(String(error)));
    await page.getByRole('button', {name: /Open offline sample/}).click();
    await expect(page.getByRole('heading', {name: 'Project library'})).toBeVisible();
    const original = page.getByRole('img', {name: 'Original source frame'});
    const sprite = page.getByRole('img', {name: 'Rendered sprite frame'});
    await expect.poll(() => sprite.evaluate(img => img.naturalWidth)).toBe(128);
    await expect.poll(() => original.evaluate(img => img.naturalWidth)).toBeGreaterThanOrEqual(256);
    const prior = await sprite.getAttribute('src');
    await page.getByRole('button', {name: 'Next frame'}).click();
    await expect(sprite).not.toHaveAttribute('src', prior);
    await page.getByLabel('Sprite size').selectOption('256');
    await expect.poll(() => sprite.evaluate(img => img.naturalWidth)).toBe(256);
    await page.getByLabel('Sprite size').selectOption('128');
    await page.getByRole('button', {name: /Pixel finishing/}).click();
    await page.locator('summary').filter({hasText: 'Crop, pivot and timing'}).click();
    await page.getByLabel('First frame (zero-based)').fill('2');
    await page.getByLabel('End frame (exclusive)').fill('8');
    await page.getByRole('button', {name: 'Render pixel version'}).click();
    await expect(page.getByLabel('Preview version').locator('option')).toHaveCount(2);
    await page.getByLabel('Compare processing version').selectOption({index:1});
    await expect.poll(()=>page.getByRole('img',{name:'Matched comparison frame'}).evaluate(img=>img.naturalWidth)).toBe(128);
    await page.getByRole('button', {name: /H3 motion/}).click();
    await page.getByRole('button', {name: 'Add action branch'}).click();
    await expect(page.getByText('ACTION BRANCH',{exact:true})).toBeVisible();
    await page.getByLabel('Action branch', {exact:true}).selectOption({index:1});
    await page.getByRole('button', {name:'Remove branch'}).click();
    await expect(page.getByText('ACTION BRANCH',{exact:true})).toHaveCount(0);
    await page.getByRole('button', {name: /Sprite export/}).click();
    await application.evaluate(({dialog}, directory) => {
      dialog.showOpenDialog = async () => ({canceled: false, filePaths: [directory]});
    }, folder);
    await page.getByRole('button', {name: 'Export all versions'}).click();
    await expect(page.getByRole('status').filter({hasText: 'Saved to'})).toBeVisible();
    const [directory] = await readdir(folder);
    const manifest = JSON.parse(await readFile(path.join(folder, directory, 'character.json'), 'utf8'));
    expect(manifest.clips.length).toBe(2);
    expect(manifest.clips[1].variants[0].frames.length).toBe(6);
    expect(manifest.clips[1].variants[0].frames[0].source_index).toBe(2);
    expect(manifest.clips[1].variants[1].frames[0].duration).toBe('1/24');
    await page.getByRole('button', {name: 'Dismiss notice'}).click();
    await page.screenshot({path: testInfo.outputPath('workshop.png')});
    expect(errors).toEqual([]);
    await application.close();
    application = await electron.launch(options);
    page = await application.firstWindow();
    await expect(page.getByRole('heading', {name: 'Project library'})).toBeVisible();
    await expect(page.getByLabel('Preview version').locator('option')).toHaveCount(2);
  } finally {
    if (application) await application.close().catch(() => {});
    await rm(root, {recursive:true,force:true,maxRetries:3});
  }
});
