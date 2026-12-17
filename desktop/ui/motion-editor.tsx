import {motionBlocker, motionLaunch} from './steps';
import {isDirectionalMotion} from './types';
import {useState} from 'react';
import {CopyIcon, FileTextIcon, ImagePlusIcon, SlidersHorizontalIcon, Trash2Icon} from 'lucide-react';
import {Button} from '@/components/ui/button';
import {Checkbox} from '@/components/ui/checkbox';
import {Dialog, DialogClose, DialogTrigger} from '@/components/ui/dialog';
import {Input} from '@/components/ui/input';
import {Label} from '@/components/ui/label';
import {NativeSelect} from '@/components/ui/native-select';
import {EditorDialog} from './editor-dialog';
import {Field, Need, openWhen} from './field';
import {Blocked, blockTitle, type Block} from './blocked';
import {directionImage} from './inputs';
import {explain, imageTitle, translate, useI18n, type MessageKey, type Problem} from './i18n';
import {actionIssues} from './canvas-model';
import {PromptDialog} from './prompt-editor';
import {useImageImport} from './image-check';
import {h3StatusMessage} from './settings';
import {MotionSourceSection, sourceFrames} from './reference-motion';
import {asset, directions, type ActionNode, type Direction, type DirectionOverride, type Invoke, type MotionCommon,
  type MotionSubmission, type Project, type PromptLayer, type State} from './types';

type EditNode=(edit:(node:ActionNode)=>ActionNode)=>void;

/** `onMotionRef` opens a reference motion's dialog, or imports a new clip without an id. */
export function MotionEditor({node,onChange,onDuplicate,onRemove,onQueue,project,state,global,recipeIssue,busy,run,onH3Settings,
  onFinishing,onReferences,onMotionRef}:{
  node:ActionNode; onChange:EditNode; onDuplicate:{run?:()=>void;block?:Block}; onRemove:()=>void;
  onQueue:(row:MotionSubmission)=>void; project:Project;state:State;global:PromptLayer;recipeIssue?:Problem;busy:boolean;run:Invoke;
  onH3Settings:()=>void; onFinishing:()=>void; onReferences:()=>void; onMotionRef:(id?:string)=>void;
}) {
  const {t}=useI18n();
  const [direction,onDirection]=useState<Direction>();
  const [batchChoice,setBatch]=useState<boolean>();
  const [editing,setEditing]=useState(false);
  const [prompting,setPrompting]=useState(false);
  const {common}=node;
  const directional=isDirectionalMotion(common.action);
  const {chosen,focused,batch,directions:launchDirections}=motionLaunch(node,project,direction,batchChoice);
  // The same reason sets the card's step (steps.ts), so the card and its buttons never disagree.
  const reason=motionBlocker(node,project,state,global,launchDirections);
  const setupIssue=state.h3&&'issue' in state.h3?state.h3.issue:undefined;
  const launch=(process:boolean)=>onQueue({id:node.id,directions:launchDirections,process});
  // Each block names its cause and the one place that fixes it.
  const fixFor=(problem:Problem)=>problem.key==='board.needDirections'?{label:t('board.toReferences'),run:onReferences}
    :problem.key==='board.needPrompt'||problem.key==='prompt.legacyBlocked'?{label:t('prompt.edit'),run:()=>setPrompting(true)}
    :problem.key==='queue.nativeNotice'?{label:t('native.resume'),run:()=>void run('native.resume')}
    :problem===setupIssue||problem.key==='motionRef.modelsMissing'?{label:t('h3Setup.openSettings'),run:onH3Settings}
    :['motionRef.preparing','motionRef.notExtracted','motionRef.scopeUnusable','motionRef.noClip','motionRef.videoLength'].includes(problem.key)&&node.motion_source
      ?{label:t('motionRef.openRef'),run:()=>onMotionRef(node.motion_source!.ref)}
    :problem.key.startsWith('h3Setup.')?undefined
    :{label:t('board.openParameters'),run:()=>setEditing(true)};
  const block:Block|undefined=reason?{reason,fix:fixFor(reason)}:undefined;
  const processBlock:Block|undefined=block??(recipeIssue?{reason:{key:'board.recipeBlocked',values:{problem:explain(t,recipeIssue)}},
    fix:{label:t('board.toFinishing'),run:onFinishing}}:undefined);
  const directionOption=(d:Direction)=><option key={d} value={d}>{d} · {t(`direction.${d}`)}
    {!project.masters[d]?' · '+t('inputs.missing'):''}</option>;
  const selectView=(d:Direction)=>onChange(current=>({...current,directions:[d],view_id:''}));
  const oneView=directions.filter(d=>d===focused||project.masters[d]);
  const cap=sourceFrames(node,project,state.h3_options.frames);
  const frames=cap?Math.min(cap,common.frames):common.frames;
  return <div className="motion-editor">
    <div className="inline spread motion-card-meta">
      <span className="editor-tag">{t(directional?'motionCard.directional':'motionCard.single')}</span>
      <small className="mono">{node.motion_source&&<span className="editor-tag">{t(`motionSource.${node.motion_source.kind}`)}</span>}
        {frames} {t('motionCard.frames')} · {node.motion_source?.kind==='video'?12:common.steps} {t('motionCard.steps')}</small>
    </div>
    {directional?<div className={chosen.length>1?'motion-grid launch-scope':undefined}>
      <Field label={t('action.editDirection')}><NativeSelect value={focused} onChange={e=>onDirection(e.target.value as Direction)}>
        {(chosen.length?chosen:[focused]).map(directionOption)}
      </NativeSelect></Field>
      {chosen.length>1&&<Field label={t('board.generateScope')}><NativeSelect value={batch?'all':'one'} onChange={e=>setBatch(e.target.value==='all')}>
        <option value="all">{t('action.generateMany',{count:chosen.length})}</option>
        <option value="one">{t('action.generateDirection',{direction:focused})}</option>
      </NativeSelect></Field>}
    </div>:<Field label={t('motionCard.sourceDirection')}><NativeSelect value={focused} onChange={e=>selectView(e.target.value as Direction)}>
      {oneView.map(directionOption)}
    </NativeSelect></Field>}
    <div className="inline motion-launch">
      <Button size="sm" disabled={busy||!!block} title={blockTitle(t,block)} onClick={()=>launch(false)}>{t('board.generateOnly')}</Button>
      <Button size="sm" variant="outline" disabled={busy||!!processBlock} title={blockTitle(t,processBlock)} onClick={()=>launch(true)}>{t('board.generateProcess')}</Button>
    </div>
    <Blocked block={busy?undefined:processBlock} testId="generate-blocked"/>
    <div className="inline wrap card-edit-actions">
      <PromptDialog trigger={<Button size="sm" variant="ghost"><FileTextIcon/>{t('prompt.edit')}</Button>} project={project}
        node={node} direction={focused} global={global} onNode={onChange} open={prompting} onOpen={setPrompting}/>
      <Dialog open={editing} onOpenChange={setEditing}>
        <DialogTrigger asChild><Button size="sm" variant="ghost"><SlidersHorizontalIcon/>{t('editor.parameters')}</Button></DialogTrigger>
        <EditorDialog title={node.name||t('action.newName')} description={t('motionCard.settingsHelp')}>
          <MotionSettings node={node} focused={focused} chosen={chosen} selectDirection={onDirection}
            onChange={onChange} onDuplicate={onDuplicate} onRemove={onRemove} project={project} state={state} run={run}
            onMotionRef={id=>{setEditing(false);onMotionRef(id);}} onH3Settings={()=>{setEditing(false);onH3Settings();}}/>
        </EditorDialog>
      </Dialog>
    </div>
  </div>;
}

function MotionSettings({node,focused,chosen,selectDirection,onChange,onDuplicate,onRemove,project,state,run,onMotionRef,onH3Settings}:{
  node:ActionNode;focused:Direction;chosen:Direction[];selectDirection:(d:Direction)=>void;onChange:EditNode;
  onDuplicate:{run?:()=>void;block?:Block};onRemove:()=>void;project:Project;state:State;run:Invoke;
  onMotionRef:(id?:string)=>void;onH3Settings:()=>void;
}) {
  const {t}=useI18n();
  const {common}=node;
  const directional=isDirectionalMotion(common.action);
  const override=directional?node.overrides[focused]??{}:{};
  const viewId=directional?override.view_id??'':node.view_id;
  const selectedView=project.images.find(i=>i.id===viewId)??directionImage(project,focused);
  const identity=(node.use_identity&&project.images.find(i=>i.id===(common.identity_id||project.identity)))||undefined;
  const originals=project.images.filter(i=>i.provenance.provider!=='approved-master');
  const problems=actionIssues(node,state.h3_options,chosen);
  const error=(field:string)=>{const problem=problems.find(p=>p.field===field);return problem&&translate(t,problem);};
  const set=<K extends keyof MotionCommon>(key:K,value:MotionCommon[K])=>
    onChange(row=>({...row,common:{...row.common,[key]:value}}));
  const putOverride=(edit:DirectionOverride)=>onChange(row=>({...row,overrides:{...row.overrides,[focused]:{...row.overrides[focused],...edit}}}));
  const setView=(id:string)=>directional?putOverride({view_id:id||undefined}):onChange(row=>({...row,view_id:id}));
  const {pick,dialog:checkDialog}=useImageImport(run);
  const upload=async()=>{
    const response=await pick({role:'motion-reference'}) as {image?:string}|undefined;
    if(response?.image)setView(response.image);
  };
  const range=(key:'width'|'height'|'frames',label:MessageKey,values:number[])=><Field label={t(label)} need="required" error={error(key)}>
    <NativeSelect value={common[key]} onChange={e=>set(key,+e.target.value)}>{values.map(n=><option key={n}>{n}</option>)}</NativeSelect>
  </Field>;
  const numeric=(key:'steps'|'fps'|'denoise'|'tile_size'|'overlap'|'temporal_size'|'temporal_overlap',
    label:MessageKey,min:number,max:number,step:number|'any'=1)=><Field label={t(label)} need="required"
      hint={t('field.rangeHint',{min,max})} error={error(key)}>
      <Input type="number" step={step} min={min} max={max} value={Number.isFinite(common[key])?common[key]:''}
        onChange={e=>set(key,e.target.valueAsNumber)}/></Field>;
  const toggle=(key:'anchor_end'|'allow_upscale',label:MessageKey)=><Label className="toggle">
    <Checkbox checked={common[key]} onCheckedChange={v=>set(key,v===true)}/>{t(label)}</Label>;
  const choice=(key:'sampler'|'scheduler',label:MessageKey,items:string[])=><Field label={t(label)} need="required" error={error(key)}>
    <NativeSelect value={common[key]} onChange={e=>set(key,e.target.value)}>{items.map(v=><option key={v}>{v}</option>)}</NativeSelect>
  </Field>;
  const followed=sourceFrames(node,project,state.h3_options.frames);
  const nativeBlock:Block|undefined=state.h3?.phase!=='ready'?{reason:h3StatusMessage(state.h3)}:undefined;
  return <div className="editor-settings">
    {checkDialog}
    <Field label={t('action.name')} need="required" error={error('name')}><Input maxLength={80} value={node.name} onChange={e=>onChange(row=>({...row,name:e.target.value}))}/></Field>
    {directional&&<section className="editor-section">
      <div className="inline spread wrap"><h3>{t('inputs.directions')}<Need need="required"/></h3><Button variant="ghost" size="sm"
        onClick={()=>onChange(row=>({...row,directions:[...directions]}))}>{t('action.allDirections')}</Button></div>
      <div className="motion-directions">{directions.map(d=>{
        const last=chosen.includes(d)&&chosen.length===1;
        return <Button key={d} size="sm" variant="outline" aria-pressed={chosen.includes(d)} aria-disabled={last||undefined}
          title={last?t('field.keepOne'):t(`direction.${d}`)} onClick={()=>{
            if(last)return;
            const next=chosen.includes(d)?chosen.filter(x=>x!==d):directions.filter(x=>x===d||chosen.includes(x));
            onChange(row=>({...row,directions:next}));
            selectDirection(next.includes(d)?d:next[0]);
          }}>{d}{!project.masters[d]&&<span className="missing-dot" aria-label={t('inputs.missing')}>·</span>}</Button>;
      })}</div>
      <small className="field-hint">{t(chosen.length===1?'field.keepOne':'action.directionsHint')}</small>
    </section>}
    <section className="editor-section">
      <div className="inline spread wrap"><h3>{t('inputs.references')}</h3>
        {directional&&chosen.length>1?<NativeSelect aria-label={t('action.editDirection')} value={focused}
          onChange={e=>selectDirection(e.target.value as Direction)}>
          {chosen.map(d=><option key={d} value={d}>{d} · {t(`direction.${d}`)}</option>)}
        </NativeSelect>:<span className="editor-tag">{focused} · {t(`direction.${focused}`)}</span>}
      </div>
      <div className="motion-references">
        {[{image:selectedView,name:t('h3.view')},{image:identity,name:t('h3.identity')}].map(({image,name})=>
          <div key={name} className="motion-ref-header">
            <span className="motion-ref-thumb">{image&&<img src={asset(project.id,image.path)} alt=""/>}</span>
            <span className="motion-ref-meta"><strong>{name}</strong><small>{image?.label||t('inputs.missing')}</small></span>
          </div>)}
      </div>
      <div className="motion-grid">
        <Field label={t('h3.view')} need="optional"><div className="motion-ref-controls">
          <NativeSelect aria-label={t('h3.view')} value={viewId} onChange={e=>setView(e.target.value)}>
            <option value="">{t('action.inheritReference')}</option>
            {originals.map(i=><option value={i.id} key={i.id}>{imageTitle(t,i)}</option>)}
          </NativeSelect>
          <Button variant="outline" size="icon" aria-label={t('h3.chooseViewPng')} onClick={()=>void upload()}><ImagePlusIcon/></Button>
        </div></Field>
        <Field label={t('h3.identity')} need="optional"><NativeSelect value={node.use_identity?(common.identity_id||'default'):'none'}
          onChange={e=>{
            const value=e.target.value;
            onChange(row=>({...row,use_identity:value!=='none',common:{...row.common,identity_id:['default','none'].includes(value)?'':value}}));
          }}>
          <option value="default">{t('action.inheritDesign')}</option><option value="none">{t('inputs.noDesign')}</option>
          {originals.map(i=><option value={i.id} key={i.id}>{imageTitle(t,i)}</option>)}
        </NativeSelect></Field>
      </div>
    </section>
    {!directional&&<MotionSourceSection node={node} project={project} state={state} direction={focused}
      onChange={motion_source=>onChange(row=>{
        const next={...row,motion_source};
        const limit=sourceFrames(next,project,state.h3_options.frames);
        const common={...row.common};
        // A skeleton ends wherever the clip ends; pinning the last frame to the start pose would fight it.
        if(motion_source?.kind==='skeleton'&&row.motion_source?.kind!=='skeleton')common.anchor_end=false;
        // A new reference starts at the longest length it covers; the user can shorten it when VRAM is tight.
        if(limit&&(motion_source?.ref!==row.motion_source?.ref||common.frames>limit))common.frames=limit;
        return {...next,common};
      })}
      onOpenRef={onMotionRef} onSettings={onH3Settings}
      onDirection={d=>onChange(row=>({...row,directions:[d],view_id:''}))}/>}
    <section className="editor-section">
      <h3>{t('h3.advancedParameters')}</h3>
      <div className="motion-grid">
        {followed?<Field label={t('h3.frames')} need="required" hint={t('motionSource.framesFollow',{frames:followed})}>
          <NativeSelect value={Math.min(common.frames,followed)} onChange={e=>set('frames',+e.target.value)}>
            {state.h3_options.frames.filter(n=>n<=followed).map(n=><option key={n}>{n}</option>)}</NativeSelect>
        </Field>:range('frames','h3.frames',state.h3_options.frames)}
        <Field label={t('action.duration')}><div className="duration-readout mono">
          {((followed?Math.min(common.frames,followed):common.frames)/common.fps/(node.motion_source?.kind==='skeleton'&&node.motion_source.clean?2:1)).toFixed(2)} s</div></Field>
        {range('width','h3.width',state.h3_options.canvas)}{range('height','h3.height',state.h3_options.canvas)}
        {numeric('steps','h3.steps',1,100)}{numeric('fps','h3.outputFps',1,60,'any')}
        <Field label={t('h3.seed')} need="optional" hint={t('action.seedHint')} error={error('seed')}>
          <Input inputMode="numeric" value={common.seed}
          placeholder={isDirectionalMotion(common.action)?t('h3.seedRecommended'):''} onChange={e=>set('seed',e.target.value)}/></Field>
      </div>
      <Field label={t('h3.background')} need="required" hint={t('action.backgroundHint')} error={error('background')}>
        <Input value={common.background} onChange={e=>set('background',e.target.value)}/></Field>
      <div className="motion-colors">
        {([['auto','h3.colorAuto'],['#808080','h3.colorGray'],['#00ff00','h3.colorGreen'],['#ff00ff','h3.colorMagenta']] as const).map(([color,label])=>
          <Button key={color} size="sm" variant="outline" aria-pressed={common.background===color} onClick={()=>set('background',color)}>{t(label)}</Button>)}
      </div>
      <div className="inline wrap">
        <Label className="toggle"><Checkbox checked={node.loop} onCheckedChange={value=>onChange(row=>({...row,loop:value===true}))}/>{t('pixel.loop')}</Label>
        {toggle('anchor_end','h3.anchorEnd')}
      </div>
      <details ref={openWhen(problems.some(p=>['sampler','scheduler','denoise','tile_size','overlap','temporal_size','temporal_overlap'].includes(p.field??'')))}>
        <summary>{t('motionCard.advanced')}</summary>
        <div className="motion-grid">
          {choice('sampler','h3.sampler',state.h3_options.samplers)}{choice('scheduler','h3.scheduler',state.h3_options.schedulers)}
          {numeric('denoise','h3.denoise',0.01,1,0.01)}
          {numeric('tile_size','h3.tileSize',64,4096,32)}{numeric('overlap','h3.overlap',0,4096,32)}
          {numeric('temporal_size','h3.temporalSize',8,4096,4)}{numeric('temporal_overlap','h3.temporalOverlap',4,4096,4)}
        </div>
        {toggle('allow_upscale','h3.allowUpscale')}
        <div className="inline wrap">
          <Button size="sm" variant="outline" disabled={!!nativeBlock} title={blockTitle(t,nativeBlock)} onClick={()=>void run('native.open')}>{t('native.open')}</Button>
          {state.native_active&&<Button size="sm" variant="outline" onClick={()=>void run('native.resume')}>{t('native.resume')}</Button>}
        </div>
        <Blocked block={nativeBlock}/>
      </details>
    </section>
    <div className="inline wrap">
      <DialogClose asChild><Button type="button" variant="outline" size="sm" disabled={!onDuplicate.run}
        title={blockTitle(t,onDuplicate.block)} onClick={onDuplicate.run}><CopyIcon/>{t('action.duplicate')}</Button></DialogClose>
      {/* Not a DialogClose: declining the confirmation keeps these settings open; removing unmounts them anyway. */}
      <Button type="button" variant="ghost" size="sm" onClick={onRemove}><Trash2Icon/>{t('action.remove')}</Button>
    </div>
    <Blocked block={onDuplicate.block}/>
  </div>;
}
