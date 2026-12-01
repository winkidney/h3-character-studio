import type {ReactElement} from 'react';
import {XIcon} from 'lucide-react';
import {Badge} from '@/components/ui/badge';
import {Button} from '@/components/ui/button';
import {Sheet, SheetClose, SheetContent, SheetDescription, SheetHeader, SheetTitle, SheetTrigger} from '@/components/ui/sheet';
import {clipTitle, jobTitle, translate, useI18n} from './i18n';
import type {Invoke, Project, State} from './types';

export function Queue({trigger,project,state,run}:{trigger:ReactElement;project:Project|null;state?:State;run:Invoke}) {
  const {t} = useI18n();
  const finished = new Map(project?.renders.map(r=>[r.id,r.finishing?.mode??'nearest'] as const));
  return <Sheet>
    <SheetTrigger asChild>{trigger}</SheetTrigger>
    <SheetContent className="queue-dialog" showCloseButton={false}>
      <SheetHeader className="dialog-head">
        <SheetTitle>{t('queue.title')}</SheetTitle>
        <SheetDescription>{t('queue.description')}</SheetDescription>
        <SheetClose asChild><Button size="icon-sm" variant="ghost" aria-label={t('queue.close')}><XIcon/></Button></SheetClose>
      </SheetHeader>
      <div className="queue-body">
        {state?.native_active&&<p className="notice">{t('queue.nativeNotice')} <Button size="sm" onClick={()=>void run('native.resume')}>{t('native.resume')}</Button></p>}
        {project&&<Button variant="outline" onClick={()=>void run('queue.pause',{paused:!project.paused})}>{t(project.paused?'queue.resume':'queue.pause')}</Button>}
        {project?.jobs.length?project.jobs.filter((job,index)=>index<200||['queued','running','reconcile','cancelling','unknown'].includes(job.state)).map(job=><article className="task" key={job.id}>
          <div className="inline spread"><b>{job.kind==='pixels'?clipTitle(t,job.label,project.sources.find(s=>s.id===job.source)):jobTitle(t,job)}</b>
            <Badge variant="secondary" className={`job-${job.state}`}>{t(`job.${job.state}`)}</Badge></div>
          <small>{t(job.kind==='image'?'job.retiredImage':`job.${job.kind}`)}{job.version&&<> · #{job.version.number}</>}</small>
          {job.kind==='pixels'&&<small>{t(finished.has(job.id)?`pixel.finish.${finished.get(job.id)??'nearest'}`
            :job.edge_finish?'pixel.boxSampling':'pixel.finish.nearest')}</small>}
          {job.max_edge_fit_error!==undefined&&<small>{t('pixel.edgeFitUsed',{limit:job.max_edge_fit_error})}</small>}
          {job.progress ? <small>{translate(t,job.progress)}</small>
            : job.detail&&<details className="diagnostics"><summary>{t('error.details')}</summary><p>{job.detail}</p></details>}
          {['queued','running','reconcile'].includes(job.state)&&<Button variant="outline" size="sm" onClick={()=>void run('queue.cancel',{id:job.id})}>{t('queue.cancel')}</Button>}
          {job.kind!=='image'&&['failed','cancelled','interrupted','unknown'].includes(job.state)&&<Button variant="outline" size="sm" onClick={()=>void run('queue.retry',{id:job.id})}>{t(job.state==='unknown'?'queue.find':'queue.retry')}</Button>}
        </article>):<p className="muted">{t('queue.empty')}</p>}
      </div>
    </SheetContent>
  </Sheet>;
}
