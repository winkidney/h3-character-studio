import {useState} from 'react';
import {CheckIcon, CircleAlertIcon, CircleDashedIcon, DownloadIcon, FolderOpenIcon, PackageOpenIcon} from 'lucide-react';
import {Button} from '@/components/ui/button';
import {Input} from '@/components/ui/input';
import {Label} from '@/components/ui/label';
import {RadioGroup, RadioGroupItem} from '@/components/ui/radio-group';
import {translate, useI18n, type Translator} from './i18n';
import type {BundleReport, Invoke, SetupNotice, SetupProgress, State} from './types';

// Pinned runtime packs are about this size; the exact parts come from the release manifest.
const RUNTIME_BYTES = 4.06e9;

export function formatBytes(value:number) {
  if(value>=1e9)return `${(value/1e9).toFixed(value>=1e11?0:1)} GB`;
  if(value>=1e6)return `${(value/1e6).toFixed(0)} MB`;
  return `${Math.max(0,Math.round(value/1e3))} KB`;
}

function duration(t:Translator, seconds:number) {
  if(seconds<90)return t('setup.seconds',{count:Math.max(1,Math.round(seconds))});
  if(seconds<5400)return t('setup.minutes',{count:Math.round(seconds/60)});
  return t('setup.hours',{count:(seconds/3600).toFixed(1)});
}

export function ProgressLine({progress,onCancel}:{progress:SetupProgress;onCancel?:()=>void}) {
  const {t}=useI18n();
  const total=progress.bytes_total??0, done=progress.bytes_done??0, rate=progress.rate??0;
  const parts=[translate(t,progress)];
  if(total)parts.push(`${formatBytes(done)} / ${formatBytes(total)}`);
  if(rate>0)parts.push(`${formatBytes(rate)}/s`);
  if(rate>0&&total>done)parts.push(t('setup.remaining',{time:duration(t,(total-done)/rate)}));
  return <div className="setup-progress" role="status">
    {(progress.steps??1)>1&&<small>{t('setup.step',{step:progress.step??1,steps:progress.steps??1})}</small>}
    <progress max={total||1} value={total?done:undefined}/>
    <span>{parts.join(' · ')}</span>
    {onCancel&&progress.cancellable!==false&&<Button size="sm" variant="ghost" onClick={onCancel}>{t('setup.cancel')}</Button>}
  </div>;
}

type Row = {label:string; done:boolean; detail?:string; failed?:boolean};

function Checklist({rows}:{rows:Row[]}) {
  return <ol className="setup-checklist">{rows.map(row=><li key={row.label} data-done={row.done} data-failed={!!row.failed}>
    {row.done?<CheckIcon aria-hidden/>:row.failed?<CircleAlertIcon aria-hidden/>:<CircleDashedIcon aria-hidden/>}
    <span><strong>{row.label}</strong>{row.detail&&<small>{row.detail}</small>}</span>
  </li>)}</ol>;
}

/** One place that answers "what is missing and how do I get it", for both online and offline users. */
export function SetupGuide({state,background,notice,pending=false}:{state:State;background:Invoke;notice?:SetupNotice;pending?:boolean}) {
  const {t}=useI18n();
  const [report,setReport]=useState<BundleReport>();
  const [mode,setMode]=useState<'copy'|'reference'>('copy');
  const h3=state.h3;
  const missing=state.models.files.filter(file=>file.status!=='found');
  const progress=state.setup_progress;
  const busy=pending||!!progress;
  const runtimeNeeded=!state.pack.ready;
  const canDownloadRuntime=state.pack.installable;
  const downloadBytes=state.models.missing_bytes+(runtimeNeeded&&canDownloadRuntime?RUNTIME_BYTES:0);
  const rows:Row[]=[
    {label:t('setup.runtimeStep'),done:state.pack.ready,
      detail:state.pack.ready?undefined:t(canDownloadRuntime?'setup.runtimeMissingSize':'setup.runtimeLocalOnly',{size:formatBytes(RUNTIME_BYTES)})},
    {label:t('setup.modelsStep'),done:state.models.ready,
      detail:state.models.ready?undefined:t('setup.modelsMissingSize',{count:missing.length,size:formatBytes(state.models.missing_bytes)})},
    {label:t('setup.serviceStep'),done:h3?.phase==='ready',failed:h3?.phase==='failed',
      detail:h3?.phase==='ready'?undefined:t(`h3Setup.${h3?.phase??'checking'}`)},
  ];
  const inspectBundle=async(path:string)=>{
    const result=await background('bundle.inspect',{path}) as BundleReport|undefined;
    if(result){setReport(result);setMode(result.can_reference&&result.reference_active?'reference':'copy');}
  };
  const chooseBundle=async()=>{
    const [path]=await window.studio.choose('bundle');
    if(path)await inspectBundle(path);
  };
  const importBundle=async()=>{
    if(!report)return;
    if(await background('bundle.install',{path:report.path,mode,expected_target:report.target_root}))setReport(undefined);
  };
  const freeShort=state.models.free_bytes!==null&&state.models.free_bytes<state.models.missing_bytes;
  return <section className="setup-guide" aria-labelledby="setup-guide-title">
    <div className="eyebrow">{t('setup.eyebrow')}</div>
    <h3 id="setup-guide-title">{t(h3?.phase==='ready'?'setup.readyTitle':'setup.title')}</h3>
    <Checklist rows={rows}/>
    {progress&&<ProgressLine progress={progress} onCancel={()=>void window.studio.call('setup.cancel')}/>}
    {notice&&!busy&&<div className="notice" role={notice.error?'alert':'status'}><span>{translate(t,notice.issue)}</span>
      {notice.warning&&<p>{translate(t,notice.warning)}</p>}
      {(notice.issue.detail||notice.warning?.detail)&&<details className="diagnostics">
        <summary>{t('error.details')}</summary><p>{notice.issue.detail??notice.warning?.detail}</p></details>}</div>}
    {!report&&<div className="setup-paths">
      {h3?.phase!=='ready'&&<article>
        <DownloadIcon aria-hidden/>
        <h4>{t('setup.onlineTitle')}</h4>
        <p>{t('setup.onlineBody',{size:formatBytes(downloadBytes)})}</p>
        <p className="muted">{t('setup.modelFolder')} <code>{state.models.selected_root}</code>
          {state.models.free_bytes!==null&&<> · {t('setup.free',{size:formatBytes(state.models.free_bytes)})}</>}</p>
        {freeShort&&<p className="notice">{t('setup.noSpace')}</p>}
        <Button disabled={busy||(!canDownloadRuntime&&state.models.ready)||!state.models.selectable}
          onClick={()=>void background('h3.prepare')}>{t('setup.onlineAction')}</Button>
      </article>}
      <article>
        <PackageOpenIcon aria-hidden/>
        <h4>{t('setup.bundleTitle')}</h4>
        <p>{t('setup.bundleBody')}</p>
        <Button variant="outline" disabled={busy} onClick={()=>void chooseBundle()}>{t('setup.bundleAction')}</Button>
      </article>
      {h3?.phase!=='ready'&&<article>
        <FolderOpenIcon aria-hidden/>
        <h4>{t('setup.existingTitle')}</h4>
        <p>{t('setup.existingBody')}</p>
        <pre className="model-layout">{'diffusion_models/\ntext_encoders/\nvae/\ntoonout/toonout.pth'}</pre>
      </article>}
    </div>}
    {report&&<BundleReview report={report} mode={mode} setMode={setMode} busy={busy} configurable={state.models.selectable}
      targetRoot={state.models.root} onReview={()=>void inspectBundle(report.path)}
      onImport={()=>void importBundle()} onClose={()=>setReport(undefined)}/>}
    {h3?.phase!=='ready'&&<Sources state={state} background={background} busy={busy}/>}
  </section>;
}

function BundleReview({report,mode,setMode,busy,configurable,targetRoot,onReview,onImport,onClose}:{report:BundleReport;mode:'copy'|'reference';
  setMode:(mode:'copy'|'reference')=>void;busy:boolean;configurable:boolean;targetRoot:string;onReview:()=>void;onImport:()=>void;onClose:()=>void}) {
  const {t}=useI18n();
  const runtime=report.runtime;
  const space=report.free_bytes===null||report.free_bytes>=report.copy_required_bytes;
  const hasModels=report.models.some(row=>row.included);
  const targetChanged=mode==='copy'&&hasModels&&targetRoot!==report.target_root;
  const blocked=mode==='reference'?(!report.can_reference||!configurable):targetChanged||!space;
  const runtimeText=!runtime.included?t('bundle.notIncluded'):runtime.installed?t('bundle.alreadyInstalled')
    :runtime.skipped?t('bundle.runtimeSkipped'):runtime.issue?translate(t,runtime.issue):formatBytes(runtime.size??0);
  return <div className="bundle-review">
    <h4>{report.name}</h4>
    <ul>
      <li><span>{t('setup.runtimeStep')}</span><b data-issue={!!runtime.issue}>{runtimeText}</b></li>
      {report.models.map(row=><li key={row.id}><span>{row.id}</span><b data-issue={!!row.issue}>
        {row.issue?translate(t,row.issue):!row.included?(row.present?t('bundle.alreadyPresent'):t('bundle.notIncluded'))
          :row.present?t('bundle.alreadyPresent'):formatBytes(row.size)}</b></li>)}
    </ul>
    {hasModels&&<RadioGroup value={mode} disabled={busy} onValueChange={value=>setMode(value as 'copy'|'reference')}
      className="bundle-mode" aria-label={t('bundle.mode')}>
      <Label htmlFor="bundle-copy"><RadioGroupItem id="bundle-copy" value="copy"/>
        <span><strong>{t('bundle.copy')}</strong><small>{t('bundle.copyHelp',{size:formatBytes(report.copy_bytes),required:formatBytes(report.copy_required_bytes),
          free:report.free_bytes===null?'—':formatBytes(report.free_bytes)})}</small><code>{report.target_root}</code></span></Label>
      <Label htmlFor="bundle-reference" data-disabled={!report.can_reference}>
        <RadioGroupItem id="bundle-reference" value="reference" disabled={!report.can_reference}/>
        <span><strong>{t('bundle.reference')}</strong><small>{t(report.can_reference?'bundle.referenceHelp':'bundle.referenceIncomplete')}</small></span></Label>
    </RadioGroup>}
    {mode==='copy'&&(targetChanged||!space)&&<div className="notice inline wrap">
      <span>{t(targetChanged?'bundle.targetChanged':'setup.noSpace')}</span>
      <Button size="sm" variant="outline" disabled={busy} onClick={onReview}>{t('bundle.reviewAgain')}</Button>
    </div>}
    {mode==='reference'&&!configurable&&!busy&&<p className="notice">{t('h3Setup.configurationBusy')}</p>}
    <div className="inline wrap">
      <Button disabled={busy||!report.ready||blocked} onClick={onImport}>{t('bundle.import')}</Button>
      <Button variant="ghost" disabled={busy} onClick={onClose}>{t('edit.cancel')}</Button>
    </div>
  </div>;
}

function Sources({state,background,busy}:{state:State;background:Invoke;busy:boolean}) {
  const {t}=useI18n();
  const [models,setModels]=useState(state.sources.models??'');
  const [runtime,setRuntime]=useState(state.sources.runtime??'');
  return <details className="download-sources">
    <summary>{t('setup.sources')}</summary>
    <p className="muted">{t('setup.sourcesHelp')}</p>
    <Label>{t('setup.modelSource')}<Input value={models} placeholder={state.sources.default_models}
      onChange={event=>setModels(event.target.value)}/></Label>
    {state.pack.installable&&<Label>{t('setup.runtimeSource')}<Input value={runtime} placeholder={state.sources.default_runtime}
      onChange={event=>setRuntime(event.target.value)}/></Label>}
    <div className="inline wrap">
      <Button size="sm" variant="outline" disabled={busy}
        onClick={()=>void background('setup.sources',{models:models.trim()||null,runtime:runtime.trim()||null})}>{t('setup.saveSources')}</Button>
      <Button size="sm" variant="ghost" disabled={busy} onClick={()=>{setModels('');setRuntime('');
        void background('setup.sources',{models:null,runtime:null});}}>{t('setup.defaultSources')}</Button>
    </div>
  </details>;
}
