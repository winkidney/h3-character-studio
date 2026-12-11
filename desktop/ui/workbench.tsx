import {isDirectionalMotion} from './types';
import {useState} from 'react';
import {ArrowDownRightIcon, FilmIcon, ImagesIcon, ListChecksIcon, LockKeyholeIcon, PlusIcon} from 'lucide-react';
import {Button} from '@/components/ui/button';
import {Dialog, DialogClose, DialogTrigger} from '@/components/ui/dialog';
import {Canvas, type CardFocus, type CardLink, type CardSpec} from './canvas';
import {actionIssue, branchFor, branchSources, designId, exportId, exportPicks, firstActionId, pinRender, pixelId, pixelIssue, rawChoice,
  renderGroup, renderOrder, selectedDirections, takeGroup, taskActive} from './canvas-model';
import {InlinePreview, PlaybackProvider, PreviewContent} from './clip-preview';
import {ExportCard, FinishingCard, SourceImport} from './finishing';
import {EditorDialog} from './editor-dialog';
import {Blocked, blockTitle, type Block} from './blocked';
import {FrozenDetails, renderTitle, sourceTitle} from './history';
import {explain, useI18n} from './i18n';
import {directionImage, ReferenceCard} from './inputs';
import {MotionEditor} from './motion-editor';
import {TaskCenter} from './queue';
import {NextStep} from './onboarding';
import {Rail} from './rail';
import {asset, directions, type ActionNode, type ActionTemplate, type CanvasDraft, type Direction, type EditableRecipe, type Invoke, type Job,
  type JobDetails, type Motion, type MotionSubmission, type PixelSettings, type Project, type Source, type State, type Workspace} from './types';

const uid=()=> 'r-'+crypto.randomUUID().replaceAll('-','');
const sharedPixel:PixelSettings={};
const independentMotions=['idle-breathe','idle-look','idle-tail','dance','custom'] as const;

// Stays clickable when blocked: the dialog then says why no motion can be added.
function AddMotion({templates,block,offerWalk,add}:{
  templates:ActionTemplate[];block?:Block;offerWalk:boolean;add:(kind:Motion,template?:ActionTemplate)=>void;
}) {
  const {t,locale}=useI18n();
  const offered:readonly Motion[]=offerWalk?['walk','run',...independentMotions]:['run',...independentMotions];
  const [open,setOpen]=useState(false);
  // The fix jumps to another card, so the dialog closes first or it would cover that card.
  const fix=block?.fix&&{...block.fix,run:()=>{setOpen(false);block.fix!.run();}};
  return <Dialog open={open} onOpenChange={setOpen}>
    <DialogTrigger asChild><Button variant="outline" size="sm" data-blocked={block?'true':undefined}
      title={blockTitle(t,block)}><PlusIcon/>{t('action.new')}</Button></DialogTrigger>
    <EditorDialog title={t('action.new')} description={t('motionCard.addHelp')}>
      {block?<Blocked block={{...block,fix}} testId="add-motion-blocked"/>:
      <div className="motion-template-list">
        {offered.map(kind=><DialogClose key={kind} asChild>
          <Button variant="outline" onClick={()=>add(kind)}>{t(`motion.${kind}`)}</Button>
        </DialogClose>)}
        {templates.map(template=><DialogClose key={template.id} asChild>
          <Button variant="outline" onClick={()=>add('custom',template)}>
            {template.name[locale]}<span className="editor-tag">{template.direction}</span>
          </Button>
        </DialogClose>)}
      </div>}
    </EditorDialog>
  </Dialog>;
}

export function Workbench({project,state,workspace,update,queue,run,background,busy,dark,tasks,toggleTasks,onPreset,onGuides,onH3Settings,onResetSample}:{
  project:Project;state:State;workspace:Workspace;update:(edit:(previous:Workspace)=>Workspace)=>void;
  queue:(rows:MotionSubmission[])=>void;run:Invoke;background:Invoke;busy:boolean;dark:boolean;tasks:boolean;toggleTasks:()=>void;
  onPreset:()=>void;onGuides:(count:number)=>void;onH3Settings:()=>void;onResetSample:()=>void;
}) {
  const {t,locale}=useI18n();
  const [assets,setAssets]=useState(false);
  const [importing,setImporting]=useState(false);
  const [direction,setDirection]=useState<Direction>('S');
  const [focus,setFocus]=useState<CardFocus>();
  const [jobPreview,setJobPreview]=useState<{picked:string;title:string}>();
  const [frozen,setFrozen]=useState<{info:JobDetails;job:Job}>();
  const actions=workspace.action_nodes;
  const canvas=workspace.canvas_draft;
  const global=workspace.global_prompt;
  const branches=branchSources(project,actions);
  const readyDirections=directions.filter(d=>!!project.masters[d]);
  const canAdd=!!readyDirections.length&&actions.length<32;
  const jumpTo=(id:string)=>setFocus(current=>({id,seq:(current?.seq??0)+1}));
  const addBlock:Block|undefined=!readyDirections.length?{reason:{key:'board.needReference'},
      fix:{label:t('board.toReferences'),run:()=>jumpTo(designId)}}
    :actions.length>=32?{reason:{key:'board.motionLimit',values:{max:32}}}:undefined;
  const needsWalk=!actions.some(row=>row.common.action==='walk');
  const jump=(id:string)=>setFocus(current=>({id,seq:(current?.seq??0)+1}));
  const editCanvas=(edit:(value:CanvasDraft)=>CanvasDraft)=>update(current=>({...current,canvas_draft:edit(current.canvas_draft)}));
  // Picking a raw version pins it; null follows the newest again.
  const pin=(branch:string,source:string|null)=>editCanvas(value=>{
    const inputs={...value.inputs};
    if(source)inputs[branch]=source;else delete inputs[branch];
    return {...value,inputs};
  });
  const picks=exportPicks(project,actions,canvas);
  const sourceById=new Map(project.sources.map(source=>[source.id,source]));
  const addAction=(kind:Motion,template?:ActionTemplate,copy?:ActionNode)=>{
    if(!canAdd)return;
    const {direction:_,view_id:__,prompt:___,prompt_mode:____,...defaults}=state.h3_options.defaults;
    const preferred=template?.direction??direction;
    const node:ActionNode=copy?{...copy,id:uid(),name:t('action.copyName',{name:copy.name}).slice(0,80)}:
      {id:uid(),name:template?.name[locale]??t(`motion.${kind}`),
        directions:isDirectionalMotion(kind)?readyDirections:[readyDirections.includes(preferred)?preferred:readyDirections[0]],
        common:{...defaults,...template?.settings,action:kind},loop:template?.loop??true,use_identity:true,
        view_id:'',prompt_layer:template?.prompt_layer??{},overrides:{}};
    update(current=>{
      const canvas=current.canvas_draft;
      const recipe=copy?canvas.recipes[copy.id]:kind==='run'?{edge:'0.08'}:undefined;
      return {...current,action_nodes:[...current.action_nodes,node],
        canvas_draft:recipe?{...canvas,recipes:{...canvas.recipes,[node.id]:recipe}}:canvas};
    });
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
    const {direction,view_id,prompt:_,prompt_mode:__,...common}=recipe.draft;
    const directional=isDirectionalMotion(common.action);
    const delta={view_id:view_id||undefined,prompt_layer:recipe.direction_detail?{direction_detail:recipe.direction_detail}:undefined};
    const node:ActionNode={id:uid(),name:recipe.name,directions:[direction],common,loop:recipe.loop,
      use_identity:!!common.identity_id,view_id:directional?'':view_id,
      prompt_layer:recipe.prompt_layer,legacy_prompt:recipe.legacy_prompt||undefined,legacy_full_body:recipe.legacy_full_body||undefined,
      overrides:directional?{[direction]:delta}:{}};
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
      onName={name=>update(current=>({...current,name}))} run={run} onPreset={onPreset}
      global={global} onGlobal={global_prompt=>update(current=>({...current,global_prompt}))}/>});

  const actionById=new Map(actions.map(action=>[action.id,action]));
  const finishLinks:string[]=[];
  let index=0, hasPixel=false, readyPixel=false;
  if(!actions.length){
    card({id:firstActionId,kind:'motion',title:t('stage.actions'),position:{x:382,y:0},state:canAdd?'draft':'locked',
      body:canAdd?<div className="locked-card"><AddMotion templates={state.action_templates} offerWalk add={addAction}/></div>:locked(t('board.needReference'))});
    links.push({from:designId,to:firstActionId,locked:!canAdd});
  }
  for(const [id,sources] of branches){
    const action=actionById.get(id);
    if(action&&!readyDirections.length&&!sources.length&&id!==actions[0].id)continue;
    const y=index++*440, recipe=canvas.recipes[id]??sharedPixel;
    const issue=action&&actionIssue(action,project,state.h3_options,global);
    // Ready when some chosen direction can be generated; the motion card names what blocks the rest.
    const configured=action&&selectedDirections(action,project)
      .some(d=>!actionIssue(action,project,state.h3_options,global,[d]));
    const {source:current,pinned}=rawChoice(id,sources,canvas.inputs);
    const mode=current?.mode??'toonout';
    const overrides=current?workspace.pixel_draft[current.id]??sharedPixel:sharedPixel;
    const loop=action?.loop??sources[0]?.provenance.loop??true;
    // The card's state follows the settings its render button would use.
    const recipeReady=!pixelIssue(current?{loop:current.provenance.loop??loop,...recipe,...overrides}:recipe,state,mode,current);
    const group=current&&takeGroup(current,actions);
    const groupRenders=group?project.renders.filter(r=>renderGroup(r,sourceById,actions)===group).sort(renderOrder):[];
    if(action){
      const open=!!readyDirections.length||sources.length>0;
      const latest=sources[0];
      const active=project.jobs.filter(job=>job.action_id===id&&taskActive(job)).length;
      card({id,kind:'motion',title:action.name||t('action.newName'),position:{x:382,y},
        state:!open?'locked':configured?'ready':'draft',
        badge:active?t('board.activeBadge',{count:active}):undefined,
        body:open?<>
          <MotionEditor node={action} onChange={edit=>update(current=>({...current,action_nodes:current.action_nodes.map(row=>row.id===id?edit(row):row)}))}
            onDuplicate={{run:canAdd?()=>addAction(action.common.action,undefined,action):undefined,block:addBlock}}
            onRemove={()=>removeAction(id)} onQueue={row=>queue([row])}
            project={project} state={state} global={global} recipeIssue={pixelIssue(recipe,state,'toonout')} busy={busy} run={run}
            onH3Settings={onH3Settings} onFinishing={()=>jump(pixelId(id))} onReferences={()=>jump(designId)}/>
          {latest&&<InlinePreview project={project} picked={'source:'+latest.id} player={id+'/motion'}>
            <Button size="icon-sm" variant="ghost" aria-label={t('history.process')} title={t('history.process')} onClick={()=>jump(pixelId(id))}><ArrowDownRightIcon/></Button>
          </InlinePreview>}
        </>:locked(t('board.needReference'))});
      links.push({from:designId,to:id,locked:!open});
      if(!open)continue;
    }
    const open=!!sources.length||!!configured;
    const name=action?.name||sources[0]?.label||t('pixel.imported');
    card({id:pixelId(id),kind:'pixels',title:t('board.finishTitle',{name}),position:{x:764,y},
      state:!open?'locked':recipeReady?'ready':'draft',
      body:open?<FinishingCard project={project} state={state} branch={id} actions={actions} sources={sources} current={current} pinned={pinned}
        renders={groupRenders} pick={picks.find(p=>p.group===group)} recipe={recipe} overrides={overrides}
        onRecipe={patch=>editCanvas(value=>({...value,recipes:{...value.recipes,[id]:{...value.recipes[id],...patch}}}))}
        onVersion={patch=>{if(!current)return;update(previous=>{
          const pixel_draft={...previous.pixel_draft};
          if(patch)pixel_draft[current.id]={...pixel_draft[current.id],...patch};
          else delete pixel_draft[current.id];
          return {...previous,pixel_draft};
        });}}
        onPin={source=>pin(id,source)} onPinRender={render=>{if(group)editCanvas(value=>pinRender(value,project,actions,group,render));}}
        onUseRecipe={(source:Source)=>void useRecipe({source:source.id})} onH3Settings={onH3Settings}
        run={run} busy={busy} loop={loop}/>:
        locked(issue?explain(t,issue):t('board.needAction'))});
    if(action)links.push({from:id,to:pixelId(id),locked:!open});
    if(open){hasPixel=true;readyPixel ||= recipeReady;finishLinks.push(id);}
  }
  if(hasPixel||project.renders.length>0){
    const open=readyPixel||project.renders.length>0;
    card({id:exportId,kind:'output',title:t('board.projectExport'),position:{x:1146,y:0},state:open?'ready':'locked',
      body:open?<ExportCard project={project} actions={actions} draft={canvas} edit={patch=>editCanvas(value=>({...value,...patch}))}
        background={background} progress={state.export_progress} busy={busy}/>:
        locked(t('board.needPixel'))});
    for(const id of finishLinks)links.push({from:pixelId(id),to:exportId,locked:!open});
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
        dark={dark} add={<AddMotion templates={state.action_templates} block={addBlock} offerWalk={needsWalk} add={addAction}/>} onImport={()=>setImporting(true)}
        guide={<NextStep key={project.id} project={project} state={state} references={readyDirections.length} onJump={jump}
          onH3Settings={onH3Settings} onImport={()=>setImporting(true)} onResetSample={onResetSample}
          targets={{references:designId,raw:actions[0]?.id??firstActionId,
            pixels:pixelId([...branches.entries()].find(([,rows])=>rows.length)?.[0]??actions[0]?.id??''),export:exportId}}/>}/>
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
      nativeReady={state.h3?.phase==='ready'}/>
    <Dialog open={!!jobPreview} onOpenChange={open=>{if(!open)setJobPreview(undefined);}}>
      {jobPreview&&<PreviewContent project={project} picked={jobPreview.picked} title={jobPreview.title}/>}
    </Dialog>
  </PlaybackProvider>;
}
