// How far a running task has got and when the work ends, shared by the canvas cards' running banner and the task
// centre. The worker sends wall-clock times (`Eta`); the interface counts down between polls on its own.
import {useEffect, useState} from 'react';
import {useI18n, type Locale, type Translator} from './i18n';
import type {Eta, Job} from './types';

/** A rough length of time: "under a minute", "about 12 min", "about 1 h 20 min". `flat` leaves out "about", for
 * phrases that already say how sure they are ("at least 12 min"). */
export function duration(t:Translator, seconds:number, flat=false) {
  if(seconds<60)return t('time.underMinute');
  const minutes=Math.round(seconds/60);
  if(minutes<90)return t(flat?'time.minutesFlat':'time.minutes',{count:minutes});
  const rounded=Math.round(minutes/10)*10;
  return rounded%60?t(flat?'time.hoursMinutesFlat':'time.hoursMinutes',{hours:Math.floor(rounded/60),minutes:rounded%60})
    :t(flat?'time.hoursFlat':'time.hours',{count:rounded/60});
}

/** The time of day something ends; with the date when that is not within the next day. */
export function clock(locale:Locale, epoch:number, now:number) {
  const far=epoch-now>20*3600;
  return new Intl.DateTimeFormat(locale,far?{month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'}:{hour:'2-digit',minute:'2-digit'})
    .format(new Date(epoch*1000));
}

/** Seconds since the epoch, ticking once a second while something shows a countdown. */
export function useNow(active:boolean) {
  const [now,setNow]=useState(()=>Date.now()/1000);
  useEffect(()=>{
    if(!active)return;
    setNow(Date.now()/1000);
    const timer=setInterval(()=>setNow(Date.now()/1000),1000);
    return ()=>clearInterval(timer);
  },[active]);
  return now;
}

/** The share of a running task done by `now`, or undefined when it cannot be told (no estimate yet, only part of the
 * task is timed, or it runs longer than usual). Never shows 100 % while the task still runs. */
export function fractionAt(eta:Eta|undefined, now:number) {
  if(!eta?.finish||eta.began===undefined||eta.partial||eta.overdue)return undefined;
  const span=eta.finish-eta.began;
  return span>0?Math.min(.99,Math.max(0,(now-eta.began)/span)):undefined;
}

/** What a running task's estimate says, as one line. */
export function runningText(t:Translator, locale:Locale, eta:Eta|undefined, now:number) {
  const elapsed=Math.max(0,eta?.began!==undefined?now-eta.began:eta?.elapsed??0);
  if(eta?.stopping)return t('eta.stopping');
  if(eta?.timed===false)return elapsed>=60?t('eta.elapsed',{time:duration(t,elapsed)}):undefined;
  if(eta?.overdue)return t('eta.overdue',{time:duration(t,elapsed)});
  if(!eta?.finish)return elapsed>=60?t('eta.estimatingFor',{time:duration(t,elapsed)}):t('eta.estimating');
  const left=Math.max(0,eta.finish-now);
  // A floor under a minute says nothing; the next phase starts soon and brings its own time.
  if(eta.partial)return left<60?t('eta.estimating'):t('eta.atLeast',{time:duration(t,left,true)});
  return t('eta.left',{time:duration(t,left),clock:clock(locale,eta.finish,now)});
}

/** When a card's last task ends, counting the tasks queued ahead of it. */
export function allText(t:Translator, locale:Locale, finish:number, now:number, partial?:boolean) {
  const left=Math.max(0,finish-now);
  return partial?t('eta.allAtLeast',{time:duration(t,left,true)}):t('eta.all',{clock:clock(locale,finish,now),time:duration(t,left)});
}

/** When a waiting task or card starts. */
export function startText(t:Translator, start:number, now:number, partial?:boolean) {
  const wait=start-now;
  if(wait<60)return partial?undefined:t('eta.startsSoon');
  return partial?t('eta.startsAtLeast',{time:duration(t,wait,true)}):t('eta.starts',{time:duration(t,wait)});
}

/** A thin bar: the real share done when known, else a moving stripe for live work. */
export function JobBar({fraction,label,live=true,className}:{fraction?:number;label:string;live?:boolean;className?:string}) {
  const {t}=useI18n();
  const known=fraction!==undefined;
  return <div className={`job-bar ${className??''}`} data-known={known} data-live={live} role="progressbar" aria-label={t('eta.progress',{name:label})}
    aria-valuemin={0} aria-valuemax={100} aria-valuenow={known?Math.round(fraction*100):undefined}>
    <span style={known?{width:`${fraction*100}%`}:undefined}/>
  </div>;
}

/** A task centre row's progress: running tasks get the bar and time left; queued tasks say when they start. */
export function TaskProgress({job,title}:{job:Job;title:string}) {
  const {t,locale}=useI18n();
  const runningNow=job.state==='running'||job.state==='cancelling';
  const eta=job.eta;
  const now=useNow(runningNow||typeof eta?.start==='number');
  if(runningNow){
    const text=runningText(t,locale,eta,now);
    return <div className="task-progress" data-testid="task-progress">
      <JobBar fraction={fractionAt(eta,now)} label={title}/>
      {text&&<small data-testid="task-eta">{text}</small>}
    </div>;
  }
  const starts=typeof eta?.start==='number'&&job.state==='queued'?startText(t,eta.start,now,eta.partial):undefined;
  return starts?<small data-testid="task-eta">{starts}</small>:null;
}
