import {ArchiveRestoreIcon, Trash2Icon} from 'lucide-react';
import {Button} from '@/components/ui/button';
import {Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger} from '@/components/ui/dialog';
import {cropNumber, takeNumber, versionDate} from './history';
import {imageTitle, useI18n, type MessageKey, type Values} from './i18n';
import {asset, type Image, type Invoke, type Project, type Removed} from './types';

/** Removing only hides: the files stay, so the project's runs, shares and caches keep their references. */
export function useRemove(run:Invoke) {
  const {t}=useI18n();
  return async(kind:Removed['kind'], ids:string[], confirm:MessageKey, values:Values)=>{
    if(!ids.length||!window.confirm(t(confirm,values)))return;
    await run('project.hide',{kind,ids});
  };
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
      </li>)}</ul>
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
