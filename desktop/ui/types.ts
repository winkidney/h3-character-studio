import type {Issue, Message, Preferences} from './i18n';

export type Direction = 'N' | 'NE' | 'E' | 'SE' | 'S' | 'SW' | 'W' | 'NW';
export type Motion = 'walk' | 'idle-breathe' | 'idle-look' | 'idle-tail' | 'dance';
export type NodeId = 'design' | 'masters' | 'actions' | 'pixel' | 'export';
export const stages: NodeId[] = ['design', 'masters', 'actions', 'pixel', 'export'];
export const directions: Direction[] = ['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW'];
export const fields = ['role', 'style', 'silhouette', 'outfit', 'colors', 'notes'] as const;
export type Template = {id: string; title: string} & Record<typeof fields[number], string>;
export type Image = {id: string; path: string; label: string; sha256: string; provenance: {provider: string; direction?: Direction; design?: string; job?: string}};
export type Frame = {path: string; duration: string; pts: string; source_index?: number; source_pts?: string};
export type Source = {id: string; label: string; size: [number, number]; direction: Direction; frames: Frame[];
  mode: 'rgba' | 'toonout'; provenance: {provider: string; sample?: boolean; action?: Motion;
    sample_recipe?: string; master?: Pick<Image, 'sha256'>}};
export type Variant = {size: number; pivot: [number, number]; atlas: string; preview: string; frames: Frame[]};
export type Render = {id: string; label: string; direction: Direction; source: string; variants: Variant[]; visual_approval: string;
  options: {loop?: boolean}; frame_count: number};
export type JobState = 'queued'|'running'|'reconcile'|'cancelling'|'unknown'|'done'|'failed'|'cancelled'|'interrupted';
export type Job = {id: string; label: string; state: JobState; kind: 'image' | 'h3' | 'pixels'; detail: string;
  action?: Motion; direction?: Direction; source?: string; progress?: Message};
export type Branch = {id:string; action:Motion; direction:Direction; prompt:string; width:number; frames:number; steps:number; seed:string; background?:string};
export type Project = {id: string; root: string; name: string; draft: Template; paused: boolean; selected: string | null;
  masters: Partial<Record<Direction,string>>; references: string[]; images: Image[]; sources: Source[]; renders: Render[];
  positions: Partial<Record<string,{x:number;y:number}>>; saved_templates: Template[]; jobs: Job[]; branches:Branch[]};
export type State = {project: Project | null; recent: string[]; templates: Template[]; directions: Record<Direction,string>;
  actions: Record<Motion,string>; pack: {ready:boolean; platform:string}; models: {root:string; ready:boolean;
    files: {id:string; status:'missing'|'size-mismatch'|'unverified'|'verified'; path:string; size:number}[]};
  setup_progress: Message | null; codex_version: string; native_active:boolean; legacy_shutdown_failed?:boolean};
export type Invoke = (method: string, params?: Record<string,unknown>) => Promise<unknown>;
type Reply<T> = {ok:true; result:T} | {ok:false; issue:Issue};

declare global {
  interface Window {
    studio: {
      call: <T=State>(method: string, params?: Record<string,unknown>) => Promise<Reply<T>>;
      choose: (kind: 'folder'|'png'|'frames'|'graph'|'runtime') => Promise<string[]>;
      preferences: (change?: Partial<Preferences>) => Promise<Preferences>;
      onClosing: (callback: () => void) => () => void;
    };
  }
}

export const asset = (project: string, path: string) => 'studio-asset://project/preview?' + new URLSearchParams({id: project, path});
export const seconds = (frac: string) => {const [n,d='1'] = frac.split('/');return Number(n)/Number(d);};
