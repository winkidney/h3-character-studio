import {useState} from 'react';
import {CheckIcon, CrosshairIcon, RotateCcwIcon, XIcon} from 'lucide-react';
import {Button} from '@/components/ui/button';
import {firstActionId} from './canvas-model';
import {explain, useI18n} from './i18n';
import {h3StatusMessage} from './settings';
import type {CardSpec} from './canvas';
import type {StepKind} from './steps';
import type {Project, State} from './types';

const kinds:StepKind[]=['reference','motion','pixels','post','cadence','output'];
const hiddenKey=(project:string)=>'h3.guide.hidden.'+project;

/** The canvas's step strip and what to do next. Everything comes from the cards' own steps (see steps.ts). */
export function NextStep({project,state,cards,current,onJump,onH3Settings,onImport,onResetSample}:{
  project:Project; state:State; cards:CardSpec[]; current?:CardSpec; onJump:(id:string)=>void; onH3Settings:()=>void;
  onImport:()=>void; onResetSample:()=>void;
}) {
  const {t}=useI18n();
  const [hidden,setHidden]=useState(()=>localStorage.getItem(hiddenKey(project.id))==='1');
  if(hidden)return null;
  const stage=(kind:StepKind)=>{
    const rows=cards.filter(card=>card.kind===kind);
    if(current?.kind===kind)return 'current';
    if((kind==='post'||kind==='cadence')&&rows.every(card=>card.step.status==='off'))return 'optional';
    if(rows.some(card=>card.step.status==='running'))return 'running';
    return rows.length&&rows.every(card=>card.step.status==='done')?'done':'todo';
  };
  const running=cards.filter(card=>card.step.status==='running');
  const generating=running.some(card=>card.kind==='motion');
  const h3Ready=state.h3?.phase==='ready';
  const reason=current?.step.reason;
  // A motion card's own problems come before H3's (`motionBlocker`), so the H3 hint only shows when H3 is the reason.
  const h3Blocked=!h3Ready&&!!reason&&(state.h3&&'issue' in state.h3?reason===state.h3.issue:reason.key===h3StatusMessage(state.h3).key);
  const rendering=running.filter(card=>card.kind==='pixels').reduce((sum,card)=>sum+(card.step.count??1),0);
  let text:string;
  if(current?.step.status==='failed')text=t('guide.failed',{title:current.title,problem:reason?explain(t,reason):''});
  else if(current?.kind==='reference')text=t(reason?'guide.referencesForMotion':'guide.references');
  else if(current?.kind==='motion')text=current.id===firstActionId?t('guide.addMotion')
    :!reason?t('guide.generate'):h3Blocked?t('guide.needH3'):t('guide.blocked',{problem:explain(t,reason)});
  else if(current?.kind==='pixels')text=reason?t('guide.blocked',{problem:explain(t,reason)}):t('guide.pixels');
  else if(current?.kind==='output')text=reason?t('guide.blocked',{problem:explain(t,reason)})
    :rendering?t('guide.processingMore',{count:rendering}):t('guide.export');
  else text=generating?t('guide.generatingAll'):running.length?t('guide.processingAll'):t('guide.references');
  const target=current??running[0];
  const offerImport=current?.kind==='motion'&&!h3Ready;
  return <aside className="next-step" aria-label={t('guide.label')}>
    <ol>{kinds.map((kind,i)=>{
      const value=stage(kind);
      return <li key={kind} data-state={value}>
        <span aria-hidden>{value==='done'?<CheckIcon size={12}/>:i+1}</span>{t(`guide.step.${kind}`)}
        {value==='optional'&&<small>{t('guide.optional')}</small>}
      </li>;
    })}</ol>
    <p role="status">{text}</p>
    <div className="inline">
      {offerImport&&<Button size="sm" onClick={onH3Settings}>{t('h3Setup.openSettings')}</Button>}
      {target&&<Button size="sm" variant="outline" onClick={()=>onJump(target.id)}><CrosshairIcon/>{t('guide.show')}</Button>}
      {offerImport&&<Button size="sm" variant="ghost" onClick={onImport}>{t('guide.importFrames')}</Button>}
      {project.sample&&<Button size="sm" variant="ghost" onClick={onResetSample} title={t('guide.resetSampleHelp')}><RotateCcwIcon/>{t('guide.resetSample')}</Button>}
      <Button size="icon-sm" variant="ghost" aria-label={t('guide.hide')} title={t('guide.hide')}
        onClick={()=>{localStorage.setItem(hiddenKey(project.id),'1');setHidden(true);}}><XIcon/></Button>
    </div>
  </aside>;
}

export function StartCards({state,onSetup}:{state?:State;onSetup:()=>void}) {
  const {t}=useI18n();
  const phase=state?.h3?.phase??'checking';
  return <div className="start-cards">
    <button type="button" className="start-card" onClick={onSetup} data-phase={phase}
      aria-label={t(phase==='ready'?'start.setupReady':'start.setupTitle')} aria-describedby="start-setup-body">
      <span><small className="eyebrow">{t('start.setupEyebrow')}</small>
        <strong>{t(phase==='ready'?'start.setupReady':'start.setupTitle')}</strong>
        <small id="start-setup-body">{t(phase==='ready'?'start.setupReadyBody':'start.setupBody')}</small></span>
      <span className="start-cta">{t(phase==='ready'?'start.setupCheck':'start.setupAction')}</span>
    </button>
  </div>;
}
