import {useEffect, useState} from 'react';
import {DownloadIcon, FilmIcon, FolderOpenIcon, ImagesIcon, PackageOpenIcon, PaletteIcon, SlidersHorizontalIcon} from 'lucide-react';
import {Button} from '@/components/ui/button';
import {Checkbox} from '@/components/ui/checkbox';
import {Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger} from '@/components/ui/dialog';
import {Input} from '@/components/ui/input';
import {Label} from '@/components/ui/label';
import {NativeSelect} from '@/components/ui/native-select';
import {Textarea} from '@/components/ui/textarea';
import {CadenceTags, ClipCadence} from './cadence';
import {InlinePreview} from './clip-preview';
import {ProgressLine} from './setup-guide';
import {Field, Need, openWhen} from './field';
import {Blocked, blockTitle, type Block} from './blocked';
import {EditorDialog} from './editor-dialog';
import {cropNumber, renderTitle, sourceTitle, versionDate} from './history';
import {exportFreshness, exportPicks, exportSizes, pixelIssues, renderGroup, takeGroup, type ExportPick} from './canvas-model';
import {translate, useI18n, type Issue, type Problem} from './i18n';
import {HelpTip} from './help-tip';
import {IssueText} from './issue';
import {PostExportNote} from './postprocess';
import {RemoveButton, useRemove} from './removal';
import {exportBlocker, pixelBlocker} from './steps';
import {defaultSpriteSizes, directions, spriteSizes, type ActionNode, type CanvasDraft, type DarkEdgeParameter, type Direction, type ExportOptions, type ExportSize, type Invoke,
  type PixelEdgeFailure, type PixelRecipe, type PixelSettings, type Project, type Render, type SetupProgress, type Source, type State} from './types';

function SizeChecks({sizes,edit,requireOne=false}:{sizes:readonly ExportSize[];edit:(next:ExportSize[])=>void;requireOne?:boolean}) {
  const {t}=useI18n();
  const last=requireOne&&sizes.length===1;
  return <>
    <div className="export-sizes">{spriteSizes.map(size=><Label key={size} className="toggle">
      <Checkbox checked={sizes.includes(size)} disabled={last&&sizes.includes(size)} title={last&&sizes.includes(size)?t('field.keepOne'):undefined}
        onCheckedChange={checked=>edit(checked===true?spriteSizes.filter(n=>n===size||sizes.includes(n)):sizes.filter(n=>n!==size))}/>
      {size} × {size}</Label>)}</div>
    {last&&<small className="field-hint">{t('field.keepOne')}</small>}
  </>;
}

function PixelFields({value,edit,state,mode,source,problems}:{value:PixelSettings;edit:(change:Partial<PixelSettings>)=>void;
  state:State;mode:Source['mode'];source?:Source;problems:Problem[]}) {
  const {t}=useI18n();
  const toonout=mode==='toonout';
  const useBox=value.finish??state.pixel_options.edge_finish_defaults[mode];
  const edgeLimit=state.pixel_options.max_edge_fit_error;
  const edge=value.edge??String(edgeLimit.default);
  const sizes:readonly ExportSize[]=value.sizes??defaultSpriteSizes;
  const error=(field:string)=>{const problem=problems.find(p=>p.field===field);return problem&&translate(t,problem);};
  return <>
    {source&&<div className="motion-grid">
      <Field label={t('pixel.start')} need="optional" error={error('start')}><Input type="number" min={0} max={source.frames.length-2} placeholder="0" value={value.start??''} onChange={e=>edit({start:e.target.value})}/></Field>
      <Field label={t('pixel.end')} need="optional" error={error('stop')}><Input type="number" min={2} max={source.frames.length} placeholder={String(source.frames.length)} value={value.stop??''} onChange={e=>edit({stop:e.target.value})}/></Field>
    </div>}
    <fieldset><legend>{t('pixel.outputSizes')}<Need need="required"/></legend><SizeChecks sizes={sizes} edit={next=>edit({sizes:next})} requireOne/>
      {error('sizes')&&<small className="field-error" role="alert">{error('sizes')}</small>}</fieldset>
    <Label className="toggle"><Checkbox checked={value.loop??true} onCheckedChange={checked=>edit({loop:checked===true})}/>{t('pixel.loop')}</Label>
    <details ref={openWhen(problems.some(p=>p.field!=='sizes'&&p.field!=='start'&&p.field!=='stop'))}><summary>{t('pixel.finishingAdvanced')}</summary>
      {source&&<>
        <Field label={t('pixel.squareCrop')} need="optional" hint={t('pixel.cropHint')} error={error('crop')}><Input placeholder={t('pixel.cropHint')} value={value.crop??''} onChange={e=>edit({crop:e.target.value})}/></Field>
        <Field label={t('pixel.durations')} need="optional" error={error('durations')}><Input placeholder="41,42,…" value={value.durations??''} onChange={e=>edit({durations:e.target.value})}/></Field>
      </>}
      <Field label={t('pixel.pivot')} need="optional" hint={sizes.includes(64)?t('pixel.pivot64Help'):undefined} error={error('pivot')}>
        <Input placeholder="128,240" value={value.pivot??'128,240'} onChange={e=>edit({pivot:e.target.value})}/></Field>
      <Field label={t('pixel.regions')} need="optional" error={error('regions')}><Textarea placeholder='{"canvas":[128,128],"rectangles":[[32,32,96,118]]}'
        value={value.regions??''} onChange={e=>edit({regions:e.target.value})}/></Field>
      <Label className="toggle"><Checkbox checked={useBox} onCheckedChange={checked=>edit({finish:checked===true})}/>{t(toonout?'pixel.edgeBox':'pixel.boxSampling')}</Label>
      <small>{t(toonout?'pixel.edgeBoxHelp':'pixel.boxSamplingHelp')}</small>
      <Label className="toggle"><Checkbox checked={value.stabilize??false} onCheckedChange={checked=>edit({stabilize:checked===true})}/>{t('pixel.stabilize')}</Label>
      <small>{t('pixel.stabilizeHelp')}</small>
      {toonout&&<>
        <Field label={t('pixel.edgeFitLimit')} need="required" hint={t('pixel.edgeFitHelp',{value:edgeLimit.default})} error={error('edge')}>
          <Input type="number" inputMode="decimal" step="0.001" min={edgeLimit.min} max={edgeLimit.max}
          value={edge} onChange={e=>edit({edge:e.target.value})}/></Field>
        <Button variant="ghost" size="sm" onClick={()=>edit({edge:String(edgeLimit.default)})}>{t('pixel.edgeFitReset')}</Button>
      </>}
      {toonout&&useBox&&<details ref={openWhen(problems.some(p=>!!p.field?.startsWith('repair.')))}><summary>{t('pixel.repairAdvanced')}</summary>
        {(Object.keys(state.pixel_options.dark_edge_repair) as DarkEdgeParameter[]).map(key=>{
          const control=state.pixel_options.dark_edge_repair[key];
          return <Field key={key} label={t(`pixel.repair.${key}`)} error={error('repair.'+key)}><Input type="number" min={control.min} max={control.max}
            step={control.integer?1:'any'} value={value.repair?.[key]??String(control.default)}
            onChange={e=>edit({repair:{...value.repair,[key]:e.target.value}})}/></Field>;
        })}
        <Button variant="ghost" size="sm" onClick={()=>edit({repair:{}})}>{t('pixel.repairReset')}</Button>
      </details>}
    </details>
  </>;
}

type MatteMethod='toonout'|'external';

/** Explains the built-in and external matting paths and runs the external file round trip. */
function MattePanel({project,state,source,branch,run,onImported}:{project:Project;state:State;source:Source;branch:string;
  run:Invoke;onImported:(id:string)=>void}) {
  const {t}=useI18n();
  const h3Ready=state.pack.ready&&state.models.ready;
  const [method,setMethod]=useState<MatteMethod>(h3Ready?'toonout':'external');
  const [compare,setCompare]=useState(false);
  const [workshop,setWorkshop]=useState<'idle'|'open'>('idle');
  const [issue,setIssue]=useState<Issue>();
  const original=source.provenance.derived_from?project.sources.find(s=>s.id===source.provenance.derived_from):undefined;
  const named=source.provenance.tool;
  const tool=named&&named.name!=='external'?[named.name,named.version].filter(Boolean).join(' '):'';
  const openWorkshop=async()=>{
    setIssue(undefined);setWorkshop('open');
    try {
      const reply=await window.studio.matting(project.id,source.id,sourceTitle(t,source));
      if(!reply.ok){setIssue(reply.issue);return;}
      if(reply.result.status==='imported'&&reply.result.source){
        await run('state');
        onImported(reply.result.source);
      }
    } finally {setWorkshop('idle');}
  };
  const exportRaw=async()=>{
    const [folder]=await window.studio.choose('folder');
    if(folder)await run('source.matte_export',{source:source.id,folder});
  };
  const importResult=async(kind:'matte'|'folder')=>{
    const [path]=await window.studio.choose(kind);
    if(!path)return;
    const result=await run('source.matte_import',{source:source.id,path}) as {source?:string}|undefined;
    if(result?.source)onImported(result.source);
  };
  if(source.mode==='rgba')return <div className="matte-panel">
    <small className="muted">{source.provenance.provider!=='external-matte'?t('matte.isTransparent')
      :tool?t('matte.isExternal',{tool}):t('matte.isExternalUnknown')}</small>
    {!!source.provenance.cleaned_edge_frames?.length&&<small className="muted">
      {t('matte.cleanedEdges',{count:source.provenance.cleaned_edge_frames.length,
        frames:source.provenance.cleaned_edge_frames.slice(0,8).map(i=>String(i+1))})}</small>}
    {original&&<>
      <Button size="sm" variant="ghost" aria-expanded={compare} onClick={()=>setCompare(!compare)}>{t('matte.compare')}</Button>
      {compare&&<div className="matte-compare">
        <div><small>{t('matte.original')}</small><InlinePreview project={project} picked={'source:'+original.id} player={branch+'/matte-original'}/></div>
        <div><small>{t('matte.result')}</small><InlinePreview project={project} picked={'source:'+source.id} player={branch+'/matte-result'}/></div>
      </div>}
    </>}
  </div>;
  return <fieldset className="matte-panel">
    <legend>{t('matte.choose')}</legend>
    <div className="matte-choice" role="radiogroup" aria-label={t('matte.title')}>
      {(['toonout','external'] as MatteMethod[]).map(value=><button key={value} type="button" role="radio" aria-checked={method===value}
        className={method===value?'active':''} onClick={()=>setMethod(value)}>
        <strong>{t(`matte.${value}`)}</strong><small>{t(`matte.${value}Help`)}</small>
      </button>)}
    </div>
    {method==='external'&&<>
      <Button size="sm" className="matte-workshop-btn" disabled={workshop==='open'} title={t('matte.sg02Hint')}
        onClick={()=>void openWorkshop()}><PaletteIcon/>
        {t(workshop==='open'?'matte.workshopOpen':'matte.openWorkshop')}
        <span className="sg02-badge" data-testid="sg02-badge" aria-hidden="true"><i/>SG-02</span>
      </Button>
      <small className="muted">{state.matting?.version?t('matte.workshopVersion',{version:state.matting.version}):t('matte.workshopDownload')}</small>
      {issue&&<small className="card-issue">{translate(t,issue)}</small>}
      <details className="matte-files"><summary>{t('matte.otherTool')}</summary>
        <small className="muted">{t('matte.steps')}</small>
        <div className="inline wrap">
          <Button size="sm" variant="outline" onClick={()=>void exportRaw()}><PackageOpenIcon/>{t('matte.exportRaw')}</Button>
          <Button size="sm" variant="outline" onClick={()=>void importResult('matte')}><ImagesIcon/>{t('matte.importZip')}</Button>
          <Button size="sm" variant="ghost" onClick={()=>void importResult('folder')}><FolderOpenIcon/>{t('matte.importFolder')}</Button>
        </div>
      </details>
    </>}
  </fieldset>;
}

/**
 * One branch's finishing: the raw version and the finished version shown here are the ones used.
 * "Automatic" follows the newest; picking a specific version pins it until "Automatic" is picked again.
 */
export function FinishingCard({project,state,branch,actions,sources,current,pinned,renders,pick,recipe,overrides,onRecipe,onVersion,
  onPin,onPinRender,onUseRecipe,onH3Settings,run,busy,loop}:{
  project:Project;state:State;branch:string;actions:ActionNode[];sources:Source[];current?:Source;pinned:boolean;
  renders:Render[];pick?:ExportPick;recipe:PixelRecipe;overrides:PixelSettings;
  onRecipe:(change:Partial<PixelRecipe>)=>void;onVersion:(change:Partial<PixelSettings>|null)=>void;
  onPin:(id:string|null)=>void;onPinRender:(id:string|null)=>void;onUseRecipe:(source:Source)=>void;onH3Settings:()=>void;
  run:Invoke;busy:boolean;loop:boolean;
}) {
  const {t,locale}=useI18n();
  const [editing,setEditing]=useState(false);
  const [failure,setFailure]=useState<{id:string;info:PixelEdgeFailure|null}>();
  const remove=useRemove(run);
  // An export in the background reads these versions; removing one would stop it halfway.
  const removing=busy||!!state.export_progress;
  const versions=new Map<string,string>();
  for(const source of sources){
    const key=takeGroup(source,actions);
    if(!versions.has(key))versions.set(key,source.id);
  }
  const latest=new Set(versions.values());
  const newer=current&&pinned&&!latest.has(current.id)?sources.find(s=>s.id===versions.get(takeGroup(current,actions))):undefined;
  const mode=current?.mode??'toonout';
  const latestJob=current&&project.jobs.find(j=>j.kind==='pixels'&&j.source===current.id);
  const sourceValue:PixelSettings={loop:current?.provenance.loop??loop,...recipe,...overrides};
  const recipeValue:PixelSettings={loop,...recipe};
  const problems=pixelIssues(current?sourceValue:recipeValue,state,mode,current);
  const recipeMode=sources.some(s=>s.mode==='toonout')?'toonout':mode;
  const recipeProblems=current?pixelIssues(recipeValue,state,recipeMode):problems;
  const h3Settings={label:t('h3Setup.openSettings'),run:onH3Settings};
  const toonout=mode==='toonout';
  // The same reason sets the card's step (steps.ts), so the card and its button never disagree.
  const reason=pixelBlocker(sourceValue,state,current);
  const block:Block|undefined=!reason?undefined:{reason,fix:reason.key==='board.waitForRaw'?undefined
    :reason.key==='error.runtimeRequired'||reason.key==='error.modelsRequired'?h3Settings
    :reason.key==='queue.nativeNotice'?{label:t('native.resume'),run:()=>void run('native.resume')}
    :{label:t('board.openParameters'),run:()=>setEditing(true)}};
  const canRun=!block&&!busy;
  const failedId=toonout&&latestJob?.state==='failed'?latestJob.id:undefined;
  useEffect(()=>{
    if(!failedId)return;
    let live=true;
    void window.studio.call<PixelEdgeFailure|null>('pixels.edge_failure',{project:project.id,id:failedId})
      .then(reply=>{if(live&&reply.ok)setFailure({id:failedId,info:reply.result});}).catch(()=>{});
    return ()=>{live=false;};
  },[project.id,failedId]);
  const lastFailure=failure?.id===failedId?failure?.info:null;
  // Next hundredth above the worst pixel, so one click clears the reported edge.
  // No offer when even the highest limit cannot clear the pixel; the failure text then points to other ways.
  const suggestedEdge=lastFailure&&lastFailure.fit_error<state.pixel_options.max_edge_fit_error.max&&
    Math.min(state.pixel_options.max_edge_fit_error.max,Math.floor(lastFailure.fit_error*100)/100+.01).toFixed(2);
  const retryWithEdge=()=>{
    if(!current||!suggestedEdge)return;
    onVersion({edge:suggestedEdge});
    void run('pixels.enqueue',{source:current.id,recipe:{...sourceValue,edge:suggestedEdge}});
  };
  const shown=pick?.render??renders[0];
  return <div className="finishing-card">
    {current&&<div className="raw-choice">
      <Field label={t('board.rawVersion')} action={<RemoveButton label={t('remove.rawVersion')} disabled={removing}
          title={`${t('remove.rawVersion')} · ${sourceTitle(t,current)}`}
          onClick={()=>void remove('source',[current.id],'remove.sourceConfirm',{name:sourceTitle(t,current)})}/>}>
        <NativeSelect value={pinned?current.id:''} onChange={e=>onPin(e.target.value||null)}>
          <option value="">{t('board.rawAuto',{current:sourceTitle(t,sources[0])})}</option>
          {sources.map(s=><option key={s.id} value={s.id}>{sourceTitle(t,s)} · {versionDate(locale,s.version)}
            {latest.has(s.id)?' · '+t('history.latest'):''}</option>)}
        </NativeSelect></Field>
      {newer&&<p className="blocked-hint" data-testid="raw-pinned">
        <span>{t('board.pinnedOlder',{pinned:sourceTitle(t,current),newer:sourceTitle(t,newer)})}</span>
        <Button size="xs" variant="link" onClick={()=>onPin(newer.id===sources[0].id?null:newer.id)}>{t('board.followLatest')}</Button>
      </p>}
      {(current.provenance.sample_recipe||current.provenance.shared_recipe)&&<div className="inline">
        <Button variant="ghost" size="sm" onClick={()=>onUseRecipe(current)}>{t('history.useRecipe')}</Button></div>}
      <InlinePreview project={project} picked={'source:'+current.id} player={branch+'/reference'}/>
      <MattePanel key={current.id} project={project} state={state} source={current} branch={branch} run={run}
        onImported={id=>{if(pinned)onPin(id);}}/>
    </div>}
    {lastFailure?<p className="card-issue">{t('pixel.edgeFailure',{frame:lastFailure.frame+1,x:lastFailure.x,y:lastFailure.y,
      error:lastFailure.fit_error.toFixed(5),limit:lastFailure.limit})}</p>
      :latestJob?.state==='failed'&&latestJob.issue&&<IssueText issue={latestJob.issue}/>}
    {(latestJob?.state==='cancelled'||latestJob?.state==='interrupted')&&renders.length>0&&
      <p className="blocked-hint" data-testid="pixel-unfinished">{t('pixel.lastCancelled')}</p>}
    <div className="inline wrap">
      <Button size="sm" disabled={!canRun} title={blockTitle(t,block)}
        onClick={()=>current&&void run('pixels.enqueue',{source:current.id,recipe:sourceValue})}>
        {t('pixel.render')}
      </Button>
      <HelpTip label={t('pixel.renderHelpLabel')} text={t('pixel.renderHelp')} testId="finish-help"/>
      {suggestedEdge&&<Button size="sm" variant="outline" disabled={!canRun} title={blockTitle(t,block)} onClick={retryWithEdge}>
        {t('pixel.edgeFitApply',{limit:suggestedEdge})}
      </Button>}
      <Dialog open={editing} onOpenChange={setEditing}>
        <DialogTrigger asChild><Button size="sm" variant="ghost"><SlidersHorizontalIcon/>{t('editor.parameters')}</Button></DialogTrigger>
        <EditorDialog title={t('editor.finishing')} description={t('editor.finishingHelp')}>
          <div className="editor-settings">
            {current?<section className="editor-section">
              <h3 title={sourceTitle(t,current)}>{t('board.tuning',{version:sourceTitle(t,current)})}</h3>
              <PixelFields key={current.id} value={sourceValue} edit={onVersion} state={state} mode={mode} source={current} problems={problems}/>
              {Object.keys(overrides).length>0&&<Button variant="ghost" size="sm" onClick={()=>onVersion(null)}>{t('board.inheritRecipe')}</Button>}
            </section>:<section className="editor-section">
              <h3>{t('board.actionRecipe')}</h3>
              <PixelFields value={recipeValue} edit={onRecipe} state={state} mode={mode} problems={problems}/>
            </section>}
            {current&&<details className="editor-section" ref={openWhen(recipeProblems.length>0)}><summary>{t('board.actionRecipe')}</summary>
              <PixelFields value={recipeValue} edit={onRecipe} state={state} mode={recipeMode} problems={recipeProblems}/>
            </details>}
          </div>
        </EditorDialog>
      </Dialog>
    </div>
    <Blocked block={busy?undefined:block} testId="render-blocked"/>
    {shown&&<>
      <Field label={t('board.renderVersion')} hint={t('board.renderHint')} action={<RemoveButton label={t('remove.renderVersion')}
          disabled={removing} title={`${t('remove.renderVersion')} · ${renderTitle(t,project,shown)}`}
          onClick={()=>void remove('render',[shown.id],'remove.renderConfirm',{name:renderTitle(t,project,shown)})}/>}>
        <NativeSelect value={pick?.pinned?pick.render.id:''} onChange={e=>onPinRender(e.target.value||null)}>
          <option value="">{t('board.renderAuto',{current:renderTitle(t,project,renders[0])})}</option>
          {renders.map(r=><option key={r.id} value={r.id}>{renderTitle(t,project,r)} · {versionDate(locale,r.version)}</option>)}
        </NativeSelect></Field>
      {pick?.skipped&&<small className="muted">{t('board.exportSkipped')}</small>}
      <InlinePreview project={project} picked={shown.id} player={branch+'/result'}/>
      <ClipCadence key={shown.id} project={project} state={state} actions={actions} render={shown} run={run} busy={busy}/>
    </>}
  </div>;
}

type ExportFormat='frames'|'atlas'|'webp';
const exportFormats:ExportFormat[]=['frames','atlas','webp'];
const optionsKey='h3.export.options';

export function preferredExportOptions():ExportOptions {
  try {
    const saved=JSON.parse(localStorage.getItem(optionsKey)??'null') as ExportOptions|null;
    if(saved&&saved.formats.length&&saved.formats.every(f=>exportFormats.includes(f)))return saved;
  } catch {/* fall back to defaults */}
  return {formats:exportFormats,zip:false,metadata:true,original:false};
}

// Shared projects carry their export options without changing the local defaults.
/** Export options for projects that keep none of their own, remembered on this computer. */
export function useExportOptions():[ExportOptions,(patch:Partial<ExportOptions>)=>void] {
  const [value,setValue]=useState(preferredExportOptions);
  return [value,patch=>setValue(current=>{
    const next={...current,...patch};
    localStorage.setItem(optionsKey,JSON.stringify(next));
    return next;
  })];
}

/** Exports one finished version per take group: the one each finishing card shows. Groups can be left out. */
export function ExportCard({project,actions,draft,edit,local,run,background,progress,busy}:{
  project:Project;actions:ActionNode[];draft:CanvasDraft;edit:(patch:Partial<CanvasDraft>)=>void;
  local:ReturnType<typeof useExportOptions>;run:Invoke;background:Invoke;progress?:SetupProgress|null;busy:boolean;
}) {
  const {t,locale}=useI18n();
  const remove=useRemove(run);
  const [editing,setEditing]=useState(false);
  const [localOptions,setLocalOptions]=local;
  const options=draft.export_options??localOptions;
  const setOptions=(patch:Partial<ExportOptions>)=>draft.export_options?
    edit({export_options:{...options,...patch}}):setLocalOptions(patch);
  const picks=exportPicks(project,actions,draft);
  const chosen=picks.filter(p=>!p.skipped).map(p=>p.render);
  const following=!draft.export_sizes;
  const sizes=exportSizes(draft,chosen);
  const exporting=!!progress;
  const save=async()=>{
    const [folder]=await window.studio.choose('folder');
    if(folder)await background('sprites.export',{project:project.id,folder,ids:chosen.map(r=>r.id),sizes,...options});
  };
  const params={label:t('board.openParameters'),run:()=>setEditing(true)};
  // The same reason sets the card's step (steps.ts).
  const reason=exportBlocker(sizes,options,chosen);
  const block:Block|undefined=reason&&{reason,fix:reason.key==='export.allSkipped'?undefined:params};
  const stale=new Map(picks.map(p=>[p.group,exportFreshness(project,actions,draft,p)]));
  const staleCount=picks.filter(p=>!p.skipped&&stale.get(p.group)).length;
  const sourceById=new Map(project.sources.map(source=>[source.id,source]));
  // A take group of a motion keeps its raw clips; one left over from a removed motion goes with them.
  const removeGroup=(p:ExportPick)=>{
    const name=renderTitle(t,project,p.render);
    if(actions.some(action=>action.id===p.group.split('/')[0])){
      const ids=project.renders.filter(r=>renderGroup(r,sourceById,actions)===p.group).map(r=>r.id);
      void remove('render',ids,'remove.exportConfirm',{name,count:ids.length});
    }else{
      const ids=project.sources.filter(s=>takeGroup(s,actions)===p.group).map(s=>s.id);
      void remove('source',ids,'remove.cardConfirm',{name,count:ids.length});
    }
  };
  const skip=(group:string,left:boolean)=>edit({export_skip:left?[...draft.export_skip.filter(g=>g!==group),group]
    :draft.export_skip.filter(g=>g!==group)});
  return <div className="export-editor">
    <div className="inline wrap">
      {sizes.map(n=><span key={n} className="editor-tag mono">{n} × {n}</span>)}
      {options.original&&<span className="editor-tag">{t('export.originalTag')}</span>}
      {options.formats.map(f=><span key={f} className="editor-tag">{t(`export.format.${f}`)}</span>)}
      {options.zip&&<span className="editor-tag">ZIP</span>}
      {options.metadata&&<span className="editor-tag">{t('export.metadataTag')}</span>}
    </div>
    {!picks.length?<div className="card-hint"><DownloadIcon size={16}/><small>{t('export.empty')}</small></div>:<>
      <details className="export-picks">
        <summary>{t('export.contents',{count:chosen.length,total:picks.length})}</summary>
        <small className="muted">{t('export.contentsHint')}</small>
        <div className="export-list">{picks.map(p=>{
          const reason=stale.get(p.group);
          return <div className="export-row" key={p.group} data-group={p.group}><Label className="toggle">
            <Checkbox checked={!p.skipped} onCheckedChange={value=>skip(p.group,value!==true)}/>
            <span>{renderTitle(t,project,p.render)} · {versionDate(locale,p.render.version)}
              <small>{t(p.pinned?'export.pinned':'export.auto')}{p.render.cadence.frames&&
                ' · '+t('cadence.badge',{count:p.render.cadence.frames.length})}</small>
              <CadenceTags render={p.render}/>
              {reason&&<small className="export-stale" data-testid="export-stale">{t(reason,{version:cropNumber(t,p.render.version)})}</small>}</span>
          </Label>
          <RemoveButton label={`${t('remove.exportRow')} · ${renderTitle(t,project,p.render)}`} disabled={busy||exporting}
            onClick={()=>removeGroup(p)}/></div>;
        })}</div>
      </details>
      {staleCount>0&&<p className="blocked-hint" data-testid="export-stale-summary">{t('export.staleSummary',{count:staleCount})}</p>}
      <Button disabled={busy||exporting||!!block} title={blockTitle(t,block)} onClick={()=>void save()}>
        <DownloadIcon/>{t('export.chosen',{count:chosen.length})}</Button>
      <Blocked block={block} testId="export-blocked"/>
    </>}
    <PostExportNote project={project}/>
    {progress&&<ProgressLine progress={progress}/>}
    <Dialog open={editing} onOpenChange={setEditing}>
      <DialogTrigger asChild><Button size="sm" variant="ghost"><SlidersHorizontalIcon/>{t('editor.parameters')}</Button></DialogTrigger>
      <EditorDialog title={t('board.projectExport')} description={t('editor.exportHelp')}>
        <div className="editor-settings">
          <fieldset><legend>{t('pixel.outputSizes')}<Need need="required"/></legend>
            <SizeChecks sizes={sizes} edit={next=>edit({export_sizes:next})} requireOne={sizes.length>0}/>
            {following?<small className="field-hint" data-testid="export-sizes-follow">{t('export.sizesFollow')}</small>
              :<Button size="sm" variant="ghost" onClick={()=>edit({export_sizes:undefined})}>{t('export.sizesFollowAgain')}</Button>}
            {!sizes.length&&!following&&<small className="field-error" role="alert">{t('export.needSize')}</small>}
            <Label className="toggle"><Checkbox data-testid="export-original" checked={!!options.original}
              onCheckedChange={value=>setOptions({original:value===true})}/>
              <span>{t('export.original')}<small>{t('export.originalHelp')}</small></span></Label></fieldset>
          <fieldset className="export-formats"><legend>{t('export.formats')}<Need need="required"/></legend>
            {exportFormats.map(f=><Label key={f} className="toggle"><Checkbox checked={options.formats.includes(f)}
              disabled={options.formats.length===1&&options.formats.includes(f)}
              title={options.formats.length===1&&options.formats.includes(f)?t('field.keepOne'):undefined}
              onCheckedChange={value=>setOptions({formats:value===true?exportFormats.filter(x=>x===f||options.formats.includes(x))
                :options.formats.filter(x=>x!==f)})}/>
              <span>{t(`export.format.${f}`)}<small>{t(`export.formatHelp.${f}`)}</small></span></Label>)}
            {options.formats.length===1&&<small className="field-hint">{t('field.keepOne')}</small>}
            {!options.formats.length&&<small className="field-error" role="alert">{t('export.noFormat')}</small>}
          </fieldset>
          <fieldset className="export-formats"><legend>{t('export.extras')}<Need need="optional"/></legend>
            <Label className="toggle"><Checkbox checked={options.metadata} onCheckedChange={value=>setOptions({metadata:value===true})}/>
              <span>{t('export.metadata')}<small>{t('export.metadataHelp')}</small></span></Label>
            <Label className="toggle"><Checkbox checked={options.zip} onCheckedChange={value=>setOptions({zip:value===true})}/>
              <span>{t('export.zip')}<small>{t('export.zipHelp')}</small></span></Label>
          </fieldset>
        </div>
      </EditorDialog>
    </Dialog>
  </div>;
}

export function SourceImport({open,onOpen,onImported,run,busy}:{open:boolean;onOpen:(open:boolean)=>void;
  onImported:(id:string)=>void;run:Invoke;busy:boolean}) {
  const {t,locale}=useI18n();
  const [name,setName]=useState('');
  const [direction,setDirection]=useState<Direction>('S');
  const [mode,setMode]=useState<Source['mode']>('rgba');
  const [fps,setFps]=useState('24');
  const [times,setTimes]=useState('');
  const [graph,setGraph]=useState('');
  // Per-frame seconds replace the frame rate, so the rate only matters without them.
  // Same rule as the worker: a number or fraction (24000/1001) from 1 to 60.
  const [top,bottom='1']=fps.trim().split('/');
  const fpsValue=/^\d+(\.\d+)?$/.test(top)&&/^\d+$/.test(bottom)?Number(top)/Number(bottom):NaN;
  const fpsError=!times.trim()&&!(fpsValue>=1&&fpsValue<=60)?t('field.range',{min:1,max:60}):undefined;
  const block:Block|undefined=fpsError?{reason:{key:'field.range',values:{min:1,max:60},label:'pixel.fps'}}:undefined;
  const submit=async()=>{
    const paths=(await window.studio.choose('frames')).sort(new Intl.Collator(locale,{numeric:true}).compare);
    if(!paths.length)return;
    const result=await run('source.import',{paths,direction,mode,label:name.trim()||t('pixel.imported'),fps,
      ...(times.trim()?{durations:times.split(',').map(s=>s.trim())}:{}),...(graph?{workflow:graph}:{})}) as {source?:string}|undefined;
    if(result?.source){
      onImported(result.source);onOpen(false);
      setName('');setGraph('');setTimes('');
    }
  };
  return <Dialog open={open} onOpenChange={onOpen}><DialogContent className="import-dialog">
    <DialogHeader><DialogTitle>{t('pixel.import')}</DialogTitle><DialogDescription>{t('board.importFramesHelp')}</DialogDescription></DialogHeader>
    <div className="import-fields">
      <Field label={t('pixel.clipName')} need="optional"><Input value={name} placeholder={t('pixel.imported')} onChange={e=>setName(e.target.value)}/></Field>
      <Field label={t('masters.direction')} need="required"><NativeSelect value={direction} onChange={e=>setDirection(e.target.value as Direction)}>
        {directions.map(d=><option key={d} value={d}>{d} · {t(`direction.${d}`)}</option>)}
      </NativeSelect></Field>
      <Field label={t('pixel.inputType')} need="required"><NativeSelect value={mode} onChange={e=>setMode(e.target.value as Source['mode'])}>
        <option value="rgba">{t('pixel.transparent')}</option><option value="toonout">{t('pixel.opaque')}</option>
      </NativeSelect></Field>
      <Field label={t('pixel.fps')} need={times.trim()?'optional':'required'} error={fpsError}>
        <Input inputMode="decimal" value={fps} onChange={e=>setFps(e.target.value)}/></Field>
      <details><summary>{t('pixel.externalAdvanced')}</summary>
        <Field label={t('pixel.seconds')} need="optional"><Input placeholder="1/24,1/24,…" value={times} onChange={e=>setTimes(e.target.value)}/></Field>
        <Button variant="outline" size="sm" onClick={async()=>{const [path]=await window.studio.choose('graph');if(path)setGraph(path);}}>{t(graph?'pixel.changeWorkflow':'pixel.attachWorkflow')}</Button>
        <small className="field-hint">{t('field.optional')}</small>
      </details>
      <Button disabled={busy||!!block} title={blockTitle(t,block)} onClick={()=>void submit()}><ImagesIcon/>{t('pixel.choosePngs')}</Button>
      <Blocked block={block}/>
    </div>
  </DialogContent></Dialog>;
}
