import {useState} from 'react';
import {Button} from '@/components/ui/button';
import {Input} from '@/components/ui/input';
import {Label} from '@/components/ui/label';
import {translate, useI18n, type MessageKey} from './i18n';
import {formatBytes} from './setup-guide';
import type {Invoke, ModelGroupName, State} from './types';

const optionalGroups:ModelGroupName[]=['reference-motion','reference-video'];

export function AdvancedResources({state,run,background,busy}:{state:State;run:Invoke;background:Invoke;busy:boolean}) {
  const {t}=useI18n();
  const {pack,models}=state;
  const configBusy=busy||!models.selectable;
  return <div className="setup-advanced-body">
    {!models.selectable&&!busy&&<p className="notice">{t('h3Setup.configurationBusy')}</p>}
    <div className="setup-group">
      <h4 id="setup-runtime" tabIndex={-1}>{t('settings.runtime')}</h4>
      {pack.path&&pack.source?<p className="runtime-path">
        <span>{t(`settings.runtimeSource.${pack.source}`)}</span>
        <code title={pack.path}>{pack.path}</code>
      </p>:<p>{t(pack.local?'settings.runtimeNotFound':'settings.notInstalled')}</p>}
      {pack.local&&<div className="inline wrap">
        <Button variant="outline" size="sm" disabled={configBusy}
          onClick={()=>void run('runtime.select',{kind:'folder'})}>{t('settings.chooseRuntimeFolder')}</Button>
        <Button variant="outline" size="sm" disabled={configBusy}
          onClick={()=>void run('runtime.select',{kind:'json'})}>{t('settings.chooseRuntimeConfig')}</Button>
        {pack.source==='manual'&&<Button variant="ghost" size="sm" disabled={configBusy}
          onClick={()=>void run('runtime.auto')}>{t('settings.useAutomaticRuntime')}</Button>}
      </div>}
      {pack.installable&&!pack.ready&&<Button variant="outline" size="sm" disabled={busy} onClick={async()=>{
        const [path]=await window.studio.choose('runtime');if(path)await background('pack.install',{path});
      }}>{t('settings.importManifest')}</Button>}
      {pack.local&&<p>{t('settings.localRuntimeDescription')}</p>}
    </div>
    <div className="setup-group">
      <h4 id="setup-models" tabIndex={-1}>{t('settings.weights')}</h4>
      <p>{t(models.ready?'settings.modelsFound':'h3Setup.modelsMissing',{
        count:models.files.filter(row=>row.status!=='found').length,
      })}</p>
      <p className="setup-model-path"><code title={models.selected_root}>{models.selected_root}</code></p>
      <Button variant="outline" size="sm" disabled={configBusy} onClick={async()=>{
        const [path]=await window.studio.choose('folder');if(path)await run('models.select',{path});
      }}>{t('settings.chooseFolder')}</Button>
      {models.selected_root!==models.root&&<details className="model-path-details">
        <summary>{t('settings.actualModelFolder')}</summary><code>{models.root}</code>
      </details>}
      <details className="setup-file-list">
        <summary>{t('setup.weightDetails')}</summary>
        <p>{t('settings.modelDescription')}</p>
        <ul>{models.files.map(model=><li key={model.id}><span title={model.path}>{model.id}</span><b>{t(`model.${model.status}`)}</b></li>)}</ul>
      </details>
      {models.issue?.key==='h3Setup.modelUnreadable'&&<p className="notice">{translate(t,models.issue)}</p>}
    </div>
    {optionalGroups.map(name=><OptionalModels key={name} name={name} state={state} run={run} background={background} busy={configBusy}/>)}
    <Sources state={state} background={background} busy={busy}/>
  </div>;
}

/** Weights only reference motion needs: never part of "H3 ready", downloaded or chosen in place on request. */
function OptionalModels({name,state,run,background,busy}:{name:ModelGroupName;state:State;run:Invoke;background:Invoke;busy:boolean}) {
  const {t}=useI18n();
  const group=state.model_groups[name];
  const missing=group.files.filter(row=>row.status!=='found'&&!row.optional);
  const bytes=missing.reduce((sum,row)=>sum+row.size,0);
  return <div className="setup-group" data-testid={`model-group-${name}`}>
    <h4 id={`setup-${name}`} tabIndex={-1}>{t(`modelGroup.${name}` as MessageKey)}</h4>
    <p>{t(`modelGroup.${name}Help` as MessageKey)}</p>
    <p>{group.ready?t('modelGroup.ready'):t('modelGroup.missing',{count:missing.length,size:formatBytes(bytes)})}</p>
    <ul className="setup-file-list optional-files">{group.files.map(row=><li key={row.id}>
      <span title={row.path}>{row.id}{row.optional?` · ${t('field.optional')}`:''}</span>
      <b>{t(`model.${row.status}`)}{row.chosen?` · ${t('modelGroup.chosen')}`:''}</b>
      <Button size="xs" variant="ghost" disabled={busy} onClick={async()=>{
        const [path]=await window.studio.choose('weights');if(path)await run('models.optionalChoose',{model:row.id,path});
      }}>{t('modelGroup.chooseFile')}</Button>
      {row.chosen&&<Button size="xs" variant="ghost" disabled={busy}
        onClick={()=>void run('models.optionalChoose',{model:row.id,path:null})}>{t('modelGroup.useFolder')}</Button>}
    </li>)}</ul>
    {!group.ready&&<Button size="sm" variant="outline" disabled={busy}
      onClick={()=>void background('models.optionalDownload',{group:name})}>{t('modelGroup.download',{size:formatBytes(bytes)})}</Button>}
  </div>;
}

const hosts=(urls:string[])=>urls.map(url=>new URL(url).hostname).join(' → ');

function Sources({state,background,busy}:{state:State;background:Invoke;busy:boolean}) {
  const {t}=useI18n();
  const [models,setModels]=useState(state.sources.models??'');
  const [runtime,setRuntime]=useState(state.sources.runtime??'');
  const [custom,setCustom]=useState(!!state.sources.models);
  const [saving,setSaving]=useState(false);
  const save=async(reset=false)=>{
    setSaving(true);
    try {
      const ok=await background('setup.sources',{models:reset?null:models.trim()||null,runtime:reset?null:runtime.trim()||null});
      if(ok&&reset){setCustom(false);setModels('');setRuntime('');}
    } finally {setSaving(false);}
  };
  const disabled=busy||saving;
  const preset=custom?'custom':'auto';
  return <details className="download-sources setup-group">
    <summary>{t('setup.sources')}</summary>
    <p>{t('setup.sourcesHelp')}</p>
    <div className="inline wrap" role="radiogroup" aria-label={t('setup.modelSource')}>
      {(['auto','custom'] as const).map(value=><Button key={value} size="sm" variant="outline" role="radio"
        aria-checked={preset===value} aria-pressed={preset===value} disabled={disabled}
        onClick={()=>{setCustom(value==='custom');setModels(value==='auto'?'':custom?models:'https://');}}>
        {t(`setup.sourcePreset.${value}` as MessageKey)}</Button>)}
    </div>
    <small className="field-hint">{preset==='auto'
      ?t('setup.sourceAutoHint',{sources:hosts(state.sources.default_models)}):t('setup.sourceCustomHint')}</small>
    {preset==='custom'&&<Label>{t('setup.modelSource')}<Input value={models}
      onChange={event=>setModels(event.target.value)} disabled={disabled}/></Label>}
    {state.pack.installable&&<Label>{t('setup.runtimeSource')}<Input value={runtime} placeholder={state.sources.default_runtime.at(-1)}
      onChange={event=>setRuntime(event.target.value)} disabled={disabled}/>
      <small className="field-hint">{runtime.trim()?t('setup.sourceCustomHint')
        :t('setup.runtimeAutoHint',{sources:hosts(state.sources.default_runtime)})}</small></Label>}
    <div className="inline wrap">
      <Button size="sm" variant="outline" disabled={disabled} onClick={()=>void save()}>{t('setup.saveSources')}</Button>
      <Button size="sm" variant="ghost" disabled={disabled} onClick={()=>void save(true)}>{t('setup.defaultSources')}</Button>
    </div>
  </details>;
}
