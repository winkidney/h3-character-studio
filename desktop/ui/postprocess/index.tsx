// Palette post-processing: a project-wide, non-destructive colour pass over finished sprites. The rest of the
// interface uses only what this file exports; the worker side is h3_character_studio.studio.postprocess.
import {useI18n} from '../i18n';
import type {Project} from '../types';

export {PostprocessCard} from './card';
export {frameAsset} from './frames';
export type {PostSettings} from './types';

/** The export card's note on what post-processing adds to an export. */
export function PostExportNote({project}:{project:Project}) {
  const {t} = useI18n();
  const value = project.postprocess;
  if (!value?.enabled) return null;
  return <small className="field-hint post-export-note" data-testid="export-postprocess">
    {value.output ? t('export.postprocess', {count:value.output.length}) : t('export.postprocessPending')}</small>;
}

/** Marks a finished frame that is shown through post-processing. */
export function PostBadge({project}:{project:Project}) {
  const {t} = useI18n();
  const value = project.postprocess;
  if (!value?.enabled) return null;
  return <span className="post-badge-on" data-testid="post-badge" title={t('post.badgeHelp')}>
    {value.output ? t('post.badge', {count:value.output.length}) : t('post.badgePending')}</span>;
}
