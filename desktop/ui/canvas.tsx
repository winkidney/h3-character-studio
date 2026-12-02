import {useEffect, useRef, type ReactNode} from 'react';
import {FilmIcon, ImagesIcon, LocateFixedIcon, LockKeyholeIcon, PackageIcon, PlusIcon, ScissorsIcon} from 'lucide-react';
import {Background, Controls, Handle, MarkerType, Position, ReactFlow, ReactFlowProvider, useNodesState, useReactFlow,
  type Edge, type Node, type NodeProps, type XYPosition} from '@xyflow/react';
import {Button} from '@/components/ui/button';
import {Card} from '@/components/ui/card';
import {NativeSelect} from '@/components/ui/native-select';
import {useI18n, type MessageKey} from './i18n';

const icons={reference:ImagesIcon,motion:FilmIcon,pixels:ScissorsIcon,output:PackageIcon};
const labels={reference:'board.cardReference',motion:'board.cardMotion',pixels:'board.cardPixels',output:'board.cardExport'} as const satisfies Record<keyof typeof icons,MessageKey>;
export const CARD_WIDTH=322;
export type CardSpec={id:string;kind:keyof typeof icons;title:string;position:XYPosition;body:ReactNode;
  state:'locked'|'ready'|'draft'; badge?:string};
export type CardLink={from:string;to:string;locked?:boolean};
export type CardFocus={id:string;seq:number};

type CardNode=Node<Omit<CardSpec,'id'|'position'>&{hasIn:boolean;hasOut:boolean},'workCard'>;
const stateLabel={locked:'board.locked',ready:'board.ready',draft:'board.draft'} as const;

function WorkCard({data,selected,id}:NodeProps<CardNode>) {
  const {t}=useI18n();
  const Icon=icons[data.kind];
  return <Card className="canvas-card" data-card={id} data-kind={data.kind} data-state={data.state} data-selected={selected}>
    <header className="canvas-card-header">
      <div className="card-mark"><Icon size={17}/></div>
      <div className="card-heading"><div className="eyebrow">{t(labels[data.kind])}</div><h2 title={data.title}>{data.title}</h2></div>
      <span className="card-status" data-status={data.state}>{data.state==='locked'?<LockKeyholeIcon size={11}/>:<i/>}
        {data.badge??t(stateLabel[data.state])}</span>
    </header>
    <div className="card-body nodrag nopan nowheel">{data.body}</div>
    {data.hasIn&&<Handle type="target" position={Position.Left} isConnectable={false}/>}
    {data.hasOut&&<Handle type="source" position={Position.Right} isConnectable={false}/>}
  </Card>;
}
const nodeTypes={workCard:WorkCard};

function asNodes(cards:CardSpec[], links:CardLink[]):CardNode[] {
  const targets=new Set(links.map(link=>link.to));
  const sources=new Set(links.map(link=>link.from));
  return cards.map(({id,position,...data})=>({id,type:'workCard',position,ariaLabel:data.title,
    dragHandle:'.canvas-card-header',width:CARD_WIDTH,data:{...data,hasIn:targets.has(id),hasOut:sources.has(id)}}));
}
function asEdges(links:CardLink[]):Edge[] {
  return links.map(({from,to,locked})=>({id:from+'>'+to,source:from,target:to,type:'smoothstep',selectable:false,
    markerEnd:{type:MarkerType.ArrowClosed,width:12,height:12,color:'var(--canvas-edge)'},
    style:{stroke:'var(--canvas-edge)',strokeWidth:1.4,strokeDasharray:locked?'4 5':undefined}}));
}

type CanvasProps={cards:CardSpec[];links:CardLink[];focus?:CardFocus;move:(id:string,position:XYPosition)=>void;
  dark:boolean;add:()=>void;canAdd:boolean;onImport:()=>void};

function Flow({cards,links,focus,move,dark,add,canAdd,onImport}:CanvasProps) {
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
        <Button variant="outline" size="sm" disabled={!canAdd} onClick={add}><PlusIcon/>{t('action.new')}</Button>
        <Button variant="outline" size="sm" onClick={onImport}><FilmIcon/>{t('pixel.import')}</Button>
        <div className="flow-locate"><LocateFixedIcon size={14}/><NativeSelect value="" size="sm" aria-label={t('board.jump')}
          onChange={e=>{if(e.target.value)center(e.target.value);}}>
          <option value="">{t('board.jump')}</option>
          {cards.map(card=><option key={card.id} value={card.id}>{card.title}</option>)}
        </NativeSelect></div>
      </div>
    </div>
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
