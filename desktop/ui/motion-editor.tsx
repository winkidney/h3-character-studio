import {CopyIcon, ImagePlusIcon, PlusIcon, Trash2Icon} from 'lucide-react';
import {Button} from '@/components/ui/button';
import {Checkbox} from '@/components/ui/checkbox';
import {Input} from '@/components/ui/input';
import {Label} from '@/components/ui/label';
import {NativeSelect} from '@/components/ui/native-select';
import {Textarea} from '@/components/ui/textarea';
import {Field} from './field';
import {directionImage} from './inputs';
import {imageTitle, useI18n, type MessageKey} from './i18n';
import {asset, directions, type ActionNode, type Direction, type DirectionOverride, type Invoke, type MotionCommon, type Project, type State} from './types';

export function MotionEditor({node,actions,select,onChange,onAdd,onRemove,onQueue,project,state,direction,onDirection,run}:{
  node?:ActionNode; actions:ActionNode[]; select:(id:string)=>void; onChange:(node:ActionNode)=>void; onAdd:(copy?:ActionNode)=>void;
  onRemove:(id:string)=>void; onQueue:(rows:{id:string;directions?:Direction[]}[])=>void;
  project:Project;state:State;direction:Direction;onDirection:(direction:Direction)=>void;run:Invoke;
}) {
  const {t}=useI18n();
  const usable=state.models.ready&&state.pack.ready&&!state.native_active;
  const mayQueue=(action:ActionNode, ds=action.directions)=>usable&&ds.length>0&&ds.every(d=>
    !!project.masters[d]&&(action.common.action!=='custom'&&action.common.prompt_mode!=='verbatim'||
      !!(action.overrides[d]?.prompt??action.common.prompt).trim()));
  const standard=actions.filter(a=>a.directions.length===8&&['walk','idle-breathe','idle-tail'].includes(a.common.action));
  const toolbar=<div className="action-tree">
    <Field label={t('action.choose')}><NativeSelect value={node?.id||''} onChange={e=>select(e.target.value)}>
      {!node&&<option value="">{t('action.empty')}</option>}{actions.map(a=><option value={a.id} key={a.id}>{a.name||t('action.newName')}</option>)}
    </NativeSelect></Field>
    <div className="inline action-tools">
      <Button variant="outline" size="sm" disabled={actions.length>=32} onClick={()=>onAdd()}><PlusIcon/>{t('action.new')}</Button>
      {node&&<><Button variant="outline" size="sm" disabled={actions.length>=32} onClick={()=>onAdd(node)}><CopyIcon/>{t('action.duplicate')}</Button>
        <Button variant="ghost" size="icon-sm" title={t('action.remove')} aria-label={t('action.remove')} onClick={()=>onRemove(node.id)}><Trash2Icon/></Button></>}
    </div>
  </div>;
  if(!node)return <div className="motion-editor">{toolbar}<p>{t('action.emptyHelp')}</p></div>;
  const {common,directions:chosen}=node;
  const focused=chosen.includes(direction)?direction:chosen[0];
  const override=node.overrides[focused]??{};
  const selectedView=project.images.find(i=>i.id===override.view_id)??directionImage(project,focused);
  const identity=(node.use_identity&&project.images.find(i=>i.id===(common.identity_id||project.identity)))||undefined;
  const set=<K extends keyof MotionCommon>(key:K,value:MotionCommon[K])=>onChange({...node,common:{...common,[key]:value}});
  const putOverride=(edit:DirectionOverride)=>onChange({...node,overrides:{...node.overrides,[focused]:edit}});
  const upload=async()=>{
    const [path]=await window.studio.choose('png');
    if(path){
      const response=await run('image.import',{path,role:'motion-reference'}) as {image?:string}|undefined;
      if(response?.image)putOverride({...override,view_id:response.image});
    }
  };
  const range=(key:'width'|'height'|'frames',label:MessageKey,values:number[])=><Field label={t(label)}>
    <NativeSelect value={common[key]} onChange={e=>set(key,+e.target.value)}>{values.map(n=><option key={n}>{n}</option>)}</NativeSelect>
  </Field>;
  const numeric=(key:'steps'|'fps'|'denoise'|'tile_size'|'overlap'|'temporal_size'|'temporal_overlap',
    label:MessageKey,min:number,max:number,step:number|'any'=1)=><Field label={t(label)}>
      <Input type="number" step={step} min={min} max={max} value={Number.isFinite(common[key])?common[key]:''}
        onChange={e=>set(key,e.target.valueAsNumber)}/></Field>;
  const toggle=(key:'auto_pixels'|'anchor_end'|'allow_upscale',label:MessageKey)=><Label className="toggle motion-toggle">
    <Checkbox checked={common[key]} onCheckedChange={v=>set(key,v===true)}/>{t(label)}</Label>;
  const choice=(key:'sampler'|'scheduler',label:MessageKey,items:string[])=><Field label={t(label)}>
    <NativeSelect value={common[key]} onChange={e=>set(key,e.target.value)}>{items.map(v=><option key={v}>{v}</option>)}</NativeSelect>
  </Field>;
  return <div className="motion-editor">
    {toolbar}
    {!state.models.ready||!state.pack.ready?<p className="notice">{t('h3.setupRequired')}</p>:null}
    <Field label={t('action.name')}><Input maxLength={80} value={node.name} onChange={e=>onChange({...node,name:e.target.value})}/></Field>
    <section className="motion-section">
      <div className="inline spread"><h3>{t('inputs.directions')}</h3><Button variant="ghost" size="sm" onClick={()=>onChange({...node,directions:[...directions]})}>{t('action.allDirections')}</Button></div>
      <div className="motion-directions">{directions.map(d=><Button key={d} size="sm" variant="outline" aria-pressed={chosen.includes(d)}
        title={t(`direction.${d}`)} onClick={()=>{
          if(chosen.includes(d)&&chosen.length===1)return;
          onChange({...node,directions:chosen.includes(d)?chosen.filter(x=>x!==d):directions.filter(x=>x===d||chosen.includes(x))});
          onDirection(d);
        }}>{d}{!project.masters[d]&&<span className="missing-dot" aria-label={t('inputs.missing')}>·</span>}</Button>)}</div>
      <Field label={t('action.editDirection')}><NativeSelect value={focused} onChange={e=>onDirection(e.target.value as Direction)}>
        {chosen.map(d=><option key={d} value={d}>{d} · {t(`direction.${d}`)}</option>)}
      </NativeSelect></Field>
      <div className="motion-references">
        {[{image:selectedView,name:t('h3.view')},{image:identity,name:t('h3.identity')}].map(({image,name})=>
          <div key={name} className="motion-ref-header">
            <span className="motion-ref-thumb">{image&&<img src={asset(project.id,image.path)} alt=""/>}</span>
            <span className="motion-ref-meta"><strong>{name}</strong><small>{image?.label||t('inputs.missing')}</small></span>
          </div>)}
      </div>
    </section>
    <Field label={t(common.prompt_mode==='studio'?'action.description':'h3.prompt')}><Textarea className="motion-prompt" rows={4}
      maxLength={16000} value={common.prompt} placeholder={t(common.prompt_mode==='studio'?'h3.notesPlaceholder':'h3.promptPlaceholder')}
      onChange={e=>set('prompt',e.target.value)}/></Field>
    <small>{t(common.prompt_mode==='studio'?'action.descriptionHelp':'h3.verbatimHint')}</small>
    <div className="motion-grid">
      {range('frames','h3.frames',state.h3_options.frames)}
      <Field label={t('action.duration')}><div className="duration-readout mono">{(common.frames/common.fps).toFixed(2)} s</div></Field>
    </div>
    <div className="inline motion-launch">
      <Button disabled={!mayQueue(node,[focused])} onClick={()=>onQueue([{id:node.id,directions:[focused]}])}>{t('action.generateDirection',{direction:focused})}</Button>
      {chosen.length>1&&<Button variant="outline" disabled={!mayQueue(node)} onClick={()=>onQueue([{id:node.id}])}>{t('action.generateMany',{count:chosen.length})}</Button>}
    </div>
    {standard.length===2&&<Button size="sm" variant="ghost" disabled={!standard.every(a=>mayQueue(a))}
      onClick={()=>onQueue(standard.map(a=>({id:a.id})))}>{t('action.queueBasics')}</Button>}
    <details>
      <summary>{t('action.directionOverrides')} · {focused}{Object.keys(override).length>0?' •':''}</summary>
      <Field label={t('action.overridePrompt')}><Textarea maxLength={16000} rows={3} value={override.prompt??''} placeholder={common.prompt||t('action.inherit')}
        onChange={e=>putOverride({...override,prompt:e.target.value||undefined})}/></Field>
      <Field label={t('action.overrideSeed')}><Input inputMode="numeric" value={override.seed??''} placeholder={common.seed}
        onChange={e=>putOverride({...override,seed:e.target.value||undefined})}/></Field>
      <div className="motion-ref-controls">
        <NativeSelect aria-label={t('h3.view')} value={override.view_id??''} onChange={e=>putOverride({...override,view_id:e.target.value||undefined})}>
          <option value="">{t('action.inheritReference')}</option>
          {project.images.filter(i=>i.provenance.provider!=='approved-master').map(i=><option value={i.id} key={i.id}>{imageTitle(t,i)}</option>)}
        </NativeSelect>
        <Button variant="outline" size="icon" aria-label={t('h3.chooseViewPng')} onClick={()=>void upload()}><ImagePlusIcon/></Button>
      </div>
      <Button variant="ghost" size="sm" onClick={()=>putOverride({})}>{t('action.resetOverride')}</Button>
    </details>
    <details>
      <summary>{t('h3.advancedParameters')}</summary>
      <Field label={t('h3.promptMode')}><NativeSelect value={common.prompt_mode}
        onChange={e=>set('prompt_mode',e.target.value as MotionCommon['prompt_mode'])}>
        <option value="studio">{t('h3.promptTemplate')}</option><option value="verbatim">{t('h3.promptVerbatim')}</option>
      </NativeSelect></Field>
      <Field label={t('h3.seed')}><Input inputMode="numeric" value={common.seed} onChange={e=>set('seed',e.target.value)}/></Field>
      <Field label={t('h3.identity')}><NativeSelect value={node.use_identity?(common.identity_id||'default'):'none'}
        onChange={e=>onChange({...node,use_identity:e.target.value!=='none',common:{...common,identity_id:['default','none'].includes(e.target.value)?'':e.target.value}})}>
        <option value="default">{t('action.inheritDesign')}</option><option value="none">{t('inputs.noDesign')}</option>
        {project.images.filter(i=>i.provenance.provider!=='approved-master').map(i=><option value={i.id} key={i.id}>{imageTitle(t,i)}</option>)}
      </NativeSelect></Field>
      <div className="motion-grid">
        {range('width','h3.width',state.h3_options.canvas)}{range('height','h3.height',state.h3_options.canvas)}
        {numeric('steps','h3.steps',1,100)}{numeric('fps','h3.outputFps',1,60,'any')}
        {choice('sampler','h3.sampler',state.h3_options.samplers)}{choice('scheduler','h3.scheduler',state.h3_options.schedulers)}
        {numeric('denoise','h3.denoise',0.01,1,0.01)}
        {numeric('tile_size','h3.tileSize',64,4096,32)}{numeric('overlap','h3.overlap',0,4096,32)}
        {numeric('temporal_size','h3.temporalSize',8,4096,4)}{numeric('temporal_overlap','h3.temporalOverlap',4,4096,4)}
      </div>
      <Field label={t('h3.background')}><Input value={common.background} onChange={e=>set('background',e.target.value)}/></Field>
      <div className="motion-colors">
        {([['auto','h3.colorAuto'],['#808080','h3.colorGray'],['#00ff00','h3.colorGreen'],['#ff00ff','h3.colorMagenta']] as const).map(([color,label])=>
          <Button key={color} size="sm" variant="outline" aria-pressed={common.background===color} onClick={()=>set('background',color)}>{t(label)}</Button>)}
      </div>
      <Label className="toggle"><Checkbox checked={node.loop} onCheckedChange={value=>onChange({...node,loop:value===true})}/>{t('pixel.loop')}</Label>
      {toggle('auto_pixels','h3.autoPixels')}{toggle('anchor_end','h3.anchorEnd')}{toggle('allow_upscale','h3.allowUpscale')}
      <Button variant="outline" disabled={!state.pack.ready||!state.models.ready} onClick={()=>void run('native.open')}>{t('native.open')}</Button>
      {state.native_active&&<Button variant="outline" onClick={()=>void run('native.resume')}>{t('native.resume')}</Button>}
    </details>
  </div>;
}
