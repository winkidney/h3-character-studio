import {useCallback, useEffect, useRef, useState} from 'react';
import {createRoot} from 'react-dom/client';
import {BookmarkPlusIcon, ChevronDownIcon, FileArchiveIcon, FolderOpenIcon, PackageIcon, PlusIcon, SaveIcon, Settings2Icon, XIcon} from 'lucide-react';
import {Alert, AlertDescription, AlertTitle} from '@/components/ui/alert';
import {NativeSelect} from '@/components/ui/native-select';
import {Button} from '@/components/ui/button';
import {DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger} from '@/components/ui/dropdown-menu';
import {Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle} from '@/components/ui/dialog';
import {BrandLockup} from './brand';
import {AboutDialog} from './about-dialog';
import {CartridgeLoading} from './cartridge-loading';
import {canvasDraft} from './canvas-model';
import {Language, translate, useI18n, type Issue, type Preferences} from './i18n';
import {IssueText} from './issue';
import {TaskCounter} from './queue';
import {H3Status, Settings} from './settings';
import {formatBytes} from './setup-guide';
import {Workbench} from './workbench';
import {StartCards} from './onboarding';
import {LibraryGallery, SaveCaseDialog, ShareDialog, type CaseActions} from './project-library';
import {preferredExportOptions} from './finishing';
import {PreviewBackgroundProvider} from './preview-background';
import {UpdateBanner, useUpdateCheck} from './update-notice';
import type {Invoke, LibraryVersion, MotionSubmission, SetupNotice, State, Workspace} from './types';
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
  const dark=preference==='dark'||preference==='slassgear'||(preference==='system'&&systemDark);
  useEffect(()=>{
    document.documentElement.classList.toggle('dark',dark);
    if(preference==='slassgear')document.documentElement.dataset.theme='slassgear';
    else delete document.documentElement.dataset.theme;
  },[dark,preference]);
  return dark;
}

function Desktop({initial}:{initial:Preferences}) {
  const [preferences,setPreferences]=useState(initial);
  const [preferenceError,setPreferenceError]=useState(false);
  const dark=useDark(preferences.theme);
  useEffect(()=>{
    document.documentElement.lang=preferences.locale;
    document.title=preferences.locale==='zh-CN'?'Rift Frame — SG-01 像素角色工坊':'Rift Frame';
  },[preferences.locale]);
  useEffect(()=>{document.documentElement.dataset.previewBg=preferences.previewBackground;},[preferences.previewBackground]);
  const updatePreferences=async(change:Partial<Preferences>)=>{
    try {
      setPreferences(await window.studio.preferences(change));
      setPreferenceError(false);
    } catch {setPreferenceError(true);}
  };
  return <Language locale={preferences.locale}><PreviewBackgroundProvider value={{value:preferences.previewBackground,
    set:previewBackground=>void updatePreferences({previewBackground})}}><App preferences={preferences} updatePreferences={updatePreferences}
    preferenceError={preferenceError} dismissPreferenceError={()=>setPreferenceError(false)} dark={dark}/></PreviewBackgroundProvider></Language>;
}

type Feedback = SetupNotice & {scope?:'setup'|'matting'|'cadence'|'library';reveal?:string};

function App({preferences,updatePreferences,preferenceError,dismissPreferenceError,dark}:{
  preferences:Preferences;updatePreferences:(change:Partial<Preferences>)=>void;
  preferenceError:boolean;dismissPreferenceError:()=>void;dark:boolean;
}) {
  const {t,locale}=useI18n();
  const [state,setState]=useState<State>();
  const releaseCheck=useUpdateCheck(preferences.updateCheck);
  const [notice,setNotice]=useState<Feedback>();
  const [busy,setBusy]=useState(false);
  const [closing,setClosing]=useState(false);
  const [edits,setEdits]=useState<{key:string;value:Workspace}>();
  const [tasks,setTasks]=useState(false);
  const [template,setTemplate]=useState<'recommended'|'basic'|'original'>('recommended');
  const [projectDialog,setProjectDialog]=useState<'new'|'open'>();
  const [shareOpen,setShareOpen]=useState<'export'|'case'>();
  const sharing=useRef(false);
  const [libraryPending,setLibraryPending]=useState(false);
  const libraryFlight=useRef(false);
  const [settingsSection,setSettingsSection]=useState<'appearance'|'h3'>();
  const [aboutOpen,setAboutOpen]=useState(false);
  const [pendingBackground,setPendingBackground]=useState({setup:false,matting:false,cadence:false});
  const activeBackground=useRef(pendingBackground);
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
  useEffect(()=>{void window.studio.call('library.refresh').then(()=>refresh()).catch(()=>undefined);},[refresh]);
  const project=state?.project??null;
  const key=project?project.root+'\x00'+project.id:'';
  const draft=edits?.key===key?edits.value:undefined;
  const base=project?{name:project.name,action_nodes:project.action_nodes,global_prompt:project.global_prompt,pixel_draft:project.pixel_draft,
    canvas_draft:canvasDraft(project.canvas_draft)}:null;
  const workspace=draft??base;
  const update=(edit:(previous:Workspace)=>Workspace)=>{
    if(base)setEdits(current=>({key,value:edit(current?.key===key?current.value:base)}));
  };
  useEffect(()=>setTasks(false),[key]);
  useEffect(()=>{
    window.studio.pendingEdits(draft&&project?{...draft,project:project.id}:null);
  },[draft,project?.id]);
  useEffect(()=>window.studio.onSavedOnClose(()=>{setEdits(undefined);void refresh();}),[refresh]);

  const run:Invoke=async(method,params={},options={})=>{
    const silent=method==='project.position';
    const setupControl=['models.select','runtime.select','runtime.auto','h3.check','engine.select'].includes(method);
    const failed=(issue:Issue)=>{
      if(options.raise)throw issue;
      if(issue.key==='exit.wait')return;
      if(setupControl)setNotice({error:true,issue,scope:'setup'});
      else showError(issue);
    };
    if(closing||(currentCommand.current&&!silent)){
      if(options.raise)throw {key:'error.busy'} satisfies Issue;
      return;
    }
    if(!silent){currentCommand.current=true;++epoch.current;setBusy(true);setNotice(undefined);}
    try {
      const response=await window.studio.call<unknown>(method,{project:project?.id,locale,...params});
      if(!response.ok){if(!silent)failed(response.issue);return;}
      const value=response.result;
      if(silent)return value;
      if(value&&typeof value==='object'&&'presets' in value)setState(value as State);
      else {
        const updated=await window.studio.call('state');
        if(updated.ok)setState(updated.result);
      }
      if(method==='sprites.export')setNotice({error:false,issue:{key:'shell.saved',values:{path:String(value)}}});
      if((method==='source.matte_export'||method==='cadence.export')&&value&&typeof value==='object'){
        const {zip}=value as {zip:string};
        setNotice({error:false,issue:{key:method==='cadence.export'?'cadence.exported':'matte.exported',values:{path:zip}},reveal:zip});
      }
      if(method==='take.delete'&&value&&typeof value==='object'&&'deleted' in value){
        const {bytes,left}=value.deleted as {bytes:number;left:number};
        setNotice({error:left>0,issue:left?{key:'delete.left',values:{count:left}}:{key:'delete.done',values:{size:formatBytes(bytes)}}});
      }
      if(method==='source.matte_import')setNotice({error:false,issue:{key:'matte.imported'}});
      if(method==='post.save'&&value&&typeof value==='object'&&'project' in value){
        const post=(value as State).project?.postprocess;
        setNotice({error:false,issue:post?.enabled?{key:'post.applied',values:{count:post.output?.length??0}}:{key:'post.turnedOff'}});
      }
      return value;
    } catch(error){
      // A worker issue already raised for the caller passes through as it is.
      if(options.raise&&error&&typeof error==='object'&&'key' in error)throw error;
      if(!silent)failed({key:'error.operation',detail:String(error)});
    }
    finally{if(!silent){currentCommand.current=false;setBusy(false);}}
  };

  // Setup can run for hours. It must not hold the command lock, or state polling (progress) and Cancel stop working.
  const background:Invoke=async(method,params={})=>{
    if(closing)return;
    const preparesH3=method==='bundle.install'||method==='h3.prepare'||method==='pack.install'||method==='tela.install';
    const pendingKind=preparesH3?'setup':method==='matting.update'?'matting':method==='cadence.update'?'cadence':undefined;
    if(pendingKind&&activeBackground.current[pendingKind])return;
    const markPending=(active:boolean)=>{
      if(!pendingKind)return;
      activeBackground.current={...activeBackground.current,[pendingKind]:active};
      setPendingBackground(activeBackground.current);
    };
    markPending(true);
    const scope=pendingKind??(method==='bundle.inspect'||method==='setup.sources'?'setup':
      method.startsWith('library.')?'library':undefined);
    setNotice(previous=>previous?.scope===scope?undefined:previous);
    // Settings and the page banner share the same feedback, including dismissal.
    const report=(feedback:SetupNotice)=>setNotice({...feedback,scope});
    try {
      const response=await window.studio.call<unknown>(method,{locale,...params});
      if(!response.ok){
        if(response.issue.key!=='exit.wait')report({error:!['setup.cancelled','library.cancelled'].includes(response.issue.key),issue:response.issue});
        return;
      }
      const value=response.result;
      if(preparesH3){
        const warning=method==='bundle.install'?(value as {warning?:Issue}|null)?.warning:undefined;
        report({error:false,issue:{key:method==='bundle.install'?'bundle.imported':'setup.resourcesPrepared'},warning});
      }
      if(method==='sprites.export'&&value&&typeof value==='object'){
        const {folder,zip}=value as {folder:string;zip:string|null};
        setNotice({error:false,issue:{key:'shell.saved',values:{path:zip??folder}},reveal:zip??folder});
      }
      if(method==='library.export'&&typeof value==='string'){
        setNotice({error:false,scope:'library',issue:{key:'library.saved',values:{path:value}},reveal:value});
      }
      if(method==='library.save'||method==='library.import'){
        setNotice({error:false,scope:'library',issue:{key:method==='library.save'?'library.caseKept':'library.caseAdded'}});
      }
      return value??true;
    } catch(error){report({error:true,issue:{key:'error.operation',detail:String(error)}});}
    finally{
      // A background reply can contain a snapshot taken before the latest poll.
      // Only a fresh state read may update the renderer after these commands.
      if(method!=='bundle.inspect')await refresh();
      markPending(false);
    }
  };
  const libraryOperation:Invoke=async(method,params)=>{
    if(libraryFlight.current||closing)return;
    libraryFlight.current=true;
    setLibraryPending(true);
    try {return await background(method,params);}
    finally {libraryFlight.current=false;setLibraryPending(false);}
  };

  const save=async()=>{
    if(!draft)return true;
    if(await run('project.save',draft)){setEdits(current=>current?.value===draft?undefined:current);return true;}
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
    const perform=method==='library.open'?libraryOperation:run;
    if(await perform(method,params)){setEdits(undefined);setProjectDialog(undefined);}
  };
  const openLibrary=async(row:LibraryVersion, mode:'template'|'example')=>{
    const [path]=mode==='template'?await window.studio.choose('folder'):[];
    if(mode==='template'&&!path)return;
    const basic=template==='basic'||(template==='recommended'&&!row.authored);
    await changeProject('library.open',{id:row.id,revision:row.revision,mode,path,basic});
  };
  const cases:CaseActions={
    open:async(row,mode)=>{
      const [path]=mode==='template'?await window.studio.choose('folder'):[];
      if(mode==='template'&&!path)return;
      await changeProject('library.open',{id:row.id,mine:true,mode,path,basic:template==='basic'});
    },
    import:async()=>{
      const [path]=await window.studio.choose('share');
      return !!path&&!!await libraryOperation('library.import',{path});
    },
    rename:async(row,name,summary)=>{await run('library.update',{id:row.id,name,summary},{raise:true});},
    remove:row=>{
      if(window.confirm(t('library.removeConfirm',{name:row.name[locale]})))void run('library.remove',{id:row.id});
    },
  };
  const pickProject=async(kind:'new'|'open',preset?:string)=>{
    const [path]=await window.studio.choose('folder');
    const authored=state?.presets.find(p=>p.id===preset)?.authored_default;
    const basic=template==='basic'||(template==='recommended'&&!authored);
    if(path)await changeProject('project.'+kind,{path,...(preset?{preset}:{}),...(kind==='new'&&basic?{template:'basic'}:{})});
  };
  const queue=async(rows:MotionSubmission[])=>{
    if(workspace&&await run('h3.enqueueNodes',{workspace,actions:rows}))setEdits(current=>current?.value===draft?undefined:current);
  };
  const saved=()=>setEdits(current=>current?.value===draft?undefined:current);
  const restart=async(ids:string[],value=workspace)=>{
    const result=await run('queue.restart',{ids,workspace:value}) as {dropped:string[]}|undefined;
    if(!result)return;
    saved();
    if(result.dropped.length)setNotice({error:false,issue:{key:'reference.dropped',values:{count:result.dropped.length}}});
  };
  const toggleTasks=()=>setTasks(value=>!value);
  const openH3Settings=()=>setSettingsSection('h3');
  const alert:Feedback|undefined=preferenceError?{error:true,issue:{key:'error.preferences'}}:
    settingsSection==='h3'&&notice?.scope==='setup'?undefined:notice;
  const templateMode=<label className="project-template">{t('welcome.motionTemplate')}
    <NativeSelect aria-label={t('welcome.motionTemplate')} value={template} onChange={e=>setTemplate(e.target.value as typeof template)}>
      <option value="recommended">{t('welcome.recommendedMotions')}</option>
      <option value="basic">{t('welcome.basicMotions')}</option>
      <option value="original">{t('welcome.authoredMotions')}</option>
    </NativeSelect>
  </label>;
  const gallery=<LibraryGallery state={state} busy={busy||libraryPending||closing} templateMode={templateMode}
    issue={notice?.scope==='library'&&notice.error?notice.issue:undefined}
    refresh={()=>void background('library.refresh',{force:true})} onOpen={(row,mode)=>void openLibrary(row,mode)}
    onNew={()=>void pickProject('new')} blank={template==='original'} cases={cases}/>;
  const recent=state?.recent.map(path=><Button variant="ghost" key={path} title={path} onClick={()=>void changeProject('project.open',{path})}>
    <FolderOpenIcon/>{path.split(/[\\/]/).at(-1)}</Button>);

  return <div className="shell" aria-busy={busy||libraryPending||closing}>
    <header className="topbar">
      <BrandLockup onOpenAbout={()=>setAboutOpen(true)} aboutLabel={t('about.open')}/>
      <div className="project-title" title={workspace?.name}>{workspace?.name||t('shell.start')}
        {draft&&<span className="unsaved-mark" title={t('edit.unsaved')}>●</span>}</div>
      <nav className="top-actions" aria-label={t('shell.nav')}>
        <Button variant="ghost" size="sm" disabled={libraryPending} title={libraryPending?t('library.busy'):undefined} onClick={()=>setProjectDialog('new')}><PlusIcon/>{t('shell.new')}</Button>
        <Button variant="ghost" size="sm" disabled={libraryPending} title={libraryPending?t('library.busy'):undefined} onClick={()=>state?.recent.length?setProjectDialog('open'):void pickProject('open')}><FolderOpenIcon/>{t('shell.open')}</Button>
        {project&&<Button variant="outline" size="sm" disabled={!draft||busy} onClick={()=>void save()} title={draft?'Ctrl+S':t('edit.noChanges')}><SaveIcon/>{t('edit.save')}</Button>}
        {project&&<DropdownMenu>
          <DropdownMenuTrigger asChild><Button variant="outline" size="sm" disabled={busy||libraryPending}
            title={libraryPending?t('library.busy'):undefined}><PackageIcon/>{t('library.share')}<ChevronDownIcon/></Button></DropdownMenuTrigger>
          {/* Both items open a dialog; giving focus back to the button would close it again. Escape still returns it. */}
          <DropdownMenuContent align="end" onCloseAutoFocus={event=>{if(sharing.current)event.preventDefault();sharing.current=false;}}>
            <DropdownMenuItem onSelect={()=>{sharing.current=true;setShareOpen('case');}}><BookmarkPlusIcon/>{t('library.saveCaseMenu')}</DropdownMenuItem>
            <DropdownMenuItem onSelect={()=>{sharing.current=true;setShareOpen('export');}}><FileArchiveIcon/>{t('library.exportMenu')}</DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>}
        {project&&<TaskCounter project={project} open={tasks} toggle={toggleTasks}/>}
        <H3Status state={state} setupPending={pendingBackground.setup} onOpen={openH3Settings}/>
        <Settings preferences={preferences} setPreferences={updatePreferences} state={state} run={run} background={background}
          setupNotice={notice?.scope==='setup'?notice:undefined} toolIssues={{matting:notice?.scope==='matting'?notice.issue:undefined,
            cadence:notice?.scope==='cadence'?notice.issue:undefined}}
          setupPending={pendingBackground.setup} toolPending={pendingBackground}
          section={settingsSection} onSectionChange={setSettingsSection} update={releaseCheck}
          trigger={<Button variant="outline" size="sm"><Settings2Icon/>{t('shell.settings')}</Button>}/>
      </nav>
    </header>
    <UpdateBanner info={releaseCheck.info} skipped={preferences.skippedUpdate} onSkip={skippedUpdate=>updatePreferences({skippedUpdate})}/>
    {alert&&<Alert className="banner" variant={alert.error?'destructive':'default'} role={alert.error?'alert':'status'}>
      <AlertTitle>{Array.isArray(alert.issue.values?.colors)?<IssueText issue={alert.issue} className="issue-title"/>:translate(t,alert.issue)}</AlertTitle>
      {(alert.warning||alert.issue.detail)&&<AlertDescription>
        {alert.warning&&<p>{translate(t,alert.warning)}</p>}
        {(alert.issue.detail||alert.warning?.detail)&&<details className="diagnostics">
          <summary>{t('error.details')}</summary><p>{alert.issue.detail??alert.warning?.detail}</p></details>}
      </AlertDescription>}
      {alert.reveal&&<Button size="sm" variant="outline" className="reveal" onClick={()=>void window.studio.reveal(alert.reveal!)}>
        <FolderOpenIcon/>{t('export.reveal')}</Button>}
      <Button size="icon-sm" variant="ghost" aria-label={t('shell.dismiss')} onClick={()=>{setNotice(undefined);dismissPreferenceError();}}><XIcon/></Button>
    </Alert>}
    {!state?<main className="boot-screen">
      <CartridgeLoading state={notice?.error?'failed':'loading'}
        label={t(notice?.error?'loading.workerFailed':'loading.workerStarting')}
        detail={notice?.error?translate(t,notice.issue):t('loading.workerHint')}/>
    </main>:!project||!workspace?<main className="welcome">
      <header className="welcome-heading"><div className="eyebrow">{t('welcome.eyebrow',{version:state?.release??''})}</div>
        <h1>{t('welcome.heading')}</h1><p>{t('start.description')}</p></header>
      <StartCards state={state} onSetup={openH3Settings}/>
      {gallery}
      <div className="welcome-actions">
        <Button variant="outline" onClick={()=>void pickProject('open')}><FolderOpenIcon/>{t('shell.open')}</Button>
      </div>
      {!!state?.recent.length&&<section className="recent"><h2>{t('welcome.recent')}</h2>
        {recent}
      </section>}
    </main>:state&&<Workbench key={key} project={project} state={state} workspace={workspace} update={update} queue={queue}
      run={run} background={background} busy={busy||libraryPending||closing} dark={dark} tasks={tasks} toggleTasks={toggleTasks} onPreset={()=>setProjectDialog('new')}
      onH3Settings={openH3Settings}
      onResetSample={()=>{if(window.confirm(t('guide.resetConfirm')))void changeProject('project.sample',{id:project.sample,reset:true});}}
      restart={restart} saved={saved} onOwnReferences={()=>setNotice({error:false,issue:{key:'reference.recipeOwn'}})}
      onGuides={count=>setNotice({error:false,issue:{key:'h3.guidesOmitted',values:{count}}})}/>}
    <Dialog open={!!projectDialog} onOpenChange={on=>{if(!on&&!libraryPending)setProjectDialog(undefined);}}>
      {/* Escape in a filled search box clears it (project-library.tsx); only then does it close the dialog. */}
      {projectDialog&&<DialogContent className={projectDialog==='new'?'preset-dialog':'recent-dialog'}
        onEscapeKeyDown={event=>{const field=event.target;if(field instanceof HTMLInputElement&&field.type==='search'&&field.value)event.preventDefault();}}>
        <DialogHeader><DialogTitle>{t(projectDialog==='new'?'shell.new':'shell.open')}</DialogTitle>
          <DialogDescription>{t(projectDialog==='new'?'welcome.simpleDescription':'welcome.recent')}</DialogDescription></DialogHeader>
        {projectDialog==='new'?gallery:
          <><div className="recent">{recent}</div><Button variant="outline" onClick={()=>void pickProject('open')}><FolderOpenIcon/>{t('edit.browse')}</Button></>}
      </DialogContent>}
    </Dialog>
    {shareOpen==='case'&&project&&<SaveCaseDialog key={project.id} project={project} state={state} pending={libraryPending}
      issue={notice?.scope==='library'&&notice.error?notice.issue:undefined} close={()=>setShareOpen(undefined)}
      save={async value=>{
        if(draft&&!await save())return false;
        const export_options=workspace?.canvas_draft.export_options??preferredExportOptions();
        return !!await libraryOperation('library.save',{project:project.id,case:{...value,export_options,locale}});
      }}/>}
    {shareOpen==='export'&&project&&<ShareDialog key={project.id} project={project} state={state} pending={libraryPending}
      issue={notice?.scope==='library'&&notice.error?notice.issue:undefined} close={()=>setShareOpen(undefined)}
      save={async entry=>{
        if(draft&&!await save())return false;
        const [folder]=await window.studio.choose('folder');
        const export_options=workspace?.canvas_draft.export_options??preferredExportOptions();
        return !!folder&&!!await libraryOperation('library.export',{project:project.id,folder,entry:{...entry,export_options}});
      }}/>}
    <AboutDialog open={aboutOpen} onOpenChange={setAboutOpen} release={state?.release}/>
    {closing&&<div className="exit-screen" role="status">{t('exit.wait')}</div>}
  </div>;
}

async function start() {
  const initial=await window.studio.preferences().catch(():Preferences=>({theme:'system',locale:'en',previewBackground:'checker',updateCheck:true,skippedUpdate:''}));
  document.documentElement.lang=initial.locale;
  document.title=initial.locale==='zh-CN'?'Rift Frame — SG-01 像素角色工坊':'Rift Frame';
  document.documentElement.dataset.previewBg=initial.previewBackground;
  if(initial.theme==='slassgear')document.documentElement.dataset.theme='slassgear';
  else delete document.documentElement.dataset.theme;
  document.documentElement.classList.toggle('dark',initial.theme==='dark'||initial.theme==='slassgear'||(initial.theme==='system'&&matchMedia('(prefers-color-scheme: dark)').matches));
  createRoot(document.getElementById('root')!).render(<Desktop initial={initial}/>);
}
void start();
