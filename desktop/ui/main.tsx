import React, {useCallback, useEffect, useMemo, useState} from 'react';
import {createRoot} from 'react-dom/client';
import {Dialog, Tooltip} from 'radix-ui';
import {Background, Controls, Handle, MarkerType, Position, ReactFlow, useNodesState,
  type Node, type NodeProps} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import './studio.css';
import {Preview} from './preview';
import {asset, directions, fields, names, type Direction, type Motion, type NodeId, type Project, type State, type Template} from './types';

type Invoke = (method: string, params?: Record<string,unknown>) => Promise<unknown>;
type Stage = Node<{index:string;title:string;caption:string;image?:string;icons?:string[];badge:string;active:boolean;branch?:boolean}, 'stage'>;
const titles: Record<NodeId,string> = {design:'Character design',masters:'Direction masters',actions:'H3 motion',pixel:'Pixel finishing',export:'Sprite export'};
const stages = Object.keys(titles) as NodeId[];
const motions: Motion[] = ['walk','idle-breathe','idle-look','dance'];
const numberList = (text:string) => text.split(',').map(v=>Number(v.trim()));

function Card({data}:NodeProps<Stage>) {
  return <article className={'stage-card'+(data.active?' current':'')+(data.branch?' branch-card':'')}>
    {data.index!=='01'&&<Handle type="target" position={Position.Left} isConnectable={false}/>}
    <div className="stage-head"><span>{data.index}</span><b>{data.title}</b></div>
    <div className="stage-art checker">{data.image?<img src={data.image} alt="" draggable={false}/>:
      <div className="stage-symbol">{data.icons?.map((symbol,i)=><span key={i}>{symbol}</span>)}</div>}</div>
    <div className="stage-caption">{data.caption}</div><div className="stage-badge">{data.badge}</div>
    {data.index!=='05'&&<Handle type="source" position={Position.Right} isConnectable={false}/>}
  </article>;
}
const nodeTypes={stage:Card};
const edges=stages.slice(1).map((target,i)=>({id:`flow-${target}`,source:stages[i],target,
  markerEnd:{type:MarkerType.ArrowClosed,color:'#88a689'},style:{stroke:'#88a689',strokeWidth:2}}));

function Canvas({project,selected,branch,select,run,actions}:{project:Project;selected:NodeId;branch:string;
  select:(id:string)=>void;run:Invoke;actions:State['actions']}) {
  const makeNodes=useCallback(()=>{
    const hero=project.images.find(a=>a.id===project.selected) ?? project.images[0];
    const latest=project.renders.at(-1);
    const currentSource=project.sources.at(-1);
    const thumbs=[hero?.path,project.images.find(a=>a.id===project.masters.S)?.path,
      currentSource?.frames[0]?.path,latest?.variants[0]?.frames[0]?.path,latest?.variants[0]?.atlas];
    const captions=['Define a look. Keep every take.','Confirm the avatar from eight views.','Queue walks, idles and short dance.','Recover color. Fit to a fixed grid.','Hand off atlas, frames and timing.'];
    const badges=[project.selected?'DESIGN SELECTED':'TEMPLATE READY',`${Object.keys(project.masters).length}/8 APPROVED`,
      `${project.sources.length} SOURCES`,`${project.renders.length} VERSIONS`,latest?'128 + 256 PX':'AWAITING SPRITES'];
    const icons=[['✦'],['↖','↑','↗','←','⊕','→','↙','↓','↘'],['▷','▷','▷'],['▦'],['⇥']];
    const base=stages.map((id,i):Stage=>({id,type:'stage',position:project.positions[id] || {x:i*270,y:[55,15,78,28,68][i]},
      data:{active:id===selected,index:String(i+1).padStart(2,'0'),title:titles[id],caption:captions[i],
        image:thumbs[i]?asset(project.id,thumbs[i]!):undefined,badge:badges[i],icons:icons[i]}}));
    return [...base,...project.branches.map((b,i):Stage=>({id:b.id,type:'stage',position:project.positions[b.id] ||
      {x:386+i%3*236,y:379+Math.floor(i/3)*155},data:{index:`B${i+1}`,title:`${actions[b.action]} · ${b.direction}`,
      caption:`${b.width} px · ${b.frames} frames`,badge:'ACTION BRANCH',active:branch===b.id,branch:true}}))];
  },[project,selected,branch,actions]);
  const [nodes,setNodes,onNodesChange]=useNodesState<Stage>(makeNodes());
  useEffect(()=>setNodes(previous=>makeNodes().map(node=>{
    const local=previous.find(n=>n.id===node.id);
    return local ? {...node,dragging:local.dragging,position:local.position} : node;
  })),[makeNodes,setNodes]);
  return <div className="canvas" aria-label="Workflow canvas">
    <div className="canvas-tab"><span className="signal"/> PRODUCTION CANVAS <span className="muted">/ {project.name}</span></div>
    <ReactFlow nodes={nodes} edges={[...edges,...project.branches.flatMap(b=>[
      {id:`in-${b.id}`,source:'actions',target:b.id,style:{stroke:'#c0a481',strokeWidth:2}},
      {id:`out-${b.id}`,source:b.id,target:'pixel',style:{stroke:'#c0a481',strokeWidth:2}},
    ])]} nodeTypes={nodeTypes} onNodesChange={onNodesChange}
      onNodeClick={(_,n)=>select(n.id)} onNodeDragStop={(_,n)=>{void run('project.position',{id:n.id,...n.position});}}
      onNodeDoubleClick={(_,n)=>select(n.id)} nodesConnectable={false} edgesFocusable={false}
      onSelectionChange={({nodes:s})=>{if(s[0])select(s[0].id);}} className="dark" fitView zoomOnDoubleClick={false}
      minZoom={.2} maxZoom={1.6} fitViewOptions={{padding:.16,maxZoom:.9}} deleteKeyCode={null}>
      <Background color="#4a5549" gap={22} size={1.4}/><Controls showInteractive={false}/>
    </ReactFlow>
  </div>;
}

function Inspector({project,panel,branchId,run,state,onStage,onPick,chooseBranch}:{project:Project;panel:NodeId;branchId:string;run:Invoke;state:State;
  onStage:(x:NodeId)=>void;onPick:(id:string)=>void;chooseBranch:(id:string)=>void}) {
  const [draft,setDraft]=useState(project.draft);
  const [name,setName]=useState(project.name);
  const [copy,setCopy]=useState('');
  const [direction,setDirection]=useState<Direction>('S');
  const [motion,setMotion]=useState<Motion>('walk');
  const [prompt,setPrompt]=useState('');
  const [width,setWidth]=useState(768);
  const [count,setCount]=useState(56);
  const [steps,setSteps]=useState(40);
  const [seed,setSeed]=useState('41');
  const [background,setBackground]=useState('auto');
  const [sourceId,setSourceId]=useState('');
  const [sourceLabel,setSourceLabel]=useState('Imported animation');
  const [sourceMode,setSourceMode]=useState('rgba');
  const [fps,setFps]=useState('24');
  const [times,setTimes]=useState('');
  const [graph,setGraph]=useState('');
  const [start,setStart]=useState('');
  const [stop,setStop]=useState('');
  const [crop,setCrop]=useState('');
  const [pivot,setPivot]=useState('128,240');
  const [editTime,setEditTime]=useState('');
  const [regions,setRegions]=useState('');
  const [loop,setLoop]=useState(true);
  const [exports,setExports]=useState<string[]>([]);
  const [native,setNative]=useState('');
  const snapshot=JSON.stringify(project.draft);
  useEffect(()=>{setDraft(JSON.parse(snapshot) as Template);},[snapshot]);
  useEffect(()=>{setName(project.name);},[project.name]);
  const branch=project.branches.find(b=>b.id===branchId);
  const branchSnapshot=JSON.stringify(branch||null);
  useEffect(()=>{
    const entry=JSON.parse(branchSnapshot);
    if(entry){setMotion(entry.action);setDirection(entry.direction);setPrompt(entry.prompt);setWidth(entry.width);
      setCount(entry.frames);setSteps(entry.steps);setSeed(entry.seed);setBackground(entry.background||'auto');}
  },[branchSnapshot]);
  const source=project.sources.find(s=>s.id===sourceId) ?? project.sources.at(-1);
  const candidates=project.images.filter(i=>i.provenance.provider!=='approved-master' && !project.references.includes(i.id));
  const doneH3=project.jobs.filter(j=>j.kind==='h3'&&j.state==='done');
  const usable=state.models.ready&&state.pack.ready;
  const openFile=async(kind:'png'|'graph')=>(await window.studio.choose(kind))[0];
  const importPng=async(role:string)=>{const path=await openFile('png'); if(path)await run('image.import',{path,role,direction});};
  const save=()=>run('project.edit',{name,draft});
  const queue=async(all:boolean)=>{
    const clips=all?[...directions.map(d=>({action:'walk',direction:d})),...motions.slice(1).map(action=>({action,direction}))]:[{action:motion,direction,prompt}];
    await run('h3.enqueue',{clips,width,frames:count,steps,seed,background});
  };
  const importFrames=async()=>{
    const paths=(await window.studio.choose('frames')).sort(new Intl.Collator(undefined,{numeric:true}).compare);
    if(paths.length)await run('source.import',{paths,direction,mode:sourceMode,label:sourceLabel,fps,
      ...(times.trim()?{durations:times.split(',').map(s=>s.trim())}:{}),...(graph?{workflow:graph}:{})});
  };
  const submitPixels=()=>source&&run('pixels.enqueue',{source:source.id,options:{loop,pivot:numberList(pivot),
    ...(crop.trim()?{crop:numberList(crop)}:{}),...(start?{start:Number(start)}:{}),...(stop?{stop:Number(stop)}:{}),
    ...(editTime.trim()?{durations_ms:numberList(editTime)}:{}),...(regions.trim()?{motion_regions:regions}:{})}});
  const chooseDirection=<label>Direction<select value={direction} onChange={e=>setDirection(e.target.value as Direction)}>
    {directions.map(d=><option key={d} value={d}>{d} · {names[d]}</option>)}
  </select></label>;
  return <aside className="inspector">
    <div className="eyebrow">STAGE {String(stages.indexOf(panel)+1).padStart(2,'0')}</div>
    <h2>{titles[panel]}</h2>
    {panel==='design'&&<>
      <p>Write a reusable brief. Generate a take or bring your own character art.</p>
      <label>Project name<input value={name} onChange={e=>setName(e.target.value)}/></label>
      {fields.map(key=><label key={key}>{key}<textarea rows={key==='notes'?2:1} value={draft[key]} onChange={e=>setDraft({...draft,[key]:e.target.value})}/></label>)}
      <button onClick={()=>{void save();}}>Save brief</button>
      <div className="inline"><input aria-label="Template copy name" placeholder="Name a template copy" value={copy} onChange={e=>setCopy(e.target.value)}/>
      <button disabled={!copy.trim()} onClick={async()=>{if(await save())await run('project.saveTemplate',{title:copy});}}>Save copy</button></div>
      <button className="primary" onClick={async()=>{if(await save())await run('image.generate');}}>✦ Generate character</button>
      <div className="inline"><button onClick={()=>void importPng('candidate')}>Import PNG</button><button onClick={()=>void importPng('reference')}>+ Reference</button></div>
      <small>{project.references.length} reference image(s) · up to three attached</small>
      {candidates.length>0&&<div className="picker-grid" aria-label="Design candidates">{candidates.slice().reverse().map(img=><button key={img.id}
        className={project.selected===img.id?'picked':''} title={img.label} onClick={()=>void run('image.select',{id:img.id})}>
        <img src={asset(project.id,img.path)} alt={img.label}/><span>{project.selected===img.id?'Selected':img.label}</span></button>)}</div>}
      <button onClick={()=>onStage('masters')}>Set up direction masters →</button>
    </>}
    {panel==='masters'&&<>
      <p>Approve one independent view per direction. A prepared master keeps the same frame and foot baseline.</p>
      {chooseDirection}
      <div className="compass" aria-label="Direction masters">{directions.map(d=>{
        const entry=project.images.find(a=>a.id===project.masters[d]);
        return <button key={d} className={direction===d?'picked':''} aria-label={names[d]} onClick={()=>setDirection(d)}>
          {entry&&<img src={asset(project.id,entry.path)} alt=""/>}<span>{d} {entry?'✓':'·'}</span></button>;
      })}</div>
      <button onClick={()=>void importPng('master')}>Import {direction} master PNG</button>
      <button disabled={!project.selected} onClick={()=>void run('image.generate',{kind:'direction',directions:[direction]})}>✦ Generate {direction} candidate</button>
      <button disabled={!project.selected||Object.keys(project.masters).length===8} onClick={()=>void run('image.generate',{kind:'direction',directions:directions.filter(d=>!project.masters[d])})}>Queue missing direction candidates</button>
      {project.selected&&<button onClick={()=>void run('image.master',{id:project.selected,direction})}>Use selected design as {direction} master</button>}
      <div className="picker-grid">{candidates.filter(i=>i.provenance.direction===direction&&i.provenance.design===project.selected).map(img=><button key={img.id}
        onClick={()=>void run('image.master',{id:img.id,direction})}><img src={asset(project.id,img.path)} alt=""/><span>Approve {direction}</span></button>)}</div>
      <button className="primary" onClick={()=>onStage('actions')}>Choose motion →</button>
    </>}
    {panel==='actions'&&<>
      <p>Run one clip or queue a full pack from the approved views.</p>
      <label>Action branch<select aria-label="Action branch" value={branchId} onChange={e=>chooseBranch(e.target.value)}>
        <option value="">Default motion settings</option>{project.branches.map(b=><option value={b.id} key={b.id}>{state.actions[b.action]} · {b.direction}</option>)}
      </select></label>
      {!usable&&<p className="notice">Finish CUDA runtime and model setup to run H3. Offline previews still work.</p>}
      <label>Motion<select value={motion} onChange={e=>setMotion(e.target.value as Motion)}>{motions.map(m=><option key={m} value={m}>{state.actions[m]}</option>)}</select></label>
      {chooseDirection}
      <label>Motion notes <textarea rows={2} placeholder="Optional motion instruction" value={prompt} onChange={e=>setPrompt(e.target.value)}/></label>
      <details><summary>H3 parameters</summary>
        <label>Canvas<select value={width} onChange={e=>setWidth(+e.target.value)}>{[256,384,512,640,768,896,1024].map(n=><option key={n}>{n}</option>)}</select></label>
        <label>Frames<select value={count} onChange={e=>setCount(+e.target.value)}>{Array.from({length:15},(_,i)=>22+i*17).map(n=><option key={n}>{n}</option>)}</select></label>
        <label>Sampling steps<input type="number" min={1} max={100} value={steps} onChange={e=>setSteps(+e.target.value)}/></label>
        <label>Seed<input inputMode="numeric" value={seed} onChange={e=>setSeed(e.target.value)}/></label>
        <label>Background<select value={background} onChange={e=>setBackground(e.target.value)}>
          <option value="auto">Automatic foreground protection</option><option value="neutral">Neutral gray · ToonOut only</option>
        </select></label>
      </details>
      <div className="inline">
        <button onClick={()=>void run('project.branch',{action:motion,direction,prompt,width,frames:count,steps,seed,background})}>Add action branch</button>
        {branch&&<><button onClick={()=>void run('project.branch',{id:branch.id,action:motion,direction,prompt,width,frames:count,steps,seed,background})}>Save branch</button>
          <button onClick={async()=>{await run('project.branch',{id:branch.id,remove:true});chooseBranch('');}}>Remove branch</button></>}
      </div>
      <button className="primary" disabled={!usable||!project.masters[direction]} onClick={()=>void queue(false)}>Queue {state.actions[motion]} · {direction}</button>
      <button disabled={!usable||Object.keys(project.masters).length!==8} onClick={()=>void queue(true)}>Queue 8 walks + 3 extra clips</button>
      <details><summary>Advanced · native ComfyUI</summary>
        <p>Open a separate copy. Unrecognized custom nodes belong in your own ComfyUI installation.</p>
        <select aria-label="Native workflow source" value={native} onChange={e=>setNative(e.target.value)}>
          <option value="">Open without a workflow</option>{doneH3.map(j=><option key={j.id} value={j.id}>{j.label}</option>)}
        </select><button disabled={!usable} onClick={()=>void run('native.open',{job:native||null})}>Open native ComfyUI ↗</button>
        {state.native_active&&<button onClick={()=>void run('native.resume')}>Return to Studio dispatch</button>}
      </details>
    </>}
    {panel==='pixel'&&<>
      <p>Keep source colors and the same anchor throughout the clip. Resize directly to 128 and 256 px.</p>
      <label>Source animation<select aria-label="Source animation" value={source?.id||''} onChange={e=>setSourceId(e.target.value)}>
        {!project.sources.length&&<option value="">No source yet</option>}{project.sources.map(s=><option key={s.id} value={s.id}>{s.label} · {s.frames.length} frames</option>)}</select></label>
      {source&&<small>{source.size.join(' × ')} · {source.mode==='rgba'?'Prepared RGBA':'ToonOut'} · {source.provenance.provider}</small>}
      <details open={!project.sources.length}><summary>Import original PNG frames</summary>
        <label>Clip name<input value={sourceLabel} onChange={e=>setSourceLabel(e.target.value)}/></label>
        {chooseDirection}
        <label>Input type<select value={sourceMode} onChange={e=>setSourceMode(e.target.value)}><option value="rgba">Already transparent (RGBA)</option><option value="toonout">Opaque (ToonOut)</option></select></label>
        <label>Source FPS<input value={fps} onChange={e=>setFps(e.target.value)}/></label>
        <label>Per-frame seconds (optional)<input placeholder="1/24,1/24,…" value={times} onChange={e=>setTimes(e.target.value)}/></label>
        <button onClick={async()=>{const path=await openFile('graph');if(path)setGraph(path);}}>{graph?'Change attached workflow':'Attach ComfyUI workflow (optional)'}</button>
        <button onClick={()=>void importFrames()}>Choose ordered PNG files</button>
      </details>
      <details><summary>Crop, pivot and timing</summary>
        <label>Square source crop<input placeholder="x0,y0,x1,y1 · default centered" value={crop} onChange={e=>setCrop(e.target.value)}/></label>
        <label>256 px pivot<input value={pivot} onChange={e=>setPivot(e.target.value)}/></label>
        <label>First frame (zero-based)<input type="number" min={0} placeholder="0" value={start} onChange={e=>setStart(e.target.value)}/></label>
        <label>End frame (exclusive)<input type="number" min={2} value={stop} placeholder={String(source?.frames.length||'')} onChange={e=>setStop(e.target.value)}/></label>
        <label>Override durations (ms)<input placeholder="41,42,…" value={editTime} onChange={e=>setEditTime(e.target.value)}/></label>
        <label>Keep motion in regions (JSON)<textarea placeholder='{"canvas":[128,128],"rectangles":[[32,32,96,118]]}' value={regions} onChange={e=>setRegions(e.target.value)}/></label>
        <label className="toggle"><input type="checkbox" checked={loop} onChange={e=>setLoop(e.target.checked)}/> Loop playback</label>
      </details>
      <button className="primary" disabled={!source} onClick={()=>void submitPixels()}>Render pixel version</button>
    </>}
    {panel==='export'&&<>
      <p>Choose versions to bundle. The export includes PNG frames, atlases, timing, directions and pivots.</p>
      {project.renders.length===0&&<p>No finished sprite version yet.</p>}
      {project.renders.map((r,i)=><div key={r.id} className="export-row"><label className="toggle">
        <input type="checkbox" checked={exports.includes(r.id)} onChange={e=>setExports(e.target.checked?[...exports,r.id]:exports.filter(id=>id!==r.id))}/>
          <span>{r.label}<small>v{i+1} · {r.frame_count} frames</small></span></label><button aria-label={`Preview ${r.label}`} onClick={()=>onPick(r.id)}>▶</button></div>)}
      <button className="primary" disabled={!project.renders.length} onClick={async()=>{
        const [folder]=await window.studio.choose('folder');const ids=exports.length?exports:project.renders.map(r=>r.id);
        if(folder)await run('sprites.export',{folder,ids});
      }}>{exports.length?'Export selected versions':'Export all versions'}</button>
    </>}
  </aside>;
}

function Setup({state,run}:{state:State;run:Invoke}) {
  const [message,setMessage]=useState('');
  return <div className="setup-body">
    <section><div className="eyebrow">01 / CHARACTER DESIGN</div><h3>Codex · ImageGen</h3>
      <p>Use the bundled Codex {state.codex_version} with a ChatGPT sign-in. Imported PNGs work without sign-in.</p>
      <div className="inline"><button onClick={()=>void run('codex.login')}>Sign in with ChatGPT ↗</button><button onClick={async()=>{
        const result=await run('codex.status') as {signed_in?:boolean}|undefined;
        if(result)setMessage(result.signed_in?'Signed in to Studio Codex.':'No Studio sign-in yet.');
      }}>Check sign-in</button></div>{message&&<p className="notice">{message}</p>}
    </section>
    <section><div className="eyebrow">02 / LOCAL MOTION</div><h3>H3 runtime <span className="chip">{state.pack.ready?'Ready':'Not installed'}</span></h3>
      <p>Optional NVIDIA CUDA pack for {state.pack.platform}. A compatible driver is required for inference.</p>
      <div className="inline"><button disabled={state.pack.ready||!!state.setup_progress} onClick={()=>void run('pack.install')}>Download runtime</button>
      <button disabled={state.pack.ready||!!state.setup_progress} onClick={async()=>{const [path]=await window.studio.choose('runtime');if(path)await run('pack.install',{path});}}>Import offline manifest</button></div>
    </section>
    <section><div className="eyebrow">03 / SHARED FILES</div><h3>Weight references <span className="chip">{state.models.ready?'Verified':'Needs setup'}</span></h3>
      <p>Reuse local files by reference. Downloading all four from upstream would use about 51.8 GB. No models download on launch.</p>
      <code title={state.models.root}>{state.models.root}</code>
      <ul>{state.models.files.map(model=><li key={model.id}><span>{model.id}</span><b>{model.status}</b></li>)}</ul>
      <div className="inline"><button disabled={!!state.setup_progress} onClick={async()=>{const [path]=await window.studio.choose('folder');if(path)await run('models.register',{path});}}>Choose model folder</button>
      <button disabled={!!state.setup_progress||state.models.ready} onClick={()=>void run('models.register')}>Verify detected files</button>
      <button disabled={!!state.setup_progress||state.models.ready} onClick={()=>void run('models.download')}>Download missing</button></div>
    </section>
    {state.setup_progress&&<output className="notice" role="status">{state.setup_progress}</output>}
  </div>;
}

function App() {
  const [state,setState]=useState<State>();
  const [error,setError]=useState('');
  const [status,setStatus]=useState('');
  const [busy,setBusy]=useState(false);
  const [panel,setPanel]=useState<NodeId>('design');
  const [branch,setBranch]=useState('');
  const [picked,setPicked]=useState('');
  const [setup,setSetup]=useState(false);
  const [queue,setQueue]=useState(false);
  const refresh=useCallback(async()=>{
    try{setState(await window.studio.call('state'));}catch(e){setError(String(e));}
  },[]);
  useEffect(()=>{void refresh();const timer=setInterval(refresh,1300);return()=>clearInterval(timer);},[refresh]);
  const project=state?.project||null;
  const run:Invoke=async(method,params={})=>{
    if(busy && method!=='project.position')return;
    const silent=method==='project.position';
    if(!silent){setBusy(true);setError('');setStatus('');}
    try{
      const value=await window.studio.call<unknown>(method,{project:project?.id,...params});
      if(silent)return value;
      if(method==='sprites.export')setStatus('Saved to '+String(value));
      if(value&&typeof value==='object'&&'templates' in value)setState(value as State);
      else await refresh();
      return value;
    }catch(e){setError(String(e).replace(/^Error: Error invoking remote method '[^']+': Error: /,''));}
    finally{if(!silent)setBusy(false);}
  };
  const setStage=(id:NodeId)=>{setPanel(id);setBranch('');};
  const pickProject=async(kind:'new'|'open')=>{const [path]=await window.studio.choose('folder');if(path){setStage('design');await run('project.'+kind,{path});}};
  const recent=state?.recent||[];
  const orderedTemplates=useMemo(()=>[...(state?.templates||[]),...(project?.saved_templates||[])],[state?.templates,project?.saved_templates]);
  const activeCount=project?.jobs.filter(j=>['queued','running','reconcile','cancelling','unknown'].includes(j.state)).length||0;
  return <Tooltip.Provider delayDuration={300}><div className="shell" aria-busy={busy}>
    <header className="topbar">
      <div className="brand"><span className="logo">H<span>3</span></span><div>Character Studio<small>SPRITE WORKSHOP</small></div></div>
      <div className="project-title">{project?.name||'Start a workshop'}</div>
      <nav className="top-actions"><button onClick={()=>void pickProject('new')}>New project</button><button onClick={()=>void pickProject('open')}>Open</button>
        <button onClick={()=>setSetup(true)}>Setup</button><button onClick={()=>setQueue(true)} className={activeCount?'queue-live':''}>Queue <output>{activeCount}</output></button></nav>
    </header>
    {(error||status)&&<div className={'banner '+(error?'error':'')} role={error?'alert':'status'}>{error||status}<button aria-label="Dismiss notice" onClick={()=>{setError('');setStatus('');}}>×</button></div>}
    {!project ? <main className="welcome">
      <div className="welcome-grid"/><div className="welcome-content"><div className="eyebrow"><span className="signal"/> OFFLINE WORKSHOP · PREVIEW 0.2</div>
        <h1>A character.<br/>Every direction.</h1><p>Design, animate and finish game-ready sprites in a single production canvas.</p>
        <div className="welcome-actions"><button className="primary" onClick={()=>void run('project.sample')}>Open offline sample ↗</button><button onClick={()=>void pickProject('new')}>Create a project</button></div>
        {recent.length>0&&<div className="recent"><div className="eyebrow">RECENT PROJECTS</div>{recent.map(path=><button key={path} title={path} onClick={()=>void run('project.open',{path})}>{path.split(/[\\/]/).at(-1)} ↗</button>)}</div>}
      </div>
    </main>:<main className="desk">
      <aside className="library"><div className="eyebrow">SOURCE SHELF</div><h2>Project library</h2>
        <div className="shelf-caption">WORKFLOW</div>{stages.map((id,i)=><button key={id} className={'nav-item '+(panel===id?'picked':'')} onClick={()=>setStage(id)}><small>{i+1}</small>{titles[id]}</button>)}
        <div className="shelf-caption">BUILT-IN & SAVED TEMPLATES</div>{orderedTemplates.map((t,i)=><button key={t.id} className="template" onClick={async()=>{await run('project.template',{id:t.id});setPanel('design');}}>
          <span className={'swatch swatch-'+(i%3)}>{t.title.slice(0,1)}</span><span>{t.title}</span></button>)}
        <div className="shelf-caption">ASSETS</div><p className="library-detail">{project.images.length} images · {project.sources.length} motion sources</p>
        <button onClick={()=>void run('project.sample')}>Open offline sample</button>
      </aside>
      <div className="canvas-column"><Canvas key={project.id+project.branches.length} project={project} selected={panel} branch={branch}
        select={id=>{if(stages.includes(id as NodeId))setStage(id as NodeId);else{setPanel('actions');setBranch(id);}}} run={run} actions={state!.actions}/>
        <Preview key={project.id} project={project} picked={picked} onPick={setPicked}/></div>
      {state&&<Inspector key={project.id} project={project} panel={panel} branchId={branch} chooseBranch={setBranch} run={run} state={state} onStage={setStage} onPick={setPicked}/>}
    </main>}
    <Dialog.Root open={setup} onOpenChange={setSetup}><Dialog.Portal><Dialog.Overlay className="overlay"/><Dialog.Content className="dialog">
      <div className="dialog-head"><Dialog.Title>Workshop setup</Dialog.Title><Dialog.Close aria-label="Close setup">×</Dialog.Close></div>
      <Dialog.Description>Connect optional generation backends, or use the rest of the workspace offline.</Dialog.Description>
      {state&&<Setup state={state} run={run}/>}</Dialog.Content></Dialog.Portal></Dialog.Root>
    <Dialog.Root open={queue} onOpenChange={setQueue}><Dialog.Portal><Dialog.Overlay className="overlay"/><Dialog.Content className="queue-dialog">
      <div className="dialog-head"><Dialog.Title>Task queue</Dialog.Title><Dialog.Close aria-label="Close queue">×</Dialog.Close></div>
      <Dialog.Description>Each item retains the template, inputs and settings it was created with.</Dialog.Description>
      {state?.native_active&&<p className="notice">The native ComfyUI session holds the queue. <button onClick={()=>void run('native.resume')}>Return to Studio dispatch</button></p>}
      {project&&<button onClick={()=>void run('queue.pause',{paused:!project.paused})}>{project.paused?'Resume dispatch':'Pause dispatch'}</button>}
      {project?.jobs.length?project.jobs.map(job=><article className="task" key={job.id}>
        <div className="inline spread"><b>{job.label}</b><span className={'chip '+job.state}>{job.state}</span></div>
        <small>{job.kind} {job.detail?'· '+job.detail:''}</small>
        {['queued','running','reconcile'].includes(job.state)&&<button onClick={()=>void run('queue.cancel',{id:job.id})}>Cancel</button>}
        {['failed','cancelled','interrupted','unknown'].includes(job.state)&&<button onClick={()=>void run('queue.retry',{id:job.id})}>{job.state==='unknown'?'Find original task':'Retry as new version'}</button>}
      </article>):<p>No tasks in this project.</p>}
    </Dialog.Content></Dialog.Portal></Dialog.Root>
  </div></Tooltip.Provider>;
}

createRoot(document.getElementById('root')!).render(<App/>);
