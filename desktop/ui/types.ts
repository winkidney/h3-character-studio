import type {Issue, Message, Preferences} from './i18n';

export type Direction = 'N' | 'NE' | 'E' | 'SE' | 'S' | 'SW' | 'W' | 'NW';
export type Motion = 'walk' | 'idle-breathe' | 'idle-look' | 'idle-tail' | 'dance';
export type NodeId = 'design' | 'masters' | 'actions' | 'pixel' | 'export';
export const stages: NodeId[] = ['design', 'masters', 'actions', 'pixel', 'export'];
export const directions: Direction[] = ['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW'];
export const fields = ['role', 'style', 'silhouette', 'outfit', 'colors', 'notes'] as const;
export type Template = {id: string; title: string} & Record<typeof fields[number], string>;
export type Image = {id: string; path: string; label: string; sha256: string; size?: [number, number];
  provenance: {provider: string; direction?: Direction; design?: string; job?: string; source?:string}};
export type Frame = {path: string; duration: string; pts: string; source_index?: number; source_pts?: string};
export type Source = {id: string; label: string; size: [number, number]; direction: Direction; frames: Frame[];
  mode: 'rgba' | 'toonout'; provenance: {provider: string; sample?: boolean; action?: Motion;
    sample_recipe?: string; master?: Pick<Image, 'sha256'>}};
export type Variant = {size: number; pivot: [number, number]; atlas: string; preview: string; frames: Frame[]};
export type FinishingMode = 'nearest'|'box-only'|'green-repair'|'magenta-repair';
export type DarkEdgeParameter = 'dark_max_exclusive'|'neural_support'|'seed_alpha'|'seed_distance'
  |'minimum_alpha_bound'|'max_reconstruction_error';
type NumberControl = {default:number; min:number; max:number; integer?:boolean};
export type Render = {id: string; label: string; direction: Direction; source: string; variants: Variant[]; visual_approval: string;
  options: {loop?: boolean}; frame_count: number; finishing?: {mode:FinishingMode; repaired_pixels?:number}};
export type JobState = 'queued'|'running'|'reconcile'|'cancelling'|'unknown'|'done'|'failed'|'cancelled'|'interrupted';
export type Job = {id: string; label: string; state: JobState; kind: 'image' | 'h3' | 'pixels'; detail: string; created:number;
  action?: Motion; direction?: Direction; source?: string; progress?: Message; max_edge_fit_error?: number; edge_finish?:boolean};
export type PixelEdgeFailure = {frame:number; x:number; y:number; fit_error:number; limit:number};
export type MotionDraft = {action:Motion; direction:Direction; prompt:string; prompt_mode:'verbatim'|'studio'; seed:string; background:string;
  view_id:string; identity_id:string; auto_pixels:boolean; anchor_end:boolean; allow_upscale:boolean;
  width:number; height:number; frames:number; steps:number; fps:number; sampler:string; scheduler:string; denoise:number;
  tile_size:number; overlap:number; temporal_size:number; temporal_overlap:number};
export type MotionOptions = {defaults:MotionDraft; canvas:number[]; frames:number[]; samplers:string[]; schedulers:string[]};
export type Branch = Partial<MotionDraft> & {id:string; action:Motion; direction:Direction; width:number; frames:number};
export type Project = {id: string; root: string; name: string; draft: Template; paused: boolean; selected: string | null;
  masters: Partial<Record<Direction,string>>; references: string[]; images: Image[]; sources: Source[]; renders: Render[];
  positions: Partial<Record<string,{x:number;y:number}>>; saved_templates: Template[]; jobs: Job[]; branches:Branch[]};
export type State = {project: Project | null; recent: string[]; templates: Template[]; directions: Record<Direction,string>;
  actions: Record<Motion,string>; h3_options:MotionOptions; pixel_options: {max_edge_fit_error:NumberControl;
    edge_finish_defaults:Record<Source['mode'],boolean>; dark_edge_repair:Record<DarkEdgeParameter,NumberControl>};
  pack: {ready:boolean; platform:string}; models: {root:string; ready:boolean;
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
