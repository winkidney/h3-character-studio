import {isDirectionalMotion} from './types';
import {useEffect,useState,type ReactElement} from 'react';
import {CopyIcon,PencilIcon,RotateCcwIcon} from 'lucide-react';
import {Button} from '@/components/ui/button';
import {Dialog,DialogTrigger} from '@/components/ui/dialog';
import {Input} from '@/components/ui/input';
import {Textarea} from '@/components/ui/textarea';
import {selectedDirections} from './canvas-model';
import {EditorDialog} from './editor-dialog';
import {Field, Need} from './field';
import {translate,useI18n} from './i18n';
import {keysFor,parseRawPrompt,promptLimit,rawPrompt} from './prompt-model';
import type {ActionNode,CompiledPrompt,Direction,Project,PromptLayer} from './types';

type Props={
  trigger:ReactElement; project:Project; global:PromptLayer; node:ActionNode; direction?:Direction;
  onNode:(edit:(node:ActionNode)=>ActionNode)=>void;
  // Optional outside control, so a card can open the editor where its problem is.
  open?:boolean; onOpen?:(open:boolean)=>void;
};
type Layer='action'|'direction';

export function PromptDialog({trigger,open:shown,onOpen,...props}:Props) {
  const {t}=useI18n();
  const [own,setOwn]=useState(false);
  const open=shown??own, setOpen=onOpen??setOwn;
  const [invalid,setInvalid]=useState(false);
  return <Dialog open={open} onOpenChange={value=>{if(value||!invalid)setOpen(value);}}>
    <DialogTrigger asChild>{trigger}</DialogTrigger>
    {open&&<EditorDialog wide title={t('prompt.motionTitle',{name:props.node.name})} description={t('prompt.dialogHelp')}>
      <PromptEditor {...props} onInvalid={value=>{setInvalid(value);window.studio.invalidRaw(value);}}/>
    </EditorDialog>}
  </Dialog>;
}

// One part of the chain: shows the text in use, and turns into an editor only
// when the user chooses to rewrite it at this level.
function ChainText({label,scope,authored,effective,rows,onChange,need}:{
  label:string;scope:string;authored?:string;effective?:{text:string;source:string};rows:number;onChange:(text:string)=>void;
  need?:'required'|'optional';
}) {
  const {t}=useI18n();
  const [editing,setEditing]=useState(false);
  const written=authored!==undefined&&authored!=='';
  const origin=written?t('prompt.rewritten'):effective?t(`prompt.from.${effective.source}` as 'prompt.from.default'):'';
  return <section className="prompt-chain-part">
    <div className="inline spread wrap">
      <div className="prompt-chain-title"><strong>{label}{need&&<Need need={need}/>}</strong><small className="muted">{scope}</small></div>
      {origin&&<span className="editor-tag">{origin}</span>}
    </div>
    {written||editing?<>
      <Textarea className="prompt-input" aria-label={label} rows={rows} value={authored??''} autoFocus={editing&&!written}
        maxLength={promptLimit} onChange={e=>onChange(e.target.value)}/>
      <div className="inline wrap">
        <Button size="sm" variant="ghost" onClick={()=>{onChange('');setEditing(false);}}><RotateCcwIcon/>{t('prompt.restoreDefault')}</Button>
      </div>
    </>:<>
      <div className="prompt-effective" aria-label={label}>{effective?.text||'…'}</div>
      <div className="inline wrap">
        <Button size="sm" variant="outline" disabled={!effective} title={effective?undefined:t('prompt.previewPending')}
          onClick={()=>{setEditing(true);onChange(effective?.text??'');}}>
          <PencilIcon/>{t('prompt.rewrite')}</Button>
      </div>
    </>}
  </section>;
}

function PromptEditor({project,global,node,direction,onNode,onInvalid}:Omit<Props,'trigger'>&{onInvalid:(bad:boolean)=>void}) {
  const {t}=useI18n();
  const directional=isDirectionalMotion(node.common.action);
  const choices=selectedDirections(node,project);
  const [pick,setPick]=useState(direction);
  const focused=pick&&choices.includes(pick)?pick:choices[0]??'S';
  const delta=node.overrides[focused]??{};
  const [rawLayer,setRawLayer]=useState<Layer>('action');
  const [buffer,setBuffer]=useState<string>();
  const [copied,setCopied]=useState<'final'|'archive'>();
  const rawKeys=keysFor(rawLayer==='direction');
  const rawSource=rawLayer==='direction'?delta.prompt_layer??{}:node.prompt_layer;
  const raw=buffer??rawPrompt(rawSource,rawKeys);
  const parsed=buffer!==undefined?parseRawPrompt(raw,rawKeys):undefined;
  const invalid=!!parsed&&'error' in parsed;
  const archive=delta.legacy_prompt||node.legacy_prompt;
  const params=JSON.stringify({project:project.id,action:{
    ...node,directions:choices.includes(focused)?[focused]:[],
    overrides:node.overrides[focused]?{[focused]:node.overrides[focused]}:{}
  },direction:focused,global_prompt:global});
  const revision=project.masters[focused]+':'+project.identity+':'+params;
  const [preview,setPreview]=useState<{revision:string;value:CompiledPrompt}>();
  const current=preview?.revision===revision?preview.value:undefined;
  useEffect(()=>()=>window.studio.invalidRaw(false),[]);
  useEffect(()=>{
    if(invalid)return;
    let live=true;
    const timer=window.setTimeout(()=>{
      void window.studio.call<CompiledPrompt>('h3.previewPrompt',JSON.parse(params)).then(reply=>{
        if(live)setPreview({revision,value:reply.ok?reply.result:{parts:{},issue:reply.issue}});
      }).catch(()=>{
        if(live)setPreview({revision,value:{parts:{},issue:{key:'prompt.previewInvalid'}}});
      });
    },240);
    return ()=>{live=false;clearTimeout(timer);};
  },[params,revision,invalid]);
  const setLayer=(layer:Layer,next:PromptLayer)=>{
    const before=layer==='direction'?delta.prompt_layer??{}:node.prompt_layer;
    const sameBody=next.detailed_description?.trim()===before.detailed_description?.trim();
    if(layer==='action')onNode(row=>({...row,prompt_layer:next,legacy_full_body:sameBody?row.legacy_full_body:undefined}));
    else onNode(row=>({...row,overrides:{...row.overrides,[focused]:{
      ...row.overrides[focused],prompt_layer:next,legacy_full_body:sameBody?row.overrides[focused]?.legacy_full_body:undefined
    }}}));
  };
  const setPart=(layer:Layer,key:'detailed_description'|'direction_detail',text:string)=>{
    const next={...(layer==='direction'?delta.prompt_layer??{}:node.prompt_layer)};
    if(text)next[key]=text;
    else delete next[key];
    setLayer(layer,next);
  };
  const setSeed=(seed:string)=>onNode(row=>({...row,overrides:{...row.overrides,[focused]:{...row.overrides[focused],seed:seed||undefined}}}));
  const copy=async(kind:'final'|'archive',text:string)=>{
    try{await navigator.clipboard.writeText(text);setCopied(kind);}
    catch{setCopied(undefined);}
  };
  // Archived text stays copyable here and in the frozen takes; the card simply
  // goes back to the structured chain.
  const useStructured=()=>onNode(row=>({...row,legacy_prompt:undefined,overrides:row.overrides[focused]?{...row.overrides,
    [focused]:{...row.overrides[focused],legacy_prompt:undefined}}:row.overrides}));
  const resetRaw=()=>{setBuffer(undefined);onInvalid(false);};
  const traits=current?.parts.retention_analysis;
  const changed=(d:Direction)=>{
    const row=node.overrides[d];
    return !!(row?.seed||Object.keys(row?.prompt_layer??{}).length);
  };
  return <div className="prompt-workspace" onKeyDown={event=>{
    if(invalid&&(event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==='s'){
      event.preventDefault();event.stopPropagation();
    }
  }}>
    {archive&&<div className="archived-prompt">
      <strong>{t('prompt.archiveTitle')}</strong><small>{t('prompt.archiveHelp')}</small>
      <Textarea readOnly rows={4} aria-label={t('prompt.archiveTitle')} value={archive}/>
      <div className="inline wrap">
        <Button size="sm" variant="outline" onClick={()=>void copy('archive',archive)}>
          <CopyIcon/>{t(copied==='archive'?'prompt.copied':'prompt.copyArchive')}</Button>
        <Button size="sm" variant="secondary" disabled={invalid} title={invalid?t('prompt.invalidBlocks'):undefined} onClick={useStructured}>{t('prompt.useStructured')}</Button>
      </div>
    </div>}
    <section className="prompt-chain-part prompt-traits">
      <div className="prompt-chain-title"><strong>{t('prompt.chain.character')}</strong><small className="muted">{t('prompt.chain.characterScope')}</small></div>
      <div className="prompt-effective">{traits?.text||'…'}</div>
      <small className="muted">{t('prompt.chain.characterHelp')}</small>
    </section>
    {invalid&&<div className="inline spread wrap prompt-invalid" role="status">
      <small className="card-issue">{t('prompt.invalidBlocks')}</small>
      <Button size="sm" variant="outline" onClick={resetRaw}>{t('prompt.restoreValid')}</Button>
    </div>}
    <ChainText need={node.common.action==='custom'&&!global.detailed_description?.trim()?'required':undefined}
      label={t('prompt.chain.action')} scope={t(directional?'prompt.chain.actionScope':'prompt.chain.singleScope')} rows={5}
      authored={node.prompt_layer.detailed_description} effective={current?.parts.detailed_description}
      onChange={text=>setPart('action','detailed_description',text)}/>
    {directional&&<>
      <div className="prompt-directions" role="group" aria-label={t('prompt.chain.directions')}>
        {choices.map(d=><Button key={d} size="sm" variant={d===focused?'secondary':'outline'} aria-pressed={d===focused}
          title={invalid?t('prompt.invalidBlocks'):t(`direction.${d}`)} disabled={invalid} onClick={()=>{setPick(d);setCopied(undefined);if(rawLayer==='direction')resetRaw();}}>
          {d}{changed(d)&&<span className="part-edited" aria-label={t('prompt.directionChanged')}/>}
        </Button>)}
      </div>
      <ChainText key={focused} label={t('prompt.chain.direction',{direction:t(`direction.${focused}`)})}
        scope={t('prompt.chain.directionScope')} rows={3}
        authored={delta.prompt_layer?.direction_detail} effective={current?.parts.direction_detail}
        onChange={text=>setPart('direction','direction_detail',text)}/>
      <div className="prompt-seed"><Field label={t('prompt.directionSeed',{direction:focused})}><Input inputMode="numeric" value={delta.seed??''}
        placeholder={node.common.seed||(current?.seed?t('prompt.seedRecommended',{seed:current.seed}):'')}
        onChange={e=>setSeed(e.target.value)}/></Field></div>
    </>}
    <details className="prompt-submission">
      <summary>{t('prompt.finalTitle')}{current?.background&&<span className="editor-tag mono">{current.background.toUpperCase()}</span>}</summary>
      {current?.prompt&&!invalid?<div>
        <Textarea className="mono" aria-label={t('prompt.finalTitle')} readOnly rows={7} value={current.prompt}/>
        <Button size="sm" variant="outline" onClick={()=>void copy('final',current.prompt!)}><CopyIcon/>{t(copied==='final'?'prompt.copied':'prompt.copyFinal')}</Button>
      </div>:<small className="muted">{invalid?t('prompt.fixRaw'):current?.issue?translate(t,current.issue):t('prompt.previewPending')}</small>}
    </details>
    <details className="prompt-submission prompt-advanced">
      <summary>{t('prompt.advanced')}</summary>
      <div className="prompt-raw">
        <small className="muted">{t('prompt.rawHelp')}</small>
        {directional&&<div className="inline wrap">
          {(['action','direction'] as const).map(key=><Button key={key} size="sm" variant={rawLayer===key?'secondary':'ghost'}
            aria-pressed={rawLayer===key} disabled={invalid} title={invalid?t('prompt.invalidBlocks'):undefined} onClick={()=>{setRawLayer(key);resetRaw();}}>
            {key==='action'?t('prompt.chain.action'):t('prompt.chain.direction',{direction:t(`direction.${focused}`)})}
          </Button>)}
        </div>}
        <Textarea className="prompt-input mono" aria-label={t('prompt.rawInput')} aria-invalid={invalid}
          rows={10} value={raw} onChange={e=>{
            const text=e.target.value;
            const result=parseRawPrompt(text,rawKeys);
            setBuffer(text);onInvalid('error' in result);
            if('layer' in result)setLayer(rawLayer,result.layer);
          }}/>
        {parsed&&'error' in parsed&&<div className="inline spread wrap">
          <small className="card-issue" role="alert">{t(`prompt.rawError.${parsed.error}`,{line:parsed.line})}</small>
          <Button size="sm" variant="outline" onClick={resetRaw}>{t('prompt.restoreValid')}</Button>
        </div>}
      </div>
    </details>
  </div>;
}
