import {useState} from 'react';
import {Button} from '@/components/ui/button';
import {Input} from '@/components/ui/input';
import {Label} from '@/components/ui/label';
import {translate, useI18n} from './i18n';
import type {Invoke, State} from './types';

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
    <Sources state={state} background={background} busy={busy}/>
  </div>;
}

function Sources({state,background,busy}:{state:State;background:Invoke;busy:boolean}) {
  const {t}=useI18n();
  const [models,setModels]=useState(state.sources.models??'');
  const [runtime,setRuntime]=useState(state.sources.runtime??'');
  const [saving,setSaving]=useState(false);
  const save=async(reset=false)=>{
    setSaving(true);
    try {
      const ok=await background('setup.sources',{models:reset?null:models.trim()||null,runtime:reset?null:runtime.trim()||null});
      if(ok&&reset){setModels('');setRuntime('');}
    } finally {setSaving(false);}
  };
  const disabled=busy||saving;
  return <details className="download-sources setup-group">
    <summary>{t('setup.sources')}</summary>
    <p>{t('setup.sourcesHelp')}</p>
    <Label>{t('setup.modelSource')}<Input value={models} placeholder={state.sources.default_models}
      onChange={event=>setModels(event.target.value)} disabled={disabled}/></Label>
    {state.pack.installable&&<Label>{t('setup.runtimeSource')}<Input value={runtime} placeholder={state.sources.default_runtime}
      onChange={event=>setRuntime(event.target.value)} disabled={disabled}/></Label>}
    <div className="inline wrap">
      <Button size="sm" variant="outline" disabled={disabled} onClick={()=>void save()}>{t('setup.saveSources')}</Button>
      <Button size="sm" variant="ghost" disabled={disabled} onClick={()=>void save(true)}>{t('setup.defaultSources')}</Button>
    </div>
  </details>;
}
