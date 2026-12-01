import {useMemo, useState} from 'react';
import {FileSlidersIcon, FilmIcon, ImageIcon} from 'lucide-react';
import {Badge} from '@/components/ui/badge';
import {Button} from '@/components/ui/button';
import {Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle} from '@/components/ui/dialog';
import {NativeSelect} from '@/components/ui/native-select';
import {clipTitle, jobTitle, useI18n, type Translator} from './i18n';
import {Preview} from './preview';
import {asset, directions, type EditableRecipe, type Invoke, type Job, type JobDetails, type Project, type Render, type Source,
  type Version} from './types';

export const takeNumber=(t:Translator,v?:Version)=>t('history.takeNumber',{number:v?.number??'–'});
export const cropNumber=(t:Translator,v?:Version)=>t('history.pixelNumber',{number:v?.number??'–'});
export function versionDate(locale:string,v?:Version) {
  return v?new Intl.DateTimeFormat(locale,{month:'short',day:'numeric',hour:'2-digit',minute:'2-digit',second:'2-digit'}).format(new Date(v.created*1000)):'';
}
export function sourceTitle(t:Translator,s:Source) {
  return `${clipTitle(t,s.label,s)} · ${takeNumber(t,s.version)}`;
}
export function renderTitle(t:Translator,project:Project,r:Render) {
  const source=project.sources.find(s=>s.id===r.source);
  return `${source?sourceTitle(t,source):r.label} · ${cropNumber(t,r.version)}`;
}

type Take={id:string;source?:Source;job?:Job;renders:Render[];group:string;direction:string;version?:Version};
export function History({project,picked,onPick,run,onRecipe,onProcess,onExport,nativeReady}:{
  project:Project;picked:string;onPick:(id:string)=>void;run:Invoke;onRecipe:(recipe:EditableRecipe)=>void;
  onProcess:(source:string)=>void;onExport:(render:string)=>void;nativeReady:boolean;
}) {
  const {t,locale}=useI18n();
  const [action,setAction]=useState('');
  const [direction,setDirection]=useState('');
  const [details,setDetails]=useState<JobDetails>();
  const takes=useMemo(()=>{
    const entries=new Map<string,Take>();
    for(const job of project.jobs.filter(j=>j.kind==='h3')){
      entries.set(job.id,{id:job.id,job,renders:[],group:job.action_id||job.action||job.label,
        direction:job.direction||'',version:job.version});
    }
    for(const source of project.sources){
      const existing=entries.get(source.id);
      if(existing)existing.source=source;
      else entries.set(source.id,{id:source.id,source,renders:[],
        group:source.provenance.action_id||source.provenance.action||source.label,direction:source.direction,version:source.version});
    }
    for(const render of project.renders)entries.get(render.source)?.renders.push(render);
    for(const entry of entries.values())entry.renders.sort((a,b)=>(b.version?.number??0)-(a.version?.number??0));
    return [...entries.values()].sort((a,b)=>(b.version?.created??0)-(a.version?.created??0)||b.id.localeCompare(a.id));
  },[project.jobs,project.sources,project.renders]);
  const names=new Map<string,string>();
  const latest=new Set<string>();
  const seen=new Set<string>();
  for(const take of takes){
    if(!names.has(take.group)){
      const kind=take.job?.action??take.source?.provenance.action;
      names.set(take.group,take.job?.name??take.source?.provenance.name??(kind?t(`motion.${kind}`):take.source?.label??take.job?.label??take.group));
    }
    const key=take.group+'/'+take.direction;
    if(!seen.has(key)){latest.add(take.id);seen.add(key);}
  }
  const shown=takes.filter(take=>(!action||take.group===action)&&(!direction||take.direction===direction));
  const chosen=shown.find(take=>picked===`source:${take.id}`||take.renders.some(r=>picked===r.id))??shown[0];
  const selected=chosen?.renders.some(r=>r.id===picked)||picked===`source:${chosen?.id}`?picked:
    (chosen?.renders[0]?.id||(chosen?`source:${chosen.id}`:''));
  const render=chosen?.renders.find(r=>r.id===selected);
  const title=chosen?.job?jobTitle(t,chosen.job):chosen?.source?clipTitle(t,chosen.source.label,chosen.source):'';
  const selectRecipe=async()=>{
    const args=chosen?.job?{job:chosen.job.id}:chosen?.source?.provenance.sample_recipe?{source:chosen.source.id}:null;
    if(!args)return;
    const reply=await run('h3.recipe',args) as EditableRecipe|undefined;
    if(reply)onRecipe(reply);
  };
  return <section className="history-workspace" aria-label={t('history.title')}>
    <div className="history-list">
      <header><div className="eyebrow">03 <span> / </span> {t('history.title')}</div><strong>{t('history.versions')}</strong></header>
      <div className="history-filters">
        <NativeSelect size="sm" aria-label={t('history.filterMotion')} value={action} onChange={e=>setAction(e.target.value)}>
          <option value="">{t('history.allMotions')}</option>{[...names].map(([id,name])=><option key={id} value={id}>{name}</option>)}
        </NativeSelect>
        <NativeSelect size="sm" aria-label={t('history.filterDirection')} value={direction} onChange={e=>setDirection(e.target.value)}>
          <option value="">{t('history.allDirections')}</option>{directions.map(d=><option key={d}>{d}</option>)}
        </NativeSelect>
      </div>
      <div className="take-list">
        {!shown.length&&<p className="muted">{t('history.empty')}</p>}
        {shown.map(take=>{
          const name=take.job?jobTitle(t,take.job):take.source?clipTitle(t,take.source.label,take.source):take.id;
          const raw=`source:${take.id}`;
          return <article className="take" key={take.id} data-selected={chosen?.id===take.id}>
            <button type="button" className="take-header" onClick={()=>onPick(take.renders[0]?.id??raw)}>
              <span className="take-thumb checker">{take.source?.frames[0]?<img src={asset(project.id,take.source.frames[0].path)} loading="lazy" alt=""/>:<FilmIcon/>}</span>
              <span className="take-summary"><strong>{name}</strong><small>{takeNumber(t,take.version)} · {versionDate(locale,take.version)}</small></span>
            </button>
            <div className="take-tags">
              {latest.has(take.id)&&<Badge variant="secondary">{t('history.latest')}</Badge>}
              {take.job?.state&&<Badge className={'job-'+take.job.state} variant="outline">{t(`job.${take.job.state}`)}</Badge>}
            </div>
            {chosen?.id===take.id&&<div className="take-children">
              {take.source&&<Button variant="ghost" size="sm" aria-pressed={selected===raw} onClick={()=>onPick(raw)}><FilmIcon/>{t('history.raw')}</Button>}
              {take.renders.map(r=><Button variant="ghost" key={r.id} size="sm" aria-pressed={selected===r.id}
                title={versionDate(locale,r.version)} onClick={()=>onPick(r.id)}><ImageIcon/>{cropNumber(t,r.version)}</Button>)}
            </div>}
          </article>;
        })}
      </div>
    </div>
    <div className="history-preview">
      {chosen&&<div className="result-toolbar">
        <div><strong>{title} · {takeNumber(t,chosen.version)}</strong>{render&&<small> / {cropNumber(t,render.version)}</small>}</div>
        <div className="inline">
          {(chosen.job||chosen.source?.provenance.sample_recipe)&&<Button size="sm" variant="ghost" onClick={()=>void selectRecipe()}>{t('history.useRecipe')}</Button>}
          {chosen.job&&<Button size="icon-sm" variant="ghost" aria-label={t('history.details')} onClick={async()=>{
            const info=await run('h3.details',{job:chosen.job?.id}) as JobDetails|undefined;
            if(info)setDetails(info);
          }}><FileSlidersIcon/></Button>}
          {chosen.source&&<Button size="sm" variant="outline" onClick={()=>onProcess(chosen.source!.id)}>{t('history.process')}</Button>}
          {render&&<Button size="sm" variant="outline" onClick={()=>onExport(render.id)}>{t('history.export')}</Button>}
        </div>
      </div>}
      {chosen&&!chosen.source?<p className="empty-preview">{chosen.job?.detail||t('history.noFrames')}</p>:
        <Preview project={project} picked={selected}/>}
    </div>
    <Dialog open={!!details} onOpenChange={open=>{if(!open)setDetails(undefined);}}>
      {details&&<DialogContent className="details-dialog">
        <DialogHeader><DialogTitle>{t('history.details')}</DialogTitle><DialogDescription>{t('history.frozenHelp')}</DialogDescription></DialogHeader>
        <div className="frozen-summary">
          {[{name:t('h3.view'),ref:details.spec.generation_reference},{name:t('history.framedInput'),ref:details.direction_input},
            {name:t('h3.identity'),ref:details.spec.identity_reference}].map(({name,ref})=>
            ref&&<figure key={name}><img src={asset(project.id,ref.path)} alt=""/><figcaption>{name} · {ref.sha256.slice(0,12)}</figcaption></figure>)}
        </div>
        <div className="frozen-values">
          {[[t('h3.seed'),details.spec.seed],[t('h3.steps'),details.spec.settings.steps],[t('h3.background'),details.spec.background||t('h3.colorAuto')]].map(([key,value])=>
            <span key={key}><strong>{key}</strong> <code>{value}</code></span>)}
        </div>
        {details.spec.reference_layout&&<small>{t('history.framedSize',{
          height:details.spec.reference_layout.figure_height,ground:details.spec.reference_layout.ground})}</small>}
        <pre>{details.prompt||t('history.noFrozenPrompt')}</pre>
        {details.detail&&<p className="notice">{details.detail}</p>}
        <details><summary>{t('h3.advancedParameters')}</summary><pre>{JSON.stringify(details.spec.settings,null,2)}</pre></details>
        {chosen?.job?.state==='done'&&nativeReady&&<Button size="sm" variant="outline" onClick={()=>void run('native.open',{job:chosen.job?.id})}>{t('native.open')}</Button>}
      </DialogContent>}
    </Dialog>
  </section>;
}
