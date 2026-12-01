import {useEffect, useState} from 'react';
import {Button} from '@/components/ui/button';
import {Checkbox} from '@/components/ui/checkbox';
import {Input} from '@/components/ui/input';
import {Label} from '@/components/ui/label';
import {NativeSelect} from '@/components/ui/native-select';
import {Textarea} from '@/components/ui/textarea';
import {clipTitle, imageTitle, useI18n} from './i18n';
import {Field} from './field';
import {MotionEditor} from './motion-editor';
import {asset, directions, fields, stages, type Branch, type DarkEdgeParameter, type Direction, type Invoke, type MotionDraft,
  type NodeId, type PixelEdgeFailure, type Project, type State, type Template} from './types';

const numberList = (text:string) => text.split(',').map(v=>Number(v.trim()));

export function Inspector({project,panel,branchId,run,state,onStage,onPick,chooseBranch}:{project:Project;panel:NodeId;branchId:string;run:Invoke;state:State;
  onStage:(x:NodeId)=>void;onPick:(id:string)=>void;chooseBranch:(id:string)=>void}) {
  const {t, locale} = useI18n();
  const [draft,setDraft]=useState(project.draft);
  const [name,setName]=useState(project.name);
  const [copy,setCopy]=useState('');
  const [motionDraft,setMotionDraft]=useState(state.h3_options.defaults);
  const direction=motionDraft.direction;
  const setDirection=(value:Direction)=>setMotionDraft(previous=>previous.direction===value?previous:{...previous,direction:value,view_id:''});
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
  const [edgeFitDrafts,setEdgeFitDrafts]=useState<Record<string,string>>({});
  const [finishingDrafts,setFinishingDrafts]=useState<Record<string,boolean>>({});
  const [repairDrafts,setRepairDrafts]=useState<Record<string,Partial<Record<DarkEdgeParameter,string>>>>({});
  const [edgeFailure,setEdgeFailure]=useState<{id:string; detail:PixelEdgeFailure|null}>();
  const [exports,setExports]=useState<string[]>([]);
  const snapshot=JSON.stringify(project.draft);
  useEffect(()=>{setDraft(JSON.parse(snapshot) as Template);},[snapshot]);
  useEffect(()=>{setName(project.name);},[project.name]);
  const branch=project.branches.find(b=>b.id===branchId);
  const branchSnapshot=JSON.stringify(branch||null);
  const defaultsSnapshot=JSON.stringify(state.h3_options.defaults);
  useEffect(()=>{
    const entry=JSON.parse(branchSnapshot) as Branch|null;
    if(entry){const {id,...saved}=entry;
      setMotionDraft({...JSON.parse(defaultsSnapshot) as MotionDraft,...saved,height:entry.height??entry.width,
        background:entry.background==='neutral'?'#808080':entry.background||'auto'});}
  },[branchSnapshot,defaultsSnapshot]);
  const source=project.sources.find(s=>s.id===sourceId) ?? project.sources.at(-1);
  const toonout=source?.mode==='toonout';
  const useBox=source?(finishingDrafts[source.id]??state.pixel_options.edge_finish_defaults[source.mode]):false;
  const editRepair=toonout&&useBox;
  const controls=state.pixel_options.dark_edge_repair;
  const repairDraft=source?repairDrafts[source.id]:undefined;
  const repairFields=(Object.keys(controls) as DarkEdgeParameter[]).map(key=>{
    const field=controls[key];
    const input=repairDraft?.[key]??String(field.default);
    const value=Number(input);
    const valid=Boolean(input.trim())&&Number.isFinite(value)&&value<=field.max
      &&(field.integer?Number.isInteger(value)&&value>=field.min:value>field.min);
    return {key,field,input,value,valid};
  });
  const repairValid=!editRepair||repairFields.every(field=>field.valid);
  const latestPixels=toonout?project.jobs.find(j=>j.kind==='pixels'&&j.source===source.id):undefined;
  const edgeLimit=state.pixel_options.max_edge_fit_error;
  const edgeFitInput=(source&&edgeFitDrafts[source.id])??String(latestPixels?.max_edge_fit_error??edgeLimit.default);
  const edgeFitValue=Number(edgeFitInput);
  const edgeFitValid=!toonout||(Boolean(edgeFitInput.trim())&&Number.isFinite(edgeFitValue)
    &&edgeFitValue>=edgeLimit.min&&edgeFitValue<=edgeLimit.max);
  const setEdgeFitInput=(value:string)=>{if(source)setEdgeFitDrafts(drafts=>({...drafts,[source.id]:value}));};
  const failureId=panel==='pixel'&&latestPixels?.state==='failed'?latestPixels.id:undefined;
  const lastEdgeFailure=edgeFailure?.id===failureId?edgeFailure?.detail:null;
  useEffect(()=>{
    if(!failureId)return;
    let active=true;
    void window.studio.call<PixelEdgeFailure|null>('pixels.edge_failure',{project:project.id,id:failureId})
      .then(reply=>{if(active&&reply.ok)setEdgeFailure({id:failureId,detail:reply.result});}).catch(()=>{});
    return()=>{active=false;};
  },[project.id,failureId]);
  const candidates=project.images.filter(i=>!['approved-master','motion-reference'].includes(i.provenance.provider) && !project.references.includes(i.id));
  const openFile=async(kind:'png'|'graph')=>(await window.studio.choose(kind))[0];
  const importPng=async(role:string)=>{const path=await openFile('png'); if(path)await run('image.import',{path,role,direction});};
  const save=()=>run('project.edit',{name,draft});
  const importFrames=async()=>{
    const paths=(await window.studio.choose('frames')).sort(new Intl.Collator(locale,{numeric:true}).compare);
    if(paths.length)await run('source.import',{paths,direction,mode:sourceMode,label:sourceLabel.trim()||t('pixel.imported'),fps,
      ...(times.trim()?{durations:times.split(',').map(s=>s.trim())}:{}),...(graph?{workflow:graph}:{})});
  };
  const submitPixels=()=>source&&edgeFitValid&&repairValid&&run('pixels.enqueue',{source:source.id,
    options:{loop,pivot:numberList(pivot),edge_finish:useBox,
    ...(crop.trim()?{crop:numberList(crop)}:{}),...(start?{start:Number(start)}:{}),...(stop?{stop:Number(stop)}:{}),
    ...(editTime.trim()?{durations_ms:numberList(editTime)}:{}),...(regions.trim()?{motion_regions:regions}:{}),
    ...(toonout?{max_edge_fit_error:edgeFitValue}:{}),
    ...(editRepair?{dark_edge_repair:Object.fromEntries(repairFields.map(f=>[f.key,f.value]))}:{})}});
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
    {panel==='actions'&&<MotionEditor draft={motionDraft} onDraft={setMotionDraft} project={project} state={state}
      branchId={branchId} chooseBranch={chooseBranch} run={run}/>}
    {panel==='pixel'&&<>
      <p>{t('pixel.description')}</p>
      <Field label={t('pixel.animation')}><NativeSelect aria-label={t('pixel.animation')} value={source?.id||''} onChange={e=>setSourceId(e.target.value)}>
        {!project.sources.length&&<option value="">{t('pixel.noSource')}</option>}{project.sources.map(s=><option key={s.id} value={s.id}>{clipTitle(t,s.label,s)} · {t('unit.frames',{count:s.frames.length})}</option>)}</NativeSelect></Field>
      {source&&<small>{source.size.join(' × ')} · {source.mode==='rgba'?t('pixel.rgba'):'ToonOut'} · {source.provenance.provider}</small>}
      {source&&<div className="motion-section">
        <Label className="toggle"><Checkbox checked={useBox}
          onCheckedChange={value=>setFinishingDrafts(drafts=>({...drafts,[source.id]:value===true}))}/>
          {t(toonout?'pixel.edgeBox':'pixel.boxSampling')}</Label>
        <small>{t(toonout?'pixel.edgeBoxHelp':'pixel.boxSamplingHelp')}</small>
      </div>}
      {editRepair&&<details key={source.id}><summary>{t('pixel.repairAdvanced')}</summary>
        {repairFields.map(({key,field,input,valid})=><Field key={key} label={t(`pixel.repair.${key}`)}>
          <Input type="number" inputMode={field.integer?'numeric':'decimal'} step={field.integer?1:'any'}
            min={field.min} max={field.max} value={input} aria-invalid={!valid}
            onChange={e=>{const value=e.target.value;
              setRepairDrafts(drafts=>({...drafts,[source.id]:{...drafts[source.id],[key]:value}}));}}/>
        </Field>)}
        <Button variant="outline" size="sm" disabled={!Object.keys(repairDraft??{}).length}
          onClick={()=>setRepairDrafts(drafts=>({...drafts,[source.id]:{}}))}>{t('pixel.repairReset')}</Button>
      </details>}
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
      {toonout&&<details open={Boolean(lastEdgeFailure)}><summary>{t('pixel.edgeQuality')}</summary>
        {lastEdgeFailure&&<p className="notice">{t('pixel.edgeFailure',{
          frame:lastEdgeFailure.frame+1,x:lastEdgeFailure.x,y:lastEdgeFailure.y,
          error:lastEdgeFailure.fit_error.toFixed(5),limit:lastEdgeFailure.limit,
        })}</p>}
        <Field label={t('pixel.edgeFitLimit')}><Input type="number" inputMode="decimal" step="0.001"
          min={edgeLimit.min} max={edgeLimit.max} value={edgeFitInput} onChange={e=>setEdgeFitInput(e.target.value)}
          aria-describedby="pixel-edge-fit-help" aria-invalid={!edgeFitValid}/></Field>
        <small id="pixel-edge-fit-help">{t('pixel.edgeFitHelp',{value:edgeLimit.default})}</small>
        {!edgeFitValid&&<small className="notice" role="status">{t('pixel.edgeFitInvalid',{min:edgeLimit.min,max:edgeLimit.max})}</small>}
        <Button variant="outline" size="sm" disabled={edgeFitInput===String(edgeLimit.default)}
          onClick={()=>setEdgeFitInput(String(edgeLimit.default))}>{t('pixel.edgeFitReset')}</Button>
        <small>{t('pixel.edgeFitRetry')}</small>
      </details>}
      {!repairValid&&<small className="notice" role="status">{t('pixel.repairInvalid')}</small>}
      <Button disabled={!source||!edgeFitValid||!repairValid} onClick={()=>void submitPixels()}>{t('pixel.render')}</Button>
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
