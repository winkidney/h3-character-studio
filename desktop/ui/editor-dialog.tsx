import type {ReactNode} from 'react';
import {XIcon} from 'lucide-react';
import {Button} from '@/components/ui/button';
import {DialogClose, DialogContent, DialogDescription, DialogHeader, DialogTitle} from '@/components/ui/dialog';
import {useI18n} from './i18n';

export function EditorDialog({title,description,children,wide=false}:{
  title:string;description:string;children:ReactNode;wide?:boolean;
}) {
  const {t}=useI18n();
  return <DialogContent showCloseButton={false} className={`editor-dialog ${wide?'wide-editor':''}`}>
    <DialogHeader><DialogTitle>{title}</DialogTitle><DialogDescription>{description}</DialogDescription></DialogHeader>
    <div className="editor-body">{children}</div>
    <DialogClose asChild><Button variant="ghost" className="absolute top-2 right-2" size="icon-sm" aria-label={t('editor.close')}><XIcon/></Button></DialogClose>
  </DialogContent>;
}
