import {useEffect, useState} from 'react';
import {DownloadIcon, ImagesIcon} from 'lucide-react';
import {Button} from '@/components/ui/button';
import {Checkbox} from '@/components/ui/checkbox';
import {Input} from '@/components/ui/input';
import {Label} from '@/components/ui/label';
import {NativeSelect} from '@/components/ui/native-select';
import {Textarea} from '@/components/ui/textarea';
import {renderTitle,sourceTitle,versionDate} from './history';
import {useI18n} from './i18n';
import {Field} from './field';
import {directions, type DarkEdgeParameter, type Direction, type Invoke, type PixelEdgeFailure, type PixelSettings, type Project, type State} from './types';

const numberList=(text:string)=>text.split(',').map(v=>Number(v.trim()));
type Model={project:Project;run:Invoke};

export function PixelEditor({project,state,sourceId,onSource,pixel,onEdit,run}:Model&{
  state:State;sourceId:string;onSource:(id:string)=>void;pixel:Record<string,PixelSettings>;
  onEdit:(id:string,settings:PixelSettings)=>void;
}) {
  const {t,locale}=useI18n();
  const [name,setName]=useState('');
  const [direction,setDirection]=useState<Direction>('S');
  const [mode,setMode]=useState('rgba');
  const [fps,setFps]=useState('24');
  const [times,setTimes]=useState('');
  const [graph,setGraph]=useState('');
  const [failure,setFailure]=useState<{id:string;info:PixelEdgeFailure|null}>();
  const sources=project.sources.slice().sort((a,b)=>b.version.created-a.version.created);
  const source=sources.find(s=>s.id===sourceId)??sources[0];
  const draft=source?pixel[source.id]??{}:{};
  const on=<K extends keyof PixelSettings>(key:K,value:PixelSettings[K])=>{
    if(source)onEdit(source.id,{...draft,[key]:value});
  };
  const toonout=source?.mode==='toonout';
  const useBox=source?(draft.finish??state.pixel_options.edge_finish_defaults[source.mode]):false;
  const repairFields=(Object.keys(state.pixel_options.dark_edge_repair) as DarkEdgeParameter[]).map(key=>{
    const field=state.pixel_options.dark_edge_repair[key];
    const input=draft.repair?.[key]??String(field.default);
    const value=Number(input);
    const valid=Boolean(input.trim())&&Number.isFinite(value)&&value<=field.max&&
      (field.integer?Number.isInteger(value)&&value>=field.min:value>field.min);
    return {key,field,input,value,valid};
  });
  const editRepair=toonout&&useBox;
  const repairValid=!editRepair||repairFields.every(field=>field.valid);
  const latestPixels=source&&project.jobs.find(j=>j.kind==='pixels'&&j.source===source.id);
  const edgeLimit=state.pixel_options.max_edge_fit_error;
  const edge=draft.edge??String(latestPixels?.max_edge_fit_error??edgeLimit.default);
  const edgeValue=Number(edge);
  const validEdge=!toonout||(edge.trim()&&Number.isFinite(edgeValue)&&edgeValue>=edgeLimit.min&&edgeValue<=edgeLimit.max);
  const failureId=toonout&&latestPixels?.state==='failed'?latestPixels.id:undefined;
  const lastFailure=failure?.id===failureId?failure?.info:null;
  const loop=draft.loop??source?.provenance.loop??true;
  useEffect(()=>{
    if(!failureId)return;
    let active=true;
    void window.studio.call<PixelEdgeFailure|null>('pixels.edge_failure',{project:project.id,id:failureId})
      .then(reply=>{if(active&&reply.ok)setFailure({id:failureId,info:reply.result});}).catch(()=>{});
    return()=>{active=false;};
  },[project.id,failureId]);
  const importFrames=async()=>{
    const paths=(await window.studio.choose('frames')).sort(new Intl.Collator(locale,{numeric:true}).compare);
    if(!paths.length)return;
    const result=await run('source.import',{paths,direction,mode,label:name.trim()||t('pixel.imported'),fps,
      ...(times.trim()?{durations:times.split(',').map(s=>s.trim())}:{}),...(graph?{workflow:graph}:{})}) as {source?:string}|undefined;
    if(result?.source)onSource(result.source);
  };
  const submit=()=>source&&validEdge&&repairValid&&run('pixels.enqueue',{source:source.id,
    options:{loop,pivot:numberList(draft.pivot||'128,240'),edge_finish:useBox,
      ...(draft.crop?.trim()?{crop:numberList(draft.crop)}:{}),
      ...(draft.start?{start:Number(draft.start)}:{}),...(draft.stop?{stop:Number(draft.stop)}:{}),
      ...(draft.durations?.trim()?{durations_ms:numberList(draft.durations)}:{}),
      ...(draft.regions?.trim()?{motion_regions:draft.regions}:{}),
      ...(toonout?{max_edge_fit_error:edgeValue}:{}),
      ...(editRepair?{dark_edge_repair:Object.fromEntries(repairFields.map(f=>[f.key,f.value]))}:{})}});
  return <>
    <p>{t('pixel.description')}</p>
    <Field label={t('pixel.animation')}><NativeSelect value={source?.id||''} onChange={e=>onSource(e.target.value)}>
      {!source&&<option value="">{t('pixel.noSource')}</option>}{sources.map(s=><option key={s.id} value={s.id}>{sourceTitle(t,s)} · {versionDate(locale,s.version)}</option>)}
    </NativeSelect></Field>
    {source&&<>
      <small className="mono">{source.size.join(' × ')} · {t('unit.frames',{count:source.frames.length})} · {source.mode==='rgba'?t('pixel.rgba'):'ToonOut'}</small>
      <div className="motion-grid">
        <Field label={t('pixel.start')}><Input type="number" min={0} placeholder="0" value={draft.start??''} onChange={e=>on('start',e.target.value)}/></Field>
        <Field label={t('pixel.end')}><Input type="number" min={2} placeholder={String(source.frames.length)} value={draft.stop??''} onChange={e=>on('stop',e.target.value)}/></Field>
      </div>
      <Label className="toggle"><Checkbox checked={loop} onCheckedChange={value=>on('loop',value===true)}/>{t('pixel.loop')}</Label>
      {lastFailure&&<p className="notice">{t('pixel.edgeFailure',{frame:lastFailure.frame+1,x:lastFailure.x,y:lastFailure.y,
        error:lastFailure.fit_error.toFixed(5),limit:lastFailure.limit})}</p>}
      <Button disabled={!validEdge||!repairValid||Boolean(toonout&&(!state.pack.ready||!state.models.ready))}
        onClick={()=>void submit()}>{t('pixel.render')}</Button>
      <details key={source.id}><summary>{t('pixel.finishingAdvanced')}</summary>
        <Field label={t('pixel.squareCrop')}><Input placeholder={t('pixel.cropHint')} value={draft.crop??''} onChange={e=>on('crop',e.target.value)}/></Field>
        <Field label={t('pixel.pivot')}><Input value={draft.pivot??'128,240'} onChange={e=>on('pivot',e.target.value)}/></Field>
        <Field label={t('pixel.durations')}><Input placeholder="41,42,…" value={draft.durations??''} onChange={e=>on('durations',e.target.value)}/></Field>
        <Field label={t('pixel.regions')}><Textarea placeholder='{"canvas":[128,128],"rectangles":[[32,32,96,118]]}'
          value={draft.regions??''} onChange={e=>on('regions',e.target.value)}/></Field>
        <Label className="toggle"><Checkbox checked={useBox} onCheckedChange={value=>on('finish',value===true)}/>{t(toonout?'pixel.edgeBox':'pixel.boxSampling')}</Label>
        <small>{t(toonout?'pixel.edgeBoxHelp':'pixel.boxSamplingHelp')}</small>
        {toonout&&<>
          <Field label={t('pixel.edgeFitLimit')}><Input type="number" inputMode="decimal" step="0.001" min={edgeLimit.min} max={edgeLimit.max}
            value={edge} onChange={e=>on('edge',e.target.value)} aria-invalid={!validEdge}/></Field>
          <small>{t('pixel.edgeFitHelp',{value:edgeLimit.default})}</small>
          <Button variant="outline" size="sm" onClick={()=>on('edge',String(edgeLimit.default))}>{t('pixel.edgeFitReset')}</Button>
          {!validEdge&&<small className="notice">{t('pixel.edgeFitInvalid',{min:edgeLimit.min,max:edgeLimit.max})}</small>}
        </>}
        {editRepair&&<details><summary>{t('pixel.repairAdvanced')}</summary>
          {repairFields.map(({key,field,input,valid})=><Field key={key} label={t(`pixel.repair.${key}`)}>
            <Input type="number" min={field.min} max={field.max} step={field.integer?1:'any'} value={input} aria-invalid={!valid}
              onChange={e=>on('repair',{...draft.repair,[key]:e.target.value})}/>
          </Field>)}
          <Button variant="outline" size="sm" onClick={()=>on('repair',{})}>{t('pixel.repairReset')}</Button>
          {!repairValid&&<small className="notice">{t('pixel.repairInvalid')}</small>}
        </details>}
      </details>
    </>}
    <details open={!source||undefined}><summary>{t('pixel.import')}</summary>
      <Field label={t('pixel.clipName')}><Input value={name} placeholder={t('pixel.imported')} onChange={e=>setName(e.target.value)}/></Field>
      <Field label={t('masters.direction')}><NativeSelect value={direction} onChange={e=>setDirection(e.target.value as Direction)}>
        {directions.map(d=><option key={d} value={d}>{d} · {t(`direction.${d}`)}</option>)}
      </NativeSelect></Field>
      <Field label={t('pixel.inputType')}><NativeSelect value={mode} onChange={e=>setMode(e.target.value)}>
        <option value="rgba">{t('pixel.transparent')}</option><option value="toonout">{t('pixel.opaque')}</option>
      </NativeSelect></Field>
      <Field label={t('pixel.fps')}><Input value={fps} onChange={e=>setFps(e.target.value)}/></Field>
      <details><summary>{t('pixel.externalAdvanced')}</summary>
        <Field label={t('pixel.seconds')}><Input value={times} placeholder="1/24,1/24,…" onChange={e=>setTimes(e.target.value)}/></Field>
        <Button variant="outline" onClick={async()=>{const [path]=await window.studio.choose('graph');if(path)setGraph(path);}}>{t(graph?'pixel.changeWorkflow':'pixel.attachWorkflow')}</Button>
      </details>
      <Button variant="outline" onClick={()=>void importFrames()}><ImagesIcon/>{t('pixel.choosePngs')}</Button>
    </details>
  </>;
}

export function ExportEditor({project,picked,onPick,run}:Model&{picked:string;onPick:(id:string)=>void}) {
  const {t}=useI18n();
  const [selection,setSelection]=useState<string[]|null>(null);
  const [sizes,setSizes]=useState<number[]>([128,256]);
  const renders=project.renders.slice().sort((a,b)=>b.version.created-a.version.created);
  const selected=selection??(renders.some(r=>r.id===picked)?[picked]:[]);
  const latest=()=>{
    const keys=new Set<string>();
    const sourceById=new Map(project.sources.map(s=>[s.id,s]));
    setSelection(renders.filter(r=>{
      const source=sourceById.get(r.source);
      const key=(source?.provenance.action_id??source?.provenance.action??r.label)+'/'+r.direction;
      if(keys.has(key))return false;
      keys.add(key);
      return true;
    }).map(r=>r.id));
  };
  return <>
    <p>{t('export.description')}</p>
    <div className="export-sizes">{[128,256].map(n=><Label key={n} className="toggle"><Checkbox checked={sizes.includes(n)}
      onCheckedChange={on=>setSizes(on?[...sizes,n]:sizes.filter(size=>size!==n))}/>{n} × {n}</Label>)}</div>
    {!renders.length?<p>{t('export.empty')}</p>:<>
      <div className="inline spread">
        <Button size="sm" variant="ghost" onClick={latest}>{t('export.latest')}</Button>
        <Button size="sm" variant="ghost" onClick={()=>setSelection([])}>{t('export.clear')}</Button>
      </div>
      <div className="export-list">
        {renders.map(r=><div key={r.id} className="export-row"><Label className="toggle">
          <Checkbox checked={selected.includes(r.id)} onCheckedChange={value=>setSelection(value?[...selected,r.id]:selected.filter(id=>id!==r.id))}/>
          <span>{renderTitle(t,project,r)}<small>{t('unit.frames',{count:r.frame_count})}</small></span></Label>
          <Button size="icon-sm" variant="outline" aria-label={t('export.preview',{label:renderTitle(t,project,r)})} onClick={()=>onPick(r.id)}>▶</Button></div>)}
      </div>
    </>}
    <Button disabled={!selected.length||!sizes.length} onClick={async()=>{
      const [folder]=await window.studio.choose('folder');
      if(folder)await run('sprites.export',{folder,ids:selected,sizes});
    }}><DownloadIcon/>{t('export.selected')} · {selected.length}</Button>
  </>;
}
