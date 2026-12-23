// Fewer frames held longer, after palette post-processing: project-wide settings that single animations may override.
// The worker works out which frames play and for how long (src/rift_frame/studio/cadence.py); this file only shows it.
import {useEffect, useRef, useState, type ReactNode} from 'react';
import {FilmIcon, FolderOpenIcon, LocateFixedIcon, PackageOpenIcon, RotateCcwIcon, SlidersHorizontalIcon} from 'lucide-react';
import {Button} from '@/components/ui/button';
import {Checkbox} from '@/components/ui/checkbox';
import {Input} from '@/components/ui/input';
import {Label} from '@/components/ui/label';
import {NativeSelect} from '@/components/ui/native-select';
import {branchFor, pixelId, takeGroup, type ExportPick} from './canvas-model';
import {Field} from './field';
import {renderTitle} from './history';
import {useI18n, type Issue, type Translator} from './i18n';
import {IssueText} from './issue';
import {seconds, type ActionNode, type Cadence, type Frame, type Invoke, type Project, type Render, type State, type Variant} from './types';

const limits={speed:[.1,4],fps:[1,60]} as const;
const fields=['enabled','speed','fps'] as const;
type FieldName=typeof fields[number];

/** The frames of a finished version as previews play them at one size; `whole` gives all of its own frames. */
export function playedFrames(render:Render|undefined, variant:Variant|undefined, whole=false):Frame[]|undefined {
  const frames=variant?.frames;
  const rows=render?.cadence.frames;
  return !frames||!rows||whole?frames:rows.map(([index,duration,pts,,paint])=>({...frames[index],duration,pts,
    ...(paint&&paint.size===variant.size?{path:paint.path,painted:true}:{})}));
}

const shown=(t:Translator, name:FieldName, value:Cadence[FieldName])=>name==='enabled'?t(value?'cadence.on':'cadence.off')
  :t(name==='speed'?'cadence.speedValue':'cadence.fpsValue',{value:Number(value)});

/** How many frames a preview plays, on versions the pass changes. */
export function CadenceBadge({render}:{render?:Render}) {
  const {t}=useI18n();
  if(!render?.cadence.frames)return null;
  return <span className="cadence-badge" data-testid="cadence-badge" title={t('cadence.badgeHelp',{count:render.frame_count})}>
    {t('cadence.badge',{count:render.cadence.frames.length})}</span>;
}

/** Marks an animation that no longer follows the project's settings, or that has frames chosen by hand. */
export function CadenceTags({render}:{render:Render}) {
  const {t}=useI18n();
  const {own,custom,enabled}=render.cadence;
  const changed=fields.filter(name=>name in own);
  if(!changed.length&&!custom)return null;
  return <span className="cadence-tags">
    {changed.length>0&&<span className="editor-tag cadence-changed" data-testid="cadence-changed"
      title={changed.map(name=>`${t(`cadence.${name}`)} ${shown(t,name,own[name]!)}`).join(' · ')}>{t('cadence.changed')}</span>}
    {custom>0&&<span className="editor-tag cadence-changed" data-testid="cadence-custom">{t('cadence.custom',{count:custom})}</span>}
    {!enabled&&<small>{t('cadence.inactive')}</small>}
  </span>;
}

function useSave(run:Invoke) {
  const [issue,setIssue]=useState<Issue>();
  const save=async(method:string, params:Record<string,unknown>)=>{
    setIssue(undefined);
    try {await run(method,params,{raise:true});} catch(error){setIssue(error as Issue);}
  };
  return {save,issue:issue&&<div role="alert"><IssueText issue={issue}/></div>};
}

/** A number saved when the field is left or Enter is pressed, so half-typed values never reach the project. */
function NumberField({name,value,save,disabled,hint,action}:{name:'speed'|'fps';value:number;save:(value:number)=>Promise<void>;disabled:boolean;
  hint?:string;action?:ReactNode}) {
  const {t}=useI18n();
  const [text,setText]=useState(String(value));
  useEffect(()=>setText(String(value)),[value]);
  const [min,max]=limits[name];
  const number=text.trim()===''?NaN:Number(text);
  const bad=!(number>=min&&number<=max);
  // Saving after Enter disables the field, which also takes the focus away; that must not save again.
  const sent=useRef<number>(undefined);
  const commit=()=>{
    if(bad||number===value||number===sent.current)return;
    sent.current=number;
    void save(number).finally(()=>{sent.current=undefined;});
  };
  return <Field label={t(`cadence.${name}`)} hint={hint} error={bad?t('field.range',{min,max}):undefined} action={action}>
    <Input type="number" min={min} max={max} step={name==='speed'?.1:1} value={text} disabled={disabled} data-testid={'cadence-'+name}
      onChange={e=>setText(e.target.value)} onBlur={()=>bad?setText(String(value)):commit()} onKeyDown={e=>{if(e.key==='Enter')commit();}}/>
  </Field>;
}

/** The workflow card after palette post-processing: the settings every animation follows unless it has its own. */
export function CadenceCard({project,actions,picks,run,busy,locate}:{project:Project;actions:ActionNode[];picks:ExportPick[];run:Invoke;
  busy:boolean;locate:(id:string)=>void}) {
  const {t}=useI18n();
  const {save,issue}=useSave(run);
  const value=project.cadence;
  const set=(settings:Partial<Cadence>)=>save('cadence.set',{settings});
  const changed=picks.filter(p=>Object.keys(p.render.cadence.own).length||p.render.cadence.custom);
  const sources=new Map(project.sources.map(source=>[source.id,source]));
  const [before,after]=picks.reduce(([a,b],{render})=>[a+render.frame_count,b+(render.cadence.frames?.length??render.frame_count)],[0,0]);
  return <div className="cadence-card" data-testid="cadence-card">
    <Label className="toggle cadence-enable"><Checkbox checked={value.enabled} disabled={busy} data-testid="cadence-enabled"
      onCheckedChange={on=>void set({enabled:on===true})}/>
      <span>{t('cadence.enable')}<small>{t(value.enabled?'cadence.cardOn':'cadence.cardOff')}</small></span></Label>
    <div className="cadence-fields">
      <NumberField name="fps" value={value.fps} disabled={busy} save={fps=>set({fps})}/>
      <NumberField name="speed" value={value.speed} disabled={busy} save={speed=>set({speed})}/>
    </div>
    <small>{t('cadence.help')}</small>
    {issue}
    {after<before&&<small data-testid="cadence-total">{t('cadence.total',{before,after})}</small>}
    {changed.length>0&&<div className="cadence-list" data-testid="cadence-list"><strong>{t('cadence.changedCount',{count:changed.length})}</strong>
      {changed.map(({render,group})=>{
        const source=sources.get(render.source);
        return <div key={group}><span>{renderTitle(t,project,render)}</span><CadenceTags render={render}/>
          {source&&<Button size="icon-sm" variant="ghost" aria-label={`${t('guide.show')} · ${renderTitle(t,project,render)}`} title={t('guide.show')}
            onClick={()=>locate(pixelId(branchFor(source,actions)))}><LocateFixedIcon/></Button>}</div>;
      })}</div>}
  </div>;
}

/** One animation's own settings, under its finished version. */
export function ClipCadence({project,state,actions,render,run,busy}:{project:Project;state:State;actions:ActionNode[];render:Render;run:Invoke;
  busy:boolean}) {
  const {t}=useI18n();
  const {save,issue}=useSave(run);
  const [open,setOpen]=useState(false);
  const {own,custom,group,reuse,painted,...used}=render.cadence;
  const global=project.cadence;
  const changed=fields.filter(name=>name in own);
  const set=(settings:{[name in FieldName]?:Cadence[name]|null}|null, groups=[group])=>save('cadence.override',{groups,settings});
  const reset=(name:FieldName)=>changed.includes(name)?<Button size="xs" variant="ghost" disabled={busy} title={t('cadence.resetField')}
    aria-label={`${t('cadence.resetField')} · ${t(`cadence.${name}`)}`} onClick={()=>void set({[name]:null})}><RotateCcwIcon/>{t('cadence.reset')}</Button>:undefined;
  const byGlobal=(name:FieldName)=>t('cadence.global',{value:shown(t,name,global[name])});
  const [motion,direction]=group.split('/');
  const others=direction?[...new Set(project.sources.map(source=>takeGroup(source,actions)))]
    .filter(other=>other!==group&&other.startsWith(motion+'/')):[];
  const earlier=reuse&&project.renders.find(row=>row.id===reuse);
  const sizes=render.variants.map(variant=>variant.size);
  const [chosenSize,setSize]=useState<number>();
  // Repaired pictures exist at one size, and the editor's result replaces all of them, so that size stays.
  const size=[painted?.size,chosenSize,128].find(value=>value&&sizes.includes(value))??sizes[0];
  const [editor,setEditor]=useState(false);
  const [failed,setFailed]=useState<Issue>();
  const edit=async()=>{
    setFailed(undefined);setEditor(true);
    try {
      const reply=await window.studio.cadence({project:project.id,render:render.id,size,label:renderTitle(t,project,render),
        // The result switches the pass on for this clip, so its speed applies even if it is off now.
        rate:used.speed});
      if(!reply.ok)setFailed(reply.issue);
      else if(reply.result.status==='imported')await run('state');
    } finally {setEditor(false);}
  };
  const exportFile=async()=>{
    const [folder]=await window.studio.choose('folder');
    if(folder)await save('cadence.export',{render:render.id,size,folder});
  };
  const importFile=async()=>{
    const [path]=await window.studio.choose('beatcel');
    if(path)await save('cadence.import',{render:render.id,path});
  };
  return <section className="cadence-clip" data-testid="clip-cadence" data-changed={changed.length>0||custom>0||undefined} aria-label={t('cadence.title')}>
    <div className="cadence-line">
      <span className="cadence-title">{t('cadence.title')}</span>
      {changed.length||custom?<CadenceTags render={render}/>
        :<small data-testid="cadence-follows">{t('cadence.follows',{value:global.enabled?
          `${shown(t,'fps',global.fps)} · ${shown(t,'speed',global.speed)}`:t('cadence.off')})}</small>}
      <span className="cadence-buttons">
        <Button size="xs" variant="ghost" aria-expanded={open} onClick={()=>setOpen(!open)}><SlidersHorizontalIcon/>{t('cadence.adjust')}</Button>
        <Button size="xs" variant="ghost" disabled={busy||editor} title={t('cadence.editHelp')} onClick={()=>void edit()}>
          <FilmIcon/>{t(editor?'cadence.editing':'cadence.edit')}</Button></span>
    </div>
    {changed.length>0&&!open&&<ul className="cadence-changes" data-testid="cadence-changes">{changed.map(name=><li key={name}>
      <span>{t(`cadence.${name}`)} <b>{shown(t,name,own[name]!)}</b> <small>{byGlobal(name)}</small></span>{reset(name)}</li>)}</ul>}
    {open&&<div className="cadence-edit">
      <Field label={t('cadence.enabled')} hint={byGlobal('enabled')} action={reset('enabled')}>
        <NativeSelect value={'enabled' in own?String(own.enabled):''} disabled={busy} data-testid="cadence-own-enabled"
          onChange={e=>void set({enabled:e.target.value===''?null:e.target.value==='true'})}>
          <option value="">{t('cadence.followOption',{value:shown(t,'enabled',global.enabled)})}</option>
          <option value="true">{t('cadence.on')}</option><option value="false">{t('cadence.off')}</option>
        </NativeSelect></Field>
      <div className="cadence-fields">
        <NumberField name="fps" value={used.fps} disabled={busy||custom>0} hint={custom?t('cadence.fpsUnused'):byGlobal('fps')}
          action={reset('fps')} save={fps=>set({fps})}/>
        <NumberField name="speed" value={used.speed} disabled={busy} hint={byGlobal('speed')} action={reset('speed')} save={speed=>set({speed})}/>
      </div>
      <div className="inline wrap">
        {changed.length>0&&<Button size="sm" variant="outline" disabled={busy} onClick={()=>void set(null)}><RotateCcwIcon/>{t('cadence.resetAll')}</Button>}
        {others.length>0&&<Button size="sm" variant="ghost" disabled={busy} title={t('cadence.applyHelp')}
          onClick={()=>void set(Object.fromEntries(fields.map(name=>[name,own[name]??null])),others)}>{t('cadence.apply',{count:others.length})}</Button>}
      </div>
      {sizes.length>1&&<Field label={t('cadence.editSize')} hint={painted?t('cadence.editSizeFixed',{size:painted.size}):t('cadence.editSizeHelp')}>
        <NativeSelect value={size} disabled={editor||!!painted} data-testid="cadence-edit-size" onChange={e=>setSize(Number(e.target.value))}>
          {sizes.map(value=><option key={value} value={value}>{t('unit.px',{size:value})}</option>)}</NativeSelect></Field>}
      <details className="matte-files"><summary>{t('cadence.files')}</summary>
        <small className="muted">{state.cadence_tool?.version?t('cadence.filesHelp'):t('cadence.filesHelp')+' '+t('cadence.download')}</small>
        <div className="inline wrap">
          <Button size="sm" variant="outline" disabled={busy} onClick={()=>void exportFile()}><PackageOpenIcon/>{t('cadence.export')}</Button>
          <Button size="sm" variant="outline" disabled={busy} onClick={()=>void importFile()}><FolderOpenIcon/>{t('cadence.import')}</Button>
        </div></details>
    </div>}
    {custom>0&&<div className="cadence-line"><small>{t('cadence.customHelp')}</small>
      <Button size="xs" variant="ghost" disabled={busy} onClick={()=>void save('cadence.frames',{render:render.id,frames:null})}>{t('cadence.clear')}</Button></div>}
    {painted&&<small data-testid="cadence-painted">{t('cadence.painted',{count:painted.frames,size:painted.size})}</small>}
    {painted?.old_colours&&<small className="notice" data-testid="cadence-old-colours">{t('cadence.oldColours')}</small>}
    {earlier&&<div className="cadence-line" data-testid="cadence-reuse"><small>{t('cadence.reuseHelp',{version:earlier.version.number})}</small>
      <Button size="xs" variant="outline" disabled={busy} onClick={()=>void save('cadence.frames',{render:render.id,copy:earlier.id})}>{t('cadence.reuse')}</Button></div>}
    {used.frames&&<small className="cadence-result" data-testid="cadence-result">{t('cadence.result',{before:render.frame_count,after:used.frames.length,
      seconds:used.frames.reduce((sum,row)=>sum+seconds(row[1]),0).toFixed(1)})}</small>}
    {issue}
    {failed&&<div role="alert"><IssueText issue={failed}/></div>}
  </section>;
}
