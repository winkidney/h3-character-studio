import {useCallback, useEffect, useRef, useState} from 'react';
import {createRoot} from 'react-dom/client';
import {ArrowRightIcon, FolderOpenIcon, ListOrderedIcon, PlusIcon, SaveIcon, Settings2Icon, XIcon} from 'lucide-react';
import {Alert, AlertDescription, AlertTitle} from '@/components/ui/alert';
import {Button} from '@/components/ui/button';
import {Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle} from '@/components/ui/dialog';
import logo from '../branding/copper-courier.png';
import {Canvas} from './canvas';
import {History} from './history';
import {InputEditor, Inputs} from './inputs';
import {ExportEditor, PixelEditor} from './inspector';
import {Language, translate, useI18n, type Issue, type Preferences} from './i18n';
import {MotionEditor} from './motion-editor';
import {Queue} from './queue';
import {Settings} from './settings';
import {presetAsset, stages, type ActionNode, type Direction, type EditableRecipe, type Invoke, type NodeId,
  type PixelSettings, type State, type Workspace} from './types';
import './studio.css';

function useDark(preference:Preferences['theme']) {
  const [systemDark,setSystemDark]=useState(()=>matchMedia('(prefers-color-scheme: dark)').matches);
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

function Desktop({initial}:{initial:Preferences}) {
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

const uid=()=> 'r-'+crypto.randomUUID().replaceAll('-','');

function App({preferences,updatePreferences,preferenceError,dismissPreferenceError,dark}:{
  preferences:Preferences;updatePreferences:(change:Partial<Preferences>)=>void;
  preferenceError:boolean;dismissPreferenceError:()=>void;dark:boolean;
}) {
  const {t,locale}=useI18n();
  const [state,setState]=useState<State>();
  const [notice,setNotice]=useState<{error:boolean;issue:Issue}>();
  const [busy,setBusy]=useState(false);
  const [closing,setClosing]=useState(false);
  const [nodeId,selectNode]=useState('design');
  const [picked,pick]=useState('');
  const [direction,setDirection]=useState<Direction>('S');
  const [pixelSource,setPixelSource]=useState('');
  const [draft,setDraft]=useState<Workspace|null>(null);
  const [exportSelection,setExportSelection]=useState(0);
  const [projectDialog,setProjectDialog]=useState<'new'|'open'>();
  const currentCommand=useRef(false);
  const epoch=useRef(0);
  useEffect(()=>window.studio.onClosing(()=>setClosing(true)),[]);
  const showError=useCallback((issue:Issue)=>{
    if(issue.key!=='exit.wait')setNotice({error:true,issue});
  },[setNotice]);
  const refresh=useCallback(async()=>{
    if(currentCommand.current)return;
    const token=++epoch.current;
    try {
      const response=await window.studio.call('state');
      if(token!==epoch.current)return;
      if(response.ok)setState(response.result);
      else showError(response.issue);
    } catch(error) {if(token===epoch.current)showError({key:'error.offline',detail:String(error)});}
  },[showError]);
  useEffect(()=>{void refresh();const timer=setInterval(refresh,1300);return()=>clearInterval(timer);},[refresh]);
  const project=state?.project??null;
  const workspace=draft??(project?{name:project.name,action_nodes:project.action_nodes,pixel_draft:project.pixel_draft}:null);
  const actions=workspace?.action_nodes??[];
  const action=actions.find(a=>a.id===nodeId)??actions[0];
  const panel:NodeId=stages.includes(nodeId as NodeId)?nodeId as NodeId:'actions';
  useEffect(()=>{
    selectNode('design');pick('');setPixelSource('');setDirection('S');setDraft(null);
  },[project?.id,project?.root]);
  useEffect(()=>{
    window.studio.pendingEdits(draft&&project?{...draft,project:project.id}:null);
  },[draft,project?.id]);
  useEffect(()=>window.studio.onSavedOnClose(()=>{setDraft(null);void refresh();}),[refresh]);

  const run:Invoke=async(method,params={})=>{
    const silent=method==='project.position';
    if(closing||(currentCommand.current&&!silent))return;
    if(!silent){currentCommand.current=true;++epoch.current;setBusy(true);setNotice(undefined);}
    try {
      const response=await window.studio.call<unknown>(method,{project:project?.id,locale,...params});
      if(!response.ok){if(!silent)showError(response.issue);return;}
      const value=response.result;
      if(silent)return value;
      if(value&&typeof value==='object'&&'presets' in value)setState(value as State);
      else {
        const updated=await window.studio.call('state');
        if(updated.ok)setState(updated.result);
      }
      if(method==='sprites.export')setNotice({error:false,issue:{key:'shell.saved',values:{path:String(value)}}});
      return value;
    } catch(error){if(!silent)showError({key:'error.operation',detail:String(error)});}
    finally{if(!silent){currentCommand.current=false;setBusy(false);}}
  };

  const save=async()=>{
    if(!draft)return true;
    if(await run('project.save',draft)){setDraft(current=>current===draft?null:current);return true;}
    return false;
  };
  useEffect(()=>{
    const control=(event:KeyboardEvent)=>{
      if((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==='s'){
        event.preventDefault();
        if(draft)void save();
      }
    };
    window.addEventListener('keydown',control);
    return()=>window.removeEventListener('keydown',control);
  });
  const changeProject=async(method:string,params:Record<string,unknown>={})=>{
    if(draft){
      const choice=await window.studio.confirmEdits();
      if(choice==='cancel'||choice==='save'&&!await save())return;
    }
    if(await run(method,params)){setDraft(null);setProjectDialog(undefined);}
  };
  const pickProject=async(kind:'new'|'open',preset?:string)=>{
    const [path]=await window.studio.choose('folder');
    if(path)await changeProject('project.'+kind,{path,...(preset?{preset}:{})});
  };
  const change=(edit:Partial<Workspace>)=>{if(workspace)setDraft({...workspace,...edit});};
  const editAction=(node:ActionNode)=>change({action_nodes:actions.map(a=>a.id===node.id?node:a)});
  const addAction=(copy?:ActionNode)=>{
    if(!state||actions.length>=32)return;
    const {direction:_,view_id:__,...defaults}=state.h3_options.defaults;
    const node:ActionNode=copy?{...copy,id:uid(),name:t('action.copyName',{name:copy.name}).slice(0,80)}:
      {id:uid(),name:t('action.newName'),directions:[direction],common:{...defaults,action:'custom'},
        loop:true,use_identity:true,overrides:{}};
    change({action_nodes:[...actions,node]});selectNode(node.id);
  };
  const fromRecipe=(recipe:EditableRecipe)=>{
    if(actions.length>=32)return;
    const {direction,view_id,...common}=recipe.draft;
    const node:ActionNode={id:uid(),name:recipe.name,directions:[direction],common,loop:recipe.loop,
      use_identity:!!common.identity_id,overrides:view_id?{[direction]:{view_id}}:{}};
    change({action_nodes:[...actions,node]});selectNode(node.id);setDirection(direction);
    if(recipe.omitted_guides)setNotice({error:false,issue:{key:'h3.guidesOmitted',values:{count:recipe.omitted_guides}}});
  };
  const queue=async(rows:{id:string;directions?:Direction[]}[])=>{
    if(workspace&&await run('h3.enqueueNodes',{workspace,actions:rows}))setDraft(current=>current===draft?null:current);
  };
  const inspect=(id:string)=>{
    selectNode(id);
    if(id==='pixel'){
      const source=picked.startsWith('source:')?picked.slice(7):project?.renders.find(r=>r.id===picked)?.source;
      if(source)setPixelSource(source);
    }
  };
  const goToPixels=(id:string)=>{setPixelSource(id);pick('source:'+id);selectNode('pixel');};
  const goToExport=(id:string)=>{pick(id);setExportSelection(n=>n+1);selectNode('export');};
  const editPixel=(id:string,settings:PixelSettings)=>workspace&&change({pixel_draft:{...workspace.pixel_draft,[id]:settings}});
  const activeCount=project?.jobs.filter(j=>['queued','running','reconcile','cancelling','unknown'].includes(j.state)).length??0;
  const alert=preferenceError?{error:true,issue:{key:'error.preferences'}}:notice;
  const presets=<div className="preset-gallery" aria-label={t('welcome.presets')}>
    {(state?.presets??[]).map(preset=><button type="button" className="preset-card" key={preset.id} disabled={busy}
      onClick={()=>void pickProject('new',preset.id)}>
      <span className="preset-art"><img src={presetAsset(preset.id,'S')} alt=""/></span>
      <span className="preset-footer"><span><strong>{preset.name[locale]}</strong><small>{t('welcome.presetSummary')}</small></span><ArrowRightIcon/></span>
    </button>)}
  </div>;
  const recent=state?.recent.map(path=><Button variant="ghost" key={path} title={path} onClick={()=>void changeProject('project.open',{path})}>
    <FolderOpenIcon/>{path.split(/[\\/]/).at(-1)}</Button>);

  return <div className="shell" aria-busy={busy||closing}>
    <header className="topbar">
      <div className="brand"><img src={logo} className="logo" width={30} height={30} alt=""/>
        <div>H3 Character Studio<small>{t('shell.tagline')}</small></div>
      </div>
      <div className="project-title" title={workspace?.name}>{workspace?.name||t('shell.start')}
        {draft&&<span className="unsaved-mark" title={t('edit.unsaved')}>●</span>}</div>
      <nav className="top-actions" aria-label={t('shell.nav')}>
        <Button variant="ghost" size="sm" onClick={()=>setProjectDialog('new')}><PlusIcon/>{t('shell.new')}</Button>
        <Button variant="ghost" size="sm" onClick={()=>state?.recent.length?setProjectDialog('open'):void pickProject('open')}><FolderOpenIcon/>{t('shell.open')}</Button>
        {project&&<Button variant="outline" size="sm" disabled={!draft||busy} onClick={()=>void save()} title="Ctrl+S"><SaveIcon/>{t('edit.save')}</Button>}
        <Queue state={state} project={project} run={run} trigger={<Button variant="outline" size="sm" className={activeCount?'queue-live':''}>
          <ListOrderedIcon/>{t('shell.queue')}<output>{activeCount}</output>
        </Button>}/>
        <Settings preferences={preferences} setPreferences={updatePreferences} state={state} run={run}
          trigger={<Button variant="outline" size="sm"><Settings2Icon/>{t('shell.settings')}</Button>}/>
      </nav>
    </header>
    {alert&&<Alert className="banner" variant={alert.error?'destructive':'default'} role={alert.error?'alert':'status'}>
      <AlertTitle>{translate(t,alert.issue)}</AlertTitle>
      {'detail' in alert.issue&&alert.issue.detail&&<AlertDescription><details className="diagnostics">
        <summary>{t('error.details')}</summary><p>{alert.issue.detail}</p></details></AlertDescription>}
      <Button size="icon-sm" variant="ghost" aria-label={t('shell.dismiss')} onClick={()=>{setNotice(undefined);dismissPreferenceError();}}><XIcon/></Button>
    </Alert>}
    {!project||!workspace?<main className="welcome">
      <header className="welcome-heading"><div className="eyebrow">{t('welcome.eyebrow')}</div>
        <h1>{t('welcome.heading')}</h1><p>{t('welcome.simpleDescription')}</p></header>
      {presets}
      <div className="welcome-actions">
        <Button onClick={()=>void pickProject('new')}><PlusIcon/>{t('welcome.blank')}</Button>
        <Button variant="outline" onClick={()=>void pickProject('open')}><FolderOpenIcon/>{t('shell.open')}</Button>
        <Button variant="ghost" onClick={()=>void changeProject('project.sample')}>{t('welcome.sample')}</Button>
      </div>
      {!!state?.recent.length&&<section className="recent"><h2>{t('welcome.recent')}</h2>
        {recent}
      </section>}
    </main>:<main className="desk">
      <Inputs project={project} direction={direction} select={d=>{if(d)setDirection(d);selectNode('design');}}/>
      <div className="canvas-column" key={project.root+project.id}>
        <Canvas project={project} actions={actions} dark={dark} selected={nodeId} select={inspect} add={()=>addAction()} run={run}/>
        <History project={project} picked={picked} onPick={pick} run={run} onRecipe={fromRecipe}
          onProcess={goToPixels} onExport={goToExport} nativeReady={Boolean(state?.pack.ready&&state.models.ready)}/>
      </div>
      <aside className="inspector" aria-label={t('workbench.inspector')}>
        <div className="eyebrow">{t('workbench.inspector')}</div><h2>{t(`stage.${panel}`)}</h2>
        {panel==='design'&&<InputEditor project={project} direction={direction} name={workspace.name} onName={name=>change({name})} run={run}/>}
        {panel==='actions'&&state&&<MotionEditor key={action?.id} node={action} actions={actions} select={selectNode} onChange={editAction}
          onAdd={addAction} onRemove={id=>{change({action_nodes:actions.filter(a=>a.id!==id)});selectNode('actions');}} onQueue={rows=>void queue(rows)}
          project={project} state={state} direction={direction} onDirection={setDirection} run={run}/>}
        {panel==='pixel'&&state&&<PixelEditor key={project.id} project={project} state={state} sourceId={pixelSource}
          onSource={id=>{setPixelSource(id);pick('source:'+id);}} pixel={workspace.pixel_draft} onEdit={editPixel} run={run}/>}
        {panel==='export'&&<ExportEditor key={project.id+exportSelection} project={project} picked={picked} onPick={pick} run={run}/>}
      </aside>
    </main>}
    <Dialog open={!!projectDialog} onOpenChange={on=>{if(!on)setProjectDialog(undefined);}}>
      {projectDialog&&<DialogContent className={projectDialog==='new'?'preset-dialog':'recent-dialog'}>
        <DialogHeader><DialogTitle>{t(projectDialog==='new'?'shell.new':'shell.open')}</DialogTitle>
          <DialogDescription>{t(projectDialog==='new'?'welcome.simpleDescription':'welcome.recent')}</DialogDescription></DialogHeader>
        {projectDialog==='new'?<>{presets}<Button variant="outline" onClick={()=>void pickProject('new')}>{t('welcome.blank')}</Button></>:
          <><div className="recent">{recent}</div><Button variant="outline" onClick={()=>void pickProject('open')}><FolderOpenIcon/>{t('edit.browse')}</Button></>}
      </DialogContent>}
    </Dialog>
    {closing&&<div className="exit-screen" role="status">{t('exit.wait')}</div>}
  </div>;
}

async function start() {
  const initial=await window.studio.preferences().catch(():Preferences=>({theme:'system',locale:'en'}));
  document.documentElement.lang=initial.locale;
  document.documentElement.classList.toggle('dark',initial.theme==='dark'||(initial.theme==='system'&&matchMedia('(prefers-color-scheme: dark)').matches));
  createRoot(document.getElementById('root')!).render(<Desktop initial={initial}/>);
}
void start();
