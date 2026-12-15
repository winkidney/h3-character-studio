// Palette post-processing: a project-wide, non-destructive colour pass over finished sprites. The rest of the
// interface uses only what this file exports; the worker side is h3_character_studio.studio.postprocess.
import {useState} from 'react';
import {Button} from '@/components/ui/button';
import {Dialog} from '@/components/ui/dialog';
import {useI18n} from '../i18n';
import {asset, type Invoke, type Project} from '../types';
import {PostprocessDialog} from './dialog';

export type {PostSettings} from './types';

export function PostprocessButton({project, run}:{project:Project; run:Invoke}) {
  const {t} = useI18n();
  const [open, setOpen] = useState(false);
  const enabled = !!project.postprocess?.enabled;
  return <>
    <Button variant="outline" size="sm" onClick={() => setOpen(true)} data-testid="postprocess-open"
      title={t(enabled ? 'post.onHint' : 'post.offHint')}>
      <span className={`post-dot ${enabled ? 'on' : ''}`} aria-hidden="true"/>{t('post.button')}
    </Button>
    <Dialog open={open} onOpenChange={setOpen}>
      {open && <PostprocessDialog project={project} run={run} close={() => setOpen(false)}/>}
    </Dialog>
  </>;
}

/** The export card's note on what post-processing adds to an export. */
export function PostExportNote({project}:{project:Project}) {
  const {t} = useI18n();
  const value = project.postprocess;
  if (!value?.enabled) return null;
  return <small className="field-hint post-export-note" data-testid="export-postprocess">
    {value.output ? t('export.postprocess', {count:value.output.length}) : t('export.postprocessPending')}</small>;
}

/** A finished sprite frame, shown through palette post-processing when the project turns it on. */
// A shared project arrives enabled but without a palette: 'pending' still routes through post-processing, which
// resolves the palette on first use (the next state poll then brings the real digest and fresh URLs).
export const frameAsset = (project:Project, path:string) => project.postprocess?.enabled
  ? 'studio-asset://project/preview?' + new URLSearchParams({id:project.id, path, post:project.postprocess.digest ?? 'pending'})
  : asset(project.id, path);
