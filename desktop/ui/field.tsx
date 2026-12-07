import {cloneElement, useId, type ReactElement} from 'react';
import {Label} from '@/components/ui/label';

export function Field({label,children}:{label:string;children:ReactElement<{id?:string}>}) {
  const id=useId();
  return <div className="inspector-field"><Label htmlFor={id}>{label}</Label>{cloneElement(children,{id})}</div>;
}
