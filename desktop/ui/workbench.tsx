import {isDirectionalMotion} from './types';
import {useEffect, useRef, useState} from 'react';
import {ArrowDownRightIcon, CopyIcon, FilmIcon, ImagesIcon, ListChecksIcon, PlusIcon, Trash2Icon} from 'lucide-react';
import {Button} from '@/components/ui/button';
import {Dialog, DialogClose, DialogTrigger} from '@/components/ui/dialog';
import {Canvas, StatusPill, type CardFocus, type CardLink, type CardSpec} from './canvas';
import {branchFor, branchSources, designId, exportId, exportPicks, firstActionId, pinRender, pixelId, pixelIssue, postId, rawChoice,
  renderGroup, renderOrder, exportSizes, takeGroup, taskActive} from './canvas-model';
import {InlinePreview, PlaybackProvider, PreviewContent} from './clip-preview';
import {ExportCard, FinishingCard, SourceImport, useExportOptions} from './finishing';
import {EditorDialog} from './editor-dialog';
import {Blocked, blockTitle, type Block} from './blocked';
import {FrozenDetails, renderTitle, sourceTitle} from './history';
import {useI18n} from './i18n';
import {directionImage, ReferenceCard} from './inputs';
import {MotionEditor} from './motion-editor';
import {importClip, motionRefsId, motionRefStep, ReferenceMotionCard, ReferenceMotionDialog} from './reference-motion';
import {TaskCenter} from './queue';
import {NextStep} from './onboarding';
import {PostprocessCard} from './postprocess';
import {currentStep, exportBlocker, exportStep, motionStep, pixelStep, postStep, referenceStep} from './steps';
import {Rail} from './rail';
import {RemovedButton, useRemove} from './removal';
import {asset, directions, type ActionNode, type ActionTemplate, type CanvasDraft, type Direction, type EditableRecipe, type Invoke, type Job,
  type JobDetails, type Motion, type MotionSource, type MotionSubmission, type PixelSettings, type Project, type Source, type State, type Workspace} from './types';

const uid=()=> 'r-'+crypto.randomUUID().replaceAll('-','');
const sharedPixel:PixelSettings={};
const fromVideoPrompt='The character performs the movement of the reference motion in full, keeping their own outfit, '+
  'proportions and props.';
const independentMotions=['idle-breathe','idle-look','idle-tail','dance','custom'] as const;

// Stays clickable when blocked: the dialog then says why no motion can be added.
function AddMotion({templates,block,offerWalk,add,fromVideo}:{
  templates:ActionTemplate[];block?:Block;offerWalk:boolean;add:(kind:Motion,template?:ActionTemplate)=>void;fromVideo:()=>void;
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
        <DialogClose asChild><Button variant="outline" onClick={fromVideo} data-testid="add-from-video">
          <FilmIcon/>{t('motionRef.createFromVideo')}</Button></DialogClose>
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
  const [motionRef,setMotionRef]=useState<string>();
  const exportLocal=useExportOptions();
  const remove=useRemove(run);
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
  const chosenRenders=picks.filter(p=>!p.skipped).map(p=>p.render);
  const sourceById=new Map(project.sources.map(source=>[source.id,source]));
  const addAction=(kind:Motion,template?:ActionTemplate,copy?:ActionNode,source?:MotionSource)=>{
    if(!canAdd)return;
    const {direction:_,view_id:__,prompt:___,prompt_mode:____,...defaults}=state.h3_options.defaults;
    const preferred=template?.direction??direction;
    const node:ActionNode=copy?{...copy,id:uid(),name:t('action.copyName',{name:copy.name}).slice(0,80)}:
      {id:uid(),name:template?.name[locale]??t(`motion.${kind}`),
        directions:isDirectionalMotion(kind)?readyDirections:[readyDirections.includes(preferred)?preferred:readyDirections[0]],
        common:{...defaults,...template?.settings,action:kind,...source?.kind==='skeleton'?{anchor_end:false}:{}},
        loop:template?.loop??true,use_identity:true,view_id:'',prompt_layer:template?.prompt_layer??{},overrides:{},
        // The reference carries the movement; this starting prompt only has to say so, and the user refines it.
        ...source?{motion_source:source,name:t('motionRef.cardName'),prompt_layer:{detailed_description:fromVideoPrompt}}:{}};
    update(current=>{
      const canvas=current.canvas_draft;
      const recipe=copy?canvas.recipes[copy.id]:kind==='run'?{edge:'0.08'}:undefined;
      return {...current,action_nodes:[...current.action_nodes,node],
        canvas_draft:recipe?{...canvas,recipes:{...canvas.recipes,[node.id]:recipe}}:canvas};
    });
    jump(node.id);
  };
  // Removing is not undoable, so it asks first; raw clips the motion already made stay, each on its own finishing card.
  const removeAction=(id:string)=>{
    const name=actions.find(row=>row.id===id)?.name||t('action.newName');
    const clips=branches.get(id)?.length??0;
    const tasks=project.jobs.filter(job=>job.kind==='h3'&&job.action_id===id&&taskActive(job)).length;
    const notes=[clips&&t('action.removeKeeps',{count:clips}),tasks&&t('action.removeTasks',{count:tasks})].filter(Boolean);
    if(!window.confirm([t('action.removeConfirm',{name}),...notes].join('\n\n')))return;
    dropAction(id);
  };
  const dropAction=(id:string)=>update(current=>{
    const {inputs,recipes}=current.canvas_draft;
    const nextInputs={...inputs}, nextRecipes={...recipes};
    delete nextInputs[id];delete nextRecipes[id];
    if(inputs[id])nextInputs[inputs[id]]=inputs[id];
    if(recipes[id])for(const source of branches.get(id)??[])nextRecipes[source.id]=recipes[id];
    return {...current,action_nodes:current.action_nodes.filter(a=>a.id!==id),
      canvas_draft:{...current.canvas_draft,inputs:nextInputs,recipes:nextRecipes}};
  });
  // No id imports a new clip first; the dialog then walks it from interval to approval.
  const openMotionRef=async(id?:string)=>{
    const ref=id??await importClip(run);
    if(ref)setMotionRef(ref);
  };
  const addFromVideo=async()=>{
    if(!canAdd)return;
    const ref=await importClip(run);
    if(!ref)return;
    addAction('custom',undefined,undefined,{kind:'skeleton',ref,strength:1,clean:false});
    setMotionRef(ref);
  };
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
  card({id:designId,kind:'reference',title:t('inputs.references'),position:{x:0,y:0},step:referenceStep(project),
    body:<ReferenceCard project={project} direction={direction} select={setDirection} name={workspace.name} busy={busy}
      onName={name=>update(current=>({...current,name}))} run={run} onPreset={onPreset}
      global={global} onGlobal={global_prompt=>update(current=>({...current,global_prompt}))}
      drafts={actions.flatMap(a=>[a.view_id,a.common.identity_id,...Object.values(a.overrides).map(o=>o?.view_id)])
        .filter((id):id is string=>!!id)}/>});
  // Only projects that use reference motion show its card; the "add motion" dialog and motion cards lead to it.
  if(project.reference_motions.length)card({id:motionRefsId,kind:'reference',title:t('motionRef.cardTitle'),position:{x:0,y:760},
    step:motionRefStep(project,actions),
    body:<ReferenceMotionCard project={project} actions={actions} busy={busy} open={id=>void openMotionRef(id)}
      onImport={()=>void openMotionRef()}/>});

  const actionById=new Map(actions.map(action=>[action.id,action]));
  const finishLinks:string[]=[];
  let index=0;
  if(!actions.length){
    card({id:firstActionId,kind:'motion',title:t('board.motionTitle'),position:{x:382,y:0},
      step:canAdd?{status:'todo'}:{status:'waiting',waitingFor:designId},
      body:<div className="locked-card"><AddMotion templates={state.action_templates} block={addBlock} offerWalk add={addAction}
        fromVideo={()=>void addFromVideo()}/></div>});
    links.push({from:designId,to:firstActionId});
  }
  // Every card shows from the start, so the whole flow is visible; cards whose earlier step is not done wait, greyed
  // out, but their settings can be prepared (a finishing recipe is frozen by "Generate & finish").
  for(const [id,sources] of branches){
    const action=actionById.get(id);
    const y=index++*440, recipe=canvas.recipes[id]??sharedPixel;
    const {source:current,pinned}=rawChoice(id,sources,canvas.inputs);
    const overrides=current?workspace.pixel_draft[current.id]??sharedPixel:sharedPixel;
    const loop=action?.loop??sources[0]?.provenance.loop??true;
    const settings=current?{loop:current.provenance.loop??loop,...recipe,...overrides}:{loop,...recipe};
    const group=current&&takeGroup(current,actions);
    const groupRenders=group?project.renders.filter(r=>renderGroup(r,sourceById,actions)===group).sort(renderOrder):[];
    if(action){
      const latest=sources[0];
      const duplicate={run:canAdd?()=>addAction(action.common.action,undefined,action):undefined,block:addBlock};
      card({id,kind:'motion',title:action.name||t('action.newName'),position:{x:382,y},
        menu:[{label:t('action.duplicate'),icon:<CopyIcon/>,run:()=>duplicate.run?.(),blocked:duplicate.run?undefined:blockTitle(t,addBlock)},
          {label:t('action.remove'),icon:<Trash2Icon/>,run:()=>removeAction(id),danger:true}],
        step:motionStep(action,project,state,global,sources,designId),
        body:<>
          <MotionEditor node={action} onChange={edit=>update(current=>({...current,action_nodes:current.action_nodes.map(row=>row.id===id?edit(row):row)}))}
            onDuplicate={duplicate}
            onRemove={()=>removeAction(id)} onQueue={row=>queue([row])}
            project={project} state={state} global={global} recipeIssue={pixelIssue(recipe,state,'toonout')} busy={busy} run={run}
            onH3Settings={onH3Settings} onFinishing={()=>jump(pixelId(id))} onReferences={()=>jump(designId)}
            onMotionRef={ref=>void openMotionRef(ref)}/>
          {latest&&<InlinePreview project={project} picked={'source:'+latest.id} player={id+'/motion'}>
            <Button size="icon-sm" variant="ghost" aria-label={t('history.process')} title={t('history.process')} onClick={()=>jump(pixelId(id))}><ArrowDownRightIcon/></Button>
          </InlinePreview>}
        </>});
      links.push({from:designId,to:id});
      if(action.motion_source&&project.reference_motions.some(row=>row.id===action.motion_source!.ref))
        links.push({from:motionRefsId,to:id});
    }
    const name=action?.name||sources[0]?.label||t('pixel.imported');
    // Clips left from a removed motion, or imported, have no motion card: this card is the only place to remove them.
    card({id:pixelId(id),kind:'pixels',title:t('board.finishTitle',{name}),position:{x:764,y},
      menu:action?undefined:[{label:t('remove.card'),icon:<Trash2Icon/>,danger:true,
        run:()=>void remove('source',sources.map(source=>source.id),'remove.cardConfirm',{name,count:sources.length})}],
      step:pixelStep(project,state,sources,current,settings,groupRenders,action?id:undefined),
      body:<FinishingCard project={project} state={state} branch={id} actions={actions} sources={sources} current={current} pinned={pinned}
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
        run={run} busy={busy} loop={loop}/>});
    if(action)links.push({from:id,to:pixelId(id)});
    finishLinks.push(id);
  }
  // Post-processing and export work on every finished version of the project, so each has one card.
  const before=finishLinks.length?pixelId(finishLinks.find(id=>(branches.get(id)?.length??0)>0)??finishLinks[0])
    :actions[0]?.id??firstActionId;
  card({id:postId,kind:'post',title:t('post.title'),position:{x:1146,y:0},step:postStep(project,before),
    body:<PostprocessCard project={project} run={run} busy={busy} locate={jump} finishing={before}/>});
  for(const id of finishLinks)links.push({from:pixelId(id),to:postId});
  if(!actions.length&&!finishLinks.length)links.push({from:firstActionId,to:postId});
  card({id:exportId,kind:'output',title:t('board.projectExport'),position:{x:1528,y:0},
    step:exportStep(project,exportBlocker(exportSizes(canvas,chosenRenders),canvas.export_options??exportLocal[0],
      chosenRenders),before),
    body:<ExportCard project={project} actions={actions} draft={canvas} edit={patch=>editCanvas(value=>({...value,...patch}))} local={exportLocal}
      run={run} background={background} progress={state.export_progress} busy={busy}/>});
  links.push({from:postId,to:exportId});

  const byId=new Map(cards.map(row=>[row.id,row]));
  const current=currentStep(cards);
  for(const row of cards){
    row.current=row.id===current?.id;
    const first=row.step.status==='waiting'&&row.step.waitingFor?byId.get(row.step.waitingFor):undefined;
    if(first)row.waiting={title:first.title,locate:()=>jump(first.id)};
  }
  for(const link of links){
    const from=byId.get(link.from), to=byId.get(link.to);
    link.style=from?.step.status==='off'||to?.step.status==='off'?'bypass':to?.step.status==='waiting'?'waiting'
      :from?.step.status==='done'?'done':undefined;
  }
  // Opening a project shows the card to work on next.
  const opened=useRef('');
  useEffect(()=>{
    if(opened.current===project.id)return;
    opened.current=project.id;
    if(current&&current.id!==designId)jump(current.id);
  });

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
          {cards.map(row=><Button className="rail-jump" key={row.id} size="sm" variant="ghost" onClick={()=>jump(row.id)}>
            <span>{row.title}</span><StatusPill step={row.step} kind={row.kind}/></Button>)}
        </div>
      </Rail>
      <Canvas cards={cards} links={links} focus={focus} move={(id,position)=>void run('project.position',{id,...position,canvas:true})}
        dark={dark} add={<AddMotion templates={state.action_templates} block={addBlock} offerWalk={needsWalk} add={addAction}
          fromVideo={()=>void addFromVideo()}/>} onImport={()=>setImporting(true)}
        tools={<RemovedButton project={project} run={run} busy={busy}/>}
        guide={<NextStep key={project.id} project={project} state={state} cards={cards} current={current} onJump={jump}
          onH3Settings={onH3Settings} onImport={()=>setImporting(true)} onResetSample={onResetSample}/>}/>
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
    <ReferenceMotionDialog project={project} state={state} id={motionRef} onClose={()=>setMotionRef(undefined)} run={run} busy={busy}/>
    <FrozenDetails project={project} value={frozen} onClose={()=>setFrozen(undefined)} run={run}
      nativeReady={state.h3?.phase==='ready'}/>
    <Dialog open={!!jobPreview} onOpenChange={open=>{if(!open)setJobPreview(undefined);}}>
      {jobPreview&&<PreviewContent project={project} picked={jobPreview.picked} title={jobPreview.title}/>}
    </Dialog>
  </PlaybackProvider>;
}
