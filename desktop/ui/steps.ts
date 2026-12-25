// Where each canvas card stands in "reference → motion → finishing → post-processing → export", and which card the
// user should work on next. Cards, links, the outline and the next-step guide all read this one model, and each card
// disables its own action buttons for the same reasons (`motionBlocker`, `pixelBlocker`).
import type {Message, Problem, Translator} from './i18n';
import type {Block} from './blocked';
import {actionIssue, pixelIssues, selectedDirections, taskActive} from './canvas-model';
import {apiIssue, telaIssue} from './engine-settings';
import {motionSourceIssue} from './reference-motion';
import {h3StatusMessage} from './settings';
import {isDirectionalMotion, type ActionNode, type Direction, type Eta, type ExportOptions, type ExportSize, type Job, type PixelSettings, type Project, type PromptLayer, type Render,
  type Source, type State} from './types';

export type StepStatus='waiting'|'todo'|'running'|'failed'|'done'|'off';
export type StepKind='reference'|'motion'|'pixels'|'post'|'cadence'|'output';
/** `waitingFor` is the card to finish first; `reason` says why the card's action is blocked or failed (a `todo` card
 * without one can run now). */
/** `progress` is the running task's own report (H3 step, finishing stage) for the card's running banner. */
export type Step={status:StepStatus; reason?:Problem; waitingFor?:string; count?:number; progress?:Message; activity?:Activity; eta?:CardEta};
/** When a running card's work ends: `current` is the running task's own estimate; `start` is when a card that only
 * waits begins; `all` is when its last task ends, set only when every one of its queued tasks can be timed. */
export type CardEta={current?:Eta; start?:number; all?:number; partial?:boolean};
/** What a running card's tasks are doing: `live` really run now; `queued` wait their turn; `unsure` lost track of an H3
 * submission (or are being checked) and need the task centre. Only live work animates. */
export type Activity={live:number; queued:number; unsure:number};

function running(active:Job[]):Step {
  const live=active.filter(job=>job.state==='running'||job.state==='cancelling').length;
  const unsure=active.filter(job=>job.state==='unknown'||job.state==='reconcile').length;
  return {status:'running',count:active.length,progress:active.find(job=>job.progress)?.progress,
    activity:{live,unsure,queued:active.length-live-unsure},eta:cardEta(active)};
}

function cardEta(active:Job[]):CardEta {
  const current=active.find(job=>job.state==='running'||job.state==='cancelling')?.eta;
  const queued=active.filter(job=>job.state==='queued'||job.state==='reconcile');
  const starts=queued.map(job=>job.eta?.start).filter((start):start is number=>typeof start==='number');
  const finishes=queued.map(job=>job.eta?.finish);
  const timed=queued.length>0&&finishes.every(finish=>typeof finish==='number');
  return {current,start:starts.length?Math.min(...starts):undefined,
    all:timed?Math.max(...finishes as number[]):undefined,partial:queued.some(job=>job.eta?.partial)};
}

const newest=(jobs:Job[])=>jobs.slice().sort((a,b)=>b.created-a.created)[0];

/** The directions a motion card's "Generate" starts: every chosen one when all have a reference image (or the user
 * asked for all), else the one in focus, which defaults to a chosen direction that has a reference. */
export function motionLaunch(action:ActionNode, project:Project, direction?:Direction, all?:boolean) {
  const chosen=selectedDirections(action,project);
  const focused=direction&&chosen.includes(direction)?direction:chosen.find(d=>project.masters[d])??chosen[0]??'S';
  const batch=all??chosen.every(d=>!!project.masters[d]);
  const directions=isDirectionalMotion(action.common.action)&&batch?chosen:[focused];
  return {chosen,focused,batch,directions};
}

/** Why a motion card cannot generate the given directions now; undefined when it can. */
export function motionBlocker(action:ActionNode, project:Project, state:State, global:PromptLayer,
  chosen=selectedDirections(action,project)):Problem|undefined {
  return actionIssue(action,project,state.h3_options,global,chosen)??motionSourceIssue(action,project,state)
    ??telaIssue(action.common,state.engine)??apiIssue(action,project,state.engine)
    ??(state.native_active?{key:'queue.nativeNotice'}:undefined)
    ??(state.h3?.phase!=='ready'?(state.h3&&'issue' in state.h3?state.h3.issue:h3StatusMessage(state.h3)):undefined);
}

/** Why "Open native ComfyUI" is unavailable, with the way to H3 settings when there is something to fix. */
export function nativeBlock(t:Translator, state:State, onH3Settings:()=>void):Block|undefined {
  const reason=state.native_issue;
  if(!reason)return undefined;
  const waiting=reason.key==='h3Setup.checking'||reason.key==='h3Setup.starting';
  return {reason,fix:waiting?undefined:{label:t('h3Setup.openSettings'),run:onH3Settings}};
}

/** Why a finishing card cannot render its raw clip now; undefined when it can. */
export function pixelBlocker(settings:PixelSettings, state:State, current?:Source):Problem|undefined {
  if(!current)return {key:'board.waitForRaw'};
  const mode=current.mode??'toonout';
  const toonout=mode==='toonout';
  return pixelIssues(settings,state,mode,current)[0]
    ??(toonout&&!state.pack.ready?{key:'error.runtimeRequired'}:undefined)
    ??(toonout&&!state.models.ready?{key:'error.modelsRequired'}:undefined)
    ??(toonout&&state.native_active?{key:'queue.nativeNotice'}:undefined);
}

export function referenceStep(project:Project):Step {
  if(Object.keys(project.masters).length)return {status:'done'};
  // Imported clips are finished without references; then references only matter for generating new motions, so a card
  // that can run now goes first.
  return project.sources.length?{status:'todo',reason:{key:'guide.referencesForMotion'}}:{status:'todo'};
}

/** A motion card is done once every chosen direction has a raw clip from it. */
export function motionStep(action:ActionNode, project:Project, state:State, global:PromptLayer, sources:Source[], reference:string):Step {
  if(!Object.keys(project.masters).length&&!sources.length)return {status:'waiting',waitingFor:reference};
  const jobs=project.jobs.filter(job=>job.kind==='h3'&&job.action_id===action.id);
  const active=jobs.filter(taskActive);
  if(active.length)return running(active);
  const last=newest(jobs);
  const chosen=selectedDirections(action,project);
  const made=new Set(sources.filter(s=>s.provenance.action_id===action.id).map(s=>s.direction));
  if(chosen.length&&chosen.every(d=>made.has(d)))return {status:'done'};
  if(last?.state==='failed')return {status:'failed',reason:last.issue??{key:'board.stepFailed'}};
  return {status:'todo',reason:motionBlocker(action,project,state,global,motionLaunch(action,project).directions)};
}

/** A finishing card is done once its raw clip's take group has a finished version. */
export function pixelStep(project:Project, state:State, sources:Source[], current:Source|undefined, settings:PixelSettings,
  renders:Render[], previous?:string):Step {
  if(!current)return {status:'waiting',waitingFor:previous,reason:{key:'board.waitForRaw'}};
  const ids=new Set(sources.map(s=>s.id));
  const jobs=project.jobs.filter(job=>job.kind==='pixels'&&!!job.source&&ids.has(job.source));
  const active=jobs.filter(taskActive);
  if(active.length)return running(active);
  const last=newest(jobs.filter(job=>job.source===current.id));
  if(last?.state==='failed')return {status:'failed',reason:last.issue??{key:'board.stepFailed'}};
  // An older finished version does not make a cancelled newest run done; clearing that task record does.
  const unfinished=last?.state==='cancelled'||last?.state==='interrupted';
  if(renders.length&&!unfinished)return {status:'done'};
  return {status:'todo',reason:pixelBlocker(settings,state,current)};
}

/** Optional: off until the user turns it on. */
export function postStep(project:Project, firstPixel?:string):Step {
  const value=project.postprocess;
  if(!value?.enabled)return {status:'off'};
  if(!project.renders.length)return {status:'waiting',waitingFor:firstPixel,reason:{key:'post.waitRenders'}};
  if(project.postprocess_issue)return {status:'failed',reason:{key:'post.frameFailed',values:{detail:project.postprocess_issue}}};
  if(!value.digest)return {status:'running'};
  return {status:'done'};
}

/** Optional too, and never the next step: it has nothing to run. */
export function cadenceStep(project:Project, firstPixel?:string):Step {
  if(!project.cadence.enabled&&!project.renders.some(r=>r.cadence.enabled))return {status:'off'};
  return project.renders.length?{status:'done'}:{status:'waiting',waitingFor:firstPixel,reason:{key:'post.waitRenders'}};
}

/** Why the export card cannot export the chosen finished versions now; undefined when it can. */
export function exportBlocker(sizes:ExportSize[], options:ExportOptions, chosen:Render[]):Problem|undefined {
  // Following with nothing in common: name a size the first version has that another version lacks.
  const wanted=sizes.length?sizes:chosen[0]?.variants.map(v=>v.size as ExportSize)??[];
  if(!wanted.length)return {key:'export.needSize'};
  if(!options.formats.length)return {key:'export.noFormat'};
  if(!chosen.length)return {key:'export.allSkipped'};
  for(const size of wanted){
    const lacking=chosen.find(r=>!r.variants.some(v=>v.size===size));
    if(lacking)return {key:'error.exportNeedsSize',values:{size,label:`${lacking.label} · ${lacking.direction}`}};
  }
  // Motion corrections move pixels after sampling, so the frames before processing no longer match the version.
  const moved=options.original&&chosen.find(r=>['foot_contact','tail_sway','motion_regions'].some(k=>k in (r.options??{})));
  if(moved)return {key:'error.exportNoOriginal',values:{label:`${moved.label} · ${moved.direction}`}};
  return undefined;
}

/** Export can always run again, so it never counts as done. */
export function exportStep(project:Project, blocker:Problem|undefined, firstPixel?:string):Step {
  if(!project.renders.length)return {status:'waiting',waitingFor:firstPixel,reason:{key:'board.needPixel'}};
  return {status:'todo',reason:blocker};
}

/** The card to work on next, in flow order: the first that failed or can run now, else the first that needs the user
 * but is blocked (H3 not ready, say), so a sample with finished versions points at export, not at generating.
 * Post-processing and cadence are optional, so they only count when they failed. Undefined while everything left runs or waits. */
export function currentStep<T extends {kind:StepKind;step:Step}>(order:T[]):T|undefined {
  const open=order.filter(row=>row.kind==='post'||row.kind==='cadence'?row.step.status==='failed':row.step.status==='todo'||row.step.status==='failed');
  return open.find(row=>row.step.status==='failed'||!row.step.reason)??open[0];
}
