import {useRef, useState} from 'react';
import {CircleAlertIcon, InfoIcon, WandSparklesIcon} from 'lucide-react';
import {Button} from '@/components/ui/button';
import {Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle} from '@/components/ui/dialog';
import {knownMessage, useI18n, type Values} from './i18n';
import {PreviewBackgroundSwitch} from './preview-background';
import type {Fit, Invoke} from './types';

type Severity = 'blocking'|'fixable'|'choice'|'warn'|'info';
export type ImageCheck = {id:string; size:[number,number]; fixes:string[]; needs_fix?:boolean;
  issues:{code:string; severity:Severity; values:Values}[]};
type Pending = {path:string; params:Record<string,unknown>; check:ImageCheck; done:(value:unknown)=>void};

const preview = (id:string, kind:'original'|'fixed'|'canvas'|'natural') => 'studio-asset://intake/preview?' + new URLSearchParams({id, kind});
const fileName = (path:string) => path.split(/[\\/]/).pop() ?? path;

/**
 * Choose a PNG, check it, and import it. Problems open a dialog that names each
 * one with advice; fixes run only after the user confirms them.
 */
export function useImageImport(run:Invoke) {
  const {t}=useI18n();
  const [pending,setPending]=useState<Pending>();
  const [fit,setFit]=useState<Fit>();
  const busy=useRef(false);
  // `cancel()` bumps this, so a pick still choosing or checking when its caller went away never comes back.
  const epoch=useRef(0);
  const pick=async(params:Record<string,unknown>&{role:string})=>{
    if(busy.current)return undefined;
    const mine=epoch.current;
    const [path]=await window.studio.choose('png');
    if(!path||mine!==epoch.current)return undefined;
    const check=await run('image.check',{path,role:params.role}) as ImageCheck|undefined;
    if(!check||mine!==epoch.current)return undefined;
    if(check.issues.every(issue=>issue.severity==='info'))return run('image.import',{path,...params});
    setFit(undefined);
    return new Promise(done=>setPending({path,params,check,done}));
  };
  const finish=async(fixes?:string[])=>{
    if(!pending)return;
    const {path,params,done}=pending;
    setPending(undefined);
    if(!fixes){done(undefined);return;}
    busy.current=true;
    try {done(await run('image.import',{path,...params,...(fixes.length?{fixes}:{}),...(fit?{fit}:{})}));}
    finally {busy.current=false;}
  };
  const check=pending?.check;
  const size=check?.issues.find(issue=>issue.severity==='choice')?.values as {height:number;standard:number}|undefined;
  const unanswered=!!size&&!fit;
  const blocked=!!check?.issues.some(issue=>issue.severity==='blocking');
  const label=(code:string,values:Values)=>{
    const key=`intake.${code}`;
    return knownMessage(key)?t(key,values):code;
  };
  const dialog=<Dialog open={!!pending} onOpenChange={open=>{if(!open)void finish();}}>
    {pending&&check&&<DialogContent className="image-check" data-testid="image-check">
      <DialogHeader>
        <DialogTitle>{t('intake.title')}</DialogTitle>
        <DialogDescription>{fileName(pending.path)} · {check.size[0]} × {check.size[1]}</DialogDescription>
      </DialogHeader>
      <div className="image-check-previews">
        <figure><img className="checker" src={preview(check.id,'original')} alt={t('intake.original')}/><figcaption>{t('intake.original')}</figcaption></figure>
        {check.fixes.length>0&&<figure><img className="checker" src={preview(check.id,'fixed')} alt={t('intake.fixed')}/>
          <figcaption>{t('intake.fixed')}</figcaption></figure>}
      </div>
      <PreviewBackgroundSwitch/>
      <ul className="image-check-issues">
        {check.issues.map(issue=><li key={issue.code} data-severity={issue.severity}>
          {issue.severity==='fixable'?<WandSparklesIcon/>:issue.severity==='info'?<InfoIcon/>:<CircleAlertIcon/>}
          <span>{label(issue.code,issue.values)}</span>
        </li>)}
      </ul>
      {size&&!blocked&&<fieldset className="image-check-fit" data-testid="image-check-fit">
        <legend>{t('intake.fitChoice')}</legend>
        <div className="image-check-previews">
          {([['canvas','canvas',size.standard],['original','natural',size.height]] as const).map(([value,kind,height])=>
            <label key={value} data-chosen={fit===value||undefined}>
              <img className="checker" src={preview(check.id,kind)} alt=""/>
              <span><input type="radio" name="image-fit" checked={fit===value} onChange={()=>setFit(value)}/>
                {t(value==='canvas'?'intake.fitCanvas':'intake.fitOriginal',{height})}</span>
            </label>)}
        </div>
        <p>{t('intake.fitHelp')}</p>
      </fieldset>}
      {blocked&&<p className="image-check-requirements">{t('intake.requirements')}</p>}
      {!blocked&&check.needs_fix&&<p className="image-check-requirements">{t('intake.masterNeedsFix')}</p>}
      <DialogFooter>
        <Button variant="ghost" onClick={()=>void finish()}>{t('intake.cancel')}</Button>
        {!blocked&&!check.needs_fix&&<Button variant="outline" disabled={unanswered} title={unanswered?t('intake.fitRequired'):undefined} onClick={()=>void finish([])}>{t('intake.importOriginal')}</Button>}
        {!blocked&&check.fixes.length>0&&<Button disabled={unanswered} title={unanswered?t('intake.fitRequired'):undefined} onClick={()=>void finish(check.fixes)}><WandSparklesIcon/>{t('intake.importFixed')}</Button>}
      </DialogFooter>
    </DialogContent>}
  </Dialog>;
  const cancel=()=>{epoch.current++;if(pending)void finish();};
  return {pick,dialog,cancel};
}
