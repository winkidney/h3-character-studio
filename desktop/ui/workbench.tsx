import {useState} from 'react';
import {ArrowDownRightIcon, FilmIcon, ImagesIcon, ListChecksIcon, LockKeyholeIcon} from 'lucide-react';
import {Button} from '@/components/ui/button';
import {Dialog} from '@/components/ui/dialog';
import {Canvas, type CardFocus, type CardLink, type CardSpec} from './canvas';
import {actionIssue, branchFor, branchSources, designId, exportId, firstActionId, pixelId, pixelIssue, taskActive} from './canvas-model';
import {InlinePreview, PlaybackProvider, PreviewContent} from './clip-preview';
import {ExportCard, FinishingCard, SourceImport} from './finishing';
import {FrozenDetails, renderTitle, sourceTitle} from './history';
import {translate, useI18n} from './i18n';
import {directionImage, ReferenceCard} from './inputs';
import {MotionEditor} from './motion-editor';
import {TaskCenter} from './queue';
import {Rail} from './rail';
import {asset, directions, type ActionNode, type CanvasDraft, type Direction, type EditableRecipe, type Invoke, type Job,
  type JobDetails, type MotionSubmission, type PixelSettings, type Project, type Source, type State, type Workspace} from './types';

const uid=()=> 'r-'+crypto.randomUUID().replaceAll('-','');
const sharedPixel:PixelSettings={};

export function Workbench({project,state,workspace,update,queue,run,busy,dark,tasks,toggleTasks,onPreset,onGuides}:{
  project:Project;state:State;workspace:Workspace;update:(edit:(previous:Workspace)=>Workspace)=>void;
  queue:(rows:MotionSubmission[])=>void;run:Invoke;busy:boolean;dark:boolean;tasks:boolean;toggleTasks:()=>void;
  onPreset:()=>void;onGuides:(count:number)=>void;
}) {
  const {t}=useI18n();
  const [assets,setAssets]=useState(false);
  const [importing,setImporting]=useState(false);
  const [direction,setDirection]=useState<Direction>('S');
  const [focus,setFocus]=useState<CardFocus>();
  const [jobPreview,setJobPreview]=useState<{picked:string;title:string}>();
  const [frozen,setFrozen]=useState<{info:JobDetails;job:Job}>();
  const actions=workspace.action_nodes;
  const canvas=workspace.canvas_draft;
  const branches=branchSources(project,actions);
  const readyDirections=directions.filter(d=>!!project.masters[d]);
  const canAdd=!!readyDirections.length&&actions.length<32;
  const jump=(id:string)=>setFocus(current=>({id,seq:(current?.seq??0)+1}));
  const editCanvas=(edit:(value:CanvasDraft)=>CanvasDraft)=>update(current=>({...current,canvas_draft:edit(current.canvas_draft)}));
  const bind=(branch:string,source:string)=>editCanvas(value=>({...value,inputs:{...value.inputs,[branch]:source}}));
  const addExport=(id:string)=>{
    editCanvas(value=>({...value,export_ids:value.export_ids.includes(id)?value.export_ids:[...value.export_ids,id]}));
    jump(exportId);
  };
  const addAction=(copy?:ActionNode)=>{
    if(!canAdd)return;
    const {direction:_,view_id:__,...defaults}=state.h3_options.defaults;
    const node:ActionNode=copy?{...copy,id:uid(),name:t('action.copyName',{name:copy.name}).slice(0,80)}:
      {id:uid(),name:t('action.newName'),directions:[readyDirections.includes(direction)?direction:readyDirections[0]],
        common:{...defaults,action:'custom'},loop:true,use_identity:true,overrides:{}};
    update(current=>({...current,action_nodes:[...current.action_nodes,node],
      canvas_draft:copy&&current.canvas_draft.recipes[copy.id]?{...current.canvas_draft,
        recipes:{...current.canvas_draft.recipes,[node.id]:current.canvas_draft.recipes[copy.id]}}:current.canvas_draft}));
    jump(node.id);
  };
  const removeAction=(id:string)=>update(current=>{
    const {inputs,recipes}=current.canvas_draft;
    const nextInputs={...inputs}, nextRecipes={...recipes};
    delete nextInputs[id];delete nextRecipes[id];
    if(inputs[id])nextInputs[inputs[id]]=inputs[id];
    if(recipes[id])for(const source of branches.get(id)??[])nextRecipes[source.id]=recipes[id];
    return {...current,action_nodes:current.action_nodes.filter(a=>a.id!==id),
      canvas_draft:{...current.canvas_draft,inputs:nextInputs,recipes:nextRecipes}};
  });
  const useRecipe=async(input:{job:string}|{source:string})=>{
    if(!canAdd)return;
    const recipe=await run('h3.recipe',input) as EditableRecipe|undefined;
    if(!recipe)return;
    const {direction,view_id,...common}=recipe.draft;
    const node:ActionNode={id:uid(),name:recipe.name,directions:[direction],common,loop:recipe.loop,
      use_identity:!!common.identity_id,overrides:view_id?{[direction]:{view_id}}:{}};
    update(current=>({...current,action_nodes:[...current.action_nodes,node]}));
    if(recipe.omitted_guides)onGuides(recipe.omitted_guides);
    jump(node.id);
  };

  const cards:CardSpec[]=[];
  const links:CardLink[]=[];
  const card=(entry:CardSpec)=>cards.push({...entry,position:project.canvas_positions[entry.id]??entry.position});
  const locked=(text:string)=><div className="locked-card" role="status"><LockKeyholeIcon size={16}/><p>{text}</p></div>;
  card({id:designId,kind:'reference',title:t('inputs.references'),position:{x:0,y:0},
    state:readyDirections.length?'ready':'draft',badge:readyDirections.length+'/8',
    body:<ReferenceCard project={project} direction={direction} select={setDirection} name={workspace.name} busy={busy}
      onName={name=>update(current=>({...current,name}))} run={run} onPreset={onPreset}/>});

  const actionById=new Map(actions.map(action=>[action.id,action]));
  let index=0, hasPixel=false, readyPixel=false;
  if(!actions.length){
    card({id:firstActionId,kind:'motion',title:t('stage.actions'),position:{x:382,y:0},state:canAdd?'draft':'locked',
      body:canAdd?<div className="locked-card"><Button onClick={()=>addAction()}>{t('action.new')}</Button></div>:locked(t('board.needReference'))});
    links.push({from:designId,to:firstActionId,locked:!canAdd});
  }
  for(const [id,sources] of branches){
    const action=actionById.get(id);
    if(action&&!readyDirections.length&&!sources.length&&id!==actions[0].id)continue;
    const y=index++*590, recipe=canvas.recipes[id]??sharedPixel;
    const issue=action&&actionIssue(action,project,state.h3_options);
    const bound=sources.find(source=>source.id===canvas.inputs[id]);
    const mode=bound?.mode??sources[0]?.mode??'toonout';
    const recipeReady=!pixelIssue(recipe,state,mode);
    if(action){
      const open=!!readyDirections.length||sources.length>0;
      const latest=sources[0];
      const active=project.jobs.filter(job=>job.action_id===id&&taskActive(job)).length;
      card({id,kind:'motion',title:action.name||t('action.newName'),position:{x:382,y},
        state:!open?'locked':issue?'draft':'ready',
        badge:active?t('board.activeBadge',{count:active}):undefined,
        body:open?<>
          <MotionEditor node={action} onChange={next=>update(current=>({...current,action_nodes:current.action_nodes.map(row=>row.id===id?next:row)}))}
            onDuplicate={canAdd?()=>addAction(action):undefined} onRemove={()=>removeAction(id)} onQueue={row=>queue([row])}
            project={project} state={state} recipeReady={!pixelIssue(recipe,state,'toonout')} busy={busy} run={run}/>
          {latest&&<InlinePreview project={project} picked={'source:'+latest.id} player={id+'/motion'}>
            <Button size="icon-sm" variant="ghost" aria-label={t('history.process')} title={t('history.process')} onClick={()=>jump(pixelId(id))}><ArrowDownRightIcon/></Button>
          </InlinePreview>}
        </>:locked(t('board.needReference'))});
      links.push({from:designId,to:id,locked:!open});
      if(!open)continue;
    }
    const open=!!sources.length||!issue;
    const name=action?.name||sources[0]?.label||t('pixel.imported');
    card({id:pixelId(id),kind:'pixels',title:t('board.finishTitle',{name}),position:{x:764,y},
      state:!open?'locked':recipeReady?'ready':'draft',
      body:open?<FinishingCard project={project} state={state} branch={id} sources={sources} bound={bound} recipe={recipe}
        overrides={bound?workspace.pixel_draft[bound.id]??sharedPixel:sharedPixel}
        onRecipe={patch=>editCanvas(value=>({...value,recipes:{...value.recipes,[id]:{...value.recipes[id],...patch}}}))}
        onVersion={patch=>{if(!bound)return;update(current=>{
          const pixel_draft={...current.pixel_draft};
          if(patch)pixel_draft[bound.id]={...pixel_draft[bound.id],...patch};
          else delete pixel_draft[bound.id];
          return {...current,pixel_draft};
        });}}
        onBind={source=>bind(id,source)} onExport={addExport} onUseRecipe={(source:Source)=>void useRecipe({source:source.id})}
        run={run} busy={busy} loop={action?.loop??sources[0]?.provenance.loop??true}/>:
        locked(issue?translate(t,issue):t('board.needAction'))});
    if(action)links.push({from:id,to:pixelId(id),locked:!open});
    if(open){hasPixel=true;readyPixel ||= recipeReady;}
  }
  if(hasPixel||project.renders.length>0){
    const open=readyPixel||project.renders.length>0;
    card({id:exportId,kind:'output',title:t('board.projectExport'),position:{x:1146,y:0},state:open?'ready':'locked',
      body:open?<ExportCard project={project} actions={actions} draft={canvas} edit={patch=>editCanvas(value=>({...value,...patch}))} run={run} busy={busy}/>:
        locked(t('board.needPixel'))});
    for(const [id,sources] of branches){
      const action=actionById.get(id);
      if(sources.length||(action&&!actionIssue(action,project,state.h3_options)))
        links.push({from:pixelId(id),to:exportId,locked:!open});
    }
  }

  const locate=(job:Job)=>{
    const render=job.kind==='pixels'?project.renders.find(r=>r.id===job.id):undefined;
    const source=project.sources.find(s=>s.id===(job.source??job.id));
    const node=job.kind==='h3'&&job.action_id&&actionById.has(job.action_id)?job.action_id:source?pixelId(branchFor(source,actions)):'';
    if(node)jump(node);
    if(render)setJobPreview({picked:render.id,title:renderTitle(t,project,render)});
    else if(source)setJobPreview({picked:'source:'+source.id,title:sourceTitle(t,source)});
  };
  return <PlaybackProvider>
    <main className="canvas-workspace">
      <Rail side="left" title={t('board.assets')} Icon={ImagesIcon} open={assets} toggle={()=>setAssets(!assets)}
        tools={<Button size="icon-sm" variant="ghost" aria-label={t('board.importShortcut')} title={t('pixel.import')} onClick={()=>setImporting(true)}><FilmIcon/></Button>}>
        <div className="assets-rail">
          <div className="eyebrow">{t('inputs.directions')} · {readyDirections.length}/8</div>
          <div className="asset-list">{readyDirections.map(d=>{
            const view=directionImage(project,d);
            return <Button key={d} size="sm" variant="ghost" onClick={()=>{setDirection(d);jump(designId);}}>
              {view&&<img src={asset(project.id,view.path)} loading="lazy" alt=""/>}{d} · {t(`direction.${d}`)}
            </Button>;
          })}</div>
          <div className="eyebrow">{t('board.outline')}</div>
          {cards.map(row=><Button className="rail-jump" key={row.id} size="sm" variant="ghost" onClick={()=>jump(row.id)}>{row.title}</Button>)}
        </div>
      </Rail>
      <Canvas cards={cards} links={links} focus={focus} move={(id,position)=>void run('project.position',{id,...position,canvas:true})}
        dark={dark} canAdd={canAdd} add={()=>addAction()} onImport={()=>setImporting(true)}/>
      <Rail side="right" title={t('queue.title')} Icon={ListChecksIcon} open={tasks} toggle={toggleTasks}>
        <TaskCenter project={project} state={state} run={run} busy={busy} locate={locate} actionIds={new Set(actionById.keys())} canRecipe={canAdd}
          recipe={job=>void useRecipe({job:job.id})}
          details={async job=>{
            const info=await run('h3.details',{job:job.id}) as JobDetails|undefined;
            if(info)setFrozen({info,job});
          }}/>
      </Rail>
    </main>
    <SourceImport open={importing} onOpen={setImporting} onImported={id=>jump(pixelId(id))} run={run} busy={busy}/>
    <FrozenDetails project={project} value={frozen} onClose={()=>setFrozen(undefined)} run={run}
      nativeReady={state.pack.ready&&state.models.ready}/>
    <Dialog open={!!jobPreview} onOpenChange={open=>{if(!open)setJobPreview(undefined);}}>
      {jobPreview&&<PreviewContent project={project} picked={jobPreview.picked} title={jobPreview.title}/>}
    </Dialog>
  </PlaybackProvider>;
}
