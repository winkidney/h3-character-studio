import {InfoIcon} from 'lucide-react';
import {Button} from '@/components/ui/button';
import {explain, useI18n, type Problem, type Translator} from './i18n';

/** Why an action is unavailable, and the one step that makes it available. */
export type Block = {reason: Problem; fix?: {label: string; run: () => void}};

export const blockTitle = (t: Translator, block?: Block) => block ? explain(t, block.reason) : undefined;

export function Blocked({block, testId}: {block?: Block; testId?: string}) {
  const {t} = useI18n();
  if (!block) return null;
  return <p className="blocked-hint" role="status" data-testid={testId}>
    <InfoIcon aria-hidden="true"/><span>{explain(t, block.reason)}</span>
    {block.fix && <Button size="xs" variant="link" onClick={block.fix.run}>{block.fix.label}</Button>}
  </p>;
}
