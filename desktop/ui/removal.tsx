import {useEffect, useState} from 'react';
import {ArchiveRestoreIcon, Trash2Icon} from 'lucide-react';
import {Button} from '@/components/ui/button';
import {Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger} from '@/components/ui/dialog';
import {cropNumber, takeNumber, versionDate} from './history';
import {imageTitle, useI18n, type Issue, type MessageKey, type Values} from './i18n';
import {IssueText} from './issue';
import {formatBytes} from './setup-guide';
import {asset, type Image, type Invoke, type Project, type Removed} from './types';

export type Takes={tasks?:string[];sources?:string[];renders?:string[];failed?:true};
type Request={takes:Takes;hide?:{kind:Removed['kind'];ids:string[];text:string};done?:()=>void};
type Report={tasks:number;sources:number;renders:number;bytes:number};
// One dialog serves every card; `RemovalDialog` registers itself here while a project is open.
let ask:(request:Request)=>void=()=>{};

/** Ask, then delete records and files for good. `done` runs once they are gone. */
export const askDelete=(takes:Takes,done?:()=>void)=>ask({takes,done});

/** Removing only hides: the files stay, so the project's runs, shares and caches keep their references.
 * For clips and finished versions the same dialog also offers to delete them for good. */
export function useRemove(run:Invoke) {
  const {t}=useI18n();
  return async(kind:Removed['kind'], ids:string[], confirm:MessageKey, values:Values)=>{
    if(!ids.length)return;
    const text=t(confirm,values);
    if(kind!=='image')ask({takes:{[`${kind}s`]:ids},hide:{kind,ids,text}});
    else if(window.confirm(text))await run('project.hide',{kind,ids});
  };
}

export function RemovalDialog({project,run,busy}:{project:Project;run:Invoke;busy:boolean}) {
  const {t}=useI18n();
  const [request,setRequest]=useState<Request>();
  const [report,setReport]=useState<Report>();
  const [issue,setIssue]=useState<Issue>();
  useEffect(()=>{ask=setRequest;return()=>{ask=()=>{};};},[]);
  useEffect(()=>{
    setReport(undefined);setIssue(undefined);
    if(!request||request.hide)return;
    let current=true;
    void window.studio.call<Report>('take.delete',{project:project.id,...request.takes,preview:true}).then(reply=>{
      if(!current)return;
      if(reply.ok)setReport(reply.result);else setIssue(reply.issue);
    }).catch(error=>{if(current)setIssue({key:'error.operation',detail:String(error)});});
    return()=>{current=false;};
  },[request,project.id]);
  if(!request)return null;
  const {hide,takes,done}=request;
  const close=()=>setRequest(undefined);
  const remove=async()=>{close();await run('project.hide',{kind:hide!.kind,ids:hide!.ids});};
  const erase=async()=>{close();if(await run('take.delete',takes)!==undefined)done?.();};
  return <Dialog open onOpenChange={open=>{if(!open)close();}}>
    <DialogContent className="removal-dialog" data-testid="removal-dialog">
      <DialogHeader><DialogTitle>{t(hide?'remove.title':'delete.title')}</DialogTitle>
        <DialogDescription className="removal-text">{hide?hide.text:t('delete.help')}</DialogDescription></DialogHeader>
      {!hide&&<div aria-live="polite">
        {issue?<IssueText issue={issue}/>:!report?<p className="muted">{t('delete.counting')}</p>:<ul className="removal-summary">
          {(['sources','renders','tasks'] as const).map(kind=>report[kind]>0&&<li key={kind}>{t(`delete.${kind}`,{count:report[kind]})}</li>)}
          <li>{t('delete.size',{size:formatBytes(report.bytes)})}</li></ul>}
      </div>}
      <DialogFooter>
        <Button variant="ghost" onClick={close}>{t('delete.cancel')}</Button>
        {hide?<>
          <Button variant="outline" onClick={()=>setRequest({takes,done})}>{t('delete.choose')}</Button>
          <Button disabled={busy} onClick={()=>void remove()}>{t('remove.action')}</Button>
        </>:<Button variant="destructive" disabled={busy||!report} onClick={()=>void erase()}><Trash2Icon/>{t('delete.action')}</Button>}
      </DialogFooter>
    </DialogContent>
  </Dialog>;
}

export function RemoveButton({label,onClick,disabled,title}:{label:string;onClick:()=>void;disabled?:boolean;title?:string}) {
  return <Button size="icon-sm" variant="ghost" className="remove-button" aria-label={label} title={title??label}
    disabled={disabled} onClick={onClick}><Trash2Icon/></Button>;
}

/** Hidden clips, versions and images, each restorable. Absent when nothing is removed. */
export function RemovedButton({project,run,busy}:{project:Project;run:Invoke;busy:boolean}) {
  const {t,locale}=useI18n();
  if(!project.removed.length)return null;
  const title=(row:Removed)=>{
    const name=[row.label,row.direction].filter(Boolean).join(' · ');
    if(row.kind==='image')return name;
    return `${name} · ${(row.kind==='source'?takeNumber:cropNumber)(t,row.version??undefined)}`;
  };
  const takes=project.removed.filter(row=>row.kind!=='image');
  const ids=(kind:Removed['kind'])=>takes.filter(row=>row.kind===kind).map(row=>row.id);
  return <Dialog>
    <DialogTrigger asChild><Button variant="outline" size="sm" data-testid="removed-open">
      <ArchiveRestoreIcon/>{t('removed.button',{count:project.removed.length})}</Button></DialogTrigger>
    <DialogContent className="removed-dialog">
      <DialogHeader><DialogTitle>{t('removed.title')}</DialogTitle><DialogDescription>{t('removed.help')}</DialogDescription></DialogHeader>
      <ul className="removed-list">{project.removed.map(row=><li key={row.kind+row.id} data-removed={row.id}>
        <span className="removed-thumb checker">{row.path&&<img src={asset(project.id,row.path)} alt="" loading="lazy"/>}</span>
        <span className="removed-meta"><strong title={title(row)}>{title(row)}</strong>
          <small>{t(`removed.kind.${row.kind}`)}{row.version&&<> · {versionDate(locale,row.version)}</>}
            {row.renders>0&&<> · {t('removed.withRenders',{count:row.renders})}</>}</small></span>
        <Button size="sm" variant="outline" disabled={busy} aria-label={`${t('removed.restore')} · ${title(row)}`}
          onClick={()=>void run('project.hide',{kind:row.kind,ids:[row.id],hidden:false})}>{t('removed.restore')}</Button>
        {row.kind!=='image'&&<RemoveButton label={`${t('delete.choose')} · ${title(row)}`} disabled={busy}
          onClick={()=>askDelete({[`${row.kind}s`]:[row.id]})}/>}
      </li>)}</ul>
      {takes.length>0&&<DialogFooter><Button variant="outline" disabled={busy}
        onClick={()=>askDelete({sources:ids('source'),renders:ids('render')})}><Trash2Icon/>{t('removed.empty',{count:takes.length})}</Button></DialogFooter>}
    </DialogContent>
  </Dialog>;
}

/** Imported images offered as references; unused ones can be removed so the lists stay short. `drafts` are images
 * unsaved motion edits point at, which the worker does not know yet. */
export function ImportedImages({project,run,busy,drafts=[]}:{project:Project;run:Invoke;busy:boolean;drafts?:string[]}) {
  const {t}=useI18n();
  const remove=useRemove(run);
  const used=new Set([...project.images_in_use,...drafts]);
  const images=project.images.filter(i=>i.provenance.provider!=='approved-master');
  if(!images.length)return null;
  const removeImage=(image:Image)=>void remove('image',[image.id],'remove.imageConfirm',{name:imageTitle(t,image)});
  return <details className="imported-images">
    <summary>{t('reference.imported',{count:images.length})}</summary>
    <small className="muted">{t('reference.importedHelp')}</small>
    <ul>{images.map(image=>{
      const inUse=used.has(image.id);
      const name=imageTitle(t,image);
      return <li key={image.id} data-image={image.id}>
        <img src={asset(project.id,image.path)} alt="" loading="lazy"/>
        <span className="imported-name"><span title={name}>{name}</span>{inUse&&<small>{t('remove.imageInUse')}</small>}</span>
        {!inUse&&<RemoveButton label={`${t('remove.image')} · ${name}`} disabled={busy} onClick={()=>removeImage(image)}/>}
      </li>;
    })}</ul>
  </details>;
}
