import {isDirectionalMotion} from './types';
import {useEffect,useState,type ReactElement} from 'react';
import {CopyIcon, RotateCcwIcon} from 'lucide-react';
import {Button} from '@/components/ui/button';
import {Dialog,DialogTrigger} from '@/components/ui/dialog';
import {NativeSelect} from '@/components/ui/native-select';
import {Textarea} from '@/components/ui/textarea';
import {selectedDirections} from './canvas-model';
import {EditorDialog} from './editor-dialog';
import {Field} from './field';
import {translate,useI18n} from './i18n';
import {keysFor,parseRawPrompt,promptLimit,rawPrompt} from './prompt-model';
import type {ActionNode,CompiledPrompt,Direction,Project,PromptField,PromptLayer,PromptScope} from './types';

type Props={
  trigger:ReactElement; project:Project; global:PromptLayer; actions:ActionNode[];
  node?:ActionNode; direction?:Direction; onGlobal?:(layer:PromptLayer)=>void;
  onNode?:(edit:(node:ActionNode)=>ActionNode)=>void;
};

export function PromptDialog({trigger,...props}:Props) {
  const {t}=useI18n();
  const [open,setOpen]=useState(false);
  const [invalid,setInvalid]=useState(false);
  return <Dialog open={open} onOpenChange={value=>{if(value||!invalid)setOpen(value);}}>
    <DialogTrigger asChild>{trigger}</DialogTrigger>
    {open&&<EditorDialog wide title={props.node?t('prompt.motionTitle',{name:props.node.name}):t('prompt.globalTitle')}
      description={t('prompt.dialogHelp')}>
      <PromptEditor {...props} onInvalid={value=>{setInvalid(value);window.studio.invalidRaw(value);}}/>
    </EditorDialog>}
  </Dialog>;
}

function PromptEditor({project,global,actions,node,direction,onGlobal,onNode,onInvalid}:Omit<Props,'trigger'>&{onInvalid:(bad:boolean)=>void}) {
  const {t}=useI18n();
  const [scope,setScope]=useState<PromptScope>(node?'action':'global');
  const [previewId,setPreviewId]=useState(node?.id??actions[0]?.id??'');
  const target=node??actions.find(row=>row.id===previewId)??actions[0];
  const [directionPick,setDirection]=useState(direction);
  const choices=target?selectedDirections(target,project):[];
  const focused=directionPick&&choices.includes(directionPick)?directionPick:choices[0]??'S';
  const delta=node?.overrides[focused]??{};
  const layer=scope==='direction'?delta.prompt_layer??{}:scope==='action'?node?.prompt_layer??{}:global;
  const archive=scope==='direction'?delta.legacy_prompt:scope==='action'?node?.legacy_prompt:undefined;
  const [discard,setDiscard]=useState(false);
  const [mode,setMode]=useState<'parts'|'raw'>('parts');
  const [part,setPart]=useState<PromptField>('detailed_description');
  const [buffer,setBuffer]=useState<string>();
  const [copied,setCopied]=useState<'final'|'archive'>();
  const keys=keysFor(scope==='direction');
  const raw=buffer??rawPrompt(layer,keys);
  const parsed=mode==='raw'?parseRawPrompt(raw,keys):undefined;
  const invalid=!!parsed&&'error' in parsed;
  const effectivePart=keys.includes(part)?part:'detailed_description';
  const value=layer[effectivePart]??'';
  const params=target?JSON.stringify({project:project.id,action:{
    ...target,directions:choices.includes(focused)?[focused]:[],
    overrides:target.overrides[focused]?{[focused]:target.overrides[focused]}:{}
  },direction:focused,global_prompt:global}):'';
  const revision=project.masters[focused]+':'+project.identity+':'+params;
  const [preview,setPreview]=useState<{revision:string;value:CompiledPrompt}>();
  const current=preview?.revision===revision?preview.value:undefined;
  useEffect(()=>()=>window.studio.invalidRaw(false),[]);
  useEffect(()=>{
    if(!params||invalid)return;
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
  const change=(next:PromptLayer)=>{
    const sameBody=next.detailed_description?.trim()===layer.detailed_description?.trim();
    if(scope==='global')onGlobal?.(next);
    else if(scope==='action')onNode?.(row=>({...row,prompt_layer:next,legacy_full_body:sameBody?row.legacy_full_body:undefined}));
    else onNode?.(row=>({...row,overrides:{...row.overrides,[focused]:{
      ...row.overrides[focused],prompt_layer:next,legacy_full_body:sameBody?row.overrides[focused]?.legacy_full_body:undefined
    }}}));
  };
  const changeField=(text:string)=>{
    const next={...layer};
    if(text)next[effectivePart]=text;
    else delete next[effectivePart];
    change(next);
  };
  const pickScope=(value:PromptScope)=>{
    setScope(value);setBuffer(undefined);setDiscard(false);setCopied(undefined);
    setPart(value==='direction'?'direction_detail':'detailed_description');
  };
  const resetBuffer=()=>{setBuffer(undefined);onInvalid(false);};
  const copy=async(kind:'final'|'archive',text:string)=>{
    try{await navigator.clipboard.writeText(text);setCopied(kind);}
    catch{setCopied(undefined);}
  };
  const removeArchive=()=>{
    if(scope==='action')onNode?.(row=>({...row,legacy_prompt:undefined}));
    if(scope==='direction')onNode?.(row=>({...row,overrides:{...row.overrides,
      [focused]:{...row.overrides[focused],legacy_prompt:undefined}}}));
    setDiscard(false);setCopied(undefined);
  };
  const inherited=current?.parts[effectivePart];
  const lengthLeft=promptLimit-Object.entries(layer).reduce((n,[k,text])=>n+(k===effectivePart?0:text.length),0);
  return <div className="prompt-workspace" onKeyDown={event=>{
    if(invalid&&(event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==='s'){
      event.preventDefault();event.stopPropagation();
    }
  }}>
    <div className="editor-toolbar">
      <div className="inline wrap">
        {isDirectionalMotion(node?.common.action)?(['action','direction'] as const).map(key=>
          <Button key={key} size="sm" variant={scope===key?'secondary':'outline'} aria-pressed={scope===key}
            disabled={invalid} onClick={()=>pickScope(key)}>{t(`prompt.scope.${key}`)}</Button>):
          <span className="eyebrow">{t(`prompt.scope.${scope}`)}</span>}
      </div>
      <div className="inline wrap prompt-context">
        {!node&&actions.length>1&&<Field label={t('prompt.previewAction')}><NativeSelect disabled={invalid} value={target?.id??''}
          onChange={e=>{setPreviewId(e.target.value);setDirection(undefined);setCopied(undefined);}}>
          {actions.map(row=><option key={row.id} value={row.id}>{row.name}</option>)}
        </NativeSelect></Field>}
        {isDirectionalMotion(target?.common.action)&&choices.length>1?<Field label={t('prompt.previewDirection')}>
          <NativeSelect disabled={invalid} value={focused} onChange={e=>{
            setDirection(e.target.value as Direction);setBuffer(undefined);setDiscard(false);setCopied(undefined);
          }}>{choices.map(d=><option key={d} value={d}>{d} · {t(`direction.${d}`)}</option>)}</NativeSelect>
        </Field>:target&&choices.length>0&&<span className="editor-tag">{focused} · {t(`direction.${focused}`)}</span>}
      </div>
    </div>
    {archive&&<div className="archived-prompt">
      <strong>{t('prompt.archiveTitle')}</strong><small>{t('prompt.archiveHelp')}</small>
      <Textarea readOnly rows={4} aria-label={t('prompt.archiveTitle')} value={archive}/>
      <div className="inline wrap">
        <Button size="sm" variant="outline" onClick={()=>void copy('archive',archive)}>
          <CopyIcon/>{t(copied==='archive'?'prompt.copied':'prompt.copyArchive')}</Button>
        <Button size="sm" variant="ghost" disabled={invalid} onClick={()=>setDiscard(true)}>{t('prompt.useStructured')}</Button>
      </div>
      {discard&&<div className="inline wrap">
        <small>{t('prompt.forgetArchiveHelp')}</small>
        <Button size="sm" variant="outline" disabled={invalid} onClick={removeArchive}>{t('prompt.forgetArchive')}</Button>
        <Button size="sm" variant="ghost" onClick={()=>setDiscard(false)}>{t('edit.cancel')}</Button>
      </div>}
    </div>}
    <div className="prompt-surface">
      <div className="inline spread wrap">
        <div className="inline">
          {(['parts','raw'] as const).map(key=><Button key={key} size="sm" variant={mode===key?'secondary':'ghost'}
            aria-pressed={mode===key} disabled={invalid&&key!=='raw'} onClick={()=>{if(mode!==key){setMode(key);resetBuffer();}}}>
            {t(`prompt.mode.${key}`)}
          </Button>)}
        </div>
        <small className="muted">{t('prompt.layerHelp')}</small>
      </div>
      {mode==='parts'?<div className="prompt-parts">
        <div className="prompt-part-list" role="group" aria-label={t('prompt.mode.parts')}>
          {keys.map(key=><Button key={key} size="sm" variant={key===effectivePart?'secondary':'ghost'}
            aria-pressed={key===effectivePart} onClick={()=>setPart(key)}>
            {t(`prompt.field.${key}`)}{layer[key]?.trim()&&<span className="part-edited" aria-label={t('prompt.overridden')}/>}
          </Button>)}
        </div>
        <div className="prompt-part">
          <div className="inline spread wrap">
            <code>{effectivePart}</code>
            {inherited&&<span className="editor-tag">{t(`prompt.scope.${inherited.source}`)}</span>}
          </div>
          {effectivePart==='summary'&&current?.with_identity===false&&<small className="muted">{t('prompt.summaryDual')}</small>}
          <Field label={t(`prompt.field.${effectivePart}`)}><Textarea className="prompt-input" rows={5} value={value}
            maxLength={Math.max(0,lengthLeft)} placeholder={t('prompt.inheritPlaceholder')}
            onChange={e=>changeField(e.target.value)}/></Field>
          <div className="inline spread wrap">
            <small className="muted">{t('prompt.effective')}</small>
            <Button size="sm" variant="ghost" disabled={!value} onClick={()=>changeField('')}><RotateCcwIcon/>{t('prompt.inherit')}</Button>
          </div>
          <div className="prompt-effective">{inherited?.text||'—'}</div>
        </div>
      </div>:<div className="prompt-raw">
        <small className="muted">{t('prompt.rawHelp')}</small>
        <Textarea className="prompt-input mono" aria-label={t('prompt.rawInput')} aria-invalid={invalid}
          rows={10} value={raw} onChange={e=>{
            const text=e.target.value;
            const result=parseRawPrompt(text,keys);
            setBuffer(text);onInvalid('error' in result);
            if('layer' in result)change(result.layer);
          }}/>
        {parsed&&'error' in parsed&&<div className="inline spread wrap">
          <small className="card-issue" role="alert">{t(`prompt.rawError.${parsed.error}`,{line:parsed.line})}</small>
          <Button size="sm" variant="outline" onClick={resetBuffer}>{t('prompt.restoreValid')}</Button>
        </div>}
      </div>}
    </div>
    <details className="prompt-submission">
      <summary>{t('prompt.finalTitle')}{current?.background&&<span className="editor-tag mono">{current.background.toUpperCase()}</span>}</summary>
      {current?.prompt&&!invalid?<div>
        <Textarea className="mono" aria-label={t('prompt.finalTitle')} readOnly rows={7} value={current.prompt}/>
        <Button size="sm" variant="outline" onClick={()=>void copy('final',current.prompt!)}><CopyIcon/>{t(copied==='final'?'prompt.copied':'prompt.copyFinal')}</Button>
      </div>:<small className="muted">{invalid?t('prompt.fixRaw'):!target?t('prompt.needAction'):
        current?.issue?translate(t,current.issue):t('prompt.previewPending')}</small>}
    </details>
  </div>;
}
