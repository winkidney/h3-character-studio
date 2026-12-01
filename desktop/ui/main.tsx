import {useCallback, useEffect, useState} from 'react';
import {createRoot} from 'react-dom/client';
import {ArrowUpRightIcon, FolderOpenIcon, ListOrderedIcon, PlusIcon, Settings2Icon, XIcon} from 'lucide-react';
import {Alert, AlertDescription, AlertTitle} from '@/components/ui/alert';
import {Button} from '@/components/ui/button';
import {Card} from '@/components/ui/card';
import logo from '../branding/copper-courier.png';
import sample from '../../examples/desktop/masters/S.png';
import {Canvas} from './canvas';
import {Inspector} from './inspector';
import {Language, templateTitle, translate, useI18n, type Issue, type Preferences} from './i18n';
import {Preview} from './preview';
import {Queue} from './queue';
import {Settings} from './settings';
import {stages, type Invoke, type NodeId, type State} from './types';
import './studio.css';

function useDark(preference: Preferences['theme']) {
  const [systemDark,setSystemDark] = useState(()=>matchMedia('(prefers-color-scheme: dark)').matches);
  useEffect(()=>{
    const query=matchMedia('(prefers-color-scheme: dark)');
    const read=()=>setSystemDark(query.matches);
    read();
    query.addEventListener('change',read);
    return ()=>query.removeEventListener('change',read);
  },[]);
  const dark=preference==='dark'||(preference==='system'&&systemDark);
  useEffect(()=>{document.documentElement.classList.toggle('dark',dark);},[dark]);
  return dark;
}

function Desktop({initial}: {initial: Preferences}) {
  const [preferences,setPreferences]=useState(initial);
  const [preferenceError,setPreferenceError]=useState(false);
  const dark=useDark(preferences.theme);
  useEffect(()=>{document.documentElement.lang=preferences.locale;},[preferences.locale]);
  const updatePreferences=async(change:Partial<Preferences>)=>{
    try {
      setPreferences(await window.studio.preferences(change));
      setPreferenceError(false);
    } catch {setPreferenceError(true);}
  };
  return <Language locale={preferences.locale}><App preferences={preferences} updatePreferences={updatePreferences}
    preferenceError={preferenceError} dismissPreferenceError={()=>setPreferenceError(false)} dark={dark}/></Language>;
}

function App({preferences,updatePreferences,preferenceError,dismissPreferenceError,dark}: {preferences:Preferences;
  updatePreferences:(change:Partial<Preferences>)=>void;preferenceError:boolean;dismissPreferenceError:()=>void;dark:boolean}) {
  const {t,locale}=useI18n();
  const [state,setState]=useState<State>();
  const [notice,setNotice]=useState<{error:boolean;issue:Issue}>();
  const [busy,setBusy]=useState(false);
  const [closing,setClosing]=useState(false);
  const [panel,setPanel]=useState<NodeId>('design');
  const [branch,setBranch]=useState('');
  const [picked,setPicked]=useState('');
  useEffect(()=>window.studio.onClosing(()=>setClosing(true)),[]);
  const showError=useCallback((issue:Issue)=>{
    if(issue.key!=='exit.wait')setNotice({error:true,issue});
  },[]);
  const refresh=useCallback(async()=>{
    try {
      const response=await window.studio.call('state');
      if(response.ok)setState(response.result);
      else showError(response.issue);
    } catch(error) {showError({key:'error.offline',detail:String(error)});}
  },[showError]);
  useEffect(()=>{void refresh();const timer=setInterval(refresh,1300);return()=>clearInterval(timer);},[refresh]);

  const project=state?.project||null;
  const run:Invoke=async(method,params={})=>{
    if(closing||(busy&&method!=='project.position'))return;
    const silent=method==='project.position';
    if(!silent){setBusy(true);setNotice(undefined);}
    try {
      const response=await window.studio.call<unknown>(method,{project:project?.id,locale,...params});
      if(!response.ok){showError(response.issue);return;}
      const value=response.result;
      if(silent)return value;
      if(method==='sprites.export')setNotice({error:false,issue:{key:'shell.saved',values:{path:String(value)}}});
      if(value&&typeof value==='object'&&'templates' in value)setState(value as State);
      else await refresh();
      return value;
    } catch(error){showError({key:'error.operation',detail:String(error)});}
    finally{if(!silent)setBusy(false);}
  };
  const setStage=(id:NodeId)=>{setPanel(id);setBranch('');};
  const pickProject=async(kind:'new'|'open')=>{
    const [path]=await window.studio.choose('folder');
    if(path){setStage('design');await run('project.'+kind,{path});}
  };
  const recent=state?.recent||[];
  const activeCount=project?.jobs.filter(j=>['queued','running','reconcile','cancelling','unknown'].includes(j.state)).length||0;
  const alert=preferenceError?{error:true,issue:{key:'error.preferences'}}:notice;

  return <div className="shell" aria-busy={busy||closing}>
    <header className="topbar">
      <div className="brand"><img src={logo} className="logo" width={32} height={32} alt=""/>
        <div>H3 Character Studio<small>{t('shell.tagline')}</small></div>
      </div>
      <div className="project-title" title={project?.name}>{project?.name||t('shell.start')}</div>
      <nav className="top-actions" aria-label={t('shell.nav')}>
        <Button variant="outline" onClick={()=>void pickProject('new')}><PlusIcon/>{t('shell.new')}</Button>
        <Button variant="outline" onClick={()=>void pickProject('open')}><FolderOpenIcon/>{t('shell.open')}</Button>
        <Queue state={state} project={project} run={run} trigger={<Button variant="outline" className={activeCount?'queue-live':''}>
          <ListOrderedIcon/>{t('shell.queue')}<output>{activeCount}</output>
        </Button>}/>
        <Settings preferences={preferences} setPreferences={updatePreferences} state={state} run={run}
          trigger={<Button variant="outline"><Settings2Icon/>{t('shell.settings')}</Button>}/>
      </nav>
    </header>
    {alert&&<Alert className="banner" variant={alert.error?'destructive':'default'} role={alert.error?'alert':'status'}>
      <AlertTitle>{translate(t,alert.issue)}</AlertTitle>
      {'detail' in alert.issue&&alert.issue.detail&&<AlertDescription><details className="diagnostics">
        <summary>{t('error.details')}</summary><p>{alert.issue.detail}</p></details></AlertDescription>}
      <Button size="icon-sm" variant="ghost" aria-label={t('shell.dismiss')} onClick={()=>{
        setNotice(undefined);dismissPreferenceError();
      }}><XIcon/></Button>
    </Alert>}
    {!project ? <main className="welcome">
      <div className="welcome-content">
        <div className="eyebrow">{t('welcome.eyebrow')}</div>
        <h1>{t('welcome.line1')}<br/>{t('welcome.line2')}</h1><p>{t('welcome.description')}</p>
        <div className="welcome-actions"><Button onClick={()=>void run('project.sample')}>{t('welcome.sample')}<ArrowUpRightIcon/></Button>
          <Button variant="outline" onClick={()=>void pickProject('new')}>{t('welcome.create')}</Button></div>
        {recent.length>0&&<div className="recent"><div className="eyebrow">{t('welcome.recent')}</div>
          {recent.map(path=><Button variant="ghost" key={path} title={path} onClick={()=>void run('project.open',{path})}>
            {path.split(/[\\/]/).at(-1)}<ArrowUpRightIcon/>
          </Button>)}</div>}
      </div>
      <Card className="welcome-art"><div className="checker"><img src={sample} alt={t('welcome.sampleName')}/></div>
        <div className="inline spread"><strong>{t('welcome.sampleName')}</strong><span className="eyebrow">{t('welcome.sampleClips')}</span></div>
      </Card>
    </main>:<main className="desk" data-stage={panel}>
      <aside className="library"><div className="eyebrow">{t('library.eyebrow')}</div><h2>{t('library.title')}</h2>
        <div className="shelf-caption">{t('library.workflow')}</div>{stages.map((id,i)=><Button variant="ghost" key={id}
          className="nav-item" aria-current={panel===id?'step':undefined} onClick={()=>setStage(id)}>
          <small>{String(i+1).padStart(2,'0')}</small>{t(`stage.${id}`)}</Button>)}
        <div className="shelf-caption">{t('library.templates')}</div>
        {[...(state?.templates||[]),...project.saved_templates].map((entry,i)=>{
          const title=templateTitle(t,entry,i<(state?.templates.length??0));
          return <Button variant="ghost" key={entry.id} className="template" onClick={async()=>{
            if(await run('project.template',{id:entry.id}))setStage('design');
          }}><span className="swatch" aria-hidden="true">{title.slice(0,1)}</span><span>{title}</span></Button>;
        })}
        <div className="shelf-caption">{t('library.assets')}</div>
        <p className="library-detail">{t('library.counts',{images:project.images.length,sources:project.sources.length})}</p>
        <Button variant="outline" onClick={()=>void run('project.sample')}>{t('welcome.sample')}</Button>
      </aside>
      <div className="canvas-column"><Canvas key={project.id+project.branches.length} project={project} dark={dark} selected={panel} branch={branch}
        select={id=>{if(stages.includes(id as NodeId))setStage(id as NodeId);else{setPanel('actions');setBranch(id);}}} run={run}/>
        <Preview key={project.id} project={project} picked={picked} onPick={setPicked}/></div>
      {state&&<Inspector key={project.id} project={project} panel={panel} branchId={branch} chooseBranch={setBranch}
        run={run} state={state} onStage={setStage} onPick={setPicked}/>}
    </main>}
    {closing&&<div className="exit-screen" role="status">{t('exit.wait')}</div>}
  </div>;
}

async function start() {
  const initial = await window.studio.preferences().catch(():Preferences=>({theme:'system',locale:'en'}));
  document.documentElement.lang=initial.locale;
  document.documentElement.classList.toggle('dark',initial.theme==='dark'||(initial.theme==='system'&&matchMedia('(prefers-color-scheme: dark)').matches));
  createRoot(document.getElementById('root')!).render(<Desktop initial={initial}/>);
}

void start();
