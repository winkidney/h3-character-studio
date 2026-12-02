import {FileImageIcon, FileTextIcon, ImagePlusIcon, ShapesIcon, SlidersHorizontalIcon} from 'lucide-react';
import {Button} from '@/components/ui/button';
import {Dialog, DialogClose, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger} from '@/components/ui/dialog';
import {Input} from '@/components/ui/input';
import {NativeSelect} from '@/components/ui/native-select';
import {Field} from './field';
import {Textarea} from '@/components/ui/textarea';
import {promptLimit} from './prompt-model';
import {EditorDialog} from './editor-dialog';
import {imageTitle, useI18n} from './i18n';
import {PromptDialog} from './prompt-editor';
import {asset, type ActionNode, type Direction, type Invoke, type Project, type PromptLayer} from './types';

const compass: (Direction|null)[] = ['NW','N','NE','W',null,'E','SW','S','SE'];

export const directionImage = (project:Project,direction:Direction) => {
  const master=project.images.find(image=>image.id===project.masters[direction]);
  return project.images.find(image=>image.id===master?.provenance.source) ?? master;
};

export function ReferenceCard({project,direction,select,name,onName,run,onPreset,busy,global,actions,onGlobal}:{
  project:Project;direction:Direction;select:(direction:Direction)=>void;name:string;onName:(name:string)=>void;
  run:Invoke;onPreset:()=>void;busy:boolean;global:PromptLayer;actions:ActionNode[];onGlobal:(layer:PromptLayer)=>void;
}) {
  const {t}=useI18n();
  const design=project.images.find(image=>image.id===project.identity);
  const view=directionImage(project,direction);
  const options=project.images.filter(i=>i.provenance.provider!=='approved-master');
  const upload=async(role:'master'|'identity')=>{
    const [path]=await window.studio.choose('png');
    if(path)await run('image.import',{path,role,direction});
  };
  return <div className="reference-editor">
    <div className="direction-board">
      <div className="inline spread input-label"><span>{t('inputs.directions')}</span><span className="mono soft-count">{Object.keys(project.masters).length}/8</span></div>
      <div className="reference-compass" aria-label={t('inputs.directions')}>
        {compass.map(d=>{
          if(!d)return design?<Dialog key="design">
            <DialogTrigger asChild><button type="button" className="compass-design" aria-label={t('inputs.openDesign')} title={t('inputs.openDesign')}>
              <img src={asset(project.id,design.path)} alt=""/>
            </button></DialogTrigger>
            <DialogContent className="design-dialog">
              <DialogHeader><DialogTitle>{design.label}</DialogTitle><DialogDescription>{t('h3.identityHint')}</DialogDescription></DialogHeader>
              <img src={asset(project.id,design.path)} alt={design.label}/>
            </DialogContent>
          </Dialog>:<button key="design" type="button" disabled={busy} className="compass-design" aria-label={t('inputs.importDesign')}
            title={t('inputs.importDesign')} onClick={()=>void upload('identity')}><FileImageIcon/></button>;
          const master=project.images.find(image=>image.id===project.masters[d]);
          return <Button key={d} variant="outline" size="sm" aria-pressed={d===direction}
            aria-label={t(`direction.${d}`)} title={master?t(`direction.${d}`):`${t(`direction.${d}`)} · ${t('inputs.missing')}`} onClick={()=>select(d)}>
            {master&&<img src={asset(project.id,master.path)} alt=""/>}<span>{d}</span>
          </Button>;
        })}
      </div>
    </div>
    <div className="inline spread reference-summary">
      <small>{direction} · {view?.size?.join(' × ')??t('inputs.missing')}</small>
      <Button disabled={busy} variant="outline" size="sm" onClick={()=>void upload('master')}><ImagePlusIcon/>{t('masters.import',{direction})}</Button>
    </div>
    <details className="character-note">
      <summary>{t('inputs.characterTraits')}</summary>
      <Field label={t('inputs.sharedTraits')}><Textarea rows={2} value={global.retention_analysis??''}
        placeholder={t('inputs.traitsHint')} maxLength={Math.max(0,promptLimit-Object.entries(global)
          .reduce((length,[key,text])=>length+(key==='retention_analysis'?0:text.length),0))}
        onChange={e=>{const next={...global};if(e.target.value)next.retention_analysis=e.target.value;
          else delete next.retention_analysis;onGlobal(next);}}/></Field>
    </details>
    <div className="inline wrap card-edit-actions">
      <PromptDialog trigger={<Button variant="ghost" size="sm"><FileTextIcon/>{t('prompt.globalTitle')}</Button>}
        project={project} global={global} actions={actions} direction={direction} onGlobal={onGlobal}/>
      <Dialog>
        <DialogTrigger asChild><Button variant="ghost" size="sm"><SlidersHorizontalIcon/>{t('editor.parameters')}</Button></DialogTrigger>
        <EditorDialog title={t('board.referenceOptions')} description={t('editor.referenceHelp')}>
          <div className="editor-settings">
            <Field label={t('design.projectName')}><Input value={name} maxLength={120} onChange={e=>onName(e.target.value)}/></Field>
            <Field label={t('h3.identity')}><NativeSelect disabled={busy} value={project.identity??''}
              onChange={e=>void run('image.identity',{id:e.target.value})}>
              <option value="">{t('inputs.noDesign')}</option>
              {options.map(i=><option key={i.id} value={i.id}>{imageTitle(t,i)}</option>)}
            </NativeSelect></Field>
            <div className="inline wrap">
              <Button disabled={busy} variant="outline" size="sm" onClick={()=>void upload('identity')}><ImagePlusIcon/>{t('inputs.importDesign')}</Button>
              <small className="muted">{t('h3.identityHint')}</small>
            </div>
            <Field label={t('inputs.useExisting')+' · '+direction}>
              <NativeSelect disabled={busy} value="" onChange={e=>{if(e.target.value)void run('image.master',{id:e.target.value,direction});}}>
                <option value="">{t('inputs.chooseExisting')}</option>
                {options.map(i=><option key={i.id} value={i.id}>{imageTitle(t,i)}</option>)}
              </NativeSelect>
            </Field>
            <DialogClose asChild><Button size="sm" variant="outline" onClick={onPreset}><ShapesIcon/>{t('board.fromPreset')}</Button></DialogClose>
          </div>
        </EditorDialog>
      </Dialog>
    </div>
  </div>;
}
