import {useState} from 'react';
import {CheckIcon, CrosshairIcon, PlayIcon, RotateCcwIcon, XIcon} from 'lucide-react';
import {Button} from '@/components/ui/button';
import {useI18n} from './i18n';
import {taskActive} from './canvas-model';
import {presetAsset, type Project, type State} from './types';

export const sampleAsset=(id:string)=>'studio-asset://sample/preview?'+new URLSearchParams({id});

type Step={id:'references'|'raw'|'pixels'|'export'; done:boolean};

/** Derive where the user is in "reference → raw clip → pixel version → export" from what the project holds. */
export function guideSteps(project:Project, references:number):Step[] {
  return [
    {id:'references',done:references>0},
    {id:'raw',done:project.sources.length>0},
    {id:'pixels',done:project.renders.length>0},
    {id:'export',done:false},
  ];
}

const hiddenKey=(project:string)=>'h3.guide.hidden.'+project;

export function NextStep({project,state,references,onJump,onH3Settings,onImport,onResetSample,targets}:{
  project:Project; state:State; references:number; onJump:(id:string)=>void; onH3Settings:()=>void; onImport:()=>void;
  onResetSample:()=>void; targets:{references:string; raw:string; pixels:string; export:string};
}) {
  const {t}=useI18n();
  const [hidden,setHidden]=useState(()=>localStorage.getItem(hiddenKey(project.id))==='1');
  if(hidden)return null;
  const steps=guideSteps(project,references);
  const current=steps.find(step=>!step.done)!;
  const processing=project.jobs.filter(job=>job.kind==='pixels'&&taskActive(job)).length;
  const generating=project.jobs.filter(job=>job.kind==='h3'&&taskActive(job)).length;
  const h3Ready=state.h3?.phase==='ready';
  let text:string, action:React.ReactNode=null;
  if(current.id==='references'){
    text=t('guide.references');
    action=<Button size="sm" variant="outline" onClick={()=>onJump(targets.references)}><CrosshairIcon/>{t('guide.show')}</Button>;
  } else if(current.id==='raw'){
    text=generating?t('guide.generating',{count:generating}):h3Ready?t('guide.generate'):t('guide.needH3');
    action=<>{!h3Ready&&<Button size="sm" onClick={onH3Settings}>{t('h3Setup.openSettings')}</Button>}
      {!generating&&<Button size="sm" variant="outline" onClick={()=>onJump(targets.raw)}><CrosshairIcon/>{t('guide.show')}</Button>}
      {!h3Ready&&<Button size="sm" variant="ghost" onClick={onImport}>{t('guide.importFrames')}</Button>}</>;
  } else if(current.id==='pixels'){
    text=processing?t('guide.processing',{count:processing}):t('guide.pixels');
    action=<Button size="sm" variant="outline" onClick={()=>onJump(targets.pixels)}><CrosshairIcon/>{t('guide.show')}</Button>;
  } else {
    text=processing?t('guide.processingMore',{count:processing}):t('guide.export');
    action=<Button size="sm" variant="outline" onClick={()=>onJump(targets.export)}><CrosshairIcon/>{t('guide.show')}</Button>;
  }
  return <aside className="next-step" aria-label={t('guide.label')}>
    <ol>{steps.map((step,i)=><li key={step.id} data-state={step.done?'done':step===current?'current':'todo'}>
      <span aria-hidden>{step.done?<CheckIcon size={12}/>:i+1}</span>{t(`guide.step.${step.id}`)}
    </li>)}</ol>
    <p role="status">{text}</p>
    <div className="inline">{action}
      {project.sample&&<Button size="sm" variant="ghost" onClick={onResetSample} title={t('guide.resetSampleHelp')}><RotateCcwIcon/>{t('guide.resetSample')}</Button>}
      <Button size="icon-sm" variant="ghost" aria-label={t('guide.hide')} title={t('guide.hide')}
        onClick={()=>{localStorage.setItem(hiddenKey(project.id),'1');setHidden(true);}}><XIcon/></Button>
    </div>
  </aside>;
}

export function StartCards({state,busy,ownLabel,onSample,onSetup,onOwn}:{state?:State;busy:boolean;ownLabel:string;
  onSample:(id:string)=>void;onSetup:()=>void;onOwn:()=>void}) {
  const {t,locale}=useI18n();
  const phase=state?.h3?.phase??'checking';
  return <div className="start-cards">
    <section className="start-card sample" aria-labelledby="start-sample-title">
      <span><small className="eyebrow">{t('start.sampleEyebrow')}</small>
        <strong id="start-sample-title">{t('start.sampleTitle')}</strong>
        <small>{t('start.sampleBody')}</small></span>
      <div className="start-samples">
        {(state?.samples??[]).map(sample=><button key={sample.id} type="button" className="start-sample" disabled={busy}
          onClick={()=>onSample(sample.id)} aria-label={t('welcome.openSample',{name:sample.name[locale]})}>
          <picture className="start-art">
            <source media="(prefers-reduced-motion: no-preference)" srcSet={sampleAsset(sample.id)}/>
            <img src={presetAsset(sample.preset,'S')} alt=""/>
          </picture>
          <strong>{sample.name[locale]}</strong>
          <small>{sample.summary[locale]}</small>
          <span className="start-cta"><PlayIcon/>{t('welcome.sample')}</span>
        </button>)}
      </div>
    </section>
    <button type="button" className="start-card" onClick={onSetup} data-phase={phase}
      aria-label={t(phase==='ready'?'start.setupReady':'start.setupTitle')} aria-describedby="start-setup-body">
      <span><small className="eyebrow">{t('start.setupEyebrow')}</small>
        <strong>{t(phase==='ready'?'start.setupReady':'start.setupTitle')}</strong>
        <small id="start-setup-body">{t(phase==='ready'?'start.setupReadyBody':'start.setupBody')}</small></span>
      <span className="start-cta">{t(phase==='ready'?'start.setupCheck':'start.setupAction')}</span>
    </button>
    <button type="button" className="start-card" disabled={busy} onClick={onOwn} aria-label={ownLabel} aria-describedby="start-own-body">
      <span><small className="eyebrow">{t('start.ownEyebrow')}</small>
        <strong>{ownLabel}</strong>
        <small id="start-own-body">{t('start.ownBody')}</small></span>
      <span className="start-cta">{t('start.ownAction')}</span>
    </button>
  </div>;
}
