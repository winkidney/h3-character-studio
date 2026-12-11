import {defaultSpriteSizes, isDirectionalMotion, spriteSizes, type ExportSize} from './types';
import type {Message} from './i18n';
import type {ActionNode, CanvasDraft, Direction, Job, JobState, MotionOptions, PixelSettings, Project, PromptLayer, Source, State} from './types';

export const designId='design';
export const firstActionId='actions';
export const exportId='export';
export const pixelId=(branch:string)=>'pixel-'+branch;
const active=new Set<JobState>(['queued','running','cancelling','reconcile','unknown']);
export const taskActive=(job:Job)=>active.has(job.state);

export function canvasDraft(saved:Partial<CanvasDraft>):CanvasDraft {
  return {recipes:saved.recipes??{},inputs:saved.inputs??{},export_ids:saved.export_ids??[],
    export_sizes:saved.export_sizes??[...defaultSpriteSizes],...(saved.export_options?{export_options:saved.export_options}:{})};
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
  chosen=selectedDirections(action,project)):Message|undefined {
  const missing=chosen.filter(d=>!project.masters[d]);
  if(missing.length)return {key:'board.needDirections',values:{directions:missing.join(' · ')}};
  const c=action.common;
  if(!action.name.trim()||action.name.length>80||!chosen.length)return {key:'board.actionInvalid'};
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
  if(!chosen.every(d=>validSeed(override(d)?.seed??c.seed))||!validSeed(c.seed)||
      !options.canvas.includes(c.width)||!options.canvas.includes(c.height)||!options.frames.includes(c.frames)||
      !Number.isInteger(c.steps)||!between(c.steps,1,100)||!between(c.fps,1,60)||!between(c.denoise,Number.MIN_VALUE,1)||
      !options.samplers.includes(c.sampler)||!options.schedulers.includes(c.scheduler)||
      !multiple(c.tile_size,64,32)||!multiple(c.overlap,0,32)||c.overlap*4>c.tile_size||
      !multiple(c.temporal_size,8,4)||!multiple(c.temporal_overlap,4,4)||c.temporal_overlap*2>c.temporal_size||
      !/^(?:auto|neutral|#[0-9a-f]{6})$/i.test(c.background))return {key:'board.actionInvalid'};
  return undefined;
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

export function pixelIssue(settings:PixelSettings, state:State, mode:Source['mode'], source?:Source):Message|undefined {
  const invalid={key:'board.pixelInvalid'};
  const sizes:readonly ExportSize[]=settings.sizes??defaultSpriteSizes;
  if(!sizes.length||sizes.some(size=>!spriteSizes.includes(size)))return invalid;
  const params=state.pixel_options;
  if(mode==='toonout'){
    const edge=settings.edge??String(params.max_edge_fit_error.default);
    if(!edge.trim()||!between(Number(edge),params.max_edge_fit_error.min,params.max_edge_fit_error.max))return invalid;
    if(settings.finish??params.edge_finish_defaults.toonout){
      for(const [key,control] of Object.entries(params.dark_edge_repair)){
        const text=settings.repair?.[key as keyof NonNullable<PixelSettings['repair']>];
        if(text===undefined)continue;
        const value=Number(text);
        if(!text.trim()||!between(value,control.min,control.max)||
            (control.integer?!Number.isInteger(value):value<=control.min))return invalid;
      }
    }
  }
  if(settings.pivot?.trim()){
    const pivot=integerList(settings.pivot);
    if(pivot.length!==2||pivot.some(n=>!between(n,0,255)||n%(sizes.includes(64)?4:2)!==0))return invalid;
  }
  if(settings.regions?.trim()&&!validRegions(settings.regions,sizes))return invalid;
  if(!source)return undefined;
  const count=source.frames.length;
  const start=settings.start?.trim()?integerList(settings.start)[0]:0;
  const end=settings.stop?.trim()?integerList(settings.stop)[0]:count;
  if(settings.start?.includes(',')||settings.stop?.includes(',')||!between(start,0,count-2)||!between(end,start+2,count))return invalid;
  if(settings.durations?.trim()){
    const values=integerList(settings.durations);
    if(values.length!==end-start||values.some(n=>!between(n,1,65535)))return invalid;
  }
  const [w,h]=source.size;
  if(settings.crop?.trim()){
    const box=integerList(settings.crop);
    const [x,y,r,b]=box;
    if(box.length!==4||!between(x,0,w)||!between(y,0,h)||!between(r,x+256,w)||!between(b,y+256,h)||r-x!==b-y)return invalid;
  }else if(Math.min(w,h)<256)return invalid;
  return undefined;
}
