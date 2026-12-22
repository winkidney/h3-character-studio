// Reference motions: video clips whose movement a motion card can follow (skeleton control) or be shown (reference
// video generation). One project-level card lists them; one dialog takes a clip from import to an approved extraction.
import {useEffect, useRef, useState, type PointerEvent as ReactPointerEvent} from 'react';
import {CheckIcon, FilmIcon, PlusIcon, Trash2Icon} from 'lucide-react';
import {Button} from '@/components/ui/button';
import {Checkbox} from '@/components/ui/checkbox';
import {Dialog} from '@/components/ui/dialog';
import {Input} from '@/components/ui/input';
import {Label} from '@/components/ui/label';
import {NativeSelect} from '@/components/ui/native-select';
import {EditorDialog} from './editor-dialog';
import {Blocked, type Block} from './blocked';
import {Field} from './field';
import {useI18n, type Message, type MessageKey, type Problem} from './i18n';
import {taskActive} from './canvas-model';
import type {Step} from './steps';
import {asset, type ActionNode, type ClipView, type Direction, type Invoke, type MotionRecord, type MotionScope,
  type MotionSource, type Project, type ReferenceMotion, type State} from './types';

export const motionRefsId='motion-refs';
const FPS=24;
const views:ClipView[]=['front','back','left','right','other'];
const scopes:MotionScope[]=['body','upper','arm-right','arm-left'];
const speeds=[1,0.5,0.3];
// Which directions see the performer the way the clip does (mirrors reference_motion.VIEW_DIRECTIONS).
const viewDirections:Record<ClipView,Direction[]>={front:['S','SE','SW'],back:['N','NE','NW'],left:['W','SW','NW'],
  right:['E','SE','NE'],other:[]};
const bestDirection:Record<ClipView,Direction|undefined>={front:'S',back:'N',left:'W',right:'E',other:undefined};

/** Real-speed frames the interval covers (reference_motion.output_frames). */
export function outputFrames(row:Pick<ReferenceMotion,'start'|'end'|'speed'>) {
  if(row.end===null||!(row.end>row.start))return 0;
  return Math.floor((row.end-row.start)*row.speed*FPS+1e-6);
}

/** The H3 length a take uses: the longest allowed count the motion fills (half speed needs twice the frames). */
export function generationFrames(count:number, allowed:number[], slow=1) {
  return allowed.filter(n=>n<=count*slow-(slow-1)).at(-1);
}

const seconds=(value:number)=>`${value.toFixed(1)} s`;

type Status={key:MessageKey;tone:'busy'|'todo'|'done'|'failed';progress?:Message;issue?:Message};

function entryJobs(project:Project, id:string) {
  return project.jobs.filter(job=>job.reference_motion===id).sort((a,b)=>b.created-a.created);
}

/** Where one clip stands: preparing its preview, waiting for framing, reading poses, waiting for review, usable. */
export function entryStatus(project:Project, row:ReferenceMotion):Status {
  const jobs=entryJobs(project,row.id);
  const active=jobs.find(taskActive);
  if(active)return {key:active.kind==='motion-preview'?'motionRef.status.preparing':'motionRef.status.extracting',
    tone:'busy',progress:active.progress};
  const last=jobs[0];
  const failed=last&&(last.state==='failed'||last.state==='interrupted')&&!(last.kind==='motion-extract'&&row.motion);
  if(failed)return {key:'motionRef.status.failed',tone:'failed',issue:last.issue};
  // No probe and no preview task left (its failed record was cleared): offer the retry instead of waiting forever.
  if(!row.probe)return jobs.length?{key:'motionRef.status.preparing',tone:'busy'}:{key:'motionRef.status.failed',tone:'failed'};
  if(row.motion)return row.approved?{key:'motionRef.status.approved',tone:'done'}:{key:'motionRef.status.review',tone:'todo'};
  if(!row.clip)return {key:'motionRef.status.noClip',tone:'failed'};
  if(row.area==='track'&&!row.subject_box)return {key:'motionRef.status.frame',tone:'todo'};
  return {key:'motionRef.status.extract',tone:'todo'};
}

/** The project card is done when every clip in use is approved; video-only clips need no extraction. */
export function motionRefStep(project:Project, actions:ActionNode[]):Step {
  const rows=project.reference_motions;
  const jobs=project.jobs.filter(job=>job.reference_motion&&taskActive(job));
  if(jobs.length){
    const live=jobs.filter(job=>job.state==='running').length;
    return {status:'running',count:jobs.length,progress:jobs.find(job=>job.progress)?.progress,
      activity:{live,queued:jobs.length-live,unsure:0}};
  }
  const statuses=rows.map(row=>({row,status:entryStatus(project,row)}));
  const failed=statuses.find(s=>s.status.tone==='failed'&&s.row.clip);
  if(failed)return {status:'failed',reason:failed.status.issue??{key:failed.status.key}};
  const skeleton=new Set(actions.flatMap(a=>a.motion_source?.kind==='skeleton'?[a.motion_source.ref]:[]));
  const open=statuses.find(s=>skeleton.has(s.row.id)&&s.status.tone==='todo');
  return open?{status:'todo',reason:{key:open.status.key}}:{status:'done'};
}

function viewLabel(t:ReturnType<typeof useI18n>['t'], view:ClipView) {
  return t(`motionRef.view.${view}` as MessageKey);
}

export function ReferenceMotionCard({project,actions,busy,open,onImport}:{project:Project;actions:ActionNode[];busy:boolean;
  open:(id:string)=>void;onImport:()=>void}) {
  const {t}=useI18n();
  const motions=new Map(project.motions.map(m=>[m.id,m]));
  const users=(id:string)=>actions.filter(a=>a.motion_source?.ref===id).length;
  return <div className="motion-ref-card">
    <ul className="motion-ref-list">
      {project.reference_motions.map(row=>{
        const status=entryStatus(project,row);
        const record=row.motion?motions.get(row.motion):undefined;
        const thumb=record?.previews.overlay??row.preview?.poster_small;
        const count=outputFrames(row);
        return <li key={row.id}>
          <button type="button" className="motion-ref-row" onClick={()=>open(row.id)} data-testid="motion-ref-row">
            <span className="motion-ref-thumb">{thumb?<img src={asset(project.id,thumb)} alt=""/>:<FilmIcon/>}</span>
            <span className="motion-ref-meta"><strong>{row.name}</strong>
              <small>{[row.probe&&t('motionRef.meta',{frames:count,seconds:(count/FPS).toFixed(1),view:viewLabel(t,row.view)}),
                users(row.id)&&t('motionRef.usedBy',{count:users(row.id)})].filter(Boolean).join(' · ')}</small>
              {status.progress&&<small className="mono">{t(status.progress.key as MessageKey,status.progress.values)}</small>}</span>
            <span className="motion-ref-status" data-tone={status.tone}>{t(status.key)}</span>
          </button>
        </li>;
      })}
    </ul>
    <Button size="sm" variant="outline" disabled={busy} onClick={onImport}><PlusIcon/>{t('motionRef.import')}</Button>
    {!project.reference_motions.length&&<small className="field-hint">{t('motionRef.emptyHint')}</small>}
  </div>;
}

/** Pick a video and import it; resolves to the new entry's id. */
export async function importClip(run:Invoke):Promise<string|undefined> {
  const [path]=await window.studio.choose('video');
  if(!path)return undefined;
  const result=await run('motionRef.import',{path}) as {reference_motion?:string}|undefined;
  return result?.reference_motion;
}

type Tab='interval'|'subject'|'review';

export function ReferenceMotionDialog({project,state,id,onClose,run,busy}:{project:Project;state:State;id?:string;
  onClose:()=>void;run:Invoke;busy:boolean}) {
  const {t}=useI18n();
  const row=project.reference_motions.find(r=>r.id===id);
  const [tab,setTab]=useState<Tab>('interval');
  const opened=useRef<string|undefined>(undefined);
  useEffect(()=>{
    if(!row||opened.current===row.id)return;
    opened.current=row.id;
    // A clip already read opens on its review; a new one starts at choosing the interval.
    setTab(row.motion||entryStatus(project,row).key==='motionRef.status.extracting'?'review':'interval');
  },[row]);
  if(!row)return null;
  const status=entryStatus(project,row);
  const save=(fields:Partial<ReferenceMotion>)=>run('motionRef.update',{id:row.id,fields});
  return <Dialog open onOpenChange={value=>{if(!value)onClose();}}>
    <EditorDialog wide title={row.name} description={t('motionRef.dialogHelp')}>
      <div className="motion-ref-tabs" role="tablist">
        {(['interval','subject','review'] as Tab[]).map((name,i)=><Button key={name} size="sm" role="tab"
          variant={tab===name?'default':'outline'} aria-selected={tab===name} onClick={()=>setTab(name)}
          disabled={name!=='interval'&&!row.probe}>{i+1} · {t(`motionRef.tab.${name}` as MessageKey)}</Button>)}
        <span className="motion-ref-status" data-tone={status.tone}>{t(status.key)}</span>
      </div>
      {status.issue&&<Blocked block={{reason:status.issue as Problem}}/>}
      {!row.probe?<Preparing project={project} row={row} status={status} run={run}/>:
        tab==='interval'?<IntervalStep key={row.id} project={project} state={state} row={row} save={save} run={run} busy={busy}
          next={()=>setTab('subject')}/>:
        tab==='subject'?<SubjectStep key={row.id} project={project} state={state} row={row} save={save} run={run} busy={busy}
          next={()=>setTab('review')}/>:
        <ReviewStep project={project} row={row} run={run} busy={busy} reframe={()=>setTab('subject')} close={onClose}/>}
    </EditorDialog>
  </Dialog>;
}

function Preparing({project,row,status,run}:{project:Project;row:ReferenceMotion;status:Status;run:Invoke}) {
  const {t}=useI18n();
  const failed=status.tone==='failed';
  return <div className="motion-ref-preparing">
    <p>{failed?t('motionRef.previewFailed'):t('motionRef.preparingHelp')}</p>
    {status.progress&&<p className="mono">{t(status.progress.key as MessageKey,status.progress.values)}</p>}
    {failed&&row.clip&&<Button size="sm" variant="outline" onClick={()=>void run('motionRef.retryPreview',{id:row.id})}>
      {t('motionRef.retryPreview')}</Button>}
    <RemoveButton project={project} row={row} run={run}/>
  </div>;
}

function RemoveButton({project,row,run}:{project:Project;row:ReferenceMotion;run:Invoke}) {
  const {t}=useI18n();
  const used=project.action_nodes.some(a=>a.motion_source?.ref===row.id);
  return <Button size="sm" variant="ghost" className="danger-text" disabled={used} title={used?t('motionRef.inUse'):undefined}
    onClick={()=>{if(window.confirm(t('motionRef.removeConfirm',{name:row.name})))void run('motionRef.remove',{id:row.id});}}>
    <Trash2Icon/>{t('motionRef.remove')}</Button>;
}

function IntervalStep({project,state,row,save,run,busy,next}:{project:Project;state:State;row:ReferenceMotion;
  save:(fields:Partial<ReferenceMotion>)=>Promise<unknown>;run:Invoke;busy:boolean;next:()=>void}) {
  const {t}=useI18n();
  const video=useRef<HTMLVideoElement>(null);
  const duration=row.probe!.duration;
  const [name,setName]=useState(row.name);
  const [start,setStart]=useState(row.start);
  const [end,setEnd]=useState(row.end??Math.min(duration,10));
  const [speed,setSpeed]=useState(row.speed);
  const [custom,setCustom]=useState(!speeds.includes(row.speed));
  const [view,setView]=useState(row.view);
  const count=outputFrames({start,end,speed});
  const allowed=state.h3_options.frames;
  const frames=generationFrames(count,allowed);
  const max=allowed.at(-1)!;
  const problem:Problem|undefined=!(end>start)?{key:'motionRef.needInterval'}:count>max?{key:'motionRef.tooLong',values:{frames:count}}
    :!frames?{key:'motionRef.tooShort'}:!name.trim()?{key:'field.empty'}:undefined;
  const at=()=>Math.round((video.current?.currentTime??0)*1000)/1000;
  const changed=name!==row.name||start!==row.start||end!==row.end||speed!==row.speed||view!==row.view;
  const apply=async()=>{
    if(changed)await save({name:name.trim(),start,end,speed,view});
    next();
  };
  const left=start/duration*100, width=Math.max(0,(Math.min(end,duration)-start)/duration*100);
  return <div className="motion-ref-step">
    <video ref={video} className="motion-ref-video" src={asset(project.id,row.preview!.preview)} controls muted preload="auto"
      data-testid="motion-ref-video"/>
    <div className="motion-ref-timeline" onClick={event=>{
      const box=event.currentTarget.getBoundingClientRect();
      if(video.current)video.current.currentTime=(event.clientX-box.left)/box.width*duration;
    }}><span className="motion-ref-range" style={{left:`${left}%`,width:`${width}%`}}/></div>
    <div className="motion-grid">
      <Field label={t('motionRef.start')} need="required" hint={t('motionRef.secondsHint',{max:duration.toFixed(1)})}>
        <div className="inline"><Input aria-label={t('motionRef.start')} type="number" step="0.1" min={0} max={duration} value={start}
          onChange={e=>setStart(e.target.valueAsNumber)}/>
          <Button size="sm" variant="outline" onClick={()=>setStart(at())}>{t('motionRef.setStart')}</Button></div>
      </Field>
      <Field label={t('motionRef.end')} need="required">
        <div className="inline"><Input aria-label={t('motionRef.end')} type="number" step="0.1" min={0} max={duration} value={end}
          onChange={e=>setEnd(e.target.valueAsNumber)}/>
          <Button size="sm" variant="outline" onClick={()=>setEnd(at())}>{t('motionRef.setEnd')}</Button></div>
      </Field>
      <Field label={t('motionRef.speed')} need="required" hint={t('motionRef.speedHint')}>
        <div className="inline wrap">
          {speeds.map(value=><Button key={value} size="sm" variant="outline" aria-pressed={!custom&&speed===value}
            onClick={()=>{setCustom(false);setSpeed(value);}}>{value}×</Button>)}
          <Button size="sm" variant="outline" aria-pressed={custom} onClick={()=>setCustom(true)}>{t('motionRef.speedCustom')}</Button>
          {custom&&<Input aria-label={t('motionRef.speed')} className="narrow-input" type="number" step="0.05" min={0.05} max={4}
            value={speed} onChange={e=>setSpeed(e.target.valueAsNumber)}/>}
        </div>
      </Field>
      <Field label={t('motionRef.name')} need="required"><Input maxLength={80} value={name} onChange={e=>setName(e.target.value)}/></Field>
      <Field label={t('motionRef.viewLabel')} need="required" hint={t('motionRef.viewHint')}>
        <NativeSelect value={view} onChange={e=>setView(e.target.value as ClipView)}>
          {views.map(v=><option key={v} value={v}>{viewLabel(t,v)}</option>)}</NativeSelect>
      </Field>
    </div>
    <div className="motion-ref-readout">
      <div><small>{t('motionRef.selected')}</small><b>{seconds(Math.max(0,end-start))}</b></div>
      <div><small>{t('motionRef.realTime')}</small><b>{seconds(count/FPS)}</b></div>
      <div><small>{t('motionRef.frames')}</small><b>{frames??'—'}</b>
        {frames&&frames<count&&<small>{t('motionRef.trimmed',{seconds:((count-frames)/FPS).toFixed(1)})}</small>}</div>
      <div><small>{t('motionRef.cleanFrames')}</small><b>{generationFrames(count,allowed,2)?Math.ceil(generationFrames(count,allowed,2)!/2):'—'}</b></div>
    </div>
    <Blocked block={problem&&{reason:problem}}/>
    <div className="inline spread">
      <RemoveButton project={project} row={row} run={run}/>
      <Button disabled={busy||!!problem} onClick={()=>void apply()}>{t('motionRef.nextSubject')}</Button>
    </div>
  </div>;
}

/** Drag a box on the interval's first frame; coordinates are kept in source pixels. */
function SubjectStep({project,state,row,save,run,busy,next}:{project:Project;state:State;row:ReferenceMotion;
  save:(fields:Partial<ReferenceMotion>)=>Promise<unknown>;run:Invoke;busy:boolean;next:()=>void}) {
  const {t}=useI18n();
  const video=useRef<HTMLVideoElement>(null);
  const [area,setArea]=useState(row.area);
  const [scope,setScope]=useState(row.scope);
  const [box,setBox]=useState(row.subject_box);
  const drag=useRef<{x:number;y:number}|undefined>(undefined);
  const probe=row.probe!;
  useEffect(()=>{if(video.current)video.current.currentTime=row.start;},[row.start]);
  const toSource=(event:ReactPointerEvent<HTMLDivElement>)=>{
    const rect=event.currentTarget.getBoundingClientRect();
    return {x:Math.max(0,Math.min(probe.width,(event.clientX-rect.left)/rect.width*probe.width)),
      y:Math.max(0,Math.min(probe.height,(event.clientY-rect.top)/rect.height*probe.height))};
  };
  const groups=state.model_groups['reference-motion'];
  const block:Block|undefined=!groups.ready?{reason:{key:'motionRef.modelsMissing',values:{group:'reference-motion'}}}
    :state.h3?.phase!=='ready'?{reason:{key:'h3Setup.notReady'}}:area==='track'&&!box?{reason:{key:'motionRef.boxRequired'}}:undefined;
  const extract=async()=>{
    await save({area,scope,subject_box:area==='track'?box:row.subject_box});
    const result=await run('motionRef.extract',{id:row.id});
    if(result)next();
  };
  return <div className="motion-ref-step">
    <Field label={t('motionRef.areaLabel')} need="required">
      <div className="inline wrap">{(['track','full'] as const).map(value=><Button key={value} size="sm" variant="outline"
        aria-pressed={area===value} onClick={()=>setArea(value)}>{t(`motionRef.area.${value}`)}</Button>)}</div>
    </Field>
    <div className="motion-ref-frame" style={{aspectRatio:`${probe.width} / ${probe.height}`}}>
      <video ref={video} src={asset(project.id,row.preview!.preview)} muted preload="auto"/>
      {area==='track'&&<div className="motion-ref-draw" data-testid="motion-ref-draw"
        onPointerDown={event=>{event.currentTarget.setPointerCapture(event.pointerId);drag.current=toSource(event);}}
        onPointerMove={event=>{
          if(!drag.current)return;
          const p=toSource(event), o=drag.current;
          setBox([Math.min(o.x,p.x),Math.min(o.y,p.y),Math.abs(p.x-o.x),Math.abs(p.y-o.y)].map(Math.round) as [number,number,number,number]);
        }}
        onPointerUp={()=>{drag.current=undefined;}}>
        {box&&<span className="motion-ref-box" style={{left:`${box[0]/probe.width*100}%`,top:`${box[1]/probe.height*100}%`,
          width:`${box[2]/probe.width*100}%`,height:`${box[3]/probe.height*100}%`}}/>}
      </div>}
    </div>
    <small className="field-hint">{t(area==='track'?'motionRef.trackHint':'motionRef.fullHint')}</small>
    <Field label={t('motionRef.scopeLabel')} need="required" hint={t('motionRef.scopeHint')}>
      <div className="inline wrap">{scopes.map(value=><Button key={value} size="sm" variant="outline" aria-pressed={scope===value}
        onClick={()=>setScope(value)}>{t(`motionRef.scope.${value}` as MessageKey)}</Button>)}</div>
    </Field>
    <Blocked block={block}/>
    <div className="inline spread">
      <span/>
      <Button disabled={busy||!!block} onClick={()=>void extract()}>{t('motionRef.extract')}</Button>
    </div>
  </div>;
}

function ReviewStep({project,row,run,busy,reframe,close}:{project:Project;row:ReferenceMotion;run:Invoke;busy:boolean;
  reframe:()=>void;close:()=>void}) {
  const {t}=useI18n();
  const record:MotionRecord|undefined=project.motions.find(m=>m.id===row.motion);
  const video=useRef<HTMLVideoElement>(null);
  useEffect(()=>{
    const element=video.current;
    if(!element||!row.preview)return;
    // Plays the interval at real speed: a 0.3x clip runs 3.3 times faster.
    element.playbackRate=Math.min(16,1/row.speed);
    const loop=()=>{if(element.currentTime>=(row.end??0)||element.currentTime<row.start)element.currentTime=row.start;};
    element.currentTime=row.start;
    element.addEventListener('timeupdate',loop);
    void element.play().catch(()=>undefined);
    return ()=>element.removeEventListener('timeupdate',loop);
  },[row.start,row.end,row.speed,row.preview]);
  const status=entryStatus(project,row);
  if(!record)return <div className="motion-ref-preparing">
    <p>{status.tone==='busy'?t('motionRef.extractingHelp'):t('motionRef.notExtracted')}</p>
    {status.progress&&<p className="mono">{t(status.progress.key as MessageKey,status.progress.values)}</p>}
    <Button size="sm" variant="outline" onClick={reframe}>{t('motionRef.tab.subject')}</Button>
  </div>;
  return <div className="motion-ref-step">
    <div className="motion-ref-triptych">
      <figure>{row.preview?<video ref={video} src={asset(project.id,row.preview.preview)} muted/>:<div className="motion-ref-missing">{t('motionRef.noClipShort')}</div>}
        <figcaption>{t('motionRef.original')}</figcaption></figure>
      <figure>{record.previews.skeleton&&<img src={asset(project.id,record.previews.skeleton)} alt=""/>}<figcaption>{t('motionRef.skeleton')}</figcaption></figure>
      <figure>{record.previews.overlay&&<img src={asset(project.id,record.previews.overlay)} alt=""/>}<figcaption>{t('motionRef.overlay')}</figcaption></figure>
    </div>
    <p className="field-hint">{t('motionRef.reviewMeta',{frames:record.frames,seconds:(record.frames/FPS).toFixed(1),
      scope:t(`motionRef.scope.${row.scope}` as MessageKey)})}</p>
    {/* Which parts follow is applied at generation, so it changes here without reading the poses again. */}
    <Field label={t('motionRef.scopeLabel')} need="required" hint={t('motionRef.scopeHint')}>
      <div className="inline wrap">{scopes.map(value=><Button key={value} size="sm" variant="outline" aria-pressed={row.scope===value}
        disabled={busy||!!record.scopes&&!record.scopes.includes(value)}
        title={record.scopes&&!record.scopes.includes(value)?t('motionRef.scopeHidden'):undefined}
        onClick={()=>void run('motionRef.update',{id:row.id,fields:{scope:value}})}>
        {t(`motionRef.scope.${value}` as MessageKey)}</Button>)}</div>
    </Field>
    {record.scopes&&!record.scopes.includes(row.scope)&&<Blocked block={{reason:{key:'motionRef.scopeUnusable',values:{scope:row.scope}}}}/>}
    <h4>{t('motionRef.issues',{count:record.issue_count})}</h4>
    {record.issue_count?<ul className="motion-ref-issues">{record.issues.slice(0,12).map(issue=><li key={issue.frame}>
      {t('motionRef.issueRow',{frame:issue.frame,outside:issue.outside,jumps:issue.jumps})}</li>)}
      {record.issue_count>12&&<li>{t('motionRef.issuesMore',{count:record.issue_count-12})}</li>}</ul>
      :<p className="field-hint">{t('motionRef.noIssues')}</p>}
    <div className="inline spread">
      <div className="inline">{row.clip&&<Button size="sm" variant="outline" onClick={reframe}>{t('motionRef.reframe')}</Button>}
        <RemoveButton project={project} row={row} run={run}/></div>
      {row.approved?<Button variant="outline" disabled={busy} onClick={()=>void run('motionRef.approve',{id:row.id,approved:false})}>
        {t('motionRef.unapprove')}</Button>
        :<Button disabled={busy} onClick={async()=>{if(await run('motionRef.approve',{id:row.id,approved:true}))close();}}>
          <CheckIcon/>{t('motionRef.approve')}</Button>}
    </div>
  </div>;
}

/** Why a card with this source cannot generate now; undefined when it can (or the source is text). */
export function motionSourceIssue(action:ActionNode, project:Project, state:State):Problem|undefined {
  const source=action.motion_source;
  if(!source)return undefined;
  const row=project.reference_motions.find(r=>r.id===source.ref);
  if(!row)return {key:'motionRef.missing'};
  if(!row.probe&&row.clip)return {key:'motionRef.preparing'};
  if(state.engine&&state.engine.engine!=='comfyui')
    return {key:`h3.${state.engine.engine}Unsupported`,values:{setting:'reference_motion'}};
  if(source.kind==='skeleton'){
    if(!row.motion)return {key:'motionRef.notExtracted'};
    const usable=project.motions.find(m=>m.id===row.motion)?.scopes;
    if(usable&&!usable.includes(row.scope))return {key:'motionRef.scopeUnusable',values:{scope:row.scope}};
    if(!state.model_groups['reference-motion'].ready)return {key:'motionRef.modelsMissing',values:{group:'reference-motion'}};
    return undefined;
  }
  if(!row.clip)return {key:'motionRef.noClip'};
  if(!action.use_identity)return {key:'motionRef.videoNeedsDesign'};
  const length=outputFrames(row)/FPS;
  if(length<2||length>15)return {key:'motionRef.videoLength',values:{seconds:length.toFixed(1)}};
  if(!state.model_groups['reference-video'].ready)return {key:'motionRef.modelsMissing',values:{group:'reference-video'}};
  return undefined;
}

/** The frame count a card with a reference uses instead of its own setting. */
export function sourceFrames(action:ActionNode, project:Project, allowed:number[]) {
  const source=action.motion_source;
  const row=source&&project.reference_motions.find(r=>r.id===source.ref);
  if(!source||!row)return undefined;
  return generationFrames(outputFrames(row),allowed,source.kind==='skeleton'&&source.clean?2:1);
}

/** The "motion source" section of the motion editor. */
export function MotionSourceSection({node,project,state,direction,onChange,onOpenRef,onSettings,onDirection}:{
  node:ActionNode;project:Project;state:State;direction:Direction;onChange:(source:MotionSource|undefined)=>void;
  onOpenRef:(id?:string)=>void;onSettings:()=>void;onDirection:(direction:Direction)=>void}) {
  const {t}=useI18n();
  const source=node.motion_source;
  const kind=source?.kind??'text';
  const rows=project.reference_motions;
  const row=source&&rows.find(r=>r.id===source.ref);
  const pick=(next:'text'|'skeleton'|'video', ref=source?.ref??rows[0]?.id)=>{
    if(next==='text'||!ref)onChange(undefined);
    else onChange(next==='skeleton'?{kind:'skeleton',ref,strength:source?.kind==='skeleton'?source.strength:1,
      clean:source?.kind==='skeleton'?source.clean:false}:{kind:'video',ref});
  };
  const issue=motionSourceIssue(node,project,state);
  const mismatch=source?.kind==='skeleton'&&row&&row.view!=='other'&&!viewDirections[row.view].includes(direction);
  const frames=sourceFrames(node,project,state.h3_options.frames);
  const settingsFix=issue?.key==='motionRef.modelsMissing'?{label:t('motionRef.openSettings'),run:onSettings}
    :issue?.key==='motionRef.notExtracted'&&row?{label:t('motionRef.openRef'),run:()=>onOpenRef(row.id)}:undefined;
  return <section className="editor-section" data-testid="motion-source">
    <h3>{t('motionSource.title')}</h3>
    <div className="inline wrap" role="radiogroup" aria-label={t('motionSource.title')}>
      {(['text','skeleton','video'] as const).map(value=><Button key={value} size="sm" variant="outline" role="radio"
        aria-checked={kind===value} aria-pressed={kind===value} disabled={value!=='text'&&!rows.length}
        onClick={()=>pick(value)}>{t(`motionSource.${value}`)}</Button>)}
    </div>
    <small className="field-hint">{t(`motionSource.${kind}Hint`)}</small>
    {!rows.length&&<div className="inline"><Button size="sm" variant="outline" onClick={()=>onOpenRef()}><FilmIcon/>{t('motionRef.import')}</Button></div>}
    {source&&<>
      <Field label={t('motionSource.reference')} need="required">
        <NativeSelect value={source.ref} onChange={e=>pick(kind as 'skeleton'|'video',e.target.value)}>
          {rows.map(r=><option key={r.id} value={r.id}>{r.name} · {viewLabel(t,r.view)}</option>)}
        </NativeSelect>
      </Field>
      {row&&<div className="inline wrap"><span className="editor-tag">{t('motionSource.frames',{frames:frames?Math.min(frames,node.common.frames):'—'})}</span>
        <Button size="sm" variant="ghost" onClick={()=>onOpenRef(row.id)}>{t('motionRef.openRef')}</Button></div>}
      {mismatch&&row&&<p className="blocked-hint warn" role="status">
        <span>{t('motionSource.viewMismatch',{view:viewLabel(t,row.view),direction})}</span>
        {bestDirection[row.view]&&project.masters[bestDirection[row.view]!]&&<Button size="xs" variant="link"
          onClick={()=>onDirection(bestDirection[row.view]!)}>{t('motionSource.useDirection',{direction:bestDirection[row.view]!})}</Button>}
        <Button size="xs" variant="link" onClick={()=>pick('video')}>{t('motionSource.useVideo')}</Button>
      </p>}
      {source.kind==='skeleton'&&<>
        <Field label={t('motionSource.strength')} need="required" hint={t('motionSource.strengthHint')}>
          <Input aria-label={t('motionSource.strength')} type="number" step="0.1" min={0.1} max={2} value={source.strength}
            onChange={e=>onChange({...source,strength:e.target.valueAsNumber})}/>
        </Field>
        <Label className="toggle"><Checkbox checked={source.clean} onCheckedChange={v=>onChange({...source,clean:v===true})}/>
          {t('motionSource.clean')}</Label>
        <small className="field-hint">{t('motionSource.cleanHint')}</small>
      </>}
      {source.kind==='video'&&<small className="field-hint">{t('motionSource.videoDetail')}</small>}
      <Blocked block={issue&&{reason:issue,fix:settingsFix}}/>
    </>}
  </section>;
}
