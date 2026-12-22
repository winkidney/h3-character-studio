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
