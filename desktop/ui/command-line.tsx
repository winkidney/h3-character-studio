import {useEffect, useState} from 'react';
import {Badge} from '@/components/ui/badge';
import {Button} from '@/components/ui/button';
import {translate, useI18n, type Issue} from './i18n';
import type {CommandLineTool} from './types';

export function CommandLineSection() {
  const {t}=useI18n();
  const [tool,setTool]=useState<CommandLineTool>();
  const [issue,setIssue]=useState<Issue>();
  const [busy,setBusy]=useState(false);
  const act=async(action:'status'|'install'|'remove')=>{
    setBusy(true);
    try{
      const reply=await window.studio.commandLine(action);
      setIssue(reply.ok?undefined:reply.issue);
      if(reply.ok)setTool(reply.result);
    }finally{setBusy(false);}
  };
  useEffect(()=>{void act('status');},[]);
  const installed=tool?.state==='installed';
  const notice=issue??(tool?.state==='foreign'?{key:'cliTool.foreign',values:{path:tool.file}}:undefined);
  return <section aria-labelledby="cli-tool-title">
    <h3 id="cli-tool-title">{t('cliTool.title')} {tool&&<Badge variant="secondary">{t(installed?'cliTool.installed':'settings.notInstalled')}</Badge>}</h3>
    <p>{t('cliTool.description')}</p>
    {installed&&<p role="status">{t('cliTool.path',{path:tool.file})}</p>}
    {installed&&!tool.onPath&&<p className="notice">{t('cliTool.offPath',{folder:tool.folder})}</p>}
    {installed&&<p>{t('cliTool.skill',{command:'rift-frame skill install'})}</p>}
    {notice&&<p className="notice" role="alert">{translate(t,notice)}</p>}
    <div className="inline wrap">
      <Button variant="outline" disabled={busy} onClick={()=>void act('install')}>
        {t(busy?'cliTool.working':installed?'cliTool.reinstall':'cliTool.install')}</Button>
      {installed&&<Button variant="ghost" disabled={busy} onClick={()=>void act('remove')}>{t('cliTool.remove')}</Button>}
    </div>
  </section>;
}
