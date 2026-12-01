import {cloneElement, useEffect, useId, useState, type ReactElement} from 'react';
import {Button} from '@/components/ui/button';
import {Checkbox} from '@/components/ui/checkbox';
import {Input} from '@/components/ui/input';
import {Label} from '@/components/ui/label';
import {NativeSelect} from '@/components/ui/native-select';
import {Textarea} from '@/components/ui/textarea';
import {clipTitle, imageTitle, jobTitle, useI18n} from './i18n';
import {asset, directions, fields, stages, type Direction, type Invoke, type Motion, type NodeId, type Project, type State, type Template} from './types';

function Field({label,children}:{label:string;children:ReactElement<{id?:string}>}) {
  const id=useId();
  return <div className="inspector-field"><Label htmlFor={id}>{label}</Label>{cloneElement(children,{id})}</div>;
}

const motions: Motion[] = ['walk','idle-breathe','idle-look','dance'];
const numberList = (text:string) => text.split(',').map(v=>Number(v.trim()));

export function Inspector({project,panel,branchId,run,state,onStage,onPick,chooseBranch}:{project:Project;panel:NodeId;branchId:string;run:Invoke;state:State;
  onStage:(x:NodeId)=>void;onPick:(id:string)=>void;chooseBranch:(id:string)=>void}) {
  const {t, locale} = useI18n();
  const [draft,setDraft]=useState(project.draft);
  const [name,setName]=useState(project.name);
  const [copy,setCopy]=useState('');
  const [direction,setDirection]=useState<Direction>('S');
  const [motion,setMotion]=useState<Motion>('walk');
  const [prompt,setPrompt]=useState('');
  const [width,setWidth]=useState(768);
  const [count,setCount]=useState(56);
  const [steps,setSteps]=useState(40);
  const [seed,setSeed]=useState('41');
  const [background,setBackground]=useState('auto');
  const [sourceId,setSourceId]=useState('');
  const [sourceLabel,setSourceLabel]=useState('');
  const [sourceMode,setSourceMode]=useState('rgba');
  const [fps,setFps]=useState('24');
  const [times,setTimes]=useState('');
  const [graph,setGraph]=useState('');
  const [start,setStart]=useState('');
  const [stop,setStop]=useState('');
  const [crop,setCrop]=useState('');
  const [pivot,setPivot]=useState('128,240');
  const [editTime,setEditTime]=useState('');
  const [regions,setRegions]=useState('');
  const [loop,setLoop]=useState(true);
  const [exports,setExports]=useState<string[]>([]);
  const [native,setNative]=useState('');
  const snapshot=JSON.stringify(project.draft);
  useEffect(()=>{setDraft(JSON.parse(snapshot) as Template);},[snapshot]);
  useEffect(()=>{setName(project.name);},[project.name]);
  const branch=project.branches.find(b=>b.id===branchId);
  const branchSnapshot=JSON.stringify(branch||null);
  useEffect(()=>{
    const entry=JSON.parse(branchSnapshot);
    if(entry){setMotion(entry.action);setDirection(entry.direction);setPrompt(entry.prompt);setWidth(entry.width);
      setCount(entry.frames);setSteps(entry.steps);setSeed(entry.seed);setBackground(entry.background||'auto');}
  },[branchSnapshot]);
  const source=project.sources.find(s=>s.id===sourceId) ?? project.sources.at(-1);
  const candidates=project.images.filter(i=>i.provenance.provider!=='approved-master' && !project.references.includes(i.id));
  const doneH3=project.jobs.filter(j=>j.kind==='h3'&&j.state==='done');
  const usable=state.models.ready&&state.pack.ready;
  const tailAvailable=project.sources.some(s=>s.provenance.sample_recipe&&s.provenance.action==='idle-tail');
  const sampleTake=project.sources.find(s=>s.provenance.sample_recipe&&s.provenance.action===motion&&s.direction===direction);
  const approvedMaster=project.images.find(i=>i.id===project.masters[direction]);
  const sampleTakeReady=!!approvedMaster&&approvedMaster.sha256===sampleTake?.provenance.master?.sha256;
  const openFile=async(kind:'png'|'graph')=>(await window.studio.choose(kind))[0];
  const importPng=async(role:string)=>{const path=await openFile('png'); if(path)await run('image.import',{path,role,direction});};
  const save=()=>run('project.edit',{name,draft});
  const queue=async(all:boolean)=>{
    const clips=all?[...directions.map(d=>({action:'walk',direction:d})),...motions.slice(1).map(action=>({action,direction}))]:[{action:motion,direction,prompt}];
    await run('h3.enqueue',{clips,width,frames:count,steps,seed,background});
  };
  const importFrames=async()=>{
    const paths=(await window.studio.choose('frames')).sort(new Intl.Collator(locale,{numeric:true}).compare);
    if(paths.length)await run('source.import',{paths,direction,mode:sourceMode,label:sourceLabel.trim()||t('pixel.imported'),fps,
      ...(times.trim()?{durations:times.split(',').map(s=>s.trim())}:{}),...(graph?{workflow:graph}:{})});
  };
  const submitPixels=()=>source&&run('pixels.enqueue',{source:source.id,options:{loop,pivot:numberList(pivot),
    ...(crop.trim()?{crop:numberList(crop)}:{}),...(start?{start:Number(start)}:{}),...(stop?{stop:Number(stop)}:{}),
    ...(editTime.trim()?{durations_ms:numberList(editTime)}:{}),...(regions.trim()?{motion_regions:regions}:{})}});
  const chooseDirection=<Field label={t('masters.direction')}><NativeSelect value={direction} onChange={e=>setDirection(e.target.value as Direction)}>
    {directions.map(d=><option key={d} value={d}>{d} · {t(`direction.${d}`)}</option>)}
  </NativeSelect></Field>;
  return <aside className="inspector">
    <div className="eyebrow">{t('stage.number',{number:String(stages.indexOf(panel)+1).padStart(2,'0')})}</div>
    <h2>{t(`stage.${panel}`)}</h2>
    {panel==='design'&&<>
      <p>{t('design.description')}</p>
      <Field label={t('design.projectName')}><Input value={name} onChange={e=>setName(e.target.value)}/></Field>
      {fields.map(key=><Field key={key} label={t(`field.${key}`)}><Textarea rows={key==='notes'?2:1} value={draft[key]} onChange={e=>setDraft({...draft,[key]:e.target.value})}/></Field>)}
      <Button variant="outline" onClick={()=>{void save();}}>{t('design.save')}</Button>
      <div className="inline"><Input aria-label={t('design.copyName')} placeholder={t('design.copyPlaceholder')} value={copy} onChange={e=>setCopy(e.target.value)}/>
      <Button variant="outline" disabled={!copy.trim()} onClick={async()=>{if(await save())await run('project.saveTemplate',{title:copy});}}>{t('design.saveCopy')}</Button></div>
      <Button onClick={async()=>{if(await save())await run('image.generate');}}>{t('design.generate')}</Button>
      <div className="inline"><Button variant="outline" onClick={()=>void importPng('candidate')}>{t('design.import')}</Button><Button variant="outline" onClick={()=>void importPng('reference')}>{t('design.reference')}</Button></div>
      <small>{t('design.referenceCount',{count:project.references.length})}</small>
      {candidates.length>0&&<div className="picker-grid" aria-label={t('design.candidates')}>{candidates.slice().reverse().map(img=><Button variant="outline" key={img.id}
        className={project.selected===img.id?'picked':''} title={imageTitle(t,img)} onClick={()=>void run('image.select',{id:img.id})}>
        <img src={asset(project.id,img.path)} alt={imageTitle(t,img)}/><span>{project.selected===img.id?t('design.selected'):imageTitle(t,img)}</span></Button>)}</div>}
      <Button variant="outline" onClick={()=>onStage('masters')}>{t('design.toMasters')}</Button>
    </>}
    {panel==='masters'&&<>
      <p>{t('masters.description')}</p>
      {chooseDirection}
      <div className="compass" aria-label={t('stage.masters')}>{directions.map(d=>{
        const entry=project.images.find(a=>a.id===project.masters[d]);
        return <Button variant="outline" key={d} className={direction===d?'picked':''} aria-label={t(`direction.${d}`)} onClick={()=>setDirection(d)}>
          {entry&&<img src={asset(project.id,entry.path)} alt=""/>}<span>{d} {entry?'✓':'·'}</span></Button>;
      })}</div>
      <Button variant="outline" onClick={()=>void importPng('master')}>{t('masters.import',{direction})}</Button>
      <Button variant="outline" disabled={!project.selected} onClick={()=>void run('image.generate',{kind:'direction',directions:[direction]})}>{t('masters.generate',{direction})}</Button>
      <Button variant="outline" disabled={!project.selected||Object.keys(project.masters).length===8} onClick={()=>void run('image.generate',{kind:'direction',directions:directions.filter(d=>!project.masters[d])})}>{t('masters.queueMissing')}</Button>
      {project.selected&&<Button variant="outline" onClick={()=>void run('image.master',{id:project.selected,direction})}>{t('masters.useSelected',{direction})}</Button>}
      <div className="picker-grid">{candidates.filter(i=>i.provenance.direction===direction&&i.provenance.design===project.selected).map(img=><Button variant="outline" key={img.id}
        onClick={()=>void run('image.master',{id:img.id,direction})}><img src={asset(project.id,img.path)} alt=""/><span>{t('masters.approve',{direction})}</span></Button>)}</div>
      <Button onClick={()=>onStage('actions')}>{t('masters.toMotion')}</Button>
    </>}
    {panel==='actions'&&<>
      <p>{t('h3.description')}</p>
      <Field label={t('h3.branch')}><NativeSelect aria-label={t('h3.branch')} value={branchId} onChange={e=>chooseBranch(e.target.value)}>
        <option value="">{t('h3.default')}</option>{project.branches.map(b=><option value={b.id} key={b.id}>{t(`motion.${b.action}`)} · {b.direction}</option>)}
      </NativeSelect></Field>
      {!usable&&<p className="notice">{t('h3.setupRequired')}</p>}
      <Field label={t('h3.motion')}><NativeSelect value={motion} onChange={e=>setMotion(e.target.value as Motion)}>
        {motions.map(m=><option key={m} value={m}>{t(`motion.${m}`)}</option>)}
        {tailAvailable&&<option value="idle-tail">{t('motion.idle-tail')}</option>}
      </NativeSelect></Field>
      {chooseDirection}
      <Field label={t('h3.notes')}><Textarea rows={2} placeholder={t('h3.notesPlaceholder')} value={prompt} onChange={e=>setPrompt(e.target.value)}/></Field>
      <details><summary>{t('h3.parameters')}</summary>
        <Field label={t('h3.canvas')}><NativeSelect value={width} onChange={e=>setWidth(+e.target.value)}>{[256,384,512,640,768,896,1024].map(n=><option key={n}>{n}</option>)}</NativeSelect></Field>
        <Field label={t('h3.frames')}><NativeSelect value={count} onChange={e=>setCount(+e.target.value)}>{Array.from({length:15},(_,i)=>22+i*17).map(n=><option key={n}>{n}</option>)}</NativeSelect></Field>
        <Field label={t('h3.steps')}><Input type="number" min={1} max={100} value={steps} onChange={e=>setSteps(+e.target.value)}/></Field>
        <Field label={t('h3.seed')}><Input inputMode="numeric" value={seed} onChange={e=>setSeed(e.target.value)}/></Field>
        <Field label={t('h3.background')}><NativeSelect value={background} onChange={e=>setBackground(e.target.value)}>
          <option value="auto">{t('h3.backgroundAuto')}</option><option value="neutral">{t('h3.backgroundNeutral')}</option>
        </NativeSelect></Field>
      </details>
      <div className="inline">
        <Button variant="outline" onClick={()=>void run('project.branch',{action:motion,direction,prompt,width,frames:count,steps,seed,background})}>{t('h3.addBranch')}</Button>
        {branch&&<><Button variant="outline" onClick={()=>void run('project.branch',{id:branch.id,action:motion,direction,prompt,width,frames:count,steps,seed,background})}>{t('h3.saveBranch')}</Button>
          <Button variant="outline" onClick={async()=>{await run('project.branch',{id:branch.id,remove:true});chooseBranch('');}}>{t('h3.removeBranch')}</Button></>}
      </div>
      {motion!=='idle-tail'&&<Button disabled={!usable||!project.masters[direction]} onClick={()=>void queue(false)}>{t('h3.enqueue',{motion:t(`motion.${motion}`),direction})}</Button>}
      {sampleTake&&<>
        <Button variant={motion==='idle-tail'?'default':'outline'} disabled={!usable||!sampleTakeReady}
          onClick={()=>void run('sample.regenerate',{source:sampleTake.id})}>{t('h3.sampleTake')}</Button>
        <small>{t(sampleTakeReady?'h3.sampleTakeHint':'error.sampleMaster')}</small>
      </>}
      <Button variant="outline" disabled={!usable||Object.keys(project.masters).length!==8} onClick={()=>void queue(true)}>{t('h3.enqueuePack')}</Button>
      <details><summary>{t('native.advanced')}</summary>
        <p>{t('native.description')}</p>
        <NativeSelect aria-label={t('native.source')} value={native} onChange={e=>setNative(e.target.value)}>
          <option value="">{t('native.empty')}</option>{doneH3.map(j=><option key={j.id} value={j.id}>{jobTitle(t,j)}</option>)}
        </NativeSelect><Button variant="outline" disabled={!usable} onClick={()=>void run('native.open',{job:native||null})}>{t('native.open')}</Button>
        {state.native_active&&<Button variant="outline" onClick={()=>void run('native.resume')}>{t('native.resume')}</Button>}
      </details>
    </>}
    {panel==='pixel'&&<>
      <p>{t('pixel.description')}</p>
      <Field label={t('pixel.animation')}><NativeSelect aria-label={t('pixel.animation')} value={source?.id||''} onChange={e=>setSourceId(e.target.value)}>
        {!project.sources.length&&<option value="">{t('pixel.noSource')}</option>}{project.sources.map(s=><option key={s.id} value={s.id}>{clipTitle(t,s.label,s)} · {t('unit.frames',{count:s.frames.length})}</option>)}</NativeSelect></Field>
      {source&&<small>{source.size.join(' × ')} · {source.mode==='rgba'?t('pixel.rgba'):'ToonOut'} · {source.provenance.provider}</small>}
      <details open={!project.sources.length}><summary>{t('pixel.import')}</summary>
        <Field label={t('pixel.clipName')}><Input value={sourceLabel} placeholder={t('pixel.imported')} onChange={e=>setSourceLabel(e.target.value)}/></Field>
        {chooseDirection}
        <Field label={t('pixel.inputType')}><NativeSelect value={sourceMode} onChange={e=>setSourceMode(e.target.value)}><option value="rgba">{t('pixel.transparent')}</option><option value="toonout">{t('pixel.opaque')}</option></NativeSelect></Field>
        <Field label={t('pixel.fps')}><Input value={fps} onChange={e=>setFps(e.target.value)}/></Field>
        <Field label={t('pixel.seconds')}><Input placeholder="1/24,1/24,…" value={times} onChange={e=>setTimes(e.target.value)}/></Field>
        <Button variant="outline" onClick={async()=>{const path=await openFile('graph');if(path)setGraph(path);}}>{t(graph?'pixel.changeWorkflow':'pixel.attachWorkflow')}</Button>
        <Button variant="outline" onClick={()=>void importFrames()}>{t('pixel.choosePngs')}</Button>
      </details>
      <details><summary>{t('pixel.cropTiming')}</summary>
        <Field label={t('pixel.squareCrop')}><Input placeholder={t('pixel.cropHint')} value={crop} onChange={e=>setCrop(e.target.value)}/></Field>
        <Field label={t('pixel.pivot')}><Input value={pivot} onChange={e=>setPivot(e.target.value)}/></Field>
        <Field label={t('pixel.start')}><Input type="number" min={0} placeholder="0" value={start} onChange={e=>setStart(e.target.value)}/></Field>
        <Field label={t('pixel.end')}><Input type="number" min={2} value={stop} placeholder={String(source?.frames.length||'')} onChange={e=>setStop(e.target.value)}/></Field>
        <Field label={t('pixel.durations')}><Input placeholder="41,42,…" value={editTime} onChange={e=>setEditTime(e.target.value)}/></Field>
        <Field label={t('pixel.regions')}><Textarea placeholder='{"canvas":[128,128],"rectangles":[[32,32,96,118]]}' value={regions} onChange={e=>setRegions(e.target.value)}/></Field>
        <Label className="toggle"><Checkbox checked={loop} onCheckedChange={value=>setLoop(value===true)}/>{t('pixel.loop')}</Label>
      </details>
      <Button disabled={!source} onClick={()=>void submitPixels()}>{t('pixel.render')}</Button>
    </>}
    {panel==='export'&&<>
      <p>{t('export.description')}</p>
      {project.renders.length===0&&<p>{t('export.empty')}</p>}
      {project.renders.map((r,i)=><div key={r.id} className="export-row"><Label className="toggle">
        <Checkbox checked={exports.includes(r.id)} onCheckedChange={value=>setExports(value?[...exports,r.id]:exports.filter(id=>id!==r.id))}/>
          <span>{clipTitle(t,r.label,project.sources.find(s=>s.id===r.source))}<small>v{i+1} · {t('unit.frames',{count:r.frame_count})}</small></span></Label><Button variant="outline" aria-label={t('export.preview',{label:clipTitle(t,r.label,project.sources.find(s=>s.id===r.source))})} onClick={()=>onPick(r.id)}>▶</Button></div>)}
      <Button disabled={!project.renders.length} onClick={async()=>{
        const [folder]=await window.studio.choose('folder');const ids=exports.length?exports:project.renders.map(r=>r.id);
        if(folder)await run('sprites.export',{folder,ids});
      }}>{t(exports.length?'export.selected':'export.all')}</Button>
    </>}
  </aside>;
}
