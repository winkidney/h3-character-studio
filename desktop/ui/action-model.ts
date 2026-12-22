import {isDirectionalMotion, type ActionNode, type ActionTemplate, type Direction, type DirectionOverride, type EditableRecipe, type Motion,
  type MotionDraft, type MotionSource, type Project, type Source, type Workspace} from './types';
import {branchSources} from './canvas-model';

// Draft edits to motions. The command line makes the same ones in src/rift_frame/studio/workspace_ops.py;
// tests/fixtures/workspace-cases.json holds both to the same results.

const fromVideoPrompt='The character performs the movement of the reference motion in full, keeping their own outfit, '+
  'proportions and props.';

/** A new motion card; `source` is the reference motion that drives it. */
export function newAction({id,kind,name,ready,preferred,defaults,template,source}:{id:string;kind:Motion;name:string;
  ready:Direction[];preferred:Direction;defaults:MotionDraft;template?:ActionTemplate;source?:MotionSource}):ActionNode {
  const {direction:_,view_id:__,prompt:___,prompt_mode:____,...common}=defaults;
  return {id,name,directions:isDirectionalMotion(kind)?ready:[ready.includes(preferred)?preferred:ready[0]],
    common:{...common,...template?.settings,action:kind,...source?.kind==='skeleton'?{anchor_end:false}:{}},
    loop:template?.loop??true,use_identity:true,view_id:'',prompt_layer:template?.prompt_layer??{},overrides:{},
    // The reference carries the movement; this starting prompt only has to say so, and the user refines it.
    ...source?{motion_source:source,prompt_layer:{detailed_description:fromVideoPrompt}}:{}};
}

export function addAction(draft:Workspace,node:ActionNode,copiedFrom?:string):Workspace {
  const canvas=draft.canvas_draft;
  const recipe=copiedFrom?canvas.recipes[copiedFrom]:node.common.action==='run'?{edge:'0.08'}:undefined;
  return {...draft,action_nodes:[...draft.action_nodes,node],
    canvas_draft:recipe?{...canvas,recipes:{...canvas.recipes,[node.id]:recipe}}:canvas};
}

/** Remove a motion; clips it made stay, each keeping the finishing recipe and the pinned raw version. */
export function dropAction(draft:Workspace,project:Project,id:string):Workspace {
  const {inputs,recipes}=draft.canvas_draft;
  const nextInputs={...inputs}, nextRecipes={...recipes};
  delete nextInputs[id];delete nextRecipes[id];
  if(inputs[id])nextInputs[inputs[id]]=inputs[id];
  if(recipes[id])for(const source of branchSources(project,draft.action_nodes).get(id)??[] as Source[])nextRecipes[source.id]=recipes[id];
  return {...draft,action_nodes:draft.action_nodes.filter(a=>a.id!==id),
    canvas_draft:{...draft.canvas_draft,inputs:nextInputs,recipes:nextRecipes}};
}

/** An editable motion card with the settings of one finished take. */
export function actionFromRecipe(recipe:EditableRecipe,id:string):ActionNode {
  const {direction,view_id,prompt:_,prompt_mode:__,...common}=recipe.draft;
  const directional=isDirectionalMotion(common.action);
  const delta={view_id:view_id||undefined,prompt_layer:recipe.direction_detail?{direction_detail:recipe.direction_detail}:undefined};
  return {id,name:recipe.name,directions:[direction],common,loop:recipe.loop,
    use_identity:recipe.use_identity,view_id:directional?'':view_id,
    prompt_layer:recipe.prompt_layer,legacy_prompt:recipe.legacy_prompt||undefined,legacy_full_body:recipe.legacy_full_body||undefined,
    overrides:directional?{[direction]:delta}:{}};
}

/** Pictures this motion uses instead of the project's. */
export function ownReferences(node:ActionNode):string[] {
  return [...new Set([node.view_id,node.use_identity?node.common.identity_id:'',
    ...Object.values(node.overrides).map(row=>row?.view_id)].filter((id):id is string=>!!id))];
}

/** The project's own picture of a direction as it was imported; the master is only its normalized copy. */
export function directionImage(project:Pick<Project,'images'|'masters'>,direction:Direction) {
  const master=project.images.find(image=>image.id===project.masters[direction]);
  return project.images.find(image=>image.id===master?.provenance.source)??master;
}

/** Same limit as references.NEAR: a figure this close to the canvas's usual height is not worth a question. */
export const isSmall=(height:number,standard:number)=>height<.95*standard;

/** The figure height in this motion's first frames, the canvas's usual one, and the directions that hold it down.
 *  Every direction of the project shares the height, as in reference.shared_motion_layout. */
export function firstFrame(project:Pick<Project,'images'|'masters'|'figure_sizes'>,node:ActionNode) {
  const directional=isDirectionalMotion(node.common.action);
  const square=Math.min(node.common.width,node.common.height);
  const views=(Object.keys(project.masters) as Direction[]).flatMap(direction=>{
    const pin=directional?node.overrides[direction]?.view_id:node.directions.includes(direction)?node.view_id:'';
    const image=(pin&&project.images.find(row=>row.id===pin))||directionImage(project,direction);
    const size=image&&project.figure_sizes[image.id];
    return image&&size?[{direction,image,size}]:[];
  });
  if(!views.length||!(square>=1))return null;
  const limit=Math.floor(7*square/8);
  const standard=Math.min(Math.floor(600*square/768),...views.map(({size:[w,h]})=>Math.floor(limit*h/w)));
  const kept=node.common.allow_upscale?[]:views.filter(({image})=>image.fit!=='canvas');
  return {height:Math.min(standard,...kept.map(({size})=>size[1])),standard,
    small:kept.filter(({size})=>isSmall(size[1],standard)).map(({direction})=>direction)};
}

/** Drop the motion's own pictures (only those in `images`, when given), so it uses the project's again. */
export function followProject(node:ActionNode,images?:string[]):ActionNode {
  const drop=(id?:string)=>!!id&&(!images||images.includes(id));
  const overrides:ActionNode['overrides']={};
  for(const [direction,row] of Object.entries(node.overrides) as [Direction,DirectionOverride][]){
    const {view_id,...rest}=row;
    const kept=view_id&&!drop(view_id)?row:rest;
    if(Object.keys(kept).length)overrides[direction]=kept;
  }
  return {...node,view_id:drop(node.view_id)?'':node.view_id,overrides,
    common:drop(node.common.identity_id)?{...node.common,identity_id:''}:node.common};
}

/** `limit` is the longest H3 length the new source covers, if it has one. */
export function withMotionSource(node:ActionNode,source:MotionSource|undefined,limit?:number):ActionNode {
  const common={...node.common};
  // A skeleton ends wherever the clip ends; pinning the last frame to the start pose would fight it.
  if(source?.kind==='skeleton'&&node.motion_source?.kind!=='skeleton')common.anchor_end=false;
  // A new reference starts at the longest length it covers; the user can shorten it when VRAM is tight.
  if(limit&&(source?.ref!==node.motion_source?.ref||common.frames>limit))common.frames=limit;
  return {...node,motion_source:source,common};
}
