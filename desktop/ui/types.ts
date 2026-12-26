import type {Issue, Message, Preferences} from './i18n';
import type {PostSettings} from './postprocess';

export type Direction = 'N' | 'NE' | 'E' | 'SE' | 'S' | 'SW' | 'W' | 'NW';
export type Motion = 'walk' | 'run' | 'idle-breathe' | 'idle-look' | 'idle-tail' | 'dance' | 'custom';
export const directions: Direction[] = ['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW'];
export const fields = ['role', 'style', 'silhouette', 'outfit', 'colors', 'notes'] as const;
export type Template = {id: string; title: string} & Record<typeof fields[number], string>;
/** How a small picture goes into H3's first frame; unset until the user chooses, which keeps its own size. */
export type Fit = 'canvas' | 'original';
export type Image = {id: string; path: string; label: string; sha256: string; size?: [number, number]; fit?: Fit;
  provenance: {provider: string; direction?: Direction; design?: string; job?: string; source?:string}};
/** `painted`: repaired in the timing editor, with its colours already in place. */
export type Frame = {painted?: boolean; path: string; duration: string; pts: string; source_index?: number; source_pts?: string};
export type Version = {number: number; created: number};
export type Source = {id: string; label: string; size: [number, number]; direction: Direction; frames: Frame[];
  version: Version;
  mode: 'rgba' | 'toonout'; provenance: {provider: string; sample?: boolean; action?: Motion;
    action_id?: string; name?: string; loop?: boolean; sample_recipe?: string; shared_recipe?: object; master?: Pick<Image, 'sha256'>;
    background?: string; branch?: string; derived_from?: string; tool?: {name: string; version?: string};
    cleaned_edge_frames?: number[]}};
export type Variant = {size: number; pivot: [number, number]; atlas: string; preview: string; frames: Frame[]};
export type FinishingMode = 'nearest'|'box-only'|'green-repair'|'magenta-repair';
export type DarkEdgeParameter = 'dark_max_exclusive'|'neural_support'|'seed_alpha'|'seed_distance'
  |'minimum_alpha_bound'|'max_reconstruction_error';
type NumberControl = {default:number; min:number; max:number; integer?:boolean};
/** `fps` frames are kept per second of the clip; `speed` then stretches what is left. */
export type Cadence = {enabled: boolean; speed: number; fps: number};
/** The settings in force for one finished version, which of them are its own, and the frames to play when it is on:
 * frame number, duration, start (exact seconds), milliseconds and, for a frame repaired in the timing editor, the
 * picture that replaces it at one size. `custom` counts frames chosen by hand. */
export type RenderCadence = Cadence & {group: string; own: Partial<Cadence>; custom: number; reuse: string|null;
  frames: [number, string, string, number, {size:number; path:string}?][]|null;
  painted: {size:number; frames:number; old_colours:boolean}|null};
export type Render = {cadence: RenderCadence; id: string; label: string; direction: Direction; source: string; variants: Variant[]; visual_approval: string;
  version: Version; options: {loop?: boolean; foot_contact?: unknown; tail_sway?: unknown; motion_regions?: unknown}; frame_count: number; finishing?: {mode:FinishingMode; repaired_pixels?:number; stabilized?:boolean}};
/** The worker's estimate for a running or queued task, in seconds since the epoch. A running task has `began` and, once
 * its pace or this computer's usual time is known, `finish`; `partial` means part of the work is not timed yet, so the
 * time is a lower bound; `overdue` means it already runs longer than usual. A queued task has `start` and `finish` when
 * every task ahead of it can be timed. `timed` is false for kinds that are never estimated; `stopping` marks a task
 * being cancelled. */
export type Eta = {elapsed?: number|null; began?: number; fraction?: number|null; finish?: number|null; start?: number|null;
  overdue?: boolean; partial?: boolean; timed?: boolean; stopping?: boolean};
export type JobState = 'queued'|'running'|'reconcile'|'cancelling'|'unknown'|'done'|'failed'|'cancelled'|'interrupted';
export type Job = {id: string; label: string; state: JobState; kind: 'image' | 'h3' | 'pixels' | 'motion-preview' | 'motion-extract';
  detail: string; created:number; reference_motion?: string;
  action?: Motion; direction?: Direction; action_id?: string; name?: string; version?:Version; source?: string;
  progress?: Message; eta?: Eta; max_edge_fit_error?: number; edge_finish?:boolean; stabilize?:boolean; issue?: Message;
  /** A later attempt of this task exists, so its failure is resolved. */
  retried?: boolean;
  /** The project's references for this motion changed since the task froze its own. */
  outdated?: boolean};
export type PixelEdgeFailure = {frame:number; x:number; y:number; fit_error:number; limit:number};
export type MotionDraft = {action:Motion; direction:Direction; prompt:string; prompt_mode:'verbatim'|'studio'; seed:string; background:string;
  view_id:string; identity_id:string; auto_pixels:boolean; anchor_end:boolean; allow_upscale:boolean;
  width:number; height:number; frames:number; steps:number; fps:number; sampler:string; scheduler:string; denoise:number;
  tile_size:number; overlap:number; temporal_size:number; temporal_overlap:number};
export type MotionOptions = {defaults:MotionDraft; canvas:number[]; frames:number[]; samplers:string[]; schedulers:string[]};
export const promptFields = ['subject_definitions','summary','retention_analysis','detailed_description',
  'overall_soundscape','non_diegetic_music'] as const;
export type PromptField = typeof promptFields[number]|'direction_detail';
export type PromptLayer = Partial<Record<PromptField,string>>;
export type PromptScope = 'global'|'action'|'direction';
export type CompiledPrompt = {parts:Partial<Record<PromptField,{text:string;source:PromptScope|'default'}>>;
  prompt?:string;background?:string;seed?:string;with_identity?:boolean;issue?:Issue};
export type MotionCommon = Omit<MotionDraft, 'direction'|'view_id'|'prompt'|'prompt_mode'>;
export type DirectionOverride = Partial<Pick<MotionDraft, 'seed'|'view_id'>>&{prompt_layer?:PromptLayer;legacy_prompt?:string;legacy_full_body?:boolean};
/** Absent: the motion comes from the prompt alone. `clean` renders the skeleton at half speed to avoid smear frames. */
export type MotionSource = {kind:'skeleton'; ref:string; strength:number; clean:boolean} | {kind:'video'; ref:string};
export type ActionNode = {id:string; name:string; directions:Direction[]; common:MotionCommon; loop:boolean; use_identity:boolean;
  overrides:Partial<Record<Direction,DirectionOverride>>;
  view_id:string;prompt_layer:PromptLayer;legacy_prompt?:string;legacy_full_body?:boolean;motion_source?:MotionSource};
export type ClipView = 'front'|'back'|'left'|'right'|'other';
export type MotionScope = 'body'|'upper'|'arm-right'|'arm-left';
/** A clip imported into the project, the interval used and (once read) its poses. `clip` is null in a shared copy
 * whose author left the source video out. */
export type ReferenceMotion = {id:string; name:string; clip:{id:string;path:string;sha256:string}|null;
  probe:{width:number;height:number;fps:number;duration:number;codec:string}|null;
  preview:{preview:string;poster:string;poster_small:string}|null; start:number; end:number|null; speed:number;
  view:ClipView; scope:MotionScope; area:'track'|'full'; subject_box:[number,number,number,number]|null;
  motion:string|null; approved:boolean};
export type MotionRecord = {id:string; reference_motion:string; frames:number; canvas:[number,number];
  window:{start:number;end:number;speed:number}; previews:{overlay?:string;skeleton?:string};
  issues:{frame:number;outside:number;jumps:number}[]; issue_count:number;
  /** The body parts the clip can drive (feet or neck out of view rule some out); absent on older extractions. */
  scopes?:MotionScope[]};
export type ModelGroupName = 'reference-motion'|'reference-video';
export type ModelGroup = {ready:boolean; files:{id:string; path:string; status:'found'|'missing'|'mismatch'|'unreadable';
  size:number; subdir:string; optional:boolean; chosen:boolean}[]};
export type PixelSettings = {
  start?:string; stop?:string; crop?:string; pivot?:string; durations?:string; regions?:string;
  loop?:boolean; finish?:boolean; stabilize?:boolean; edge?:string; repair?:Partial<Record<DarkEdgeParameter,string>>; sizes?:ExportSize[];
};
export type PixelDraft = Record<string,PixelSettings>;
export type PixelRecipe = Omit<PixelSettings,'start'|'stop'|'crop'|'durations'>;
export const spriteSizes=[64,128,256] as const;
export const defaultSpriteSizes=[128,256] as const;
export type ExportSize = typeof spriteSizes[number];
// original adds the transparent frames before pixel processing, cut to the processing crop; absent in older saves.
export type ExportOptions = {formats:('frames'|'atlas'|'webp')[]; zip:boolean; metadata:boolean; original?:boolean};
// inputs pins a raw version per branch (absent: follow the newest); export_ids pins one finished version per take group
// (absent: the newest); export_skip lists take groups left out of export; export_sizes absent follows the
// sizes every chosen version has (canvas-model.ts exportSizes).
export type CanvasDraft = {recipes:Record<string,PixelRecipe>; inputs:Record<string,string>; export_ids:string[]; export_skip:string[];
  export_sizes?:ExportSize[]; export_options?:ExportOptions};
export type Workspace = {name:string; action_nodes:ActionNode[]; global_prompt:PromptLayer; pixel_draft:PixelDraft; canvas_draft:CanvasDraft};
export type MotionSubmission = {id:string; directions?:Direction[]; process:boolean};
export type Preset = {id:string; animated_preview?:boolean; authored_default?:boolean; name:Record<Preferences['locale'],string>};
export type SampleChoice = {id:string; preset:string; name:Record<Preferences['locale'],string>; summary:Record<Preferences['locale'],string>};
export type LibraryVersion = {id:string; revision:number; name:Record<Preferences['locale'],string>;
  summary?:Record<Preferences['locale'],string>|null; location:'builtin'|'online'; compatible:boolean; min_studio?:string;
  author?:string; license?:string; preview:boolean; authored:boolean; listed?:boolean; example:boolean;
  template_cached:boolean; example_cached:boolean; template_bytes?:number; example_bytes?:number};
type Localized = Record<Preferences['locale'],string>;
export type LibraryFacet = {id:string; name:Localized};
/** The site's two rows of filters and where each entry sits; null when the list has none yet. */
export type LibraryFacets = {theme:LibraryFacet[]; motion:LibraryFacet[]; placement:Record<string,{theme:string|null; motion:string[]}>};
/** A case kept on this computer: saved from one of the user's projects, or imported from a share. */
export type SavedCase = {id:string; origin:'project'|'import'; name:Localized; summary:Localized; author?:string; license?:string;
  source?:{id:string;revision:number}; project?:string; created:number; updated:number; min_studio:string; compatible:boolean;
  example:boolean; preview:boolean; template_bytes:number; example_bytes:number};
export type LibraryState = {items:{id:string;versions:LibraryVersion[]}[]; status:'idle'|'refreshing'|'ready'|'offline';
  progress?:SetupProgress|null; facets?:LibraryFacets|null; mine?:SavedCase[]};
export type ActionTemplate = Preset & {direction:Direction;settings:Partial<MotionCommon>;prompt_layer:PromptLayer;loop:boolean};
export type JobDetails = {prompt?:string; detail:string; direction_input?:Pick<Image,'path'|'sha256'>; spec:{
  seed:string; background?:string; settings:Partial<MotionDraft>;
  generation_reference?:Pick<Image,'path'|'sha256'>; identity_reference?:Pick<Image,'path'|'sha256'>;
  reference_layout?:{width:number;height:number;figure_height:number;ground:number};
}};
export type EditableRecipe = {draft:MotionDraft; name:string; loop:boolean; omitted_guides:number;
  prompt_layer:PromptLayer; direction_detail:string; legacy_prompt:string; legacy_full_body:boolean;
  /** `own_references`: the take used other pictures than the project does now, so the new motion pins them. */
  use_identity:boolean; own_references:boolean};
export type Project = {id: string; root: string; name: string; sample?: string|null; draft: Template; paused: boolean; selected: string | null;
  library_origin?:{id:string;revision:number;example:boolean}|null;
  identity: string|null; preset: string|null; action_nodes: ActionNode[]; global_prompt:PromptLayer; pixel_draft: PixelDraft; canvas_draft: Partial<CanvasDraft>;
  masters: Partial<Record<Direction,string>>; references: string[]; images: Image[]; sources: Source[]; renders: Render[];
  canvas_positions: Partial<Record<string,{x:number;y:number}>>; saved_templates: Template[]; jobs: Job[];
  job_counts:Partial<Record<JobState,number>>; postprocess?: PostSettings|null; cadence: Cadence;
  /** Width and height of the character in each direction picture the motions may send. */
  figure_sizes: Record<string, [number, number]>;
  /** What still shows the template's character: reference cells, and its description while nobody rewrote it. */
  template_left?: {cells:(Direction|'design')[]; traits:string}|null;
  /** Failures not yet retried or cleared from the task list. */
  failed_open: number;
  /** Every failure whose record and files still exist, cleared from the list or not. */
  failed_total: number;
  /** Clips, finished versions and images the user removed from view; their files stay. */
  removed: Removed[]; images_in_use: string[];
  reference_motions: ReferenceMotion[]; motions: MotionRecord[];
  /** Why the last canvas frame was shown without post-processing. */
  postprocess_issue?: string|null};
export type Removed = {kind:'source'|'render'|'image'; id:string; label:string; direction?:Direction|null; path:string|null;
  version:Version|null; renders:number};
export type H3Readiness = {phase:'checking'|'starting'|'ready'} |
  {phase:'blocked'|'failed'; issue:Issue};
// What `update.check` returns; `error` is a message key.
export type UpdateInfo = {current: string; latest: string | null; notes: string; newer: boolean; checked_at: number;
  error: 'update.offline' | 'update.unavailable' | 'update.invalid' | null};
export type State = {project: Project | null; recent: string[]; release: string; presets: Preset[]; samples: SampleChoice[]; action_templates: ActionTemplate[]; directions: Record<Direction,string>;
  library: LibraryState;
  actions: Record<Motion,string>; h3_options:MotionOptions; pixel_options: {max_edge_fit_error:NumberControl;
    edge_finish_defaults:Record<Source['mode'],boolean>; dark_edge_repair:Record<DarkEdgeParameter,NumberControl>};
  pack: {ready:boolean; platform:string; installable:boolean; local:boolean; path:string|null;
    source:'installed'|'manual'|'automatic'|'override'|null};
  models: {root:string; selected_root:string; ready:boolean; selectable:boolean; issue:Issue|null;
    missing_bytes:number; free_bytes:number|null;
    files: {id:string; status:'found'|'missing'|'unreadable'; path:string; size:number}[]};
  model_groups: Record<ModelGroupName, ModelGroup>;
  sources: {models:string|null; runtime:string|null; default_models:string[]; default_runtime:string[]};
  export_progress?: SetupProgress|null;
  matting?: MattingStatus; cadence_tool?: MattingStatus;
  h3: H3Readiness | null; setup_progress: SetupProgress | null; native_active:boolean;
  /** Why ComfyUI cannot open; a hosted engine can be ready without the local files ComfyUI needs. */
  native_issue:Issue|null; legacy_shutdown_failed?:boolean;
  engine?:EngineState};
export type Engine = 'comfyui'|'tela'|'api';
export type ApiProvider = {id:'minimax'|'minimax-global'|'modelscope'; has_key:boolean; anchor_end:boolean; publishes_pictures:boolean; durations:number[]};
export type EngineState = {engine:Engine; api_provider:ApiProvider['id']; api_publish:boolean;
  api:{tools_ready:boolean; tools_size:number; providers:ApiProvider[]}; vram_budget:string; ram_budget:string; spark:boolean; vram_budgets:string[]; ram_budgets:string[]; tela_samplers:string[];
  tela_schedulers:string[]; tela:{ready:boolean; engine_ready?:boolean; tools_ready?:boolean; version:string; archive:string; size:number; path:string; development:boolean;
    gpu?:string|null; beta?:boolean; issue?:Issue|null}};
export type SetupProgress = Message & {bytes_done?:number; bytes_total?:number; rate?:number; step?:number; steps?:number; cancellable?:boolean};
export type SetupNotice = {error:boolean; issue:Issue; warning?:Issue};
export type BundleReport = {path:string; name:string; release?:string; target_root:string; free_bytes:number|null;
  copy_bytes:number; copy_required_bytes:number; can_reference:boolean; reference_active:boolean; ready:boolean;
  runtime:{included:boolean; installed?:boolean; skipped?:boolean; size?:number; issue?:Issue|null};
  models:{id:string; size:number; included:boolean; present:boolean; issue?:Issue|null}[];
  tela?:{included:boolean; installed?:boolean; skipped?:boolean; size?:number; download?:number; issue?:Issue|null}};
/** `raise` hands a failure to the caller (as an Issue) instead of the page's error banner. */
export type Invoke = (method: string, params?: Record<string,unknown>, options?: {raise?: boolean}) => Promise<unknown>;
/** `foreign`: another program's file has the command's name, so it is left alone. */
export type CommandLineTool = {state: 'missing'|'installed'|'foreign'; file: string; folder: string; onPath: boolean};
type Reply<T> = {ok:true; result:T} | {ok:false; issue:Issue};

declare global {
  interface Window {
    studio: {
      call: <T=State>(method: string, params?: Record<string,unknown>) => Promise<Reply<T>>;
      choose: (kind: 'folder'|'png'|'frames'|'graph'|'runtime'|'bundle'|'matte'|'share'|'beatcel'|'video'|'weights') => Promise<string[]>;
      reveal: (path: string) => Promise<boolean>;
      openOfflineDownloads: () => Promise<boolean>;
      openSlassgear: (pathSuffix?: string) => Promise<boolean>;
      showLicenses: () => Promise<boolean>;
      matting: (project: string, source: string, label: string) =>
        Promise<{ok: true; result: {status: 'imported'|'cancelled'|'busy'; source?: string}} | {ok: false; issue: Issue}>;
      cadence: (request: {project: string; render: string; size: number; rate: number; label: string}) =>
        Promise<Reply<{status: 'imported'|'cancelled'|'busy'}>>;
      commandLine: (action: 'status'|'install'|'remove') => Promise<Reply<CommandLineTool>>;
      preferences: (change?: Partial<Preferences>) => Promise<Preferences>;
      onClosing: (callback: () => void) => () => void;
      confirmEdits: () => Promise<'save'|'discard'|'cancel'>;
      pendingEdits: (draft:(Workspace & {project:string})|null) => void;
      invalidRaw: (value:boolean) => void;
      onSavedOnClose: (callback: () => void) => () => void;
    };
  }
}

export const asset = (project: string, path: string) => 'studio-asset://project/preview?' + new URLSearchParams({id: project, path});
export const presetAsset = (id: string, role: 'design'|'preview'|Direction) => 'studio-asset://preset/preview?' + new URLSearchParams({id, role});
export const seconds = (frac: string) => {const [n,d='1'] = frac.split('/');return Number(n)/Number(d);};

export const isDirectionalMotion=(action?:Motion)=>action==='walk'||action==='run';
export type MattingStatus = {version: string|null; origin: 'online'|'bundled'|'bundle'|null; url: string;
  checking: boolean; checked_at?: number; latest?: string; error?: string|null};
