import {useState} from 'react';
import {DownloadIcon, Settings2Icon} from 'lucide-react';
import {Button} from '@/components/ui/button';
import {Checkbox} from '@/components/ui/checkbox';
import {Label} from '@/components/ui/label';
import {NativeSelect} from '@/components/ui/native-select';
import {RadioGroup, RadioGroupItem} from '@/components/ui/radio-group';
import {useI18n, type MessageKey, type Problem} from './i18n';
import {formatBytes} from './setup-guide';
import type {Engine, EngineState, Invoke, MotionCommon, State} from './types';

const engines: Engine[] = ['comfyui','tela'];

/** Settings tela cannot reproduce; the run would differ from ComfyUI, so it is blocked rather than approximated. */
export function telaIssue(common:MotionCommon, engine?:EngineState):Problem|undefined {
  if(engine?.engine!=='tela')return undefined;
  const issue=(field:string,label:MessageKey):Problem=>({field,label,key:'engine.telaField'});
  if(!engine.tela_samplers.includes(common.sampler))return issue('sampler','h3.sampler');
  if(!engine.tela_schedulers.includes(common.scheduler))return issue('scheduler','h3.scheduler');
  if(common.denoise!==1)return issue('denoise','h3.denoise');
  return undefined;
}

export function EngineSection({state,run,background,busy}:{state:State;run:Invoke;background:Invoke;busy:boolean}) {
  const {t}=useI18n();
  const engine=state.engine;
  // Most people keep ComfyUI, so the choice starts folded unless tela is already in use.
  const [open,setOpen]=useState(engine?.engine==='tela');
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
    {tela&&<div className="engine-tela">
      {/* An install from 0.4.0 has the engine but not the FFmpeg tools tela reads pictures with; only those download. */}
      <p role="status">{engine.tela.ready?t(engine.tela.development?'engine.telaDevelopment':'engine.telaInstalled',
        {version:engine.tela.version,path:engine.tela.path}):
        engine.tela.engine_ready?t('engine.telaToolsMissing'):t('engine.telaMissing',{version:engine.tela.version})}</p>
      {!engine.tela.ready&&<div className="inline wrap">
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
