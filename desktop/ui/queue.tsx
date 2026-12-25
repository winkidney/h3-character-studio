import {useEffect, useState} from 'react';
import {AlertTriangleIcon, BanIcon, BrushCleaningIcon, Clock3Icon, LocateFixedIcon, PlayIcon, SearchIcon, Trash2Icon, XIcon} from 'lucide-react';
import {Badge} from '@/components/ui/badge';
import {Button} from '@/components/ui/button';
import {NativeSelect} from '@/components/ui/native-select';
import {taskActive} from './canvas-model';
import {cropNumber, takeNumber, versionDate} from './history';
import {clipTitle, jobTitle, translate, useI18n} from './i18n';
import {IssueText} from './issue';
import {TaskProgress} from './job-progress';
import {askDelete} from './removal';
import type {Restart} from './reference-use';
import type {Invoke, Job, JobState, Project, State} from './types';

// Only these are cleared by "Clear finished"; a single unknown task can also be removed, which abandons it first.
const finishedStates:JobState[]=['done','failed','cancelled','interrupted'];

export function TaskCounter({project,open,toggle}:{project:Project;open:boolean;toggle:()=>void}) {
  const {t}=useI18n();
  const {queued=0,running:processing=0,reconcile=0,cancelling=0,unknown=0}=project.job_counts;
  // Failures already retried or cleared from the list no longer need attention.
  const failed=project.failed_open;
  const items=[{Icon:Clock3Icon,name:t('job.queued'),count:queued,kind:'queued'},
    {Icon:PlayIcon,name:t('job.running'),count:processing+cancelling,kind:'running'},
    {Icon:AlertTriangleIcon,name:t('job.failed'),count:failed,kind:'failed'}];
  if(unknown||reconcile)items.push({Icon:SearchIcon,name:t('job.unknown'),count:unknown+reconcile,kind:'review'});
  return <Button variant="outline" size="sm" className="task-counter" aria-expanded={open} title={t('queue.title')}
    aria-label={`${t('queue.title')} · ${items.map(item=>`${item.name} ${item.count}`).join(' · ')}`} onClick={toggle}>
    {items.map(({Icon,name,count,kind})=><span className="counter-cell" key={kind} title={name} data-kind={kind} data-attention={count>0}>
      <Icon size={13}/><span className="mono">{count}</span></span>)}
  </Button>;
}

type Cursor=Pick<Job,'created'|'id'>;
type TaskPage={anchor:Cursor;jobs:Job[];more:boolean};
const atOrAfter=(job:Job,cursor:Cursor)=>job.created>cursor.created||job.created===cursor.created&&job.id>=cursor.id;

export function TaskCenter({project,state,run,locate,details,recipe,restart,busy,actionIds,canRecipe}:{
  project:Project;state:State;run:Invoke;locate:(job:Job)=>void;details:(job:Job)=>void;
  recipe:(job:Job)=>void;restart:Restart;busy:boolean;actionIds:Set<string>;canRecipe:boolean;
}) {
  const {t,locale}=useI18n();
  const [filter,setFilter]=useState<'all'|'active'|'failed'>('all');
  const [pages,setPages]=useState<Partial<Record<'all'|'failed',TaskPage>>>({});
  const [loading,setLoading]=useState(false);
  const [pageError,setPageError]=useState(false);
  const recent=project.jobs.slice(0,100);
  const page=filter==='active'?undefined:pages[filter];
  const liveById=new Map(project.jobs.map(job=>[job.id,job]));
  // A paged task can finish and fall out of the bounded live snapshot at once.
  const stale=(pages.all?.jobs??[]).filter(job=>taskActive(job)&&!liveById.has(job.id)).slice(0,200).map(job=>job.id).join(',');
  useEffect(()=>{
    if(!stale)return;
    let mounted=true;
    void window.studio.call<{jobs:Job[]}>('queue.history',{project:project.id,ids:stale.split(',')}).then(reply=>{
      if(!mounted||!reply.ok)return;
      const updated=new Map(reply.result.jobs.map(job=>[job.id,job]));
      setPages(previous=>previous.all?{...previous,all:{...previous.all,
        jobs:previous.all.jobs.map(job=>updated.get(job.id)??job)}}:previous);
    }).catch(()=>{});
    return ()=>{mounted=false;};
  },[project.id,stale]);
  const failedCount=project.failed_open;
  useEffect(()=>setPages(previous=>previous.failed?{...previous,failed:undefined}:previous),[failedCount]);
  const live=page?project.jobs.filter(job=>atOrAfter(job,page.anchor)):recent;
  const rows=filter==='active'?project.jobs:[...live,...(page?.jobs??[]).map(job=>liveById.get(job.id)??job)];
  const matches=(job:Job)=>filter==='active'?taskActive(job):filter==='failed'?job.state==='failed'&&!job.retried:true;
  const tasks=rows.filter(matches);
  const total=filter==='failed'?failedCount:Object.values(project.job_counts).reduce((a,b)=>a+b,0);
  const more=filter!=='active'&&(page?.more??total>tasks.length);
  const load=async()=>{
    if(filter==='active'||loading)return;
    const anchor=page?.anchor??recent.at(-1), before=page?.jobs.at(-1)??anchor;
    if(!anchor||!before)return;
    setLoading(true);setPageError(false);
    try {
      const reply=await window.studio.call<{jobs:Job[];more:boolean}>('queue.history',{
        project:project.id,before:{id:before.id,created:before.created},failed:filter==='failed'});
      if(reply.ok)setPages(previous=>({...previous,[filter]:{anchor,jobs:[...(page?.jobs??[]),...reply.result.jobs],more:reply.result.more}}));
      else setPageError(true);
    }catch{setPageError(true);}finally{setLoading(false);}
  };
  const sources=new Map(project.sources.map(source=>[source.id,source]));
  const renders=new Map(project.renders.map(render=>[render.id,render]));
  const finished=finishedStates.reduce((sum,state)=>sum+(project.job_counts[state]??0),0);
  // Cleared records leave the pages already loaded too.
  const archive=async(args:{ids:string[]}|{finished:true})=>{
    if(await run('queue.archive',args)===undefined)return;
    const gone='ids' in args?new Set(args.ids):undefined;
    setPages(previous=>Object.fromEntries(Object.entries(previous).map(([key,value])=>[key,value&&{...value,
      jobs:value.jobs.filter(job=>gone?!gone.has(job.id):!finishedStates.includes(job.state))}])));
  };
  const clearFinished=()=>{
    if(window.confirm(t('queue.clearConfirm',{count:finished})))void archive({finished:true});
  };
  return <div className="task-center">
    {state.native_active&&<p className="notice">{t('queue.nativeNotice')} <Button size="sm" disabled={busy} onClick={()=>void run('native.resume')}>{t('native.resume')}</Button></p>}
    <div className="inline spread queue-tools">
      <NativeSelect size="sm" aria-label={t('board.taskFilter')} value={filter} onChange={e=>setFilter(e.target.value as typeof filter)}>
        <option value="all">{t('board.taskAll')}</option><option value="active">{t('board.taskActive')}</option><option value="failed">{t('job.failed')}</option>
      </NativeSelect>
      <div className="inline">
        <Button size="sm" variant="ghost" disabled={busy||!project.failed_total} title={t('queue.deleteFailedHelp')}
          onClick={()=>askDelete({failed:true},()=>setPages({}))}><Trash2Icon/>{t('queue.deleteFailed',{count:project.failed_total})}</Button>
        <Button size="sm" variant="ghost" disabled={busy||!finished} onClick={clearFinished}><BrushCleaningIcon/>{t('queue.clearFinished')}</Button>
        <Button size="sm" variant="outline" disabled={busy} onClick={()=>void run('queue.pause',{paused:!project.paused})}>{t(project.paused?'queue.resume':'queue.pause')}</Button>
      </div>
    </div>
    {tasks.length?tasks.map(job=>{
      const source=sources.get(job.source??job.id);
      const output=job.kind==='pixels'?renders.get(job.id):source;
      const dir=job.direction??source?.direction;
      const title=job.kind==='pixels'?clipTitle(t,job.label,source):jobTitle(t,job);
      return <article className="task" key={job.id} data-job={job.id}>
        <div className="inline spread"><strong>{title}</strong>
          <Badge variant="secondary" className={`job-${job.state}`}>{t(`job.${job.state}`)}</Badge></div>
        <small>{dir&&<>{dir} · </>}{job.kind==='pixels'?cropNumber(t,job.version):job.kind==='h3'?takeNumber(t,job.version):t('job.retiredImage')}
          {' · '}{versionDate(locale,{number:job.version?.number??0,created:job.created})}</small>
        {job.kind==='pixels'&&<small>{t(renders.has(job.id)?`pixel.finish.${renders.get(job.id)?.finishing?.mode??'nearest'}`
          :job.edge_finish?'pixel.boxSampling':'pixel.finish.nearest')}{job.stabilize&&<> · {t('pixel.stabilized')}</>}</small>}
        {job.max_edge_fit_error!==undefined&&<small>{t('pixel.edgeFitUsed',{limit:job.max_edge_fit_error})}</small>}
        {job.progress&&<small>{translate(t,job.progress)}</small>}
        <TaskProgress job={job} title={title}/>
        {job.issue&&<IssueText issue={job.issue}/>}
        {job.outdated&&!job.retried&&<p className="card-issue" data-testid="task-outdated">{t('reference.taskOutdated')}</p>}
        {job.detail&&<details className="diagnostics"><summary>{t('error.details')}</summary><p>{job.detail}</p></details>}
        <div className="inline task-actions">
          {(output||source||job.action_id&&actionIds.has(job.action_id))&&<Button size="sm" variant="ghost" onClick={()=>locate(job)}><LocateFixedIcon/>{t('board.locateTask')}</Button>}
          {job.kind==='h3'&&<Button size="sm" variant="ghost" onClick={()=>details(job)}>{t('history.details')}</Button>}
          {job.kind==='h3'&&canRecipe&&<Button size="sm" variant="ghost" onClick={()=>recipe(job)}>{t('history.useRecipe')}</Button>}
          {job.outdated&&!job.retried&&<Button size="sm" disabled={busy} title={t('reference.restartHelp')}
            onClick={()=>void restart([job.id])}>{t(job.state==='queued'?'reference.requeue':'reference.regenerate')}</Button>}
          {['queued','running','reconcile'].includes(job.state)&&<Button variant="outline" size="sm" disabled={busy} onClick={()=>void run('queue.cancel',{id:job.id})}>{t('queue.cancel')}</Button>}
          {job.kind!=='image'&&['failed','cancelled','interrupted','unknown'].includes(job.state)&&<Button variant="outline" size="sm" disabled={busy}
            title={job.state==='unknown'?undefined:t('queue.retryHelp')} onClick={()=>void run('queue.retry',{id:job.id})}>{t(job.state==='unknown'?'queue.find':job.outdated&&!job.retried?'reference.retryOld':'queue.retry')}</Button>}
          {job.state==='unknown'&&<Button variant="outline" size="sm" disabled={busy} title={t('queue.abandonHelp')}
            onClick={()=>void run('queue.cancel',{id:job.id})}><BanIcon/>{t('queue.abandon')}</Button>}
          {(finishedStates.includes(job.state)||job.state==='unknown')&&<Button variant="ghost" size="sm" disabled={busy}
            title={t(job.state==='unknown'?'queue.removeUnknownHelp':'queue.removeHelp')}
            onClick={()=>void archive({ids:[job.id]})}><XIcon/>{t('queue.remove')}</Button>}
          {finishedStates.includes(job.state)&&<Button variant="ghost" size="sm" disabled={busy}
            title={t(job.state==='done'?'queue.deleteDoneHelp':'queue.deleteHelp')}
            onClick={()=>askDelete({tasks:[job.id]},()=>setPages({}))}><Trash2Icon/>{t('queue.delete')}</Button>}
        </div>
      </article>;
    }):<p className="muted">{t('queue.empty')}</p>}
    {more&&<Button size="sm" variant="outline" disabled={loading} onClick={()=>void load()}>{t('board.olderTasks')}</Button>}
    {pageError&&<p className="notice">{t('board.olderFailed')}</p>}
  </div>;
}
