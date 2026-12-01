import {FileImageIcon, ImagePlusIcon} from 'lucide-react';
import {Button} from '@/components/ui/button';
import {Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger} from '@/components/ui/dialog';
import {Input} from '@/components/ui/input';
import {NativeSelect} from '@/components/ui/native-select';
import {Field} from './field';
import {imageTitle, useI18n} from './i18n';
import {asset, type Direction, type Invoke, type Project} from './types';

const compass: (Direction|null)[] = ['NW','N','NE','W',null,'E','SW','S','SE'];

export const directionImage = (project:Project,direction:Direction) => {
  const master=project.images.find(image=>image.id===project.masters[direction]);
  return project.images.find(image=>image.id===master?.provenance.source) ?? master;
};

export function Inputs({project,direction,select}:{project:Project;direction:Direction;select:(d?:Direction)=>void}) {
  const {t}=useI18n();
  const design=project.images.find(image=>image.id===project.identity);
  const count=Object.keys(project.masters).length;
  return <aside className="library input-library" aria-label={t('inputs.title')}>
    <div className="eyebrow">01 <span> / </span> {t('inputs.title')}</div>
    <h2>{t('inputs.references')}</h2>
    <div className="input-section">
      <div className="input-label">{t('h3.identity')}</div>
      {design ? <Dialog>
        <DialogTrigger asChild>
          <button className="input-art" type="button" aria-label={t('inputs.openDesign')}>
            <img src={asset(project.id,design.path)} alt={design.label}/>
          </button>
        </DialogTrigger>
        <DialogContent className="design-dialog">
          <DialogHeader><DialogTitle>{design.label}</DialogTitle>
            <DialogDescription>{t('h3.identityHint')}</DialogDescription></DialogHeader>
          <img src={asset(project.id,design.path)} alt={design.label}/>
        </DialogContent>
      </Dialog> : <button className="input-art no-art" type="button" onClick={()=>select()}><FileImageIcon/>{t('inputs.importDesign')}</button>}
    </div>
    <div className="input-section">
      <div className="inline spread input-label"><span>{t('inputs.directions')}</span><span className="mono soft-count">{count}/8</span></div>
      <div className="reference-compass" aria-label={t('inputs.directions')}>
        {compass.map(d=>{
          if(!d)return <span key="mid" className="compass-centre" aria-hidden>＋</span>;
          const view=project.images.find(image=>image.id===project.masters[d]);
          return <Button key={d} variant="outline" size="sm" aria-pressed={d===direction}
            aria-label={t(`direction.${d}`)} title={t(`direction.${d}`)} onClick={()=>select(d)}>
            {view&&<img src={asset(project.id,view.path)} alt=""/>}<span>{d}</span>
          </Button>;
        })}
      </div>
      <Button variant="ghost" size="sm" onClick={()=>select(direction)}><ImagePlusIcon/>{t('inputs.edit')}</Button>
    </div>
  </aside>;
}

export function InputEditor({project,direction,name,onName,run}:{project:Project;direction:Direction;name:string;
  onName:(name:string)=>void;run:Invoke}) {
  const {t}=useI18n();
  const options=project.images.filter(i=>i.provenance.provider!=='approved-master');
  const view=directionImage(project,direction);
  const upload=async(role:'master'|'identity')=>{
    const [path]=await window.studio.choose('png');
    if(path)await run('image.import',{path,role,direction});
  };
  return <>
    <p>{t('inputs.help')}</p>
    <Field label={t('design.projectName')}><Input value={name} maxLength={120} onChange={e=>onName(e.target.value)}/></Field>
    <div className="inspector-section">
      <Field label={t('h3.identity')}><NativeSelect value={project.identity??''}
        onChange={e=>void run('image.identity',{id:e.target.value})}>
        <option value="">{t('inputs.noDesign')}</option>
        {options.map(i=><option key={i.id} value={i.id}>{imageTitle(t,i)}</option>)}
      </NativeSelect></Field>
      <Button variant="outline" size="sm" onClick={()=>void upload('identity')}><ImagePlusIcon/>{t('inputs.importDesign')}</Button>
      <small>{t('h3.identityHint')}</small>
    </div>
    <div className="inspector-section">
      <div className="input-label">{direction} · {t(`direction.${direction}`)}</div>
      {view&&<div className="reference-detail">
        <img src={asset(project.id,view.path)} alt={view.label}/>
        <small>{view.label}{view.size&&<><br/>{view.size.join(' × ')}</>}</small>
      </div>}
      <Button variant="outline" size="sm" onClick={()=>void upload('master')}><ImagePlusIcon/>{t('masters.import',{direction})}</Button>
      <Field label={t('inputs.useExisting')}><NativeSelect value="" onChange={e=>{if(e.target.value)void run('image.master',{id:e.target.value,direction});}}>
        <option value="">{t('inputs.chooseExisting')}</option>
        {options.map(i=><option key={i.id} value={i.id}>{imageTitle(t,i)}</option>)}
      </NativeSelect></Field>
    </div>
  </>;
}
