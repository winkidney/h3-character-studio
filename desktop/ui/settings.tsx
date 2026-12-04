import {type ReactElement} from 'react';
import {XIcon} from 'lucide-react';
import {Badge} from '@/components/ui/badge';
import {Button} from '@/components/ui/button';
import {Dialog, DialogClose, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger} from '@/components/ui/dialog';
import {Label} from '@/components/ui/label';
import {RadioGroup, RadioGroupItem} from '@/components/ui/radio-group';
import {translate, useI18n, type Locale, type Message, type Preferences, type Theme} from './i18n';
import type {H3Readiness, Invoke, State} from './types';

const themes: Theme[] = ['system','light','dark'];
const languages: {value: Locale; name: string}[] = [{value:'en',name:'English'},{value:'zh-CN',name:'简体中文'}];

export function h3StatusMessage(status?:H3Readiness|null):Message {
  if(status?.phase==='verifying')return {key:'h3Setup.verifying',values:{count:status.count,total:status.total}};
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

export function Settings({trigger,preferences,setPreferences,state,run,section,onOpenChange}: {trigger:ReactElement; preferences:Preferences;
  setPreferences:(change:Partial<Preferences>)=>void; state?:State; run:Invoke; section?:'appearance'|'h3';
  onOpenChange:(open:boolean)=>void}) {
  const {t} = useI18n();
  const backends=state&&<Backends state={state} run={run}/>;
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

function Backends({state,run}:{state:State;run:Invoke}) {
  const {t} = useI18n();
  const status=state.h3;
  const issue=status&&'issue' in status?status.issue:undefined;
  const preparing=status&&['checking','verifying','starting'].includes(status.phase);
  const setupBusy=!!state.setup_progress||!!preparing;
  return <>
    <section><div className="eyebrow">{t('settings.motion')}</div>
      <h3>{t('settings.runtime')} <Badge variant="secondary">{t(state.pack.ready?'h3Setup.installed':'settings.notInstalled')}</Badge></h3>
      <p>{t('settings.runtimeDescription',{platform:state.pack.platform})}</p>
      <p role="status">{t('h3Setup.status',{status:translate(t,h3StatusMessage(status))})}</p>
      {issue&&<p className="notice">{translate(t,issue)}</p>}
      {!state.pack.installable&&!state.pack.ready&&<p>{t('h3Setup.devInstructions')}</p>}
      {issue?.detail&&<details className="diagnostics"><summary>{t('error.details')}</summary><p>{issue.detail}</p></details>}
      {state.legacy_shutdown_failed&&<p className="notice" role="alert">{t('error.legacyBusy')}</p>}
      {state.pack.installable&&!state.pack.ready&&<div className="inline wrap">
        <Button variant="outline" disabled={setupBusy} onClick={()=>void run('pack.install')}>{t('settings.downloadRuntime')}</Button>
        <Button variant="outline" disabled={setupBusy} onClick={async()=>{
          const [path]=await window.studio.choose('runtime');if(path)await run('pack.install',{path});
        }}>{t('settings.importManifest')}</Button>
      </div>}
      {issue&&state.pack.ready&&<Button size="sm" variant="outline" disabled={setupBusy}
        onClick={()=>void run('h3.check')}>{t('h3Setup.retry')}</Button>}
    </section>
    <section><div className="eyebrow">{t('settings.shared')}</div>
      <h3>{t('settings.weights')} <Badge variant="secondary">{t(state.models.ready?'settings.verified':'settings.needsSetup')}</Badge></h3>
      <p>{t('settings.modelDescription')}</p>
      <code title={state.models.root}>{state.models.root}</code>
      <ul>{state.models.files.map(model=><li key={model.id}><span>{model.id}</span><b>{t(`model.${model.status}`)}</b></li>)}</ul>
      <div className="inline wrap"><Button variant="outline" disabled={setupBusy||!state.models.selectable} onClick={async()=>{
        const [path]=await window.studio.choose('folder');if(path)await run('models.select',{path});
      }}>{t('settings.chooseFolder')}</Button>
      {state.models.files.some(file=>file.status==='missing')&&<Button variant="outline"
        disabled={setupBusy||state.models.files.some(file=>file.status==='size-mismatch'||file.status==='unreadable')}
        onClick={()=>void run('models.download')}>{t('settings.downloadMissing')}</Button>}</div>
      {!state.models.selectable&&<p>{t('h3Setup.modelDirectoryBusy')}</p>}
    </section>
    {state.setup_progress&&<output className="notice" role="status">{translate(t,state.setup_progress)}</output>}
  </>;
}
