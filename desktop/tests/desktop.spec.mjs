import { test, expect, _electron as electron } from '@playwright/test';
import { mkdir, mkdtemp, readdir, readFile, rm, writeFile } from 'node:fs/promises';
import { createServer } from 'node:http';
import { randomBytes } from 'node:crypto';
import { once } from 'node:events';
import { tmpdir } from 'node:os';
import path from 'node:path';

function launch(data) {
  const executablePath = process.env.H3_TEST_EXECUTABLE;
  return electron.launch({args:[...(executablePath?[]:['.']),`--user-data-dir=${data}`],
    ...(executablePath?{executablePath}:{}),timeout:45_000});
}

async function preset(data, locale='en', theme='light') {
  await mkdir(data,{recursive:true});
  await writeFile(path.join(data,'studio-preferences.json'),JSON.stringify({locale,theme}));
}

test('installed desktop opens offline, scrubs verified frames and exports after a rework', async ({}, testInfo) => {
  const root = await mkdtemp(path.join(tmpdir(), 'h3-studio-smoke-'));
  const folder = path.join(root, '匯出 folder');
  const data = path.join(root, 'studio data');
  await mkdir(folder);
  await preset(data);
  let application;
  try {
    application = await launch(data);
    let page = await application.firstWindow();
    const errors = [];
    page.on('pageerror', error => errors.push(String(error)));
    await page.getByRole('button', {name: /Open offline sample/}).click();
    await expect(page.getByRole('heading', {name: 'Project library'})).toBeVisible();
    const original = page.getByRole('img', {name: 'Original source frame'});
    const sprite = page.getByRole('img', {name: 'Rendered sprite frame'});
    const version = page.getByLabel('Preview version');
    await expect(version.locator('option')).toHaveCount(16, {timeout: 25_000});
    const clips = await page.evaluate(async () => {
      const {result} = await window.studio.call('state');
      return result.project.sources.map(s => ({id:s.id, action:s.provenance.action, direction:s.direction,
        thirdDuration:s.frames[2].duration}));
    });
    for (const action of ['walk', 'idle-tail'])
      expect(clips.filter(s => s.action === action).map(s => s.direction).sort()).toEqual(['E','N','NE','NW','S','SE','SW','W']);
    const south = clips.find(s => s.action === 'walk' && s.direction === 'S');
    await expect.poll(() => sprite.evaluate(img => img.naturalWidth)).toBe(128);
    await expect.poll(() => original.evaluate(img => img.naturalWidth)).toBe(512);
    const prior = await sprite.getAttribute('src');
    await page.getByRole('button', {name: 'Next frame'}).click();
    await expect(sprite).not.toHaveAttribute('src', prior);
    await page.getByLabel('Sprite size').selectOption('256');
    await expect.poll(() => sprite.evaluate(img => img.naturalWidth)).toBe(256);
    await page.getByLabel('Sprite size').selectOption('128');
    await page.getByRole('button', {name: /Pixel finishing/}).click();
    await page.getByLabel('Source animation').selectOption(south.id);
    await page.locator('summary').filter({hasText: 'Crop, pivot and timing'}).click();
    await page.getByLabel('First frame (zero-based)').fill('2');
    await page.getByLabel('End frame (exclusive)').fill('8');
    await page.getByRole('button', {name: 'Render pixel version'}).click();
    await expect(version.locator('option')).toHaveCount(17);
    await version.selectOption({index:16});
    await page.getByLabel('Compare processing version').selectOption({index:1});
    await expect.poll(()=>page.getByRole('img',{name:'Matched comparison frame'}).evaluate(img=>img.naturalWidth)).toBe(128);
    await page.getByRole('button', {name: /H3 motion/}).click();
    await page.getByLabel('Motion', {exact:true}).selectOption('idle-tail');
    await expect(page.getByRole('button', {name:'Regenerate sample take'})).toBeDisabled();
    await page.getByLabel('Motion', {exact:true}).selectOption('walk');
    await page.getByRole('button', {name: 'Add action branch'}).click();
    await expect(page.locator('.stage-badge').filter({hasText:'Action branch'})).toBeVisible();
    await page.getByLabel('Action branch', {exact:true}).selectOption({index:1});
    await page.getByRole('button', {name:'Remove branch'}).click();
    await expect(page.locator('.stage-badge').filter({hasText:'Action branch'})).toHaveCount(0);
    await page.getByRole('button', {name: /Sprite export/}).click();
    await application.evaluate(({dialog}, directory) => {
      dialog.showOpenDialog = async () => ({canceled: false, filePaths: [directory]});
    }, folder);
    await page.getByRole('button', {name: 'Export all versions'}).click();
    await expect(page.getByRole('status').filter({hasText: 'Saved to'})).toBeVisible();
    const [directory] = await readdir(folder);
    const manifest = JSON.parse(await readFile(path.join(folder, directory, 'character.json'), 'utf8'));
    expect(manifest.clips.length).toBe(17);
    const rework = manifest.clips.find(clip => clip.label === 'Walk · S' && clip.variants[0].frames.length === 6);
    expect(rework.variants[0].frames[0].source_index).toBe(2);
    expect(rework.variants[1].frames[0].duration).toBe(south.thirdDuration);
    await page.getByRole('button', {name: 'Dismiss notice'}).click();
    await page.screenshot({path: testInfo.outputPath('workshop.png')});
    expect(errors).toEqual([]);
    await application.close();
    application = await launch(data);
    page = await application.firstWindow();
    await expect(page.getByRole('heading', {name: 'Project library'})).toBeVisible();
    await expect(page.getByLabel('Preview version').locator('option')).toHaveCount(17);
  } finally {
    if (application) await application.close().catch(() => {});
    await rm(root, {recursive:true,force:true,maxRetries:3});
  }
});

test('one Settings dialog switches both languages and themes without losing work', async ({}, testInfo) => {
  const data=await mkdtemp(path.join(tmpdir(),'h3-studio-preferences-'));
  await preset(data);
  let application;
  try {
    application=await launch(data);
    let page=await application.firstWindow();
    await application.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows()[0].setSize(1040,720));
    await expect.poll(()=>application.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows()[0].isVisible())).toBe(true);
    await expect(page.getByRole('button',{name:'Settings',exact:true})).toHaveCount(1);
    await expect(page.getByRole('button',{name:/Quick Settings|Setup/,exact:true})).toHaveCount(0);
    await page.screenshot({path:testInfo.outputPath('welcome-light-en.png'),animations:'disabled'});
    await page.getByRole('button',{name:'Open offline sample'}).click();
    await expect(page.getByRole('heading',{name:'Project library'})).toBeVisible();
    await expect(page.getByLabel('Preview version').locator('option')).toHaveCount(16);
    await page.getByRole('button',{name:'Next frame'}).click();
    const frame=await page.getByRole('img',{name:'Rendered sprite frame'}).getAttribute('src');
    const draft='A draft not yet saved · 尚未保存的草稿';
    await page.getByLabel('Role',{exact:true}).fill(draft);
    const node=page.locator('.react-flow__node[data-id=design]');
    const box=await node.boundingBox();
    expect(box).toBeTruthy();
    await page.mouse.move(box.x+box.width/2,box.y+box.height/2);
    await page.mouse.down();
    await page.mouse.move(box.x+box.width/2+17,box.y+box.height/2+20,{steps:5});
    await page.mouse.up();
    await expect.poll(()=>page.evaluate(async()=>{
      const state=await window.studio.call('state');
      return state.result?.project?.positions?.design?.x;
    })).not.toBeUndefined();
    const position=await node.evaluate(e=>e.style.transform);
    const viewport=await page.locator('.react-flow__viewport').evaluate(e=>e.style.transform);
    const english=page.getByRole('button',{name:'Settings',exact:true});
    const chinese=page.getByRole('button',{name:'设置',exact:true});
    const modal=page.getByRole('dialog');

    const screenshot=async name=>{
      expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
      expect(await page.locator('.stage-card').first().evaluate(card=>getComputedStyle(card).boxShadow)).toBe('none');
      await expect(modal).toBeHidden();
      await page.screenshot({path:testInfo.outputPath(name),animations:'disabled'});
    };
    await screenshot('workbench-light-en.png');
    await english.click();
    await expect(modal.getByRole('heading',{name:'Appearance & language'})).toBeVisible();
    await expect(modal.getByRole('heading',{name:/H3 runtime/})).toBeVisible();
    expect(await modal.getByRole('radio',{name:'Light',exact:true}).getAttribute('data-state')).toBe('checked');
    await modal.getByRole('radio',{name:'Dark',exact:true}).click();
    await expect(page.locator('html')).toHaveClass(/dark/);
    await page.keyboard.press('Escape');
    await expect(english).toBeFocused();
    await screenshot('workbench-dark-en.png');
    await english.click();
    await modal.getByRole('radio',{name:'简体中文',exact:true}).click();
    await expect(page.locator('html')).toHaveAttribute('lang','zh-CN');
    await expect(modal.getByRole('heading',{name:'外观与语言'})).toBeVisible();
    await page.screenshot({path:testInfo.outputPath('settings-dark-zh.png'),animations:'disabled'});
    await modal.getByRole('button',{name:'关闭设置'}).click();
    await expect(page.getByLabel('角色定位',{exact:true})).toHaveValue(draft);
    await expect(page.getByRole('img',{name:'渲染后的精灵图帧'})).toHaveAttribute('src',frame);
    await expect(page.getByRole('button',{name:'放大',exact:true})).toBeVisible();
    expect(await node.evaluate(e=>e.style.transform)).toBe(position);
    expect(await page.locator('.react-flow__viewport').evaluate(e=>e.style.transform)).toBe(viewport);
    await screenshot('workbench-dark-zh.png');
    await chinese.click();
    await modal.getByRole('radio',{name:'明亮',exact:true}).click();
    await expect(page.locator('html')).not.toHaveClass(/dark/);
    await page.keyboard.press('Escape');
    await screenshot('workbench-light-zh.png');

    await chinese.click();
    await modal.getByRole('radio',{name:'跟随系统',exact:true}).click();
    await page.emulateMedia({colorScheme:'dark'});
    await expect(page.locator('html')).toHaveClass(/dark/);
    await page.emulateMedia({colorScheme:'light'});
    await expect(page.locator('html')).not.toHaveClass(/dark/);
    await modal.getByRole('radio',{name:'暗黑',exact:true}).click();
    await page.keyboard.press('Escape');
    await page.getByRole('button',{name:'Q 版吉祥物',exact:true}).click();
    await expect(page.getByLabel('角色定位',{exact:true})).toHaveValue('小小的提灯守护者');
    await application.close();
    application=await launch(data);
    page=await application.firstWindow();
    await expect(page.locator('html')).toHaveClass(/dark/);
    await expect(page.getByRole('button',{name:'设置',exact:true})).toBeVisible();
    await expect(page.getByLabel('角色定位',{exact:true})).toHaveValue('小小的提灯守护者');
  } finally {
    if(application)await application.close().catch(()=>{});
    await rm(data,{recursive:true,force:true,maxRetries:3});
  }
});

async function listen(handler) {
  const server=createServer(handler);
  server.listen(0,'127.0.0.1');
  await once(server,'listening');
  return {server,url:`http://127.0.0.1:${server.address().port}`};
}

test('busy close can be aborted, then stops the owned service even with its native session open', async () => {
  const data=await mkdtemp(path.join(tmpdir(),'h3-studio-exit-'));
  await preset(data,'zh-CN');
  const instance=randomBytes(16).toString('hex');
  const key=randomBytes(32).toString('hex');
  const actions=[];
  let authenticShutdown=false;
  let nativeBusy=true;
  const owned=await listen(async(req,res)=>{
    const chunks=[];
    for await (const chunk of req)chunks.push(chunk);
    const args=chunks.length?JSON.parse(Buffer.concat(chunks)):{};
    res.setHeader('Content-Type','application/json');
    if(req.url==='/h3-studio/identity')res.end(JSON.stringify({instance,mode:'native'}));
    else if(req.method==='GET'&&req.url==='/queue'){
      actions.push('probe');res.end(JSON.stringify({queue_running:nativeBusy?[[1,'legacy']]:[],queue_pending:[]}));
    }
    else if(authenticShutdown&&req.url==='/queue'&&args.clear){actions.push('clear');res.end();}
    else if(authenticShutdown&&req.url==='/interrupt'){actions.push('interrupt');nativeBusy=false;res.end();}
    else if(args.key!==key){res.statusCode=403;res.end('{}');}
    else if(req.url==='/h3-studio/exit-admission'){
      actions.push(args.pending?'prepare':'abort');res.statusCode=404;res.end('{}');
    } else if(req.url==='/h3-studio/shutdown'){
      authenticShutdown=true;
      if(nativeBusy){actions.push('busy');res.statusCode=409;res.end('{"error":"Native queue is not idle"}');}
      else {actions.push('shutdown');res.end('{"closing":true}');owned.server.close();}
    } else {res.statusCode=404;res.end('{}');}
  });
  const external=await listen((_,res)=>res.end('external service'));
  let application;
  try {
    application=await launch(data);
    const page=await application.firstWindow();
    await expect(page.getByRole('button',{name:'设置',exact:true})).toBeVisible();
    const home=path.join(data,'workshop');
    await writeFile(path.join(home,'comfy-active.json'),JSON.stringify({instance,key,native_open:true,url:owned.url,base:path.join(home,'comfy',instance)}));
    await application.evaluate(({dialog})=>{
      globalThis.recordedPrompts=[];
      dialog.showMessageBox=async(_,options)=>{
        recordedPrompts.push(options);
        return {response:recordedPrompts.length===1?0:1};
      };
    });
    const closeWindow=()=>application.evaluate(({BrowserWindow})=>{
      const [win]=BrowserWindow.getAllWindows();
      setImmediate(()=>win.close());
    });
    await closeWindow();
    await expect.poll(()=>actions.slice()).toEqual(['prepare','probe','abort']);
    expect(await application.evaluate(()=>recordedPrompts[0].buttons)).toEqual(['继续工作','停止并退出']);
    await expect(page.getByRole('button',{name:'设置',exact:true})).toBeVisible();
    const exiting=application.waitForEvent('close');
    const begin=Date.now();
    await closeWindow();
    await exiting;
    expect(Date.now()-begin).toBeLessThan(15_000);
    expect(actions).toEqual(['prepare','probe','abort','prepare','probe','busy','clear','interrupt','shutdown']);
    await expect(fetch(owned.url)).rejects.toThrow();
    expect(await (await fetch(external.url)).text()).toBe('external service');
    const state=JSON.parse(await readFile(path.join(home,'comfy-active.json'),'utf8'));
    expect(state).toMatchObject({native_open:false,legacy_shutdown_failed:false});
  } finally {
    if(application)await application.close().catch(()=>{});
    for(const {server} of [owned,external]){server.closeAllConnections();server.close();}
    await rm(data,{recursive:true,force:true,maxRetries:3});
  }
});
