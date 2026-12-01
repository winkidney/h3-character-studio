import {useCallback, useEffect} from 'react';
import {ArrowDownToLineIcon, ClapperboardIcon, ImageIcon, ScanLineIcon} from 'lucide-react';
import {Background, Controls, Handle, MarkerType, Position, ReactFlow, useNodesState, type Node, type NodeProps} from '@xyflow/react';
import {Badge} from '@/components/ui/badge';
import {Card} from '@/components/ui/card';
import {Button} from '@/components/ui/button';
import {useI18n} from './i18n';
import {stages, type ActionNode, type Invoke, type Project} from './types';

const icons=[ImageIcon,ClapperboardIcon,ScanLineIcon,ArrowDownToLineIcon];
type Stage=Node<{title:string;index:number;caption:string;status:string;active:boolean;action?:boolean},'stage'>;
function StageCard({data}:NodeProps<Stage>) {
  const Icon=icons[data.index];
  return <Card className={`stage-card${data.active?' current':''}${data.action?' branch-card':''}`}>
    {(data.index>0||data.action)&&<Handle type="target" position={data.action?Position.Top:Position.Left} isConnectable={false}/>}
    <div className="stage-head"><Icon/><b>{data.title}</b></div>
    <p className="stage-caption">{data.caption}</p>
    <Badge variant="secondary" className="stage-badge">{data.status}</Badge>
    {!data.action&&data.index<3&&<Handle type="source" position={Position.Right} id="next" isConnectable={false}/>}
    {!data.action&&data.index===1&&<Handle type="source" position={Position.Bottom} id="branches" isConnectable={false}/>}
  </Card>;
}

const nodeTypes={stage:StageCard};
const edgeStyle={stroke:'var(--canvas-edge)',strokeWidth:2};
const stageEdges=stages.slice(1).map((id,i)=>({id:`flow-${id}`,source:stages[i],sourceHandle:'next',target:id,
  markerEnd:{type:MarkerType.ArrowClosed,color:edgeStyle.stroke},style:edgeStyle}));
const branchStyle={stroke:'var(--canvas-edge)',strokeDasharray:'4 4'};

export function Canvas({project,actions,selected,select,add,run,dark}:{project:Project;actions:ActionNode[];selected:string;
  select:(id:string)=>void;add:()=>void;run:Invoke;dark:boolean}) {
  const {t}=useI18n();
  const makeNodes=useCallback(()=>{
    const statuses=[t('stage.approved',{count:Object.keys(project.masters).length}),
      t('action.count',{count:actions.length}),t('stage.sources',{count:project.sources.length}),
      project.renders.length?t('stage.versions',{count:project.renders.length}):t('stage.awaiting')];
    const first=stages.map((id,i):Stage=>({id,type:'stage',ariaLabel:t(`stage.${id}`),
      position:project.positions[id]??{x:224*i,y:0},
      data:{index:i,active:selected===id,title:t(`stage.${id}`),caption:t(`stage.caption.${id}`),status:statuses[i]}}));
    return [...first,...actions.map((action,i):Stage=>({id:action.id,type:'stage',ariaLabel:action.name,
      position:project.positions[action.id]??{x:96+i%4*192,y:156+Math.floor(i/4)*108},
      data:{index:1,active:selected===action.id,title:action.name||t('action.newName'),
        caption:action.directions.join(' · '),status:t('unit.frames',{count:action.common.frames}),action:true}}))];
  },[project,actions,selected,t]);
  const [nodes,setNodes,onNodesChange]=useNodesState(makeNodes());
  useEffect(()=>setNodes(previous=>makeNodes().map(node=>{
    const local=previous.find(n=>n.id===node.id);
    return local?{...node,position:local.position,dragging:local.dragging,selected:local.selected}:node;
  })),[makeNodes,setNodes]);
  return <section className="canvas" aria-label={t('canvas.label')}>
    <header className="canvas-toolbar"><div><div className="eyebrow">02 <span> / </span> {t('canvas.title')}</div>
      <strong>{t('workbench.flow')}</strong></div>
      <div className="stage-tabs" aria-label={t('canvas.title')}>
        {stages.map(id=><Button key={id} size="sm" variant="ghost"
          aria-current={selected===id||id==='actions'&&actions.some(a=>a.id===selected)?'step':undefined}
          onClick={()=>select(id)}>{t(`stage.${id}`)}</Button>)}
      </div>
      <Button size="sm" variant="outline" disabled={actions.length>=32} onClick={add}>{t('action.new')}</Button>
    </header>
    <div className="canvas-flow">
      <ReactFlow nodes={nodes} edges={[...stageEdges,...actions.map(({id})=>({id:`action-${id}`,source:'actions',sourceHandle:'branches',target:id,style:branchStyle}))]}
        nodeTypes={nodeTypes} onNodesChange={onNodesChange} onNodeClick={(_,n)=>select(n.id)} onNodeDoubleClick={(_,n)=>select(n.id)}
        onNodeDragStop={(_,n)=>void run('project.position',{id:n.id,...n.position})}
        onSelectionChange={({nodes:items})=>{if(items[0])select(items[0].id);}} nodesConnectable={false} edgesFocusable={false}
        forceColorMode={dark?'dark':'light'} fitView zoomOnDoubleClick={false} minZoom={.2} maxZoom={1.5}
        fitViewOptions={{padding:.14,maxZoom:1}} deleteKeyCode={null}
        ariaLabelConfig={{
          'node.a11yDescription.default':t('canvas.nodeHelp'),'node.a11yDescription.keyboardDisabled':t('canvas.nodeHelp'),
          'node.a11yDescription.ariaLiveMessage':({direction,x,y})=>t('canvas.nodeMoved',{direction,x,y}),
          'controls.ariaLabel':t('canvas.controls'),'controls.zoomIn.ariaLabel':t('canvas.zoomIn'),
          'controls.zoomOut.ariaLabel':t('canvas.zoomOut'),'controls.fitView.ariaLabel':t('canvas.fitView'),
        }}>
        <Background color="var(--canvas-dot)" gap={18} size={1}/><Controls showInteractive={false}/>
      </ReactFlow>
    </div>
  </section>;
}
