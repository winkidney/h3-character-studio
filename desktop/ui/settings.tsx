import {useState, type ReactElement} from 'react';
import {ArrowUpRightIcon, XIcon} from 'lucide-react';
import {Badge} from '@/components/ui/badge';
import {Button} from '@/components/ui/button';
import {Dialog, DialogClose, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger} from '@/components/ui/dialog';
import {Label} from '@/components/ui/label';
import {RadioGroup, RadioGroupItem} from '@/components/ui/radio-group';
import {translate, useI18n, type Locale, type Preferences, type Theme} from './i18n';
import type {Invoke, State} from './types';

const themes: Theme[] = ['system','light','dark'];
const languages: {value: Locale; name: string}[] = [{value:'en',name:'English'},{value:'zh-CN',name:'简体中文'}];

export function Settings({trigger,preferences,setPreferences,state,run}: {trigger:ReactElement; preferences:Preferences;
  setPreferences:(change:Partial<Preferences>)=>void; state?:State; run:Invoke}) {
  const {t} = useI18n();
  return <Dialog>
    <DialogTrigger asChild>{trigger}</DialogTrigger>
    <DialogContent className="settings-dialog" showCloseButton={false}>
      <DialogHeader className="dialog-head">
        <DialogTitle>{t('settings.title')}</DialogTitle>
        <DialogDescription>{t('settings.description')}</DialogDescription>
        <DialogClose asChild><Button size="icon-sm" variant="ghost" aria-label={t('settings.close')}><XIcon/></Button></DialogClose>
      </DialogHeader>
      <div className="settings-body">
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
        {state&&<Backends state={state} run={run}/>}
      </div>
    </DialogContent>
  </Dialog>;
}

function Backends({state,run}:{state:State;run:Invoke}) {
  const {t} = useI18n();
  const [signedIn,setSignedIn] = useState<boolean>();
  return <>
    <section><div className="eyebrow">{t('settings.design')}</div><h3>Codex · ImageGen</h3>
      <p>{t('settings.codex',{version:state.codex_version})}</p>
      <div className="inline"><Button variant="outline" onClick={()=>void run('codex.login')}>{t('settings.signIn')}<ArrowUpRightIcon/></Button>
      <Button variant="outline" onClick={async()=>{
        const result=await run('codex.status') as {signed_in?:boolean}|undefined;
        if(result)setSignedIn(Boolean(result.signed_in));
      }}>{t('settings.checkSignIn')}</Button></div>
      {signedIn!==undefined&&<p className="notice" role="status">{t(signedIn?'settings.signedIn':'settings.signedOut')}</p>}
    </section>
    <section><div className="eyebrow">{t('settings.motion')}</div>
      <h3>{t('settings.runtime')} <Badge variant="secondary">{t(state.pack.ready?'settings.ready':'settings.notInstalled')}</Badge></h3>
      <p>{t('settings.runtimeDescription',{platform:state.pack.platform})}</p>
      {state.legacy_shutdown_failed&&<p className="notice" role="alert">{t('error.legacyBusy')}</p>}
      <div className="inline"><Button variant="outline" disabled={state.pack.ready||!!state.setup_progress} onClick={()=>void run('pack.install')}>{t('settings.downloadRuntime')}</Button>
      <Button variant="outline" disabled={state.pack.ready||!!state.setup_progress} onClick={async()=>{
        const [path]=await window.studio.choose('runtime');if(path)await run('pack.install',{path});
      }}>{t('settings.importManifest')}</Button></div>
    </section>
    <section><div className="eyebrow">{t('settings.shared')}</div>
      <h3>{t('settings.weights')} <Badge variant="secondary">{t(state.models.ready?'settings.verified':'settings.needsSetup')}</Badge></h3>
      <p>{t('settings.modelDescription')}</p>
      <code title={state.models.root}>{state.models.root}</code>
      <ul>{state.models.files.map(model=><li key={model.id}><span>{model.id}</span><b>{t(`model.${model.status}`)}</b></li>)}</ul>
      <div className="inline"><Button variant="outline" disabled={!!state.setup_progress} onClick={async()=>{
        const [path]=await window.studio.choose('folder');if(path)await run('models.register',{path});
      }}>{t('settings.chooseFolder')}</Button>
      <Button variant="outline" disabled={!!state.setup_progress||state.models.ready} onClick={()=>void run('models.register')}>{t('settings.verifyFiles')}</Button>
      <Button variant="outline" disabled={!!state.setup_progress||state.models.ready} onClick={()=>void run('models.download')}>{t('settings.downloadMissing')}</Button></div>
    </section>
    {state.setup_progress&&<output className="notice" role="status">{translate(t,state.setup_progress)}</output>}
  </>;
}
