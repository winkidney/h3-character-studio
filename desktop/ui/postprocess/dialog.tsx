import {useEffect, useMemo, useRef, useState, type DragEvent, type MouseEvent} from 'react';
import {DownloadIcon, LockIcon, PauseIcon, PipetteIcon, PlayIcon, PlusIcon, RotateCcwIcon, SaveIcon, Trash2Icon, UploadIcon} from 'lucide-react';
import {Alert, AlertTitle} from '@/components/ui/alert';
import {Button} from '@/components/ui/button';
import {Checkbox} from '@/components/ui/checkbox';
import {DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle} from '@/components/ui/dialog';
import {Input} from '@/components/ui/input';
import {Label} from '@/components/ui/label';
import {NativeSelect} from '@/components/ui/native-select';
import {renderTitle} from '../history';
import {PreviewBackgroundSwitch} from '../preview-background';
import {useI18n, type Issue, type MessageKey} from '../i18n';
import {asset, seconds, type Invoke, type Project} from '../types';
import {deltaE, oklab, percent} from './colour';
import {ColourInput, describe, RuleRow, Slider, SwatchActions} from './controls';
import {MappingTab} from './mapping';
import {extractKeys, type ColourRow, type ColourTable, type ExtractKey, type PaletteState, type PostColor, type PostMapping,
  type PostProfile, type PostRule, type PostSettings, type PreviewResult, type ProfileRow} from './types';
import './postprocess.css';

type View = 'post'|'original'|'split'|'diff';
type Tab = 'palette'|'mapping'|'rules'|'advanced';

const counts = ['auto', 8, 12, 16, 20, 24, 32, 48, 64] as const;
const mappingControls:{key:Exclude<keyof PostMapping,'accent_protect'|'despeckle'|'merge_threshold'>; min:number; max:number; step:number}[] = [
  {key:'lightness_weight', min:0.5, max:3, step:0.1},
  {key:'accent_radius', min:2, max:30, step:0.5},
  {key:'accent_cover', min:0.1, max:0.9, step:0.01},
  {key:'protect_share', min:0, max:0.2, step:0.005},
  {key:'outline_lightness', min:0, max:0.7, step:0.01},
];
const extractControls:Record<ExtractKey,{min:number; max:number; step:number}> = {
  accent_share:{min:0.001, max:0.1, step:0.001}, accent_dist:{min:4, max:40, step:0.5}, hue_dist:{min:2, max:30, step:0.5},
  hue_deg:{min:5, max:90, step:1}, min_chroma:{min:0, max:0.3, step:0.005}, accent_slots:{min:0, max:0.5, step:0.05},
  fringe_px:{min:0, max:8, step:1}, fringe_ratio:{min:0.3, max:1, step:0.05},
};
const previewUrl = (batch:string, name:string) => 'studio-asset://post/preview?' + new URLSearchParams({id:batch, name});

async function call<T>(method:string, params:Record<string,unknown>):Promise<T> {
  const response = await window.studio.call<T>(method, params);
  if (!response.ok) throw response.issue;
  return response.result;
}

function useDebounced<T>(value:T, ms:number) {
  const [current, setCurrent] = useState(value);
  useEffect(() => {const timer = setTimeout(() => setCurrent(value), ms); return () => clearTimeout(timer);}, [value, ms]);
  return current;
}

/** The palette the dialog edits as a fixed list: what the user sees becomes the fixed palette. */
const fixedFrom = (profile:PostProfile, palette:PaletteState|null):PostProfile => profile.palette.source === 'fixed' || !palette ? profile
  : {...profile, palette:{...profile.palette, source:'fixed', colors:palette.colors.map(c => ({rgb:c.rgb, locked:true}))}};

/** `toFinishing` closes the dialog and shows a finishing card; `applied` runs after the settings are saved. */
export function PostprocessDialog({project, run, close, toFinishing, applied}:{project:Project; run:Invoke; close:()=>void;
  toFinishing:()=>void; applied:()=>void}) {
  const {t} = useI18n();
  const [value, setValue] = useState<PostSettings>();
  const [profiles, setProfiles] = useState<ProfileRow[]>([]);
  const [defaults, setDefaults] = useState<string[]>([]);
  const [issue, setIssue] = useState<Issue>();
  // What the saved settings resolve to without a preview (no finished version yet), and why that failed.
  const [resolved, setResolved] = useState<{palette:PaletteState|null; issue?:string}>({palette:null});
  const [saving, setSaving] = useState(false);
  const [tab, setTab] = useState<Tab>('palette');
  const renders = project.renders.filter(r => r.variants.length);
  const [renderId, setRenderId] = useState('');
  // Follow the newest version until the user picks one; renders can arrive while the dialog is open.
  const render = renders.find(r => r.id === renderId) ?? renders.at(-1);
  const [size, setSize] = useState(128);
  const variant = render?.variants.find(v => v.size === size) ?? render?.variants[0];
  const [frame, setFrame] = useState(0);
  const [play, setPlay] = useState(false);
  const [zoom, setZoom] = useState(4);
  const [view, setView] = useState<View>('split');
  const [picking, setPicking] = useState(false);
  const [focus, setFocus] = useState<string>();
  const [preview, setPreview] = useState<PreviewResult>();
  const [loading, setLoading] = useState(false);
  const [table, setTable] = useState<ColourRow[]>([]);
  const [selected, setSelected] = useState<string>();
  const [saveName, setSaveName] = useState<string>();
  const [mapRow, setMapRow] = useState<string>();  // final colour selected on the mapping tab
  const sequence = useRef(0);

  useEffect(() => {
    void (async () => {
      try {
        const [state, rows] = await Promise.all([
          call<{settings:PostSettings; default_samples:string[]; palette:PaletteState|null; issue?:string}>('post.state', {project:project.id}),
          call<ProfileRow[]>('post.profiles', {})]);
        setValue(state.settings);
        setResolved({palette:state.palette, issue:state.issue});
        setDefaults(state.default_samples);
        setProfiles(rows);
      } catch (error) {setIssue(error as Issue);}
    })();
  }, [project.id]);

  useEffect(() => {
    if (!render || !variant) return;
    let stale = false;  // switching clips quickly must not show the previous clip's colours
    void call<ColourTable>('post.colors', {project:project.id, render:render.id, size:variant.size})
      .then(columns => stale || setTable(columns.rgb.map((rgb, i) => ({rgb, share:columns.share[i],
        lab:[columns.lab[3 * i], columns.lab[3 * i + 1], columns.lab[3 * i + 2]]}))))
      .catch(error => stale || setIssue(error as Issue));
    return () => {stale = true;};
  }, [project.id, render?.id, variant?.size]);

  const rule = value?.profile.rules.find(r => r.id === focus && tab === 'rules');
  const lit = tab === 'mapping' ? mapRow : undefined;
  const request = useMemo(() => value && render && variant ? JSON.stringify({settings:{...value, enabled:false},
    render:render.id, size:variant.size, highlight:rule ? {from:rule.from, range:rule.range} : lit ? {output:lit} : null}) : '',
  [value, render?.id, variant?.size, rule, lit]);
  const debounced = useDebounced(request, 180);
  useEffect(() => {
    if (!debounced) return;
    const token = ++sequence.current;
    setLoading(true);
    void call<PreviewResult>('post.preview', {project:project.id, ...JSON.parse(debounced)}).then(result => {
      if (token !== sequence.current) return;  // a newer request is on its way
      setPreview(result);
      setIssue(undefined);
    }).catch(error => {if (token === sequence.current) setIssue(error as Issue);})
      .finally(() => {if (token === sequence.current) setLoading(false);});
  }, [debounced, project.id]);

  useEffect(() => {if (mapRow && preview && !preview.output.includes(mapRow)) setMapRow(undefined);}, [preview, mapRow]);
  const frames = variant?.frames ?? [];
  const index = Math.min(frame, Math.max(0, frames.length - 1));
  useEffect(() => {setFrame(0); setPlay(false);}, [renderId, size]);
  useEffect(() => {
    if (!play || !frames.length) return;
    const timer = setTimeout(() => setFrame((index + 1) % frames.length), Math.max(16, seconds(frames[index].duration) * 1000));
    return () => clearTimeout(timer);
  }, [play, index, frames]);

  const merging = useMergePreview(preview?.palette ?? value?.palette ?? null, value?.profile.mapping.merge_threshold ?? 0,
    value?.profile.palette.colors);
  if (!value) return <DialogContent className="post-dialog post-dialog-empty"><DialogHeader><DialogTitle>{t('post.title')}</DialogTitle>
    <DialogDescription>{issue ? describe(t, issue) : t('post.loading')}</DialogDescription></DialogHeader>
    {issue && <DialogFooter><Button variant="ghost" onClick={close}>{t('post.close')}</Button></DialogFooter>}</DialogContent>;

  const profile = value.profile;
  const palette = preview?.palette ?? value.palette ?? resolved.palette;
  const edit = (next:PostProfile) => setValue({...value, profile:next});
  const editPalette = (patch:Partial<PostProfile['palette']>, base = profile) => edit({...base, palette:{...base.palette, ...patch}});
  const editMapping = (patch:Partial<PostMapping>) => edit({...profile, mapping:{...profile.mapping, ...patch}});
  const editRules = (rules:PostRule[]) => edit({...profile, rules});
  const ruleId = () => 'r' + Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
  // Mapping tab. A row's reach is the rule centred on its own colour; a source shade's remap is a merge rule from
  // that shade into another colour, placed first so it wins over reaches and nearest-colour mapping.
  // A keep rule outputs its own colour for everything in range, so a keep centred on the row is a reach too.
  // The enabled rule that takes effect first; a disabled one only when there is no enabled one.
  const first = (match:(r:PostRule)=>boolean) => profile.rules.find(r => r.enabled && match(r)) ?? profile.rules.find(match);
  const rowRule = (rgb:string) => first(r => r.from === rgb && r.range > 0 && (r.action === 'keep' || r.to === rgb));
  const setReach = (rgb:string, range:number) => {
    const current = rowRule(rgb);
    if (range <= 0) editRules(profile.rules.filter(r => r !== current));
    else if (current) editRules(profile.rules.map(r => r === current ? {...r, range, enabled:true} : r));
    else editRules([...profile.rules, {id:ruleId(), from:rgb, range, action:'merge', to:rgb, enabled:true}]);
  };
  const isRemap = (r:PostRule) => r.action === 'merge' && r.to !== r.from;
  const remapRule = (source:string) => first(r => r.from === source && isRemap(r));
  const remap = (source:string, to:string|null, range = 3) => {
    const current = remapRule(source);
    if (!to) editRules(profile.rules.filter(r => r !== current));
    else if (current) editRules(profile.rules.map(r => r === current ? {...r, to, enabled:true} : r));
    else editRules([{id:ruleId(), from:source, range, action:'merge', to, enabled:true}, ...profile.rules]);
  };
  const setRemapRange = (source:string, range:number) => {
    const current = remapRule(source);
    if (current) editRules(profile.rules.map(r => r === current ? {...r, range, enabled:true} : r));
  };
  const remapped = new Set(profile.rules.filter(r => r.enabled && isRemap(r)).map(r => r.from));
  const row = profiles.find(p => p.id === value.profile_id);
  const changed = !!row && JSON.stringify(row.profile) !== JSON.stringify(profile);

  // ---------------------------------------------------------------- palette editing
  const lockedColours = profile.palette.colors;
  const isLocked = (rgb:string) => lockedColours.some(c => c.rgb === rgb && c.locked);
  const toggleLock = (rgb:string) => editPalette({colors:isLocked(rgb) ? lockedColours.filter(c => c.rgb !== rgb)
    : [...lockedColours.filter(c => c.rgb !== rgb), {rgb, locked:true}]});
  const asFixed = () => fixedFrom(profile, palette);
  const fixedEdit = (change:(colors:PostColor[])=>PostColor[]) => {
    const base = asFixed();
    const colors = change(base.palette.colors);
    const kept = new Set(colors.map(c => c.rgb));
    editPalette({colors:colors.map(c => c.merge && !kept.has(c.merge) ? {rgb:c.rgb, locked:c.locked} : c)}, base);
  };
  const recolour = (from:string, to:string) => fixedEdit(colors => colors.some(c => c.rgb === to) ? colors
    : colors.map(c => c.rgb === from ? {...c, rgb:to} : c.merge === from ? {...c, merge:to} : c));
  const remove = (rgb:string) => {fixedEdit(colors => colors.filter(c => c.rgb !== rgb)); setSelected(undefined);};
  const mergeInto = (from:string, to:string) => {
    if (from === to) return;
    const target = asFixed().palette.colors.find(c => c.rgb === to)?.merge ?? to;
    // Rules that output the merged colour follow it to the target on the backend, so unmerging restores them.
    fixedEdit(colors => colors.map(c => c.rgb === from ? {...c, merge:target} : c.merge === from ? {...c, merge:target} : c));
  };
  const unmerge = (rgb:string) => fixedEdit(colors => colors.map(c => c.rgb === rgb ? {rgb:c.rgb, locked:c.locked} : c));
  const addColour = (rgb:string) => profile.palette.source === 'fixed'
    ? fixedEdit(colors => colors.some(c => c.rgb === rgb) ? colors : [...colors, {rgb, locked:true}])
    : editPalette({colors:[...lockedColours.filter(c => c.rgb !== rgb), {rgb, locked:true}]});
  const toggleAccent = (rgb:string, on:boolean) => {
    if (on) editPalette({exclude:profile.palette.exclude.filter(c => c !== rgb),
      colors:profile.palette.exclude.includes(rgb) ? lockedColours : [...lockedColours.filter(c => c.rgb !== rgb), {rgb, locked:true}]});
    else editPalette({exclude:[...profile.palette.exclude.filter(c => c !== rgb), rgb], colors:lockedColours.filter(c => c.rgb !== rgb)});
  };
  const dragStart = (rgb:string) => (event:DragEvent) => event.dataTransfer.setData('text/x-post-colour', rgb);
  const dropOn = (rgb:string) => (event:DragEvent) => {
    const from = event.dataTransfer.getData('text/x-post-colour');
    if (from) {event.preventDefault(); mergeInto(from, rgb);}
  };

  // ---------------------------------------------------------------- rules
  const addRule = (from:string) => {
    const id = ruleId();
    editRules([...profile.rules, {id, from, range:4, action:'keep', enabled:true}]);
    setFocus(id);
    setTab('rules');
  };
  const pick = async (event:MouseEvent<HTMLImageElement>) => {
    if (!picking || !render || !variant) return;
    const box = event.currentTarget.getBoundingClientRect();
    const x = Math.floor((event.clientX - box.left) / box.width * variant.size);
    const y = Math.floor((event.clientY - box.top) / box.height * variant.size);
    try {
      const rgb = await call<string|null>('post.pick', {project:project.id, render:render.id, size:variant.size, frame:index, x, y});
      if (!rgb) return;
      setPicking(false);
      const lab = oklab(rgb);
      const hit = profile.rules.find(r => r.enabled && deltaE(oklab(r.from), lab) <= r.range);
      if (hit) {setFocus(hit.id); setTab('rules');} else addRule(rgb);
      setView('diff');
    } catch (error) {setIssue(error as Issue);}
  };

  // ---------------------------------------------------------------- profiles
  const loadProfile = (id:string) => {
    const next = profiles.find(p => p.id === id);
    if (next) setValue({...value, profile:next.profile, profile_id:next.id});
  };
  const saveProfile = async (name?:string) => {
    try {
      const own = row && !row.builtin && name === undefined;
      const result = await call<{id:string; profiles:ProfileRow[]}>('post.profile.save',
        {profile:{...profile, name:name ?? profile.name}, ...(own ? {id:row.id} : {})});
      setProfiles(result.profiles);
      const saved = result.profiles.find(p => p.id === result.id);
      setValue({...value, profile:saved?.profile ?? profile, profile_id:result.id});
      setSaveName(undefined);
    } catch (error) {setIssue(error as Issue);}
  };
  const importProfile = async () => {
    try {
      const result = await call<{id:string; profiles:ProfileRow[]}|null>('post.profile.import', {});
      if (!result) return;
      setProfiles(result.profiles);
      const loaded = result.profiles.find(p => p.id === result.id);
      if (loaded) setValue({...value, profile:loaded.profile, profile_id:loaded.id});
    } catch (error) {setIssue(error as Issue);}
  };
  const exportProfile = async () => {
    try {await call<string|null>('post.profile.export', {profile});} catch (error) {setIssue(error as Issue);}
  };
  const deleteProfile = async () => {
    if (!row || row.builtin || !window.confirm(t('post.deleteConfirm', {name:row.name}))) return;
    try {
      const result = await call<{profiles:ProfileRow[]}>('post.profile.delete', {id:row.id});
      setProfiles(result.profiles);
      const auto = result.profiles.find(p => p.builtin);
      if (auto) setValue({...value, profile:auto.profile, profile_id:auto.id});
    } catch (error) {setIssue(error as Issue);}
  };
  // Saved through the app so its state refreshes; a failure stays in this dialog instead of the page behind it.
  const apply = async () => {
    setSaving(true);
    try {
      await run('post.save', {settings:{enabled:value.enabled, profile, profile_id:value.profile_id, samples:value.samples}}, {raise:true});
      close();
      applied();
    } catch (error) {setIssue(error as Issue);} finally {setSaving(false);}
  };

  // ---------------------------------------------------------------- render
  const current = preview?.frames[index];
  const original = frames[index];
  const images = {original:original && asset(project.id, original.path),
    post:current && preview && previewUrl(preview.batch, current.post), diff:current && preview && previewUrl(preview.batch, current.diff)};
  const shown:('original'|'post'|'diff')[] = view === 'split' ? ['original', 'post'] : [view];
  const screen = variant ? variant.size * zoom : 0;
  const sampleList = value.samples.length ? value.samples : defaults;
  // Palettes come from original-resolution frames; a toonout source frame still has its background, so it is not offered.
  const source = render && project.sources.find(s => s.id === render.source);
  const sourceFrame = source?.mode === 'rgba' && original ? source.frames[original.source_index ?? index] : undefined;
  const stalePalette = value.enabled && !!value.digest && !!preview && preview.digest !== value.digest;
  const toggleSample = (path:string, on:boolean) => {
    const next = on ? [...sampleList.filter(p => p !== path), path] : sampleList.filter(p => p !== path);
    setValue({...value, samples:next.length && JSON.stringify(next) !== JSON.stringify(defaults) ? next : []});
  };
  const label = (key:string) => t(`post.param.${key}` as MessageKey);
  const help = (key:string) => t(`post.help.${key}` as MessageKey);

  return <DialogContent className="post-dialog" data-testid="postprocess-dialog">
    <DialogHeader>
      <DialogTitle>{t('post.title')}</DialogTitle>
      <DialogDescription>{t('post.description')}</DialogDescription>
    </DialogHeader>
    <div className="post-toolbar">
      <Label className="toggle post-enable"><Checkbox checked={value.enabled} data-testid="post-enabled"
        onCheckedChange={on => setValue({...value, enabled:on === true})}/><span>{t('post.enable')}<small>{t('post.enableHelp')}</small></span></Label>
      <div className="inline">
        <NativeSelect size="sm" aria-label={t('post.profile')} value={value.profile_id ?? ''} onChange={e => loadProfile(e.target.value)}>
          {!row && <option value="">{t('post.unsavedProfile')}</option>}
          {profiles.map(p => <option key={p.id} value={p.id}>{p.builtin ? t('post.autoProfile') : p.name}</option>)}
        </NativeSelect>
        {changed && <small className="post-changed">{t('post.profileChanged')}</small>}
        {row && !row.builtin && changed && <Button size="sm" variant="outline" onClick={() => void saveProfile()}><SaveIcon/>{t('post.saveProfile')}</Button>}
        {saveName === undefined ? <Button size="sm" variant="outline" onClick={() => setSaveName(row && !row.builtin ? `${row.name} 2` : '')}>
          <PlusIcon/>{t('post.saveAs')}</Button>
          : <form className="inline" onSubmit={e => {e.preventDefault(); if (saveName.trim()) void saveProfile(saveName.trim());}}>
            <Input autoFocus aria-label={t('post.profileName')} placeholder={t('post.profileName')} value={saveName} maxLength={80}
              onChange={e => setSaveName(e.target.value)} className="post-name"/>
            <Button size="sm" type="submit" disabled={!saveName.trim()}>{t('post.save')}</Button>
            <Button size="sm" variant="ghost" type="button" onClick={() => setSaveName(undefined)}>{t('post.cancel')}</Button>
          </form>}
        <Button size="sm" variant="ghost" onClick={() => void exportProfile()} title={t('post.exportHelp')}><DownloadIcon/>{t('post.export')}</Button>
        <Button size="sm" variant="ghost" onClick={() => void importProfile()}><UploadIcon/>{t('post.import')}</Button>
        {row && changed && <Button size="sm" variant="ghost" onClick={() => edit(row.profile)}><RotateCcwIcon/>{t('post.revert')}</Button>}
        {row && !row.builtin && <Button size="icon-sm" variant="ghost" aria-label={t('post.deleteProfile')} title={t('post.deleteProfile')}
          onClick={() => void deleteProfile()}><Trash2Icon/></Button>}
      </div>
    </div>
    {issue && <Alert variant="destructive" className="post-issue" data-testid="post-issue"><AlertTitle>{describe(t, issue)}</AlertTitle></Alert>}
    {!issue && !preview && resolved.issue && <Alert variant="destructive" className="post-issue">
      <AlertTitle>{t('post.paletteFailed', {detail:resolved.issue})}</AlertTitle></Alert>}
    {stalePalette && !issue && <Alert className="post-issue" data-testid="post-stale"><AlertTitle>{t('post.stale')}</AlertTitle></Alert>}
    <div className="post-body">
      <section className="post-preview" aria-label={t('post.preview')}>
        {!render || !variant ? <div className="post-empty" data-testid="post-no-renders"><p className="muted">{t('post.noRenders')}</p>
          <Button size="sm" variant="outline" onClick={toFinishing}>{t('post.toFinishing')}</Button></div> : <>
          <div className="inline">
            <NativeSelect size="sm" aria-label={t('post.clip')} value={render.id} onChange={e => setRenderId(e.target.value)}>
              {renders.map(r => <option key={r.id} value={r.id}>{renderTitle(t, project, r)}</option>)}
            </NativeSelect>
            <NativeSelect size="sm" aria-label={t('preview.size')} value={variant.size} onChange={e => setSize(Number(e.target.value))}>
              {render.variants.map(v => <option key={v.size} value={v.size}>{t('unit.px', {size:v.size})}</option>)}
            </NativeSelect>
            <NativeSelect size="sm" aria-label={t('preview.magnification')} value={zoom} onChange={e => setZoom(Number(e.target.value))}>
              {[1, 2, 4, 8].map(z => <option key={z} value={z}>{z}×</option>)}
            </NativeSelect>
            <div className="post-views" role="group" aria-label={t('post.view')}>
              {(['post', 'original', 'split', 'diff'] as const).map(v => <Button key={v} size="sm" variant={view === v ? 'secondary' : 'ghost'}
                aria-pressed={view === v} onClick={() => setView(v)}>{t(`post.view.${v}`)}</Button>)}
            </div>
            <Button size="sm" variant={picking ? 'secondary' : 'outline'} aria-pressed={picking} data-testid="post-eyedropper"
              onClick={() => setPicking(!picking)} title={t('post.eyedropperHelp')}><PipetteIcon/>{t('post.eyedropper')}</Button>
            <PreviewBackgroundSwitch/>
          </div>
          <div className={`post-screens ${picking ? 'picking' : ''} ${view === 'split' ? 'split' : ''}`}>
            {shown.map(kind => <figure key={kind}>
              <div className="checker pixel-screen" style={{width:screen, height:screen}}>
                {images[kind] && <img src={images[kind]} alt={t(`post.view.${kind}`)} data-testid={`post-${kind}`}
                  draggable={false} onClick={e => void pick(e)}/>}
              </div>
              <figcaption>{kind === 'diff' && rule ? t('post.rangeCaption', {count:preview?.highlighted?.[index] ?? 0})
                : kind === 'diff' && lit ? t('post.outputCaption', {count:preview?.highlighted?.[index] ?? 0})
                : t(`post.caption.${kind}`)}</figcaption>
            </figure>)}
          </div>
          <div className="transport">
            <Button size="icon-sm" variant="outline" aria-label={t(play ? 'preview.pause' : 'preview.play')} onClick={() => setPlay(!play)}>
              {play ? <PauseIcon/> : <PlayIcon/>}</Button>
            <input aria-label={t('preview.frame')} type="range" min={0} max={Math.max(0, frames.length - 1)} value={index}
              onChange={e => {setPlay(false); setFrame(Number(e.target.value));}}/>
            <output>{index + 1}/{frames.length}</output>
          </div>
          <p className="post-status" role="status" data-testid="post-status">
            {loading ? t('post.working') : preview ? t('post.summary', {colors:preview.output.length, changed:current?.changed ?? 0}) : ''}
            {preview && !preview.protected && <> · {t('post.noProtection')}</>}
          </p>
        </>}
      </section>
      <section className="post-panel">
        <div className="post-tabs" role="tablist">
          {(['palette', 'mapping', 'rules', 'advanced'] as const).map(name => <Button key={name} role="tab" size="sm" aria-selected={tab === name}
            variant={tab === name ? 'secondary' : 'ghost'} onClick={() => setTab(name)}>{t(`post.tab.${name}`)}
            {name === 'rules' && profile.rules.length > 0 && <span className="post-count">{profile.rules.length}</span>}</Button>)}
        </div>
        {tab === 'palette' && <div className="post-section">
          <div className="inline">
            <NativeSelect size="sm" aria-label={t('post.source')} value={profile.palette.source}
              onChange={e => e.target.value === 'fixed' ? edit(asFixed()) : editPalette({source:'auto', colors:lockedColours.filter(c => c.locked).map(c => ({rgb:c.rgb, locked:true}))})}>
              <option value="auto">{t('post.source.auto')}</option><option value="fixed">{t('post.source.fixed')}</option>
            </NativeSelect>
            {profile.palette.source === 'auto' && <NativeSelect size="sm" aria-label={t('post.count')} value={String(profile.palette.count)}
              onChange={e => editPalette({count:e.target.value === 'auto' ? 'auto' : Number(e.target.value)})}>
              {counts.map(c => <option key={c} value={String(c)}>{c === 'auto' ? t('post.countAuto') : t('post.countN', {count:c})}</option>)}
            </NativeSelect>}
            <label className="post-add" title={t('post.addColour')}><PlusIcon size={14}/>{t('post.addColour')}
              <ColourInput onCommit={addColour} label={t('post.addColour')}/></label>
          </div>
          <small className="field-hint">{t(profile.palette.source === 'auto' ? 'post.autoHelp' : 'post.fixedHelp')}</small>
          <div className="post-swatches" data-testid="post-swatches">
            {(palette?.colors ?? []).map(c => <button key={c.rgb} type="button" draggable className={`post-swatch ${selected === c.rgb ? 'selected' : ''} ${merging.has(c.rgb) ? 'merging' : ''} ${c.merge ? 'merged' : ''}`}
              style={{background:c.rgb}} title={`${c.rgb} · ${percent(c.share)}${c.merge ? ' → ' + c.merge : ''}`} aria-label={c.rgb}
              onClick={() => setSelected(selected === c.rgb ? undefined : c.rgb)} onDragStart={dragStart(c.rgb)}
              onDragOver={e => e.preventDefault()} onDrop={dropOn(c.rgb)}>
              {(c.locked && profile.palette.source === 'auto') && <LockIcon size={10}/>}
              {c.accent && <i className="post-accent-mark"/>}
            </button>)}
          </div>
          {selected && palette?.colors.some(c => c.rgb === selected) && <SwatchActions rgb={selected} profile={profile} palette={palette}
            locked={isLocked(selected)} toggleLock={() => toggleLock(selected)} recolour={to => {if (palette.colors.some(c => c.rgb === to)) return; recolour(selected, to); setSelected(to);}}
            remove={() => remove(selected)} mergeInto={to => mergeInto(selected, to)} unmerge={() => unmerge(selected)}
            addRule={() => addRule(selected)} showMapping={() => {setMapRow(palette?.colors.find(c => c.rgb === selected)?.merge ?? selected);
              setTab('mapping'); setView('diff');}}/>}
          <Slider label={t('post.param.merge_threshold')} help={t('post.help.merge_threshold')} min={0} max={30} step={0.5}
            value={profile.mapping.merge_threshold} onChange={v => editMapping({merge_threshold:v})}
            extra={merging.size ? t('post.mergeCount', {count:merging.size}) : undefined}/>
          <h4>{t('post.accents')}</h4>
          <small className="field-hint">{t('post.accentsHelp')}</small>
          <ul className="post-accents" data-testid="post-accents">
            {(palette?.accents ?? []).slice(0, 12).map(a => {
              const on = profile.palette.source === 'fixed' ? !!palette?.colors.some(c => c.rgb === a.rgb) : a.kept || isLocked(a.rgb);
              return <li key={a.rgb}>
                <Label className="toggle"><Checkbox checked={on} disabled={profile.palette.source === 'fixed' && on}
                  onCheckedChange={v => profile.palette.source === 'fixed' ? addColour(a.rgb) : toggleAccent(a.rgb, v === true)}/>
                  <i className="post-chip" style={{background:a.rgb}}/>
                  <span>{a.rgb}<small>{percent(a.share)} · {t(`post.kind.${a.kind}`)}</small></span></Label>
                {a.where && <span className="post-where checker" title={t('post.where')}
                  style={{backgroundImage:`url("${asset(project.id, a.where.path)}")`, backgroundSize:'auto',
                    backgroundPosition:`${24 - a.where.x}px ${24 - a.where.y}px`}}>
                  <i/></span>}
              </li>;
            })}
          </ul>
          <h4>{t('post.samples')}</h4>
          <small className="field-hint">{t('post.samplesHelp')}</small>
          <div className="post-samples">
            {[...new Set([...defaults, ...sampleList])].map(path => <Label key={path} className="post-sample">
              <Checkbox checked={sampleList.includes(path)} onCheckedChange={v => toggleSample(path, v === true)}/>
              <img className="checker" src={asset(project.id, path)} alt=""/></Label>)}
            {sourceFrame && <Button size="sm" variant="outline" onClick={() => toggleSample(sourceFrame.path, true)}
              disabled={sampleList.includes(sourceFrame.path)}><PlusIcon/>{t('post.addFrame')}</Button>}
          </div>
        </div>}
        {tab === 'mapping' && <MappingTab preview={preview} palette={palette} profile={profile} table={table} row={mapRow}
          select={rgb => {setMapRow(rgb); if (rgb) setView('diff');}} rowRule={rowRule} setReach={setReach} remap={remap}
          remapRule={remapRule} setRemapRange={setRemapRange} remapped={remapped}
          mergeInto={mergeInto} unmerge={unmerge}/>}
        {tab === 'rules' && <div className="post-section">
          <small className="field-hint">{t('post.rulesHelp')}</small>
          {!profile.rules.length && <p className="muted">{t('post.noRules')}</p>}
          <ol className="post-rules" data-testid="post-rules">
            {profile.rules.map((r, i) => <RuleRow key={r.id} rule={r} focused={focus === r.id} first={i === 0} last={i === profile.rules.length - 1}
              palette={preview?.output ?? palette?.colors.map(c => c.rgb) ?? []} table={table}
              focus={() => setFocus(r.id)} change={patch => editRules(profile.rules.map(x => x.id === r.id ? {...x, ...patch} : x))}
              move={step => {const next = [...profile.rules]; next.splice(i, 1); next.splice(i + step, 0, r); editRules(next);}}
              remove={() => editRules(profile.rules.filter(x => x.id !== r.id))}/>)}
          </ol>
          <div className="inline">
            <Button size="sm" variant="outline" onClick={() => setPicking(true)}><PipetteIcon/>{t('post.pickForRule')}</Button>
            <label className="post-add"><PlusIcon size={14}/>{t('post.addRule')}
              <ColourInput onCommit={addRule} label={t('post.addRule')}/></label>
          </div>
        </div>}
        {tab === 'advanced' && <div className="post-section">
          <Label className="toggle"><Checkbox checked={profile.mapping.accent_protect} onCheckedChange={v => editMapping({accent_protect:v === true})}/>
            <span>{label('accent_protect')}<small>{help('accent_protect')}</small></span></Label>
          {mappingControls.map(c => <Slider key={c.key} label={label(c.key)} help={help(c.key)} min={c.min} max={c.max} step={c.step} value={profile.mapping[c.key]}
            onChange={v => editMapping({[c.key]:v})}/>)}
          <Label className="toggle"><Checkbox checked={profile.mapping.despeckle} onCheckedChange={v => editMapping({despeckle:v === true})}/>
            <span>{label('despeckle')}<small>{help('despeckle')}</small></span></Label>
          <h4>{t('post.detection')}</h4>
          {extractKeys.map(key => <Slider key={key} label={label(key)} help={help(key)} {...extractControls[key]}
            value={profile.palette.extract[key]} onChange={v => editPalette({extract:{...profile.palette.extract, [key]:v}})}/>)}
          <Button size="sm" variant="outline" onClick={() => {
            const auto = profiles.find(p => p.builtin)?.profile;
            if (auto) edit({...profile, mapping:{...auto.mapping, merge_threshold:profile.mapping.merge_threshold},
              palette:{...profile.palette, extract:auto.palette.extract}});
          }}><RotateCcwIcon/>{t('post.resetAdvanced')}</Button>
        </div>}
      </section>
    </div>
    <DialogFooter>
      <Button variant="ghost" onClick={close}>{t('post.cancel')}</Button>
      <Button onClick={() => void apply()} disabled={saving} data-testid="post-apply">{t(saving ? 'post.applying' : 'post.apply')}</Button>
    </DialogFooter>
  </DialogContent>;
}

function useMergePreview(palette:PaletteState|null, threshold:number, locked:PostColor[] = []) {
  // Mirrors the worker's fold: the less used colour of each close pair goes; locked colours stay.
  return useMemo(() => {
    const out = new Set<string>();
    if (!palette || threshold <= 0) return out;
    const keep = new Set(locked.filter(c => c.locked).map(c => c.rgb));
    const rows = palette.colors.map(c => ({...c, lab:oklab(c.rgb)}));
    for (let i = 0; i < rows.length; i++) for (let j = i + 1; j < rows.length; j++) {
      if (deltaE(rows[i].lab, rows[j].lab) >= threshold) continue;
      const weaker = rows[i].share <= rows[j].share ? rows[i] : rows[j];
      if (!keep.has(weaker.rgb)) out.add(weaker.rgb);
    }
    return out;
  }, [palette, threshold, locked]);
}
