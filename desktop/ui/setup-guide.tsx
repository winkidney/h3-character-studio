import {useEffect, useRef, useState} from 'react';
import {DownloadIcon, ExternalLinkIcon, PackageOpenIcon, Settings2Icon} from 'lucide-react';
import {Button} from '@/components/ui/button';
import {Label} from '@/components/ui/label';
import {RadioGroup, RadioGroupItem} from '@/components/ui/radio-group';
import {engineName} from './engine-settings';
import {version as studioVersion} from '../package.json';
import {CartridgeLoading} from './cartridge-loading';
import {translate, useI18n, type Issue, type Translator} from './i18n';
import {AdvancedResources} from './setup-options';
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

export function h3DisplayPhase(state:State|undefined,pending:boolean) {
  return pending||state?.setup_progress?'preparing':state?.h3?.phase??'checking';
}

type BundleMode = 'copy'|'reference';
type AdvancedGroup = 'runtime'|'models';

export function SetupGuide({state,run,background,notice,pending=false}:{state:State;run:Invoke;background:Invoke;
  notice?:SetupNotice;pending?:boolean}) {
  const {t}=useI18n();
  const [report,setReport]=useState<BundleReport>();
  const [mode,setMode]=useState<BundleMode>('copy');
  const [inspecting,setInspecting]=useState(false);
  const [pickerIssue,setPickerIssue]=useState<Issue>();
  const inspection=useRef(false);
  const advanced=useRef<HTMLDetailsElement>(null);
  const progress=state.setup_progress;
  const phase=h3DisplayPhase(state,pending);
  const busy=phase==='preparing';
  const issue=state.h3&&'issue' in state.h3?state.h3.issue:undefined;
  const showIssue=phase==='failed'||(phase==='blocked'&&issue?.key==='h3Setup.invalidRuntime');
  const feedback=pickerIssue?{error:true,issue:pickerIssue}:notice;
  const openAdvanced=(group:AdvancedGroup)=>{
    const panel=advanced.current;
    if(!panel)return;
    panel.open=true;
    panel.querySelector<HTMLElement>(`#setup-${group}`)?.focus();
  };
  const inspectBundle=async(path?:string)=>{
    if(busy||inspection.current)return;
    inspection.current=true;
    setInspecting(true);
    setPickerIssue(undefined);
    try {
      const picked=path??(await window.studio.choose('bundle'))[0];
      if(!picked)return;
      const result=await background('bundle.inspect',{path:picked}) as BundleReport|undefined;
      setReport(result);
      if(result){
        const useReference=path&&path===report?.path?mode==='reference':result.reference_active;
        setMode(result.can_reference&&useReference?'reference':'copy');
      }
    } catch(error) {
      setPickerIssue({key:'error.operation',detail:String(error)});
    } finally {
      inspection.current=false;
      setInspecting(false);
    }
  };
  const importBundle=async()=>{
    if(!report)return;
    if(await background('bundle.install',{path:report.path,mode,expected_target:report.target_root}))setReport(undefined);
  };
  return <section className="setup-guide" aria-labelledby="setup-guide-title" data-phase={phase}>
    <div className="setup-heading">
      <h3 id="setup-guide-title">{t(phase==='ready'?'setup.readyTitle':'setup.title')}</h3>
      {phase!=='ready'&&!busy&&<span className="setup-phase" role="status">{t(`h3Setup.${phase}`)}</span>}
    </div>
    {showIssue&&issue&&<SetupFeedback feedback={{error:true,issue}}/>}
    {state.legacy_shutdown_failed&&<p className="notice" role="alert">{t('error.legacyBusy')}</p>}
    {!busy&&feedback&&<SetupFeedback feedback={feedback}/>}
    {busy?<div className="setup-loading-block">
      <CartridgeLoading compact state="loading" label={t('loading.enginePreparing')}/>
      <ProgressLine progress={progress??{key:'h3Setup.preparing',cancellable:false}}
        onCancel={()=>void window.studio.call('setup.cancel')}/>
    </div>:
      report?<BundleReview report={report} mode={mode} setMode={setMode} busy={inspecting} state={state}
        onReview={()=>void inspectBundle(report.path)} onChoose={()=>void inspectBundle()}
        onImport={()=>void importBundle()} onClose={()=>setReport(undefined)} onModelSettings={()=>openAdvanced('models')}/>:
        <SetupEntry state={state} phase={phase} inspecting={inspecting} onChoose={()=>void inspectBundle()}
          onOnline={()=>void background('h3.prepare')} onRetry={()=>void run('h3.check')} openAdvanced={openAdvanced}/>}
    {inspecting&&<CartridgeLoading compact state="loading" label={t('setup.inspecting')}/>}
    <details ref={advanced} className="setup-disclosure setup-advanced" hidden={busy}>
      <summary><Settings2Icon aria-hidden/>{t('setup.advanced')}</summary>
      <AdvancedResources state={state} run={run} background={background} busy={busy||inspecting}/>
    </details>
  </section>;
}

function SetupFeedback({feedback}:{feedback:SetupNotice}) {
  const {t}=useI18n();
  const {error,issue,warning}=feedback;
  return <div className="notice setup-feedback" role={error?'alert':'status'}>
    <span>{translate(t,issue)}</span>
    {warning&&<p>{translate(t,warning)}</p>}
    {(issue.detail||warning?.detail)&&<details className="diagnostics">
      <summary>{t('error.details')}</summary><p>{issue.detail??warning?.detail}</p>
    </details>}
  </div>;
}

function SetupEntry({state,phase,inspecting,onChoose,onOnline,onRetry,openAdvanced}:{state:State;
  phase:ReturnType<typeof h3DisplayPhase>;inspecting:boolean;onChoose:()=>void;onOnline:()=>void;onRetry:()=>void;
  openAdvanced:(group:AdvancedGroup)=>void}) {
  const {t}=useI18n();
  const [helpError,setHelpError]=useState(false);
  const missingRuntime=!state.pack.ready, missingModels=!state.models.ready;
  const readyFiles=!missingRuntime&&!missingModels;
  const needLocalRuntime=missingRuntime&&state.pack.local&&!state.pack.installable;
  const downloadBytes=state.models.missing_bytes+(missingRuntime&&state.pack.installable?RUNTIME_BYTES:0);
  const freeShort=state.models.free_bytes!==null&&state.models.free_bytes<state.models.missing_bytes;
  const canDownload=downloadBytes>0&&!state.models.files.some(model=>model.status==='unreadable');
  const platform=state.pack.platform.startsWith('windows-')?'Windows x64':'Linux x64';
  const getBundle=async()=>{
    setHelpError(false);
    try {if(!await window.studio.openOfflineDownloads())setHelpError(true);}
    catch {setHelpError(true);}
  };
  const engine=engineName(state.engine);
  if(phase==='ready'||phase==='failed'||phase==='starting'||readyFiles)return <div className="setup-compact">
    {phase==='ready'&&<p>{t('setup.readyBody')}</p>}
    {phase==='starting'&&<CartridgeLoading compact state="loading"
      label={t('loading.engineStarting',{engine})} detail={t('setup.startingBody')}/>}
    {phase==='failed'&&<CartridgeLoading compact state="failed"
      label={t('loading.engineFailed',{engine})}/>}
    {phase==='blocked'&&readyFiles&&<p>{t('h3Setup.resourcesFound')}</p>}
    <div className="inline wrap">
      {(phase==='failed'||phase==='blocked'&&readyFiles)&&<Button disabled={!state.models.selectable||inspecting}
        title={state.models.selectable?undefined:t('h3Setup.configurationBusy')} onClick={onRetry}>{t('setup.retryStart')}</Button>}
      <Button size="sm" variant="outline" disabled={inspecting} onClick={onChoose}>{t('setup.bundleAction')}</Button>
    </div>
    {(phase==='failed'||phase==='blocked'&&readyFiles)&&!state.models.selectable&&
      <p className="blocked-hint" role="status">{t('h3Setup.configurationBusy')}</p>}
  </div>;
  return <>
    {phase==='blocked'&&<p className="setup-missing">{t(missingRuntime&&missingModels?'setup.needBoth':
      missingRuntime?'h3Setup.runtimeMissing':'h3Setup.modelsMissing',{count:state.models.files.filter(file=>file.status!=='found').length})}</p>}
    <div className="setup-offline">
      <h4><PackageOpenIcon aria-hidden/>{t('setup.bundleTitle')}</h4>
      <ol className="setup-steps">
        <li>{t('setup.bundlePrepare',{platform,version:studioVersion})}</li>
        <li>{t('setup.bundleKeepTogether')}</li>
        <li>{t('setup.bundlePickManifest')} <code>rift-frame-offline-*.json</code></li>
      </ol>
      <div className="setup-entry-actions inline wrap">
        <Button disabled={inspecting} onClick={onChoose}>{t('setup.bundleAction')}</Button>
        <Button size="sm" variant="link" disabled={inspecting} onClick={()=>void getBundle()}>
          {t('setup.getBundle')}<ExternalLinkIcon aria-hidden/>
        </Button>
      </div>
      {helpError&&<p role="alert" className="notice">{t('setup.openDownloadsFailed')}</p>}
    </div>
    <div className="setup-alternatives">
      {canDownload&&<div className="setup-online">
        <Button size="sm" variant="outline" disabled={inspecting||!state.models.selectable}
          title={state.models.selectable?undefined:t('h3Setup.configurationBusy')}
          onClick={onOnline}><DownloadIcon aria-hidden/>{t('setup.onlineAction')}</Button>
        <small>{t('setup.downloadEstimate',{size:formatBytes(downloadBytes)})}</small>
        {!state.models.selectable&&<small className="blocked-hint" role="status">{t('h3Setup.configurationBusy')}</small>}
      </div>}
      {freeShort&&<div className="inline wrap setup-space-help"><small>{t('setup.noSpace')}</small>
        <Button size="sm" variant="link" onClick={()=>openAdvanced('models')}>{t('setup.openModelSettings')}</Button></div>}
      {needLocalRuntime&&<Button size="sm" variant="link" className="setup-text-action" disabled={inspecting}
        onClick={()=>openAdvanced('runtime')}>{t('setup.openRuntimeSettings')}</Button>}
      <details className="setup-disclosure setup-bundle-help">
        <summary>{t('setup.noMatchingBundle')}</summary>
        <p>{t('setup.makeBundle')}</p>
        <code className="setup-bundle-command">python desktop/package.py offline-bundle --runtime-manifest &lt;manifest&gt; --models-root &lt;models&gt; --output &lt;folder&gt;</code>
      </details>
    </div>
  </>;
}

function BundleReview({report,mode,setMode,busy,state,onReview,onChoose,onImport,onClose,onModelSettings}:{report:BundleReport;
  mode:BundleMode;setMode:(mode:BundleMode)=>void;busy:boolean;state:State;onReview:()=>void;onChoose:()=>void;
  onImport:()=>void;onClose:()=>void;onModelSettings:()=>void}) {
  const {t}=useI18n();
  const title=useRef<HTMLHeadingElement>(null);
  useEffect(()=>title.current?.focus(),[report.path]);
  const runtime=report.runtime;
  const space=report.free_bytes===null||report.free_bytes>=report.copy_required_bytes;
  const hasModels=report.models.some(row=>row.included);
  const reference=mode==='reference';
  const targetChanged=!reference&&hasModels&&state.models.root!==report.target_root;
  const spaceShort=!reference&&!space;
  const configBusy=reference&&!state.models.selectable;
  const tela=report.tela;
  const problem=!report.ready?runtime.issue??tela?.issue??report.models.find(row=>row.issue)?.issue??{key:'bundle.invalid'}:
    targetChanged?{key:'bundle.targetChanged'}:spaceShort?{key:'setup.noSpace'}:
      configBusy?{key:'h3Setup.configurationBusy'}:null;
  const needsReview=!report.ready||targetChanged||spaceShort;
  const importRuntime=runtime.included&&!runtime.installed&&!runtime.skipped&&!runtime.issue;
  const covered=(row:BundleReport['models'][number])=>row.included&&!row.issue;
  const importWeights=report.models.filter(row=>covered(row)&&(reference||!row.present)).length;
  const remainingWeights=report.models.filter(row=>!covered(row)&&(reference||!row.present)).length;
  const weights=(count:number)=>t('bundle.weightCount',{count,total:report.models.length});
  const importTela=!!tela?.included&&!tela.installed&&!tela.skipped&&!tela.issue;
  const incoming=[importRuntime&&t('setup.runtimeStep'),importTela&&t('engine.telaStep'),
    importWeights>0&&weights(importWeights)].filter(Boolean);
  const remaining=[!state.pack.ready&&!importRuntime&&t('setup.runtimeStep'),remainingWeights>0&&weights(remainingWeights)].filter(Boolean);
  const runtimeText=!runtime.included?t('bundle.notIncluded'):runtime.installed?t('bundle.alreadyInstalled')
    :runtime.skipped?t('bundle.runtimeSkipped'):runtime.issue?translate(t,runtime.issue):formatBytes(runtime.size??0);
  return <div className="bundle-review" role="group" aria-labelledby="bundle-review-title">
    <div className="bundle-review-title">
      <PackageOpenIcon aria-hidden/><h4 id="bundle-review-title" ref={title} tabIndex={-1}>{report.name}</h4>
    </div>
    <dl className="bundle-summary">
      <div><dt>{t('bundle.willImport')}</dt><dd>{incoming.length?incoming.join(' · '):t('bundle.noH3Changes')}</dd></div>
      {remaining.length>0&&<div><dt>{t('bundle.stillNeeded')}</dt><dd>{remaining.join(' · ')}</dd></div>}
    </dl>
    {runtime.skipped&&<p>{t('bundle.runtimeSkipped')}</p>}
    {hasModels&&<>
      <RadioGroup value={mode} disabled={busy} onValueChange={value=>setMode(value as BundleMode)}
        className="bundle-mode" aria-label={t('bundle.mode')}>
        <Label htmlFor="bundle-copy" data-selected={!reference}><RadioGroupItem id="bundle-copy" value="copy"/>
          <span><strong>{t('bundle.copy')}</strong><small>{t('bundle.keepExisting')}</small></span></Label>
        <Label htmlFor="bundle-reference" data-selected={reference} data-disabled={!report.can_reference}>
          <RadioGroupItem id="bundle-reference" value="reference" disabled={!report.can_reference}/>
          <span><strong>{t('bundle.reference')}</strong><small>{t(report.can_reference?'bundle.referenceHelp':'bundle.referenceIncomplete')}</small></span></Label>
      </RadioGroup>
      {!reference&&<p className="bundle-copy-target">
        {report.copy_bytes?t('bundle.copyHelp',{size:formatBytes(report.copy_bytes),required:formatBytes(report.copy_required_bytes),
          free:report.free_bytes===null?'—':formatBytes(report.free_bytes)}):t('bundle.noCopyNeeded')}
        <code>{report.target_root}</code>
      </p>}
    </>}
    <details className="setup-file-list bundle-file-list">
      <summary>{t('bundle.contents')}</summary>
      <ul>
        <li><span>{t('setup.runtimeStep')}</span><b data-issue={!!runtime.issue}>{runtimeText}</b></li>
        {tela?.included&&<li><span>{t('engine.telaStep')}</span><b data-issue={!!tela.issue}>
          {tela.issue?translate(t,tela.issue):tela.installed?t('bundle.alreadyInstalled'):
            tela.skipped?t('bundle.runtimeSkipped'):formatBytes((tela.size??0)-(tela.download??0))}
          {!!tela.download&&` · ${t('bundle.telaDownload',{size:formatBytes(tela.download)})}`}</b></li>}
        {report.models.map(row=><li key={row.id}><span>{row.id}</span><b data-issue={!!row.issue}>
          {row.issue?translate(t,row.issue):row.present?t('bundle.alreadyPresent'):
            row.included?formatBytes(row.size):t('bundle.notIncluded')}</b></li>)}
      </ul>
    </details>
    {problem&&<div className="notice setup-feedback" role="alert">
      {translate(t,problem)}
      {needsReview&&<div className="inline wrap">
        <Button size="sm" variant="outline" disabled={busy} onClick={onReview}>{t('bundle.reviewAgain')}</Button>
        {spaceShort&&<Button size="sm" variant="link" onClick={onModelSettings}>{t('setup.openModelSettings')}</Button>}
      </div>}
    </div>}
    <div className="inline wrap">
      <Button disabled={busy||!!problem||(reference&&!report.can_reference)} onClick={onImport}>{t('bundle.import')}</Button>
      <Button size="sm" variant="ghost" disabled={busy} onClick={onChoose}>{t('bundle.chooseAnother')}</Button>
      <Button variant="ghost" disabled={busy} onClick={onClose}>{t('edit.cancel')}</Button>
    </div>
  </div>;
}
