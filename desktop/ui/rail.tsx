import {useRef, useState, type ReactNode} from 'react';
import {PanelLeftCloseIcon, PanelRightCloseIcon, type LucideIcon} from 'lucide-react';
import {Button} from '@/components/ui/button';
import {useI18n} from './i18n';

export function Rail({side,title,Icon,open,toggle,children,tools}:{
  side:'left'|'right';title:string;Icon:LucideIcon;open:boolean;toggle:()=>void;children:ReactNode;tools?:ReactNode;
}) {
  const {t}=useI18n();
  const storageKey='h3-canvas-rail-'+side;
  const min=side==='left'?192:236, max=side==='left'?380:480, initial=side==='left'?230:318;
  const [width,setWidth]=useState(()=>{
    try {return Math.max(min,Math.min(max,Number(localStorage.getItem(storageKey))||initial));} catch{return initial;}
  });
  const grip=useRef<{x:number;width:number}|null>(null);
  const panel=useRef<HTMLElement>(null);
  const constrain=(value:number)=>{
    const pane=panel.current?.parentElement;
    const other=pane?.querySelector<HTMLElement>('.canvas-rail:not(.rail-'+side+')');
    const room=(pane?.clientWidth??1200)-(other?.getBoundingClientRect().width??44)-350;
    return Math.max(min,Math.min(value,max,room));
  };
  const resize=(value:number)=>{
    const next=constrain(value);
    setWidth(next);
    try{localStorage.setItem(storageKey,String(next));}catch{}
  };
  const Collapse=side==='left'?PanelLeftCloseIcon:PanelRightCloseIcon;
  return <aside ref={panel} aria-label={title} className={`canvas-rail rail-${side}`} data-expanded={open} style={open?{width}:undefined}>
    <header className="rail-head">
      <Button variant="ghost" size="icon-sm" title={title} aria-label={open?t('board.collapseRail',{title}):title}
        aria-expanded={open} onClick={toggle}>{open?<Collapse/>:<Icon/>}</Button>
      {open&&<strong>{title}</strong>}
    </header>
    {tools&&<div className="rail-tools">{tools}</div>}
    {open&&<>
      <div className="rail-body">{children}</div>
      <div role="separator" tabIndex={0} aria-orientation="vertical" aria-label={t('board.resizeRail',{title})}
        aria-valuenow={Math.round(width)} aria-valuemin={min} aria-valuemax={max} className="rail-grip"
        onPointerDown={e=>{if(e.button!==0)return;e.currentTarget.setPointerCapture(e.pointerId);
          grip.current={x:e.clientX,width:panel.current?.getBoundingClientRect().width??width};}}
        onPointerMove={e=>{if(grip.current)resize(grip.current.width+(e.clientX-grip.current.x)*(side==='left'?1:-1));}}
        onPointerUp={()=>{grip.current=null;}} onPointerCancel={()=>{grip.current=null;}}
        onKeyDown={e=>{
          if(!['ArrowRight','ArrowLeft','Home','End'].includes(e.key))return;
          e.preventDefault();
          if(e.key==='Home'||e.key==='End'){resize(e.key==='Home'?min:max);return;}
          resize((panel.current?.getBoundingClientRect().width??width)+(e.key==='ArrowRight'?16:-16)*(side==='left'?1:-1));
        }}/>
    </>}
  </aside>;
}
