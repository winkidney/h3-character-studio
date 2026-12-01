import {useState, type Dispatch, type SetStateAction} from 'react';
import {FileImageIcon, FingerprintIcon, ImagePlusIcon, SlidersHorizontalIcon} from 'lucide-react';
import {Button} from '@/components/ui/button';
import {Checkbox} from '@/components/ui/checkbox';
import {Input} from '@/components/ui/input';
import {Label} from '@/components/ui/label';
import {NativeSelect} from '@/components/ui/native-select';
import {Textarea} from '@/components/ui/textarea';
import {Field} from './field';
import {clipTitle, imageTitle, jobTitle, useI18n, type MessageKey} from './i18n';
import {asset, directions, type Direction, type Image, type Invoke, type Motion, type MotionDraft, type Project, type State} from './types';

const extraMotions:Motion[]=['idle-breathe','idle-look','dance'];
const motions:Motion[]=['walk','idle-tail',...extraMotions];
const validInteger=(value:number,min:number,max:number,step=1)=>Number.isInteger(value)&&value>=min&&value<=max&&value%step===0;

function ReferenceInput({role, project, value, display, onChange, run}:{role:'view'|'identity'; project:Project; value:string;
  display?:Image; onChange:(id:string)=>void; run:Invoke}) {
  const {t}=useI18n();
  const [dimensions,setDimensions]=useState<{id:string;size:string}>();
  const title=t(role==='view'?'h3.viewInput':'h3.identityInput');
  const thumbnail=display && asset(project.id,display.path);
  const upload=async()=>{
    const [path]=await window.studio.choose('png');
    if(!path)return;
    const reply=await run('image.import',{path,role:'motion-reference'}) as {image:string}|undefined;
    if(reply?.image)onChange(reply.image);
  };
  return <div className="motion-ref">
    <div className="motion-ref-header">
      <div className="checker motion-ref-thumb">
        {display&&thumbnail?<img src={thumbnail} alt={title} onLoad={e=>setDimensions({id:display.id,size:`${e.currentTarget.naturalWidth} × ${e.currentTarget.naturalHeight}`})}/>
          :role==='view'?<FileImageIcon aria-hidden/>:<FingerprintIcon aria-hidden/>}
      </div>
      <div className="motion-ref-meta"><strong>{title}</strong>
        <small title={display?imageTitle(t,display):undefined}>{display?imageTitle(t,display):t('h3.noSelectedImage')}</small>
        {display&&<small className="motion-ref-size">{display.size?.join(' × ')||(dimensions?.id===display.id?dimensions.size:'')}</small>}
      </div>
    </div>
    <div className="motion-ref-controls">
      <NativeSelect aria-label={title} value={value} onChange={e=>onChange(e.target.value)}>
        <option value="">{t(role==='view'?'h3.useApprovedOriginal':'h3.noIdentityInput')}</option>
        {project.images.map(img=><option key={img.id} value={img.id}>{imageTitle(t,img)}</option>)}
      </NativeSelect>
      <Button aria-label={t(role==='view'?'h3.chooseViewPng':'h3.chooseIdentityPng')} title={t('h3.importReference')}
        variant="outline" size="icon" onClick={()=>void upload()}><ImagePlusIcon/></Button>
    </div>
    <small>{t(role==='view'?'h3.viewInputHint':'h3.identityInputHint')}</small>
  </div>;
}

export function MotionEditor({draft, onDraft, project, state, branchId, chooseBranch, run}:{draft:MotionDraft;
  onDraft:Dispatch<SetStateAction<MotionDraft>>; project:Project; state:State; branchId:string; chooseBranch:(id:string)=>void; run:Invoke}) {
  const {t,locale}=useI18n();
  const [recipe,setRecipe]=useState('');
  const [notice,setNotice]=useState<{guides:number}>();
  const [native,setNative]=useState('');
  const {action,direction}=draft;
  const set=<K extends keyof MotionDraft>(key:K,value:MotionDraft[K])=>onDraft(previous=>({...previous,[key]:value}));
  const options=state.h3_options;
  const master=project.images.find(img=>img.id===project.masters[direction]);
  const view=project.images.find(img=>img.id===(draft.view_id||master?.provenance.source))||master;
  const identity=project.images.find(img=>img.id===draft.identity_id);
  const sameImage=!!view&&identity?.sha256===view.sha256;
  const missingImage=!!(draft.view_id&&!project.images.some(img=>img.id===draft.view_id)||draft.identity_id&&!identity);
  const usable=state.models.ready&&state.pack.ready;
  const backgroundGood=draft.background==='auto'||/^#[\da-f]{6}$/i.test(draft.background);
  const seedGood=/^\d{1,20}$/.test(draft.seed)&&BigInt(draft.seed)<2n**64n;
  const numbersGood=validInteger(draft.steps,1,100)&&draft.fps>=1&&draft.fps<=60&&draft.denoise>0&&draft.denoise<=1&&
    validInteger(draft.tile_size,64,4096,32)&&validInteger(draft.overlap,0,4096,32)&&draft.overlap*4<=draft.tile_size&&
    validInteger(draft.temporal_size,8,4096,4)&&validInteger(draft.temporal_overlap,4,4096,4)&&draft.temporal_overlap*2<=draft.temporal_size;
  const inputsValid=backgroundGood&&seedGood&&numbersGood&&!missingImage;
  const promptReady=draft.prompt_mode==='studio'||!!draft.prompt.trim();
  const jobs=project.jobs.filter(j=>j.kind==='h3');
  const done=jobs.filter(j=>j.state==='done');
  const samples=project.sources.filter(s=>s.provenance.sample_recipe);
  const matchingSample=samples.find(s=>s.direction===direction&&s.provenance.action===action);
  const selected=recipe||(matchingSample?`source:${matchingSample.id}`:jobs[0]?`job:${jobs[0].id}`:'');
  const pickRecipe=async()=>{
    const [kind,id]=selected.split(':');
    if(!id)return;
    const output=await run('h3.recipe',{[kind]:id}) as {draft:MotionDraft;omitted_guides:number}|undefined;
    if(output){chooseBranch('');onDraft(output.draft);setNotice({guides:output.omitted_guides});}
  };
  const queue=(pack:boolean)=>{
    const clips=pack?[...directions.map(d=>({action:'walk',direction:d})),...extraMotions.map(a=>({action:a,direction}))]:[{action,direction}];
    return run('h3.enqueue',{...draft,clips,...(pack?{view_id:'',prompt:'',prompt_mode:'studio'}:{})});
  };
  const range=(key:'width'|'height'|'frames',label:MessageKey,values:number[])=><Field label={t(label)}>
    <NativeSelect value={draft[key]} onChange={e=>set(key,+e.target.value)}>{values.map(n=><option key={n}>{n}</option>)}</NativeSelect>
  </Field>;
  const numeric=(key:'steps'|'fps'|'denoise'|'tile_size'|'overlap'|'temporal_size'|'temporal_overlap',label:MessageKey,min:number,max:number,step=1)=>
    <Field label={t(label)}><Input type="number" step={step} min={min} max={max} value={Number.isNaN(draft[key])?'':draft[key]}
      onChange={e=>set(key,e.target.valueAsNumber)}/></Field>;
  const toggle=(key:'auto_pixels'|'anchor_end'|'allow_upscale',label:MessageKey)=><Label className="toggle motion-toggle">
    <Checkbox checked={draft[key]} onCheckedChange={v=>set(key,v===true)}/>{t(label)}
  </Label>;
  const choices=(key:'sampler'|'scheduler',label:MessageKey,items:string[])=><Field label={t(label)}><NativeSelect value={draft[key]}
    onChange={e=>set(key,e.target.value)}>{items.map(item=><option key={item}>{item}</option>)}</NativeSelect></Field>;
  const stamp=new Intl.DateTimeFormat(locale,{hour:'2-digit',minute:'2-digit'});

  return <div className="motion-editor">
    <p>{t('h3.description')}</p>
    {!usable&&<p className="notice">{t('h3.setupRequired')}</p>}
    <Field label={t('h3.branch')}><NativeSelect value={branchId} onChange={e=>{
      chooseBranch(e.target.value);setNotice(undefined);if(!e.target.value)onDraft(options.defaults);
    }}><option value="">{t('h3.default')}</option>{project.branches.map(b=><option value={b.id} key={b.id}>{t(`motion.${b.action}`)} · {b.direction}</option>)}</NativeSelect></Field>
    {(jobs.length>0||samples.length>0)&&<div className="motion-reader">
      <Field label={t('h3.recipe')}><NativeSelect value={selected} onChange={e=>setRecipe(e.target.value)}>
        {jobs.length>0&&<optgroup label={t('h3.taskRecipes')}>{jobs.map(j=><option value={`job:${j.id}`} key={j.id}>{jobTitle(t,j)} · {stamp.format(j.created*1000)}</option>)}</optgroup>}
        {samples.length>0&&<optgroup label={t('h3.sampleRecipes')}>{samples.map(s=><option value={`source:${s.id}`} key={s.id}>{clipTitle(t,s.label,s)}</option>)}</optgroup>}
      </NativeSelect></Field>
      <Button variant="outline" onClick={()=>void pickRecipe()}>{t('h3.loadRecipe')}</Button>
      {notice&&<small role="status">{notice.guides?t('h3.guidesOmitted',{count:notice.guides}):t('h3.recipeLoaded')}</small>}
    </div>}
    <section className="motion-section" aria-label={t('h3.parameters')}>
      <h3><SlidersHorizontalIcon aria-hidden/>{t('h3.parameters')}</h3>
      <div className="motion-grid">
        <Field label={t('h3.motion')}><NativeSelect value={action} onChange={e=>set('action',e.target.value as Motion)}>
          {motions.map(a=><option key={a} value={a}>{t(`motion.${a}`)}</option>)}
        </NativeSelect></Field>
        <Field label={t('masters.direction')}><NativeSelect value={direction} onChange={e=>onDraft({...draft,direction:e.target.value as Direction,view_id:''})}>
          {directions.map(d=><option key={d} value={d}>{d} · {t(`direction.${d}`)}</option>)}
        </NativeSelect></Field>
        {range('width','h3.width',options.canvas)}{range('height','h3.height',options.canvas)}
        {range('frames','h3.frames',options.frames)}{numeric('steps','h3.steps',1,100)}
      </div>
      <Field label={t('h3.seed')}><Input inputMode="numeric" value={draft.seed} onChange={e=>set('seed',e.target.value)}/></Field>
      <details><summary>{t('h3.advancedParameters')}</summary>
        <div className="motion-grid">
          {choices('sampler','h3.sampler',options.samplers)}{choices('scheduler','h3.scheduler',options.schedulers)}
          {numeric('denoise','h3.denoise',0.01,1,0.01)}{numeric('fps','h3.outputFps',1,60,0.01)}
          {numeric('tile_size','h3.tileSize',64,4096,32)}{numeric('overlap','h3.overlap',0,4096,32)}
          {numeric('temporal_size','h3.temporalSize',8,4096,4)}{numeric('temporal_overlap','h3.temporalOverlap',4,4096,4)}
        </div>
        <small>{t('h3.fpsHint')}</small>
        <Field label={t('h3.background')}><Input value={draft.background} placeholder="auto / #00ff00" onChange={e=>set('background',e.target.value)}/></Field>
        <div className="motion-colors">
          {[['auto','h3.colorAuto'],['#808080','h3.colorGray'],['#00ff00','h3.colorGreen'],['#ff00ff','h3.colorMagenta']].map(([color,label])=>
            <Button key={color} aria-pressed={draft.background===color} size="sm" variant="outline" onClick={()=>set('background',color)}>{t(label as MessageKey)}</Button>)}
        </div>
        {toggle('anchor_end','h3.anchorEnd')}{toggle('allow_upscale','h3.allowUpscale')}
      </details>
    </section>
    <section className="motion-section" aria-label={t('h3.imageInputs')}>
      <h3><FileImageIcon aria-hidden/>{t('h3.imageInputs')}</h3>
      <ReferenceInput role="view" project={project} value={draft.view_id} display={view} onChange={id=>set('view_id',id)} run={run}/>
      <ReferenceInput role="identity" project={project} value={draft.identity_id} display={identity} onChange={id=>set('identity_id',id)} run={run}/>
      {sameImage&&<small className="notice">{t('h3.sameReference')}</small>}
    </section>
    <section className="motion-section" aria-label={t('h3.prompt')}>
      <Field label={t('h3.promptMode')}><NativeSelect value={draft.prompt_mode} onChange={e=>set('prompt_mode',e.target.value as MotionDraft['prompt_mode'])}>
        <option value="studio">{t('h3.promptTemplate')}</option><option value="verbatim">{t('h3.promptVerbatim')}</option>
      </NativeSelect></Field>
      <Field label={t('h3.prompt')}><Textarea className="motion-prompt" rows={6} maxLength={16000} value={draft.prompt}
        placeholder={t(draft.prompt_mode==='studio'?'h3.notesPlaceholder':'h3.promptPlaceholder')} onChange={e=>set('prompt',e.target.value)}/></Field>
      <small>{t(draft.prompt_mode==='studio'?'h3.templateHint':'h3.verbatimHint')}</small>
    </section>
    {toggle('auto_pixels','h3.autoPixels')}
    {!inputsValid&&<small className="notice">{t('h3.invalidParameters')}</small>}
    {!master&&<small>{t('error.masterRequired')}</small>}
    <Button className="motion-submit" disabled={!usable||!master||!inputsValid||sameImage||!promptReady}
      onClick={()=>void queue(false)}>{t('h3.enqueue',{motion:t(`motion.${action}`),direction})}</Button>
    <details><summary>{t('h3.saveOrBatch')}</summary>
      <div className="motion-colors">
        <Button variant="outline" disabled={!inputsValid} onClick={()=>void run('project.branch',draft)}>{t('h3.addBranch')}</Button>
        {branchId&&<><Button variant="outline" disabled={!inputsValid} onClick={()=>void run('project.branch',{id:branchId,...draft})}>{t('h3.saveBranch')}</Button>
          <Button variant="outline" onClick={async()=>{if(await run('project.branch',{id:branchId,remove:true}))chooseBranch('');}}>{t('h3.removeBranch')}</Button></>}
      </div>
      <Button variant="outline" disabled={!usable||!inputsValid||Object.keys(project.masters).length!==8} onClick={()=>void queue(true)}>{t('h3.enqueuePack')}</Button>
      <small>{t('h3.packHint')}</small>
    </details>
    <details><summary>{t('native.advanced')}</summary>
      <p>{t('native.description')}</p>
      <NativeSelect aria-label={t('native.source')} value={native} onChange={e=>setNative(e.target.value)}>
        <option value="">{t('native.empty')}</option>{done.map(j=><option key={j.id} value={j.id}>{jobTitle(t,j)}</option>)}
      </NativeSelect><Button variant="outline" disabled={!usable} onClick={()=>void run('native.open',{job:native||null})}>{t('native.open')}</Button>
      {state.native_active&&<Button variant="outline" onClick={()=>void run('native.resume')}>{t('native.resume')}</Button>}
    </details>
  </div>;
}
