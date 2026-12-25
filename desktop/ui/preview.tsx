import {useEffect, useMemo, useState} from 'react';
import {Button} from '@/components/ui/button';
import {Checkbox} from '@/components/ui/checkbox';
import {Label} from '@/components/ui/label';
import {NativeSelect} from '@/components/ui/native-select';
import {CadenceBadge, playedFrames} from './cadence';
import {knownMessage, useI18n} from './i18n';
import {frameAsset, PostBadge} from './postprocess';
import {PreviewBackgroundSwitch} from './preview-background';
import {asset, seconds, type Project} from './types';

export function Preview({project,picked}: {project:Project;picked:string}) {
  const {t} = useI18n();
  const raw=project.sources.find(s=>picked===`source:${s.id}`);
  const render=project.renders.find(r=>r.id===picked);
  const source = project.sources.find(s => s.id === render?.source);
  const [requestedSize,setSize] = useState(128);
  const [scale,setScale] = useState<number|'fit'>(1);
  const [scroller,setScroller] = useState<HTMLDivElement|null>(null);
  const [box,setBox] = useState<[number,number]>();
  useEffect(()=>{
    if(!scroller)return;
    const watch=new ResizeObserver(()=>setBox([scroller.clientWidth,scroller.clientHeight]));
    watch.observe(scroller);
    return ()=>watch.disconnect();
  },[scroller]);
  const [speed,setSpeed] = useState(1);
  const [frame,setFrame] = useState(0);
  const [play,setPlay] = useState(false);
  const [compare,setCompare] = useState(false);
  const [whole,setWhole] = useState(false);
  const [anchor,setAnchor] = useState(false);
  const [comparison,setComparison] = useState('');
  const variant = render?.variants.find(v=>v.size===requestedSize)??render?.variants[0];
  const size=variant?.size??requestedSize;
  const frames = raw?.frames ?? playedFrames(render,variant,whole);
  const timingKey = frames?.map(f=>f.duration).join(',') || '';
  const times = useMemo(() => timingKey ? timingKey.split(',').map(seconds) : [], [timingKey]);
  const loop=render?.options.loop??raw?.provenance.loop??true;
  useEffect(()=>{setFrame(0);setPlay(false);},[render?.id,raw?.id,size,whole]);
  useEffect(()=>{
    if (!play || !times.length) return;
    let tickId=0;
    let elapsed=0;
    let t0:number|undefined;
    const total=times.reduce((a,b)=>a+b,0);
    const tick=(t:number)=>{
      t0 ??= t;
      elapsed=(t-t0)/1000*speed;
      if (!loop && elapsed>=total) {
        setFrame(times.length-1);setPlay(false);return;
      }
      let ix=0, remaining=elapsed%total;
      while (ix<times.length-1 && remaining>=times[ix]) remaining-=times[ix++];
      setFrame(ix);
      tickId=requestAnimationFrame(tick);
    };
    tickId=requestAnimationFrame(tick);
    return ()=>cancelAnimationFrame(tickId);
  },[play,times,loop,speed]);
  const index=frames?.length?Math.min(frame,frames.length-1):0;
  const chosen=frames?.[index];
  const original = chosen && source?.frames[chosen.source_index ?? index];
  const peers = project.renders.filter(r=>r.id!==render?.id && r.source===render?.source);
  const peer = peers.find(r=>r.id===comparison);
  const previous = chosen && peer?.variants.find(v=>v.size===size)?.frames.find((f,i)=>(f.source_index??i)===(chosen.source_index??index));
  const approval = `preview.${render?.visual_approval}`;
  // "Fit" shows every frame side by side as large as the box allows: whole multiples keep pixels even, and only frames
  // too large for the box shrink. Room is left for padding, gaps, borders and the captions.
  const shown=[raw&&256, compare&&original&&size, variant&&size, peer&&size].filter((n):n is number=>!!n);
  const fit=box&&shown.length?Math.min((box[0]-16-12*(shown.length-1)-2*shown.length)/shown.reduce((a,b)=>a+b,0),
    (box[1]-8-42)/Math.max(...shown)):1;
  const zoom=scale==='fit'?fit>=1?Math.floor(fit):Math.max(.25,fit):scale;
  return <section className="preview" aria-label={t('preview.title')}>
    <div className="preview-top">
      <div><div className="eyebrow">{t('preview.eyebrow')}</div><strong>{t('preview.title')}</strong></div>
      {chosen && <>
        {variant&&<NativeSelect size="sm" aria-label={t('preview.size')} value={size} onChange={e=>setSize(Number(e.target.value))}>{render?.variants.map(({size:n})=><option key={n} value={n}>{t('unit.px',{size:n})}</option>)}</NativeSelect>}
        <NativeSelect size="sm" aria-label={t('board.playbackSpeed')} value={speed} onChange={e=>setSpeed(Number(e.target.value))}><option value={0.5}>0.5×</option><option value={1}>1×</option><option value={2}>2×</option></NativeSelect>
        <NativeSelect size="sm" aria-label={t('preview.magnification')} value={scale} onChange={e=>setScale(e.target.value==='fit'?'fit':Number(e.target.value))}><option value="fit">{t('preview.fit')}</option><option value={1}>1×</option><option value={2}>2×</option><option value={4}>4×</option></NativeSelect>
        {variant&&<><Label className="toggle"><Checkbox checked={compare} onCheckedChange={value=>setCompare(value===true)}/> {t('preview.source')}</Label>
          <Label className="toggle"><Checkbox checked={anchor} onCheckedChange={value=>setAnchor(value===true)}/> {t('preview.pivot')}</Label>
          {render?.cadence.frames&&<Label className="toggle"><Checkbox data-testid="preview-whole" checked={whole}
            onCheckedChange={value=>setWhole(value===true)}/> {t('cadence.whole',{count:render.frame_count})}</Label>}</>}
        {variant&&peers.length>0&&<NativeSelect size="sm" aria-label={t('preview.compare')} value={peer?.id||''} onChange={e=>setComparison(e.target.value)}>
          <option value="">{t('preview.another')}</option>{peers.map(r=><option key={r.id} value={r.id}>v{r.version?.number??0} · {t(`pixel.finish.${r.finishing?.mode??'nearest'}`)}{r.finishing?.stabilized?' · '+t('pixel.stabilized'):''}</option>)}
        </NativeSelect>}
        <PreviewBackgroundSwitch/>
      </>}
    </div>
    {chosen ? <>
      <div className="preview-scroll" ref={setScroller} data-fit={scale==='fit'||undefined} data-zoom={zoom}>
        {raw&&<figure><div className="checker pixel-screen" style={{width:256*zoom,height:256*zoom}}>
          <img alt={t('preview.sourceFrame')} src={asset(project.id,chosen.path)}/>
        </div><figcaption>{t('preview.rawCaption',{width:raw.size[0],height:raw.size[1]})}</figcaption></figure>}
        {compare && original && <figure><div className="checker pixel-screen" style={{width:size*zoom,height:size*zoom}}>
          <img alt={t('preview.sourceFrame')} src={asset(project.id,original.path)}/>
        </div><figcaption>{t('preview.sourceCaption',{frame:(chosen.source_index ?? index)+1})}</figcaption></figure>}
        {variant&&<figure><div className="checker pixel-screen" style={{width:size*zoom,height:size*zoom}}>
          <img alt={t('preview.spriteFrame')} src={chosen.painted?asset(project.id,chosen.path):frameAsset(project,chosen.path)}/>
          {anchor && <i className="pivot" title={t('preview.footPivot')} style={{left:variant.pivot[0]*zoom,top:variant.pivot[1]*zoom}}/>}
        </div><figcaption>{t('preview.spriteCaption',{size:t('unit.px',{size}),approval:t(knownMessage(approval)?approval:'preview.unreviewed')})}
          {render&&<> · {t(`pixel.finish.${render.finishing?.mode??'nearest'}`)}{render.finishing?.stabilized&&<> · {t('pixel.stabilized')}</>}</>} <PostBadge project={project}/>{!whole&&<CadenceBadge render={render}/>}</figcaption></figure>}
        {peer&&<figure><div className="checker pixel-screen" style={{width:size*zoom,height:size*zoom}}>
          {previous?<img alt={t('preview.matched')} src={frameAsset(project,previous.path)}/>:<small>{t('preview.unmatched')}</small>}
        </div><figcaption>{t('preview.compareCaption',{version:peer.version?.number??0})}</figcaption></figure>}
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
