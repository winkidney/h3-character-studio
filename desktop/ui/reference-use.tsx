import {useEffect, useState} from 'react';
import {ImageOffIcon, RefreshCwIcon} from 'lucide-react';
import {Button} from '@/components/ui/button';
import {Checkbox} from '@/components/ui/checkbox';
import {Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle} from '@/components/ui/dialog';
import {Label} from '@/components/ui/label';
import {followProject, ownReferences} from './action-model';
import {jobTitle, useI18n} from './i18n';
import {asset, isDirectionalMotion, type ActionNode, type Direction, type Image, type Invoke, type Project, type State,
  type Workspace} from './types';

/** The project's own picture of a direction as it was imported; the master is only its normalized copy. */
export const directionImage=(project:Project,direction:Direction)=>{
  const master=project.images.find(image=>image.id===project.masters[direction]);
  return project.images.find(image=>image.id===master?.provenance.source)??master;
};

/** What a new take of this motion sends to H3, and whether the motion brings its own pictures. */
export function sentImages(node:ActionNode,project:Project,direction:Direction) {
  const find=(id?:string|null)=>id?project.images.find(image=>image.id===id):undefined;
  const pin=isDirectionalMotion(node.common.action)?node.overrides[direction]?.view_id:node.view_id;
  return {view:find(pin)??directionImage(project,direction),
    design:node.use_identity?find(node.common.identity_id||project.identity):undefined,own:ownReferences(node).length>0};
}

export function SentReferences({node,project,direction,onChange}:{node:ActionNode;project:Project;direction:Direction;
  onChange:(edit:(node:ActionNode)=>ActionNode)=>void}) {
  const {t}=useI18n();
  const {view,design,own}=sentImages(node,project,direction);
  if(!view&&!design)return null;
  const thumb=(image:Image|undefined,label:string)=>image&&<img className="checker" src={asset(project.id,image.path)} alt={label} title={label}/>;
  return <div className="sent-references" data-own={own||undefined} data-testid="sent-references">
    {thumb(view,`${t('h3.view')} · ${direction}`)}{thumb(design,t('h3.identity'))}
    <small>{t(own?'reference.motionOwn':'reference.motionProject')}</small>
    {own&&<Button size="sm" variant="outline" onClick={()=>onChange(current=>followProject(current))}>{t('reference.follow')}</Button>}
  </div>;
}

type Left={before:string[];project:Project};
// The reference viewer reports a change here; the dialog asks only when something still uses the old picture.
let report:(left:Left)=>void=()=>{};

/** Run a change of one reference cell, then look for what still points at the picture it had. */
export async function changeReference(before:(string|undefined|null)[],change:()=>Promise<unknown>) {
  const result=await change();
  const project=result&&typeof result==='object'&&'project' in result?(result as State).project:undefined;
  if(project)report({before:before.filter((id):id is string=>!!id),project});
  return result;
}

const waitingOld=(project:Project)=>project.jobs.filter(job=>job.state==='queued'&&job.outdated);

export type Restart=(ids:string[],workspace?:Workspace)=>Promise<unknown>;

export function LeftoverDialog({workspace,update,restart,busy}:{workspace:Workspace;
  update:(edit:(previous:Workspace)=>Workspace)=>void;restart:Restart;busy:boolean}) {
  const {t}=useI18n();
  const [left,setLeft]=useState<Left>();
  const [motions,setMotions]=useState(true);
  const [tasks,setTasks]=useState(true);
  useEffect(()=>{report=value=>{setMotions(true);setTasks(true);setLeft(value);};return()=>{report=()=>{};};},[]);
  if(!left)return null;
  const pinned=workspace.action_nodes.filter(node=>ownReferences(node).some(id=>left.before.includes(id)));
  const old=waitingOld(left.project);
  if(!pinned.length&&!old.length)return null;
  const close=()=>setLeft(undefined);
  const apply=async()=>{
    close();
    const ids=new Set(pinned.map(node=>node.id));
    const follow=(draft:Workspace):Workspace=>motions?{...draft,
      action_nodes:draft.action_nodes.map(node=>ids.has(node.id)?followProject(node,left.before):node)}:draft;
    if(tasks&&old.length)await restart(old.map(job=>job.id),follow(workspace));
    else if(motions&&pinned.length)update(follow);
  };
  return <Dialog open onOpenChange={open=>{if(!open)close();}}>
    <DialogContent className="leftover-dialog" data-testid="leftover-dialog">
      <DialogHeader><DialogTitle>{t('reference.leftTitle')}</DialogTitle><DialogDescription>{t('reference.leftHelp')}</DialogDescription></DialogHeader>
      <div className="leftover-list">
        {pinned.length>0&&<Label className="toggle"><Checkbox checked={motions} onCheckedChange={value=>setMotions(value===true)}/>
          <span>{t('reference.leftMotions',{count:pinned.length})}<small>{pinned.map(node=>node.name).join(' · ')}</small></span></Label>}
        {old.length>0&&<Label className="toggle"><Checkbox checked={tasks} onCheckedChange={value=>setTasks(value===true)}/>
          <span>{t('reference.leftTasks',{count:old.length})}<small>{old.map(job=>jobTitle(t,job)).join(' · ')}</small></span></Label>}
      </div>
      <DialogFooter><Button variant="ghost" onClick={close}>{t('reference.leftKeep')}</Button>
        <Button disabled={busy||!(motions&&pinned.length)&&!(tasks&&old.length)} onClick={()=>void apply()}><RefreshCwIcon/>{t('reference.leftApply')}</Button></DialogFooter>
    </DialogContent>
  </Dialog>;
}

/** A template brings a whole character; replacing one picture leaves the rest of it in every new clip. */
export function TemplateLeft({project,workspace,run,saved,busy}:{project:Project;workspace:Workspace;run:Invoke;saved:()=>void;busy:boolean}) {
  const {t}=useI18n();
  const left=project.template_left;
  if(!left)return null;
  const traits=!!left.traits&&workspace.global_prompt.retention_analysis===left.traits;
  const names=[...left.cells.map(cell=>cell==='design'?t('h3.identity'):cell),...traits?[t('inputs.characterTraits')]:[]];
  if(!names.length)return null;
  const mixed=left.cells.length<9;
  const drop=()=>{
    if(!window.confirm(t('reference.ownConfirm',{left:names.join(' · ')})))return;
    void changeReference([],async()=>{
      const result=await run('image.ownCharacter',{workspace});
      if(result!==undefined)saved();
      return result;
    });
  };
  return <div className="template-left" data-mixed={mixed||undefined} data-testid="template-left">
    <small>{t(mixed?'reference.templateMixed':'reference.templateAll',{left:names.join(' · ')})}</small>
    <Button size="sm" variant="outline" disabled={busy} onClick={drop}><ImageOffIcon/>{t('reference.own')}</Button>
  </div>;
}
