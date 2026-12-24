import {useState, type FormEvent} from 'react';
import {DownloadIcon, Settings2Icon} from 'lucide-react';
import {Button} from '@/components/ui/button';
import {Checkbox} from '@/components/ui/checkbox';
import {Input} from '@/components/ui/input';
import {Label} from '@/components/ui/label';
import {NativeSelect} from '@/components/ui/native-select';
import {RadioGroup, RadioGroupItem} from '@/components/ui/radio-group';
import {translate, useI18n, type MessageKey, type Problem} from './i18n';
import {formatBytes} from './setup-guide';
import type {ActionNode, Engine, EngineState, Invoke, MotionCommon, Project, State} from './types';

const engines: Engine[] = ['comfyui','tela','api'];
export const engineName=(engine?:EngineState)=>engine?.engine==='api'?'H3 API':engine?.engine==='tela'?'tela':'ComfyUI';
const apiProvider=(engine:EngineState)=>engine.api.providers.find(row=>row.id===engine.api_provider)!;

/** Settings tela cannot reproduce; the run would differ from ComfyUI, so it is blocked rather than approximated. */
export function telaIssue(common:MotionCommon, engine?:EngineState):Problem|undefined {
  if(engine?.engine!=='tela')return undefined;
  const issue=(field:string,label:MessageKey):Problem=>({field,label,key:'engine.telaField'});
  if(!engine.tela_samplers.includes(common.sampler))return issue('sampler','h3.sampler');
  if(!engine.tela_schedulers.includes(common.scheduler))return issue('scheduler','h3.scheduler');
  if(common.denoise!==1)return issue('denoise','h3.denoise');
  return undefined;
}

/** Inputs the chosen H3 service has no place for; named here so a paid take never runs without them. */
export function apiIssue(action:ActionNode, project:Project, engine?:EngineState):Problem|undefined {
  if(engine?.engine!=='api')return undefined;
  if(action.use_identity&&(action.common.identity_id||project.identity))
    return {field:'identity_id',label:'h3.identity',key:'engine.apiIdentity'};
  if(action.common.anchor_end&&!apiProvider(engine).anchor_end)
    return {field:'anchor_end',label:'h3.anchorEnd',key:'engine.apiAnchorEnd'};
  return undefined;
}

function ApiSettings({engine,run,background,busy,locked}:{engine:EngineState;run:Invoke;background:Invoke;busy:boolean;locked:boolean}) {
  const {t}=useI18n();
  const [key,setKey]=useState('');
  const provider=apiProvider(engine);
  const save=async(event:FormEvent)=>{
    event.preventDefault();
    if(!key.trim())return;
    await run('api.key',{provider:provider.id,key});
    setKey('');
  };
  return <div className="engine-tela">
    <div className="preference-row"><Label htmlFor="engine-api-provider">{t('engine.apiProvider')}</Label>
      <NativeSelect id="engine-api-provider" size="sm" value={provider.id} disabled={locked}
        onChange={event=>{setKey('');void run('engine.select',{api_provider:event.target.value});}}>
        {engine.api.providers.map(({id})=><option key={id} value={id}>{t(`engine.api.${id}`)}</option>)}
      </NativeSelect>
    </div>
    <form className="preference-row" onSubmit={event=>void save(event)}>
      <Label htmlFor="engine-api-key">{t('engine.apiKey')}</Label>
      <div className="inline wrap">
        <Input id="engine-api-key" type="password" autoComplete="off" spellCheck={false} value={key} disabled={locked}
          placeholder={t(provider.has_key?'engine.apiKeySaved':'engine.apiKeyEmpty')} onChange={event=>setKey(event.target.value)}/>
        <Button size="sm" type="submit" disabled={locked||!key.trim()}>{t('engine.apiKeySave')}</Button>
        {provider.has_key&&<Button size="sm" type="button" variant="ghost" disabled={locked}
          onClick={()=>void run('api.key',{provider:provider.id,key:''})}>{t('engine.apiKeyRemove')}</Button>}
      </div>
    </form>
    <small>{t('engine.apiKeyHelp')}</small>
    {provider.publishes_pictures&&<Label htmlFor="engine-api-publish" className="engine-spark">
      <Checkbox id="engine-api-publish" checked={engine.api_publish} disabled={locked}
        onCheckedChange={value=>void run('engine.select',{api_publish:value===true})}/>
      <span><strong>{t('engine.apiPublish')}</strong><small>{t('engine.apiPublishHelp')}</small></span>
    </Label>}
    {!engine.api.tools_ready&&<div className="inline wrap"><p role="status">{t('h3Setup.apiToolsMissing')}</p>
      <Button size="sm" disabled={busy} onClick={()=>void background('api.tools')}>
        <DownloadIcon aria-hidden/>{t('engine.telaToolsDownload',{size:formatBytes(engine.api.tools_size)})}</Button></div>}
    <small>{t(provider.anchor_end?'engine.apiLimits':'engine.apiLimitsFirst',{seconds:provider.anchor_end
      ?`${provider.durations[0]}–${provider.durations[provider.durations.length-1]}`:provider.durations.join(' / ')})}</small>
  </div>;
}

export function EngineSection({state,run,background,busy}:{state:State;run:Invoke;background:Invoke;busy:boolean}) {
  const {t}=useI18n();
  const engine=state.engine;
  // Most people keep ComfyUI, so the choice starts folded unless tela is already in use.
  const [open,setOpen]=useState(!!engine&&engine.engine!=='comfyui');
  if(!engine)return null;
  const locked=busy||!state.models.selectable;
  const tela=engine.engine==='tela';
  return <details className="setup-disclosure engine-section" open={open}
    onToggle={event=>setOpen(event.currentTarget.open)}>
    <summary><Settings2Icon aria-hidden/><span id="engine-title">{t('engine.title')}</span>
      <small>{t(`engine.${engine.engine}`)}</small></summary>
    <RadioGroup value={engine.engine} disabled={locked} aria-labelledby="engine-title" className="bundle-mode"
      onValueChange={value=>void run('engine.select',{engine:value})}>
      {engines.map(name=><Label key={name} htmlFor={`engine-${name}`} data-selected={engine.engine===name}>
        <RadioGroupItem id={`engine-${name}`} value={name}/>
        <span><strong>{t(`engine.${name}`)}</strong><small>{t(`engine.${name}Help`)}</small></span>
      </Label>)}
    </RadioGroup>
    {!state.models.selectable&&!busy&&<p className="blocked-hint" role="status">{t('h3Setup.configurationBusy')}</p>}
    {engine.engine==='api'&&<ApiSettings engine={engine} run={run} background={background} busy={busy} locked={locked}/>}
    {tela&&<div className="engine-tela">
      {/* An install from 0.4.0 has the engine but not the FFmpeg tools tela reads pictures with; only those download. */}
      {engine.tela.issue?<p className="blocked-hint" role="status">{translate(t,engine.tela.issue)}</p>:
      <p role="status">{engine.tela.ready?t(engine.tela.development?'engine.telaDevelopment':'engine.telaInstalled',
        {version:engine.tela.version,path:engine.tela.path}):
        engine.tela.engine_ready?t('engine.telaToolsMissing'):t('engine.telaMissing',{version:engine.tela.version})}</p>}
      {engine.tela.beta&&<p className="blocked-hint warn">{t('engine.telaBeta',{gpu:engine.tela.gpu??''})}</p>}
      {!engine.tela.ready&&!engine.tela.issue&&<div className="inline wrap">
        <Button size="sm" disabled={busy} onClick={()=>void background('tela.install')}>
          <DownloadIcon aria-hidden/>{t(engine.tela.engine_ready?'engine.telaToolsDownload':'engine.telaDownload',
            {size:formatBytes(engine.tela.size)})}</Button>
        <small>{t('engine.telaBundle')}</small>
      </div>}
      <Label htmlFor="engine-spark" className="engine-spark">
        <Checkbox id="engine-spark" checked={engine.spark} disabled={locked}
          onCheckedChange={value=>void run('engine.select',{spark:value===true})}/>
        <span><strong>{t('engine.spark')}</strong><small>{t('engine.sparkHelp')}</small></span>
      </Label>
      {/* Both limits default to auto, the fastest choice for the machine; lower them only to leave room for other programs. */}
      <details className="engine-advanced">
        <summary>{t('engine.advanced')}</summary>
        <div className="preference-row"><Label htmlFor="engine-vram">{t('engine.vramBudget')}</Label>
          <NativeSelect id="engine-vram" size="sm" value={engine.vram_budget} disabled={locked}
            onChange={event=>void run('engine.select',{vram_budget:event.target.value})}>
            {engine.vram_budgets.map(value=><option key={value} value={value}>
              {value==='auto'?t('engine.vramAuto'):value.replace('gb',' GB')}</option>)}
          </NativeSelect>
        </div>
        <div className="preference-row"><Label htmlFor="engine-ram">{t('engine.ramBudget')}</Label>
          <NativeSelect id="engine-ram" size="sm" value={engine.ram_budget} disabled={locked}
            onChange={event=>void run('engine.select',{ram_budget:event.target.value})}>
            {engine.ram_budgets.map(value=><option key={value} value={value}>
              {value==='auto'?t('engine.ramAuto'):value.replace('gb',' GB')}</option>)}
          </NativeSelect>
        </div>
        <small>{t('engine.limitsHelp')}</small>
      </details>
      <small>{t('engine.telaLimits')}</small>
    </div>}
  </details>;
}
