import {useEffect, useMemo, useState} from 'react';
import {asset, names, seconds, type Project} from './types';

export function Preview({project, picked, onPick}: {project:Project; picked:string; onPick:(v:string)=>void}) {
  const render = project.renders.find(r => r.id === picked) ?? project.renders.at(-1);
  const source = project.sources.find(s => s.id === render?.source);
  const [size,setSize] = useState(128);
  const [scale,setScale] = useState(1);
  const [frame,setFrame] = useState(0);
  const [play,setPlay] = useState(false);
  const [compare,setCompare] = useState(true);
  const [anchor,setAnchor] = useState(false);
  const [comparison,setComparison] = useState('');
  const variant = render?.variants.find(v=>v.size===size);
  const timingKey = variant?.frames.map(f=>f.duration).join(',') || '';
  const times = useMemo(() => timingKey ? timingKey.split(',').map(seconds) : [], [timingKey]);
  useEffect(()=>{setFrame(0);setPlay(false);},[render?.id,size]);
  useEffect(()=>{
    if (!play || !times.length) return;
    let tickId=0;
    let elapsed=0;
    let t0:number|undefined;
    const total=times.reduce((a,b)=>a+b,0);
    const tick=(t:number)=>{
      t0 ??= t;
      elapsed=(t-t0)/1000;
      if (render?.options.loop===false && elapsed>=total) {
        setFrame(times.length-1);setPlay(false);return;
      }
      let ix=0, remaining=elapsed%total;
      while (ix<times.length-1 && remaining>=times[ix]) remaining-=times[ix++];
      setFrame(ix);
      tickId=requestAnimationFrame(tick);
    };
    tickId=requestAnimationFrame(tick);
    return ()=>cancelAnimationFrame(tickId);
  },[play,times,render?.options.loop]);
  const chosen=variant?.frames[Math.min(frame,variant.frames.length-1)];
  const original = chosen && source?.frames[chosen.source_index ?? frame];
  const peers = project.renders.filter(r=>r.id!==render?.id && r.source===render?.source);
  const peer = peers.find(r=>r.id===comparison);
  const previous = chosen && peer?.variants.find(v=>v.size===size)?.frames.find(f=>f.source_index===chosen.source_index);
  const previews = render && chosen && variant;
  return <section className="preview" aria-label="Animation preview">
    <div className="preview-top">
      <div><div className="eyebrow">PLAYBACK BENCH</div><strong>Animation preview</strong></div>
      {previews && <>
        <select aria-label="Preview version" value={render.id} onChange={e=>onPick(e.target.value)}>
          {project.renders.map((r,i)=><option key={r.id} value={r.id}>{r.label} · {names[r.direction]} · v{i+1}</option>)}
        </select>
        <select aria-label="Sprite size" value={size} onChange={e=>setSize(Number(e.target.value))}><option value={128}>128 px</option><option value={256}>256 px</option></select>
        <select aria-label="Preview magnification" value={scale} onChange={e=>setScale(Number(e.target.value))}><option value={1}>1×</option><option value={2}>2×</option><option value={4}>4×</option></select>
        <label className="toggle"><input type="checkbox" checked={compare} onChange={e=>setCompare(e.target.checked)}/> Source</label>
        <label className="toggle"><input type="checkbox" checked={anchor} onChange={e=>setAnchor(e.target.checked)}/> Pivot</label>
        {peers.length>0&&<select aria-label="Compare processing version" value={peer?.id||''} onChange={e=>setComparison(e.target.value)}>
          <option value="">Compare another version</option>{peers.map(r=><option key={r.id} value={r.id}>v{project.renders.indexOf(r)+1} · {r.frame_count} frames</option>)}
        </select>}
      </>}
    </div>
    {previews ? <>
      <div className="preview-scroll">
        {compare && original && <figure><div className="checker pixel-screen" style={{width:size*scale,height:size*scale}}>
          <img alt="Original source frame" src={asset(project.id,original.path)}/>
        </div><figcaption>Source · frame {(chosen.source_index ?? frame)+1}</figcaption></figure>}
        <figure><div className="checker pixel-screen" style={{width:size*scale,height:size*scale}}>
          <img alt="Rendered sprite frame" src={asset(project.id,chosen.path)}/>
          {anchor && <i className="pivot" title="Foot pivot" style={{left:variant.pivot[0]*scale,top:variant.pivot[1]*scale}}/>}
        </div><figcaption>Sprite · {size} px · {render.visual_approval==='pending'?'unreviewed':render.visual_approval}</figcaption></figure>
        {peer&&<figure><div className="checker pixel-screen" style={{width:size*scale,height:size*scale}}>
          {previous?<img alt="Matched comparison frame" src={asset(project.id,previous.path)}/>:<small>No matching source frame</small>}
        </div><figcaption>Compare · v{project.renders.indexOf(peer)+1}</figcaption></figure>}
      </div>
      <div className="transport">
        <button aria-label={play?'Pause animation':'Play animation'} onClick={()=>setPlay(!play)}>{play?'Ⅱ':'▶'}</button>
        <button aria-label="Previous frame" onClick={()=>{setPlay(false);setFrame(Math.max(0,frame-1));}}>‹</button>
        <button aria-label="Next frame" onClick={()=>{setPlay(false);setFrame(Math.min(times.length-1,frame+1));}}>›</button>
        <input aria-label="Animation frame" type="range" min={0} max={times.length-1} value={frame} onChange={e=>{setPlay(false);setFrame(Number(e.target.value));}}/>
        <output>Frame {frame+1}/{times.length} · {(seconds(chosen.pts)*1000).toFixed(0)} ms</output>
      </div>
    </> : <p className="empty-preview">Run a pixel export or open the sample to scrub an animation here.</p>}
  </section>;
}
