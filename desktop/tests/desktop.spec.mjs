import { test, expect, _electron as electron } from '@playwright/test';
import { mkdir, mkdtemp, readdir, readFile, rm, writeFile } from 'node:fs/promises';
import { createServer } from 'node:http';
import { randomBytes } from 'node:crypto';
import { once } from 'node:events';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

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

async function picks(app, files) {
  await app.evaluate(({dialog},paths)=>{
    dialog.showOpenDialog=async()=>({canceled:false,filePaths:paths});
  },files);
}
const pickFolder=(app,folder)=>picks(app,[folder]);
const state=page=>page.evaluate(async()=>(await window.studio.call('state')).result);
const card=(page,id)=>page.locator('[data-card="'+id+'"]');
async function jump(page,id) {
  await page.getByLabel('Jump to card').selectOption(id);
  await expect(card(page,id)).toHaveAttribute('data-selected','true');
}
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

test('installed canvas keeps a chosen raw version, previews a finish, and exports one size', async ({}, testInfo) => {
  const root=await mkdtemp(path.join(tmpdir(),'h3-canvas-sample-'));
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
    const before=await test.step('Finish all 16 bundled clips', async()=>{
      let sample;
      // This is a full CPU batch on a cold Windows runner.
      await expect.poll(async()=>{
        sample=(await state(page)).project;
        return {renders:sample.renders.length,
          unfinished:sample.jobs.filter(j=>j.state!=='done').map(({label,state,detail})=>({label,state,detail}))};
      },{timeout:60_000}).toEqual({renders:16,unfinished:[]});
      return sample;
    });
    const walk=before.action_nodes.find(a=>a.common.action==='walk');
    for(const action of ['walk','idle-tail'])expect(before.sources.filter(s=>s.provenance.action===action)).toHaveLength(8);
    const south=before.sources.find(s=>s.provenance.action==='walk'&&s.direction==='S');
    const north=before.sources.find(s=>s.provenance.action==='walk'&&s.direction==='N');
    const finishId='pixel-'+walk.id;
    await jump(page,finishId);
    const panel=card(page,finishId);
    const version=panel.getByLabel('Raw version',{exact:true});
    const apply=panel.getByRole('button',{name:'Use this version',exact:true});
    await expect(panel.getByRole('button',{name:'Render pixel version'})).toBeDisabled();
    await version.selectOption(south.id);
    await apply.click();
    await expect(panel.getByRole('button',{name:'In use',exact:true})).toBeDisabled();
    await version.selectOption(north.id);
    await expect(panel.getByText(/Tuning · .*S.*Take/)).toBeVisible();
    await version.selectOption(south.id);
    await expect(panel.getByLabel('Maximum edge fit error')).toHaveCount(0);
    await panel.getByLabel('First frame (zero-based)').fill('2');
    await panel.getByLabel('End frame (exclusive)').fill('8');
    await panel.getByRole('button',{name:'Render pixel version'}).click();
    await expect.poll(async()=>(await state(page)).project.renders.length).toBe(17);
    const result=(await state(page)).project.renders.find(r=>r.source===south.id&&r.version.number===2);
    expect(result).toBeTruthy();
    await panel.getByLabel('Finished version',{exact:true}).selectOption(result.id);
    await panel.getByRole('button',{name:'Enlarge preview'}).last().click();
    const dialog=page.getByRole('dialog');
    const sprite=dialog.getByRole('img',{name:'Rendered sprite frame'});
    await expect.poll(()=>sprite.evaluate(img=>img.naturalWidth)).toBe(128);
    const frame=await sprite.getAttribute('src');
    await dialog.getByRole('button',{name:'Next frame'}).click();
    await expect(sprite).not.toHaveAttribute('src',frame);
    await dialog.getByLabel('Sprite size').selectOption('256');
    await expect.poll(()=>sprite.evaluate(img=>img.naturalWidth)).toBe(256);
    await dialog.getByLabel('Compare processing version').selectOption({index:1});
    await expect.poll(()=>dialog.getByRole('img',{name:'Matched comparison frame'}).evaluate(img=>img.naturalWidth)).toBe(256);
    await page.screenshot({path:testInfo.outputPath('canvas-preview.png'),animations:'disabled'});
    await page.keyboard.press('Escape');
    await expect(dialog).toBeHidden();

    await panel.getByRole('button',{name:'Add this finish to export'}).click();
    const output=card(page,'export');
    await output.getByRole('checkbox',{name:'128 × 128'}).uncheck();
    await pickFolder(app,folder);
    await output.getByRole('button',{name:/^Export selected/}).click();
    await expect(page.getByRole('status').filter({hasText:'Saved to'})).toBeVisible();
    const [dir]=await readdir(folder);
    const manifest=JSON.parse(await readFile(path.join(folder,dir,'character.json'),'utf8'));
    expect(manifest.clips).toHaveLength(1);
    expect(manifest.clips[0].variants.map(v=>v.size)).toEqual([256]);
    expect(manifest.clips[0].variants[0].frames[0].source_index).toBe(2);
    expect(manifest.clips[0].variants[0].frames[0].duration).toBe(south.frames[2].duration);
    await page.getByRole('button',{name:'Dismiss notice'}).click();

    await page.getByRole('button',{name:/^Task queue ·/}).click();
    const tasks=page.getByRole('complementary',{name:'Task queue',exact:true});
    await expect(tasks).toHaveAttribute('data-expanded','true');
    await tasks.getByLabel('Filter tasks').selectOption('failed');
    await expect(tasks.locator('.task')).toHaveCount(0);
    await tasks.getByLabel('Filter tasks').selectOption('all');
    await tasks.locator('[data-job="'+result.id+'"]').getByRole('button',{name:'Locate task result'}).click();
    await expect(page.getByRole('dialog').getByRole('img',{name:'Rendered sprite frame'})).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(page.getByRole('dialog')).toBeHidden();

    await page.getByRole('button',{name:'Save Project',exact:true}).click();
    await expect(unsaved(page)).toHaveCount(0);
    await expect.poll(async()=>(await state(page)).project.jobs.every(job=>job.state==='done')).toBe(true);
    expect(errors).toEqual([]);
    await closeSavedDesktop(app,page);
    app=await launch(data);
    page=await app.firstWindow();
    await expect(page.getByRole('heading',{name:'Character references'})).toBeVisible();
    const saved=(await state(page)).project;
    expect(saved.renders).toHaveLength(17);
    expect(saved.pixel_draft[south.id]).toMatchObject({start:'2',stop:'8'});
    expect(saved.canvas_draft.inputs[walk.id]).toBe(south.id);
    expect(saved.canvas_draft.export_ids).toEqual([result.id]);
    expect(saved.canvas_draft.export_sizes).toEqual([256]);
    await jump(page,finishId);
    await expect(card(page,finishId).getByLabel('Raw version',{exact:true})).toHaveValue(south.id);
  } finally {
    await cleanupDesktop(app);
    await rm(root,{recursive:true,force:true,maxRetries:3});
  }
});

test('three bundled presets, Mini rails, direction overrides and saved card layout',async({},testInfo)=>{
  const root=await mkdtemp(path.join(tmpdir(),'h3-canvas-presets-'));
  const data=path.join(root,'studio');
  await preset(data);
  let app;
  try {
    app=await launch(data);
    let page=await app.firstWindow();
    const presets=page.getByRole('button',{name:/8 views/});
    await expect(presets).toHaveCount(3);
    await expect.poll(()=>page.locator('.preset-art img').first().evaluate(e=>e.naturalWidth)).toBeGreaterThan(300);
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
    const design=card(page,'design');
    await expect(design.getByRole('button',{name:'View full design sheet'})).toBeVisible();
    await design.getByRole('button',{name:'View full design sheet'}).click();
    await expect(page.getByRole('dialog')).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(page.getByRole('dialog')).toBeHidden();
    await expect(page.locator('.canvas-rail[data-expanded=false]')).toHaveCount(2);
    await expect(page.getByLabel('Jump to card').locator('option').filter({hasText:/^(Eat white rice|Wear a steel basin)$/})).toHaveCount(2);
    const assets=page.getByRole('complementary',{name:'Assets',exact:true});
    await assets.getByRole('button',{name:'Assets',exact:true}).click();
    const grip=assets.getByRole('separator',{name:'Resize Assets panel'});
    const width=(await assets.boundingBox()).width;
    await grip.focus();
    await grip.press('ArrowRight');
    await expect.poll(async()=>(await assets.boundingBox()).width).toBeGreaterThan(width);
    await assets.getByRole('button',{name:'Collapse Assets'}).click();
    await expect(assets).toHaveAttribute('data-expanded','false');
    await page.screenshot({path:testInfo.outputPath('canvas-light.png'),animations:'disabled'});

    const prior=(await state(page)).project;
    const walk=prior.action_nodes.find(a=>a.common.action==='walk');
    await jump(page,walk.id);
    const motion=card(page,walk.id);
    await motion.locator('summary').filter({hasText:'Manage motion'}).click();
    await motion.getByRole('button',{name:'Duplicate',exact:true}).click();
    const position=(await page.getByLabel('Jump to card').locator('option').evaluateAll(options=>options.map(o=>o.value)))
      .find(value=>/^r-/.test(value)&&!prior.action_nodes.some(a=>a.id===value));
    expect(position).toBeTruthy();
    await jump(page,position);
    const copy=card(page,position);
    await copy.getByLabel('Motion name').fill('步态测试');
    await copy.getByLabel('Direction to edit or generate').selectOption('N');
    await copy.locator('summary').filter({hasText:'Direction overrides · N'}).click();
    await copy.getByLabel('Direction-specific seed').fill('20261202');
    await copy.getByLabel('Direction-specific prompt').fill('背对镜头，自然迈步。');
    await expect(copy.getByLabel('Sampling steps',{exact:true})).toBeHidden();
    await copy.locator('summary').filter({hasText:/^Sampling/}).click();
    await expect(copy.getByLabel('Sampling steps',{exact:true})).toHaveValue('40');
    await copy.getByLabel('Sampling steps',{exact:true}).fill('41');
    await page.keyboard.press('Control+s');
    await expect.poll(async()=>(await state(page)).project.action_nodes.find(n=>n.id===position)?.overrides.N.seed).toBe('20261202');

    const handle=await copy.locator('.canvas-card-header').boundingBox();
    await page.mouse.move(handle.x+17,handle.y+17);
    await page.mouse.down();
    await page.mouse.move(handle.x+70,handle.y+41,{steps:5});
    await page.mouse.up();
    await expect.poll(async()=>(await state(page)).project.canvas_positions[position]?.x).toBeGreaterThan(382);
    const layout=(await state(page)).project.canvas_positions[position];
    await closeSavedDesktop(app,page);
    app=await launch(data);
    page=await app.firstWindow();
    await expect(page.getByRole('heading',{name:'Character references'})).toBeVisible();
    const saved=(await state(page)).project;
    await jump(page,position);
    await expect(card(page,position).getByLabel('Motion name')).toHaveValue('步态测试');
    expect(saved.action_nodes.find(n=>n.id===position).common.steps).toBe(41);
    expect(saved.action_nodes.find(n=>n.id===position).overrides).toEqual({N:{seed:'20261202',prompt:'背对镜头，自然迈步。'}});
    expect(saved.canvas_positions[position]).toEqual(layout);
  } finally {
    await cleanupDesktop(app);
    await rm(root,{recursive:true,force:true,maxRetries:3});
  }
});

test('one direction unlocks the same card, and external PNGs can start independently',async({},testInfo)=>{
  const root=await mkdtemp(path.join(tmpdir(),'h3-canvas-inputs-'));
  const data=path.join(root,'studio');
  const target=path.join(root,'project');
  await mkdir(target);
  await preset(data);
  let app;
  try {
    app=await launch(data);
    const page=await app.firstWindow();
    await pickFolder(app,target);
    await page.getByRole('button',{name:'New blank project'}).click();
    await expect(card(page,'design')).toBeVisible();
    const walk=(await state(page)).project.action_nodes[0];
    const motion=card(page,walk.id);
    await expect(motion).toHaveAttribute('data-state','locked');
    await expect(card(page,'pixel-'+walk.id)).toHaveCount(0);
    await expect(card(page,'export')).toHaveCount(0);

    const files=['000','001'].map(i=>fileURLToPath(new URL('../../examples/desktop/foreground/walk-S/'+i+'.png',import.meta.url)));
    await picks(app,files);
    await page.getByRole('button',{name:'Import original PNG frames',exact:true}).click();
    await page.getByRole('dialog').getByRole('button',{name:'Choose ordered PNG files'}).click();
    await expect.poll(async()=>(await state(page)).project.sources.length).toBe(1);
    const imported=(await state(page)).project.sources[0];
    const external='pixel-'+imported.id;
    await jump(page,external);
    await expect(card(page,external)).toHaveAttribute('data-state','ready');
    await card(page,external).getByRole('button',{name:'Use this version'}).click();
    await card(page,external).getByRole('button',{name:'Render pixel version'}).click();
    await expect.poll(async()=>(await state(page)).project.renders.length).toBe(1);
    const result=(await state(page)).project.renders[0];
    expect(result.variants.map(v=>v.size)).toEqual([128,256]);
    expect(imported.provenance.action_id).toBeUndefined();
    expect((await state(page)).project.jobs.some(j=>j.kind==='h3')).toBe(false);

    // Two separate raw branches can have the same default name and view.
    await page.getByRole('button',{name:'Import original PNG frames',exact:true}).click();
    await page.getByRole('dialog').getByRole('button',{name:'Choose ordered PNG files'}).click();
    await expect.poll(async()=>(await state(page)).project.sources.length).toBe(2);
    const next=(await state(page)).project.sources.find(s=>s.id!==imported.id);
    expect(next.label).toBe(imported.label);
    const second='pixel-'+next.id;
    await jump(page,second);
    await card(page,second).getByRole('button',{name:'Use this version'}).click();
    await card(page,second).getByRole('button',{name:'Render pixel version'}).click();
    await expect.poll(async()=>(await state(page)).project.renders.length).toBe(2);
    await jump(page,'export');
    const output=card(page,'export');
    await expect(output.locator('.export-list').getByRole('checkbox')).toHaveCount(2);
    await output.getByRole('button',{name:'Select latest by motion and view'}).click();
    await expect(output.locator('.export-list').getByRole('checkbox',{checked:true})).toHaveCount(2);
    await output.getByRole('checkbox',{name:'256 × 256'}).uncheck();
    const folder=path.join(root,'128-only');
    await mkdir(folder);
    await pickFolder(app,folder);
    await output.getByRole('button',{name:/^Export selected/}).click();
    await expect(page.getByRole('status').filter({hasText:'Saved to'})).toBeVisible();
    const [bundle]=await readdir(folder);
    const payload=JSON.parse(await readFile(path.join(folder,bundle,'character.json'),'utf8'));
    expect(payload.clips.map(clip=>clip.variants.map(v=>v.size))).toEqual([[128],[128]]);
    await page.getByRole('button',{name:'Dismiss notice'}).click();

    await jump(page,'design');
    const mount=await motion.elementHandle();
    await pickFolder(app,fileURLToPath(new URL('../../examples/presets/acheng/S.png',import.meta.url)));
    await card(page,'design').getByRole('button',{name:'Import S master PNG'}).click();
    await expect(motion).toHaveAttribute('data-state','ready');
    expect(await motion.evaluate((node,prior)=>node===prior,mount)).toBe(true);
    await expect(card(page,'pixel-'+walk.id)).toHaveAttribute('data-state','ready');
    await jump(page,'pixel-'+walk.id);
    const recipe=card(page,'pixel-'+walk.id);
    await recipe.locator('summary').filter({hasText:'Advanced finishing'}).click();
    await recipe.getByLabel('Keep motion in regions (JSON)').fill('{}');
    await expect(recipe).toHaveAttribute('data-state','draft');
    await recipe.getByLabel('Keep motion in regions (JSON)').fill('');
    await expect(recipe).toHaveAttribute('data-state','ready');
    await jump(page,walk.id);
    await motion.locator('.motion-directions button[title="North"]').click();
    await expect(motion.getByText('Direction references missing: N',{exact:true})).toBeVisible();
    await expect(card(page,'export')).toHaveAttribute('data-state','ready');
    await page.screenshot({path:testInfo.outputPath('canvas-progressive.png'),animations:'disabled'});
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
    expect(await page.locator('.canvas-card').first().evaluate(card=>getComputedStyle(card).boxShadow)).toBe('none');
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
