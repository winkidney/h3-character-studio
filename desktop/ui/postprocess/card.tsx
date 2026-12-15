import {useState} from 'react';
import {Settings2Icon} from 'lucide-react';
import {Button} from '@/components/ui/button';
import {Checkbox} from '@/components/ui/checkbox';
import {Dialog} from '@/components/ui/dialog';
import {Label} from '@/components/ui/label';
import {postId, renderOrder} from '../canvas-model';
import {useI18n, type Issue} from '../i18n';
import {asset, type Invoke, type Project} from '../types';
import {describe} from './controls';
import {PostprocessDialog} from './dialog';
import {frameAsset} from './frames';
import type {PostSettings} from './types';
import './postprocess.css';

/** The workflow card between finishing and export: off by default; on, it shows the palette and a before/after frame.
 * `finishing` is the card to show when there is no finished version yet. */
export function PostprocessCard({project, run, busy, locate, finishing}:{project:Project; run:Invoke; busy:boolean;
  locate:(id:string)=>void; finishing:string}) {
  const {t} = useI18n();
  const [open, setOpen] = useState(false);
  const [pending, setPending] = useState<boolean>();  // the switch's new position while it is being saved
  const [issue, setIssue] = useState<Issue>();
  const value = project.postprocess;
  const enabled = !!value?.enabled;
  const latest = project.renders.filter(r => r.variants.length).sort(renderOrder)[0];
  const frame = latest?.variants[0]?.frames[0];
  const toggle = async (on:boolean) => {
    setPending(on);
    setIssue(undefined);
    try {
      // Only the switch changes; a project that never used it starts from the defaults the worker gives.
      let settings:PostSettings|null|undefined = value;
      if (!settings) {
        const reply = await window.studio.call<{settings:PostSettings}>('post.state', {project:project.id});
        if (!reply.ok) throw reply.issue;
        settings = reply.result.settings;
      }
      await run('post.save', {settings:{enabled:on, profile:settings.profile, profile_id:settings.profile_id, samples:settings.samples}},
        {raise:true});
    } catch (error) {setIssue(error as Issue);} finally {setPending(undefined);}
  };
  return <div className="post-card" data-testid="post-card">
    <Label className="toggle post-enable"><Checkbox checked={pending ?? enabled} disabled={busy || pending !== undefined}
      data-testid="post-card-enabled"
      onCheckedChange={on => void toggle(on === true)}/>
      <span>{t('post.enable')}<small>{t(enabled ? 'post.cardOn' : 'post.cardOff')}</small></span></Label>
    {issue && <p className="card-issue" role="alert">{describe(t, issue)}</p>}
    {enabled && value?.output && <div className="post-card-palette" data-testid="post-card-palette">
      <small>{t('post.cardPalette', {count:value.output.length,
        profile:value.profile_id === 'auto' ? t('post.autoProfile') : value.profile.name})}</small>
      <div>{value.output.map(c => <i key={c} className="post-chip" style={{background:c}} title={c}/>)}</div>
    </div>}
    {enabled && frame && <div className="post-card-compare">
      <figure><div className="checker"><img src={asset(project.id, frame.path)} alt=""/></div><figcaption>{t('post.original')}</figcaption></figure>
      <figure><div className="checker"><img src={frameAsset(project, frame.path)} alt="" data-testid="post-card-after"/></div>
        <figcaption>{t('post.processed')}</figcaption></figure>
    </div>}
    {enabled && !frame && <small>{t('post.cardNoRenders')}</small>}
    <div className="inline">
      <Button size="sm" variant="outline" onClick={() => setOpen(true)} data-testid="postprocess-open">
        <Settings2Icon/>{t('post.settings')}</Button>
    </div>
    <Dialog open={open} onOpenChange={setOpen}>
      {open && <PostprocessDialog project={project} run={run} close={() => setOpen(false)}
        toFinishing={() => {setOpen(false); locate(finishing);}} applied={() => locate(postId)}/>}
    </Dialog>
  </div>;
}
