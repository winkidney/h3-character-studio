import {useState, type ReactElement} from 'react';
import {XIcon} from 'lucide-react';
import {Badge} from '@/components/ui/badge';
import {Button} from '@/components/ui/button';
import {Dialog, DialogClose, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger} from '@/components/ui/dialog';
import {Label} from '@/components/ui/label';
import {RadioGroup, RadioGroupItem} from '@/components/ui/radio-group';
import {translate, useI18n, type Issue, type Locale, type Message, type Preferences, type Theme} from './i18n';
import type {H3Readiness, Invoke, State} from './types';
import {SetupGuide} from './setup-guide';

const themes: Theme[] = ['system','light','dark'];
const languages: {value: Locale; name: string}[] = [{value:'en',name:'English'},{value:'zh-CN',name:'简体中文'}];

export function h3StatusMessage(status?:H3Readiness|null):Message {
  return {key:`h3Setup.${status?.phase??'checking'}`};
}

export function H3Status({state,onOpen}:{state?:State;onOpen:()=>void}) {
  const {t}=useI18n();
  const status=state?.h3;
  const detail=status&&'issue' in status?translate(t,status.issue):t('h3Setup.openSettings');
  const label=t('h3Setup.status',{status:translate(t,h3StatusMessage(status))});
  return <div>
    <Button variant="outline" size="sm" className="h3-status" data-phase={status?.phase??'checking'}
      title={detail} onClick={onOpen} aria-haspopup="dialog">
      <span className="h3-status-dot" aria-hidden="true"/>{label}
    </Button>
    <span className="sr-only" role="status">{label}</span>
  </div>;
}

export function Settings({trigger,preferences,setPreferences,state,run,background,setupNotice,section,onOpenChange}: {trigger:ReactElement; preferences:Preferences;
  setPreferences:(change:Partial<Preferences>)=>void; state?:State; run:Invoke; background:Invoke; section?:'appearance'|'h3';
  setupNotice?:{error:boolean;issue:Issue};
  onOpenChange:(open:boolean)=>void}) {
  const {t} = useI18n();
  const backends=state&&<><SetupGuide state={state} background={background} notice={setupNotice}/><Backends state={state} run={run} background={background}/></>;
  return <Dialog open={!!section} onOpenChange={onOpenChange}>
    <DialogTrigger asChild>{trigger}</DialogTrigger>
    <DialogContent className="settings-dialog" showCloseButton={false}>
      <DialogHeader className="dialog-head">
        <DialogTitle>{t('settings.title')}</DialogTitle>
        <DialogDescription>{t('settings.description')}</DialogDescription>
        <DialogClose asChild><Button size="icon-sm" variant="ghost" aria-label={t('settings.close')}><XIcon/></Button></DialogClose>
      </DialogHeader>
      <div className="settings-body">
        {section==='h3'&&backends}
        <section className="preferences-section">
          <h3>{t('settings.appearance')}</h3>
          <div className="preference-row"><span id="theme-label">{t('settings.theme')}</span>
            <RadioGroup aria-labelledby="theme-label" className="preference-options" value={preferences.theme}
              onValueChange={theme=>setPreferences({theme:theme as Theme})}>
              {themes.map(theme=><Label key={theme} htmlFor={`theme-${theme}`}><RadioGroupItem id={`theme-${theme}`} value={theme}/>{t(`settings.${theme}`)}</Label>)}
            </RadioGroup>
          </div>
          <div className="preference-row"><span id="locale-label">{t('settings.language')}</span>
            <RadioGroup aria-labelledby="locale-label" className="preference-options" value={preferences.locale}
              onValueChange={locale=>setPreferences({locale:locale as Locale})}>
              {languages.map(({value,name})=><Label key={value} htmlFor={`locale-${value}`} lang={value}>
                <RadioGroupItem id={`locale-${value}`} value={value}/>{name}</Label>)}
            </RadioGroup>
          </div>
        </section>
        {section!=='h3'&&backends}
      </div>
    </DialogContent>
  </Dialog>;
}

function Backends({state,run,background}:{state:State;run:Invoke;background:Invoke}) {
  const {t} = useI18n();
  const status=state.h3;
  const modelIssue=state.models.issue;
  const runtimeIssue=status&&'issue' in status&&status.issue.key!==modelIssue?.key?status.issue:undefined;
  const local=state.pack.local;
  const setupBusy=!!state.setup_progress;
  const changing=setupBusy||status?.phase==='checking'||status?.phase==='starting';
  const configBusy=changing||!state.models.selectable;
  return <>
    <section><div className="eyebrow">{t('settings.motion')}</div>
      <h3>{t('settings.runtime')} <Badge variant="secondary">{t(state.pack.ready?'h3Setup.installed':
        local?'settings.runtimeNotFound':'settings.notInstalled')}</Badge></h3>
      <p>{local?t('settings.localRuntimeDescription'):t('settings.runtimeDescription',{platform:state.pack.platform})}</p>
      {state.pack.path&&state.pack.source&&<p className="runtime-path">
        <span>{t(`settings.runtimeSource.${state.pack.source}`)}</span>
        <code title={state.pack.path}>{state.pack.path}</code>
      </p>}
      <p role="status">{t('h3Setup.status',{status:translate(t,h3StatusMessage(status))})}</p>
      {runtimeIssue&&<p className="notice">{translate(t,runtimeIssue)}</p>}
      {runtimeIssue?.detail&&<details className="diagnostics"><summary>{t('error.details')}</summary><p>{runtimeIssue.detail}</p></details>}
      {state.legacy_shutdown_failed&&<p className="notice" role="alert">{t('error.legacyBusy')}</p>}
      {local&&<div className="inline wrap">
        <Button variant="outline" disabled={configBusy} onClick={()=>void run('runtime.select',{kind:'folder'})}>{t('settings.chooseRuntimeFolder')}</Button>
        <Button variant="outline" disabled={configBusy} onClick={()=>void run('runtime.select',{kind:'json'})}>{t('settings.chooseRuntimeConfig')}</Button>
        {state.pack.source==='manual'&&<Button variant="ghost" disabled={configBusy}
          onClick={()=>void run('runtime.auto')}>{t('settings.useAutomaticRuntime')}</Button>}
      </div>}
      {state.pack.installable&&!state.pack.ready&&<div className="inline wrap">
        <Button variant="outline" disabled={setupBusy} onClick={async()=>{
          const [path]=await window.studio.choose('runtime');if(path)await background('pack.install',{path});
        }}>{t('settings.importManifest')}</Button>
      </div>}
      {runtimeIssue&&(local||state.pack.ready)&&<Button size="sm" variant="outline" disabled={configBusy}
        onClick={()=>void run('h3.check')}>{t('h3Setup.retry')}</Button>}
    </section>
    <section><div className="eyebrow">{t('settings.shared')}</div>
      <h3>{t('settings.weights')} <Badge variant="secondary" role="status">
        {t(state.models.ready?'settings.modelsFound':'h3Setup.blocked')}
      </Badge></h3>
      <p>{t('settings.modelDescription')}</p>
      <code title={state.models.selected_root}>{state.models.selected_root}</code>
      {state.models.selected_root!==state.models.root&&<details className="model-path-details">
        <summary>{t('settings.actualModelFolder')}</summary><code>{state.models.root}</code>
      </details>}
      <ul>{state.models.files.map(model=><li key={model.id}><span title={model.path}>{model.id}</span><b>{t(`model.${model.status}`)}</b></li>)}</ul>
      {modelIssue&&<p className="notice">{translate(t,modelIssue)}</p>}
      <div className="inline wrap"><Button variant="outline" disabled={configBusy} onClick={async()=>{
        const [path]=await window.studio.choose('folder');if(path)await run('models.select',{path});
      }}>{t('settings.chooseFolder')}</Button>
      {modelIssue&&<Button variant="outline" disabled={configBusy}
        onClick={()=>void run('h3.check')}>{t('h3Setup.retry')}</Button>}
</div>
      {!state.models.selectable&&<p>{t('h3Setup.configurationBusy')}</p>}
    </section>
    <MattingSection state={state} background={background}/>
  </>;
}

function MattingSection({state,background}:{state:State;background:Invoke}) {
  const {t,locale}=useI18n();
  const [checking,setChecking]=useState(false);
  const tool=state.matting;
  if(!tool)return null;
  const checked=tool.checked_at?new Date(tool.checked_at*1000).toLocaleString(locale):null;
  return <section><div className="eyebrow">{t('matte.title')}</div>
    <h3>{t('matting.windowTitle')} <Badge variant="secondary">{tool.version?`v${tool.version}`:t('settings.notInstalled')}</Badge></h3>
    <p>{t('matting.description')}</p>
    {tool.origin&&<p>{t(`matting.origin.${tool.origin}`)}</p>}
    {checked&&!tool.error&&<p role="status">{t('matting.checked',{time:checked,version:tool.latest??tool.version??'—'})}</p>}
    {tool.error&&<p className="notice">{translate(t,{key:tool.error})}</p>}
    <div className="inline wrap"><Button variant="outline" disabled={checking} onClick={async()=>{
      setChecking(true);
      try {await background('matting.update');} finally {setChecking(false);}
    }}>{t(checking?'matting.checking':'matting.check')}</Button></div>
  </section>;
}
