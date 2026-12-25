import {CircleHelpIcon} from 'lucide-react';
import {Button} from '@/components/ui/button';
import {Tooltip, TooltipContent, TooltipProvider, TooltipTrigger} from '@/components/ui/tooltip';

/** A "?" next to an action that explains it on hover or keyboard focus; screen readers get the text as the button's
 * description. */
export function HelpTip({label, text, testId}: {label: string; text: string; testId?: string}) {
  return <TooltipProvider delayDuration={200}>
    <Tooltip>
      <TooltipTrigger asChild>
        <Button type="button" size="icon-xs" variant="ghost" className="help-tip" aria-label={label} data-testid={testId}>
          <CircleHelpIcon/>
        </Button>
      </TooltipTrigger>
      <TooltipContent side="top" className="help-tip-content">{text}</TooltipContent>
    </Tooltip>
  </TooltipProvider>;
}
