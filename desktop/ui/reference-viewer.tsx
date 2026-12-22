import {useEffect, useRef, useState, type PointerEvent as ReactPointerEvent} from 'react';
import {ImagePlusIcon, Trash2Icon, ZoomInIcon, ZoomOutIcon} from 'lucide-react';
import {Button} from '@/components/ui/button';
import {Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle} from '@/components/ui/dialog';
import {NativeSelect} from '@/components/ui/native-select';
import {MaximizeButton, useMaximized} from './dialog-size';
import {Field} from './field';
import {ImportedImages} from './removal';
import {useImageImport} from './image-check';
import {PreviewBackgroundSwitch} from './preview-background';
import {imageTitle, useI18n} from './i18n';
import {directionImage, isSmall} from './action-model';
import {changeReference} from './reference-use';
import {asset, type Direction, type Invoke, type Project} from './types';

/** A cell of the reference card: one of the eight direction views, or the design sheet in the middle. */
export type ReferenceCell = Direction|'design';
// Same order as the card's 3 × 3 grid, so the thumbnails and the arrow keys follow what the user sees.
export const referenceCells:ReferenceCell[]=['NW','N','NE','W','design','E','SW','S','SE'];
const zooms=['fit',1,2,4,8] as const;
type Zoom=typeof zooms[number];

export function cellImage(project:Project, cell:ReferenceCell) {
  const id=cell==='design'?project.identity:project.masters[cell];
  return id?project.images.find(image=>image.id===id):undefined;
}

/** Shows one reference image large, with zoom, and imports or replaces the image of that cell. */
export function ReferenceViewer({project,cell,onCell,onClose,run,busy,drafts}:{project:Project;cell?:ReferenceCell;
  onCell:(cell:ReferenceCell)=>void;onClose:()=>void;run:Invoke;busy:boolean;drafts?:string[]}) {
  const {t}=useI18n();
  const [zoom,setZoom]=useState<Zoom>('fit');
  const [maximized,toggleMaximized]=useMaximized();
  const [natural,setNatural]=useState<[number,number]>();
  // The stage lives in a Radix portal that mounts after this component's first effects, so its node is state:
  // effects that need it run again once it exists.
  const [stage,setStage]=useState<HTMLDivElement|null>(null);
  const wheelDelta=useRef(0);
  const drag=useRef<{x:number;y:number}|undefined>(undefined);
  const {pick,dialog,cancel}=useImageImport(run);
  const image=cell&&cellImage(project,cell);
  // Zoom only applies to an image; an empty cell always shows its import box in the middle and never pans.
  const view:Zoom=image?zoom:'fit';
  const design=cell==='design';
  const name=cell&&(design?t('h3.identity'):`${cell} · ${t(`direction.${cell}`)}`);
  const options=project.images.filter(i=>i.provenance.provider!=='approved-master');
  const size=natural??image?.size;  // the loaded file is the truth; the stored size covers the first paint
  const step=(by:number)=>setZoom(current=>zooms[Math.min(zooms.length-1,Math.max(0,zooms.indexOf(current)+by))]);
  const move=(by:number)=>{if(cell)onCell(referenceCells[(referenceCells.indexOf(cell)+by+referenceCells.length)%referenceCells.length]);};
  useEffect(()=>setNatural(undefined),[image?.path]);
  // Ctrl/⌘ + wheel zooms; React's wheel listener is passive, so this one is added by hand to stop the page zoom.
  useEffect(()=>{
    if(!stage)return;
    const wheel=(event:WheelEvent)=>{
      if(!event.ctrlKey&&!event.metaKey)return;
      event.preventDefault();
      // Trackpad pinches and smooth wheels send many small events: one zoom step per notch-sized movement.
      wheelDelta.current+=event.deltaY;
      if(Math.abs(wheelDelta.current)<80)return;
      step(wheelDelta.current<0?1:-1);
      wheelDelta.current=0;
    };
    stage.addEventListener('wheel',wheel,{passive:false});
    return()=>stage.removeEventListener('wheel',wheel);
  },[stage]);
  // A new magnification keeps the middle of the image in view instead of jumping to its top-left corner.
  useEffect(()=>{
    if(!stage||view==='fit')return;
    stage.scrollLeft=(stage.scrollWidth-stage.clientWidth)/2;
    stage.scrollTop=(stage.scrollHeight-stage.clientHeight)/2;
  },[stage,view,cell,size?.[0]]);
  // Motions can pin the picture itself or its normalized master.
  const change=(edit:()=>Promise<unknown>)=>void changeReference(
    [image?.id,cell&&cell!=='design'?directionImage(project,cell)?.id:undefined],edit);
  const upload=()=>{if(cell)change(()=>pick(design?{role:'identity'}:{role:'master',direction:cell}));};
  const clear=()=>{
    if(cell&&window.confirm(t(design?'reference.clearDesignConfirm':'reference.clearConfirm',{direction:cell})))
      change(()=>design?run('image.identity',{id:''}):run('image.clearMaster',{direction:cell}));
  };
  const shown=cell&&cell!=='design'?directionImage(project,cell):undefined;
  const square=Math.max(...project.action_nodes?.map(node=>Math.min(node.common.width,node.common.height)).filter(n=>n>=1)??[],0)||768;
  const measured=shown&&project.figure_sizes[shown.id];
  const standard=measured?Math.min(Math.floor(600*square/768),Math.floor(Math.floor(7*square/8)*measured[1]/measured[0])):0;
  const figure=measured&&(shown.fit||isSmall(measured[1],standard))?measured:undefined;
  const importLabel=design?t(image?'reference.replaceDesign':'inputs.importDesign')
    :t(image?'reference.replace':'masters.import',{direction:cell??''});
  const startDrag=(event:ReactPointerEvent<HTMLDivElement>)=>{
    if(view==='fit'||event.button!==0)return;
    drag.current={x:event.clientX,y:event.clientY};
    event.currentTarget.setPointerCapture(event.pointerId);
  };
  const dragging=(event:ReactPointerEvent<HTMLDivElement>)=>{
    if(!drag.current)return;
    event.currentTarget.scrollBy(drag.current.x-event.clientX,drag.current.y-event.clientY);
    drag.current={x:event.clientX,y:event.clientY};
  };
  return <Dialog open={!!cell} onOpenChange={open=>{if(!open){cancel();onClose();}}}>
    {cell&&<DialogContent className={maximized?'reference-viewer dialog-max':'reference-viewer'} data-testid="reference-viewer"
      // Start on the current cell's thumbnail, so ← and → move between cells rather than changing the zoom select.
      onOpenAutoFocus={event=>{
        event.preventDefault();
        (event.currentTarget as HTMLElement).querySelector<HTMLElement>('.reference-thumbs [aria-pressed=true]')?.focus();
      }}
      onKeyDown={event=>{
        // React bubbles keys through portals: ignore the nested image check, and keep the canvas from moving the card.
        if(!(event.target instanceof HTMLElement)||!event.currentTarget.contains(event.target))return;
        if(event.key!=='ArrowRight'&&event.key!=='ArrowLeft')return;
        // Swatches step through their own radios, which listen on document (nokey already keeps the canvas still).
        if(event.target.closest('[role=radio]'))return;
        event.stopPropagation();
        if(event.target.closest('select,input,textarea'))return;
        event.preventDefault();
        move(event.key==='ArrowRight'?1:-1);
      }}>
      <MaximizeButton maximized={maximized} toggle={toggleMaximized}/>
      <DialogHeader>
        <DialogTitle>{name}</DialogTitle>
        <DialogDescription>{image?[imageTitle(t,image),size?.join(' × ')].filter(Boolean).join(' · ')
          :t('inputs.missing')}{design&&<> · {t('h3.identityHint')}</>}</DialogDescription>
      </DialogHeader>
      <div className="reference-viewer-body">
        <div className="reference-viewer-main">
          {image&&<div className="inline reference-zoom">
            <Button size="icon-sm" variant="ghost" aria-label={t('reference.zoomOut')} title={t('reference.zoomOut')}
              disabled={zoom==='fit'} onClick={()=>step(-1)}><ZoomOutIcon/></Button>
            <NativeSelect size="sm" aria-label={t('preview.magnification')} value={String(zoom)}
              onChange={e=>setZoom(e.target.value==='fit'?'fit':Number(e.target.value) as Zoom)}>
              {zooms.map(z=><option key={z} value={String(z)}>{z==='fit'?t('reference.zoomFit'):`${z*100}%`}</option>)}
            </NativeSelect>
            <Button size="icon-sm" variant="ghost" aria-label={t('reference.zoomIn')} title={t('reference.zoomIn')}
              disabled={zoom===zooms.at(-1)} onClick={()=>step(1)}><ZoomInIcon/></Button>
            <small className="muted">{t('reference.zoomHint')}</small>
            <PreviewBackgroundSwitch/>
          </div>}
          <div ref={setStage} className="reference-stage checker" data-zoom={view}
            data-small={view==='fit'&&!!size&&!!stage&&size[0]<stage.clientWidth&&size[1]<stage.clientHeight}
            onPointerDown={startDrag} onPointerMove={dragging} onPointerUp={()=>{drag.current=undefined;}} onPointerCancel={()=>{drag.current=undefined;}}>
            {image?<img src={asset(project.id,image.path)} alt={name} draggable={false}
              onLoad={event=>setNatural([event.currentTarget.naturalWidth,event.currentTarget.naturalHeight])}
              style={view==='fit'||!size?undefined:{width:size[0]*view,height:size[1]*view}}/>
            :<div className="reference-empty">
              <p>{design?t('reference.emptyDesign'):t('reference.empty',{direction:cell})}</p>
              <Button disabled={busy} onClick={upload}><ImagePlusIcon/>{importLabel}</Button>
            </div>}
          </div>
        </div>
        <aside className="reference-viewer-side">
          <div className="reference-thumbs" role="group" aria-label={t('reference.cells')}>
            {referenceCells.map(c=>{
              const shown=cellImage(project,c);
              const label=c==='design'?t('h3.identity'):t(`direction.${c}`);
              return <button key={c} type="button" aria-pressed={c===cell} aria-label={label} title={shown?label:`${label} · ${t('inputs.missing')}`}
                onClick={()=>onCell(c)}>{shown?<img src={asset(project.id,shown.path)} alt=""/>:<span>{c==='design'?t('reference.designCell'):c}</span>}</button>;
            })}
          </div>
          {image&&<Button disabled={busy} variant="outline" size="sm" onClick={upload}><ImagePlusIcon/>{importLabel}</Button>}
          {image&&<Button disabled={busy} variant="ghost" size="sm" onClick={clear}><Trash2Icon/>
            {t(design?'reference.clearDesign':'reference.clear',{direction:cell})}</Button>}
          {!design&&figure&&<div className="reference-fit" data-testid="reference-fit">
            <small>{t('reference.size',{height:figure[1],standard})}{!shown?.fit&&<> {t('reference.sizeAsk')}</>}</small>
            <div className="inline wrap" role="group" aria-label={t('intake.fitChoice')}>
              {(['canvas','original'] as const).map(fit=><Button key={fit} size="sm" variant="outline" disabled={busy} aria-pressed={shown?.fit===fit}
                onClick={()=>{if(shown&&shown.fit!==fit)void changeReference([],()=>run('image.fit',{ids:[shown.id],fit}));}}>
                {t(fit==='canvas'?'reference.fitCanvas':'reference.fitOriginal')}</Button>)}
            </div>
          </div>}
          {design?<Field label={t('reference.chooseDesign')} need="optional"><NativeSelect disabled={busy} value={project.identity??''}
              onChange={e=>{const id=e.target.value;change(()=>run('image.identity',{id}));}}>
              <option value="">{t('inputs.noDesign')}</option>
              {options.map(i=><option key={i.id} value={i.id}>{imageTitle(t,i)}</option>)}
            </NativeSelect></Field>
            :<Field label={t('inputs.useExisting')} need="optional"><NativeSelect disabled={busy||!options.length} value=""
              onChange={e=>{const id=e.target.value;if(id)change(()=>run('image.master',{id,direction:cell}));}}>
              <option value="">{t('inputs.chooseExisting')}</option>
              {options.map(i=><option key={i.id} value={i.id}>{imageTitle(t,i)}</option>)}
            </NativeSelect></Field>}
          <ImportedImages project={project} run={run} busy={busy} drafts={drafts}/>
        </aside>
      </div>
      {dialog}
    </DialogContent>}
  </Dialog>;
}
