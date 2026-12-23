import {createContext, useContext, useEffect, useState, type ReactNode} from 'react';
import {ExpandIcon, FilmIcon, PauseIcon, PlayIcon} from 'lucide-react';
import {Button} from '@/components/ui/button';
import {Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger} from '@/components/ui/dialog';
import {CadenceBadge, playedFrames} from './cadence';
import {MaximizeButton, useMaximized} from './dialog-size';
import {renderTitle, sourceTitle} from './history';
import {useI18n} from './i18n';
import {Preview} from './preview';
import {frameAsset, PostBadge} from './postprocess';
import {asset, seconds, type Project} from './types';

const Playback=createContext({active:'',play:(_id:string)=>{}});

export function PlaybackProvider({children}:{children:ReactNode}) {
  const [active,play]=useState('');
  return <Playback.Provider value={{active,play}}>{children}</Playback.Provider>;
}

export function PreviewContent({project,picked,title}:{project:Project;picked:string;title:string}) {
  const {t}=useI18n();
  const [maximized,toggle]=useMaximized();
  return <DialogContent className={maximized?'clip-dialog dialog-max':'clip-dialog'}>
    <MaximizeButton maximized={maximized} toggle={toggle}/>
    <DialogHeader><DialogTitle>{title}</DialogTitle><DialogDescription>{t('board.previewHelp')}</DialogDescription></DialogHeader>
    <Preview project={project} picked={picked}/>
  </DialogContent>;
}

export function InlinePreview({project,picked,player,children}:{project:Project;picked:string;player:string;children?:ReactNode}) {
  const {t}=useI18n();
  const {active,play}=useContext(Playback);
  const raw=project.sources.find(s=>picked==='source:'+s.id);
  const render=project.renders.find(r=>r.id===picked);
  const frames=raw?.frames??playedFrames(render,render?.variants.find(v=>v.size===128)??render?.variants[0]);
  const label=raw?sourceTitle(t,raw):render?renderTitle(t,project,render):'';
  const playing=active===player&&!!frames?.length;
  const [frame,setFrame]=useState(0);
  const index=frame< (frames?.length??0)?frame:0;
  const row=frames?.[index];
  const loop=render?.options.loop??raw?.provenance.loop??true;
  useEffect(()=>{setFrame(0);},[picked]);
  useEffect(()=>{
    if(!playing||!row||!frames)return;
    const next=setTimeout(()=>{
      if(index+1<frames.length)setFrame(index+1);
      else if(loop)setFrame(0);
      else play('');
    },Math.max(16,seconds(row.duration)*1000));
    return ()=>clearTimeout(next);
  },[playing, index, row?.duration, frames?.length, loop, play]);
  if(!row)return <div className="clip-empty"><FilmIcon size={16}/><small>{t('history.noFrames')}</small></div>;
  return <section className="clip-strip" aria-label={label}>
    <div className="clip-thumb checker"><img alt="" src={render&&!row.painted?frameAsset(project,row.path):asset(project.id,row.path)} loading="lazy"/></div>
    <div className="clip-info">
      <strong title={label}>{label}</strong>
      {render&&<div className="clip-badges"><PostBadge project={project}/><CadenceBadge render={render}/></div>}
      <div className="inline">
        <Button size="icon-sm" variant="ghost" aria-label={t(playing?'preview.pause':'preview.play')}
          onClick={()=>{if(!playing)setFrame(0);play(playing?'':player);}}>{playing?<PauseIcon/>:<PlayIcon/>}</Button>
        <Dialog onOpenChange={open=>{if(open)play('');}}>
          <DialogTrigger asChild><Button size="icon-sm" variant="ghost" aria-label={t('board.enlarge')} title={t('board.enlarge')}><ExpandIcon/></Button></DialogTrigger>
          <PreviewContent project={project} picked={picked} title={label}/>
        </Dialog>
      </div>
    </div>
    {children}
  </section>;
}
