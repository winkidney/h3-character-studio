import {defaultSpriteSizes, isDirectionalMotion, spriteSizes, type ExportSize} from './types';
import type {MessageKey} from './i18n';
import type {Problem} from './i18n';
import type {ActionNode, CanvasDraft, Direction, Job, JobState, MotionOptions, PixelSettings, Project, PromptLayer, Render, Source, State} from './types';

export const designId='design';
export const firstActionId='actions';
export const exportId='export';
export const postId='postprocess';
export const cadenceId='cadence';
export const pixelId=(branch:string)=>'pixel-'+branch;
const active=new Set<JobState>(['queued','running','cancelling','reconcile','unknown']);
export const taskActive=(job:Job)=>active.has(job.state);

export function canvasDraft(saved:Partial<CanvasDraft>):CanvasDraft {
  const sizes=saved.export_sizes;
  // Before 0.6.1 the worker saved the default sizes into every project, so that value cannot mean a choice.
  const legacy=sizes?.length===defaultSpriteSizes.length&&defaultSpriteSizes.every(n=>sizes.includes(n));
  return {recipes:saved.recipes??{},inputs:saved.inputs??{},export_ids:saved.export_ids??[],export_skip:saved.export_skip??[],
    ...(sizes&&!legacy?{export_sizes:sizes}:{}),...(saved.export_options?{export_options:saved.export_options}:{})};
}

/** Sizes to export: the chosen ones, or else every size all chosen versions were processed at. */
export function exportSizes(draft:CanvasDraft, chosen:Render[]):ExportSize[] {
  if(draft.export_sizes)return draft.export_sizes;
  if(!chosen.length)return [...defaultSpriteSizes];
  return spriteSizes.filter(size=>chosen.every(r=>r.variants.some(v=>v.size===size)));
}

export function branchFor(source:Source, actions:ActionNode[]) {
  const id=source.provenance.action_id;
  // Derived sources without an action (external matte of an imported clip) stay beside their original.
  return id&&actions.some(action=>action.id===id)?id:source.provenance.branch??source.id;
}

export function takeGroup(source:Source, actions:ActionNode[]) {
  const action=actions.find(row=>row.id===source.provenance.action_id);
  return !action?source.provenance.branch??source.id:isDirectionalMotion(action.common.action)?`${action.id}/${source.direction}`:action.id;
}

/** The raw version a finishing card works on: the pinned one, or the newest of its branch. */
export function rawChoice(branch:string, sources:Source[], inputs:Record<string,string>) {
  const pinned=sources.find(source=>source.id===inputs[branch]);
  return {source:pinned??sources[0] as Source|undefined, pinned:!!pinned};
}

export const renderOrder=(a:Render,b:Render)=>b.version.created-a.version.created||b.id.localeCompare(a.id);

export function renderGroup(render:Render, sources:Map<string,Source>, actions:ActionNode[]) {
  const source=sources.get(render.source);
  return source?takeGroup(source,actions):render.source;
}

export type ExportPick={group:string; render:Render; pinned:boolean; skipped:boolean; count:number};

/** One finished version per take group: the pinned one, or the newest. Export and the finishing cards both show this. */
export function exportPicks(project:Project, actions:ActionNode[], draft:CanvasDraft):ExportPick[] {
  const sources=new Map(project.sources.map(source=>[source.id,source]));
  const pins=new Set(draft.export_ids), skip=new Set(draft.export_skip);
  const groups=new Map<string,{latest:Render;pinned?:Render;count:number}>();
  for(const render of project.renders.slice().sort(renderOrder)){
    const group=renderGroup(render,sources,actions);
    const row=groups.get(group);
    if(!row)groups.set(group,{latest:render,pinned:pins.has(render.id)?render:undefined,count:1});
    else {row.count++;if(!row.pinned&&pins.has(render.id))row.pinned=render;}
  }
  return [...groups].map(([group,row])=>({group,render:row.pinned??row.latest,pinned:!!row.pinned,
    skipped:skip.has(group),count:row.count}));
}

/** Why an unpinned export row falls back to an older finished version than the newest work on its take group. */
export function exportFreshness(project:Project, actions:ActionNode[], draft:CanvasDraft, pick:ExportPick) {
  if(pick.pinned)return undefined;
  const sources=project.sources.filter(source=>takeGroup(source,actions)===pick.group);
  const ids=new Set(sources.map(source=>source.id));
  const after=pick.render.version.created;
  // A raw version pinned on the finishing card was chosen on purpose: only work on it is news, not newer raw clips.
  const pinned=Object.values(draft.inputs).find(id=>ids.has(id));
  const newer=project.jobs.filter(job=>job.kind==='pixels'&&!!job.source&&(pinned?job.source===pinned:ids.has(job.source))
    &&job.id!==pick.render.id&&job.created>after).sort((a,b)=>b.created-a.created)[0];
  if(newer&&taskActive(newer))return 'export.staleRunning' as const;
  if(newer?.state==='failed')return 'export.staleFailed' as const;
  if(newer?.state==='cancelled'||newer?.state==='interrupted')return 'export.staleCancelled' as const;
  if(pinned)return undefined;
  const latest=sources.slice().sort((a,b)=>b.version.created-a.version.created)[0];
  // A raw clip processed before, whose finished versions were removed since, is not unprocessed.
  if(latest&&latest.id!==pick.render.source&&latest.version.created>after
    &&!project.jobs.some(job=>job.kind==='pixels'&&job.source===latest.id))
    return 'export.staleUnprocessed' as const;
  return undefined;
}

/** Pin one finished version for its take group, or follow the newest again (id null). */
export function pinRender(draft:CanvasDraft, project:Project, actions:ActionNode[], group:string, id:string|null):CanvasDraft {
  const sources=new Map(project.sources.map(source=>[source.id,source]));
  const inGroup=new Set(project.renders.filter(r=>renderGroup(r,sources,actions)===group).map(r=>r.id));
  return {...draft,export_ids:[...draft.export_ids.filter(pin=>!inGroup.has(pin)),...(id?[id]:[])]};
}

export function selectedDirections(action:ActionNode,project:Project) {
  return action.directions.length?action.directions:(Object.keys(project.masters) as Direction[]).slice(0,1);
}

export function sourceOrder(a:Source,b:Source) {
  return (b.version?.created??0)-(a.version?.created??0)||b.id.localeCompare(a.id);
}

export function branchSources(project:Project, actions:ActionNode[]) {
  const branches=new Map(actions.map(action=>[action.id,[] as Source[]]));
  for(const source of project.sources){
    const id=branchFor(source,actions);
    if(!branches.has(id))branches.set(id,[]);
    branches.get(id)!.push(source);
  }
  for(const sources of branches.values())sources.sort(sourceOrder);
  return branches;
}

// An empty card seed means each direction uses its recommended seed.
const validSeed=(seed:string)=>seed===''||/^[0-9]{1,20}$/.test(seed)&&BigInt(seed)<(1n<<64n);
const between=(v:number,min:number,max:number)=>Number.isFinite(v)&&v>=min&&v<=max;
const multiple=(v:number,min:number,step:number)=>between(v,min,4096)&&v%step===0;

export function actionIssue(action:ActionNode, project:Project, options:MotionOptions, global:PromptLayer,
  chosen=selectedDirections(action,project)):Problem|undefined {
  const missing=chosen.filter(d=>!project.masters[d]);
  if(missing.length)return {key:'board.needDirections',values:{directions:missing.join(' · ')}};
  const c=action.common;
  const override=(d:Direction)=>isDirectionalMotion(c.action)?action.overrides[d]:undefined;
  if(action.legacy_prompt||chosen.some(d=>override(d)?.legacy_prompt))return {key:'prompt.legacyBlocked'};
  if(c.action==='custom'&&!action.prompt_layer.detailed_description?.trim()&&!global.detailed_description?.trim())
    return {key:'board.needPrompt'};
  if(action.use_identity){
    const identity=project.images.find(img=>img.id===(c.identity_id||project.identity));
    if(identity&&chosen.some(d=>{
      const master=project.images.find(img=>img.id===project.masters[d]);
      const id=override(d)?.view_id||action.view_id||master?.provenance.source;
      const view=project.images.find(img=>img.id===id)??master;
      return view?.sha256===identity.sha256;
    }))return {key:'h3.sameReference'};
  }
  return actionIssues(action,options,chosen)[0];
}

/** Problems with individual motion settings, in the order the settings dialog shows them. */
export function actionIssues(action:ActionNode, options:MotionOptions, chosen:Direction[]=action.directions):Problem[] {
  const c=action.common, out:Problem[]=[];
  const add=(field:string,label:MessageKey,key:string,values?:Problem['values'])=>out.push({field,label,key,values});
  if(!action.name.trim())add('name','action.name','field.empty');
  else if(action.name.length>80)add('name','action.name','field.tooLong',{max:80});
  if(!chosen.length)add('directions','inputs.directions','field.pickOne');
  const seeds=[c.seed,...chosen.map(d=>isDirectionalMotion(c.action)?action.overrides[d]?.seed??c.seed:c.seed)];
  for(const [key,values] of [['frames',options.frames],['width',options.canvas],['height',options.canvas]] as const)
    if(!values.includes(c[key]))add(key,`h3.${key}`,'field.choose');
  if(!Number.isInteger(c.steps)||!between(c.steps,1,100))add('steps','h3.steps','field.integerRange',{min:1,max:100});
  if(!between(c.fps,1,60))add('fps','h3.outputFps','field.range',{min:1,max:60});
  if(!seeds.every(validSeed))add('seed','h3.seed','action.invalid.seed');
  if(!/^(?:auto|neutral|#[0-9a-f]{6})$/i.test(c.background))add('background','h3.background','action.invalid.background');
  if(!options.samplers.includes(c.sampler))add('sampler','h3.sampler','field.choose');
  if(!options.schedulers.includes(c.scheduler))add('scheduler','h3.scheduler','field.choose');
  if(!between(c.denoise,Number.MIN_VALUE,1))add('denoise','h3.denoise','field.rangeAbove',{min:0,max:1});
  if(!multiple(c.tile_size,64,32))add('tile_size','h3.tileSize','action.invalid.multiple',{min:64,step:32});
  if(!multiple(c.overlap,0,32)||c.overlap*4>c.tile_size)
    add('overlap','h3.overlap','action.invalid.overlap',{max:Math.floor(c.tile_size/4/32)*32||0});
  if(!multiple(c.temporal_size,8,4))add('temporal_size','h3.temporalSize','action.invalid.multiple',{min:8,step:4});
  if(!multiple(c.temporal_overlap,4,4)||c.temporal_overlap*2>c.temporal_size)
    add('temporal_overlap','h3.temporalOverlap','action.invalid.temporalOverlap',{max:Math.floor(c.temporal_size/2/4)*4||4});
  return out;
}

const integerList=(text:string)=>text.split(',').map(x=>/^[-+]?\d+$/.test(x.trim())?Number(x):NaN);
const integerIn=(value:unknown,min:number,max:number):value is number=>
  typeof value==='number'&&Number.isInteger(value)&&value>=min&&value<=max;

function validRegions(value:string, sizes:readonly ExportSize[]) {
  try{
    const parsed=JSON.parse(value);
    if(!parsed||typeof parsed!=='object'||Array.isArray(parsed)||
      Object.keys(parsed).some(key=>!['canvas','rectangles','reference_alpha_margin'].includes(key)))return false;
    const {canvas,rectangles,reference_alpha_margin:margin}=parsed;
    if(!Array.isArray(canvas)||canvas.length!==2||!canvas.every(n=>integerIn(n,1,2048))||
      !Array.isArray(rectangles)||rectangles.length<1||rectangles.length>32)return false;
    const [w,h]=canvas;
    if(margin!==undefined&&(!integerIn(margin,0,16)||sizes.some(s=>canvas.some(n=>margin*s%n!==0))))return false;
    return rectangles.every(box=>Array.isArray(box)&&box.length===4&&box.every((n,i)=>
      integerIn(n,0,canvas[i%2])&&sizes.every(s=>n*s%canvas[i%2]===0))
      &&box[0]<box[2]&&box[1]<box[3]&&box[2]<=w&&box[3]<=h);
  }catch{return false;}
}

export function pixelIssue(settings:PixelSettings, state:State, mode:Source['mode'], source?:Source):Problem|undefined {
  return pixelIssues(settings,state,mode,source)[0];
}

/** Problems with individual finishing settings; crop, range and timing need the raw clip. */
export function pixelIssues(settings:PixelSettings, state:State, mode:Source['mode'], source?:Source):Problem[] {
  const out:Problem[]=[];
  const add=(field:string,label:MessageKey,key:string,values?:Problem['values'])=>out.push({field,label,key,values});
  const sizes:readonly ExportSize[]=settings.sizes??defaultSpriteSizes;
  if(!sizes.length||sizes.some(size=>!spriteSizes.includes(size)))add('sizes','pixel.outputSizes','field.pickOne');
  const params=state.pixel_options;
  if(mode==='toonout'){
    const limit=params.max_edge_fit_error;
    const edge=settings.edge??String(limit.default);
    if(!edge.trim()||!between(Number(edge),limit.min,limit.max))add('edge','pixel.edgeFitLimit','field.range',{min:limit.min,max:limit.max});
    if(settings.finish??params.edge_finish_defaults.toonout){
      for(const [key,control] of Object.entries(params.dark_edge_repair)){
        const text=settings.repair?.[key as keyof NonNullable<PixelSettings['repair']>];
        if(text===undefined)continue;
        const value=Number(text);
        if(!text.trim()||!between(value,control.min,control.max)||(control.integer?!Number.isInteger(value):value<=control.min))
          add('repair.'+key,`pixel.repair.${key}` as MessageKey,control.integer?'field.integerRange':'field.rangeAbove',
            {min:control.min,max:control.max});
      }
    }
  }
  if(settings.pivot?.trim()){
    const step=sizes.includes(64)?4:2;
    const pivot=integerList(settings.pivot);
    if(pivot.length!==2||pivot.some(n=>!between(n,0,255)||n%step!==0))add('pivot','pixel.pivot','pixel.invalid.pivot',{step});
  }
  if(settings.regions?.trim()&&!validRegions(settings.regions,sizes))add('regions','pixel.regions','pixel.invalid.regions');
  if(!source)return out;
  const count=source.frames.length;
  const start=settings.start?.trim()?integerList(settings.start)[0]:0;
  const end=settings.stop?.trim()?integerList(settings.stop)[0]:count;
  const startOk=!settings.start?.includes(',')&&between(start,0,count-2);
  if(!startOk)add('start','pixel.start','field.integerRange',{min:0,max:count-2});
  if(settings.stop?.includes(',')||!between(end,(startOk?start:0)+2,count))
    add('stop','pixel.end','field.integerRange',{min:(startOk?start:0)+2,max:count});
  if(settings.durations?.trim()){
    const values=integerList(settings.durations);
    if(values.length!==end-start||values.some(n=>!between(n,1,65535)))
      add('durations','pixel.durations','pixel.invalid.durations',{count:Math.max(0,end-start)});
  }
  const [w,h]=source.size;
  if(settings.crop?.trim()){
    const box=integerList(settings.crop);
    const [x,y,r,b]=box;
    if(box.length!==4||!between(x,0,w)||!between(y,0,h)||!between(r,x+256,w)||!between(b,y+256,h)||r-x!==b-y)
      add('crop','pixel.squareCrop','pixel.invalid.crop',{width:w,height:h});
  }else if(Math.min(w,h)<256)add('crop','pixel.squareCrop','pixel.invalid.small',{width:w,height:h});
  return out;
}
