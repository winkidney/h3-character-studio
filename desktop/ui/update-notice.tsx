import {useCallback, useEffect, useRef, useState} from 'react';
import {DownloadIcon, XIcon} from 'lucide-react';
import {Alert, AlertDescription, AlertTitle} from '@/components/ui/alert';
import {Button} from '@/components/ui/button';
import {Checkbox} from '@/components/ui/checkbox';
import {Label} from '@/components/ui/label';
import {useI18n, type Preferences} from './i18n';
import type {UpdateInfo} from './types';

// The worker reuses an answer younger than this, so reopening the app does not ask the website each time.
const STARTUP_MAX_AGE = 6 * 3600;

export function useUpdateCheck(enabled:boolean) {
  const [info,setInfo]=useState<UpdateInfo>();
  const [checking,setChecking]=useState(false);
  const running=useRef(false);
  const check=useCallback(async(maxAge?:number)=>{
    if(running.current)return;
    running.current=true;
    setChecking(true);
    try {
      const response=await window.studio.call<UpdateInfo>('update.check',maxAge===undefined?{}:{max_age:maxAge});
      if(response.ok)setInfo(response.result);
    } catch {
      // The notice is optional; Settings shows the last answer, if any.
    } finally {running.current=false;setChecking(false);}
  },[]);
  // Only at startup: turning the option on later does not trigger a request by itself.
  const startup=useRef(enabled);
  useEffect(()=>{if(startup.current)void check(STARTUP_MAX_AGE);},[check]);
  return {info,checking,check};
}

const openDownloads=()=>void window.studio.openOfflineDownloads().catch(()=>false);

export function UpdateBanner({info,skipped,onSkip}:{info?:UpdateInfo;skipped:string;onSkip:(version:string)=>void}) {
  const {t}=useI18n();
  const [closed,setClosed]=useState('');
  if(!info?.newer||!info.latest||info.latest===skipped||info.latest===closed)return null;
  const latest=info.latest;
  return <Alert className="banner update-banner" role="status" data-testid="update-banner">
    <AlertTitle>{t('update.available',{version:latest})}</AlertTitle>
    <AlertDescription>
      {info.notes&&<p>{info.notes}</p>}
      <p>{t('update.manual',{current:info.current})}</p>
      <div className="inline wrap">
        <Button size="sm" onClick={openDownloads}><DownloadIcon/>{t('update.download')}</Button>
        <Button size="sm" variant="outline" onClick={()=>onSkip(latest)}>{t('update.skip')}</Button>
      </div>
    </AlertDescription>
    <Button size="icon-sm" variant="ghost" aria-label={t('shell.dismiss')} onClick={()=>setClosed(latest)}><XIcon/></Button>
  </Alert>;
}

export function UpdateSection({preferences,setPreferences,release,info,checking,check}:{preferences:Preferences;
  setPreferences:(change:Partial<Preferences>)=>void;release?:string;info?:UpdateInfo;checking:boolean;check:()=>void}) {
  const {t,locale}=useI18n();
  const checked=info?new Date(info.checked_at*1000).toLocaleString(locale):null;
  return <section className="preferences-section" aria-labelledby="update-heading">
    <h3 id="update-heading">{t('update.title')}</h3>
    <p>{t('update.current',{version:release??info?.current??'—'})}</p>
    <Label className="toggle"><Checkbox data-testid="update-on-start" checked={preferences.updateCheck}
      onCheckedChange={value=>setPreferences({updateCheck:value===true})}/>
      <span>{t('update.onStart')}<small>{t('update.privacy')}</small></span></Label>
    {info&&!checking&&<p role="status" data-testid="update-result">
      {info.error?t(info.error)
        :info.newer?t('update.available',{version:info.latest??''}):t('update.latest',{time:checked??''})}</p>}
    <div className="inline wrap">
      <Button variant="outline" disabled={checking} onClick={check}>{t(checking?'update.checking':'update.check')}</Button>
      {info?.newer&&<Button onClick={openDownloads}><DownloadIcon/>{t('update.download')}</Button>}
    </div>
  </section>;
}
