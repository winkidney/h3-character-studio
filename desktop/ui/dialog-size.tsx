import {useState} from 'react';
import {Maximize2Icon, Minimize2Icon} from 'lucide-react';
import {Button} from '@/components/ui/button';
import {useI18n} from './i18n';

const key='h3.dialog.maximized';

/** Large previews can fill the app window; the choice is remembered on this computer for every preview. */
export function useMaximized():[boolean,()=>void] {
  const [value,setValue]=useState(()=>localStorage.getItem(key)==='true');
  return [value,()=>setValue(current=>{
    localStorage.setItem(key,String(!current));
    return !current;
  })];
}

/** Sits left of the dialog's close button. */
export function MaximizeButton({maximized,toggle}:{maximized:boolean;toggle:()=>void}) {
  const {t}=useI18n();
  const label=t(maximized?'preview.unmaximize':'preview.maximize');
  return <Button size="icon-sm" variant="ghost" className="dialog-max-toggle" aria-label={label} title={label}
    aria-pressed={maximized} onClick={toggle}>{maximized?<Minimize2Icon/>:<Maximize2Icon/>}</Button>;
}
