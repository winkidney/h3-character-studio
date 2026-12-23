import {FileSlidersIcon} from 'lucide-react';
import {Button} from '@/components/ui/button';
import {Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle} from '@/components/ui/dialog';
import {Blocked, blockTitle, type Block} from './blocked';
import {clipTitle, useI18n, type Translator} from './i18n';
import {asset, type Invoke, type Job, type JobDetails, type Project, type Render, type Source, type Version} from './types';

export const takeNumber=(t:Translator,v?:Version)=>t('history.takeNumber',{number:v?.number??'–'});
export const cropNumber=(t:Translator,v?:Version)=>t('history.pixelNumber',{number:v?.number??'–'});
export function versionDate(locale:string,v?:Version) {
  return v?new Intl.DateTimeFormat(locale,{month:'short',day:'numeric',hour:'2-digit',minute:'2-digit',second:'2-digit'}).format(new Date(v.created*1000)):'';
}
export function sourceTitle(t:Translator,s:Source) {
  const matted=s.provenance.provider==='external-matte'?` · ${t('matte.tag')}`:'';
  return `${clipTitle(t,s.label,s)}${matted} · ${takeNumber(t,s.version)}`;
}
export function renderTitle(t:Translator,project:Project,r:Render) {
  const source=project.sources.find(s=>s.id===r.source);
  return `${source?sourceTitle(t,source):r.label} · ${cropNumber(t,r.version)}`;
}

export function FrozenDetails({project,value,onClose,nativeBlock,run}:{
  project:Project;value?:{info:JobDetails;job:Job};onClose:()=>void;nativeBlock?:Block;run:Invoke;
}) {
  const {t}=useI18n();
  const details=value?.info;
  return <Dialog open={!!value} onOpenChange={open=>{if(!open)onClose();}}>
    {details&&<DialogContent className="details-dialog">
      <DialogHeader><DialogTitle><FileSlidersIcon size={16}/>{t('history.details')}</DialogTitle>
        <DialogDescription>{t('history.frozenHelp')}</DialogDescription></DialogHeader>
      <div className="frozen-summary">
        {[{name:t('h3.view'),ref:details.spec.generation_reference},{name:t('history.framedInput'),ref:details.direction_input},
          {name:t('h3.identity'),ref:details.spec.identity_reference}].map(({name,ref})=>
          ref&&<figure key={name}><img src={asset(project.id,ref.path)} alt=""/><figcaption>{name} · {ref.sha256.slice(0,12)}</figcaption></figure>)}
      </div>
      <div className="frozen-values">
        {[[t('h3.seed'),details.spec.seed],[t('h3.steps'),details.spec.settings.steps],[t('h3.background'),details.spec.background||t('h3.colorAuto')]].map(([key,v])=>
          <span key={key}><strong>{key}</strong> <code>{v}</code></span>)}
      </div>
      {details.spec.reference_layout&&<small>{t('history.framedSize',{
        height:details.spec.reference_layout.figure_height,ground:details.spec.reference_layout.ground})}</small>}
      <pre>{details.prompt||t('history.noFrozenPrompt')}</pre>
      {details.detail&&<p className="notice">{details.detail}</p>}
      <details><summary>{t('h3.advancedParameters')}</summary><pre>{JSON.stringify(details.spec.settings,null,2)}</pre></details>
      {value.job.state==='done'&&<>
        <Button size="sm" variant="outline" disabled={!!nativeBlock} title={blockTitle(t,nativeBlock)}
          onClick={()=>void run('native.open',{job:value.job.id})}>{t('native.open')}</Button>
        <Blocked block={nativeBlock} testId="native-blocked"/>
      </>}
    </DialogContent>}
  </Dialog>;
}
