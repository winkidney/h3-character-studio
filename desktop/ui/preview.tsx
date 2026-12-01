import {useEffect, useMemo, useState} from 'react';
import {Button} from '@/components/ui/button';
import {Checkbox} from '@/components/ui/checkbox';
import {Label} from '@/components/ui/label';
import {NativeSelect} from '@/components/ui/native-select';
import {clipTitle, knownMessage, useI18n} from './i18n';
import {asset, seconds, type Project} from './types';

export function Preview({project, picked, onPick}: {project:Project; picked:string; onPick:(v:string)=>void}) {
  const {t} = useI18n();
  const sampleStart = project.sources.find(s => s.direction === 'S' &&
    s.provenance.sample_recipe && s.provenance.action === 'walk');
  const requestedRender = project.renders.find(r => r.id === picked);
  const requestedRaw = project.sources.find(s => picked === `source:${s.id}`);
  const finishedSources = new Set(project.renders.map(r => r.source));
  const rawChoices = project.sources.filter(s => s === requestedRaw || (!s.provenance.sample && !finishedSources.has(s.id)));
  const latestSource = project.sources.at(-1);
  const raw = requestedRaw ?? (!requestedRender && latestSource && rawChoices.includes(latestSource) ? latestSource : undefined);
  const render = !raw ? requestedRender ??
    (sampleStart ? project.renders.find(r => r.source === sampleStart.id) : undefined) ?? project.renders.at(-1) : undefined;
  const source = project.sources.find(s => s.id === render?.source);
  const [size,setSize] = useState(128);
  const [scale,setScale] = useState(1);
  const [frame,setFrame] = useState(0);
  const [play,setPlay] = useState(false);
  const [compare,setCompare] = useState(true);
  const [anchor,setAnchor] = useState(false);
  const [comparison,setComparison] = useState('');
  const variant = render?.variants.find(v=>v.size===size);
  const frames = raw?.frames ?? variant?.frames;
  const timingKey = frames?.map(f=>f.duration).join(',') || '';
  const times = useMemo(() => timingKey ? timingKey.split(',').map(seconds) : [], [timingKey]);
  useEffect(()=>{setFrame(0);setPlay(false);},[render?.id,raw?.id,size]);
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
  const index=frames?.length?Math.min(frame,frames.length-1):0;
  const chosen=frames?.[index];
  const original = chosen && source?.frames[chosen.source_index ?? index];
  const peers = project.renders.filter(r=>r.id!==render?.id && r.source===render?.source);
  const peer = peers.find(r=>r.id===comparison);
  const previous = chosen && peer?.variants.find(v=>v.size===size)?.frames.find(f=>f.source_index===chosen.source_index);
  const approval = `preview.${render?.visual_approval}`;
  return <section className="preview" aria-label={t('preview.title')}>
    <div className="preview-top">
      <div><div className="eyebrow">{t('preview.eyebrow')}</div><strong>{t('preview.title')}</strong></div>
      {chosen && <>
        <NativeSelect size="sm" aria-label={t('preview.version')} value={raw?`source:${raw.id}`:render?.id} onChange={e=>onPick(e.target.value)}>
          {project.renders.map((r,i)=><option key={r.id} value={r.id}>{clipTitle(t,r.label,project.sources.find(s=>s.id===r.source))} · {t(`direction.${r.direction}`)} · v{i+1}</option>)}
          {rawChoices.map(s=><option key={s.id} value={`source:${s.id}`}>{t('preview.rawVersion',{label:clipTitle(t,s.label,s)})}</option>)}
        </NativeSelect>
        {variant&&<NativeSelect size="sm" aria-label={t('preview.size')} value={size} onChange={e=>setSize(Number(e.target.value))}>{[128,256].map(n=><option key={n} value={n}>{t('unit.px',{size:n})}</option>)}</NativeSelect>}
        <NativeSelect size="sm" aria-label={t('preview.magnification')} value={scale} onChange={e=>setScale(Number(e.target.value))}><option value={1}>1×</option><option value={2}>2×</option><option value={4}>4×</option></NativeSelect>
        {variant&&<><Label className="toggle"><Checkbox checked={compare} onCheckedChange={value=>setCompare(value===true)}/> {t('preview.source')}</Label>
          <Label className="toggle"><Checkbox checked={anchor} onCheckedChange={value=>setAnchor(value===true)}/> {t('preview.pivot')}</Label></>}
        {variant&&peers.length>0&&<NativeSelect size="sm" aria-label={t('preview.compare')} value={peer?.id||''} onChange={e=>setComparison(e.target.value)}>
          <option value="">{t('preview.another')}</option>{peers.map(r=><option key={r.id} value={r.id}>v{project.renders.indexOf(r)+1} · {t(`pixel.finish.${r.finishing?.mode??'nearest'}`)}</option>)}
        </NativeSelect>}
      </>}
    </div>
    {chosen ? <>
      <div className="preview-scroll">
        {raw&&<figure><div className="checker pixel-screen" style={{width:256*scale,height:256*scale}}>
          <img alt={t('preview.sourceFrame')} src={asset(project.id,chosen.path)}/>
        </div><figcaption>{t('preview.rawCaption',{width:raw.size[0],height:raw.size[1]})}</figcaption></figure>}
        {compare && original && <figure><div className="checker pixel-screen" style={{width:size*scale,height:size*scale}}>
          <img alt={t('preview.sourceFrame')} src={asset(project.id,original.path)}/>
        </div><figcaption>{t('preview.sourceCaption',{frame:(chosen.source_index ?? index)+1})}</figcaption></figure>}
        {variant&&<figure><div className="checker pixel-screen" style={{width:size*scale,height:size*scale}}>
          <img alt={t('preview.spriteFrame')} src={asset(project.id,chosen.path)}/>
          {anchor && <i className="pivot" title={t('preview.footPivot')} style={{left:variant.pivot[0]*scale,top:variant.pivot[1]*scale}}/>}
        </div><figcaption>{t('preview.spriteCaption',{size:t('unit.px',{size}),approval:t(knownMessage(approval)?approval:'preview.unreviewed')})}
          {render&&<> · {t(`pixel.finish.${render.finishing?.mode??'nearest'}`)}</>}</figcaption></figure>}
        {peer&&<figure><div className="checker pixel-screen" style={{width:size*scale,height:size*scale}}>
          {previous?<img alt={t('preview.matched')} src={asset(project.id,previous.path)}/>:<small>{t('preview.unmatched')}</small>}
        </div><figcaption>{t('preview.compareCaption',{version:project.renders.indexOf(peer)+1})}</figcaption></figure>}
      </div>
      <div className="transport">
        <Button size="icon-sm" variant="outline" aria-label={t(play?'preview.pause':'preview.play')} onClick={()=>setPlay(!play)}>{play?'Ⅱ':'▶'}</Button>
        <Button size="icon-sm" variant="ghost" aria-label={t('preview.back')} onClick={()=>{setPlay(false);setFrame(Math.max(0,frame-1));}}>‹</Button>
        <Button size="icon-sm" variant="ghost" aria-label={t('preview.next')} onClick={()=>{setPlay(false);setFrame(Math.min(times.length-1,frame+1));}}>›</Button>
        <input aria-label={t('preview.frame')} type="range" min={0} max={times.length-1} value={index} onChange={e=>{setPlay(false);setFrame(Number(e.target.value));}}/>
        <output>{t('preview.timestamp',{frame:index+1,total:times.length,ms:(seconds(chosen.pts)*1000).toFixed(0)})}</output>
      </div>
    </> : <p className="empty-preview">{t('preview.empty')}</p>}
  </section>;
}
