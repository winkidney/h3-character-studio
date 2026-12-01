import { test, expect, _electron as electron } from '@playwright/test';
import { mkdir, mkdtemp, readdir, readFile, rm, writeFile } from 'node:fs/promises';
import { createServer } from 'node:http';
import { randomBytes } from 'node:crypto';
import { once } from 'node:events';
import { tmpdir } from 'node:os';
import path from 'node:path';

async function launch(data) {
  const executablePath = process.env.H3_TEST_EXECUTABLE;
  const app=await electron.launch({args:[...(executablePath?[]:['.']),`--user-data-dir=${data}`],
    ...(executablePath?{executablePath}:{}),timeout:45_000});
  await expect.poll(()=>app.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows()[0]?.isVisible())).toBe(true);
  app.context().setDefaultTimeout(25_000);
  return app;
}

async function preset(data, locale='en', theme='light') {
  await mkdir(data,{recursive:true});
  await writeFile(path.join(data,'studio-preferences.json'),JSON.stringify({locale,theme}));
}

async function pickFolder(app, folder) {
  await app.evaluate(({dialog},target)=>{
    dialog.showOpenDialog=async()=>({canceled:false,filePaths:[target]});
  },folder);
}
const state=page=>page.evaluate(async()=>(await window.studio.call('state')).result);
const stage=(page,name)=>page.locator('.stage-tabs').getByRole('button',{name,exact:true});
const closeWindow=app=>app.evaluate(({BrowserWindow})=>{setImmediate(()=>BrowserWindow.getAllWindows()[0].close());});
const unsaved=page=>page.getByTitle('Unsaved edits', {exact:true});

async function closeSavedDesktop(app,page) {
  // Clicking Save can return before the renderer has acknowledged the write.
  await expect(unsaved(page)).toHaveCount(0);
  const prompts=[];
  const record=message=>{
    if(message.text().startsWith('Unexpected close dialog: '))prompts.push(message.text());
  };
  app.on('console',record);
  try {
    // A native modal in unattended CI would be invisible to Playwright and hang its close call.
    await app.evaluate(({dialog})=>{
      dialog.showMessageBox=async(_,options)=>{
        console.warn(`Unexpected close dialog: ${options.message}`);
        return {response:1};
      };
    });
    await Promise.all([app.waitForEvent('close',{timeout:20_000}),closeWindow(app)]);
    expect(prompts).toEqual([]);
  } finally {
    app.off('console',record);
  }
}
async function cleanupDesktop(app) {
  if(!app)return;
  await app.evaluate(({dialog})=>{dialog.showMessageBox=async()=>({response:1});}).catch(()=>{});
  await app.close().catch(()=>{});
}

test('installed desktop opens offline, renders a new version and exports one size', async ({}, testInfo) => {
  const root=await mkdtemp(path.join(tmpdir(),'h3-workbench-sample-'));
  const data=path.join(root,'studio data');
  const folder=path.join(root,'匯出 folder');
  await mkdir(folder);
  await preset(data);
  let app;
  try {
    app=await launch(data);
    let page=await app.firstWindow();
    const errors=[];
    page.on('pageerror', error=>errors.push(String(error)));
    await page.getByRole('button',{name:'Open offline sample',exact:true}).click();
    await expect(page.getByRole('heading',{name:'Character references'})).toBeVisible();
    const before=await test.step('Finish all 16 bundled clips on cold start',async()=>{
      let sample;
      // This is a full CPU render batch, not a normal UI interaction.
      await expect.poll(async()=>{
        sample=(await state(page)).project;
        return {
          renders:sample.renders.length,
          unfinished:sample.jobs.filter(job=>job.state!=='done').map(({label,state,detail})=>({label,state,detail})),
        };
      },{timeout:60_000,message:'The offline sample should produce all 16 pixel versions'}).toEqual({renders:16,unfinished:[]});
      return sample;
    });
    for(const action of ['walk','idle-tail'])expect(before.sources.filter(s=>s.provenance.action===action).length).toBe(8);
    const south=before.sources.find(s=>s.provenance.action==='walk'&&s.direction==='S');
    await page.getByLabel('Filter by motion').selectOption('walk');
    await page.getByLabel('Filter by direction').selectOption('S');
    await expect(page.getByRole('button',{name:'Raw footage',exact:true})).toBeVisible();
    const sprite=page.getByRole('img',{name:'Rendered sprite frame'});
    await expect.poll(()=>sprite.evaluate(img=>img.naturalWidth)).toBe(128);
    const frame=await sprite.getAttribute('src');
    await page.getByRole('button',{name:'Next frame'}).click();
    await expect(sprite).not.toHaveAttribute('src',frame);
    await page.getByLabel('Sprite size').selectOption('256');
    await expect.poll(()=>sprite.evaluate(img=>img.naturalWidth)).toBe(256);
    await page.getByLabel('Sprite size').selectOption('128');
    await page.getByRole('button',{name:'Raw footage',exact:true}).click();
    await expect(page.getByRole('img',{name:'Original source frame'})).toBeVisible();
    await page.getByRole('button',{name:'Process raw',exact:true}).click();
    await expect(page.getByLabel('Maximum edge fit error')).toBeHidden();
    await page.getByLabel('First frame (zero-based)').fill('2');
    await page.getByLabel('End frame (exclusive)').fill('8');
    await page.getByRole('button',{name:'Render pixel version'}).click();
    await expect(page.getByRole('button',{name:'Finish v2',exact:true})).toBeVisible();
    await page.getByRole('button',{name:'Finish v2',exact:true}).click();
    await page.getByLabel('Compare processing version').selectOption({index:1});
    await expect.poll(()=>page.getByRole('img',{name:'Matched comparison frame'}).evaluate(img=>img.naturalWidth)).toBe(128);
    await page.locator('.result-toolbar').getByRole('button',{name:'Export',exact:true}).click();
    await page.getByRole('checkbox',{name:'128 × 128'}).uncheck();
    await pickFolder(app,folder);
    await page.getByRole('button',{name:/^Export selected/}).click();
    await expect(page.getByRole('status').filter({hasText:'Saved to'})).toBeVisible();
    const [dir]=await readdir(folder);
    const manifest=JSON.parse(await readFile(path.join(folder,dir,'character.json'),'utf8'));
    expect(manifest.clips).toHaveLength(1);
    expect(manifest.clips[0].variants.map(v=>v.size)).toEqual([256]);
    expect(manifest.clips[0].variants[0].frames[0].source_index).toBe(2);
    expect(manifest.clips[0].variants[0].frames[0].duration).toBe(south.frames[2].duration);
    await page.getByRole('button',{name:'Dismiss notice'}).click();
    await test.step('Save the crop, then close and reopen the offline project', async()=>{
      await expect(unsaved(page)).toBeVisible();
      await page.getByRole('button',{name:'Save Project',exact:true}).click();
      await expect(unsaved(page)).toHaveCount(0);
      await expect.poll(async()=>(await state(page)).project.jobs.every(job=>job.state==='done')).toBe(true);
      expect(errors).toEqual([]);
      await page.screenshot({path:testInfo.outputPath('offline-versions.png'),animations:'disabled'});
      await closeSavedDesktop(app,page);
      app=await launch(data);
      page=await app.firstWindow();
      await expect(page.getByRole('heading',{name:'Character references'})).toBeVisible();
      const saved=(await state(page)).project;
      expect(saved.renders).toHaveLength(17);
      expect(saved.pixel_draft[south.id]).toMatchObject({start:'2',stop:'8'});
    });
  } finally {
    await cleanupDesktop(app);
    await rm(root,{recursive:true,force:true,maxRetries:3});
  }
});

test('three complete offline presets, direction overrides, save and reopen', async ({},testInfo)=>{
  const root=await mkdtemp(path.join(tmpdir(),'h3-workbench-character-'));
  const data=path.join(root,'studio');
  await preset(data);
  let app;
  try {
    app=await launch(data);
    let page=await app.firstWindow();
    const presets=page.getByRole('button',{name:/8 views/});
    await expect(presets).toHaveCount(3);
    await expect.poll(()=>page.locator('.preset-art img').first().evaluate(e=>e.naturalWidth)).toBeGreaterThan(300);
    await page.screenshot({path:testInfo.outputPath('welcome-presets.png'),animations:'disabled'});
    for(const [id,title] of [['acheng','A-Cheng'],['moon','Moon Charm Girl'],['deepseek','DeepSeek Whale Girl']]){
      const dest=path.join(root,id);
      await mkdir(dest);
      await pickFolder(app,dest);
      if(id!=='acheng') await page.getByRole('button',{name:'New project',exact:true}).click();
      await page.getByRole('button',{name:new RegExp(title+' .*8 views')}).click();
      await expect.poll(async()=>(await state(page)).project?.preset).toBe(id);
      const snapshot=(await state(page)).project;
      expect(Object.keys(snapshot.masters)).toHaveLength(8);
      expect(snapshot.identity).toBeTruthy();
    }
    await expect(page.getByRole('button',{name:'View full design sheet'})).toBeVisible();
    await page.getByRole('button',{name:'View full design sheet'}).click();
    await expect(page.getByRole('dialog')).toBeVisible();
    await page.keyboard.press('Escape');
    await stage(page,'Motion').click();
    await expect(page.getByLabel('Motion node',{exact:true}).locator('option').filter({hasText:/Eat white rice|Wear a steel basin/})).toHaveCount(2);
    await page.getByRole('button',{name:'Duplicate',exact:true}).click();
    await page.getByLabel('Motion name').fill('步态测试');
    await page.getByLabel('Direction to edit or generate').selectOption('N');
    await page.locator('summary').filter({hasText:'Direction overrides · N'}).click();
    await page.getByLabel('Direction-specific seed').fill('20261202');
    await page.getByLabel('Direction-specific prompt').fill('背对镜头，自然迈步。');
    await expect(page.getByLabel('Sampling steps',{exact:true})).toBeHidden();
    await page.locator('summary').filter({hasText:/^Sampling/}).click();
    await expect(page.getByLabel('Sampling steps',{exact:true})).toHaveValue('40');
    await page.getByLabel('Sampling steps',{exact:true}).fill('41');
    await page.keyboard.press('Control+s');
    await expect.poll(async()=>(await state(page)).project.action_nodes.find(n=>n.name==='步态测试')?.overrides.N.seed).toBe('20261202');
    expect((await state(page)).project.jobs).toHaveLength(0);
    await page.screenshot({path:testInfo.outputPath('action-node.png'),animations:'disabled'});
    await closeSavedDesktop(app,page);
    app=await launch(data);
    page=await app.firstWindow();
    await expect(page.getByRole('heading',{name:'Character references'})).toBeVisible();
    await stage(page,'Motion').click();
    await page.getByLabel('Motion node',{exact:true}).selectOption({label:'步态测试'});
    await expect(page.getByLabel('Motion name')).toHaveValue('步态测试');
    const saved=(await state(page)).project.action_nodes.find(n=>n.name==='步态测试');
    expect(saved.common.steps).toBe(41);
    expect(saved.overrides).toEqual({N:{seed:'20261202',prompt:'背对镜头，自然迈步。'}});
  } finally {
    await cleanupDesktop(app);
    await rm(root,{recursive:true,force:true,maxRetries:3});
  }
});

test('one Settings dialog changes theme and language without losing a draft',async({},testInfo)=>{
  const root=await mkdtemp(path.join(tmpdir(),'h3-workbench-theme-'));
  const data=path.join(root,'studio');
  const target=path.join(root,'test');
  await mkdir(target);
  await preset(data);
  let app;
  try {
    app=await launch(data);
    let page=await app.firstWindow();
    await app.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows()[0].setSize(1040,720));
    await pickFolder(app,target);
    await page.getByRole('button',{name:/A-Cheng .*8 views/}).click();
    await page.getByLabel('Project name',{exact:true}).fill('同步验证 · draft');
    await page.getByRole('button',{name:'Settings',exact:true}).click();
    const dialog=page.getByRole('dialog');
    await expect(dialog.getByText('Codex · ImageGen')).toHaveCount(0);
    await dialog.getByRole('radio',{name:'Dark',exact:true}).click();
    await dialog.getByRole('radio',{name:'简体中文',exact:true}).click();
    await expect(page.locator('html')).toHaveAttribute('lang','zh-CN');
    await expect(page.locator('html')).toHaveClass(/dark/);
    await page.keyboard.press('Escape');
    await expect(page.getByLabel('项目名称',{exact:true})).toHaveValue('同步验证 · draft');
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
    expect(await page.locator('.stage-card').first().evaluate(card=>getComputedStyle(card).boxShadow)).toBe('none');
    await page.screenshot({path:testInfo.outputPath('workbench-dark-zh.png'),animations:'disabled'});
    await app.evaluate(({dialog})=>{dialog.showMessageBox=async()=>({response:2});});
    await closeWindow(app);
    await expect(page.getByLabel('项目名称',{exact:true})).toHaveValue('同步验证 · draft');
    await app.evaluate(({dialog})=>{dialog.showMessageBox=async()=>({response:0});});
    const exiting=app.waitForEvent('close');
    await closeWindow(app);
    await exiting;
    app=await launch(data);
    page=await app.firstWindow();
    await expect(page.getByLabel('项目名称',{exact:true})).toHaveValue('同步验证 · draft');
    await expect(page.locator('html')).toHaveClass(/dark/);
  } finally {
    await cleanupDesktop(app);
    await rm(root,{recursive:true,force:true,maxRetries:3});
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
