import {useEffect, useState} from 'react';
import {CheckIcon, DownloadIcon, FilmIcon, FolderOpenIcon, ImagesIcon, PackageOpenIcon, PaletteIcon, SlidersHorizontalIcon} from 'lucide-react';
import {Button} from '@/components/ui/button';
import {Checkbox} from '@/components/ui/checkbox';
import {Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger} from '@/components/ui/dialog';
import {Input} from '@/components/ui/input';
import {Label} from '@/components/ui/label';
import {NativeSelect} from '@/components/ui/native-select';
import {Textarea} from '@/components/ui/textarea';
import {InlinePreview} from './clip-preview';
import {ProgressLine} from './setup-guide';
import {Field} from './field';
import {EditorDialog} from './editor-dialog';
import {renderTitle, sourceTitle, versionDate} from './history';
import {pixelIssue, takeGroup} from './canvas-model';
import {translate, useI18n, type Issue} from './i18n';
import {IssueText} from './issue';
import {defaultSpriteSizes, directions, spriteSizes, type ActionNode, type CanvasDraft, type DarkEdgeParameter, type Direction, type ExportOptions, type ExportSize, type Invoke,
  type PixelEdgeFailure, type PixelRecipe, type PixelSettings, type Project, type SetupProgress, type Source, type State} from './types';

function SizeChecks({sizes,edit,requireOne=false}:{sizes:readonly ExportSize[];edit:(next:ExportSize[])=>void;requireOne?:boolean}) {
  return <div className="export-sizes">{spriteSizes.map(size=><Label key={size} className="toggle">
    <Checkbox checked={sizes.includes(size)} disabled={requireOne&&sizes.length===1&&sizes.includes(size)}
      onCheckedChange={checked=>edit(checked===true?spriteSizes.filter(n=>n===size||sizes.includes(n)):sizes.filter(n=>n!==size))}/>
    {size} × {size}</Label>)}</div>;
}

function PixelFields({value,edit,state,mode,source}:{value:PixelSettings;edit:(change:Partial<PixelSettings>)=>void;
  state:State;mode:Source['mode'];source?:Source}) {
  const {t}=useI18n();
  const toonout=mode==='toonout';
  const useBox=value.finish??state.pixel_options.edge_finish_defaults[mode];
  const edgeLimit=state.pixel_options.max_edge_fit_error;
  const edge=value.edge??String(edgeLimit.default);
  const sizes:readonly ExportSize[]=value.sizes??defaultSpriteSizes;
  return <>
    {source&&<div className="motion-grid">
      <Field label={t('pixel.start')}><Input type="number" min={0} max={source.frames.length-2} placeholder="0" value={value.start??''} onChange={e=>edit({start:e.target.value})}/></Field>
      <Field label={t('pixel.end')}><Input type="number" min={2} max={source.frames.length} placeholder={String(source.frames.length)} value={value.stop??''} onChange={e=>edit({stop:e.target.value})}/></Field>
    </div>}
    <fieldset><legend>{t('pixel.outputSizes')}</legend><SizeChecks sizes={sizes} edit={next=>edit({sizes:next})} requireOne/></fieldset>
    <Label className="toggle"><Checkbox checked={value.loop??true} onCheckedChange={checked=>edit({loop:checked===true})}/>{t('pixel.loop')}</Label>
    <details><summary>{t('pixel.finishingAdvanced')}</summary>
      {source&&<>
        <Field label={t('pixel.squareCrop')}><Input placeholder={t('pixel.cropHint')} value={value.crop??''} onChange={e=>edit({crop:e.target.value})}/></Field>
        <Field label={t('pixel.durations')}><Input placeholder="41,42,…" value={value.durations??''} onChange={e=>edit({durations:e.target.value})}/></Field>
      </>}
      <Field label={t('pixel.pivot')}><Input value={value.pivot??'128,240'} onChange={e=>edit({pivot:e.target.value})}/></Field>
      {sizes.includes(64)&&<small>{t('pixel.pivot64Help')}</small>}
      <Field label={t('pixel.regions')}><Textarea placeholder='{"canvas":[128,128],"rectangles":[[32,32,96,118]]}'
        value={value.regions??''} onChange={e=>edit({regions:e.target.value})}/></Field>
      <Label className="toggle"><Checkbox checked={useBox} onCheckedChange={checked=>edit({finish:checked===true})}/>{t(toonout?'pixel.edgeBox':'pixel.boxSampling')}</Label>
      <small>{t(toonout?'pixel.edgeBoxHelp':'pixel.boxSamplingHelp')}</small>
      {toonout&&<>
        <Field label={t('pixel.edgeFitLimit')}><Input type="number" inputMode="decimal" step="0.001" min={edgeLimit.min} max={edgeLimit.max}
          value={edge} onChange={e=>edit({edge:e.target.value})}/></Field>
        <small>{t('pixel.edgeFitHelp',{value:edgeLimit.default})}</small>
        <Button variant="ghost" size="sm" onClick={()=>edit({edge:String(edgeLimit.default)})}>{t('pixel.edgeFitReset')}</Button>
      </>}
      {toonout&&useBox&&<details><summary>{t('pixel.repairAdvanced')}</summary>
        {(Object.keys(state.pixel_options.dark_edge_repair) as DarkEdgeParameter[]).map(key=>{
          const control=state.pixel_options.dark_edge_repair[key];
          return <Field key={key} label={t(`pixel.repair.${key}`)}><Input type="number" min={control.min} max={control.max}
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
      <Button size="sm" disabled={workshop==='open'} onClick={()=>void openWorkshop()}><PaletteIcon/>
        {t(workshop==='open'?'matte.workshopOpen':'matte.openWorkshop')}</Button>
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

export function FinishingCard({project,state,branch,actions,sources,bound,recipe,overrides,onRecipe,onVersion,onBind,onExport,
  onUseRecipe,run,busy,loop}:{
  project:Project;state:State;branch:string;actions:ActionNode[];sources:Source[];bound?:Source;recipe:PixelRecipe;overrides:PixelSettings;
  onRecipe:(change:Partial<PixelRecipe>)=>void;onVersion:(change:Partial<PixelSettings>|null)=>void;
  onBind:(id:string)=>void;onExport:(id:string)=>void;onUseRecipe:(source:Source)=>void;
  run:Invoke;busy:boolean;loop:boolean;
}) {
  const {t,locale}=useI18n();
  const [raw,setRaw]=useState('');
  const [renderId,setRender]=useState('');
  const [failure,setFailure]=useState<{id:string;info:PixelEdgeFailure|null}>();
  const candidate=sources.find(s=>s.id===raw)??bound??sources[0];
  const versions=new Map<string,string>();
  for(const source of sources){
    const key=takeGroup(source,actions);
    if(!versions.has(key))versions.set(key,source.id);
  }
  const latest=new Set(versions.values());
  // Render always uses the bound version; say so when the picker or a newer take suggests otherwise.
  const pickedOther=!!bound&&!!candidate&&candidate.id!==bound.id;
  const newer=bound&&!latest.has(bound.id)?sources.find(s=>s.id===versions.get(takeGroup(bound,actions))):undefined;
  const mode=bound?.mode??sources[0]?.mode??'toonout';
  const latestJob=bound&&project.jobs.find(j=>j.kind==='pixels'&&j.source===bound.id);
  const sourceValue:PixelSettings={loop:bound?.provenance.loop??loop,...recipe,...overrides};
  const issue=pixelIssue(bound?sourceValue:recipe,state,mode,bound);
  const canRun=!!bound&&!pickedOther&&!issue&&!busy&&(mode==='rgba'||(state.pack.ready&&state.models.ready&&!state.native_active));
  const failedId=mode==='toonout'&&latestJob?.state==='failed'?latestJob.id:undefined;
  useEffect(()=>{
    if(!failedId)return;
    let live=true;
    void window.studio.call<PixelEdgeFailure|null>('pixels.edge_failure',{project:project.id,id:failedId})
      .then(reply=>{if(live&&reply.ok)setFailure({id:failedId,info:reply.result});}).catch(()=>{});
    return ()=>{live=false;};
  },[project.id,failedId]);
  const lastFailure=failure?.id===failedId?failure?.info:null;
  // Next hundredth above the worst pixel, so one click clears the reported edge.
  const suggestedEdge=lastFailure&&Math.min(state.pixel_options.max_edge_fit_error.max,
    Math.floor(lastFailure.fit_error*100)/100+.01).toFixed(2);
  const retryWithEdge=()=>{
    if(!bound||!suggestedEdge)return;
    onVersion({edge:suggestedEdge});
    void run('pixels.enqueue',{source:bound.id,recipe:{...sourceValue,edge:suggestedEdge}});
  };
  const sourceIds=new Set(sources.map(s=>s.id));
  const renders=project.renders.filter(r=>bound?r.source===bound.id:sourceIds.has(r.source))
    .sort((a,b)=>b.version.created-a.version.created||b.id.localeCompare(a.id));
  const render=renders.find(r=>r.id===renderId)??renders[0];
  const bind=()=>{if(candidate)onBind(candidate.id);};
  return <div className="finishing-card">
    {candidate?<div className="raw-choice">
      <Field label={t('board.rawVersion')}><NativeSelect value={candidate.id} onChange={e=>setRaw(e.target.value)}>
        {sources.map(s=><option key={s.id} value={s.id}>{sourceTitle(t,s)} · {versionDate(locale,s.version)}
          {latest.has(s.id)?' · '+t('history.latest'):''}</option>)}
      </NativeSelect></Field>
      <div className="inline spread">
        <Button variant="outline" size="sm" disabled={candidate.id===bound?.id} onClick={bind}>
          {candidate.id===bound?.id?<CheckIcon/>:<FilmIcon/>}{t(candidate.id===bound?.id?'board.isBound':'board.useVersion')}
        </Button>
        {(candidate.provenance.sample_recipe||candidate.provenance.shared_recipe)&&<Button variant="ghost" size="sm"
          onClick={()=>onUseRecipe(candidate)}>{t('history.useRecipe')}</Button>}
      </div>
      <InlinePreview project={project} picked={'source:'+candidate.id} player={branch+'/reference'}/>
      <MattePanel key={candidate.id} project={project} state={state} source={candidate} branch={branch} run={run}
        onImported={id=>{setRaw(id);onBind(id);}}/>
    </div>:<div className="card-hint"><FilmIcon size={16}/><small>{t('board.waitForRaw')}</small></div>}
    {issue&&<small className="card-issue">{translate(t,issue)}</small>}
    {bound&&(pickedOther||newer)&&<p className="card-issue" data-testid="bound-version">
      {pickedOther?t('board.pickedNotBound',{picked:sourceTitle(t,candidate),bound:sourceTitle(t,bound)})
        :t('board.newerRaw',{newer:sourceTitle(t,newer!),bound:sourceTitle(t,bound)})}</p>}
    {lastFailure?<p className="card-issue">{t('pixel.edgeFailure',{frame:lastFailure.frame+1,x:lastFailure.x,y:lastFailure.y,
      error:lastFailure.fit_error.toFixed(5),limit:lastFailure.limit})}</p>
      :latestJob?.state==='failed'&&latestJob.issue&&<IssueText issue={latestJob.issue}/>}
    <div className="inline wrap">
      <Button size="sm" disabled={!canRun} onClick={()=>bound&&void run('pixels.enqueue',{source:bound.id,recipe:sourceValue})}>
        {t('pixel.render')}
      </Button>
      {suggestedEdge&&<Button size="sm" variant="outline" disabled={!canRun} onClick={retryWithEdge}>
        {t('pixel.edgeFitApply',{limit:suggestedEdge})}
      </Button>}
      <Dialog>
        <DialogTrigger asChild><Button size="sm" variant="ghost"><SlidersHorizontalIcon/>{t('editor.parameters')}</Button></DialogTrigger>
        <EditorDialog title={t('editor.finishing')} description={t('editor.finishingHelp')}>
          <div className="editor-settings">
            {bound?<section className="editor-section">
              <h3 title={sourceTitle(t,bound)}>{t('board.tuning',{version:sourceTitle(t,bound)})}</h3>
              <PixelFields key={bound.id} value={sourceValue} edit={onVersion} state={state} mode={mode} source={bound}/>
              {Object.keys(overrides).length>0&&<Button variant="ghost" size="sm" onClick={()=>onVersion(null)}>{t('board.inheritRecipe')}</Button>}
            </section>:<section className="editor-section">
              <h3>{t('board.actionRecipe')}</h3>
              <PixelFields value={{loop,...recipe}} edit={onRecipe} state={state} mode={mode}/>
            </section>}
            {bound&&<details className="editor-section"><summary>{t('board.actionRecipe')}</summary>
              <PixelFields value={{loop,...recipe}} edit={onRecipe} state={state} mode={sources.some(s=>s.mode==='toonout')?'toonout':mode}/>
            </details>}
          </div>
        </EditorDialog>
      </Dialog>
    </div>
    {bound&&mode==='toonout'&&!state.pack.ready&&<small className="muted">{t('h3.setupRequired')}</small>}
    {render&&<>
      {renders.length>1&&<Field label={t('board.renderVersion')}><NativeSelect value={render.id} onChange={e=>setRender(e.target.value)}>
        {renders.map(r=><option key={r.id} value={r.id}>{renderTitle(t,project,r)} · {versionDate(locale,r.version)}</option>)}
      </NativeSelect></Field>}
      <InlinePreview project={project} picked={render.id} player={branch+'/result'}>
        <Button size="icon-sm" variant="ghost" aria-label={t('board.addExport')} title={t('board.addExport')} onClick={()=>onExport(render.id)}><DownloadIcon/></Button>
      </InlinePreview>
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
  return {formats:exportFormats,zip:false,metadata:true};
}

// Shared projects carry their export options without changing the local defaults.
function useExportOptions():[ExportOptions,(patch:Partial<ExportOptions>)=>void] {
  const [value,setValue]=useState(preferredExportOptions);
  return [value,patch=>setValue(current=>{
    const next={...current,...patch};
    localStorage.setItem(optionsKey,JSON.stringify(next));
    return next;
  })];
}

export function ExportCard({project,actions,draft,edit,run,background,progress,busy}:{
  project:Project;actions:ActionNode[];draft:CanvasDraft;edit:(patch:Partial<CanvasDraft>)=>void;run:Invoke;background:Invoke;
  progress?:SetupProgress|null;busy:boolean;
}) {
  const {t,locale}=useI18n();
  const [localOptions,setLocalOptions]=useExportOptions();
  const options=draft.export_options??localOptions;
  const setOptions=(patch:Partial<ExportOptions>)=>draft.export_options?
    edit({export_options:{...options,...patch}}):setLocalOptions(patch);
  const selected=draft.export_ids, sizes=draft.export_sizes;
  const renders=project.renders.slice().sort((a,b)=>b.version.created-a.version.created||b.id.localeCompare(a.id));
  const sourceById=new Map(project.sources.map(s=>[s.id,s]));
  const keys=new Set<string>();
  // Newest finished version of every take group: one per walk direction or independent card.
  const latestIds=renders.filter(r=>{
    const source=sourceById.get(r.source);
    const key=source?takeGroup(source,actions):r.source;
    if(keys.has(key))return false;
    keys.add(key);return true;
  }).map(r=>r.id);
  const exporting=!!progress;
  const with64=new Set(renders.filter(r=>r.variants.some(v=>v.size===64)).map(r=>r.id));
  const missing64=(ids:string[])=>sizes.includes(64)&&ids.some(id=>!with64.has(id));
  const save=async(ids:string[])=>{
    const [folder]=await window.studio.choose('folder');
    if(folder)await background('sprites.export',{project:project.id,folder,ids,sizes,...options});
  };
  const ready=sizes.length>0&&options.formats.length>0;
  return <div className="export-editor">
    <div className="inline wrap">
      {sizes.map(n=><span key={n} className="editor-tag mono">{n} × {n}</span>)}
      {options.formats.map(f=><span key={f} className="editor-tag">{t(`export.format.${f}`)}</span>)}
      {options.zip&&<span className="editor-tag">ZIP</span>}
      {options.metadata&&<span className="editor-tag">{t('export.metadataTag')}</span>}
      {!sizes.length&&<small className="muted">{t('editor.noSizes')}</small>}
    </div>
    {(missing64(latestIds)||missing64(selected))&&<small className="card-issue">{t('error.exportNeeds64')}</small>}
    {!renders.length?<div className="card-hint"><DownloadIcon size={16}/><small>{t('export.empty')}</small></div>:<>
      <Button disabled={busy||exporting||!ready||!latestIds.length||missing64(latestIds)} onClick={()=>void save(latestIds)}>
        <DownloadIcon/>{t('export.allLatest',{count:latestIds.length})}</Button>
      <div className="inline wrap"><Button size="sm" variant="outline" onClick={()=>edit({export_ids:latestIds})}>{t('export.latest')}</Button>
        <Button size="sm" variant="ghost" onClick={()=>edit({export_ids:[]})}>{t('export.clear')}</Button></div>
    </>}
    {progress&&<ProgressLine progress={progress}/>}
    <div className="inline wrap">
      <Button size="sm" variant="outline" disabled={busy||exporting||!selected.length||!ready||missing64(selected)} onClick={()=>void save(selected)}>
        <DownloadIcon/>{t('export.selected')} · {selected.length}</Button>
      <Dialog>
        <DialogTrigger asChild><Button size="sm" variant="ghost"><SlidersHorizontalIcon/>{t('editor.parameters')}</Button></DialogTrigger>
        <EditorDialog title={t('board.projectExport')} description={t('editor.exportHelp')}>
          <div className="editor-settings">
            <SizeChecks sizes={sizes} edit={next=>edit({export_sizes:next})}/>
            <fieldset className="export-formats"><legend>{t('export.formats')}</legend>
              {exportFormats.map(f=><Label key={f} className="toggle"><Checkbox checked={options.formats.includes(f)}
                onCheckedChange={value=>setOptions({formats:value===true?exportFormats.filter(x=>x===f||options.formats.includes(x))
                  :options.formats.filter(x=>x!==f)})}/>
                <span>{t(`export.format.${f}`)}<small>{t(`export.formatHelp.${f}`)}</small></span></Label>)}
              <Label className="toggle"><Checkbox checked={options.metadata} onCheckedChange={value=>setOptions({metadata:value===true})}/>
                <span>{t('export.metadata')}<small>{t('export.metadataHelp')}</small></span></Label>
              <Label className="toggle"><Checkbox checked={options.zip} onCheckedChange={value=>setOptions({zip:value===true})}/>
                <span>{t('export.zip')}<small>{t('export.zipHelp')}</small></span></Label>
            </fieldset>
            {!options.formats.length&&<small className="card-issue">{t('export.noFormat')}</small>}
            {renders.length>0&&<div className="export-list">{renders.map(r=><Label className="toggle export-row" key={r.id}>
              <Checkbox checked={selected.includes(r.id)} onCheckedChange={value=>edit({export_ids:value===true?[...selected,r.id]:selected.filter(id=>id!==r.id)})}/>
              <span>{renderTitle(t,project,r)} · {versionDate(locale,r.version)}</span>
            </Label>)}</div>}
          </div>
        </EditorDialog>
      </Dialog>
    </div>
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
      <Field label={t('pixel.clipName')}><Input value={name} placeholder={t('pixel.imported')} onChange={e=>setName(e.target.value)}/></Field>
      <Field label={t('masters.direction')}><NativeSelect value={direction} onChange={e=>setDirection(e.target.value as Direction)}>
        {directions.map(d=><option key={d} value={d}>{d} · {t(`direction.${d}`)}</option>)}
      </NativeSelect></Field>
      <Field label={t('pixel.inputType')}><NativeSelect value={mode} onChange={e=>setMode(e.target.value as Source['mode'])}>
        <option value="rgba">{t('pixel.transparent')}</option><option value="toonout">{t('pixel.opaque')}</option>
      </NativeSelect></Field>
      <Field label={t('pixel.fps')}><Input value={fps} onChange={e=>setFps(e.target.value)}/></Field>
      <details><summary>{t('pixel.externalAdvanced')}</summary>
        <Field label={t('pixel.seconds')}><Input placeholder="1/24,1/24,…" value={times} onChange={e=>setTimes(e.target.value)}/></Field>
        <Button variant="outline" size="sm" onClick={async()=>{const [path]=await window.studio.choose('graph');if(path)setGraph(path);}}>{t(graph?'pixel.changeWorkflow':'pixel.attachWorkflow')}</Button>
      </details>
      <Button disabled={busy} onClick={()=>void submit()}><ImagesIcon/>{t('pixel.choosePngs')}</Button>
    </div>
  </DialogContent></Dialog>;
}
