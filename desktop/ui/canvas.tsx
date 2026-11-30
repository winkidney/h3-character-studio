import {useCallback, useEffect} from 'react';
import {Background, Controls, Handle, MarkerType, Position, ReactFlow, useNodesState,
  type Node, type NodeProps} from '@xyflow/react';
import {Badge} from '@/components/ui/badge';
import {Card} from '@/components/ui/card';
import {useI18n} from './i18n';
import {asset, stages, type Invoke, type NodeId, type Project} from './types';

type Stage = Node<{index:string; title:string; caption:string; image?:string; icons?:string[]; badge:string; active:boolean; branch?:boolean}, 'stage'>;

function StageCard({data}: NodeProps<Stage>) {
  return <Card className={'stage-card' + (data.active?' current':'') + (data.branch?' branch-card':'')}>
    {data.index!=='01' && <Handle type="target" position={Position.Left} isConnectable={false}/>}
    <div className="stage-head"><span>{data.index}</span><b>{data.title}</b></div>
    {!data.branch && <div className="stage-art checker" aria-hidden="true">{data.image
      ? <img src={data.image} alt="" draggable={false}/>
      : <div className="stage-symbol">{data.icons?.map((symbol,i)=><span key={i}>{symbol}</span>)}</div>}
    </div>}
    <div className="stage-caption">{data.caption}</div><Badge variant="secondary" className="stage-badge">{data.badge}</Badge>
    {data.index!=='05' && <Handle type="source" position={Position.Right} isConnectable={false}/>}
  </Card>;
}

const nodeTypes = {stage: StageCard};
const flowEdge = {stroke:'var(--canvas-edge)', strokeWidth:2};
const branchEdge = {stroke:'var(--accent-ink)', strokeWidth:2};
const edges = stages.slice(1).map((target,i)=>({id:`flow-${target}`,source:stages[i],target,
  markerEnd:{type:MarkerType.ArrowClosed,color:flowEdge.stroke},style:flowEdge}));

export function Canvas({project,selected,branch,select,run,dark}:{project:Project; selected:NodeId; branch:string;
  select:(id:string)=>void; run:Invoke; dark:boolean}) {
  const {t} = useI18n();
  const makeNodes = useCallback(()=>{
    const hero=project.images.find(a=>a.id===project.selected) ?? project.images[0];
    const latest=project.renders.at(-1);
    const currentSource=project.sources.at(-1);
    const thumbs=[hero?.path,project.images.find(a=>a.id===project.masters.S)?.path,
      currentSource?.frames[0]?.path,latest?.variants[0]?.frames[0]?.path,latest?.variants[0]?.atlas];
    const badges=[t(project.selected?'stage.selected':'stage.template'), t('stage.approved',{count:Object.keys(project.masters).length}),
      t('stage.sources',{count:project.sources.length}),t('stage.versions',{count:project.renders.length}),latest?'128 + 256 px':t('stage.awaiting')];
    const icons=[['✦'],['↖','↑','↗','←','⊕','→','↙','↓','↘'],['▷','▷','▷'],['▦'],['⇥']];
    const base=stages.map((id,i):Stage=>({id,type:'stage',ariaLabel:t(`stage.${id}`),
      position:project.positions[id] || {x:i*270,y:[55,15,78,28,68][i]},
      data:{active:id===selected,index:String(i+1).padStart(2,'0'),title:t(`stage.${id}`),caption:t(`stage.caption.${id}`),
        image:thumbs[i]?asset(project.id,thumbs[i]!):undefined,badge:badges[i],icons:icons[i]}}));
    return [...base,...project.branches.map((b,i):Stage=>({id:b.id,type:'stage',
      ariaLabel:`${t(`motion.${b.action}`)} · ${t(`direction.${b.direction}`)}`,
      position:project.positions[b.id] || {x:386+i%3*236,y:379+Math.floor(i/3)*155},
      data:{index:`B${i+1}`,title:`${t(`motion.${b.action}`)} · ${b.direction}`,
        caption:`${t('unit.px',{size:b.width})} · ${t('unit.frames',{count:b.frames})}`,
        badge:t('stage.branch'),active:branch===b.id,branch:true}}))];
  },[project,selected,branch,t]);
  const [nodes,setNodes,onNodesChange] = useNodesState<Stage>(makeNodes());
  useEffect(()=>setNodes(previous=>makeNodes().map(node=>{
    const local=previous.find(n=>n.id===node.id);
    return local ? {...node,dragging:local.dragging,position:local.position} : node;
  })),[makeNodes,setNodes]);

  return <div className="canvas" aria-label={t('canvas.label')}>
    <div className="canvas-tab">{t('canvas.title')} <span className="muted">/ {project.name}</span></div>
    <ReactFlow nodes={nodes} edges={[...edges,...project.branches.flatMap(b=>[
      {id:`in-${b.id}`,source:'actions',target:b.id,style:branchEdge},
      {id:`out-${b.id}`,source:b.id,target:'pixel',style:branchEdge},
    ])]} nodeTypes={nodeTypes} onNodesChange={onNodesChange}
      onNodeClick={(_,n)=>select(n.id)} onNodeDragStop={(_,n)=>{void run('project.position',{id:n.id,...n.position});}}
      onNodeDoubleClick={(_,n)=>select(n.id)} nodesConnectable={false} edgesFocusable={false}
      onSelectionChange={({nodes:s})=>{if(s[0])select(s[0].id);}} forceColorMode={dark?'dark':'light'} fitView zoomOnDoubleClick={false}
      minZoom={.2} maxZoom={1.6} fitViewOptions={{padding:.16,maxZoom:.9}} deleteKeyCode={null}
      ariaLabelConfig={{
        'node.a11yDescription.default':t('canvas.nodeHelp'),
        'node.a11yDescription.keyboardDisabled':t('canvas.nodeHelp'),
        'node.a11yDescription.ariaLiveMessage':({direction,x,y})=>t('canvas.nodeMoved',{direction,x,y}),
        'edge.a11yDescription.default':t('canvas.edgeHelp'),
        'controls.ariaLabel':t('canvas.controls'),
        'controls.zoomIn.ariaLabel':t('canvas.zoomIn'),
        'controls.zoomOut.ariaLabel':t('canvas.zoomOut'),
        'controls.fitView.ariaLabel':t('canvas.fitView'),
      }}>
      <Background color="var(--canvas-dot)" gap={22} size={1.25}/><Controls showInteractive={false}/>
    </ReactFlow>
  </div>;
}
