import {useId, useState, type FormEvent, type ReactNode} from 'react';
import {ArrowRightIcon, BoxesIcon, DownloadIcon, PlayIcon, PlusIcon, RefreshCwIcon} from 'lucide-react';
import {Button} from '@/components/ui/button';
import {Checkbox} from '@/components/ui/checkbox';
import {Label} from '@/components/ui/label';
import {Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle} from '@/components/ui/dialog';
import {Input} from '@/components/ui/input';
import {Field} from './field';
import {NativeSelect} from '@/components/ui/native-select';
import {translate, useI18n, type Issue} from './i18n';
import {formatBytes, ProgressLine} from './setup-guide';
import {presetAsset, type LibraryVersion, type Project, type State} from './types';

type Mode = 'template'|'example';
type Share = {id:string; revision:number; name:string; summary:string; author:string; license:string; example:boolean;
  include_video:boolean};

const preview=(id:string,revision:number)=>'studio-asset://library/preview?'+new URLSearchParams({id,revision:String(revision)});

function BuiltinCover({id,animated}:{id:string;animated:boolean}) {
  const [failed,setFailed]=useState(false);
  const animation=presetAsset(id,'preview');
  return <picture className="preset-art">
    {animated&&!failed&&<source media="(prefers-reduced-motion: no-preference)" srcSet={animation}/>}
    <img src={presetAsset(id,'S')} alt="" onError={event=>{
      if(event.currentTarget.currentSrc===animation)setFailed(true);
    }}/>
  </picture>;
}

/** First card of the library: a new project for the user's own character, without a sample. */
function NewProjectCard({blank,busy,onNew}:{blank:boolean;busy:boolean;onNew:()=>void}) {
  const {t}=useI18n();
  const body=useId();  // the gallery can show twice (home page and the New project dialog)
  return <article className="preset-card library-card new-project-card">
    <button className="library-template" type="button" disabled={busy} onClick={onNew}
      aria-label={t('library.newOwn')} aria-describedby={body}>
      <div className="preset-art new-project-art"><PlusIcon aria-hidden/></div>
      <span className="preset-footer"><span><strong>{t('library.newOwn')}</strong>
        <small id={body}>{t(blank?'library.newBlankBody':'library.newOwnBody')}</small></span>
        <ArrowRightIcon/></span>
    </button>
  </article>;
}

export function LibraryGallery({state,busy,refresh,onOpen,onNew,blank,templateMode,issue}:{state?:State;busy:boolean;refresh:()=>void;
  onOpen:(version:LibraryVersion,mode:Mode)=>void;onNew:()=>void;blank:boolean;templateMode:ReactNode;issue?:Issue}) {
  const {t,locale}=useI18n();
  const [chosen,setChosen]=useState<Record<string,number>>({});
  const library=state?.library;
  return <section className="welcome-presets project-library" aria-label={t('library.title')}>
    <div className="library-heading">
      <div><h2>{t('library.title')}</h2><p className="muted">{t('library.intro')}</p></div>
      <Button variant="outline" size="sm" onClick={refresh} disabled={library?.status==='refreshing'}>
        <RefreshCwIcon/>{t(library?.status==='refreshing'?'library.refreshing':'library.refresh')}
      </Button>
    </div>
    {library?.status==='offline'&&<p role="status" className="muted">{t('library.offlineStatus')}</p>}
    {issue&&<p role="alert" className="notice">{translate(t,issue)}</p>}
    {library?.progress&&<ProgressLine progress={library.progress} onCancel={()=>void window.studio.call('library.cancel')}/>}
    {templateMode}
    <div className="preset-gallery">
      <NewProjectCard blank={blank} busy={busy} onNew={onNew}/>
      {(library?.items??[]).map(({id,versions})=>{
        const row=versions.find(v=>v.revision===chosen[id])??
          versions.find(v=>v.compatible&&v.example_cached)??versions.find(v=>v.compatible&&v.template_cached)??
          versions.find(v=>v.compatible)??versions[0];
        const builtin=row.location==='builtin', title=row.name[locale];
        const templateHint=builtin?t('welcome.presetSummary'):t('library.useTemplate');
        const canUse=row.compatible&&(builtin||row.listed||row.template_cached);
        const canExample=row.compatible&&row.example&&(builtin||row.listed||row.example_cached);
        // Say why a card cannot be used: an older Studio, a project not downloaded while offline, or a library task running.
        const why=(ok:boolean)=>ok?(busy?t('library.busy'):undefined):
          !row.compatible?t('library.needsVersion',{version:row.min_studio??''}):t('library.needsOnline');
        const label=(version:LibraryVersion)=>version.location==='builtin'?t('library.builtin'):
          t(version.template_cached?'library.cachedRev':'library.onlineRev',{revision:version.revision});
        return <article className="preset-card library-card" key={id} data-library-id={id}>
          <button className="library-template" type="button" disabled={busy||!canUse} title={why(!!canUse)} onClick={()=>onOpen(row,'template')}>
            {builtin?<BuiltinCover id={id} animated={row.preview}/>:
              row.preview?<div className="preset-art"><img loading="lazy" src={preview(id,row.revision)} alt=""/></div>:
              <div className="preset-art library-no-art"><BoxesIcon aria-hidden/></div>}
            <span className="preset-footer"><span><strong>{title}</strong><small>{templateHint}</small>
              {state?.h3?.phase!=='ready'&&<small className="needs-h3">{t('start.needsH3')}</small>}</span>
              {!row.template_cached?<DownloadIcon/>:<ArrowRightIcon/>}</span>
          </button>
          <div className="library-card-actions">
            {row.summary&&<small className="muted">{row.summary[locale]}</small>}
            {versions.length>1?<NativeSelect aria-label={t('library.versionFor',{name:title})}
              value={row.revision} onChange={event=>setChosen({...chosen,[id]:Number(event.target.value)})}>
              {versions.map(v=><option value={v.revision} key={v.revision}>{label(v)}</option>)}
            </NativeSelect>:<small className="muted">{label(row)}</small>}
            {!row.compatible&&<small className="notice">{t('library.needsVersion',{version:row.min_studio??''})}</small>}
            {row.compatible&&!canUse&&<small className="notice">{t('library.needsOnline')}</small>}
            {!builtin&&row.author&&<small className="muted">{row.author} · {row.license}</small>}
            <div className="inline wrap">
              {builtin&&<Button variant="outline" size="sm" disabled={busy} title={why(true)} onClick={()=>onOpen(row,'template')}>
                {t('library.useTemplate')}
              </Button>}
              {row.example&&<Button variant="outline" size="sm" disabled={busy||!canExample} title={why(!!canExample)}
                aria-label={t('welcome.openSample',{name:title})} onClick={()=>onOpen(row,'example')}>
                {row.example_cached?<PlayIcon/>:<DownloadIcon/>}
                {t(builtin?'welcome.sample':row.example_cached?'library.openExample':'library.downloadExample')}
              </Button>}
            </div>
            {!builtin&&<small className="muted">{t('library.sizes',{
              template:row.template_cached?t('library.cached'):formatBytes(row.template_bytes??0),
              example:!row.example?'—':row.example_cached?t('library.cached'):formatBytes((row.template_cached?0:row.template_bytes??0)+(row.example_bytes??0))
            })}</small>}
          </div>
        </article>;
      })}
    </div>
  </section>;
}

export function ShareDialog({project,state,pending,close,save,issue}:{project:Project;state?:State;pending:boolean;close:()=>void;
  save:(share:Share)=>Promise<boolean>;issue?:Issue}) {
  const {t}=useI18n();
  const [share,setShare]=useState<Share>(()=>({name:project.name,summary:'',author:'',license:'',
    id:project.library_origin?.id??('project-'+project.id.slice(2,14)),revision:(project.library_origin?.revision??0)+1,
    example:project.renders.length>0,include_video:false}));
  const fields=['name','id','author','license','summary'] as const;
  const submit=async(event:FormEvent)=>{
    event.preventDefault();
    if(!pending&&await save(share))close();
  };
  const progress=state?.library?.progress;
  return <Dialog open onOpenChange={open=>{if(!open&&!pending)close();}}>
    <DialogContent className="library-share" showCloseButton={!pending}>
      <DialogHeader><DialogTitle>{t('library.share')}</DialogTitle><DialogDescription>{t('library.shareDescription')}</DialogDescription></DialogHeader>
      <form onSubmit={event=>void submit(event)} className="import-fields">
        {fields.map(key=><Field key={key} label={t(`library.field.${key}`)} need={key==='summary'?'optional':'required'}
          hint={key==='id'?t('library.idHint'):undefined}><Input value={share[key]} disabled={pending}
          required={key!=='summary'} maxLength={key==='summary'?360:key==='id'?64:120}
          pattern={key==='id'?'[a-z0-9][a-z0-9\\-]{0,63}':undefined}
          onChange={event=>setShare({...share,[key]:event.target.value})}/></Field>)}
        <Field label={t('library.field.revision')} need="required" hint={t('library.revisionHint')}><Input type="number" min={1}
          max={1000000} required disabled={pending}
          value={share.revision||''} onChange={event=>setShare({...share,revision:Number(event.target.value)})}/></Field>
        <Field label={t('library.field.contents')} need="required"
          hint={project.renders.length?undefined:t('library.noResults')}><NativeSelect disabled={pending}
          value={share.example?'example':'template'}
          onChange={event=>setShare({...share,example:event.target.value==='example'})}>
          <option value="template">{t('library.templateOnly')}</option>
          <option value="example" disabled={!project.renders.length}>{t('library.withExample')}</option>
        </NativeSelect></Field>
        {project.reference_motions.some(row=>row.clip)&&<div>
          {/* Source videos are often someone else's footage, so a share leaves them out unless asked. */}
          <Label className="toggle"><Checkbox checked={share.include_video} disabled={pending}
            onCheckedChange={value=>setShare({...share,include_video:value===true})}/>{t('library.includeVideo')}</Label>
          <small className="field-hint">{t('library.includeVideoHint')}</small>
        </div>}
        {progress&&<ProgressLine progress={progress} onCancel={()=>void window.studio.call('library.cancel')}/>}
        {issue&&<p role="alert" className="notice">{translate(t,issue)}</p>}
        {pending&&!progress&&<p role="status">{translate(t,{key:'library.packing'})}</p>}
        <Button type="submit" disabled={pending}>{t('library.exportShare')}</Button>
      </form>
    </DialogContent>
  </Dialog>;
}
