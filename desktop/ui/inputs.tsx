import {useState} from 'react';
import {FileImageIcon, ShapesIcon, SlidersHorizontalIcon} from 'lucide-react';
import {Button} from '@/components/ui/button';
import {Dialog, DialogClose, DialogTrigger} from '@/components/ui/dialog';
import {Input} from '@/components/ui/input';
import {Field, Need} from './field';
import {Textarea} from '@/components/ui/textarea';
import {promptLimit} from './prompt-model';
import {EditorDialog} from './editor-dialog';
import {useI18n} from './i18n';
import {ReferenceViewer, type ReferenceCell} from './reference-viewer';
import {asset, type Direction, type Invoke, type Project, type PromptLayer} from './types';

const compass: (Direction|null)[] = ['NW','N','NE','W',null,'E','SW','S','SE'];

export const directionImage = (project:Project,direction:Direction) => {
  const master=project.images.find(image=>image.id===project.masters[direction]);
  return project.images.find(image=>image.id===master?.provenance.source) ?? master;
};

export function ReferenceCard({project,direction,select,name,onName,run,onPreset,busy,global,onGlobal,drafts}:{
  project:Project;direction:Direction;select:(direction:Direction)=>void;name:string;onName:(name:string)=>void;
  run:Invoke;onPreset:()=>void;busy:boolean;global:PromptLayer;onGlobal:(layer:PromptLayer)=>void;drafts?:string[];
}) {
  const {t}=useI18n();
  const [viewing,setViewing]=useState<ReferenceCell>();
  const design=project.images.find(image=>image.id===project.identity);
  // Every cell opens the same viewer; a direction cell also becomes the current direction (new motions start there).
  const open=(cell:ReferenceCell)=>{if(cell!=='design')select(cell);setViewing(cell);};
  return <div className="reference-editor">
    <ReferenceViewer project={project} cell={viewing} onCell={open} onClose={()=>setViewing(undefined)} run={run} busy={busy} drafts={drafts}/>
    <div className="direction-board">
      <div className="inline spread input-label"><span>{t('inputs.directions')}<Need need="required"/></span><span className="mono soft-count">{Object.keys(project.masters).length}/8</span></div>
      <small className="field-hint">{t(Object.keys(project.masters).length?'inputs.directionsOpen':'inputs.directionsNeed')}</small>
      <div className="reference-compass" aria-label={t('inputs.directions')}>
        {compass.map(d=>{
          if(!d)return <button key="design" type="button" className="compass-design"
            aria-label={design?t('inputs.openDesign'):`${t('h3.identity')} · ${t('inputs.missing')}`}
            title={design?t('inputs.openDesign'):`${t('h3.identity')} · ${t('inputs.missing')}`}
            onClick={()=>open('design')}>{design?<img src={asset(project.id,design.path)} alt=""/>:<FileImageIcon/>}</button>;
          const master=project.images.find(image=>image.id===project.masters[d]);
          return <Button key={d} variant="outline" size="sm" aria-pressed={d===direction}
            aria-label={t(`direction.${d}`)} title={master?t(`direction.${d}`):`${t(`direction.${d}`)} · ${t('inputs.missing')}`} onClick={()=>open(d)}>
            {master&&<img src={asset(project.id,master.path)} alt=""/>}<span>{d}</span>
          </Button>;
        })}
      </div>
    </div>
    <details className="character-note">
      <summary>{t('inputs.characterTraits')}</summary>
      <Field label={t('inputs.sharedTraits')} need="optional"><Textarea rows={2} value={global.retention_analysis??''}
        placeholder={t('inputs.traitsHint')} maxLength={Math.max(0,promptLimit-Object.entries(global)
          .reduce((length,[key,text])=>length+(key==='retention_analysis'?0:text.length),0))}
        onChange={e=>{const next={...global};if(e.target.value)next.retention_analysis=e.target.value;
          else delete next.retention_analysis;onGlobal(next);}}/></Field>
    </details>
    <div className="inline wrap card-edit-actions">
      <Dialog>
        <DialogTrigger asChild><Button variant="ghost" size="sm"><SlidersHorizontalIcon/>{t('editor.parameters')}</Button></DialogTrigger>
        <EditorDialog title={t('board.referenceOptions')} description={t('editor.referenceHelp')}>
          <div className="editor-settings">
            <Field label={t('design.projectName')} need="required" error={name.trim()?undefined:t('field.empty')}><Input value={name} maxLength={120} onChange={e=>onName(e.target.value)}/></Field>
            <DialogClose asChild><Button size="sm" variant="outline" onClick={onPreset}><ShapesIcon/>{t('board.fromPreset')}</Button></DialogClose>
          </div>
        </EditorDialog>
      </Dialog>
    </div>
  </div>;
}
