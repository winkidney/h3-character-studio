import { test, expect, _electron as electron } from '@playwright/test';
import { mkdir, mkdtemp, readdir, readFile, realpath, rm, stat, symlink, writeFile } from 'node:fs/promises';
import { createServer } from 'node:http';
import { createHash, randomBytes } from 'node:crypto';
import { execFileSync, spawn, spawnSync } from 'node:child_process';
import { existsSync } from 'node:fs';
import { once } from 'node:events';
import { tmpdir, userInfo } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { crc32, deflateSync } from 'node:zlib';
import { DatabaseSync } from 'node:sqlite';

// Stay inside Xvfb on Linux: under a Wayland session Electron would otherwise open real windows.
const headless=process.platform==='linux'?['--ozone-platform=x11']:[];
function withoutWayland(env) {
  const copy={...env};
  delete copy.WAYLAND_DISPLAY;
  return copy;
}

async function launch(data,env=process.env) {
  const workshop=path.join(data,'workshop');
  await mkdir(workshop,{recursive:true});
  // Fixture tests must not start a GPU service using the developer's models.
  await writeFile(path.join(workshop,'models.json'),JSON.stringify({root:path.join(workshop,'test-models')}),{flag:'wx'})
    .catch(error=>{if(error.code!=='EEXIST')throw error;});
  const executablePath = process.env.RIFT_FRAME_TEST_EXECUTABLE;
  const app=await electron.launch({args:[...(executablePath?[]:['.']),`--user-data-dir=${data}`,...headless],
    ...(executablePath?{executablePath}:{}),env:withoutWayland({...env,RIFT_FRAME_NO_ONLINE_LIBRARY:'1',
      // Never the developer's own `rift-frame` command.
      RIFT_FRAME_CLI_DIR:env.RIFT_FRAME_CLI_DIR??path.join(data,'bin'),
      // Never ask the real website for a newer release; a refused connection reads as offline.
      RIFT_FRAME_UPDATE_URL:env.RIFT_FRAME_UPDATE_URL??'https://127.0.0.1:9/latest.json'}),timeout:45_000});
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

// Minimal PNG writer for generated test images: pixel(x,y) returns [r,g,b] or [r,g,b,a].
function png(width,height,pixel,alpha=false) {
  const channels=alpha?4:3, rows=[];
  for(let y=0;y<height;y++){
    const row=Buffer.alloc(1+width*channels);
    for(let x=0;x<width;x++)row.set(pixel(x,y).slice(0,channels),1+x*channels);
    rows.push(row);
  }
  const chunk=(type,data)=>{
    const head=Buffer.alloc(8);
    head.writeUInt32BE(data.length);
    head.write(type,4,'latin1');
    const tail=Buffer.alloc(4);
    tail.writeUInt32BE(crc32(Buffer.concat([head.subarray(4),data])));
    return Buffer.concat([head,data,tail]);
  };
  const header=Buffer.alloc(13);
  header.writeUInt32BE(width);
  header.writeUInt32BE(height,4);
  header.set([8,alpha?6:2,0,0,0],8);
  return Buffer.concat([Buffer.from([137,80,78,71,13,10,26,10]),chunk('IHDR',header),
    chunk('IDAT',deflateSync(Buffer.concat(rows))),chunk('IEND',Buffer.alloc(0))]);
}

// The ToonOut foreground of the sample's opaque walk-S take, as unpacked on first open.
async function sampleForeground(data,id='deepseek-v1',clip='walk-S') {
  const base=path.join(data,'workshop','sample-cache',id);
  const [digest]=await readdir(base);
  const folder=path.join(base,digest,'frames',clip);
  return (await readdir(folder)).sort().map(name=>path.join(folder,name));
}
const state=page=>page.evaluate(async()=>(await window.studio.call('state')).result);
// Only a lost GPU service makes a task's outcome unknown; tests set that state in the project database directly.
function setJobState(root,id,state,detail='') {
  const db=new DatabaseSync(path.join(root,'studio.sqlite'),{timeout:5000});
  try {db.prepare('UPDATE job SET state=?,detail=? WHERE id=?').run(state,detail,id);} finally {db.close();}
}
const card=(page,id)=>page.locator('[data-card="'+id+'"]');
// Direction images are imported the way users do it: open the cell, then import from the reference viewer.
const viewer=page=>page.getByTestId('reference-viewer');
const importDirection=async(page,direction,name)=>{
  await card(page,'design').getByRole('button',{name,exact:true}).click();
  await viewer(page).getByRole('button',{name:`Import ${direction} reference PNG`}).click();
};
async function parameters(page,node) {
  await node.getByRole('button',{name:'Parameters',exact:true}).click();
  const dialog=page.getByRole('dialog');
  await expect(dialog).toBeVisible();
  return dialog;
}
async function closeEditor(dialog) {
  await dialog.getByRole('button',{name:'Close',exact:true}).click();
  await expect(dialog).toBeHidden();
}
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

test('installed canvas applies version choices at once and exports what the cards show', async ({}, testInfo) => {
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
    // The welcome label names the running release, the same one the installer carries.
    const release=await app.evaluate(({app})=>app.getVersion());
    await expect(page.locator('.welcome-heading .eyebrow')).toHaveText('OFFLINE WORKSHOP · '+release);
    await page.getByRole('button',{name:'Open the DeepSeek Whale Girl sample',exact:true}).click();
    await expect(page.getByRole('heading',{name:'Character references'})).toBeVisible();
    const before=await test.step('Finish all 19 bundled clips', async()=>{
      let sample;
      // The first task has nothing to go by; once one is done, the others are timed from it, queue included. The
      // task centre stays open beside the canvas, as the batch is quick on a fast machine.
      await page.getByRole('button',{name:/^Task queue ·/}).click();
      const tasks=page.getByRole('complementary',{name:'Task queue',exact:true});
      const eta=page.getByTestId('card-eta');
      await expect(eta.first()).toBeVisible({timeout:60_000});
      await expect(tasks.getByTestId('task-progress').first()).toBeVisible();
      await expect(tasks.getByTestId('task-eta').filter({hasText:/^Starts in |^Starting soon$/}).first()).toBeVisible({timeout:120_000});
      await tasks.screenshot({path:testInfo.outputPath('task-eta.png'),animations:'disabled'});
      await expect(eta.filter({hasText:/ left · done at |^Starts in |^Starting soon$/}).first()).toBeVisible({timeout:120_000});
      await expect(page.locator('.card-running .job-bar[data-known=true]').first()).toBeVisible({timeout:60_000});
      await page.getByRole('button',{name:/^Task queue ·/}).click();
      // This is a full CPU batch on a cold Windows runner.
      await expect.poll(async()=>{
        sample=(await state(page)).project;
        return {renders:sample.renders.length,
          unfinished:sample.jobs.filter(j=>j.state!=='done').map(({label,state,detail})=>({label,state,detail}))};
      },{timeout:240_000}).toEqual({renders:19,unfinished:[]});
      return sample;
    });
    const walk=before.action_nodes.find(a=>a.common.action==='walk');
    for(const action of ['walk','run'])expect(before.sources.filter(s=>s.provenance.action===action)).toHaveLength(8);
    const south=before.sources.find(s=>s.provenance.action==='walk'&&s.direction==='S');
    const north=before.sources.find(s=>s.provenance.action==='walk'&&s.direction==='N');
    const finishId='pixel-'+walk.id;
    await jump(page,finishId);
    const panel=card(page,finishId);
    const version=panel.getByLabel('Raw version',{exact:true});
    const render=panel.getByRole('button',{name:'Finish',exact:true});
    // No confirmation step: the card follows the newest raw clip and renders it right away.
    await expect(version).toHaveValue('');
    await expect(render).toBeEnabled();
    await version.selectOption(south.id);
    await expect(version).toHaveValue(south.id);
    await version.selectOption(north.id);
    let editor=await parameters(page,panel);
    await expect(editor.getByText(/Tuning · .*N.*Take/)).toBeVisible();
    await closeEditor(editor);
    await version.selectOption(south.id);
    await expect(panel.getByLabel('Maximum edge fit error')).toHaveCount(0);
    editor=await parameters(page,panel);
    await editor.getByLabel('First frame (zero-based)').fill('2');
    await editor.getByLabel('End frame (exclusive)').fill('8');
    // Optional fields say so; a bad value is explained under the field and blocks rendering with a way back.
    await editor.locator('summary').filter({hasText:'Advanced finishing'}).first().click();
    const crop=editor.getByLabel('Square source crop',{exact:true});
    const steady=editor.getByRole('checkbox',{name:'Reduce flicker in still areas'});
    await expect(steady).not.toBeChecked();
    await steady.check();
    await expect(editor.locator('.field-need.optional').first()).toBeVisible();
    await crop.fill('1,2');
    await expect(crop).toHaveAttribute('aria-invalid','true');
    await expect(editor.locator('.field-error').first()).toContainText('x0,y0,x1,y1');
    await closeEditor(editor);
    const blocked=panel.getByTestId('render-blocked');
    await expect(blocked).toContainText('Square source crop:');
    await expect(render).toBeDisabled();
    await blocked.getByRole('button',{name:'Open parameters'}).click();
    editor=page.getByRole('dialog');
    await editor.getByLabel('Square source crop',{exact:true}).fill('');
    await closeEditor(editor);
    await expect(blocked).toHaveCount(0);
    await render.click();
    await expect.poll(async()=>(await state(page)).project.renders.length).toBe(before.renders.length+1);
    const result=(await state(page)).project.renders.find(r=>r.source===south.id&&r.version.number===2);
    expect(result).toBeTruthy();
    const older=before.renders.find(r=>r.source===south.id);
    expect(result.finishing.stabilized).toBe(true);
    expect(older.finishing.stabilized).toBeUndefined();
    const finished=panel.getByLabel('Finished version',{exact:true});
    // The finished version follows the newest render of the shown take until one is chosen.
    await expect(finished).toHaveValue('');
    await expect(finished.locator('option:checked')).toHaveText(/Finish v2/);
    await panel.getByRole('button',{name:'Enlarge preview'}).last().click();
    const dialog=page.getByRole('dialog');
    const sprite=dialog.getByRole('img',{name:'Finished sprite frame'});
    await expect.poll(()=>sprite.evaluate(img=>img.naturalWidth)).toBe(128);
    await expect(dialog.getByText(/Flicker reduced/)).toBeVisible();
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

    const output=card(page,'export');
    await jump(page,'export');
    editor=await parameters(page,output);
    await editor.getByRole('checkbox',{name:'128 × 128'}).uncheck();
    // The last size cannot be cleared; the dialog says why.
    await expect(editor.getByRole('checkbox',{name:'256 × 256'})).toBeDisabled();
    await expect(editor.getByText('At least one must stay selected.').first()).toBeVisible();
    await closeEditor(editor);
    // One row per take group, each the version its finishing card shows; leaving the north walk out skips it.
    const groups=before.renders.length;
    await output.locator('details.export-picks > summary').click();
    await expect(output.locator('.export-row')).toHaveCount(groups);
    await output.locator(`.export-row[data-group="${walk.id}/N"]`).getByRole('checkbox').uncheck();
    await expect(output.getByRole('button',{name:`Export finished versions · ${groups-1}`})).toBeEnabled();
    await pickFolder(app,folder);
    await output.getByRole('button',{name:`Export finished versions · ${groups-1}`}).click();
    await expect(page.getByRole('status').filter({hasText:'Saved to'})).toBeVisible({timeout:60_000});
    const [dir]=await readdir(folder);
    const manifest=JSON.parse(await readFile(path.join(folder,dir,'character.json'),'utf8'));
    expect(manifest.clips).toHaveLength(groups-1);
    const ids=manifest.clips.map(c=>c.id);
    expect(ids).toContain(result.id);
    expect(ids).not.toContain(older.id);
    expect(ids).not.toContain(before.renders.find(r=>r.source===north.id).id);
    const southClip=manifest.clips.find(c=>c.id===result.id);
    expect(southClip.variants.map(v=>v.size)).toEqual([256]);
    expect(southClip.variants[0].frames[0].source_index).toBe(2);
    expect(southClip.variants[0].frames[0].duration).toBe(south.frames[2].duration);
    await page.getByRole('button',{name:'Dismiss notice'}).click();

    // Choosing an older finish pins it for export at once.
    await jump(page,finishId);
    await finished.selectOption(older.id);
    await expect(output.locator(`.export-row[data-group="${walk.id}/S"]`)).toContainText('pinned');

    await page.getByRole('button',{name:/^Task queue ·/}).click();
    const tasks=page.getByRole('complementary',{name:'Task queue',exact:true});
    await expect(tasks).toHaveAttribute('data-expanded','true');
    await tasks.getByLabel('Filter tasks').selectOption('failed');
    await expect(tasks.locator('.task')).toHaveCount(0);
    await tasks.getByLabel('Filter tasks').selectOption('all');
    await tasks.locator('[data-job="'+result.id+'"]').getByRole('button',{name:'Locate task result'}).click();
    await expect(page.getByRole('dialog').getByRole('img',{name:'Finished sprite frame'})).toBeVisible();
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
    expect(saved.renders).toHaveLength(before.renders.length+1);
    expect(saved.pixel_draft[south.id]).toMatchObject({start:'2',stop:'8',stabilize:true});
    expect(saved.canvas_draft.inputs[walk.id]).toBe(south.id);
    expect(saved.canvas_draft.export_ids).toEqual([older.id]);
    expect(saved.canvas_draft.export_skip).toEqual([walk.id+'/N']);
    expect(saved.canvas_draft.export_sizes).toEqual([256]);
    await jump(page,finishId);
    await expect(card(page,finishId).getByLabel('Raw version',{exact:true})).toHaveValue(south.id);
    await expect(card(page,finishId).getByLabel('Finished version',{exact:true})).toHaveValue(older.id);
  } finally {
    await cleanupDesktop(app);
    await rm(root,{recursive:true,force:true,maxRetries:3});
  }
});

test('bundled presets, Mini rails, direction overrides and saved card layout',async({},testInfo)=>{
  const root=await mkdtemp(path.join(tmpdir(),'h3-canvas-presets-'));
  const data=path.join(root,'studio');
  await preset(data);
  let app;
  try {
    app=await launch(data);
    let page=await app.firstWindow();
    const presets=page.getByRole('button',{name:/8 views/});
    await expect(presets).toHaveCount(5);
    const previewImages=['A-Cheng','Moon Charm Girl'].map(title=>presets.filter({hasText:title}).locator('img'));
    const expectArtAboveTitle=async()=>{
      for(const button of await presets.all()){
        const image=await button.locator('img').boundingBox();
        const title=await button.locator('.preset-footer').boundingBox();
        expect(image.y+image.height).toBeLessThanOrEqual(title.y+1);
      }
    };
    await page.emulateMedia({reducedMotion:'no-preference'});
    for(const image of previewImages) await expect.poll(()=>image.evaluate(e=>e.naturalWidth)).toBe(128);
    await expectArtAboveTitle();
    await page.emulateMedia({reducedMotion:'reduce'});
    for(const image of previewImages) await expect.poll(()=>image.evaluate(e=>e.naturalWidth)).toBeGreaterThan(300);
    await expectArtAboveTitle();
    for(const [id,title] of [['acheng','A-Cheng'],['moon','Moon Charm Girl'],['deepseek','DeepSeek Whale Girl']]){
      const dest=path.join(root,id);
      await mkdir(dest);
      await pickFolder(app,dest);
      if(id!=='acheng') await page.getByRole('button',{name:'New project',exact:true}).click();
      await page.getByLabel('Motion template',{exact:true}).selectOption('original');
      await page.getByRole('button',{name:new RegExp(title+' .*8 views')}).click();
      await expect.poll(async()=>(await state(page)).project?.preset).toBe(id);
      const snapshot=(await state(page)).project;
      expect(Object.keys(snapshot.masters)).toHaveLength(8);
      expect(snapshot.identity).toBeTruthy();
      // Cards use the recommended seed of each direction; Moon's run NE is the one catalogued exception.
      expect(snapshot.action_nodes.slice(0,2).map(n=>[n.common.action,n.directions.length,n.common.seed,n.overrides]))
        .toEqual([['walk',8,'',{}],['run',8,'',id==='moon'?{NE:{seed:'44'}}:{}]]);
      expect(snapshot.action_nodes[2].directions).toEqual([id==='moon'?'SW':'S']);
    }
    await page.locator('.flow-tools').getByRole('button',{name:'Add motion',exact:true}).click();
    await page.getByRole('dialog').getByRole('button',{name:'Run',exact:true}).click();
    await page.keyboard.press('Control+s');
    const runningNode=async()=>(await state(page)).project.action_nodes.filter(node=>node.common.action==='run').at(-1);
    await expect.poll(runningNode).toMatchObject({name:'Run',common:{steps:40,frames:56,seed:'41'},prompt_layer:{},overrides:{}});
    const running=await runningNode();
    expect(running.directions).toHaveLength(8);
    expect((await state(page)).project.canvas_draft.recipes[running.id].edge).toBe('0.08');
    await jump(page,'design');
    const design=card(page,'design');
    await expect(design.getByRole('button',{name:'View full design sheet'})).toBeVisible();
    await design.getByRole('button',{name:'View full design sheet'}).click();
    await expect(page.getByRole('dialog')).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(page.getByRole('dialog')).toBeHidden();
    await expect(page.locator('.canvas-rail[data-expanded=false]')).toHaveCount(2);
    await expect(page.getByLabel('Jump to card').locator('option').filter({hasText:/^(Eat white rice|Wear a steel basin) · /})).toHaveCount(2);
    // Windows runners clamp the window to their 1024 px screen; the rails must still resize there.
    await app.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows()[0].setSize(1040,740));
    await expect.poll(()=>page.evaluate(()=>innerWidth)).toBeLessThanOrEqual(1040);
    const assets=page.getByRole('complementary',{name:'Assets',exact:true});
    await assets.getByRole('button',{name:'Assets',exact:true}).click();
    const grip=assets.getByRole('separator',{name:'Resize Assets panel'});
    await expect(assets).toHaveAttribute('data-expanded','true');
    // Expanded rails keep their own width; content in the canvas must not squeeze them below the minimum.
    await expect.poll(async()=>(await assets.boundingBox()).width).toBeGreaterThanOrEqual(192);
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
    const original=await parameters(page,motion);
    await original.getByRole('button',{name:'Duplicate',exact:true}).click();
    await expect(original).toBeHidden();
    const position=(await page.getByLabel('Jump to card').locator('option').evaluateAll(options=>options.map(o=>o.value)))
      .find(value=>/^r-/.test(value)&&!prior.action_nodes.some(a=>a.id===value));
    expect(position).toBeTruthy();
    await jump(page,position);
    const copy=card(page,position);
    await copy.getByLabel('Direction to edit or generate').selectOption('N');
    await expect(copy.getByLabel('Sampling steps',{exact:true})).toHaveCount(0);
    const settings=await parameters(page,copy);
    await settings.getByLabel('Motion name').fill('步态测试');
    await expect(settings.getByLabel(/seed · N/)).toHaveCount(0);
    await expect(settings.getByLabel('Sampling steps',{exact:true})).toHaveValue('40');
    await settings.getByLabel('Sampling steps',{exact:true}).fill('41');
    await closeEditor(settings);
    await copy.getByRole('button',{name:'Prompt',exact:true}).click();
    const prompt=page.getByRole('dialog');
    await expect(prompt.getByRole('button',{name:/^N(?: |$)/})).toHaveAttribute('aria-pressed','true');
    await prompt.locator('section').filter({hasText:'Direction note · North'}).getByRole('button',{name:'Rewrite'}).click();
    await prompt.getByLabel('Direction note · North',{exact:true}).fill('背对镜头，自然迈步。');
    await prompt.getByLabel('Seed for N',{exact:true}).fill('20261202');
    await closeEditor(prompt);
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
    await expect(card(page,position).getByRole('heading',{name:'步态测试'})).toBeVisible();
    expect(saved.action_nodes.find(n=>n.id===position).common.steps).toBe(41);
    expect(saved.action_nodes.find(n=>n.id===position).overrides).toEqual({
      N:{seed:'20261202',prompt_layer:{direction_detail:'背对镜头，自然迈步。'}}
    });
    expect(saved.canvas_positions[position]).toEqual(layout);
  } finally {
    await cleanupDesktop(app);
    await rm(root,{recursive:true,force:true,maxRetries:3});
  }
});

test('prompt layers stay synchronized without moving the canvas or leaking into independent actions',async({},testInfo)=>{
  const root=await mkdtemp(path.join(tmpdir(),'h3-prompt-layers-'));
  const data=path.join(root,'studio');
  const target=path.join(root,'project');
  await mkdir(target);
  await preset(data);
  let app;
  try {
    app=await launch(data);
    let page=await app.firstWindow();
    await page.emulateMedia({reducedMotion:'reduce'});
    await pickFolder(app,target);
    await page.getByRole('button',{name:/A-Cheng .*8 views/}).click();
    const design=card(page,'design');
    // The character layer has one entry point: the traits on the reference card.
    await expect(design.getByRole('button',{name:'Global prompt',exact:true})).toHaveCount(0);
    await design.getByText('Character traits (shared by all motions)',{exact:true}).click();
    await design.getByLabel('Character traits',{exact:true}).fill('始终保留靛蓝外套的描边。');
    const snapshot=(await state(page)).project;
    const walk=snapshot.action_nodes.find(row=>row.common.action==='walk');
    const idle=snapshot.action_nodes.find(row=>row.common.action==='idle-breathe');
    await jump(page,walk.id);
    const viewport=()=>page.locator('.react-flow__viewport').evaluate(node=>node.style.transform);
    const view=await viewport();
    const trigger=card(page,walk.id).getByRole('button',{name:'Prompt',exact:true});
    await trigger.click();
    let dialog=page.getByRole('dialog');
    expect((await dialog.boundingBox()).width).toBeGreaterThan(650);
    await expect(dialog.locator('.prompt-traits .prompt-effective')).toHaveText('始终保留靛蓝外套的描边。');
    const actionBody='前脚落地换重，再交换支撑脚。';
    const northDetail='背面仅在髋侧露出后摆的手。';
    const motionPart=dialog.locator('section').filter({hasText:'Shared by all directions'});
    const body=dialog.getByLabel('Motion description',{exact:true});
    // Built-in text is visible before anything is rewritten.
    await expect(body).toHaveText(/两脚以很小的步幅交替/);
    await expect(motionPart.locator('.editor-tag')).toHaveText('Built-in');
    await motionPart.getByRole('button',{name:'Rewrite'}).click();
    await expect(body).toHaveValue(/两脚以很小的步幅交替/);
    await body.fill(actionBody);
    await expect(motionPart.locator('.editor-tag')).toHaveText('Rewritten');
    const chip=d=>dialog.getByRole('group',{name:'Directions'}).getByRole('button',{name:new RegExp(`^${d}(?: |$)`)});
    await chip('N').click();
    const notePart=dialog.locator('section').filter({hasText:'Direction note · North'});
    const note=dialog.getByLabel('Direction note · North',{exact:true});
    await expect(note).toHaveText(/^正背面，/);
    await notePart.getByRole('button',{name:'Rewrite'}).click();
    await note.fill(northDetail);
    // An empty card seed shows the direction's recommended seed until one is typed.
    await expect(dialog.getByLabel('Seed for N',{exact:true})).toHaveAttribute('placeholder',/^\d+ · recommended$/);
    await dialog.getByLabel('Seed for N',{exact:true}).fill('77');
    await expect(chip('N')).toHaveAccessibleName(/Changed for this direction/);
    await dialog.locator('summary').filter({hasText:'Prompt sent to H3'}).click();
    const submitted=dialog.getByLabel('Prompt sent to H3',{exact:true});
    await expect(submitted).toHaveValue(new RegExp(actionBody+'[\\s\\S]*'+northDetail));
    expect(await submitted.inputValue()).not.toContain('direction_detail:');
    await chip('S').click();
    await expect(submitted).toHaveValue(/向前摆的手靠近镜头/);
    expect(await submitted.inputValue()).not.toContain(northDetail);
    await expect(dialog.getByLabel('Direction note · South',{exact:true})).toHaveText(/^正面，/);
    await chip('N').click();
    await expect(submitted).toHaveValue(new RegExp(northDetail));
    await notePart.getByRole('button',{name:'Use the default'}).click();
    await expect(submitted).toHaveValue(/向前摆的手远离镜头/);
    await notePart.getByRole('button',{name:'Rewrite'}).click();
    await note.fill(northDetail);
    await expect(submitted).toHaveValue(new RegExp(northDetail));
    const exact=await submitted.inputValue();
    await dialog.getByRole('button',{name:'Copy final prompt',exact:true}).click();
    await expect.poll(async()=>(await app.evaluate(({clipboard})=>clipboard.readText())).replaceAll('\r\n','\n')).toBe(exact);
    // RAW stays available under Advanced, for the motion level or one direction.
    await dialog.locator('summary').filter({hasText:'Advanced'}).click();
    const raw=dialog.getByLabel('RAW layer text');
    await expect(raw).toHaveValue(new RegExp(actionBody));
    expect(await raw.inputValue()).not.toContain('靛蓝外套');
    await raw.fill('detailed_description:\n'+actionBody+'\n\noverall_soundscape:\n步声轻。');
    for(const [text,reason] of [
      ['detailed_description:\n保留\nunknown_part:\n误拼',/not supported/],
      ['summary:\n第一段\nsummary:\n重复',/repeats/],
      ['direction_detail:\n不能写在动作层',/not supported/],
    ]){
      await raw.fill(text);
      await expect(dialog.getByRole('alert')).toHaveText(reason);
      await expect(chip('S')).toBeDisabled();
      await page.keyboard.press('Escape');
      await expect(raw).toHaveValue(text);
      if(text.includes('unknown_part')){
        await app.evaluate(({dialog: native})=>{
          globalThis.rawExitMessage='';
          native.showMessageBox=async(_,options)=>{rawExitMessage=options.message;return {response:0};};
        });
        await closeWindow(app);
        await expect.poll(()=>app.evaluate(()=>rawExitMessage)).toContain('RAW edit has an error');
        await expect(raw).toHaveValue(text);
      }
      // The banner at the top offers the same restore, so the fix is reachable with Advanced collapsed.
      await dialog.getByRole('status').getByRole('button',{name:'Restore last valid edit'}).click();
      await expect(raw).toHaveValue(/步声轻/);
    }
    await dialog.getByRole('button',{name:/^Direction note · North/}).click();
    await expect(raw).toHaveValue(new RegExp('direction_detail:\\n'+northDetail));
    await page.screenshot({path:testInfo.outputPath('prompt-direction.png'),animations:'disabled'});
    await closeEditor(dialog);
    await expect(trigger).toBeFocused();
    expect(await viewport()).toBe(view);

    await jump(page,idle.id);
    const independent=card(page,idle.id);
    await independent.getByLabel('Reference view',{exact:true}).selectOption('N');
    await expect(independent.getByLabel('Generation scope')).toHaveCount(0);
    await independent.getByRole('button',{name:'Prompt',exact:true}).click();
    dialog=page.getByRole('dialog');
    await expect(dialog.getByRole('group',{name:'Directions'})).toHaveCount(0);
    await dialog.locator('summary').filter({hasText:'Prompt sent to H3'}).click();
    const single=dialog.getByLabel('Prompt sent to H3',{exact:true});
    await expect(single).toHaveValue(/始终保留靛蓝外套的描边/);
    expect(await single.inputValue()).not.toContain(northDetail);
    expect(await single.inputValue()).not.toContain(actionBody);
    await closeEditor(dialog);
    await page.getByRole('button',{name:'Add motion',exact:true}).click();
    await page.getByRole('dialog').getByRole('button',{name:/^Eat white rice/}).click();
    await page.keyboard.press('Control+s');
    await expect.poll(async()=>(await state(page)).project.action_nodes.length).toBe(snapshot.action_nodes.length+1);
    const saved=(await state(page)).project;
    expect(saved.global_prompt.retention_analysis).toBe('始终保留靛蓝外套的描边。');
    expect(saved.action_nodes[0].overrides.N).toEqual({seed:'77',prompt_layer:{direction_detail:northDetail}});
    expect(saved.action_nodes[0].prompt_layer).toEqual({detailed_description:actionBody,overall_soundscape:'步声轻。'});
    expect(saved.action_nodes.find(row=>row.id===idle.id).directions).toEqual(['N']);
    expect(saved.action_nodes.at(-1)).toMatchObject({directions:['SE'],common:{frames:107,steps:40,fps:12}});
    const oversized=await page.evaluate(project=>window.studio.call('project.save',{project,text:'x'.repeat(4*1024*1024)}),saved.id);
    expect(oversized).toMatchObject({ok:false,issue:{key:'error.requestTooLarge'}});
    expect((await state(page)).project.id).toBe(saved.id);
    await closeSavedDesktop(app,page);
    app=await launch(data);
    page=await app.firstWindow();
    await expect(card(page,'design')).toBeVisible();
    const reopened=(await state(page)).project;
    expect(reopened.global_prompt).toEqual(saved.global_prompt);
    expect(reopened.action_nodes).toEqual(saved.action_nodes);
  } finally {
    await cleanupDesktop(app);
    await rm(root,{recursive:true,force:true,maxRetries:3});
  }
});

test('processes, previews and exports a native 64 px sprite without changing the legacy default',async()=>{
  const root=await mkdtemp(path.join(tmpdir(),'h3-canvas-64-'));
  const data=path.join(root,'studio');
  const target=path.join(root,'project');
  const folder=path.join(root,'exports');
  await mkdir(target);
  await mkdir(folder);
  await preset(data);
  let app;
  try {
    app=await launch(data);
    const page=await app.firstWindow();
    await pickFolder(app,target);
    await page.getByLabel('Motion template',{exact:true}).selectOption('original');
    await page.getByRole('button',{name:'New project (your own character)'}).click();
    await expect(card(page,'design')).toBeVisible();
    const files=['000','001'].map(i=>fileURLToPath(new URL('./fixtures/walk-S/'+i+'.png',import.meta.url)));
    await picks(app,files);
    await page.getByRole('button',{name:'Import original PNG frames',exact:true}).click();
    await page.getByRole('dialog').getByRole('button',{name:'Choose ordered PNG files'}).click();
    await expect.poll(async()=>(await state(page)).project.sources.length).toBe(1);
    const source=(await state(page)).project.sources[0];
    const finishId='pixel-'+source.id;
    const panel=card(page,finishId);
    await jump(page,finishId);
    // "?" explains the step on hover and on keyboard focus, and names it for screen readers.
    const help=panel.getByRole('button',{name:'What Finish does'});
    // The canvas may still be gliding to the card, so hover again until the pointer rests on it.
    await expect(async()=>{
      await help.hover();
      await expect(page.getByRole('tooltip')).toContainText('Removes the background',{timeout:1000});
    }).toPass();
    // Radix keeps it open while the pointer heads for it, so leave in a few steps.
    await page.mouse.move(0,0,{steps:5});
    await expect(page.getByRole('tooltip')).toHaveCount(0);
    await help.focus();
    await expect(page.getByRole('tooltip')).toContainText('new finished version');
    await page.keyboard.press('Escape');
    await expect(page.getByRole('tooltip')).toHaveCount(0);
    // People click a "?" too; that opens it instead of closing it.
    await help.click();
    await expect(page.getByRole('tooltip')).toContainText('Removes the background');
    await page.keyboard.press('Escape');
    await panel.getByRole('button',{name:'Finish',exact:true}).click();
    await expect.poll(async()=>(await state(page)).project.renders.length).toBe(1);
    const [old]=(await state(page)).project.renders;
    expect(old.variants.map(v=>v.size)).toEqual([128,256]);

    await jump(page,'export');
    const output=card(page,'export');
    let editor=await parameters(page,output);
    const exportAt64=editor.getByRole('checkbox',{name:'64 × 64'});
    const uncheckedFill=await exportAt64.evaluate(element=>getComputedStyle(element).backgroundColor);
    await exportAt64.check();
    await expect(exportAt64).not.toHaveCSS('background-color',uncheckedFill,{timeout:1500});
    await editor.getByRole('checkbox',{name:'128 × 128'}).uncheck();
    await editor.getByRole('checkbox',{name:'256 × 256'}).uncheck();
    await closeEditor(editor);
    // The disabled button says why, and the fix opens the export parameters.
    await expect(output.getByTestId('export-blocked')).toContainText(/There is no 64 × 64 version of .*Reprocess it at 64 × 64/);
    await expect(output.getByRole('button',{name:'Export finished versions · 1'})).toBeDisabled();
    await output.getByTestId('export-blocked').getByRole('button',{name:'Open parameters'}).click();
    await closeEditor(page.getByRole('dialog'));

    await jump(page,finishId);
    editor=await parameters(page,panel);
    const sizes=editor.getByRole('group',{name:'Pixel output sizes'});
    await sizes.getByRole('checkbox',{name:'64 × 64'}).check();
    await sizes.getByRole('checkbox',{name:'128 × 128'}).uncheck();
    await sizes.getByRole('checkbox',{name:'256 × 256'}).uncheck();
    await closeEditor(editor);
    await panel.getByRole('button',{name:'Finish',exact:true}).click();
    await expect.poll(async()=>(await state(page)).project.renders.length).toBe(2);
    const newRender=(await state(page)).project.renders.find(r=>r.id!==old.id);
    expect(newRender.variants.map(v=>v.size)).toEqual([64]);
    await panel.getByRole('button',{name:'Enlarge preview'}).last().click();
    const preview=page.getByRole('dialog');
    const sprite=preview.getByRole('img',{name:'Finished sprite frame'});
    await expect.poll(()=>sprite.evaluate(img=>[img.naturalWidth,img.naturalHeight])).toEqual([64,64]);
    await page.keyboard.press('Escape');
    await expect(preview).toBeHidden();

    await jump(page,'export');
    await expect(output.getByTestId('export-blocked')).toHaveCount(0);
    await pickFolder(app,folder);
    await output.getByRole('button',{name:'Export finished versions · 1'}).click();
    await expect(page.getByRole('status').filter({hasText:'Saved to'})).toBeVisible();
    const [bundle]=await readdir(folder);
    const payload=JSON.parse(await readFile(path.join(folder,bundle,'character.json'),'utf8'));
    const [variant]=payload.clips[0].variants;
    expect(payload.sizes).toEqual([64]);
    expect(variant.pivot).toEqual([32,60]);
    expect(variant.durations_ms).toEqual([42,41]);
    expect(variant.preview).toMatch(/\/64\/preview\.webp$/);
    const first=await readFile(path.join(folder,bundle,variant.frames[0].path));
    expect([first.readUInt32BE(16),first.readUInt32BE(20),first[25]]).toEqual([64,64,6]);
    expect((await state(page)).project.jobs.some(job=>job.kind==='h3')).toBe(false);

    // A size the version was not processed at is stopped before export; following the versions exports 64.
    editor=await parameters(page,output);
    await editor.getByRole('checkbox',{name:'128 × 128'}).check();
    await closeEditor(editor);
    await expect(output.getByTestId('export-blocked')).toContainText(/There is no 128 × 128 version of/);
    await expect(output.getByRole('button',{name:'Export finished versions · 1'})).toBeDisabled();
    editor=await parameters(page,output);
    await editor.getByRole('button',{name:'Follow the chosen versions'}).click();
    await expect(editor.getByTestId('export-sizes-follow')).toBeVisible();
    await expect(editor.getByRole('checkbox',{name:'64 × 64'})).toBeChecked();
    await expect(editor.getByRole('checkbox',{name:'128 × 128'})).not.toBeChecked();
    await closeEditor(editor);
    await expect.poll(async()=>'export_sizes' in (await state(page)).project.canvas_draft).toBe(false);
    await expect(output.getByTestId('export-blocked')).toHaveCount(0);
    await output.getByRole('button',{name:'Export finished versions · 1'}).click();
    const bundles=async()=>(await readdir(folder)).filter(name=>!name.startsWith('.'));
    await expect.poll(async()=>(await bundles()).length).toBe(2);
    const second=(await bundles()).find(name=>name!==bundle);
    expect(JSON.parse(await readFile(path.join(folder,second,'character.json'),'utf8')).sizes).toEqual([64]);

    // The original size adds the frames before pixel processing, cut to the default square crop at full resolution.
    editor=await parameters(page,output);
    await editor.getByRole('checkbox',{name:/Original size \(crop area\)/}).check();
    await closeEditor(editor);
    await expect(output.getByText('Original size',{exact:true})).toBeVisible();
    expect(await page.evaluate(()=>JSON.parse(localStorage.getItem('h3.export.options')).original)).toBe(true);
    await output.getByRole('button',{name:'Export finished versions · 1'}).click();
    await expect.poll(async()=>(await bundles()).length).toBe(3);
    const third=(await bundles()).find(name=>name!==bundle&&name!==second);
    const withOriginal=JSON.parse(await readFile(path.join(folder,third,'character.json'),'utf8'));
    const side=Math.min(...source.size);
    expect(withOriginal.original).toBe(true);
    expect(withOriginal.clips[0].original.size).toEqual([side,side]);
    expect(withOriginal.clips[0].original.durations_ms).toEqual([42,41]);
    const big=await readFile(path.join(folder,third,withOriginal.clips[0].original.frames[0].path));
    expect([big.readUInt32BE(16),big.readUInt32BE(20)]).toEqual([side,side]);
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
    await page.getByLabel('Motion template',{exact:true}).selectOption('original');
    await page.getByRole('button',{name:'New project (your own character)'}).click();
    await expect(card(page,'design')).toBeVisible();
    const walk=(await state(page)).project.action_nodes[0];
    const motion=card(page,walk.id);
    // The whole flow shows from the start: the reference card is next, every later card waits, greyed out.
    await expect(card(page,'design')).toHaveAttribute('data-current','true');
    await expect(card(page,'design').getByTestId('card-next')).toHaveText('Next step');
    await expect(motion).toHaveAttribute('data-state','waiting');
    await expect(motion.getByTestId('card-waiting')).toContainText('Finish “Character references” first');
    for(const id of ['pixel-'+walk.id,'export'])await expect(card(page,id)).toHaveAttribute('data-state','waiting');
    await expect(card(page,'postprocess')).toHaveAttribute('data-state','off');
    await expect(page.getByRole('complementary',{name:'Next step'}).getByRole('status')).toHaveText('Add at least one direction image in the reference card.');
    // Add motion stays clickable and explains what unlocks it; the fix closes the dialog and shows the card.
    await page.locator('.flow-tools').getByRole('button',{name:'Add motion',exact:true}).click();
    const adding=page.getByRole('dialog');
    await expect(adding.getByTestId('add-motion-blocked')).toContainText('Add a direction reference');
    await adding.getByRole('button',{name:'Go to the reference card'}).click();
    await expect(adding).toBeHidden();

    const files=['000','001'].map(i=>fileURLToPath(new URL('./fixtures/walk-S/'+i+'.png',import.meta.url)));
    await picks(app,files);
    await page.getByRole('button',{name:'Import original PNG frames',exact:true}).click();
    await page.getByRole('dialog').getByRole('button',{name:'Choose ordered PNG files'}).click();
    await expect.poll(async()=>(await state(page)).project.sources.length).toBe(1);
    const imported=(await state(page)).project.sources[0];
    const external='pixel-'+imported.id;
    await jump(page,external);
    await expect(card(page,external)).toHaveAttribute('data-state','todo');
    await card(page,external).getByRole('button',{name:'Finish',exact:true}).click();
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
    await card(page,second).getByRole('button',{name:'Finish',exact:true}).click();
    await expect.poll(async()=>(await state(page)).project.renders.length).toBe(2);
    await jump(page,'export');
    const output=card(page,'export');
    await output.locator('details.export-picks > summary').click();
    await expect(output.locator('.export-row')).toHaveCount(2);
    await expect(output.locator('.export-row').getByRole('checkbox',{checked:true})).toHaveCount(2);
    const exporting=await parameters(page,output);
    await exporting.getByRole('checkbox',{name:'256 × 256'}).uncheck();
    await closeEditor(exporting);
    const folder=path.join(root,'128-only');
    await mkdir(folder);
    await pickFolder(app,folder);
    await output.getByRole('button',{name:'Export finished versions · 2'}).click();
    await expect(page.getByRole('status').filter({hasText:'Saved to'})).toBeVisible();
    const [bundle]=await readdir(folder);
    const payload=JSON.parse(await readFile(path.join(folder,bundle,'character.json'),'utf8'));
    expect(payload.clips.map(clip=>clip.variants.map(v=>v.size))).toEqual([[128],[128]]);
    await page.getByRole('button',{name:'Dismiss notice'}).click();

    await jump(page,'design');
    const mount=await motion.elementHandle();
    await pickFolder(app,fileURLToPath(new URL('../../examples/presets/acheng/N.png',import.meta.url)));
    await importDirection(page,'N','North');
    await expect(viewer(page).getByRole('img',{name:'N · North'})).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(motion).toHaveAttribute('data-state','todo');
    await expect(card(page,'design')).toHaveAttribute('data-state','done');
    expect(await motion.evaluate((node,prior)=>node===prior,mount)).toBe(true);
    await expect(motion.getByLabel('Direction to edit or generate')).toHaveValue('N');
    // No raw clip yet: the finishing card waits for the motion, but its recipe can be prepared.
    await expect(card(page,'pixel-'+walk.id)).toHaveAttribute('data-state','waiting');
    await jump(page,'pixel-'+walk.id);
    const recipe=card(page,'pixel-'+walk.id);
    const finishing=await parameters(page,recipe);
    await finishing.locator('summary').filter({hasText:'Advanced finishing'}).click();
    await finishing.getByLabel('Keep motion in regions (JSON)').fill('{}');
    await finishing.getByLabel('Keep motion in regions (JSON)').fill('');
    await closeEditor(finishing);
    await expect(recipe).toHaveAttribute('data-state','waiting');
    await jump(page,walk.id);
    const walking=await parameters(page,motion);
    await walking.locator('.motion-directions button[title="South"]').click();
    await closeEditor(walking);
    await motion.getByLabel('Generation scope').selectOption('all');
    await expect(motion.getByText('Direction references missing: S',{exact:true})).toBeVisible();
    await motion.getByLabel('Direction to edit or generate').selectOption('N');
    await motion.getByLabel('Generation scope').selectOption('one');
    await expect(motion.getByText('Direction references missing: S',{exact:true})).toHaveCount(0);
    await expect(card(page,'export')).toHaveAttribute('data-state','todo');
    await page.screenshot({path:testInfo.outputPath('canvas-progressive.png'),animations:'disabled'});
    // Removing asks first; declining keeps the card.
    await page.evaluate(()=>{window.asked=[];window.answer=false;window.confirm=message=>{window.asked.push(message);return window.answer;};});
    const removing=await parameters(page,motion);
    await removing.getByRole('button',{name:'Remove motion node',exact:true}).click();
    await expect(motion).toHaveCount(1);
    await expect(removing).toBeVisible();
    expect(await page.evaluate(()=>window.asked)).toEqual(['Remove the motion “Walk”?']);
    await page.evaluate(()=>{window.answer=true;});
    await removing.getByRole('button',{name:'Remove motion node',exact:true}).click();
    await expect(motion).toHaveCount(0);
    await page.locator('.flow-tools').getByRole('button',{name:'Add motion',exact:true}).click();
    await page.getByRole('dialog').getByRole('button',{name:'Custom motion',exact:true}).click();
    const custom=page.locator('[data-card][data-kind=motion]').filter({has:page.getByRole('heading',{name:'Custom motion',exact:true})});
    await expect(custom).toBeVisible();
    // The card's own ⋯ menu removes it too, without opening the parameters.
    const added=card(page,await custom.getAttribute('data-card'));  // the open menu hides the card's heading
    await added.locator('.canvas-card-header h2').click();
    await expect(added).toHaveAttribute('data-selected','true');
    const placed=await added.boundingBox();
    await custom.getByRole('button',{name:'More actions for Custom motion'}).click();
    // Moving through the menu with the keys must not move the (selected) card on the canvas.
    await page.keyboard.press('ArrowDown');
    await page.keyboard.press('ArrowDown');
    expect(await added.boundingBox()).toEqual(placed);
    await page.getByRole('menuitem',{name:'Remove motion node'}).click();
    await expect(custom).toHaveCount(0);
    expect(await page.evaluate(()=>window.asked.at(-1))).toBe('Remove the motion “Custom motion”?');
    await page.locator('.flow-tools').getByRole('button',{name:'Add motion',exact:true}).click();
    await page.getByRole('dialog').getByRole('button',{name:'Walk',exact:true}).click();
    await expect(page.getByRole('heading',{name:'Walk',exact:true})).toBeVisible();
  } finally {
    await cleanupDesktop(app);
    await rm(root,{recursive:true,force:true,maxRetries:3});
  }
});

test('removed versions, clips, images and task records leave the lists and can come back',async({},testInfo)=>{
  const root=await mkdtemp(path.join(tmpdir(),'h3-removal-'));
  const data=path.join(root,'studio');
  const target=path.join(root,'project');
  await mkdir(target);
  await preset(data);
  let app;
  try {
    app=await launch(data);
    const page=await app.firstWindow();
    const errors=[];
    page.on('pageerror',error=>errors.push(String(error)));
    await pickFolder(app,target);
    await page.getByLabel('Motion template',{exact:true}).selectOption('original');
    await page.getByRole('button',{name:'New project (your own character)'}).click();
    await expect(card(page,'design')).toBeVisible();
    await page.evaluate(()=>{window.asked=[];window.confirm=message=>{window.asked.push(message);return true;};});
    const asked=()=>page.evaluate(()=>window.asked.at(-1));
    const files=['000','001'].map(i=>fileURLToPath(new URL('./fixtures/walk-S/'+i+'.png',import.meta.url)));
    await picks(app,files);
    const imported=[];
    for(const count of [1,2]){
      await page.getByRole('button',{name:'Import original PNG frames',exact:true}).click();
      await page.getByRole('dialog').getByRole('button',{name:'Choose ordered PNG files'}).click();
      await expect.poll(async()=>(await state(page)).project.sources.length).toBe(count);
      const source=(await state(page)).project.sources.find(s=>!imported.includes(s.id));
      imported.push(source.id);
      await jump(page,'pixel-'+source.id);
      await card(page,'pixel-'+source.id).getByRole('button',{name:'Finish',exact:true}).click();
      await expect.poll(async()=>(await state(page)).project.renders.length).toBe(count);
    }
    const [first,second]=imported;
    const panel=card(page,'pixel-'+first);
    const output=card(page,'export');
    const kept=(await state(page)).project.renders.find(r=>r.source===first);

    await test.step('A cancelled run is not done and export says which version it falls back to',async()=>{
      await page.getByRole('button',{name:/^Task queue ·/}).click();
      const tasks=page.getByRole('complementary',{name:'Task queue',exact:true});
      await tasks.getByRole('button',{name:'Pause dispatch'}).click();
      await jump(page,'pixel-'+first);
      await panel.getByRole('button',{name:'Finish',exact:true}).click();
      await expect.poll(async()=>(await state(page)).project.jobs.filter(j=>j.state==='queued').length).toBe(1);
      const queued=(await state(page)).project.jobs.find(j=>j.state==='queued');
      await tasks.locator(`[data-job="${queued.id}"]`).getByRole('button',{name:'Cancel',exact:true}).click();
      await expect(panel).toHaveAttribute('data-state','todo');
      await expect(panel.getByTestId('pixel-unfinished')).toContainText('did not finish');
      await jump(page,'export');
      await output.locator('details.export-picks > summary').click();
      await expect(output.locator(`.export-row[data-group="${first}"]`).getByTestId('export-stale'))
        .toHaveText('Newest processing was cancelled; Finish v1 will be exported');
      await expect(output.getByTestId('export-stale-summary')).toContainText('for 1 of the included clips');
      await expect(output.getByRole('button',{name:'Export finished versions · 2'})).toBeEnabled();
      await page.screenshot({path:testInfo.outputPath('export-stale.png'),animations:'disabled'});
      // Removing that record keeps the older version as the result.
      await tasks.locator(`[data-job="${queued.id}"]`).getByRole('button',{name:'Remove record'}).click();
      await expect(tasks.locator(`[data-job="${queued.id}"]`)).toHaveCount(0);
      await expect(panel).toHaveAttribute('data-state','done');
      await expect(output.getByTestId('export-stale')).toHaveCount(0);
      await tasks.getByRole('button',{name:'Resume dispatch'}).click();
      await tasks.getByRole('button',{name:'Clear finished'}).click();
      expect(await asked()).toBe('Clear 2 finished task records? Clips and versions they made are not affected.');
      await expect(tasks.getByText('No tasks in this project.')).toBeVisible();
      await expect(tasks.getByRole('button',{name:'Clear finished'})).toBeDisabled();
      expect((await state(page)).project.renders).toHaveLength(2);
      await page.getByRole('button',{name:/^Task queue ·/}).click();
    });

    await test.step('A task whose result is unknown can be abandoned or removed',async()=>{
      await page.getByRole('button',{name:/^Task queue ·/}).click();
      const tasks=page.getByRole('complementary',{name:'Task queue',exact:true});
      await tasks.getByRole('button',{name:'Pause dispatch'}).click();
      const lost=[];
      for(const _ of [1,2]){
        await jump(page,'pixel-'+first);
        await panel.getByRole('button',{name:'Finish',exact:true}).click();
        await expect.poll(async()=>(await state(page)).project.jobs.filter(j=>j.state==='queued').length).toBe(1);
        const job=(await state(page)).project.jobs.find(j=>j.state==='queued');
        setJobState((await state(page)).project.root,job.id,'unknown','Cannot find the original ComfyUI instance.');
        await expect(tasks.locator(`[data-job="${job.id}"]`)).toContainText('Result unknown');
        lost.push(job.id);
      }
      const [abandoned,removed]=lost.map(id=>tasks.locator(`[data-job="${id}"]`));
      await expect(page.getByRole('button',{name:/^Task queue ·/})).toHaveAccessibleName(/Result unknown 2/);
      await expect(abandoned.getByRole('button',{name:'Cancel',exact:true})).toHaveCount(0);
      await abandoned.getByRole('button',{name:'Abandon'}).click();
      await expect(abandoned).toContainText('Cancelled');
      await expect(abandoned.getByRole('button',{name:'Retry with the same settings'})).toBeVisible();
      await page.screenshot({path:testInfo.outputPath('unknown-task.png'),animations:'disabled'});
      await removed.getByRole('button',{name:'Remove record'}).click();
      await expect(removed).toHaveCount(0);
      await expect(page.getByRole('button',{name:/^Task queue ·/})).not.toHaveAccessibleName(/Result unknown/);
      await expect(panel.getByTestId('card-running')).toHaveCount(0);
      await tasks.getByRole('button',{name:'Clear finished'}).click();
      await expect(tasks.getByText('No tasks in this project.')).toBeVisible();
      await expect(panel).toHaveAttribute('data-state','done');
      await tasks.getByRole('button',{name:'Resume dispatch'}).click();
      await page.getByRole('button',{name:/^Task queue ·/}).click();
    });

    await test.step('Removed versions and clips leave the cards and export, and come back',async()=>{
      await jump(page,'pixel-'+first);
      await panel.getByRole('button',{name:'Remove this finished version'}).click();
      const removal=page.getByTestId('removal-dialog');
      await expect(removal).toContainText(/Remove “.*Finish v1”\?\s*The files stay in the project/);
      await page.screenshot({path:testInfo.outputPath('removal-dialog.png'),animations:'disabled'});
      await removal.getByRole('button',{name:'Remove',exact:true}).click();
      await expect(panel.getByLabel('Finished version',{exact:true})).toHaveCount(0);
      await expect(output.locator('.export-row')).toHaveCount(1);
      await jump(page,'export');
      await output.locator(`.export-row[data-group="${second}"]`).getByRole('button',{name:/^Remove from the project/}).click();
      await expect(removal).toContainText(/Remove all 1 raw versions of “.*” and their finished versions\? The card goes away\./);
      await removal.getByRole('button',{name:'Remove',exact:true}).click();
      await expect(card(page,'pixel-'+second)).toHaveCount(0);
      await expect(output.locator('.export-row')).toHaveCount(0);
      const removed=page.getByTestId('removed-open');
      await expect(removed).toHaveText('Removed · 2');
      await removed.click();
      const dialog=page.getByRole('dialog');
      await expect(dialog.locator('[data-removed]')).toHaveCount(2);
      await expect(dialog.locator(`[data-removed="${second}"]`)).toContainText('with 1 finished versions');
      await page.screenshot({path:testInfo.outputPath('removed-dialog.png'),animations:'disabled'});
      await dialog.locator(`[data-removed="${second}"]`).getByRole('button',{name:/^Restore · /}).click();
      await dialog.locator(`[data-removed="${kept.id}"]`).getByRole('button',{name:/^Restore · /}).click();
      await expect(dialog).toBeHidden();
      await expect(removed).toHaveCount(0);
      await expect(card(page,'pixel-'+second)).toHaveCount(1);
      await expect(panel.getByLabel('Finished version',{exact:true})).toHaveCount(1);
      // A clip without a motion card is removed from its finishing card's menu.
      await jump(page,'pixel-'+second);
      await card(page,'pixel-'+second).getByRole('button',{name:/^More actions for/}).click();
      await page.getByRole('menuitem',{name:'Remove these clips'}).click();
      await removal.getByRole('button',{name:'Remove',exact:true}).click();
      await expect(card(page,'pixel-'+second)).toHaveCount(0);
      expect((await state(page)).project.removed.map(row=>row.id)).toEqual([second]);
    });

    await test.step('Previews can fill the app window and fit their frames',async()=>{
      await jump(page,'pixel-'+first);
      await panel.getByRole('button',{name:'Enlarge preview'}).last().click();
      const dialog=page.getByRole('dialog');
      const viewport=page.viewportSize()??await page.evaluate(()=>({width:innerWidth,height:innerHeight}));
      await dialog.getByRole('button',{name:'Fill the window'}).click();
      await expect.poll(async()=>(await dialog.boundingBox()).width).toBeGreaterThan(viewport.width-30);
      const screen=dialog.locator('.pixel-screen').first();
      const before=(await screen.boundingBox()).width;
      await dialog.getByLabel('Preview magnification').selectOption('fit');
      await expect.poll(async()=>(await screen.boundingBox()).width).toBeGreaterThan(before);
      const scroller=await dialog.locator('.preview-scroll').boundingBox();
      for(const frame of await dialog.locator('.pixel-screen').all()){
        const box=await frame.boundingBox();
        expect(box.x+box.width).toBeLessThanOrEqual(scroller.x+scroller.width+1);
        expect(box.y+box.height).toBeLessThanOrEqual(scroller.y+scroller.height+1);
      }
      await page.screenshot({path:testInfo.outputPath('preview-fit.png'),animations:'disabled'});
      await page.keyboard.press('Escape');
      await expect(dialog).toBeHidden();
      // The choice is remembered for the next preview.
      await panel.getByRole('button',{name:'Enlarge preview'}).last().click();
      await expect(dialog.getByRole('button',{name:'Restore size'})).toHaveAttribute('aria-pressed','true');
      await dialog.getByRole('button',{name:'Restore size'}).click();
      await expect.poll(async()=>(await dialog.boundingBox()).width).toBeLessThan(viewport.width-30);
      await page.keyboard.press('Escape');
    });

    await test.step('Imported reference images can be removed once nothing uses them',async()=>{
      await jump(page,'design');
      await pickFolder(app,fileURLToPath(new URL('../../examples/presets/acheng/N.png',import.meta.url)));
      await importDirection(page,'N','North');
      const view=viewer(page);
      await expect(view.getByRole('img',{name:'N · North'})).toBeVisible();
      await view.getByRole('button',{name:'Fill the window'}).click();
      const viewport=await page.evaluate(()=>({width:innerWidth,height:innerHeight}));
      await expect.poll(async()=>(await view.boundingBox()).height).toBeGreaterThan(viewport.height-30);
      await view.locator('.imported-images summary').click();
      await expect(view.locator('.imported-images li')).toHaveCount(1);
      await expect(view.locator('.imported-images li')).toContainText('In use by the design, a direction or a motion');
      await expect(view.locator('.imported-images li').getByRole('button',{name:/^Remove image/})).toHaveCount(0);
      await pickFolder(app,fileURLToPath(new URL('../../examples/presets/acheng/S.png',import.meta.url)));
      await view.getByRole('button',{name:'Replace N reference…'}).click();
      await expect(view.locator('.imported-images li')).toHaveCount(2);
      const unused=view.locator('.imported-images li').filter({has:page.getByRole('button',{name:/^Remove image/})});
      await expect(unused).toHaveCount(1);
      await page.screenshot({path:testInfo.outputPath('reference-images.png'),animations:'disabled'});
      await unused.getByRole('button',{name:/^Remove image/}).click();
      expect(await asked()).toMatch(/^Remove the image “.*” from the lists\?/);
      await expect(view.locator('.imported-images li')).toHaveCount(1);
      await view.getByRole('button',{name:'Restore size'}).click();
      await page.keyboard.press('Escape');
      await expect(page.getByTestId('removed-open')).toHaveText('Removed · 2');
    });

    await test.step('In the smallest window the removed list and export rows still fit',async()=>{
      await app.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows()[0].setSize(1040,740));
      await expect.poll(()=>page.evaluate(()=>innerWidth)).toBeLessThanOrEqual(1040);
      await jump(page,'export');
      await expect(output).toBeInViewport();
      await page.screenshot({path:testInfo.outputPath('export-small.png'),animations:'disabled'});
      await page.getByTestId('removed-open').click();
      const dialog=page.getByRole('dialog');
      const box=await dialog.boundingBox();
      const size=await page.evaluate(()=>({width:innerWidth,height:innerHeight}));
      expect(box.x).toBeGreaterThanOrEqual(0);
      expect(box.x+box.width).toBeLessThanOrEqual(size.width);
      expect(box.y+box.height).toBeLessThanOrEqual(size.height);
      await page.screenshot({path:testInfo.outputPath('removed-small.png'),animations:'disabled'});
      await page.keyboard.press('Escape');
    });

    await test.step('Failed tasks, removed clips and a chosen version can be deleted with their files',async()=>{
      const removal=page.getByTestId('removal-dialog');
      const folder=async(id,group='runs')=>stat(path.join(target,group,id)).then(()=>true,()=>false);
      await page.getByRole('button',{name:/^Task queue ·/}).click();
      const tasks=page.getByRole('complementary',{name:'Task queue',exact:true});
      await expect(tasks.getByRole('button',{name:'Delete all failed · 0'})).toBeDisabled();
      await tasks.getByRole('button',{name:'Pause dispatch'}).click();
      await jump(page,'pixel-'+first);
      await panel.getByRole('button',{name:'Finish',exact:true}).click();
      await expect.poll(async()=>(await state(page)).project.jobs.filter(j=>j.state==='queued').length).toBe(1);
      const failed=(await state(page)).project.jobs.find(j=>j.state==='queued').id;
      await mkdir(path.join(target,'runs',failed),{recursive:true});
      await writeFile(path.join(target,'runs',failed,'log.txt'),'x'.repeat(5000));
      setJobState(target,failed,'failed','Broken');
      await expect(tasks.locator(`[data-job="${failed}"]`)).toContainText('Failed');
      await tasks.getByRole('button',{name:'Delete all failed · 1'}).click();
      await expect(removal).toContainText('Task records: 1');
      await expect(removal).toContainText('Frees about 5 KB');
      await page.screenshot({path:testInfo.outputPath('delete-failed.png'),animations:'disabled'});
      await removal.getByRole('button',{name:'Cancel'}).click();
      expect(await folder(failed)).toBe(true);
      await tasks.locator(`[data-job="${failed}"]`).getByRole('button',{name:'Delete…'}).click();
      await removal.getByRole('button',{name:'Delete permanently'}).click();
      await expect(tasks.locator(`[data-job="${failed}"]`)).toHaveCount(0);
      expect(await folder(failed)).toBe(false);
      await page.getByRole('button',{name:/^Task queue ·/}).click();

      await page.getByTestId('removed-open').click();
      await page.getByRole('button',{name:'Delete clips and versions permanently · 1…'}).click();
      await expect(removal).toContainText('Raw clips: 1');
      await expect(removal).toContainText('Finished versions: 1');
      await removal.getByRole('button',{name:'Delete permanently'}).click();
      await expect(removal).toHaveCount(0);
      await expect.poll(()=>folder(second,'assets')).toBe(false);
      await page.keyboard.press('Escape');

      await jump(page,'pixel-'+first);
      const versions=(await state(page)).project.renders.length;
      await panel.getByRole('button',{name:'Remove this finished version'}).click();
      await removal.getByRole('button',{name:'Delete permanently…'}).click();
      await removal.getByRole('button',{name:'Delete permanently',exact:true}).click();
      await expect.poll(async()=>(await state(page)).project.renders.length).toBe(versions-1);
      const {project}=await state(page);
      expect(project.sources.map(row=>row.id)).toEqual([first]);
      expect(project.removed.map(row=>row.kind)).toEqual(['image']);
    });
    expect(errors).toEqual([]);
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
    // Centre the card: in a small window the left rail can cover its Parameters button.
    await jump(page,'design');
    const reference=await parameters(page,card(page,'design'));
    await reference.getByLabel('Project name',{exact:true}).fill('同步验证 · draft');
    await closeEditor(reference);
    await page.getByRole('button',{name:'Settings',exact:true}).click();
    const dialog=page.getByRole('dialog');
    await expect(dialog.getByText('Codex · ImageGen')).toHaveCount(0);
    await dialog.getByRole('radio',{name:'Dark',exact:true}).click();
    await dialog.getByRole('radio',{name:'简体中文',exact:true}).click();
    await expect(page.locator('html')).toHaveAttribute('lang','zh-CN');
    await expect(page.locator('html')).toHaveClass(/dark/);
    await page.keyboard.press('Escape');
    await expect(page.getByTitle('同步验证 · draft',{exact:true})).toBeVisible();
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
    expect(await page.locator('.canvas-card').first().evaluate(card=>getComputedStyle(card).boxShadow)).toBe('none');
    await page.screenshot({path:testInfo.outputPath('workbench-dark-zh.png'),animations:'disabled'});
    await app.evaluate(({dialog})=>{dialog.showMessageBox=async()=>({response:2});});
    await closeWindow(app);
    await expect(page.getByTitle('同步验证 · draft',{exact:true})).toBeVisible();
    await app.evaluate(({dialog})=>{dialog.showMessageBox=async()=>({response:0});});
    const exiting=app.waitForEvent('close');
    await closeWindow(app);
    await exiting;
    app=await launch(data);
    page=await app.firstWindow();
    await expect(page.getByTitle('同步验证 · draft',{exact:true})).toBeVisible();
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

test('preview background is one remembered choice shared by every preview and Settings',async()=>{
  const root=await mkdtemp(path.join(tmpdir(),'h3-preview-bg-'));
  const data=path.join(root,'studio');
  const target=path.join(root,'project');
  await mkdir(target);
  await mkdir(data,{recursive:true});
  await writeFile(path.join(data,'studio-preferences.json'),JSON.stringify({locale:'en',theme:'light',previewBackground:'purple'}));
  let app;
  try {
    app=await launch(data);
    let page=await app.firstWindow();
    const html=page.locator('html');
    await expect(html).toHaveAttribute('data-preview-bg','checker');
    await pickFolder(app,target);
    await page.getByRole('button',{name:/A-Cheng .*8 views/}).click();
    await card(page,'design').getByRole('button',{name:'South',exact:true}).click();
    const stage=viewer(page).locator('.reference-stage');
    expect(await stage.evaluate(node=>getComputedStyle(node).backgroundImage)).toContain('conic-gradient');
    const swatches=viewer(page).getByRole('radiogroup',{name:'Preview background'});
    await swatches.getByRole('radio',{name:'Black'}).click();
    await expect(html).toHaveAttribute('data-preview-bg','black');
    await expect.poll(()=>stage.evaluate(node=>getComputedStyle(node).backgroundColor)).toBe('rgb(0, 0, 0)');
    expect(await stage.evaluate(node=>getComputedStyle(node).backgroundImage)).toBe('none');
    // Plain colours must not reset what a thumbnail sets for itself, such as the colour-location crop's no-repeat.
    expect(await page.evaluate(()=>{
      const crop=document.createElement('span');
      crop.className='post-where checker';
      document.body.append(crop);
      const repeat=getComputedStyle(crop).backgroundRepeat;
      crop.remove();
      return repeat;
    })).toBe('no-repeat');
    // Arrow keys walk the swatches without switching the viewed cell.
    // Radix checks a radio when focus arrives while the arrow is still held, as it is for a person pressing it.
    await swatches.getByRole('radio',{name:'Black'}).focus();
    await page.keyboard.down('ArrowRight');
    await expect(swatches.getByRole('radio',{name:'White'})).toBeFocused();
    await page.keyboard.up('ArrowRight');
    await expect(html).toHaveAttribute('data-preview-bg','white');
    await expect(viewer(page).getByRole('heading',{name:'S · South'})).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(viewer(page)).toBeHidden();

    await page.getByRole('button',{name:'Settings',exact:true}).click();
    const settings=page.getByRole('dialog');
    const shared=settings.getByRole('radiogroup',{name:'Preview background'});
    await expect(shared.getByRole('radio',{name:'White'})).toBeChecked();
    await shared.getByRole('radio',{name:'Gray'}).click();
    await expect(html).toHaveAttribute('data-preview-bg','gray');
    await page.keyboard.press('Escape');
    await card(page,'design').getByRole('button',{name:'South',exact:true}).click();
    await expect.poll(()=>stage.evaluate(node=>getComputedStyle(node).backgroundColor)).toBe('rgb(128, 128, 128)');
    await page.keyboard.press('Escape');
    expect(JSON.parse(await readFile(path.join(data,'studio-preferences.json'),'utf8')).previewBackground).toBe('gray');

    await cleanupDesktop(app);
    app=await launch(data);
    page=await app.firstWindow();
    await expect(page.locator('html')).toHaveAttribute('data-preview-bg','gray');
  } finally {
    await cleanupDesktop(app);
    await rm(root,{recursive:true,force:true,maxRetries:3});
  }
});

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

test('reference import names image problems and fixes a solid background only after confirmation',async({},testInfo)=>{
  const root=await mkdtemp(path.join(tmpdir(),'h3-image-check-'));
  const target=path.join(root,'project');
  await mkdir(target);
  // A brown figure on the light cyan of the tester's husky image, and a busy background nothing can remove.
  const inside=(x,y)=>x>=80&&x<240&&y>=40&&y<300;
  const solid=path.join(root,'solid.png'), busy=path.join(root,'busy.png');
  await writeFile(solid,png(320,340,(x,y)=>inside(x,y)?[110,70,40]:[180,229,234]));
  await writeFile(busy,png(320,340,(x,y)=>[(x*37+y*11)%256,(x*7+y*29)%256,(x*y)%256]));
  let app;
  try {
    app=await launch(path.join(root,'studio'));
    const page=await app.firstWindow();
    await pickFolder(app,target);
    // A project for the user's own character comes first, ahead of every case in the tabs.
    const start=page.getByRole('button',{name:'New project (your own character)'});
    expect(await start.evaluate(button=>!!(button.compareDocumentPosition(document.querySelector('[role=tablist]'))
      &Node.DOCUMENT_POSITION_FOLLOWING))).toBe(true);
    await page.getByRole('button',{name:'New project (your own character)'}).click();
    const design=card(page,'design');
    await expect(design).toBeVisible();

    await picks(app,[busy]);
    await importDirection(page,'E','East');
    const check=page.getByTestId('image-check');
    await expect(check.getByText(/has no transparent background, and its background is not one solid color/)).toBeVisible();
    await expect(check.getByText(/Use a PNG with a transparent background/)).toBeVisible();
    await expect(check.getByRole('button',{name:'Import as it is'})).toHaveCount(0);
    await expect(check.getByRole('button',{name:'Fix and import'})).toHaveCount(0);
    await page.screenshot({path:testInfo.outputPath('image-check-blocked.png'),animations:'disabled'});
    await check.getByRole('button',{name:'Choose another image'}).click();
    await expect(check).toBeHidden();
    expect((await state(page)).project.masters?.E).toBeUndefined();

    await picks(app,[solid]);
    // The viewer stays open behind the image check, so the next cell is picked from its own 3 × 3 grid.
    await expect(viewer(page).getByText('No E reference yet.')).toBeVisible();
    await viewer(page).getByRole('group',{name:'Reference cells'}).getByRole('button',{name:'South',exact:true}).click();
    await viewer(page).getByRole('button',{name:'Import S reference PNG'}).click();
    await expect(check.getByText(/background is the solid color #B4E5EA/)).toBeVisible();
    const fixed=check.getByRole('img',{name:'After automatic fixes'});
    await expect.poll(()=>fixed.evaluate(img=>img.naturalWidth)).toBeGreaterThan(0);
    await page.screenshot({path:testInfo.outputPath('image-check-fixable.png'),animations:'disabled'});
    // The figure is only 260 px tall, so its size in the first frame has to be chosen as well.
    await expect(check.getByRole('button',{name:'Fix and import'})).toBeDisabled();
    await check.getByRole('radio',{name:/^Fit to canvas/}).check();
    await check.getByRole('button',{name:'Fix and import'}).click();
    await expect(check).toBeHidden();
    await expect.poll(async()=>Object.keys((await state(page)).project.masters??{})).toContain('S');
    // The imported image shows in the viewer at once; zoom doubles it and the arrow keys move between cells.
    const shown=viewer(page).getByRole('img',{name:'S · South'});
    await expect(shown).toBeVisible();
    const natural=await shown.evaluate(img=>img.naturalWidth);
    await viewer(page).getByLabel('Preview magnification').selectOption('2');
    await expect.poll(()=>shown.evaluate(img=>img.getBoundingClientRect().width)).toBe(natural*2);
    await viewer(page).getByRole('button',{name:'Zoom in'}).click();
    await expect(viewer(page).getByLabel('Preview magnification')).toHaveValue('4');
    await page.keyboard.press('ArrowRight');
    await expect(viewer(page).getByRole('heading',{name:'SE · South east'})).toBeVisible();
    // An empty cell ignores the zoom: its import box stays centred and clickable.
    await expect(viewer(page).locator('.reference-stage')).toHaveAttribute('data-zoom','fit');
    await expect(viewer(page).getByRole('button',{name:'Import SE reference PNG'})).toBeVisible();
    await viewer(page).getByRole('group',{name:'Reference cells'}).getByRole('button',{name:'Global design',exact:true}).click();
    await expect(viewer(page).getByRole('button',{name:'Import design PNG'})).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(viewer(page)).toBeHidden();
    // Reopened, the viewer starts on the cell's thumbnail, so the arrow keys move between cells at once.
    const before=await design.boundingBox();
    await design.getByRole('button',{name:'South',exact:true}).click();
    await page.keyboard.press('ArrowLeft');
    await expect(viewer(page).getByRole('heading',{name:'SW · South west'})).toBeVisible();
    await page.keyboard.press('Escape');
    // Moving through the viewer also moves the card's current direction.
    await expect(design.getByRole('button',{name:'South west',exact:true})).toHaveAttribute('aria-pressed','true');
    // The arrow keys stay in the viewer: the canvas does not nudge the selected card.
    expect(await design.boundingBox()).toEqual(before);
  } finally {
    await cleanupDesktop(app);
    await rm(root,{recursive:true,force:true,maxRetries:3});
  }
});

test('a failed pixel render explains which frame edge touches the crop',async({},testInfo)=>{
  const root=await mkdtemp(path.join(tmpdir(),'h3-crop-failure-'));
  const data=path.join(root,'studio');
  const target=path.join(root,'project');
  await mkdir(target);
  await preset(data);
  // A wide canvas crops to its centred square, so a figure reaching the right border runs past that crop.
  // Touching the canvas edge itself is allowed: a crop on the canvas edge cuts nothing.
  const files=[];
  for(const i of [0,1]){
    const file=path.join(root,`frame-${i}.png`);
    await writeFile(file,png(320,256,(x,y)=>x>=120+i&&y>=60&&y<220?[90,60,30,255]:[0,0,0,0],true));
    files.push(file);
  }
  let app;
  try {
    app=await launch(data);
    const page=await app.firstWindow();
    await pickFolder(app,target);
    await page.getByLabel('Motion template',{exact:true}).selectOption('original');
    await page.getByRole('button',{name:'New project (your own character)'}).click();
    await expect(card(page,'design')).toBeVisible();
    await picks(app,files);
    await page.getByRole('button',{name:'Import original PNG frames',exact:true}).click();
    await page.getByRole('dialog').getByRole('button',{name:'Choose ordered PNG files'}).click();
    await expect.poll(async()=>(await state(page)).project.sources.length).toBe(1);
    const source=(await state(page)).project.sources[0];
    const panel=card(page,'pixel-'+source.id);
    await jump(page,'pixel-'+source.id);
    await panel.getByRole('button',{name:'Finish',exact:true}).click();
    await expect(page.getByText('In frame 1 the character touches the right edge of the crop',{exact:false}).first()).toBeVisible();
    await page.screenshot({path:testInfo.outputPath('crop-failure.png'),animations:'disabled'});
  } finally {
    await cleanupDesktop(app);
    await rm(root,{recursive:true,force:true,maxRetries:3});
  }
});

test('basic template starts with the first available view and supports a batch after import',async()=>{
  const root=await mkdtemp(path.join(tmpdir(),'h3-basic-views-'));
  const target=path.join(root,'project');
  await mkdir(target);
  let app;
  try {
    app=await launch(path.join(root,'studio'));
    const page=await app.firstWindow();
    await pickFolder(app,target);
    await page.getByRole('button',{name:'New project (your own character)'}).click();
    const design=card(page,'design');
    await expect(design).toBeVisible();
    const nodes=(await state(page)).project.action_nodes;
    expect(nodes.map(n=>n.common.action)).toEqual(['walk','run','idle-breathe']);
    const motion=card(page,nodes[0].id);
    await pickFolder(app,fileURLToPath(new URL('../../examples/presets/acheng/S.png',import.meta.url)));
    await importDirection(page,'S','South');
    await expect(viewer(page).getByRole('img',{name:'S · South'})).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(motion.getByLabel('Direction to edit or generate')).toHaveValue('S');
    await expect(motion.getByLabel('Generation scope')).toHaveValue('one');
    await expect(card(page,nodes[2].id).getByLabel('Reference view',{exact:true})).toHaveValue('S');
    await motion.getByLabel('Generation scope').selectOption('all');
    await expect(motion.getByText(/Direction references missing/)).toBeVisible();
  } finally {
    await cleanupDesktop(app);
    await rm(root,{recursive:true,force:true,maxRetries:3});
  }
});

for(const options of [
  {locale:'en',theme:'light',h3:'H3 Generation',general:'General',advanced:'Advanced settings',
    choose:'Choose offline bundle…',get:'Get an offline bundle',weights:'Choose model folder',online:'Download missing resources',
    localRuntime:'Choose runtime folder',legacyRuntime:'Import offline manifest'},
  {locale:'zh-CN',theme:'dark',h3:'H3 生成',general:'常规',advanced:'高级设置',
    choose:'选择离线包…',get:'获取离线包',weights:'选择模型文件夹',online:'联网补齐缺项',
    localRuntime:'选择运行环境文件夹',legacyRuntime:'导入离线清单'},
]){
  test(`offline setup starts with one visible path and keeps manual configuration folded · ${options.locale}`,async({},testInfo)=>{
    const root=await mkdtemp(path.join(tmpdir(),'h3-setup-first-screen-'));
    let app;
    try {
      await preset(root,options.locale,options.theme);
      app=await launch(root,{...process.env,RIFT_FRAME_DEV_RUNTIME:''});
      await app.evaluate(({BrowserWindow,shell})=>{
        BrowserWindow.getAllWindows()[0].setSize(1040,720);
        shell.openExternal=async location=>{globalThis.offlineHelpLocation=location;};
      });
      const page=await app.firstWindow();
      const status=page.locator('.h3-status');
      await expect(status).toHaveAttribute('data-phase','blocked');
      await status.click();
      const settings=page.getByRole('dialog');
      const tab=settings.getByRole('tab',{name:options.h3,exact:true});
      const panel=settings.getByRole('tabpanel',{name:options.h3,exact:true});
      await expect(tab).toHaveAttribute('aria-selected','true',{timeout:2500});
      const choose=panel.getByRole('button',{name:options.choose,exact:true});
      const get=panel.getByRole('button',{name:options.get,exact:true});
      const advanced=panel.getByText(options.advanced,{exact:true});
      const manual=panel.getByRole('button',{name:options.weights,exact:true});
      const runtime=panel.getByRole('button',{name:options.localRuntime,exact:true});
      const legacy=panel.getByRole('button',{name:options.legacyRuntime,exact:true});
      for(const item of [choose,get,advanced,panel.getByText('rift-frame-offline-*.json',{exact:true}),
        panel.getByRole('button',{name:new RegExp(options.online)})]){
        await expect(item).toBeInViewport({ratio:1});
      }
      await expect(manual).toBeHidden();
      await expect(runtime).toBeHidden();
      await expect(legacy).toBeHidden();
      await expect(panel.getByRole('radio')).toHaveCount(0);
      await get.click();
      await expect.poll(()=>app.evaluate(()=>globalThis.offlineHelpLocation)).toBe('https://slassgear.com/downloads/#h3-character-studio');
      await page.screenshot({path:testInfo.outputPath('h3-setup-first-screen.png'),animations:'disabled'});
      await advanced.click();
      await expect(manual).toBeVisible();
      if(process.env.RIFT_FRAME_TEST_EXECUTABLE){
        await expect(legacy).toBeVisible();
        await expect(runtime).toBeHidden();
      }else{
        await expect(runtime).toBeVisible();
        await expect(legacy).toBeHidden();
      }
      await settings.getByRole('tab',{name:options.general,exact:true}).click();
      await expect(choose).toBeHidden();
      await tab.click();
      await expect(manual).toBeHidden();
    } finally {
      await cleanupDesktop(app);
      await rm(root,{recursive:true,force:true,maxRetries:3});
    }
  });
}

test('H3 setup shows the selected model directory and links a configured Walk to Settings',async()=>{
  const root=await mkdtemp(path.join(tmpdir(),'h3-setup-status-'));
  const profile=path.join(root,'studio');
  const target=path.join(root,'project');
  const models=path.join(root,'actual models');
  const selected=path.join(root,'selected models');
  await Promise.all([mkdir(target),mkdir(models)]);
  await symlink(models,selected,process.platform==='win32'?'junction':'dir');
  const lock=JSON.parse(await readFile(new URL('../../src/rift_frame/data/models.lock.json',import.meta.url),'utf8'));
  for(const weight of lock.models){
    const category=path.join(models,weight.subdir);
    await mkdir(category,{recursive:true});
    await writeFile(path.join(category,weight.filename??path.posix.basename(weight.file)),'existing local file');
  }
  let app;
  try {
    await preset(profile);
    app=await launch(profile,{...process.env,RIFT_FRAME_DEV_RUNTIME:''});
    const page=await app.firstWindow();
    const status=page.getByRole('button',{name:'ComfyUI · Needs setup',exact:true});
    await expect(status).toBeVisible();
    await expect(page.getByRole('dialog')).toHaveCount(0);
    await status.click();
    const settings=page.getByRole('dialog',{name:'Settings'});
    const runtime=settings.getByRole('heading',{name:'H3 runtime',exact:true});
    await expect(runtime).toBeHidden();
    await settings.getByText('Advanced settings',{exact:true}).click();
    await expect(runtime).toBeVisible();
    await pickFolder(app,selected);
    await settings.getByRole('button',{name:'Choose model folder'}).click();
    await expect(settings.getByTitle(selected,{exact:true})).toBeVisible();
    await expect(settings.getByText('All weights found',{exact:true})).toBeVisible();
    await expect(settings.getByRole('list').getByText('Found',{exact:true})).toHaveCount(0);
    await settings.getByText('Weight file details',{exact:true}).click();
    await expect(settings.getByRole('list').getByText('Found',{exact:true})).toHaveCount(4);
    const actual=settings.getByText(await realpath(models),{exact:true});
    await expect(actual).toBeHidden();
    await settings.getByText('Actual location',{exact:true}).click();
    await expect(actual).toBeVisible();
    await settings.getByRole('button',{name:'Close settings'}).click();

    await pickFolder(app,target);
    await page.getByRole('button',{name:/A-Cheng .*8 views/}).click();
    await expect(card(page,'design')).toBeVisible();
    const project=(await state(page)).project;
    const walk=project.action_nodes.find(node=>node.common.action==='walk');
    const motion=card(page,walk.id);
    await expect(motion.getByRole('button',{name:'Generate',exact:true})).toBeDisabled();
    await motion.getByRole('button',{name:'Open H3 settings',exact:true}).click();
    await expect(settings.getByRole('tab',{name:'H3 Generation'})).toHaveAttribute('aria-selected','true');
    await expect(runtime).toBeHidden();
  } finally {
    await cleanupDesktop(app);
    await rm(root,{recursive:true,force:true,maxRetries:3});
  }
});

test('Hosted H3 API needs only a key, asks before publishing pictures, and never shows the key again',async({},testInfo)=>{
  const root=await mkdtemp(path.join(tmpdir(),'h3-api-'));
  const profile=path.join(root,'studio');
  let app;
  try {
    await preset(profile);
    app=await launch(profile,{...process.env,RIFT_FRAME_DEV_RUNTIME:'',RIFT_FRAME_TELA_ENGINE:''});
    const page=await app.firstWindow();
    await page.getByRole('button',{name:/^ComfyUI · /}).click();
    const settings=page.getByRole('dialog',{name:'Settings'});
    await settings.getByText('H3 engine',{exact:true}).click();
    await settings.getByRole('radio',{name:/Hosted H3 API/}).click();
    await expect.poll(async()=>(await state(page)).h3?.issue?.key).toBe('h3Setup.apiKeyMissing');
    await expect(page.locator('.h3-status')).toContainText('H3 API ·');
    await settings.getByLabel('Service',{exact:true}).selectOption('modelscope');
    const key=settings.getByLabel('API key',{exact:true});
    await expect(key).toHaveAttribute('type','password');
    await key.fill('not-a-real-key');
    await settings.getByRole('button',{name:'Save',exact:true}).click();
    await expect(key).toHaveValue('');
    await expect.poll(async()=>(await state(page)).h3?.issue?.key).toBe('h3Setup.apiPublish');
    expect(JSON.stringify(await state(page))).not.toContain('not-a-real-key');
    await settings.getByRole('checkbox',{name:/Allow publishing/}).click();
    await expect.poll(async()=>(await state(page)).engine.api_publish).toBe(true);
    await settings.screenshot({path:testInfo.outputPath('h3-engine-api.png'),animations:'disabled'});
    // The consent and the key belong to ModelScope; MiniMax starts without either.
    await settings.getByLabel('Service',{exact:true}).selectOption('minimax');
    await expect(settings.getByRole('checkbox',{name:/Allow publishing/})).toHaveCount(0);
    await expect.poll(async()=>(await state(page)).h3?.issue?.key).toBe('h3Setup.apiKeyMissing');
    await settings.getByLabel('Service',{exact:true}).selectOption('modelscope');
    await settings.getByRole('button',{name:'Remove key'}).click();
    await expect.poll(async()=>(await state(page)).h3?.issue?.key).toBe('h3Setup.apiKeyMissing');
  } finally {
    await cleanupDesktop(app);
    await rm(root,{recursive:true,force:true,maxRetries:3});
  }
});

test('native ComfyUI needs the local weights even when a hosted H3 API is ready',async({},testInfo)=>{
  const root=await mkdtemp(path.join(tmpdir(),'h3-native-entry-'));
  const profile=path.join(root,'studio'), workshop=path.join(profile,'workshop'), target=path.join(root,'project');
  const models=path.join(root,'models'), local=path.join(root,'runtime'), tools=path.join(root,'tools');
  await Promise.all([target,workshop,models,tools,path.join(local,'birefnet/birefnet/models')].map(dir=>mkdir(dir,{recursive:true})));
  // Only looked up, never run: the hosted engine starts nothing here.
  for(const name of ['ffmpeg','ffprobe'])await writeFile(path.join(tools,process.platform==='win32'?name+'.exe':name),'',{mode:0o755});
  for(const file of ['python','main.py','birefnet/birefnet/models/birefnet.py'])await writeFile(path.join(local,file),'');
  await writeFile(path.join(local,'runtime.json'),JSON.stringify({python:'python',comfy:'.',birefnet:'birefnet'}));
  await writeFile(path.join(workshop,'models.json'),JSON.stringify({root:models}));
  await writeFile(path.join(workshop,'engine.json'),JSON.stringify({engine:'api',api_provider:'minimax'}));
  await writeFile(path.join(workshop,'api-keys.json'),JSON.stringify({minimax:'not-a-real-key'}));
  let app;
  try {
    await preset(profile);
    const search=Object.keys(process.env).find(name=>name.toUpperCase()==='PATH')??'PATH';
    app=await launch(profile,{...process.env,RIFT_FRAME_DEV_RUNTIME:local,RIFT_FRAME_TELA_ENGINE:'',
      [search]:tools+path.delimiter+process.env[search]});
    const page=await app.firstWindow();
    await expect(page.locator('.h3-status')).toHaveAttribute('data-phase','ready');
    await pickFolder(app,target);
    await page.getByRole('button',{name:/A-Cheng .*8 views/}).click();
    await expect(card(page,'design')).toBeVisible();
    const project=(await state(page)).project;
    const walk=project.action_nodes.find(node=>node.common.action==='walk');
    const settings=page.getByRole('dialog',{name:'Settings'});
    const open=page.getByRole('button',{name:'Open native ComfyUI',exact:true});
    const blocked=page.getByTestId('native-blocked');
    // Release builds only use their pinned runtime pack, so there the runtime is what is missing.
    const installed=!!process.env.RIFT_FRAME_TEST_EXECUTABLE;
    const lacking=installed?'The H3 CUDA runtime is missing.':'Missing model files (4).';

    await jump(page,walk.id);
    const editor=await parameters(page,card(page,walk.id));
    await editor.getByText('Sampler, tiling and native workflow',{exact:true}).click();
    await expect(open).toBeDisabled();
    await expect(blocked).toContainText(lacking);
    await blocked.scrollIntoViewIfNeeded();
    await page.screenshot({path:testInfo.outputPath('native-entry-card.png'),animations:'disabled'});
    await blocked.getByRole('button',{name:'Open H3 settings',exact:true}).click();
    await expect(settings.getByRole('tab',{name:'H3 Generation'})).toHaveAttribute('aria-selected','true');
    await settings.getByRole('button',{name:'Close settings'}).click();

    // Nothing can be generated here, so the finished task is written directly.
    const image=project.images.find(row=>row.id===project.masters.S), done='r-'+'d'.repeat(32);
    const db=new DatabaseSync(path.join(project.root,'studio.sqlite'),{timeout:5000});
    try {
      db.prepare("INSERT INTO job(id,kind,created,spec,state) VALUES (?,'h3',?,?,'done')").run(done,Date.now()/1000,
        JSON.stringify({label:'Walk S',action:'walk',direction:'S',action_id:walk.id,master:{id:image.id},seed:'1',settings:walk.common,
          generation_reference:{path:image.path,sha256:image.sha256}}));
    } finally {db.close();}
    await page.getByRole('button',{name:/^Task queue ·/}).click();
    const details=page.locator(`[data-job="${done}"]`).getByRole('button',{name:'Frozen generation settings',exact:true});
    await details.click();
    await expect(open).toBeDisabled();
    await expect(blocked).toContainText(lacking);
    await page.screenshot({path:testInfo.outputPath('native-entry-task.png'),animations:'disabled'});
    await blocked.getByRole('button',{name:'Open H3 settings',exact:true}).click();
    await expect(open).toHaveCount(0);
    await settings.getByRole('button',{name:'Close settings'}).click();

    if(installed)return;
    const lock=JSON.parse(await readFile(new URL('../../src/rift_frame/data/models.lock.json',import.meta.url),'utf8'));
    for(const weight of lock.models){
      await mkdir(path.join(models,weight.subdir),{recursive:true});
      await writeFile(path.join(models,weight.subdir,weight.filename??path.posix.basename(weight.file)),'existing local file');
    }
    await expect.poll(async()=>(await state(page)).native_issue).toBeNull();
    await details.click();
    await expect(open).toBeEnabled();
    await expect(blocked).toHaveCount(0);
  } finally {
    await cleanupDesktop(app);
    await rm(root,{recursive:true,force:true,maxRetries:3});
  }
});

test('H3 engine choice offers tela with its own install and VRAM limit, and switches back',async({},testInfo)=>{
  const root=await mkdtemp(path.join(tmpdir(),'h3-engine-'));
  const profile=path.join(root,'studio');
  let app;
  try {
    await preset(profile);
    app=await launch(profile,{...process.env,RIFT_FRAME_DEV_RUNTIME:'',RIFT_FRAME_TELA_ENGINE:'',
      RIFT_FRAME_TELA_GPU:'8.9 NVIDIA GeForce RTX 4070'});
    const page=await app.firstWindow();
    await page.getByRole('button',{name:/^(ComfyUI|tela) · /}).click();
    const settings=page.getByRole('dialog',{name:'Settings'});
    const engines=settings.getByRole('radiogroup',{name:'H3 engine'});
    // Each change makes Studio check H3 again, and it refuses another change until that check ends; so repeat it.
    const change=(act,key,value)=>expect(async()=>{
      if((await state(page)).engine[key]!==value)await act();
      await expect.poll(async()=>(await state(page)).engine[key],{timeout:2000}).toBe(value);
    }).toPass({timeout:25_000});
    await expect(engines).toBeHidden();
    await settings.getByText('H3 engine',{exact:true}).click();
    await expect(engines.getByRole('radio',{name:/ComfyUI/})).toBeChecked();
    await expect(settings.getByLabel('VRAM limit',{exact:true})).toHaveCount(0);
    await change(()=>engines.getByRole('radio',{name:/tela/}).click(),'engine','tela');
    await expect(engines.getByRole('radio',{name:/tela/})).toBeChecked();
    await expect(settings.getByText(/tela v[0-9.]+ is not installed yet\./)).toBeVisible();
    await expect(settings.getByRole('button',{name:/^Download tela · [0-9]+ MB$/})).toBeVisible();
    await expect(settings.getByRole('checkbox',{name:/Faster sampling/})).not.toBeChecked();
    // Both limits start automatic and stay folded under the advanced disclosure.
    await expect(settings.getByLabel('VRAM limit',{exact:true})).toBeHidden();
    await settings.getByText('Memory and VRAM limits',{exact:true}).click();
    await expect(settings.getByLabel('VRAM limit',{exact:true})).toHaveValue('auto');
    await expect(settings.getByLabel('Memory limit',{exact:true})).toHaveValue('auto');
    await change(()=>settings.getByLabel('VRAM limit',{exact:true}).selectOption('3gb'),'vram_budget','3gb');
    await change(()=>settings.getByLabel('VRAM limit',{exact:true}).selectOption('8gb'),'vram_budget','8gb');
    await change(()=>settings.getByLabel('Memory limit',{exact:true}).selectOption('16gb'),'ram_budget','16gb');
    await change(()=>settings.getByRole('checkbox',{name:/Faster sampling/}).click(),'spark',true);
    await settings.screenshot({path:testInfo.outputPath('h3-engine-tela.png'),animations:'disabled'});
    await change(()=>engines.getByRole('radio',{name:/ComfyUI/}).click(),'engine','comfyui');
    await expect(settings.getByLabel('VRAM limit',{exact:true})).toHaveCount(0);
  } finally {
    await cleanupDesktop(app);
    await rm(root,{recursive:true,force:true,maxRetries:3});
  }
});

for(const [gpu,name] of [['7.5 NVIDIA GeForce RTX 2060','beta'],['7.5 NVIDIA GeForce GTX 1660 Ti','unsupported']]) {
  test(`tela on ${gpu.slice(4)} is ${name}`,async({},testInfo)=>{
    const root=await mkdtemp(path.join(tmpdir(),'h3-tela-gpu-'));
    const profile=path.join(root,'studio');
    let app;
    try {
      await preset(profile);
      app=await launch(profile,{...process.env,RIFT_FRAME_DEV_RUNTIME:'',RIFT_FRAME_TELA_ENGINE:'',RIFT_FRAME_TELA_GPU:gpu});
      const page=await app.firstWindow();
      await page.getByRole('button',{name:/^(ComfyUI|tela) · /}).click();
      const settings=page.getByRole('dialog',{name:'Settings'});
      await settings.getByText('H3 engine',{exact:true}).click();
      // ComfyUI stays the default on every card.
      await expect(settings.getByRole('radio',{name:/ComfyUI/})).toBeChecked();
      await expect(async()=>{
        if((await state(page)).engine.engine!=='tela')await settings.getByRole('radio',{name:/tela/}).click();
        await expect.poll(async()=>(await state(page)).engine.engine,{timeout:2000}).toBe('tela');
      }).toPass({timeout:25_000});
      const beta=settings.getByText(/RTX 20-series support is a beta.*NVIDIA GeForce RTX 2060/);
      const unsupported=settings.getByText(/tela does not support this GPU \(NVIDIA GeForce GTX 1660 Ti\)/).first();
      const download=settings.getByRole('button',{name:/^Download tela · [0-9]+ MB$/});
      if(name==='beta'){
        await expect(beta).toBeVisible();
        await expect(download).toBeVisible();
        await expect(unsupported).toHaveCount(0);
        await beta.scrollIntoViewIfNeeded();
      } else {
        await expect(unsupported).toBeVisible();
        await expect(download).toHaveCount(0);
        await expect(beta).toHaveCount(0);
        await unsupported.scrollIntoViewIfNeeded();
      }
      await settings.screenshot({path:testInfo.outputPath(`tela-${name}.png`),animations:'disabled'});
    } finally {
      await cleanupDesktop(app);
      await rm(root,{recursive:true,force:true,maxRetries:3});
    }
  });
}

test('source settings can choose a runtime and return to automatic discovery without restarting', async () => {
  test.skip(!!process.env.RIFT_FRAME_TEST_EXECUTABLE,'Release builds only use their pinned runtime pack');
  const root=await mkdtemp(path.join(tmpdir(),'h3-dev-location-'));
  const profile=path.join(root,'profile');
  const dir=path.join(root,'external H3 runtime');
  const python=path.join(dir,'python',process.platform==='win32'?'python.exe':'bin/python3');
  const comfy=path.join(dir,'sources','comfy');
  const birefnet=path.join(dir,'sources','birefnet');
  for(const file of [python,path.join(comfy,'main.py'),path.join(birefnet,'birefnet','models','birefnet.py')]){
    await mkdir(path.dirname(file),{recursive:true});
    await writeFile(file,'fixture');
  }
  let app;
  try {
    await preset(profile);
    app=await launch(profile,{...process.env,RIFT_FRAME_DEV_RUNTIME:''});
    const page=await app.firstWindow();
    await page.getByRole('button',{name:'ComfyUI · Needs setup',exact:true}).click();
    const settings=page.getByRole('dialog',{name:'Settings'});
    await expect(settings.getByRole('button',{name:'Choose runtime folder'})).toBeHidden();
    await settings.getByRole('button',{name:'Open local runtime settings'}).click();
    await expect(settings.getByRole('heading',{name:'H3 runtime',exact:true})).toBeFocused();
    await pickFolder(app,dir);
    await settings.getByRole('button',{name:'Choose runtime folder'}).click();
    await expect(settings.getByTitle(dir,{exact:true})).toBeVisible();
    await expect(settings.getByText('Selected manually',{exact:true})).toBeVisible();
    await expect(settings.locator('.setup-advanced').getByText('Missing model files (4).',{exact:true})).toBeVisible();

    const config=path.join(root,'shared runtime.json');
    await writeFile(config,JSON.stringify({python,comfy,birefnet}));
    await picks(app,[config]);
    await settings.getByRole('button',{name:'Choose runtime config'}).click();
    await expect(settings.getByTitle(config,{exact:true})).toBeVisible();

    const discovered=path.join(profile,'workshop','dev-runtime.json');
    await writeFile(discovered,JSON.stringify({python,comfy,birefnet}));
    await settings.getByRole('button',{name:'Use automatic discovery'}).click();
    await expect(settings.getByTitle(discovered,{exact:true})).toBeVisible();
    await expect(settings.getByText('Found automatically',{exact:true})).toBeVisible();
    await expect.poll(async()=>Boolean((await state(page)).pack.ready)).toBe(true);
  } finally {
    await cleanupDesktop(app);
    await rm(root,{recursive:true,force:true,maxRetries:3});
  }
});

test('offline bundle is reviewed before import and foreign weights are refused', async () => {
  const root=await mkdtemp(path.join(tmpdir(),'rift-frame-offline-bundle-'));
  const profile=path.join(root,'profile');
  const folder=path.join(root,'bundle');
  await mkdir(path.join(folder,'models','vae'),{recursive:true});
  const lock=JSON.parse(await readFile(new URL('../../src/rift_frame/data/models.lock.json',import.meta.url),'utf8'));
  const vae=lock.models.find(row=>row.subdir==='vae');
  const relative=`models/vae/${vae.filename??path.posix.basename(vae.file)}`;
  const runtimeOnly=path.join(folder,'rift-frame-offline-runtime.json');
  await writeFile(runtimeOnly,JSON.stringify({schema:'rift-frame-offline-bundle',schema_version:1,
    runtime:{manifest:'h3-runtime-v0-test.json'},models:[]}));
  const foreign=path.join(folder,'rift-frame-offline-foreign.json');
  await writeFile(foreign,JSON.stringify({schema:'rift-frame-offline-bundle',schema_version:1,
    models:[{id:vae.id,path:relative,size:vae.size,sha256:'0'.repeat(64)}]}));
  const missing=path.join(folder,'rift-frame-offline-missing.json');
  await writeFile(missing,JSON.stringify({schema:'rift-frame-offline-bundle',schema_version:1,
    models:[{id:vae.id,path:relative,size:vae.size,sha256:vae.sha256}]}));
  let app;
  try {
    await preset(profile);
    app=await launch(profile,{...process.env,RIFT_FRAME_DEV_RUNTIME:''});
    const page=await app.firstWindow();
    await page.getByRole('button',{name:'ComfyUI · Needs setup',exact:true}).click();
    const settings=page.getByRole('dialog',{name:'Settings'});
    const guide=settings.getByRole('region',{name:'Get H3 generation ready'});
    await expect(guide.getByRole('button',{name:'Download missing resources',exact:true})).toBeVisible();
    await expect(guide.getByText('The H3 runtime and model weights are missing.',{exact:true})).toBeVisible();

    await picks(app,[runtimeOnly]);
    await guide.getByRole('button',{name:'Choose offline bundle…'}).click();
    await expect(guide.getByRole('heading',{name:'rift-frame-offline-runtime.json'})).toBeVisible();
    await expect(guide.getByRole('radio')).toHaveCount(0);
    // A source checkout skips the runtime; the installed app checks it against its pinned release.
    if(process.env.RIFT_FRAME_TEST_EXECUTABLE){
      await expect(guide.getByRole('alert')).toContainText('The runtime in this bundle belongs to another Studio version.');
      await expect(guide.getByRole('button',{name:'Import',exact:true})).toBeDisabled();
    }else await expect(guide.locator('p').filter({hasText:'Skipped in a source checkout'})).toBeVisible();
    await expect(guide.getByText('Not in bundle',{exact:true}).first()).toBeHidden();
    await guide.getByRole('button',{name:'Cancel',exact:true}).click();
    await expect(guide.getByText('Import an offline bundle',{exact:true})).toBeVisible();

    await picks(app,[missing]);
    await guide.getByRole('button',{name:'Choose offline bundle…'}).click();
    await expect(guide.getByRole('alert')).toContainText('Missing or incomplete: '+path.posix.basename(relative));
    await expect(guide.getByRole('button',{name:'Import',exact:true})).toBeDisabled();
    await expect(guide.getByRole('button',{name:'Review again',exact:true})).toBeVisible();

    await picks(app,[foreign]);
    await guide.getByRole('button',{name:'Choose another bundle'}).click();
    await expect(guide.getByRole('alert').getByText('A weight in this bundle does not match this Studio version.')).toBeVisible();
    await expect(guide.getByRole('button',{name:'Import',exact:true})).toHaveCount(0);
  } finally {
    await cleanupDesktop(app);
    await rm(root,{recursive:true,force:true,maxRetries:3});
  }
});

// Keep real Electron controls and styling while exercising exact setup reply order and disk states.
async function withSetupReplies(theme, check) {
  const root=await mkdtemp(path.join(tmpdir(),'h3-setup-replies-'));
  const file=path.join(root,'rift-frame-offline-test.json');
  const profile=path.join(root,'profile');
  let app;
  try {
    await preset(profile,'en',theme);
    app=await launch(profile,{...process.env,RIFT_FRAME_DEV_RUNTIME:''});
    const page=await app.firstWindow();
    await expect(page.locator('.h3-status')).toHaveAttribute('data-phase','blocked');
    const initial=await state(page);
    const report={path:file,name:path.basename(file),target_root:initial.models.root,free_bytes:1e9,
      copy_bytes:32,copy_required_bytes:67108896,reference_active:false,can_reference:true,ready:true,
      runtime:{included:false},models:[{id:'fixture-weight',size:32,included:true,present:false}]};
    await app.evaluate(({ipcMain},{initial,report})=>{
      const fixture=globalThis.setupReplies={state:initial,report,pending:{},calls:[]};
      ipcMain.removeHandler('studio:read');
      ipcMain.handle('studio:read',(_event,method,args)=>{
        fixture.calls.push({method,args});
        if(method==='state'||method==='bundle.inspect')
          return {ok:true,result:method==='state'?fixture.state:fixture.report};
        return new Promise(resolve=>(fixture.pending[method]??=[]).push(resolve));
      });
    },{initial,report});
    await picks(app,[file]);
    const header=page.locator('.h3-status');
    await header.click();
    const settings=page.getByRole('dialog',{name:'Settings'});
    const guide=settings.locator('.setup-guide');
    const choose=async()=>{
      await guide.getByRole('button',{name:'Choose offline bundle…'}).click();
      await expect(guide.getByRole('heading',{name:'rift-frame-offline-test.json'})).toBeVisible();
    };
    const update=(section,patch)=>app.evaluate((_,{section,patch})=>{
      Object.assign(globalThis.setupReplies[section],patch);
    },{section,patch});
    const calls=method=>app.evaluate((_,method)=>globalThis.setupReplies.calls.filter(call=>call.method===method),method);
    const reply=(method,value)=>app.evaluate((_,{method,value})=>{
      globalThis.setupReplies.pending[method].shift()(value);
    },{method,value});
    await check({page,header,settings,guide,initial,choose,update,calls,reply});
  } finally {
    await cleanupDesktop(app);
    await rm(root,{recursive:true,force:true,maxRetries:3});
  }
}

test('offline bundle review summarizes a partial import and keeps individual files folded',async({},testInfo)=>{
  await withSetupReplies('light',async({settings,guide,initial,choose,update,calls})=>{
    const models=initial.models.files.map((row,index)=>({id:row.id,size:row.size,included:index===0,present:index===1}));
    const copyBytes=models[0].size;
    await update('state',{pack:{...initial.pack,ready:false}});
    await update('report',{models,can_reference:false,copy_bytes:copyBytes,
      copy_required_bytes:copyBytes+64*1024**2,free_bytes:copyBytes+20e9});
    await choose();
    const review=guide.getByRole('group',{name:'rift-frame-offline-test.json',exact:true});
    await expect(guide.getByText('Will import',{exact:true})).toBeVisible({timeout:2500});
    await expect(guide.getByText('1/4 model weights',{exact:true})).toBeVisible();
    await expect(guide.getByText('H3 runtime · 2/4 model weights',{exact:true})).toBeVisible();
    await expect(review.getByText(models[0].id,{exact:true})).toBeHidden();
    await expect(guide.getByRole('radio',{name:/Use in place/})).toBeDisabled();
    const submit=guide.getByRole('button',{name:'Import',exact:true});
    await expect(submit).toBeEnabled();
    expect(await calls('bundle.install')).toEqual([]);
    await settings.screenshot({path:testInfo.outputPath('h3-setup-bundle-review.png'),animations:'disabled'});
    await guide.getByText('Bundle contents',{exact:true}).click();
    await expect(review.getByText(models[0].id,{exact:true})).toBeVisible();
  });
});

for(const theme of ['light','dark']){
  test(`offline bundle has immediate visual selection and reflects the applied mode · ${theme}`,async()=>{
    await withSetupReplies(theme,async({page,guide,choose,update,calls,reply})=>{
      await choose();
      const copy=guide.getByRole('radio',{name:/Copy into the model folder/});
      const reference=guide.getByRole('radio',{name:/Use in place/});
      const unselected=await reference.evaluate(element=>getComputedStyle(element).backgroundColor);
      await expect(copy).not.toHaveCSS('background-color',unselected,{timeout:1500});
      await guide.getByText('Use in place',{exact:true}).click();
      await expect(reference).toHaveAttribute('aria-checked','true');
      await expect(reference).not.toHaveCSS('background-color',unselected);
      await expect(copy).toHaveCSS('background-color',unselected);
      await copy.click();
      await page.keyboard.down('ArrowDown');
      await expect(reference).toBeFocused();
      await page.keyboard.up('ArrowDown');
      await expect(reference).toHaveAttribute('aria-checked','true');
      await guide.getByRole('button',{name:'Import',exact:true}).click();
      await expect.poll(async()=>(await calls('bundle.install')).map(call=>call.args.mode)).toEqual(['reference']);

      await update('report',{reference_active:true});
      await reply('bundle.install',{ok:true,result:{runtime:false,models:{ready:true}}});
      await expect(reference).toBeHidden();
      await choose();
      await expect(reference).toHaveAttribute('aria-checked','true');
      await expect(reference).not.toHaveCSS('background-color',unselected);
    });
  });
}

test('offline import preflight distinguishes copy space from H3 configuration busy',async()=>{
  await withSetupReplies('light',async({guide,header,initial,choose,update,calls})=>{
    await update('report',{free_bytes:1024**2});
    await update('state',{h3:{phase:'starting'},models:{...initial.models,selectable:false}});
    await expect(header).toHaveAttribute('data-phase','starting');
    await choose();
    const submit=guide.getByRole('button',{name:'Import',exact:true});
    await expect(guide.getByText(/not enough free space/i)).toBeVisible({timeout:1500});
    await expect(submit).toBeDisabled();
    await update('report',{free_bytes:1e9});
    await guide.getByRole('button',{name:'Review again',exact:true}).click();
    await expect(submit).toBeEnabled();
    await guide.getByRole('radio',{name:/Use in place/}).click();
    await expect(guide.getByText(/not enough free space/i)).toBeHidden();
    await expect(submit).toBeDisabled();
    expect(await calls('bundle.install')).toEqual([]);
    await update('state',{h3:{phase:'ready'},models:{...initial.models,selectable:true}});
    await expect(submit).toBeEnabled();
  });
});

test('changing the model directory invalidates a copy preview until it is reviewed again',async()=>{
  await withSetupReplies('light',async({guide,initial,choose,update,calls})=>{
    await choose();
    const submit=guide.getByRole('button',{name:'Import',exact:true});
    const newRoot=path.join(initial.models.root,'other disk');
    await update('state',{models:{...initial.models,root:newRoot,selected_root:newRoot}});
    await expect(submit).toBeDisabled({timeout:3500});
    await update('report',{target_root:newRoot});
    await guide.getByRole('button',{name:'Review again',exact:true}).click();
    await expect(guide.getByRole('group',{name:'rift-frame-offline-test.json',exact:true}).getByText(newRoot,{exact:true})).toBeVisible();
    await submit.click();
    await expect.poll(async()=>(await calls('bundle.install')).map(call=>call.args.expected_target)).toEqual([newRoot]);
  });
});

test('offline preparation can be cancelled and never leaves a stale startup notice',async()=>{
  await withSetupReplies('light',async({page,header,settings,guide,initial,choose,update,calls,reply})=>{
    await choose();
    const submit=guide.getByRole('button',{name:'Import',exact:true});
    await submit.click();
    await expect(submit).toBeHidden({timeout:1500});
    await expect(header).toHaveAttribute('data-phase','preparing');
    await update('state',{setup_progress:{key:'progress.prepareDownload'}});
    const progress=guide.locator('.setup-progress');
    await progress.getByRole('button',{name:'Cancel',exact:true}).click();
    await expect.poll(async()=>(await calls('setup.cancel')).length).toBe(1);
    await update('state',{setup_progress:null});
    await reply('setup.cancel',{ok:true,result:initial});
    await reply('bundle.install',{ok:false,issue:{key:'setup.cancelled'}});
    await expect(guide.getByText(/Setup stopped\./)).toBeVisible();
    await expect(submit).toBeEnabled();

    await submit.click();
    await expect.poll(async()=>(await calls('bundle.install')).length).toBe(2);
    await update('state',{setup_progress:{key:'progress.finishBundle',cancellable:false}});
    await expect(progress).toBeVisible();
    await expect(progress.getByRole('button',{name:'Cancel',exact:true})).toHaveCount(0);
    await settings.getByRole('button',{name:'Close settings'}).click();
    await expect(header).toHaveAttribute('data-phase','preparing');
    await header.click();
    await expect(progress).toBeVisible();
    await update('state',{setup_progress:null});
    await reply('bundle.install',{ok:true,result:{runtime:false,models:{ready:true},warning:{key:'matting.badManifest'}}});
    const banner=page.locator('.banner');
    const stale=page.getByText('Setup finished. Studio is starting H3.',{exact:true});
    await expect(header).toHaveAttribute('data-phase','blocked');
    await expect(guide.getByText('Offline resources imported.',{exact:true})).toBeVisible();
    await expect(guide.getByText('The workshop update is invalid and was not installed.',{exact:true})).toBeVisible();
    await expect(banner.getByText('Offline resources imported.',{exact:true})).toHaveCount(0);
    await expect(stale).toHaveCount(0);
    await update('state',{h3:{phase:'starting'}});
    await expect(header).toHaveAttribute('data-phase','starting');
    await expect(guide.getByText('Starting',{exact:true})).toBeVisible();
    await update('state',{h3:{phase:'failed',issue:{key:'h3Setup.startFailed'}}});
    await expect(header).toHaveAttribute('data-phase','failed');
    await expect(settings.getByText(/H3 did not start\./)).toBeVisible();
    await expect(guide.getByRole('button',{name:'Retry H3 startup'})).toBeVisible();
    await expect(guide.getByText('Starting',{exact:true})).toHaveCount(0);
    await update('state',{h3:{phase:'ready'}});
    await expect(guide.getByRole('heading',{name:'H3 is ready'})).toBeVisible();
    await expect(stale).toHaveCount(0);
    await settings.getByRole('button',{name:'Close settings'}).click();
    await expect(banner.getByText('Offline resources imported.',{exact:true})).toBeVisible();
    await banner.getByRole('button',{name:'Dismiss notice'}).click();
    await header.click();
    await expect(guide.getByText('Offline resources imported.',{exact:true})).toHaveCount(0);
    await expect(guide.getByRole('button',{name:'Choose offline bundle…'})).toBeVisible();
  });
});

test('a delayed setup RPC snapshot cannot return H3 from Ready to Starting',async()=>{
  await withSetupReplies('light',async({page,header,guide,initial,update,calls,reply})=>{
    const old={...initial,h3:{phase:'starting'}};
    await update('state',old);
    await expect(header).toHaveAttribute('data-phase','starting');
    await guide.getByText('Advanced settings',{exact:true}).click();
    await guide.getByText('Download sources (optional mirrors)',{exact:true}).click();
    await guide.getByRole('button',{name:'Save sources',exact:true}).click();
    await expect.poll(async()=>(await calls('setup.sources')).length).toBe(1);
    await update('state',{h3:{phase:'ready'}});
    await expect(header).toHaveAttribute('data-phase','ready');
    await header.evaluate(element=>{
      window.setupPhases=[];
      new MutationObserver(()=>window.setupPhases.push(element.dataset.phase))
        .observe(element,{attributes:true,attributeFilter:['data-phase']});
    });
    const before=(await calls('state')).length;
    await reply('setup.sources',{ok:true,result:old});
    await expect.poll(async()=>(await calls('state')).length).toBeGreaterThan(before+1);
    expect(await page.evaluate(()=>window.setupPhases)).not.toContain('starting');
    await expect(header).toHaveAttribute('data-phase','ready');
  });
});

test('matting update stays pending when Settings is closed and reopened',async()=>{
  await withSetupReplies('light',async({header,settings,initial,update,calls,reply})=>{
    const general=settings.getByRole('tab',{name:'General',exact:true});
    await general.click();
    const workshop=settings.getByRole('region',{name:'Matting workshop'});
    const check=workshop.getByRole('button',{name:'Check for updates',exact:true});
    const checking=workshop.getByRole('button',{name:'Checking…',exact:true});
    await check.click();
    await expect.poll(async()=>(await calls('matting.update')).length).toBe(1);
    await expect(checking).toBeDisabled();
    await settings.getByRole('button',{name:'Close settings'}).click();
    await header.click();
    await general.click();
    await expect(checking).toBeDisabled({timeout:1500});
    expect(await calls('matting.update')).toHaveLength(1);
    await update('state',{matting:{...initial.matting,checking:false,version:'0.3.0',origin:'online'}});
    await reply('matting.update',{ok:true,result:initial});
    await expect(settings.getByText('v0.3.0',{exact:true})).toBeVisible();
    await expect(check).toBeEnabled();
  });
});

test('a newer release on slassgear.com shows a notice that only opens the download page',async()=>{
  const root=await mkdtemp(path.join(tmpdir(),'h3-update-notice-'));
  let app;
  try {
    await writeFile(path.join(root,'studio-preferences.json'),
      JSON.stringify({locale:'en',theme:'light',updateCheck:'yes',skippedUpdate:'v0.7.1'}));
    app=await launch(root);
    const page=await app.firstWindow();
    // Unreadable stored values fall back to checking at startup with nothing skipped; invalid changes are refused.
    expect(await page.evaluate(()=>window.studio.preferences())).toMatchObject({updateCheck:true,skippedUpdate:''});
    await expect(page.evaluate(()=>window.studio.preferences({skippedUpdate:'latest'}))).rejects.toThrow();
    await expect(page.evaluate(()=>window.studio.preferences({skippedUpdate:['0.7.1']}))).rejects.toThrow();
    const banner=page.getByTestId('update-banner');
    const settings=page.getByRole('dialog',{name:'Settings'});
    const openGeneral=async()=>{
      await page.getByRole('button',{name:'Settings',exact:true}).click();
      await settings.getByRole('tab',{name:'General',exact:true}).click();
    };
    // The real worker reads the test URL (unreachable) and reports it quietly: no banner, only a line in Settings.
    await openGeneral();
    await settings.getByRole('button',{name:'Check now',exact:true}).click();
    await expect(settings.getByTestId('update-result')).toHaveText('Could not reach slassgear.com. Check again later.');
    await expect(banner).toHaveCount(0);
    await settings.getByRole('button',{name:'Close settings'}).click();

    const initial=await state(page);
    await app.evaluate(({ipcMain,shell},initial)=>{
      const fixture=globalThis.updateFixture={calls:[],opened:[],result:{current:'0.7.0',latest:'0.7.1',
        notes:'Export fixes.',newer:true,checked_at:Date.now()/1000,error:null}};
      shell.openExternal=async location=>{fixture.opened.push(location);};
      ipcMain.removeHandler('studio:read');
      ipcMain.handle('studio:read',(_event,method,args)=>{
        if(method==='update.check'){fixture.calls.push(args);return {ok:true,result:fixture.result};}
        if(method==='state')return {ok:true,result:initial};
        return new Promise(()=>{});
      });
    },initial);
    const fixture=()=>app.evaluate(()=>globalThis.updateFixture);
    const prefs=async()=>JSON.parse(await readFile(path.join(root,'studio-preferences.json'),'utf8'));
    await page.reload();
    await expect(banner.getByText('Rift Frame 0.7.1 is available',{exact:true})).toBeVisible();
    await expect(banner.getByText('Export fixes.',{exact:true})).toBeVisible();
    expect((await fixture()).calls).toEqual([{max_age:21600}]);
    await banner.getByRole('button',{name:'Open download page'}).click();
    await expect.poll(async()=>(await fixture()).opened).toEqual(['https://slassgear.com/downloads/#h3-character-studio']);
    await expect(banner).toBeVisible();

    // Closing hides it for this run only; skipping remembers the version.
    await banner.getByRole('button',{name:'Dismiss notice'}).click();
    await expect(banner).toHaveCount(0);
    await page.reload();
    await expect(banner).toBeVisible();
    await banner.getByRole('button',{name:'Skip this version'}).click();
    await expect(banner).toHaveCount(0);
    await expect.poll(async()=>(await prefs()).skippedUpdate).toBe('0.7.1');
    await page.reload();
    await expect.poll(async()=>(await fixture()).calls.length).toBe(3);
    await expect(banner).toHaveCount(0);

    // Settings still names the skipped version, and the startup check can be turned off.
    await openGeneral();
    await expect(settings.getByTestId('update-result')).toHaveText('Rift Frame 0.7.1 is available');
    await settings.getByTestId('update-on-start').click();
    await expect.poll(async()=>(await prefs()).updateCheck).toBe(false);
    await app.evaluate(()=>{globalThis.updateFixture.result={...globalThis.updateFixture.result,latest:'0.7.0',newer:false,notes:''};});
    await settings.getByRole('button',{name:'Check now',exact:true}).click();
    await expect(settings.getByTestId('update-result')).toContainText('You have the latest version');
    expect((await fixture()).calls.at(-1)).toEqual({});
    await page.reload();
    await page.getByRole('button',{name:'Settings',exact:true}).waitFor();
    await page.waitForTimeout(500);
    expect((await fixture()).calls).toHaveLength(4);
  } finally {
    await cleanupDesktop(app);
    await rm(root,{recursive:true,force:true,maxRetries:3});
  }
});

test('built-in project covers show the still when animation is missing or cannot load',async()=>{
  const root=await mkdtemp(path.join(tmpdir(),'h3-library-cover-'));
  let app;
  try {
    await preset(root);
    app=await launch(root);
    const page=await app.firstWindow();
    const cdp=await page.context().newCDPSession(page);
    await cdp.send('Network.enable');
    await cdp.send('Network.setCacheDisabled',{cacheDisabled:true});
    const cover=id=>page.locator('[data-library-id="'+id+'"] .preset-art img');
    const loaded=async(id,role)=>{
      await expect.poll(()=>cover(id).evaluate(img=>[
        new URL(img.currentSrc||img.src).searchParams.get('role'),img.complete&&img.naturalWidth>0,
      ]),{timeout:5000}).toEqual([role,true]);
    };
    await page.emulateMedia({reducedMotion:'no-preference'});
    await loaded('deepseek','S');
    await loaded('acheng','preview');
    await expect(page.locator('[data-library-id=deepseek] picture source')).toHaveCount(0);
    await page.emulateMedia({reducedMotion:'reduce'});
    await loaded('deepseek','S');
    await loaded('acheng','S');

    // Return a network failure for the configured WebP and a real PNG for its still fallback.
    await app.evaluate(({protocol,net},png)=>{
      protocol.unhandle('studio-asset');
      protocol.handle('studio-asset',request=>{
        const url=new URL(request.url);
        return url.searchParams.get('id')==='acheng'&&url.searchParams.get('role')==='S'?
          net.fetch(png):new Response(null,{status:404});
      });
    },new URL('./fixtures/walk-S/000.png',import.meta.url).href);
    await page.emulateMedia({reducedMotion:'no-preference'});
    await page.reload();
    await loaded('acheng','S');
    await expect(page.locator('[data-library-id=acheng] picture source')).toHaveCount(0);
  } finally {
    await cleanupDesktop(app);
    await rm(root,{recursive:true,force:true,maxRetries:3});
  }
});

test('a built-in project has both library actions and can export a local template share',async()=>{
  const root=await mkdtemp(path.join(tmpdir(),'h3-project-share-'));
  const profile=path.join(root,'profile'), target=path.join(root,'project'), output=path.join(root,'exports');
  await Promise.all([preset(profile),mkdir(target),mkdir(output)]);
  let app;
  try {
    app=await launch(profile);
    const page=await app.firstWindow();
    const library=page.getByRole('region',{name:'Case library'});
    const card=library.locator('[data-library-id=gatekeeper-pixel64]');
    await expect(card).toHaveCount(1);
    await expect(card.getByRole('button',{name:/Open the .* sample/})).toBeVisible();
    await pickFolder(app,target);
    await card.getByRole('button',{name:'Use as template',exact:true}).click();
    await page.getByRole('button',{name:'Share',exact:true}).click();
    await page.getByRole('menuitem',{name:'Export share package…'}).click();
    const dialog=page.getByRole('dialog',{name:'Export share package',exact:true});
    await dialog.getByLabel('Library ID',{exact:true}).fill('desktop-share-test');
    await dialog.getByLabel('Credit',{exact:true}).fill('Test studio');
    await dialog.getByLabel('Sharing terms',{exact:true}).fill('Test fixture');
    await expect(dialog.getByLabel('Contents')).toHaveValue('template');
    await pickFolder(app,output);
    await dialog.getByRole('button',{name:'Export share package',exact:true}).click();
    await expect(dialog).toBeHidden();
    const packageBytes=await readFile(path.join(output,'desktop-share-test-r1.h3share.zip'));
    expect(packageBytes.subarray(0, 4)).toEqual(Buffer.from([0x50,0x4b,0x03,0x04]));
    expect(packageBytes.includes(Buffer.from('definition.zip'))).toBe(true);
    expect(packageBytes.includes(Buffer.from('results.zip'))).toBe(false);
    await expect(page.getByText(/Saved share package to/)).toBeVisible();
  } finally {
    await cleanupDesktop(app);
    await rm(root,{recursive:true,force:true,maxRetries:3});
  }
});

test('the case library filters by theme and motion, and keeps saved and imported cases apart',async({},testInfo)=>{
  const root=await mkdtemp(path.join(tmpdir(),'h3-cases-'));
  const profile=path.join(root,'profile'), first=path.join(root,'first'), second=path.join(root,'second'), output=path.join(root,'out');
  await Promise.all([preset(profile),mkdir(first),mkdir(second),mkdir(output)]);
  // The site's filters, as the last online check left them; built-in entries are placed by the same ids.
  const name=(en)=>({en,'zh-CN':en});
  await mkdir(path.join(profile,'workshop','project-library'),{recursive:true});
  await writeFile(path.join(profile,'workshop','project-library','index.json'),JSON.stringify({checked:Date.now()/1000,index:{
    schema:'h3studio.project-library',version:1,entries:[],
    facets:{theme:[{id:'original',name:name('Original characters')},{id:'fantasy',name:name('Dungeon fantasy')}],
      motion:[{id:'walk-run',name:name('Walk and run')},{id:'idle',name:name('Idle')}]},
    placement:{acheng:{theme:'original',motion:['walk-run','idle']},moon:{theme:'original',motion:['walk-run','idle']},
      'gatekeeper-original':{theme:'fantasy',motion:['walk-run']},'gatekeeper-pixel64':{theme:'fantasy',motion:['walk-run']}}}}));
  let app;
  try {
    app=await launch(profile);
    const page=await app.firstWindow();
    const library=page.getByRole('region',{name:'Case library'});
    const theme=library.getByRole('group',{name:'Theme'}), motion=library.getByRole('group',{name:'Motion'});
    const cards=library.locator('[data-library-id]');
    // Without a filter the cases stand on one shelf per theme; deepseek has no placement and goes to Other.
    await expect(library.getByRole('region',{name:'Original characters'}).locator('[data-library-id]')).toHaveCount(2);
    await expect(library.getByRole('region',{name:'Other'}).locator('[data-library-id=deepseek]')).toHaveCount(1);
    await theme.getByRole('button',{name:/^Dungeon fantasy/}).click();
    await expect(cards).toHaveCount(2);
    await expect(motion.getByRole('button',{name:/^Idle/})).toBeDisabled();
    await theme.getByRole('button',{name:/^All/}).focus();
    await page.keyboard.press('Enter');
    await expect(theme.getByRole('button',{name:/^All/})).toHaveAttribute('aria-pressed','true');
    await motion.getByRole('button',{name:/^Idle/}).click();
    await expect(cards).toHaveCount(2);
    await library.getByRole('searchbox',{name:'Search names and summaries'}).fill('whale');
    await expect(library.getByText('No cases match.')).toBeVisible();
    await library.getByRole('button',{name:'Clear filters'}).click();
    await expect(cards).toHaveCount(5);
    await page.screenshot({path:testInfo.outputPath('case-library.png'),animations:'disabled'});

    await pickFolder(app,first);
    await library.locator('[data-library-id=gatekeeper-pixel64]').getByRole('button',{name:'Use as template',exact:true}).click();
    await expect.poll(async()=>(await state(page)).project?.root).toBe(first);
    await page.getByRole('button',{name:'Share',exact:true}).click();
    await page.getByRole('menuitem',{name:'Save to My cases…'}).click();
    let save=page.getByRole('dialog',{name:'Save to My cases'});
    await expect(save.getByRole('checkbox',{name:'Include the finished versions'})).toBeDisabled();
    await save.getByLabel('Name',{exact:true}).fill('Gatekeeper base');
    await save.getByRole('button',{name:'Save to My cases'}).click();
    await expect(save).toBeHidden();
    await expect(page.getByText('Saved to My cases.')).toBeVisible();
    // Saving again offers to update the case this project made.
    await page.getByRole('button',{name:'Share',exact:true}).click();
    await page.getByRole('menuitem',{name:'Save to My cases…'}).click();
    save=page.getByRole('dialog',{name:'Save to My cases'});
    await expect(save.getByLabel('Save as')).toHaveValue(/^r-/);
    await expect(save.getByLabel('Name',{exact:true})).toHaveValue('Gatekeeper base');
    await save.getByRole('button',{name:'Update case'}).click();
    await expect(save).toBeHidden();
    await expect.poll(async()=>(await state(page)).library.mine.length).toBe(1);

    await page.getByRole('button',{name:'Share',exact:true}).click();
    await page.getByRole('menuitem',{name:'Export share package…'}).click();
    const share=page.getByRole('dialog',{name:'Export share package',exact:true});
    await share.getByLabel('Library ID',{exact:true}).fill('cases-test');
    await share.getByLabel('Credit',{exact:true}).fill('Test studio');
    await share.getByLabel('Sharing terms',{exact:true}).fill('Test fixture');
    await pickFolder(app,output);
    await share.getByRole('button',{name:'Export share package',exact:true}).click();
    await expect(share).toBeHidden();

    await page.getByRole('button',{name:'New project',exact:true}).click();
    const dialog=page.getByRole('dialog',{name:'New project'});
    await dialog.getByRole('tab',{name:/My cases/}).click();
    await picks(app,[path.join(output,'cases-test-r1.h3share.zip')]);
    await dialog.getByRole('button',{name:'Import share…'}).click();
    const mine=dialog.locator('[data-case-id]');
    await expect(mine).toHaveCount(2);
    await expect(dialog.getByText(/^Imported ·/)).toBeVisible();
    await expect(dialog.getByText(/^From your project · saved/)).toBeVisible();
    await page.screenshot({path:testInfo.outputPath('my-cases.png'),animations:'disabled'});

    const imported=mine.filter({hasText:'Imported'});
    await imported.getByRole('button',{name:/^More for/}).click();
    await page.getByRole('menuitem',{name:'Rename'}).click();
    const rename=page.getByRole('dialog',{name:'Rename case'});
    await rename.getByLabel('Name',{exact:true}).fill('Shared gatekeeper');
    await rename.getByRole('button',{name:'Save',exact:true}).click();
    await expect(dialog.getByText('Shared gatekeeper')).toBeVisible();
    page.once('dialog',prompt=>void prompt.accept());
    await mine.filter({hasText:'Shared gatekeeper'}).getByRole('button',{name:/^More for/}).click();
    await page.getByRole('menuitem',{name:'Delete'}).click();
    await expect(mine).toHaveCount(1);
    // Escape clears the search before it closes the dialog, and a menu closed with Escape gives focus back.
    const search=dialog.getByRole('searchbox',{name:'Search names and summaries'});
    await search.fill('gate');
    await search.press('Escape');
    await expect(search).toHaveValue('');
    await expect(dialog).toBeVisible();
    const more=mine.first().getByRole('button',{name:/^More for/});
    await more.click();
    await page.keyboard.press('Escape');
    await expect(more).toBeFocused();
    await expect(dialog).toBeVisible();

    await pickFolder(app,second);
    await mine.first().getByRole('button',{name:/^Gatekeeper base Use as template/}).click();
    await expect.poll(async()=>(await state(page)).project?.root).toBe(second);
    const made=(await state(page)).project;
    // The user's own case: its pictures are not marked as a template's.
    expect(made.images.some(image=>image.provenance.template)).toBe(false);
  } finally {
    await cleanupDesktop(app);
    await rm(root,{recursive:true,force:true,maxRetries:3});
  }
});

test('changing a reference shows what still uses the old picture, and a template character can be dropped',async({},testInfo)=>{
  const root=await mkdtemp(path.join(tmpdir(),'h3-stale-references-'));
  const profile=path.join(root,'profile'), target=path.join(root,'project');
  await Promise.all([preset(profile),mkdir(target)]);
  const figure=path.join(root,'mine.png');
  await writeFile(figure,png(420,860,(x,y)=>x>=30&&x<390&&y>=30&&y<830?[190,40,60,255]:[0,0,0,0],true));
  let app;
  try {
    app=await launch(profile);
    const page=await app.firstWindow();
    await pickFolder(app,target);
    await page.getByRole('region',{name:'Case library'}).locator('[data-library-id=gatekeeper-original]')
      .getByRole('button',{name:'Use as template',exact:true}).click();
    await expect.poll(async()=>(await state(page)).project?.preset).toBe('gatekeeper-original');
    const project=(await state(page)).project, node=project.action_nodes[0];
    const design=card(page,'design'), motion=card(page,node.id);
    const left=design.getByTestId('template-left'), sent=motion.getByTestId('sent-references');
    const dialog=page.getByTestId('leftover-dialog');
    await expect(left).toContainText('This project uses the template');
    await expect(sent).toContainText('Uses the project');

    // A waiting take holds the pictures it was queued with; this machine has no H3, so the row is written directly.
    await page.evaluate(id=>window.studio.call('queue.pause',{project:id,paused:true}),project.id);
    const master=project.images.find(image=>image.id===project.masters.S);
    const view=project.images.find(image=>image.id===master.provenance.source)??master;
    const identity=project.images.find(image=>image.id===project.identity);
    const waiting='e'.repeat(32);
    const db=new DatabaseSync(path.join(project.root,'studio.sqlite'),{timeout:5000});
    try {
      db.prepare("INSERT INTO job(id,kind,created,spec,state) VALUES (?,'h3',?,?,'queued')").run(waiting,Date.now()/1000,
        JSON.stringify({label:'Walk S',action:'walk',direction:'S',action_id:node.id,master:{id:master.id},
          generation_reference:{sha256:view.sha256},identity_reference:{sha256:identity.sha256}}));
    } finally {db.close();}
    await jump(page,node.id);
    await motion.getByLabel('Direction to edit or generate').selectOption('S');
    const editor=await parameters(page,motion);
    await editor.getByLabel('Direction image',{exact:true}).selectOption(view.id);
    await closeEditor(editor);
    await expect(sent).toHaveAttribute('data-own','true');
    await expect(sent).toContainText('its own reference pictures');

    await jump(page,'design');
    await picks(app,[figure]);
    await design.getByRole('button',{name:'South',exact:true}).click();
    await viewer(page).getByRole('button',{name:'Replace S reference…',exact:true}).click();
    await expect(dialog).toContainText('Motions with that picture of their own (1)');
    await expect(dialog).toContainText('Waiting tasks (1)');
    for(const box of await dialog.getByRole('checkbox').all())await expect(box).toBeChecked();
    await page.screenshot({path:testInfo.outputPath('leftover-dialog.png'),animations:'disabled'});
    await dialog.getByRole('checkbox').nth(1).click();
    await dialog.getByRole('button',{name:'Apply',exact:true}).click();
    await expect(dialog).toBeHidden();
    await page.keyboard.press('Escape');
    await expect(sent).not.toHaveAttribute('data-own','true');
    await page.getByRole('button',{name:'Save Project',exact:true}).click();
    await expect(unsaved(page)).toHaveCount(0);
    expect((await state(page)).project.action_nodes[0].overrides.S?.view_id??'').toBe('');
    await expect(left).toHaveAttribute('data-mixed','true');
    await expect(left).toContainText('NE');

    // The task that was left alone says so and offers both ways.
    setJobState(project.root,waiting,'failed','Broken');
    await page.getByRole('button',{name:/^Task queue ·/}).click();
    const task=page.getByTestId('task-outdated');
    await expect(task).toBeVisible();
    await expect(page.getByRole('button',{name:'Generate with current references',exact:true})).toBeVisible();
    await expect(page.getByRole('button',{name:'Retry with the earlier pictures',exact:true})).toBeVisible();
    await page.screenshot({path:testInfo.outputPath('task-outdated.png'),animations:'disabled'});
    await page.getByRole('button',{name:/^Task queue ·/}).click();

    await jump(page,'design');
    await page.screenshot({path:testInfo.outputPath('template-left.png'),animations:'disabled'});
    page.once('dialog',box=>box.accept());
    await left.getByRole('button',{name:'Use my own character…',exact:true}).click();
    await expect.poll(async()=>Object.keys((await state(page)).project.masters)).toEqual(['S']);
    await expect(left).toHaveCount(0);
    const own=(await state(page)).project;
    expect(own.identity).toBeNull();
    expect(own.action_nodes.map(row=>row.id)).toEqual(project.action_nodes.map(row=>row.id));

    // Removing the last picture leaves the direction empty; nothing brings the old one back.
    await design.getByRole('button',{name:'South',exact:true}).click();
    page.once('dialog',box=>box.accept());
    await viewer(page).getByRole('button',{name:'Remove S reference',exact:true}).click();
    await expect(viewer(page).getByText('No S reference yet.')).toBeVisible();
    expect((await state(page)).project.masters).toEqual({});
    await page.keyboard.press('Escape');
    await expect(sent).toHaveCount(0);
  } finally {
    await cleanupDesktop(app);
    await rm(root,{recursive:true,force:true,maxRetries:3});
  }
});

test('a small direction picture asks for its size in the first frame and can be switched later',async({},testInfo)=>{
  const root=await mkdtemp(path.join(tmpdir(),'h3-fit-reference-'));
  const profile=path.join(root,'profile'), target=path.join(root,'project');
  await Promise.all([preset(profile),mkdir(target)]);
  const figure=async(name,w,h,color)=>{
    const file=path.join(root,name);
    await writeFile(file,png(w+20,h+20,(x,y)=>x>=10&&x<w+10&&y>=10&&y<h+10?color:[0,0,0,0],true));
    return file;
  };
  const [big,small]=await Promise.all([figure('big.png',300,700,[40,60,190,255]),figure('small.png',90,230,[190,40,60,255])]);
  let app;
  try {
    app=await launch(profile);
    const page=await app.firstWindow();
    await pickFolder(app,target);
    await page.getByRole('button',{name:'New project (your own character)'}).click();
    await expect(card(page,'design')).toBeVisible();
    const walk=(await state(page)).project.action_nodes[0];
    const motion=card(page,walk.id), held=motion.getByTestId('first-frame-size');
    const check=page.getByTestId('image-check'), choice=page.getByTestId('image-check-fit');
    const images=async()=>(await state(page)).project.images.filter(image=>image.provenance.provider==='imported-png');

    // A large picture needs no question.
    await picks(app,[big]);
    await importDirection(page,'S','South');
    await expect.poll(async()=>(await images()).length).toBe(1);
    await expect(check).toBeHidden();
    await expect(viewer(page).getByTestId('reference-fit')).toHaveCount(0);

    // A small one is imported only after an explicit choice; cancelling imports nothing.
    await picks(app,[small]);
    await viewer(page).getByRole('button',{name:'East',exact:true}).click();
    const upload=viewer(page).getByRole('button',{name:'Import E reference PNG'});
    await upload.click();
    await expect(choice).toBeVisible();
    await expect(check).toContainText('The character is 230 px tall');
    const confirm=check.getByRole('button',{name:'Import as it is',exact:true});
    await expect(confirm).toBeDisabled();
    for(const radio of await choice.getByRole('radio').all())await expect(radio).not.toBeChecked();
    for(const img of await choice.locator('img').all())await expect.poll(()=>img.evaluate(el=>el.naturalWidth)).toBe(768);
    await page.screenshot({path:testInfo.outputPath('fit-choice.png'),animations:'disabled'});
    await check.getByRole('button',{name:'Choose another image'}).click();
    expect(await images()).toHaveLength(1);

    // Everything stays reachable in the smallest supported window.
    await app.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows()[0].setSize(1024,768));
    await upload.click();
    await expect(choice).toBeVisible();
    await page.screenshot({path:testInfo.outputPath('fit-choice-small.png'),animations:'disabled'});
    await expect(check.getByRole('button',{name:'Choose another image'})).toBeInViewport({ratio:1});
    await choice.getByRole('radio',{name:'Keep the original size · 230 px'}).check();
    await confirm.click();
    await expect.poll(async()=>(await images()).map(image=>image.fit??null).sort()).toEqual([null,'original'].sort());
    const fit=viewer(page).getByTestId('reference-fit');
    await expect(fit).toContainText('230 px tall');
    await expect(fit.getByRole('button',{name:'Keep original size'})).toHaveAttribute('aria-pressed','true');
    await page.screenshot({path:testInfo.outputPath('fit-viewer.png'),animations:'disabled'});
    await page.keyboard.press('Escape');
    await expect(held).toContainText('Drawn at 230 px instead of 600 px');
    await expect(held).toContainText('E');
    await page.screenshot({path:testInfo.outputPath('fit-held.png'),animations:'disabled'});

    await card(page,'design').getByRole('button',{name:'East',exact:true}).click();
    await fit.getByRole('button',{name:'Fit to canvas'}).click();
    await expect(fit.getByRole('button',{name:'Fit to canvas'})).toHaveAttribute('aria-pressed','true');
    await page.keyboard.press('Escape');
    await expect(held).toHaveCount(0);
    expect((await images()).find(image=>image.label==='small').fit).toBe('canvas');
  } finally {
    await cleanupDesktop(app);
    await rm(root,{recursive:true,force:true,maxRetries:3});
  }
});

test('recommended Gatekeeper templates keep their own eight directions and default sizes',async()=>{
  const root=await mkdtemp(path.join(tmpdir(),'h3-gatekeeper-templates-'));
  const profile=path.join(root,'profile');
  await preset(profile,'zh-CN');
  let app;
  try {
    app=await launch(profile);
    const page=await app.firstWindow();
    for(const [i,[id,name,sizes]] of [
      ['gatekeeper-pixel64','守门人 · 64*64 真像素生成',[64]],
      ['gatekeeper-original','守门人 · 原始头身',[128,256]]
    ].entries()){
      const dest=path.join(root,id);
      await mkdir(dest);
      await pickFolder(app,dest);
      if(i)await page.getByRole('button',{name:'新建项目',exact:true}).click();
      await expect(page.getByLabel('动作模板',{exact:true})).toHaveValue('recommended');
      await page.getByRole('button',{name:/完整人设/}).filter({hasText:name}).click();
      await expect.poll(async()=>(await state(page)).project?.preset).toBe(id);
      const snapshot=(await state(page)).project;
      expect(snapshot.name).toBe(name);
      expect(Object.keys(snapshot.masters)).toHaveLength(8);
      expect(snapshot.identity).toBeTruthy();
      expect(snapshot.action_nodes.map(n=>[n.name,n.directions.length,n.common.steps])).toEqual([['01 探路 · 果断快步',8,40]]);
      expect(snapshot.canvas_draft.export_sizes).toEqual(sizes);
    }
  } finally {
    await cleanupDesktop(app);
    await rm(root,{recursive:true,force:true,maxRetries:3});
  }
});

for(const [id,title,sizes] of [
  ['gatekeeper-pixel64-v1','Dungeon Gatekeeper · 64×64 True Pixel Generation',[64]],
  ['gatekeeper-original-v1','Dungeon Gatekeeper · Original Proportions',[128,256]]
]){
  test(`offline Gatekeeper sample opens and exports eight walk loops · ${id}`,async()=>{
    test.setTimeout(180_000);
    const root=await mkdtemp(path.join(tmpdir(),'h3-gatekeeper-offline-'));
    const profile=path.join(root,'profile');
    let app;
    try {
      await preset(profile);
      app=await launch(profile,{...process.env,RIFT_FRAME_DEV_RUNTIME:''});
      const page=await app.firstWindow();
      await page.getByRole('button',{name:`Open the ${title} sample`,exact:true}).click();
      await expect.poll(async()=>{
        const s=await state(page);
        return {id:s.project?.sample,renders:s.project?.renders.length};
      },{timeout:100_000}).toEqual({id,renders:8});
      const s=await state(page);
      expect(s.h3?.phase).not.toBe('ready');
      expect(s.project.canvas_draft.export_sizes).toEqual(sizes);
      expect(s.project.jobs.map(j=>[j.kind,j.state])).toEqual(Array.from({length:8},()=>['pixels','done']));
      expect(s.project.renders.map(r=>r.variants.map(v=>v.size))).toEqual(Array.from({length:8},()=>sizes));
      const guide=page.getByRole('complementary',{name:'Next step'});
      await guide.getByRole('button',{name:'Show',exact:true}).click();
      const dest=path.join(root,'export');
      await mkdir(dest);
      await pickFolder(app,dest);
      await card(page,'export').getByRole('button',{name:'Export finished versions · 8',exact:true}).click();
      await expect(page.getByRole('status').filter({hasText:'Saved to'})).toBeVisible();
      const [folder]=await readdir(dest);
      const manifest=JSON.parse(await readFile(path.join(dest,folder,'character.json'),'utf8'));
      expect(manifest.clips.map(c=>c.direction).sort()).toEqual(['E','N','NE','NW','S','SE','SW','W']);
      for(const c of manifest.clips)expect(c.variants.map(v=>v.size)).toEqual(sizes);
    } finally {
      await cleanupDesktop(app);
      await rm(root,{recursive:true,force:true,maxRetries:3});
    }
  });
}

test('start cards lead into the sample, the guide follows its progress and reset keeps a backup', async () => {
  const root=await mkdtemp(path.join(tmpdir(),'h3-onboarding-'));
  const profile=path.join(root,'profile');
  let app;
  try {
    await preset(profile);
    app=await launch(profile,{...process.env,RIFT_FRAME_DEV_RUNTIME:''});
    const page=await app.firstWindow();
    await expect(page.getByRole('button',{name:'Get H3 ready',exact:true})).toBeVisible();
    await expect(page.getByText('Generating needs H3',{exact:true})).toHaveCount(5);
    await page.getByRole('button',{name:'Open the DeepSeek Whale Girl sample',exact:true}).click();
    const guide=page.getByRole('complementary',{name:'Next step'});
    await expect(guide).toBeVisible();
    await expect(guide.getByRole('button',{name:'Reset sample'})).toBeVisible();
    await expect(guide.getByText('Finished versions are ready. Export them all from the export card.')).toBeVisible({timeout:90_000});
    await guide.getByRole('button',{name:'Show',exact:true}).click();
    await expect(card(page,'export')).toHaveAttribute('data-selected','true');
    const motion=card(page,(await state(page)).project.action_nodes[0].id);
    await expect(motion.getByRole('button',{name:'Generate',exact:true})).toHaveAttribute('title',/H3/);

    const output=card(page,'export');
    const exportAll=output.getByRole('button',{name:/^Export finished versions · \d+$/});
    await expect(exportAll).toHaveText(/· 19$/);
    const folder=path.join(root,'exports');
    await mkdir(folder);
    await pickFolder(app,folder);
    await app.evaluate(({shell})=>{globalThis.revealed=[];shell.showItemInFolder=item=>globalThis.revealed.push(item);});
    await exportAll.click();
    const saved=page.getByRole('status').filter({hasText:'Saved to'});
    await expect(saved).toBeVisible();
    const [bundle]=await readdir(folder);
    const manifest=JSON.parse(await readFile(path.join(folder,bundle,'character.json'),'utf8'));
    expect(manifest.clips).toHaveLength(19);
    expect(manifest.formats).toEqual(['frames','atlas','webp']);
    const meta=JSON.parse(await readFile(path.join(folder,bundle,manifest.clips[0].metadata),'utf8'));
    expect(meta.schema).toBe('h3-studio-clip-metadata');
    expect(meta.source.sample).toBe(true);
    await readFile(path.join(folder,bundle,'SHA256SUMS.txt'),'utf8');
    await page.getByRole('button',{name:'Show in folder'}).click();
    // Exports report the canonical path (Windows temp may be an 8.3 short name).
    await expect.poll(()=>app.evaluate(()=>globalThis.revealed)).toEqual([path.join(await realpath(folder),bundle)]);
    expect(await page.evaluate(()=>window.studio.reveal('/etc/passwd'))).toBe(false);
    await page.getByRole('button',{name:'Dismiss notice'}).click();

    await expect.poll(async()=>(await state(page)).project.jobs.some(job=>['queued','running'].includes(job.state))).toBe(false);
    await page.evaluate(()=>{window.confirm=()=>true;});
    await guide.getByRole('button',{name:'Reset sample'}).click();
    await expect.poll(async()=>(await readdir(path.join(profile,'workshop','examples'))).filter(name=>name.includes('-backup-')).length).toBe(1);
    await expect(page.getByRole('complementary',{name:'Next step'})).toBeVisible();
    await page.getByRole('complementary',{name:'Next step'}).getByRole('button',{name:'Hide guide'}).click();
    await expect(page.getByRole('complementary',{name:'Next step'})).toHaveCount(0);
  } finally {
    await cleanupDesktop(app);
    await rm(root,{recursive:true,force:true,maxRetries:3});
  }
});

test('opaque sample clip explains both matting paths and round-trips through an external tool', async ({},testInfo) => {
  const root=await mkdtemp(path.join(tmpdir(),'h3-matte-'));
  const profile=path.join(root,'profile');
  let app;
  try {
    await preset(profile);
    app=await launch(profile,{...process.env,RIFT_FRAME_DEV_RUNTIME:''});
    const page=await app.firstWindow();
    await page.getByRole('button',{name:'Open the DeepSeek Whale Girl sample',exact:true}).click();
    await expect(page.getByRole('heading',{name:'Character references'})).toBeVisible();
    const raw=(await state(page)).project.sources.find(s=>s.mode==='toonout');
    expect(raw.label).toBe('Raw H3 · Walk · S');
    const id='pixel-'+raw.id;
    await jump(page,id);
    const panel=card(page,id);
    const choice=panel.getByRole('radiogroup',{name:'Matting'});
    await expect(choice.getByRole('radio',{name:/Built-in ToonOut/})).toBeVisible();
    await choice.getByRole('radio',{name:/Matting workshop or another tool/}).click();
    await panel.getByText('Use another tool (file round trip)').click();

    const exports=path.join(root,'for matting');
    await mkdir(exports);
    await pickFolder(app,exports);
    await app.evaluate(({shell})=>{globalThis.revealed=[];shell.showItemInFolder=item=>globalThis.revealed.push(item);});
    await panel.getByRole('button',{name:'Export raw frames (ZIP)'}).click();
    await expect(page.getByRole('status').filter({hasText:'Raw frames saved to'})).toBeVisible();
    const [zip]=await readdir(exports);
    expect(zip).toMatch(/-for-matting-.*\.zip$/);
    await page.getByRole('button',{name:'Show in folder'}).click();
    await expect.poll(()=>app.evaluate(()=>globalThis.revealed)).toEqual([path.join(await realpath(exports),zip)]);
    await page.getByRole('button',{name:'Dismiss notice'}).click();

    // The sample's ToonOut foreground of the same take stands in for the tool's transparent result.
    const matted=path.join(root,'matted');
    await mkdir(matted);
    const foreground=await sampleForeground(profile);
    expect(foreground).toHaveLength(raw.frames.length);
    for(let i=0;i<raw.frames.length;i++)
      await writeFile(path.join(matted,String(i).padStart(3,'0')+'.png'),await readFile(foreground[i]));
    await pickFolder(app,matted);
    await panel.getByRole('button',{name:'Import result folder'}).click();
    await expect(page.getByRole('status').filter({hasText:'Imported the matting result'})).toBeVisible();
    const derived=(await state(page)).project.sources.find(s=>s.provenance.derived_from===raw.id);
    expect(derived).toMatchObject({mode:'rgba',direction:raw.direction,provenance:{provider:'external-matte',branch:raw.id}});
    // Following the newest raw clip, the card switches to the matted version by itself.
    const version=panel.getByLabel('Raw version',{exact:true});
    await expect(version).toHaveValue('');
    await expect(panel.getByText('Matted outside Studio',{exact:true})).toBeVisible();
    await expect(version.locator('option:checked')).toHaveText(/Automatic · newest raw clip .*Matted externally/);
    await panel.getByRole('button',{name:'Compare with the raw frames'}).click();
    await expect(panel.locator('.matte-compare .clip-strip')).toHaveCount(2);
    await panel.getByRole('button',{name:'Finish',exact:true}).click();
    await expect.poll(async()=>(await state(page)).project.renders.some(r=>r.source===derived.id),{timeout:60_000}).toBe(true);

    // Picking the older clip pins it: rendering uses exactly what the card shows.
    const pinned=panel.getByTestId('raw-pinned');
    await expect(pinned).toHaveCount(0);
    await version.selectOption(raw.id);
    await expect(pinned).toContainText('A newer raw clip');
    await page.screenshot({path:testInfo.outputPath('pinned-version.png'),animations:'disabled'});
    await expect(version).toHaveValue(raw.id);
    // The opaque clip needs ToonOut, which this profile lacks: the card says so next to the disabled button.
    await expect(panel.getByRole('button',{name:'Finish',exact:true})).toBeDisabled();
    const blocked=panel.getByTestId('render-blocked');
    await expect(blocked).toContainText('Choose or install a local H3 runtime');
    await expect(blocked.getByRole('button',{name:'Open H3 settings'})).toBeVisible();
    await pinned.getByRole('button',{name:'Use the newest'}).click();
    await expect(version).toHaveValue('');
    await expect(pinned).toHaveCount(0);
  } finally {
    await cleanupDesktop(app);
    await rm(root,{recursive:true,force:true,maxRetries:3});
  }
});

// Minimal STORED zip writer for test fixtures.
function storedZip(files) {
  const locals=[], central=[];
  let offset=0;
  for(const [name,content] of Object.entries(files)){
    const data=Buffer.from(content), file=Buffer.from(name), crc=crc32(data);
    const head=Buffer.alloc(30);
    head.writeUInt32LE(0x04034b50,0);head.writeUInt16LE(20,4);head.writeUInt32LE(crc,14);
    head.writeUInt32LE(data.length,18);head.writeUInt32LE(data.length,22);head.writeUInt16LE(file.length,26);
    const entry=Buffer.alloc(46);
    entry.writeUInt32LE(0x02014b50,0);entry.writeUInt16LE(20,4);entry.writeUInt16LE(20,6);entry.writeUInt32LE(crc,16);
    entry.writeUInt32LE(data.length,20);entry.writeUInt32LE(data.length,24);entry.writeUInt16LE(file.length,28);entry.writeUInt32LE(offset,42);
    locals.push(head,file,data);central.push(entry,file);
    offset+=head.length+file.length+data.length;
  }
  const size=central.reduce((n,b)=>n+b.length,0), end=Buffer.alloc(22);
  end.writeUInt32LE(0x06054b50,0);end.writeUInt16LE(central.length/2,8);end.writeUInt16LE(central.length/2,10);
  end.writeUInt32LE(size,12);end.writeUInt32LE(offset,16);
  return Buffer.concat([...locals,...central,end]);
}

// Stands in for chroma-key-workbench-web: speaks h3studio.matting/1 through window.h3studioHost.
const fakeWorkshop=`<!doctype html><meta charset="utf-8"><title>Fake workshop</title><p id="state">waiting</p><script>
const P='h3studio.matting/1';
window.h3studioHost.onMessage(m=>{if(m.type==='load'){window.job=m;document.getElementById('state').textContent='loaded '+m.label+' '+m.zip.byteLength;}});
window.sendBack=bytes=>window.h3studioHost.send({protocol:P,type:'result',job_id:window.job.job_id,zip:new Uint8Array(bytes).buffer,recipe:{},tool:{name:'spoofed',version:'0'}});
window.h3studioHost.send({protocol:P,type:'hello',tool:{name:'fake',version:'9.9.9'}});
</script>`;

test('the embedded matting workshop gets the raw frames and its result becomes a new version', async () => {
  const root=await mkdtemp(path.join(tmpdir(),'h3-workshop-'));
  const profile=path.join(root,'profile');
  const tool=path.join(root,'tool');
  let app;
  try {
    await preset(profile);
    await mkdir(tool);
    const zip=storedZip({'index.html':fakeWorkshop});
    await writeFile(path.join(tool,'matting-web-9.9.9.zip'),zip);
    await writeFile(path.join(tool,'studio-manifest.json'),JSON.stringify({schema:'h3studio.matting-tool',schema_version:1,
      name:'fake-workshop',version:'9.9.9',protocol:'h3studio.matting/1',entry:'index.html',zip:'matting-web-9.9.9.zip',
      size:zip.length,sha256:createHash('sha256').update(zip).digest('hex')}));
    // The update check must stay local: a refused port, then the bundled copy opens.
    app=await launch(profile,{...process.env,RIFT_FRAME_DEV_RUNTIME:'',RIFT_FRAME_MATTING_TOOL:tool,
      RIFT_FRAME_MATTING_URL:'https://127.0.0.1:9/studio-manifest.json'});
    const page=await app.firstWindow();
    await page.getByRole('button',{name:'Open the DeepSeek Whale Girl sample',exact:true}).click();
    await expect(page.getByRole('heading',{name:'Character references'})).toBeVisible();
    // Slow CPU runners: let the sample's pixel batch finish so the import is not starved.
    await expect.poll(async()=>(await state(page)).project.jobs.some(job=>['queued','running'].includes(job.state)),
      {timeout:120_000}).toBe(false);
    // Import errors open a dialog on the workshop window; record them instead of blocking.
    await app.evaluate(({dialog})=>{globalThis.mattingErrors=[];
      dialog.showMessageBox=async(_,options)=>{globalThis.mattingErrors.push(`${options.message} ${options.detail??''}`);return {response:0};};});
    const raw=(await state(page)).project.sources.find(s=>s.mode==='toonout');
    const id='pixel-'+raw.id;
    await jump(page,id);
    const panel=card(page,id);
    await panel.getByRole('radiogroup',{name:'Matting'}).getByRole('radio',{name:/Matting workshop/}).click();
    await expect(panel.getByText('Workshop v9.9.9',{exact:false})).toBeVisible();
    const opened=app.waitForEvent('window');
    await panel.getByRole('button',{name:'Open the matting workshop'}).click();
    const workshop=await opened;
    await expect(workshop.locator('#state')).toHaveText(/^loaded Raw H3 · Walk · S .* \d+$/);
    expect(await workshop.evaluate(()=>typeof window.studio)).toBe('undefined');
    await expect(panel.getByRole('button',{name:'Matting workshop is open…'})).toBeDisabled();

    const frames={};
    const rows=[];
    const foreground=await sampleForeground(profile);
    for(let i=0;i<raw.frames.length;i++){
      const name='frames/'+String(i).padStart(5,'0')+'.png';
      frames[name]=await readFile(foreground[i]);
      rows.push({path:name,duration_ms:42});
    }
    frames['animation.json']=JSON.stringify({version:1,size:raw.size,loop:true,frames:rows});
    const result=storedZip(frames);
    await workshop.evaluate(bytes=>window.sendBack(bytes),Array.from(result));
    // Success closes the workshop; a failed import shows a dialog instead (recorded above).
    await expect.poll(async()=>workshop.isClosed()||(await app.evaluate(()=>globalThis.mattingErrors.length))>0,
      {timeout:120_000}).toBe(true);
    expect(await app.evaluate(()=>globalThis.mattingErrors)).toEqual([]);
    await expect.poll(async()=>(await state(page)).project.sources.some(s=>s.provenance.derived_from===raw.id)).toBe(true);
    const derived=(await state(page)).project.sources.find(s=>s.provenance.derived_from===raw.id);
    // Tool identity comes from the verified manifest, not from what the page claims.
    expect(derived.provenance.tool).toEqual({name:'fake-workshop',version:'9.9.9'});
    await expect(panel.getByLabel('Raw version',{exact:true})).toHaveValue('');
    await expect(panel.getByText('Matted outside Studio with fake-workshop 9.9.9')).toBeVisible();
    expect(await readdir(path.join(profile,'workshop','tools','matting'))).toEqual(['9.9.9']);
    expect((await state(page)).matting).toMatchObject({url:'https://127.0.0.1:9/studio-manifest.json',error:'matting.offline',version:'9.9.9'});
  } finally {
    await cleanupDesktop(app);
    await rm(root,{recursive:true,force:true,maxRetries:3});
  }
});

// Stands in for Beat Cel: gets a .beatcel project, holds the first frame, repairs the third, and sends that back.
const fakeEditor=`<!doctype html><meta charset="utf-8"><title>Fake editor</title><p id="state">waiting</p><script>
const P='h3studio.cadence/1';
window.h3studioHost.onMessage(m=>{if(m.type==='load'){window.job=m;document.getElementById('state').textContent='loaded '+m.label+' '+m.rate;}});
window.received=()=>Array.from(new Uint8Array(window.job.zip));
window.sendBack=bytes=>window.h3studioHost.send({protocol:P,type:'result',job_id:window.job.job_id,zip:new Uint8Array(bytes).buffer});
window.h3studioHost.send({protocol:P,type:'hello',tool:{name:'fake',version:'9.9.9'}});
</script>`;

/** One imported and finished nine-frame clip, with the timing editor in `tool` (a build folder) or the stand-in above. */
async function clipWithEditor(root, tool) {
  const data=path.join(root,'studio'), target=path.join(root,'project'), out=path.join(root,'exports');
  for(const folder of [target,out])await mkdir(folder);
  await preset(data);
  if(!tool){
    tool=path.join(root,'tool');
    await mkdir(tool);
    const zip=storedZip({'index.html':fakeEditor});
    await writeFile(path.join(tool,'cadence-web-9.9.9.zip'),zip);
    await writeFile(path.join(tool,'studio-manifest.json'),JSON.stringify({schema:'h3studio.cadence-tool',schema_version:1,
      name:'fake-editor',version:'9.9.9',protocol:'h3studio.cadence/1',entry:'index.html',zip:'cadence-web-9.9.9.zip',
      size:zip.length,sha256:createHash('sha256').update(zip).digest('hex')}));
  }
  const app=await launch(data,{...process.env,RIFT_FRAME_DEV_RUNTIME:'',RIFT_FRAME_CADENCE_TOOL:tool,
    RIFT_FRAME_CADENCE_URL:'https://127.0.0.1:9/studio-manifest.json'});
  const page=await app.firstWindow();
  await pickFolder(app,target);
  await page.getByLabel('Motion template',{exact:true}).selectOption('original');
  await page.getByRole('button',{name:'New project (your own character)'}).click();
  await expect(card(page,'design')).toBeVisible();
  const files=[];
  for(let i=0;i<9;i++){
    files.push(path.join(root,`f${i}.png`));
    await writeFile(files[i],png(256,256,(x,y)=>x>60+i*4&&x<150+i*4&&y>30&&y<220?[200,60+i*15,40,255]:[0,0,0,0],true));
  }
  await picks(app,files);
  await page.getByRole('button',{name:'Import original PNG frames',exact:true}).click();
  await page.getByRole('dialog').getByLabel('Clip name').fill('Idle');
  await page.getByRole('dialog').getByRole('button',{name:'Choose ordered PNG files'}).click();
  await expect.poll(async()=>(await state(page)).project.sources.length).toBe(1);
  const id='pixel-'+(await state(page)).project.sources[0].id;
  await jump(page,id);
  await card(page,id).getByRole('button',{name:'Finish',exact:true}).click();
  await expect.poll(async()=>(await state(page)).project.renders.length).toBe(1);
  await app.evaluate(({dialog})=>{globalThis.toolErrors=[];
    dialog.showMessageBox=async(_,options)=>{globalThis.toolErrors.push(`${options.message} ${options.detail??''}`);return {response:0};};});
  const own=card(page,id).getByTestId('clip-cadence');
  const open=async()=>{
    const opened=app.waitForEvent('window');
    await own.getByRole('button',{name:'Edit frames…'}).click();
    return opened;
  };
  return {app,page,own,open,out,cadence:async()=>(await state(page)).project.renders[0].cadence,errors:()=>app.evaluate(()=>globalThis.toolErrors)};
}

test('frames edited in the timing editor come back, play and are exported', async ({},testInfo) => {
  const root=await mkdtemp(path.join(tmpdir(),'h3-editor-'));
  let app;
  try {
    const run=await clipWithEditor(root);
    app=run.app;
    const {page,own,open,out,cadence,errors}=run;
    let editor=await open();
    await expect(editor.locator('#state')).toHaveText(/^loaded Idle.* 1$/);
    await editor.close();
    await expect(own.getByRole('button',{name:'Edit frames…'})).toBeEnabled();
    // The clip's speed reaches the editor although the pass is still off, and a second request opens no second window.
    await own.getByRole('button',{name:'Adjust'}).click();
    await own.getByTestId('cadence-speed').fill('0.5');
    await own.getByTestId('cadence-speed').press('Enter');
    await expect.poll(async()=>(await cadence()).own).toEqual({speed:.5});
    const {project:{id:project,renders:[{id:render}]}}=await state(page);
    const opened=app.waitForEvent('window');
    expect(await page.evaluate(async request=>{
      window.firstEditor=window.studio.cadence(request);
      return (await window.studio.cadence(request)).result;
    },{project,render,size:128,label:'Twice',rate:.5})).toEqual({status:'busy'});
    editor=await opened;
    await expect(editor.locator('#state')).toHaveText('loaded Twice 0.5');
    expect(app.windows()).toHaveLength(2);
    await editor.close();
    expect((await page.evaluate(()=>window.firstEditor)).result).toEqual({status:'cancelled'});
    editor=await open();
    await expect(editor.locator('#state')).toHaveText(/^loaded Idle.* 0\.5$/);
    await editor.close();
    await expect(own.getByRole('button',{name:'Edit frames…'})).toBeEnabled();
    await own.getByTestId('cadence-speed').fill('1');
    await own.getByTestId('cadence-speed').press('Enter');
    await expect.poll(async()=>(await cadence()).own).toEqual({});
    editor=await open();
    await expect(editor.locator('#state')).toHaveText(/^loaded Idle.* 1$/);
    expect(await editor.evaluate(()=>typeof window.studio)).toBe('undefined');
    await expect(own.getByRole('button',{name:'Editor is open…'})).toBeDisabled();
    // A result that is not a project is refused in the editor window, which stays open.
    await editor.evaluate(()=>window.sendBack([1,2,3]));
    await expect.poll(async()=>(await errors()).length).toBe(1);
    expect((await errors())[0]).toContain('This file is not a usable edited clip.');
    await editor.close();
    await expect(own.getByRole('button',{name:'Edit frames…'})).toBeEnabled();
    await expect(own.getByTestId('cadence-follows')).toBeVisible();

    const received=path.join(root,'received.beatcel');
    editor=await open();
    await expect(editor.locator('#state')).toHaveText(/^loaded/);
    await writeFile(received,Buffer.from(await editor.evaluate(()=>window.received())));
    // The stand-in answers with a file built from what it was given: frame 1 held, frame 3 repaired, frame 1 again.
    const built=path.join(root,'edited.beatcel');
    execFileSync(process.env.RIFT_FRAME_PYTHON||'python',['-c',`
import io,json,sys,zipfile
from PIL import Image
with zipfile.ZipFile(sys.argv[1]) as z: files={n:z.read(n) for n in z.namelist()}
info=json.loads(files['beatcel.json']); assert len(info['durations'])==9
image=Image.open(io.BytesIO(files['cels/00002.png'])).convert('RGBA'); image.paste((1,2,3,255),(0,0,4,4))
out=io.BytesIO(); image.save(out,'PNG'); files['cels/00009.png']=out.getvalue()
info['cels'].append({'path':'cels/00009.png','origin':2,'edited':True})
info['steps']=[{'cel':0,'ms':300},{'cel':9,'ms':100},{'cel':0,'ms':100}]; files['beatcel.json']=json.dumps(info)
with zipfile.ZipFile(sys.argv[2],'w') as z: [z.writestr(n,d) for n,d in files.items()]
`,received,built]);
    await editor.evaluate(bytes=>window.sendBack(bytes),Array.from(await readFile(built)));
    await expect(own.getByTestId('cadence-custom')).toHaveText('Own frames · 3');
    await expect(own.getByTestId('cadence-painted')).toHaveText('Repaired pictures: 1, used at 128 px only.');
    await expect(own.getByTestId('cadence-old-colours')).toHaveCount(0);
    expect((await cadence()).frames.map(row=>[row[0],row[3]])).toEqual([[0,300],[2,100],[0,100]]);
    expect(await errors()).toHaveLength(1);
    await own.screenshot({path:testInfo.outputPath('custom-frames.png')});
    await expect(own.getByTestId('cadence-edit-size')).toBeDisabled();
    await expect(own.getByTestId('cadence-edit-size')).toHaveValue('128');

    // The large preview shows the repaired picture itself.
    await card(page,'pixel-'+(await state(page)).project.sources[0].id).getByRole('button',{name:'Enlarge'}).last().click();
    const large=page.getByRole('dialog');
    await large.getByRole('button',{name:'Next frame'}).click();
    await expect(large.getByAltText('Finished sprite frame')).toHaveAttribute('src',/cadence%2F/);
    await expect.poll(()=>large.getByAltText('Finished sprite frame').evaluate(image=>image.naturalWidth)).toBe(128);
    await page.keyboard.press('Escape');

    await pickFolder(app,out);
    await jump(page,'export');
    await card(page,'export').getByRole('button',{name:/^Export finished versions/}).click();
    await expect.poll(async()=>(await readdir(out)).filter(name=>!name.startsWith('.')).length).toBe(1);
    const [folder]=(await readdir(out)).filter(name=>!name.startsWith('.'));
    const [clip]=JSON.parse(await readFile(path.join(out,folder,'character.json'),'utf8')).clips;
    expect(clip.variants.map(row=>row.durations_ms)).toEqual(clip.variants.map(()=>[300,100,100]));
    expect(clip.cadence).toMatchObject({custom_frames:true,repaired:{size:128,frames:1}});
  } finally {
    await cleanupDesktop(app);
    await rm(root,{recursive:true,force:true,maxRetries:3});
  }
});

// With a build of github.com/SlassGear/beat-cel (`pnpm build:studio`), the two programs are checked against each other.
test('the real timing editor round-trips a clip', async ({},testInfo) => {
  test.skip(!process.env.RIFT_FRAME_TEST_BEATCEL,'set RIFT_FRAME_TEST_BEATCEL to its output/studio folder');
  const root=await mkdtemp(path.join(tmpdir(),'h3-beatcel-'));
  let app;
  try {
    const run=await clipWithEditor(root,process.env.RIFT_FRAME_TEST_BEATCEL);
    app=run.app;
    const {own,open,cadence,errors}=run;
    let editor=await open();
    const steps=editor.getByRole('listbox',{name:'结果'}).getByRole('option');
    await expect(steps).toHaveCount(9);
    await editor.getByRole('button',{name:'铺帧'}).click();
    await expect(steps).toHaveCount(5);
    await steps.nth(1).click();
    await editor.getByRole('button',{name:'修像素'}).click();
    await editor.getByTestId('paint-area').click({position:{x:20,y:20}});
    await editor.getByRole('button',{name:'完成'}).click();
    await editor.screenshot({path:testInfo.outputPath('editor.png')});
    await editor.getByRole('button',{name:'用于 Rift Frame'}).click();
    await expect(own.getByTestId('cadence-painted')).toBeVisible();
    expect(await errors()).toEqual([]);
    const row=await cadence();
    expect(row.frames.map(step=>step[0])).toEqual([0,2,4,6,8]);
    expect(row.frames.map(step=>step.length)).toEqual([4,5,4,4,4]);
    editor=await open();
    await expect(editor.getByRole('listbox',{name:'结果'}).getByRole('option').nth(1)).toHaveAttribute('title',/已修补/);
    await editor.getByRole('button',{name:'取消'}).click();
    await expect(own.getByRole('button',{name:'Edit frames…'})).toBeEnabled();
    expect(await cadence()).toEqual(row);
  } finally {
    await cleanupDesktop(app);
    await rm(root,{recursive:true,force:true,maxRetries:3});
  }
});

test('palette post-processing is off by default, edits rules live, keeps profiles and only changes previews when applied',async()=>{
  const root=await mkdtemp(path.join(tmpdir(),'h3-post-'));
  const data=path.join(root,'studio');
  const target=path.join(root,'project');
  await mkdir(target);
  await preset(data);
  let app;
  try {
    app=await launch(data);
    const page=await app.firstWindow();
    const errors=[];
    page.on('pageerror',error=>errors.push(String(error)));
    await pickFolder(app,target);
    await page.getByLabel('Motion template',{exact:true}).selectOption('original');
    await page.getByRole('button',{name:'New project (your own character)'}).click();
    await expect(card(page,'design')).toBeVisible();
    const files=['000','001'].map(i=>fileURLToPath(new URL('./fixtures/walk-S/'+i+'.png',import.meta.url)));
    await picks(app,files);
    await page.getByRole('button',{name:'Import original PNG frames',exact:true}).click();
    await page.getByRole('dialog').getByRole('button',{name:'Choose ordered PNG files'}).click();
    await expect.poll(async()=>(await state(page)).project.sources.length).toBe(1);
    const source=(await state(page)).project.sources[0];
    const finishId='pixel-'+source.id;
    // Post-processing is a workflow step between finishing and export: optional and off until turned on.
    const postCard=card(page,'postprocess');
    await expect(postCard).toHaveAttribute('data-state','off');
    await expect(postCard.getByTestId('post-card-enabled')).not.toBeChecked();
    await jump(page,'postprocess');
    await postCard.getByTestId('postprocess-open').click();
    const empty=page.getByTestId('postprocess-dialog');
    await expect(empty.getByTestId('post-no-renders')).toBeVisible();
    await empty.getByRole('button',{name:'Go to a finishing card'}).click();
    await expect(empty).toBeHidden();
    await expect(card(page,finishId)).toHaveAttribute('data-selected','true');
    await expect(card(page,finishId)).toHaveAttribute('data-state','todo');
    // Imported clips need no references, so the clip's finishing card is the next step.
    await expect(card(page,finishId)).toHaveAttribute('data-current','true');
    await card(page,finishId).getByRole('button',{name:'Finish',exact:true}).click();
    await expect.poll(async()=>(await state(page)).project.renders.length).toBe(1);
    // Finished sprite frames live under runs/; raw source frames never go through post-processing.
    const thumbnail=page.locator('.clip-thumb img[src*="runs%2F"]').first();
    await expect(thumbnail).toBeVisible();
    await expect(thumbnail).toHaveAttribute('src',/^(?!.*post=)/);

    await jump(page,'postprocess');
    await postCard.getByTestId('postprocess-open').click();
    const dialog=page.getByTestId('postprocess-dialog');
    await expect(dialog).toBeVisible();
    await expect(dialog.getByTestId('post-enabled')).not.toBeChecked();
    await expect(dialog.getByTestId('post-status')).toContainText(/colours/,{timeout:30_000});
    await expect.poll(()=>dialog.getByTestId('post-post').evaluate(img=>img.naturalWidth)).toBe(128);
    await expect(dialog.getByTestId('post-swatches').locator('button')).not.toHaveCount(0);

    await test.step('Eyedropper makes a rule whose range list follows the slider',async()=>{
      await dialog.getByTestId('post-eyedropper').click();
      const image=dialog.getByTestId('post-post');
      // On a short screen (Windows runners are 1024×768) the 4× frame is taller than its scroll area.
      await image.evaluate(img=>img.scrollIntoView({block:'center'}));
      const box=await image.boundingBox();
      // The fixture figure stands in the middle of the frame.
      await page.mouse.click(box.x+box.width/2,box.y+box.height*0.55);
      const rule=dialog.getByTestId('post-rule');
      await expect(rule).toHaveCount(1);
      const inside=rule.getByTestId('post-inside').locator('small').first();
      const count=async()=>Number((await inside.textContent()).match(/^(\d+)/)[1]);
      await expect.poll(count).toBeGreaterThan(0);
      const narrow=await count();
      await rule.getByTestId('post-range').fill('25');
      await expect.poll(count).toBeGreaterThan(narrow);
      await expect(dialog.getByTestId('post-diff')).toBeVisible();
    });

    const exported=path.join(root,'warm profile.json');
    await test.step('Profiles save, export and import',async()=>{
      await dialog.getByRole('button',{name:'Save as…'}).click();
      await dialog.getByLabel('Profile name').fill('Warm test');
      await dialog.getByRole('button',{name:'Save',exact:true}).click();
      await expect(dialog.getByLabel('Profile',{exact:true})).toHaveValue(/^u-/);
      await app.evaluate(({dialog},file)=>{dialog.showSaveDialog=async()=>({canceled:false,filePath:file});},exported);
      await dialog.getByRole('button',{name:'Export',exact:true}).click();
      await expect.poll(async()=>JSON.parse(await readFile(exported,'utf8').catch(()=>'{}')).format).toBe('h3-studio-postprocess');
      const saved=JSON.parse(await readFile(exported,'utf8'));
      expect(saved.profile.name).toBe('Warm test');
      expect(saved.profile.rules).toHaveLength(1);
      await picks(app,[exported]);
      await dialog.getByRole('button',{name:'Import',exact:true}).click();
      await expect(dialog.getByLabel('Profile',{exact:true}).locator('option',{hasText:'Warm test'})).toHaveCount(2);
    });

    await test.step('Mapping lists every final colour, remaps a source shade and takes a reach',async()=>{
      const rulesTab=dialog.getByRole('tab',{name:/Colour rules/});
      const before=Number(await rulesTab.locator('.post-count').textContent());
      await dialog.getByRole('tab',{name:'Mapping'}).click();
      const rows=dialog.getByTestId('post-map-row');
      const rowOf=rgb=>rows.filter({has:page.locator('.post-map-head',{hasText:rgb})});
      // Edits reach the backend after a 180 ms debounce; give a queued preview time to start before waiting on it.
      const settled=async()=>{await page.waitForTimeout(300);await expect(dialog.getByTestId('post-status')).not.toContainText('Updating preview');};
      await expect(rows.first()).toBeVisible();
      await settled();
      // Move one source shade to another final colour; the next preview lists it there and not in its old row.
      const from=rows.filter({has:page.locator('.post-source')}).nth(1);
      const fromRgb=(await from.locator('.post-map-head .mono').textContent()).trim();
      const source=from.locator('.post-source').first();
      const rgb=await source.getAttribute('aria-label');
      await source.click();
      const remapTo=dialog.getByTestId('post-source-actions').getByLabel('Map to…');
      const target=await remapTo.locator('option').nth(1).getAttribute('value');
      await remapTo.selectOption(target);
      await expect(rowOf(target).locator(`.post-map-members .post-source[aria-label="${rgb}"]`)).toHaveCount(1);
      await expect(rowOf(fromRgb).locator(`.post-map-members .post-source[aria-label="${rgb}"]`)).toHaveCount(0);
      await settled();
      // A reach on a row without a rule yet; the diff view highlights what becomes that colour.
      const plain=rows.filter({hasNot:page.locator('.post-badge')}).filter({has:page.locator('.post-source')}).first();
      const plainRgb=(await plain.locator('.post-map-head .mono').textContent()).trim();
      await plain.locator('.post-map-head').click();
      await expect(dialog.getByTestId('post-diff')).toBeVisible();
      await expect(dialog.locator('figcaption')).toContainText(/become this colour/);
      await dialog.getByTestId('post-reach').fill('6');
      await expect(rowOf(plainRgb).locator('.post-badge')).toHaveText('ΔE 6');
      await expect(rulesTab.locator('.post-count')).toHaveText(String(before+2));
    });

    await dialog.getByTestId('post-enabled').check();
    await dialog.getByTestId('post-apply').click();
    await expect(dialog).toBeHidden();
    await expect(page.getByRole('status').filter({hasText:'Post-processing is on'})).toBeVisible();
    await expect.poll(async()=>(await state(page)).project.postprocess?.enabled).toBe(true);
    // The card says it is on and what it does; every finished frame on the canvas is marked.
    await expect(postCard).toHaveAttribute('data-state','done');
    await expect(postCard).toHaveAttribute('data-selected','true');
    await expect(postCard.getByTestId('post-card-palette').locator('.post-chip')).not.toHaveCount(0);
    await expect.poll(()=>postCard.getByTestId('post-card-after').evaluate(img=>img.complete&&img.naturalWidth)).toBe(128);
    await expect(thumbnail).toHaveAttribute('src',/post=/);
    await expect.poll(()=>thumbnail.evaluate(img=>img.complete&&img.naturalWidth)).toBe(128);
    await expect(card(page,finishId).getByTestId('post-badge')).toContainText('Post-processed');
    await jump(page,'export');
    await expect(card(page,'export').getByTestId('export-postprocess')).toBeVisible();

    // The card's switch turns it off without opening the dialog, and back on with the same settings.
    await jump(page,'postprocess');
    await postCard.getByTestId('post-card-enabled').uncheck();
    await expect(postCard).toHaveAttribute('data-state','off');
    await expect(thumbnail).toHaveAttribute('src',/^(?!.*post=)/);
    await expect(card(page,finishId).getByTestId('post-badge')).toHaveCount(0);
    const rules=(await state(page)).project.postprocess.profile.rules.length;
    await postCard.getByTestId('post-card-enabled').check();
    await expect(postCard).toHaveAttribute('data-state','done');
    expect((await state(page)).project.postprocess.profile.rules.length).toBe(rules);
    await postCard.getByTestId('post-card-enabled').uncheck();
    await expect(thumbnail).toHaveAttribute('src',/^(?!.*post=)/);
    expect(errors).toEqual([]);
  } finally {
    await cleanupDesktop(app);
    await rm(root,{recursive:true,force:true,maxRetries:3});
  }
});

test('cadence is off by default, single animations override it visibly and previews and exports play the result',async({},testInfo)=>{
  const root=await mkdtemp(path.join(tmpdir(),'h3-cadence-'));
  const data=path.join(root,'studio'), target=path.join(root,'project'), out=path.join(root,'exports');
  for(const folder of [target,out])await mkdir(folder);
  await preset(data);
  let app;
  try {
    app=await launch(data);
    const page=await app.firstWindow();
    const errors=[];
    page.on('pageerror',error=>errors.push(String(error)));
    // The smallest screen the app is checked on.
    await app.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows()[0].setContentSize(1024,700));
    await pickFolder(app,target);
    await page.getByLabel('Motion template',{exact:true}).selectOption('original');
    await page.getByRole('button',{name:'New project (your own character)'}).click();
    await expect(card(page,'design')).toBeVisible();
    const files=[];
    for(let i=0;i<9;i++){
      files.push(path.join(root,`f${i}.png`));
      await writeFile(files[i],png(256,256,(x,y)=>x>60+i*4&&x<150+i*4&&y>30&&y<220?[200,60+i*15,40,255]:[0,0,0,0],true));
    }
    const clips=[];
    for(const name of ['Idle','Wave']){
      await picks(app,files);
      await page.getByRole('button',{name:'Import original PNG frames',exact:true}).click();
      await page.getByRole('dialog').getByLabel('Clip name').fill(name);
      await page.getByRole('dialog').getByRole('button',{name:'Choose ordered PNG files'}).click();
      await expect.poll(async()=>(await state(page)).project.sources.length).toBe(clips.length+1);
      clips.push((await state(page)).project.sources.find(row=>row.label===name).id);
      const finishing=card(page,'pixel-'+clips.at(-1));
      await jump(page,'pixel-'+clips.at(-1));
      await finishing.getByRole('button',{name:'Finish',exact:true}).click();
      await expect.poll(async()=>(await state(page)).project.renders.length).toBe(clips.length);
    }
    const cadence=card(page,'cadence'), idle=card(page,'pixel-'+clips[0]), wave=card(page,'pixel-'+clips[1]);
    const settings=async()=>(await state(page)).project.cadence;
    const own=node=>node.getByTestId('clip-cadence');
    await expect(cadence).toHaveAttribute('data-state','off');
    await expect(cadence.getByTestId('cadence-enabled')).not.toBeChecked();
    await expect(cadence.getByTestId('cadence-fps')).toHaveValue('12');
    await expect(cadence.getByTestId('cadence-speed')).toHaveValue('1');
    await expect(own(idle).getByTestId('cadence-follows')).toHaveText('Follows the project · Off');
    await expect(page.getByTestId('cadence-badge')).toHaveCount(0);

    await jump(page,'cadence');
    await cadence.getByTestId('cadence-enabled').click();
    await expect(cadence).toHaveAttribute('data-state','done');
    await expect(cadence.getByTestId('cadence-total')).toContainText('18 → 10');
    await expect(own(idle).getByTestId('cadence-follows')).toHaveText('Follows the project · 12 FPS · 1×');
    await expect(own(idle).getByTestId('cadence-result')).toHaveText('9 → 5 frames · 0.4 s');

    await jump(page,'pixel-'+clips[0]);
    await own(idle).getByRole('button',{name:'Adjust'}).click();
    const speed=own(idle).getByTestId('cadence-speed');
    await speed.fill('9');
    await expect(own(idle).getByRole('alert')).toBeVisible();
    await speed.fill('0.5');
    await speed.press('Enter');
    await expect(own(idle).getByTestId('cadence-changed')).toHaveText('Changed');
    await expect(own(idle).getByTestId('cadence-result')).toHaveText('9 → 5 frames · 0.8 s');
    expect(Object.values((await settings()).overrides)).toEqual([{speed:.5}]);
    // The reset button beside one label does not push its field below the other.
    const top=async name=>(await own(idle).getByTestId('cadence-'+name).boundingBox()).y;
    expect(Math.abs(await top('fps')-await top('speed'))).toBeLessThan(1);
    await own(idle).getByRole('button',{name:'Adjust'}).click();
    await expect(own(idle).getByTestId('cadence-changes')).toContainText('Speed 0.5× Project: 1×');
    await idle.screenshot({path:testInfo.outputPath('cadence-clip.png')});

    // The project's other values still reach it; the changed one stays, and the other clip follows everything.
    await jump(page,'cadence');
    await cadence.getByTestId('cadence-fps').fill('8');
    // Leaving the field right after Enter does not save a second time, which would report a busy worker.
    await cadence.getByTestId('cadence-fps').evaluate(input=>{
      input.focus();
      input.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}));
      input.blur();
    });
    await expect(own(idle).getByTestId('cadence-result')).toHaveText('9 → 3 frames · 0.8 s');
    await expect(own(wave).getByTestId('cadence-follows')).toHaveText('Follows the project · 8 FPS · 1×');
    await expect(cadence.getByRole('alert')).toHaveCount(0);
    await expect(cadence.getByTestId('cadence-list')).toContainText('Idle');
    await expect(cadence.getByTestId('cadence-list')).not.toContainText('Wave');
    await cadence.screenshot({path:testInfo.outputPath('cadence-card.png')});
    const rows=card(page,'export').locator('.export-row');
    await card(page,'export').locator('.export-picks summary').evaluate(node=>node.click());
    await expect(rows.filter({hasText:'Idle'}).getByTestId('cadence-changed')).toHaveCount(1);
    await expect(rows.filter({hasText:'Wave'}).getByTestId('cadence-changed')).toHaveCount(0);

    await jump(page,'pixel-'+clips[0]);
    await idle.getByRole('button',{name:'Enlarge'}).last().click();
    const large=page.getByRole('dialog');
    await expect(large.locator('.transport output')).toContainText('1/3');
    await large.getByTestId('preview-whole').click();
    await expect(large.locator('.transport output')).toContainText('1/9');
    await page.keyboard.press('Escape');

    await pickFolder(app,out);
    await jump(page,'export');
    await card(page,'export').getByRole('button',{name:/^Export finished versions/}).click();
    await expect.poll(async()=>(await readdir(out)).filter(name=>!name.startsWith('.')).length).toBe(1);
    const [folder]=(await readdir(out)).filter(name=>!name.startsWith('.'));
    const character=JSON.parse(await readFile(path.join(out,folder,'character.json'),'utf8'));
    const times=Object.fromEntries(character.clips.map(clip=>[clip.label,clip.variants[0].durations_ms]));
    expect(times).toEqual({Idle:[250,250,250],Wave:[125,125,125]});

    await jump(page,'pixel-'+clips[0]);
    await own(idle).getByRole('button',{name:/Follow the project again/}).click();
    await expect(own(idle).getByTestId('cadence-follows')).toBeVisible();
    expect((await settings()).overrides).toEqual({});
    // One animation may use it while the project does not.
    await jump(page,'cadence');
    await cadence.getByTestId('cadence-enabled').click();
    await expect(cadence).toHaveAttribute('data-state','off');
    await jump(page,'pixel-'+clips[1]);
    await own(wave).getByRole('button',{name:'Adjust'}).click();
    await own(wave).getByTestId('cadence-own-enabled').selectOption('true');
    await expect(own(wave).getByTestId('cadence-result')).toBeVisible();
    await expect(own(idle).getByTestId('cadence-result')).toHaveCount(0);
    expect(errors).toEqual([]);
  } finally {
    await cleanupDesktop(app);
    await rm(root,{recursive:true,force:true,maxRetries:3});
  }
});

test('a reference video becomes a project card, drives a motion card and needs its optional models',async({},testInfo)=>{
  const root=await mkdtemp(path.join(tmpdir(),'h3-reference-motion-'));
  const profile=path.join(root,'studio'), target=path.join(root,'project'), output=path.join(root,'exports');
  // Import only copies the clip; its preview waits for the runtime, which this profile does not have.
  const clip=path.join(root,'sword flourish.mp4');
  await Promise.all([preset(profile),mkdir(target),mkdir(output),writeFile(clip,randomBytes(4096))]);
  let app;
  try {
    app=await launch(profile,{...process.env,RIFT_FRAME_DEV_RUNTIME:''});
    const page=await app.firstWindow();
    await pickFolder(app,target);
    await page.getByRole('button',{name:/A-Cheng .*8 views/}).click();
    await expect(card(page,'design')).toBeVisible();
    // Projects without reference motion keep their usual canvas.
    await expect(card(page,'motion-refs')).toHaveCount(0);
    const before=(await state(page)).project.action_nodes.length;

    await picks(app,[clip]);
    await page.locator('.flow-tools').getByRole('button',{name:'Add motion',exact:true}).click();
    await page.getByRole('dialog').getByRole('button',{name:'From a reference video…',exact:true}).click();
    const dialog=page.getByRole('dialog',{name:'sword flourish'});
    await expect(dialog.getByText('Studio is making a playable preview',{exact:false})).toBeVisible();
    await expect(dialog.getByRole('tab',{name:'2 · Performer'})).toBeDisabled();
    // Clip previews play from studio-asset:; the page's CSP must let media load from there (tests have no real preview).
    const blocked=[];
    page.on('console',message=>{if(/Content Security Policy/.test(message.text()))blocked.push(message.text());});
    await page.evaluate(()=>{const video=document.createElement('video');video.src='studio-asset://project/preview?id=x&path=y.webm';});
    await page.waitForTimeout(500);
    expect(blocked).toEqual([]);
    await page.keyboard.press('Escape');
    await expect(dialog).toBeHidden();

    const refs=card(page,'motion-refs');
    await expect(refs).toBeVisible();
    await expect(refs.getByTestId('motion-ref-row')).toContainText('Preparing');
    await expect(refs.getByTestId('motion-ref-row')).toContainText('used by 1 card(s)');
    await page.keyboard.press('Control+s');
    await expect.poll(async()=>(await state(page)).project.action_nodes.length).toBe(before+1);
    const snapshot=(await state(page)).project;
    const [entry]=snapshot.reference_motions;
    expect(entry).toMatchObject({name:'sword flourish',start:0,speed:1,view:'front',scope:'body',area:'track',approved:false});
    const added=snapshot.action_nodes.at(-1);
    expect(added).toMatchObject({name:'Motion from video',directions:['S'],
      motion_source:{kind:'skeleton',ref:entry.id,strength:1,clean:false},common:{action:'custom',anchor_end:false},
      prompt_layer:{detailed_description:expect.stringContaining('reference motion')}});
    expect(snapshot.jobs.filter(job=>job.kind==='motion-preview').map(job=>[job.reference_motion,job.state]))
      .toEqual([[entry.id,'queued']]);

    // The motion card says what blocks it and opens the reference that fixes it.
    const motion=card(page,added.id);
    await jump(page,added.id);
    await expect(motion.getByRole('button',{name:'Generate',exact:true})).toBeDisabled();
    await expect(motion.getByTestId('generate-blocked')).toContainText('Wait until the video preview is ready.');
    await motion.getByTestId('generate-blocked').getByRole('button',{name:'Open reference'}).click();
    await expect(dialog).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(dialog).toBeHidden();
    const editing=await parameters(page,motion);
    const source=editing.getByTestId('motion-source');
    await expect(source.getByRole('radio',{name:'Skeleton control'})).toHaveAttribute('aria-checked','true');
    await expect(source.getByLabel('Reference motion')).toHaveValue(entry.id);
    await expect(source.getByRole('checkbox',{name:'Remove smears'})).not.toBeChecked();
    // Back to a prompt: the card is an ordinary custom motion again.
    await source.getByRole('radio',{name:'Prompt'}).click();
    await expect(source.getByLabel('Reference motion')).toHaveCount(0);
    await closeEditor(editing);
    await expect(motion.getByTestId('generate-blocked')).not.toContainText('video preview');
    await expect(refs.getByTestId('motion-ref-row')).not.toContainText('used by');
    const again=await parameters(page,motion);
    await again.getByTestId('motion-source').getByRole('radio',{name:'Skeleton control'}).click();
    await expect(again.getByTestId('motion-source').getByLabel('Reference motion')).toHaveValue(entry.id);
    await closeEditor(again);
    await page.screenshot({path:testInfo.outputPath('reference-motion-canvas.png'),animations:'disabled'});
    await jump(page,'motion-refs');
    await expect(refs).toBeInViewport();
    await page.screenshot({path:testInfo.outputPath('reference-motion-card.png'),animations:'disabled'});

    // Optional models stay outside "H3 ready" and come from Settings, from any download source.
    await page.getByRole('button',{name:'ComfyUI · Needs setup',exact:true}).click();
    const settings=page.getByRole('dialog',{name:'Settings'});
    await settings.getByText('Advanced settings',{exact:true}).click();
    for(const name of ['reference-motion','reference-video']){
      const group=settings.getByTestId('model-group-'+name);
      await expect(group).toContainText('file(s) missing');
      await expect(group.getByRole('button',{name:/^Download \(/})).toBeEnabled();
    }
    await expect(settings.getByTestId('model-group-reference-motion').getByRole('listitem')).toHaveCount(3);
    await settings.getByText('Download sources (optional mirrors)',{exact:true}).click();
    await expect(settings.getByRole('radio',{name:'Automatic'})).toBeChecked();
    await expect(settings.getByText('modelscope.cn → hf-mirror.com → huggingface.co')).toBeVisible();
    // Only installers pin a runtime pack; a source checkout has nothing to download there.
    if((await state(page)).pack.installable)await expect(settings.getByText('edgeone.gh-proxy.com → hk.gh-proxy.com → github.com')).toBeVisible();
    const address=settings.getByRole('textbox',{name:'Model weights (Hugging Face compatible)'});
    await expect(address).toHaveCount(0);
    await page.screenshot({path:testInfo.outputPath('sources-automatic.png'),animations:'disabled'});
    await settings.getByRole('radio',{name:'Custom'}).click();
    await address.fill('');
    await address.fill('https://huggingface.co');
    await expect(settings.getByText('Only this address is used; there is no fallback.')).toBeVisible();
    await page.screenshot({path:testInfo.outputPath('sources-custom.png'),animations:'disabled'});
    await settings.getByRole('button',{name:'Save sources',exact:true}).click();
    await expect.poll(async()=>(await state(page)).sources.models).toBe('https://huggingface.co');
    await settings.getByRole('radio',{name:'Automatic'}).click();
    await settings.getByRole('button',{name:'Save sources',exact:true}).click();
    await expect.poll(async()=>(await state(page)).sources.models).toBeNull();
    await settings.getByRole('button',{name:'Close settings'}).click();

    // Shares leave the source video out unless asked.
    await page.getByRole('button',{name:'Share',exact:true}).click();
    await page.getByRole('menuitem',{name:'Export share package…'}).click();
    const share=page.getByRole('dialog',{name:'Export share package',exact:true});
    await expect(share.getByRole('checkbox',{name:'Include source videos'})).not.toBeChecked();
    await share.getByLabel('Library ID',{exact:true}).fill('reference-motion-share');
    await share.getByLabel('Credit',{exact:true}).fill('Test studio');
    await share.getByLabel('Sharing terms',{exact:true}).fill('Test fixture');
    await pickFolder(app,output);
    await share.getByRole('button',{name:'Export share package',exact:true}).click();
    await expect(share).toBeHidden();
    const bytes=await readFile(path.join(output,'reference-motion-share-r1.h3share.zip'));
    expect(bytes.includes(await readFile(clip))).toBe(false);
  } finally {
    await cleanupDesktop(app);
    await rm(root,{recursive:true,force:true,maxRetries:3});
  }
});

// Electron puts userData under $XDG_CONFIG_HOME on Linux only, so these start the app without --user-data-dir there.
async function launchInAppData(config, env={}) {
  const executablePath=process.env.RIFT_FRAME_TEST_EXECUTABLE;
  return electron.launch({args:[...(executablePath?[]:['.']),...headless],...(executablePath?{executablePath}:{}),
    env:withoutWayland({...process.env,RIFT_FRAME_NO_ONLINE_LIBRARY:'1',RIFT_FRAME_DEV_RUNTIME:'',RIFT_FRAME_CLI_DIR:path.join(config,'bin'),RIFT_FRAME_TELA_ENGINE:'',
      RIFT_FRAME_UPDATE_URL:'https://127.0.0.1:9/latest.json',XDG_CONFIG_HOME:config,...env}),timeout:45_000});
}

test('first start moves the H3 Character Studio user data to Rift Frame and keeps the settings', async () => {
  test.skip(process.platform!=='linux','userData follows XDG_CONFIG_HOME only on Linux');
  const root=await mkdtemp(path.join(tmpdir(),'rift-frame-move-'));
  const config=path.join(root,'config');
  const old=path.join(config,'H3 Character Studio');
  const fresh=path.join(config,'Rift Frame');
  const models=path.join(root,'shared-weights');
  await mkdir(path.join(old,'workshop'),{recursive:true});
  const lock=JSON.parse(await readFile(new URL('../../src/rift_frame/data/models.lock.json',import.meta.url),'utf8'));
  for(const weight of lock.models){
    const category=path.join(models,weight.subdir);
    await mkdir(category,{recursive:true});
    await writeFile(path.join(category,weight.filename??path.posix.basename(weight.file)),'existing weight');
  }
  await writeFile(path.join(old,'studio-preferences.json'),JSON.stringify({locale:'zh-CN',theme:'dark',previewBackground:'black'}));
  await writeFile(path.join(old,'workshop','models.json'),JSON.stringify({root:models,selected_root:models}));
  await writeFile(path.join(old,'workshop','engine.json'),JSON.stringify({engine:'tela',vram_budget:'8gb',ram_budget:'auto',spark:false}));
  await writeFile(path.join(old,'workshop','recent.json'),JSON.stringify([path.join(old,'workshop','examples','gone')]));
  let app;
  try {
    app=await launchInAppData(config);
    await expect.poll(()=>app.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows()[0]?.isVisible())).toBe(true);
    expect(await app.evaluate(({app})=>app.getPath('userData'))).toBe(fresh);
    const page=await app.firstWindow();
    await expect(page.locator('html')).toHaveAttribute('lang','zh-CN');
    await expect(page.locator('html')).toHaveClass(/dark/);
    await expect(page.locator('html')).toHaveAttribute('data-preview-bg','black');
    await expect(page.locator('.h3-status')).toContainText('tela ·');
    const snap=await state(page);
    expect(snap.models.ready).toBe(true);
    expect(snap.models.selected_root).toBe(models);
    expect(snap.engine.engine).toBe('tela');
    expect(await readdir(config)).toEqual(['Rift Frame']);
    expect(JSON.parse(await readFile(path.join(fresh,'workshop','recent.json'),'utf8'))).toEqual([path.join(fresh,'workshop','examples','gone')]);
    expect(await readFile(path.join(fresh,'user-data-move.log'),'utf8')).toContain(`Moved "${old}" to "${fresh}"`);
  } finally {
    await cleanupDesktop(app);
    await rm(root,{recursive:true,force:true,maxRetries:3});
  }
});

test('the move waits while a ComfyUI started by H3 Character Studio still runs and changes nothing', async () => {
  test.skip(process.platform!=='linux','userData follows XDG_CONFIG_HOME only on Linux');
  const root=await mkdtemp(path.join(tmpdir(),'rift-frame-move-busy-'));
  const config=path.join(root,'config');
  const old=path.join(config,'H3 Character Studio');
  await mkdir(path.join(old,'workshop'),{recursive:true});
  await writeFile(path.join(old,'studio-preferences.json'),JSON.stringify({locale:'en',theme:'dark'}));
  // Stands in for the old app's ComfyUI, answering Studio's identity check.
  const instance='b'.repeat(32);
  const comfy=createServer((req,res)=>res.end(JSON.stringify(req.url==='/h3-studio/identity'?{instance,mode:'studio'}:{})));
  comfy.listen(0,'127.0.0.1');
  await once(comfy,'listening');
  const comfyState={instance,url:`http://127.0.0.1:${comfy.address().port}`,base:path.join(old,'workshop','comfy',instance)};
  await writeFile(path.join(old,'workshop','comfy-active.json'),JSON.stringify(comfyState));
  let app;
  try {
    app=await launchInAppData(config,{TMPDIR:root});
    await expect.poll(()=>app.evaluate(({app})=>app.getPath('userData'))).toBe(path.join(root,`rift-frame-move-pending-${userInfo().username}`));
    expect(await app.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows().length)).toBe(0);
    expect(await readdir(config)).toEqual(['H3 Character Studio']);
    expect(JSON.parse(await readFile(path.join(old,'studio-preferences.json'),'utf8'))).toEqual({locale:'en',theme:'dark'});
    expect(JSON.parse(await readFile(path.join(old,'workshop','comfy-active.json'),'utf8'))).toEqual(comfyState);
  } finally {
    await app?.close().catch(()=>{});
    comfy.close();
    await rm(root,{recursive:true,force:true,maxRetries:3});
  }
});

test('SG-01 VI header lockup, About nameplate, Plan A loading, SG-02 badge, and optional SlassGear theme', async ({}, testInfo) => {
  const root=await mkdtemp(path.join(tmpdir(),'riftframe-vi-'));
  const data=path.join(root,'studio');
  await preset(data,'zh-CN','light');
  let app;
  try {
    app=await launch(data,{...process.env,RIFT_FRAME_DEV_RUNTIME:''});
    const page=await app.firstWindow();
    await app.evaluate(({shell})=>{
      globalThis.openedSlassgear=[];
      shell.openExternal=async location=>{globalThis.openedSlassgear.push(location);};
      shell.showItemInFolder=file=>{globalThis.shownLicense=file;};
    });
    // Header lockup: animated cartridge, pixel wordmark and the [SG-01] trigger
    const brand=page.getByTestId('brand-lockup');
    await expect(brand).toBeVisible();
    await expect(brand.getByRole('img',{name:'Rift Frame'})).toBeVisible();
    await expect(page.getByTestId('sg-about-trigger')).toHaveText('[SG-01]');

    // Switch to optional SlassGear dark theme without clobbering default light/dark
    await page.getByRole('button',{name:'设置',exact:true}).click();
    const settings=page.getByRole('dialog');
    await settings.getByRole('radio',{name:'SlassGear',exact:true}).click();
    await expect(page.locator('html')).toHaveAttribute('data-theme','slassgear');
    await expect(page.locator('html')).toHaveClass(/dark/);
    const palette=await page.evaluate(()=>{
      const s=getComputedStyle(document.documentElement);
      return {bg:s.getPropertyValue('--background').trim(),panel:s.getPropertyValue('--panel').trim(),
        primary:s.getPropertyValue('--primary').trim()};
    });
    expect(palette).toEqual({bg:'#14171d',panel:'#252a34',primary:'#f43f5e'});
    await page.keyboard.press('Escape');
    await page.screenshot({path:testInfo.outputPath('vi-welcome-slassgear-zh.png'),animations:'disabled'});

    // Open About unit nameplate card via [SG-01] badge
    await page.getByTestId('sg-about-trigger').click();
    const about=page.getByTestId('about-dialog');
    await expect(about).toBeVisible();
    await expect(about.getByTestId('about-unit-plate').locator('.sg-mech path').first()).toBeAttached();
    await expect(about.locator('.about-unit-chip')).toHaveCount(7);
    await expect(about.locator('.about-unit-chip.current')).toContainText('SG-01');
    await expect(about.getByTestId('about-license')).toHaveText('FSL-1.1-MIT · 源码可见 · 免费商用');
    await expect(about.getByTestId('about-h3-note')).toContainText('美国、欧盟、英国和韩国');
    await about.getByRole('button',{name:'查看许可文件'}).click();
    // Checked on disk, so an installer that left the files out fails here too.
    await expect.poll(()=>app.evaluate(()=>globalThis.shownLicense??'')).toMatch(/LICENSE$/);
    const license=await app.evaluate(()=>globalThis.shownLicense);
    expect(await readFile(license,'utf8')).toContain('Functional Source License, Version 1.1, MIT Future License');
    expect(await readFile(path.join(path.dirname(license),'THIRD_PARTY.md'),'utf8')).toContain('ComfyUI');
    await page.screenshot({path:testInfo.outputPath('vi-about-nameplate.png'),animations:'disabled'});
    await about.getByRole('button',{name:/SG-02/}).click();
    await expect.poll(()=>app.evaluate(()=>globalThis.openedSlassgear)).toEqual(['https://slassgear.com/apps/matting/']);
    await page.keyboard.press('Escape');
    await expect(about).toBeHidden();

    // Open DeepSeek sample to verify SG-02 optical-cyan badge on finishing card
    await page.getByRole('button',{name:/DeepSeek.*示例/}).click();
    await expect(card(page,'design')).toBeVisible();
    const raw=(await state(page)).project.sources.find(s=>s.mode==='toonout');
    const panel=card(page,'pixel-'+raw.id);
    await page.getByLabel('定位卡片').selectOption('pixel-'+raw.id);
    await expect(panel).toHaveAttribute('data-selected','true');
    await panel.getByRole('radiogroup',{name:'抠图'}).getByRole('radio',{name:/抠图工坊/}).click();
    await expect(panel.getByTestId('sg02-badge')).toHaveText('SG-02');
    await page.screenshot({path:testInfo.outputPath('vi-canvas-slassgear-sg02.png'),animations:'disabled'});

    // Verify Plan A cartridge loading (loading & failed popped-up states) in SetupGuide
    const initial=await state(page);
    await app.evaluate(({ipcMain},initial)=>{
      globalThis.viMockState={...initial,h3:{phase:'starting'}};
      ipcMain.removeHandler('studio:read');
      ipcMain.handle('studio:read',(_event,method)=>method==='state'?{ok:true,result:globalThis.viMockState}:{ok:true,result:null});
    },initial);
    await page.locator('.h3-status').click();
    const setupDialog=page.getByRole('dialog');
    const loader=setupDialog.getByTestId('cartridge-loading');
    await expect(loader).toHaveAttribute('data-state','loading');
    await setupDialog.screenshot({path:testInfo.outputPath('vi-loading-starting.png'),animations:'disabled'});
    await app.evaluate(()=>{globalThis.viMockState={...globalThis.viMockState,h3:{phase:'failed',issue:{key:'h3Setup.startFailed'}}};});
    await expect(loader).toHaveAttribute('data-state','failed');
    await setupDialog.screenshot({path:testInfo.outputPath('vi-loading-failed.png'),animations:'disabled'});
  } finally {
    await cleanupDesktop(app);
    await rm(root,{recursive:true,force:true,maxRetries:3});
  }
});

test('a start blocked by the command line says which command it is, and Retry opens Studio', async () => {
  const root=await mkdtemp(path.join(tmpdir(),'rift-frame-busy-start-'));
  const data=path.join(root,'profile'), workshop=path.join(data,'workshop');
  await preset(data,'zh-CN');
  await mkdir(workshop,{recursive:true});
  await writeFile(path.join(workshop,'models.json'),JSON.stringify({root:path.join(workshop,'test-models')}));
  const repo=path.resolve(import.meta.dirname,'../..');
  // Release builds test the installed app beside a plain Python instead of a checkout's virtual environment.
  const venv=path.join(repo,'.venv',process.platform==='win32'?'Scripts/python.exe':'bin/python');
  const python=process.env.RIFT_FRAME_PYTHON||(existsSync(venv)?venv:'python');
  const command=spawn(python,['-u','-m','rift_frame.studio.worker','--home',workshop,'--sample',path.join(repo,'examples/desktop'),
    '--no-online-library','--cli-command','rift-frame generate'],{env:{...process.env,PYTHONPATH:path.join(repo,'src')},stdio:['pipe','pipe','ignore']});
  let app;
  try {
    expect(JSON.parse(String((await once(command.stdout,'data'))[0]))).toEqual({event:'ready'});
    app=await launch(data);
    await app.evaluate(({dialog})=>{
      globalThis.startupDialogs=[];
      dialog.showMessageBox=(...args)=>{
        const options=args.at(-1);
        globalThis.startupDialogs.push({message:options.message,buttons:options.buttons});
        return new Promise(resolve=>{globalThis.answerStartup=response=>resolve({response});});
      };
    });
    await expect.poll(()=>app.evaluate(()=>globalThis.startupDialogs.length)).toBe(1);
    const [shown]=await app.evaluate(()=>globalThis.startupDialogs);
    expect(shown.message).toContain('rift-frame generate');
    expect(shown.message).toContain(`PID ${command.pid}`);
    expect(shown.message).not.toMatch(/[{}]/);
    expect(shown.buttons).toEqual(['重试','退出']);
    // Still busy: the reason is shown again instead of an empty window.
    await app.evaluate(()=>globalThis.answerStartup(0));
    await expect.poll(()=>app.evaluate(()=>globalThis.startupDialogs.length)).toBe(2);
    command.stdin.end();
    await once(command,'exit');
    await app.evaluate(()=>globalThis.answerStartup(0));
    const page=await app.firstWindow();
    await expect.poll(async()=>(await state(page))?.release).toBeTruthy();
    expect(await app.evaluate(()=>globalThis.startupDialogs.length)).toBe(2);
    const owner=JSON.parse(await readFile(path.join(workshop,'studio-owner.json'),'utf8'));
    expect(owner.kind).toBe('gui');
  } finally {
    command.kill();
    if(app)await cleanupDesktop(app);
    await rm(root,{recursive:true,force:true,maxRetries:3});
  }
});

test('settings install the rift-frame command, which works once the app is closed, and remove it again', async () => {
  const data=await mkdtemp(path.join(tmpdir(),'rift-frame-command-'));
  const bin=path.join(data,'bin'), windows=process.platform==='win32';
  const file=path.join(bin,windows?'rift-frame.cmd':'rift-frame');
  const command=(...args)=>spawnSync(windows?`"${file}"`:file,[...args,'--home',windows?`"${path.join(data,'workshop')}"`:path.join(data,'workshop')],
    {encoding:'utf8',shell:windows});
  await preset(data);
  await mkdir(bin);
  await writeFile(file,'somebody else');
  let app=await launch(data);
  try {
    let page=await app.firstWindow();
    const section=()=>page.getByRole('region',{name:/Command-line tool/});
    await page.getByRole('button',{name:'Settings',exact:true}).click();
    await expect(section()).toContainText('was not installed by Rift Frame');
    await section().getByRole('button',{name:'Install command'}).click();
    await expect(section().getByRole('alert')).toContainText(file);
    expect(await readFile(file,'utf8')).toBe('somebody else');
    await rm(file);
    await section().getByRole('button',{name:'Install command'}).click();
    await expect(section().getByRole('status')).toContainText(file);
    await expect(section()).toContainText('rift-frame skill install');

    const status=command('status');
    expect(status.status,status.stderr).toBe(0);
    expect(JSON.parse(status.stdout).used_by.kind).toBe('gui');
    const refused=command('project','list');
    expect(refused.status).toBe(2);
    expect(JSON.parse(refused.stderr.trim().split('\n').at(-1)).key).toBe('startup.busyGui');
    await app.close();
    const made=command('project','new',path.join(data,'made'),'--name','Made');
    expect(made.status,made.stderr).toBe(0);

    // What the command did is there when the app opens again.
    app=await launch(data);
    page=await app.firstWindow();
    await expect.poll(async()=>(await state(page)).project?.name).toBe('Made');
    await page.getByRole('button',{name:'Settings',exact:true}).click();
    await section().getByRole('button',{name:'Remove'}).click();
    await expect(section().getByRole('button',{name:'Install command'})).toBeVisible();
    expect(existsSync(file)).toBe(false);
  } finally {
    await app.close().catch(()=>{});
    await rm(data,{recursive:true,force:true});
  }
});
