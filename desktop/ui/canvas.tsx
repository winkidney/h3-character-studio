import {useEffect, useRef, type ReactNode} from 'react';
import {CheckIcon, CircleAlertIcon, EllipsisIcon, FilmIcon, HourglassIcon, ImagesIcon, LoaderCircleIcon, LocateFixedIcon, LockKeyholeIcon, PackageIcon,
  PaletteIcon, ScissorsIcon, TimerIcon} from 'lucide-react';
import {DropdownMenu} from 'radix-ui';
import {Background, Controls, Handle, MarkerType, Position, ReactFlow, ReactFlowProvider, useNodesState, useReactFlow,
  type Edge, type Node, type NodeProps, type XYPosition} from '@xyflow/react';
import {Button} from '@/components/ui/button';
import {Card} from '@/components/ui/card';
import {NativeSelect} from '@/components/ui/native-select';
import {explain, translate, useI18n, type MessageKey} from './i18n';
import type {Activity, Step, StepKind, StepStatus} from './steps';
import {allText, fractionAt, JobBar, runningText, startText, useNow} from './job-progress';

const icons={reference:ImagesIcon,motion:FilmIcon,pixels:ScissorsIcon,post:PaletteIcon,cadence:TimerIcon,output:PackageIcon} satisfies Record<StepKind,unknown>;
const labels={reference:'board.cardReference',motion:'board.cardMotion',pixels:'board.cardPixels',post:'board.cardPost',cadence:'board.cardCadence',
  output:'board.cardExport'} as const satisfies Record<StepKind,MessageKey>;
export const CARD_WIDTH=322;
/** `waiting` names the card to finish first; `current` marks the card the guide points at. */
export type CardSpec={id:string;kind:StepKind;title:string;position:XYPosition;body:ReactNode;step:Step;
  current?:boolean;waiting?:{title:string;locate:()=>void};menu?:CardMenuItem[]};
/** One entry of a card's ⋯ menu; `blocked` disables it and says why. */
export type CardMenuItem={label:string;icon?:ReactNode;run:()=>void;blocked?:string;danger?:boolean};
/** `done` links leave a finished card, `waiting` ones reach a card that waits, `bypass` ones skip an unused step. */
export type CardLink={from:string;to:string;style?:'done'|'waiting'|'bypass'};
export type CardFocus={id:string;seq:number};

type CardNode=Node<Omit<CardSpec,'id'|'position'>&{hasIn:boolean;hasOut:boolean},'workCard'>;
const statusLabel={waiting:'board.status.waiting',todo:'board.status.todo',running:'board.status.busy',failed:'board.status.failed',
  done:'board.status.done',off:'board.status.off'} as const satisfies Record<StepStatus,MessageKey>;
const statusIcon={waiting:LockKeyholeIcon,running:LoaderCircleIcon,failed:CircleAlertIcon,done:CheckIcon};

// Running says what is running: H3 generating raw clips, or finishing turning them into pixel versions. Tasks that only
// wait, or whose H3 result is unknown, say so instead, so the cards that animate are the ones really working.
function stepLabel(step:Step,kind?:StepKind):{key:MessageKey;count?:number} {
  const work=step.activity;
  if(step.status!=='running'||!work)return {key:statusLabel[step.status],count:step.count};
  if(work.live)return {key:kind==='motion'?'board.status.generating':kind==='pixels'?'board.status.processing':'board.status.busy',count:work.live};
  return work.unsure?{key:'board.status.unsure'}:{key:'board.status.queued',count:work.queued};
}
const liveState=(step:Step)=>step.status==='running'&&(!step.activity||step.activity.live>0);
export function StatusPill({step,kind}:{step:Step;kind?:StepKind}) {
  const {t}=useI18n();
  const Icon=statusIcon[step.status as keyof typeof statusIcon];
  const label=stepLabel(step,kind);
  return <span className="card-status" data-status={step.status} data-live={liveState(step)}>{Icon?<Icon size={11}/>:<i/>}
    {t(label.key,{count:label.count??0})}</span>;
}

/** A running card's banner: what runs, the running task's own report, when the card's work ends, and a bar that shows
 * the real share done once it is known. */
function RunningBanner({step,work,kind,title}:{step:Step;work:Activity;kind:StepKind;title:string}) {
  const {t,locale}=useI18n();
  const eta=step.eta;
  const live=work.live>0;
  const now=useNow(live||eta?.start!==undefined);
  // The running task's own time goes with the bar; the card's last task, when others wait, on a line of its own.
  const current=live?runningText(t,locale,eta?.current,now)
    :!work.unsure&&eta?.start!==undefined?startText(t,eta.start,now,eta.partial):undefined;
  const all=eta?.all!==undefined&&!work.unsure?allText(t,locale,eta.all,now,eta.partial):undefined;
  return <div className="card-running" role="status" data-testid="card-running" data-live={live}>
    {live?<LoaderCircleIcon size={15}/>:work.unsure?<CircleAlertIcon size={15}/>:<HourglassIcon size={15}/>}
    <span>{live?t(kind==='motion'?'board.runningMotion':'board.runningPixels',{count:work.live})
        :work.unsure?t('board.runningUnsure',{count:work.unsure}):t('board.runningQueued',{count:work.queued})}
      {live&&work.queued>0&&<small>{t('board.alsoQueued',{count:work.queued})}</small>}
      {step.progress&&<small>{translate(t,step.progress)}</small>}
      {current&&<small className="card-eta" data-testid="card-eta">{current}</small>}
      {all&&<small className="card-eta" data-testid="card-eta-all">{all}</small>}</span>
    {live&&<JobBar className="card-bar" fraction={fractionAt(eta?.current,now)} label={title}/>}
  </div>;
}

function WorkCard({data,selected,id}:NodeProps<CardNode>) {
  const {t}=useI18n();
  const Icon=icons[data.kind];
  const {step}=data;
  const work=step.activity;
  return <Card className="canvas-card" data-card={id} data-kind={data.kind} data-state={step.status} data-live={liveState(step)}
    data-current={data.current||undefined}
    data-selected={selected}>
    <header className="canvas-card-header">
      <div className="card-mark"><Icon size={17}/></div>
      <div className="card-heading"><div className="eyebrow">{t(labels[data.kind])}
        {data.current&&<span className="card-next" data-testid="card-next">{t('board.nextStep')}</span>}</div>
        <h2 title={data.title}>{data.title}</h2></div>
      <StatusPill step={step} kind={data.kind}/>
      {data.menu&&<CardMenu title={data.title} items={data.menu}/>}
    </header>
    {step.status==='running'&&work&&<RunningBanner step={step} work={work} kind={data.kind} title={data.title}/>}
    {data.waiting&&<div className="card-waiting nodrag" role="status" data-testid="card-waiting">
      <LockKeyholeIcon size={14}/><span>{t('board.waitingFor',{title:data.waiting.title})}</span>
      <Button size="xs" variant="link" onClick={data.waiting.locate}>{t('guide.show')}</Button>
    </div>}
    {step.status==='failed'&&step.reason&&<p className="card-issue card-failure" role="alert">{explain(t,step.reason)}</p>}
    <div className="card-body nodrag nopan nowheel">{data.body}</div>
    {data.hasIn&&<Handle type="target" position={Position.Left} isConnectable={false}/>}
    {data.hasOut&&<Handle type="source" position={Position.Right} isConnectable={false}/>}
  </Card>;
}
function CardMenu({title,items}:{title:string;items:CardMenuItem[]}) {
  const {t}=useI18n();
  return <DropdownMenu.Root>
    <DropdownMenu.Trigger asChild><Button size="icon-sm" variant="ghost" className="card-menu-trigger nodrag nopan nokey"
      aria-label={t('board.cardMenu',{title})} title={t('board.cardMenu',{title})}><EllipsisIcon/></Button></DropdownMenu.Trigger>
    <DropdownMenu.Portal>
      {/* `nokey`: menu keys bubble through React to the card, and React Flow would move a selected card with them. */}
      <DropdownMenu.Content className="card-menu nokey" align="end" sideOffset={4}>
        {items.map(item=><DropdownMenu.Item key={item.label} className="card-menu-item" data-danger={item.danger||undefined}
          disabled={!!item.blocked} onSelect={item.run}>{item.icon}<span>{item.label}
            {item.blocked&&<small>{item.blocked}</small>}</span></DropdownMenu.Item>)}
      </DropdownMenu.Content>
    </DropdownMenu.Portal>
  </DropdownMenu.Root>;
}
const nodeTypes={workCard:WorkCard};

function asNodes(cards:CardSpec[], links:CardLink[]):CardNode[] {
  const targets=new Set(links.map(link=>link.to));
  const sources=new Set(links.map(link=>link.from));
  return cards.map(({id,position,...data})=>({id,type:'workCard',position,ariaLabel:data.title,
    dragHandle:'.canvas-card-header',width:CARD_WIDTH,data:{...data,hasIn:targets.has(id),hasOut:sources.has(id)}}));
}
const edgeColour={done:'var(--accent-ink)',waiting:'var(--canvas-edge)',bypass:'var(--canvas-edge-quiet)'};
function asEdges(links:CardLink[]):Edge[] {
  return links.map(({from,to,style})=>{
    const colour=style?edgeColour[style]:'var(--canvas-edge)';
    return {id:from+'>'+to,source:from,target:to,type:'smoothstep',selectable:false,className:style&&'edge-'+style,
      markerEnd:{type:MarkerType.ArrowClosed,width:12,height:12,color:colour},
      style:{stroke:colour,strokeWidth:style==='done'?1.8:1.4,strokeDasharray:style==='waiting'?'4 5':style==='bypass'?'2 6':undefined}};
  });
}

type CanvasProps={cards:CardSpec[];links:CardLink[];focus?:CardFocus;move:(id:string,position:XYPosition)=>void;
  dark:boolean;add:ReactNode;onImport:()=>void;guide?:ReactNode;tools?:ReactNode};

function Flow({cards,links,focus,move,dark,add,onImport,guide,tools}:CanvasProps) {
  const {t}=useI18n();
  const container=useRef<HTMLDivElement>(null);
  const {getNode,setViewport}=useReactFlow<CardNode,Edge>();
  const [nodes,setNodes,onNodesChange]=useNodesState(asNodes(cards,links));
  const handled=useRef(0);
  useEffect(()=>{
    setNodes(previous=>{
      const local=new Map(previous.map(node=>[node.id,node]));
      return asNodes(cards,links).map(node=>{
        const prior=local.get(node.id);
        return prior?{...node,position:prior.position,measured:prior.measured,selected:prior.selected,dragging:prior.dragging}:node;
      });
    });
  },[cards,links,setNodes]);

  function center(id:string) {
    const node=getNode(id), pane=container.current;
    if(!node||!pane)return false;
    const zoom=Math.min(.98,Math.max(.65,(pane.clientWidth-70)/CARD_WIDTH));
    void setViewport({x:Math.round(pane.clientWidth/2-(node.position.x+CARD_WIDTH/2)*zoom),
      y:Math.round(40-node.position.y*zoom),zoom},
      {duration:matchMedia('(prefers-reduced-motion: reduce)').matches?0:170});
    setNodes(previous=>previous.map(n=>({...n,selected:n.id===id})));
    return true;
  }
  useEffect(()=>{
    if(focus&&handled.current!==focus.seq&&center(focus.id))handled.current=focus.seq;
  });

  return <section className="flow-board" aria-label={t('canvas.label')}>
    <div className="flow-toolbar">
      <div className="flow-caption"><i/><span className="eyebrow">{t('canvas.title')}</span></div>
      <div className="inline flow-tools">
        {add}
        <Button variant="outline" size="sm" onClick={onImport}><FilmIcon/>{t('pixel.import')}</Button>
        {tools}
        <div className="flow-locate"><LocateFixedIcon size={14}/><NativeSelect value="" size="sm" aria-label={t('board.jump')}
          onChange={e=>{if(e.target.value)center(e.target.value);}}>
          <option value="">{t('board.jump')}</option>
          {cards.map(card=><option key={card.id} value={card.id}>{card.title} · {(label=>t(label.key,{count:label.count??0}))(stepLabel(card.step,card.kind))}</option>)}
        </NativeSelect></div>
      </div>
    </div>
    {guide}
    <div className="flow-pane" ref={container}>
      <ReactFlow nodes={nodes} edges={asEdges(links)} nodeTypes={nodeTypes} onNodesChange={changes=>{
        onNodesChange(changes);
        for(const change of changes){
          if(change.type==='position'&&change.position&&change.dragging===undefined)move(change.id,change.position);
        }
      }} onNodeDragStop={(_,node,selection)=>{
        for(const moved of selection.length?selection:[node])move(moved.id,moved.position);
      }}
        nodesConnectable={false} edgesFocusable={false} deleteKeyCode={null} zoomOnDoubleClick={false}
        forceColorMode={dark?'dark':'light'} defaultViewport={{x:40,y:35,zoom:Math.min(.91,Math.max(.75,(innerWidth-136)/1086))}}
        minZoom={.16} maxZoom={1.65}
        fitViewOptions={{padding:.14,maxZoom:1}} ariaLabelConfig={{
          'node.a11yDescription.default':t('canvas.nodeHelp'),'node.a11yDescription.keyboardDisabled':t('canvas.nodeHelp'),
          'node.a11yDescription.ariaLiveMessage':({direction,x,y})=>t('canvas.nodeMoved',{direction,x,y}),
          'controls.ariaLabel':t('canvas.controls'),'controls.zoomIn.ariaLabel':t('canvas.zoomIn'),
          'controls.zoomOut.ariaLabel':t('canvas.zoomOut'),'controls.fitView.ariaLabel':t('canvas.fitView'),
        }}>
        <Background color="var(--canvas-dot)" gap={20} size={1.15}/><Controls showInteractive={false}/>
      </ReactFlow>
    </div>
  </section>;
}

export function Canvas(props:CanvasProps) {
  return <ReactFlowProvider><Flow {...props}/></ReactFlowProvider>;
}
