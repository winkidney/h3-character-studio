import {cloneElement, useId, type ReactElement, type ReactNode} from 'react';
import {Label} from '@/components/ui/label';
import {useI18n} from './i18n';

type Control = ReactElement<{id?: string; 'aria-invalid'?: boolean; 'aria-describedby'?: string}>;

/**
 * A labelled control. `need` marks it required or optional; `error` (shown instead of `hint`) explains what to fix.
 * The visible tag stays out of the accessible name; the note below carries it for screen readers.
 */
/** `action` is a small button for the value, at the end of the label row (outside the label). */
export function Field({label,children,need,hint,error,action}:{label:string;children:Control;need?:'required'|'optional';
  hint?:string;error?:string;action?:ReactNode}) {
  const {t}=useI18n();
  const id=useId(), note=id+'-note';
  const needText=need&&t(need==='required'?'field.required':'field.optional');
  const described=!!(error||hint||need);
  return <div className="inspector-field" data-invalid={error?'true':undefined}>
    {/* The tag sits beside the label, not inside it, so the control's accessible name stays the bare label. */}
    <div className="field-label"><Label htmlFor={id}>{label}</Label>
      {needText&&<span className={'field-need '+need} aria-hidden="true">{needText}</span>}
      {action&&<span className="field-action">{action}</span>}</div>
    {cloneElement(children,{id,...(error?{'aria-invalid':true}:{}),...(described?{'aria-describedby':note}:{})})}
    {described&&<small id={note} className={error?'field-error':'field-hint'} role={error?'alert':undefined}>
      {needText&&<span className="sr-only">{needText}. </span>}{error??hint}</small>}
  </div>;
}

/**
 * Ref for a <details> that opens while it holds a problem but never closes by itself,
 * so a section does not snap shut under the cursor once the value becomes valid.
 */
export const openWhen=(problem:boolean)=>(element:HTMLDetailsElement|null)=>{if(element&&problem)element.open=true;};

/** The same tag for groups that are not a single control (checkbox sets, chips). */
export function Need({need}:{need:'required'|'optional'}) {
  const {t}=useI18n();
  // The hidden comma keeps a group's accessible name readable ("Sizes, Required").
  return <span className={'field-need '+need}><span className="sr-only">, </span>{t(need==='required'?'field.required':'field.optional')}</span>;
}
