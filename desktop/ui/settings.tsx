import type {ReactElement} from 'react';
import {XIcon} from 'lucide-react';
import {Tabs} from 'radix-ui';
import {Badge} from '@/components/ui/badge';
import {Button} from '@/components/ui/button';
import {Dialog, DialogClose, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger} from '@/components/ui/dialog';
import {Label} from '@/components/ui/label';
import {RadioGroup, RadioGroupItem} from '@/components/ui/radio-group';
import {translate, useI18n, type Issue, type Locale, type Message, type Preferences, type Theme} from './i18n';
import type {H3Readiness, Invoke, MattingStatus, SetupNotice, State} from './types';
import {h3DisplayPhase, SetupGuide} from './setup-guide';
import {EngineSection, engineName} from './engine-settings';
import {PreviewBackgroundSwitch} from './preview-background';
import {CommandLineSection} from './command-line';
import {UpdateSection, type useUpdateCheck} from './update-notice';

const themes: Theme[] = ['system','light','dark','slassgear'];
const languages: {value: Locale; name: string}[] = [{value:'en',name:'English'},{value:'zh-CN',name:'简体中文'}];

export function h3StatusMessage(status?:H3Readiness|null):Message {
  return {key:`h3Setup.${status?.phase??'checking'}`};
}

export function H3Status({state,setupPending,onOpen}:{state?:State;setupPending:boolean;onOpen:()=>void}) {
  const {t}=useI18n();
  const status=state?.h3;
  const phase=h3DisplayPhase(state,setupPending);
  const engine=engineName(state?.engine);
  const detail=phase==='preparing'?t('h3Setup.preparing'):
    status&&'issue' in status?translate(t,status.issue):t('h3Setup.openSettings');
  const label=t('h3Setup.status',{engine,status:t(`h3Setup.${phase}`)});
  return <div>
    <Button variant="outline" size="sm" className="h3-status" data-phase={phase} data-engine={engine.toLowerCase()}
      title={detail} onClick={onOpen} aria-haspopup="dialog">
      <span className="h3-status-dot" aria-hidden="true"/>{label}
    </Button>
    <span className="sr-only" role="status">{label}</span>
  </div>;
}

export function Settings({trigger,preferences,setPreferences,state,run,background,setupNotice,toolIssues,setupPending,toolPending,
  section,onSectionChange,update}: {trigger:ReactElement; preferences:Preferences; update:ReturnType<typeof useUpdateCheck>;
  setPreferences:(change:Partial<Preferences>)=>void; state?:State; run:Invoke; background:Invoke; section?:'appearance'|'h3';
  setupNotice?:SetupNotice; toolIssues:Record<WebTool,Issue|undefined>; setupPending:boolean; toolPending:Record<WebTool,boolean>;
  onSectionChange:(section?:'appearance'|'h3')=>void}) {
  const {t} = useI18n();
  return <Dialog open={!!section} onOpenChange={open=>onSectionChange(open?'appearance':undefined)}>
    <DialogTrigger asChild>{trigger}</DialogTrigger>
    <DialogContent className="settings-dialog" showCloseButton={false}>
      <DialogHeader className="dialog-head">
        <DialogTitle>{t('settings.title')}</DialogTitle>
        <DialogDescription>{t('settings.description')}</DialogDescription>
        <DialogClose asChild><Button size="icon-sm" variant="ghost" aria-label={t('settings.close')}><XIcon/></Button></DialogClose>
      </DialogHeader>
      <Tabs.Root value={section??'appearance'} onValueChange={value=>onSectionChange(value==='h3'?'h3':'appearance')}
        className="settings-tabs">
        <Tabs.List className="settings-tablist" aria-label={t('settings.title')}>
          <Tabs.Trigger value="appearance">{t('settings.generalTab')}</Tabs.Trigger>
          <Tabs.Trigger value="h3">{t('settings.h3Tab')}</Tabs.Trigger>
        </Tabs.List>
        <Tabs.Content className="settings-body" value="appearance">
          <section className="preferences-section">
            <h3>{t('settings.appearance')}</h3>
            <div className="preference-row"><span id="theme-label">{t('settings.theme')}</span>
              <RadioGroup aria-labelledby="theme-label" className="preference-options" value={preferences.theme}
                onValueChange={theme=>setPreferences({theme:theme as Theme})}>
                {themes.map(theme=><Label key={theme} htmlFor={`theme-${theme}`}><RadioGroupItem id={`theme-${theme}`} value={theme}/>{t(`settings.${theme}`)}</Label>)}
              </RadioGroup>
            </div>
            <div className="preference-row"><span id="preview-bg-label">{t('preview.background')}</span>
              <PreviewBackgroundSwitch labelledBy="preview-bg-label"/>
            </div>
            <div className="preference-row"><span id="locale-label">{t('settings.language')}</span>
              <RadioGroup aria-labelledby="locale-label" className="preference-options" value={preferences.locale}
                onValueChange={locale=>setPreferences({locale:locale as Locale})}>
                {languages.map(({value,name})=><Label key={value} htmlFor={`locale-${value}`} lang={value}>
                  <RadioGroupItem id={`locale-${value}`} value={value}/>{name}</Label>)}
              </RadioGroup>
            </div>
          </section>
          <UpdateSection preferences={preferences} setPreferences={setPreferences} release={state?.release}
            info={update.info} checking={update.checking} check={()=>void update.check()}/>
          {state&&(['matting','cadence'] as const).map(name=><ToolSection key={name} name={name} tool={name==='matting'?state.matting:state.cadence_tool}
            background={background} pending={toolPending[name]} issue={toolIssues[name]}/>)}
          <CommandLineSection/>
        </Tabs.Content>
        <Tabs.Content className="settings-body" value="h3">
          {state&&<EngineSection state={state} run={run} background={background}
            busy={h3DisplayPhase(state,setupPending)==='preparing'}/>}
          {!state?<p role="status">{t('h3Setup.checking')}</p>:state.engine?.engine==='api'?
            // Local weights are optional with a hosted H3; they only add the built-in matting.
            <details className="setup-disclosure"><summary>{t('engine.apiLocal')}</summary>
              <SetupGuide state={state} run={run} background={background} notice={setupNotice} pending={setupPending}/></details>:
            <SetupGuide state={state} run={run} background={background} notice={setupNotice} pending={setupPending}/>}
        </Tabs.Content>
      </Tabs.Root>
    </DialogContent>
  </Dialog>;
}

type WebTool='matting'|'cadence';

/** A tool that runs in its own window and is updated apart from Studio: its version and a manual update check. */
function ToolSection({name,tool,background,pending,issue}:{name:WebTool;tool?:MattingStatus;background:Invoke;pending:boolean;issue?:Issue}) {
  const {t,locale}=useI18n();
  if(!tool)return null;
  const checking=pending||tool.checking;
  const error=issue??(tool.error?{key:tool.error}:undefined);
  const checked=tool.checked_at?new Date(tool.checked_at*1000).toLocaleString(locale):null;
  return <section aria-label={t(`${name}.windowTitle`)}><div className="eyebrow">{t(name==='matting'?'matte.title':'cadence.title')}</div>
    <h3>{t(`${name}.windowTitle`)} <Badge variant="secondary">{tool.version?`v${tool.version}`:t('settings.notInstalled')}</Badge></h3>
    <p>{t('matting.description')}</p>
    {tool.origin&&<p>{t(`matting.origin.${tool.origin}`)}</p>}
    {checked&&!error&&!checking&&<p role="status">{t('matting.checked',{time:checked,version:tool.latest??tool.version??'—'})}</p>}
    {error&&!checking&&<p className="notice">{translate(t,error)}</p>}
    <div className="inline wrap"><Button variant="outline" disabled={checking}
      onClick={()=>void background(`${name}.update`)}>{t(checking?'matting.checking':'matting.check')}</Button></div>
  </section>;
}
