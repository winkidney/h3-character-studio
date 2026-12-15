import {useState, type DragEvent} from 'react';
import {Button} from '@/components/ui/button';
import {NativeSelect} from '@/components/ui/native-select';
import {useI18n} from '../i18n';
import {percent} from './colour';
import {InRange, Slider} from './controls';
import type {ColourRow, PaletteState, PostProfile, PostRule, PreviewResult} from './types';


/** The whole palette's mapping: each final colour with the clip's source colours that become it. Rows take a reach
 * (every source colour within ΔE of it), single source colours can be dragged or sent to another row, and a
 * palette colour can be merged into another. Everything is stored as ordinary colour rules. */
export function MappingTab({preview, palette, table, row, select, rowRule, setReach, remap, remapRule, setRemapRange, remapped, mergeInto, unmerge}:{
  preview?:PreviewResult; palette:PaletteState|null; profile:PostProfile; table:ColourRow[]; row?:string;
  select:(rgb?:string)=>void; rowRule:(rgb:string)=>PostRule|undefined; setReach:(rgb:string, range:number)=>void;
  remap:(source:string, to:string|null, range?:number)=>void; remapRule:(source:string)=>PostRule|undefined; setRemapRange:(source:string, range:number)=>void;
  remapped:Set<string>; mergeInto:(from:string, to:string)=>void; unmerge:(rgb:string)=>void;
}) {
  const {t} = useI18n();
  const [source, setSource] = useState<string>();
  if (!preview) return <div className="post-section"><p className="muted">{t('post.mappingPending')}</p></div>;
  const members = preview.members;
  const used = preview.output;
  // Final colours in palette order, then rule colours; palette colours this clip does not use stay listed so
  // they can still take a reach.
  const rows = [...used.filter(c => members[c]), ...used.filter(c => !members[c])];
  const merged = (target:string) => (palette?.colors ?? []).filter(c => c.merge === target).map(c => c.rgb);
  const isPalette = (rgb:string) => !!palette?.colors.some(c => c.rgb === rgb && !c.merge);
  const shadeOf = (s:string) => Object.values(members).flatMap(g => g.top).find(([c]) => c === s);
  const drop = (target:string) => (event:DragEvent) => {
    const from = event.dataTransfer.getData('text/x-post-source');
    if (!from) return;
    event.preventDefault();
    if (from !== target && !members[target]?.top.some(([c]) => c === from)) remap(from, target, shadeOf(from)?.[3]);
    setSource(undefined);
  };
  return <div className="post-section" data-testid="post-mapping">
    <small className="field-hint">{t('post.mappingHelp')}</small>
    <ul className="post-mapping">
      {rows.map(rgb => {
        const group = members[rgb];
        const reach = rowRule(rgb);
        const open = row === rgb;
        const inMerged = merged(rgb);
        const picked = source ? group?.top.find(([s]) => s === source) : undefined;
        const rule = picked ? remapRule(picked[0]) : undefined;
        return <li key={rgb} className={`post-map-row ${open ? 'open' : ''} ${group ? '' : 'unused'}`} data-testid="post-map-row"
          onDragOver={e => e.preventDefault()} onDrop={drop(rgb)}>
          <button type="button" className="post-map-head" aria-expanded={open} onClick={() => select(open ? undefined : rgb)}>
            <i className="post-chip big" style={{background:rgb}}/>
            <span className="mono">{rgb}</span>
            <small>{group ? t('post.rowColors', {count:group.colors, shades:group.shades, share:percent(group.share)}) : t('post.rowUnused')}</small>
            {reach?.enabled && <span className="post-badge">ΔE {reach.range}</span>}
          </button>
          {group && <div className="post-map-members">
            {group.top.slice(0, open || picked ? group.top.length : 24).map(([s, share, size]) => <button key={s} type="button" draggable
              className={`post-chip post-source ${remapped.has(s) ? 'remapped' : ''} ${source === s ? 'selected' : ''}`}
              style={{background:s}} title={t('post.shadeTitle', {rgb:s, share:percent(share), count:size})} aria-label={s}
              onDragStart={e => e.dataTransfer.setData('text/x-post-source', s)} onClick={() => setSource(source === s ? undefined : s)}/>)}
            {group.shades > Math.min(group.top.length, open || picked ? group.top.length : 24) &&
              <small>+{group.shades - Math.min(group.top.length, open || picked ? group.top.length : 24)}</small>}
          </div>}
          {picked && <div className="post-map-tools" data-testid="post-source-actions">
            <div className="inline">
              <i className="post-chip big" style={{background:picked[0]}}/>
              <span className="mono">{t('post.sourceNow', {rgb:picked[0], share:percent(picked[1]), count:picked[2], target:rgb})}</span>
            </div>
            <div className="inline">
              <NativeSelect size="sm" aria-label={t('post.remapTo')} value={rule?.to ?? ''} onChange={e => e.target.value && remap(picked[0], e.target.value, picked[3])}>
                <option value="">{t('post.remapTo')}</option>
                {used.filter(c => c !== rgb || rule).map(c => <option key={c} value={c}>{c}</option>)}
              </NativeSelect>
              {rule && <Button size="sm" variant="ghost" onClick={() => {remap(picked[0], null); setSource(undefined);}}>{t('post.remapAuto')}</Button>}
              <Button size="sm" variant="ghost" onClick={() => setSource(undefined)}>{t('post.close')}</Button>
            </div>
            {rule && <>
              <Slider label={t('post.sourceReach')} help={t('post.sourceReachHelp')} min={0} max={30} step={0.5} value={rule.range}
                onChange={v => setRemapRange(picked[0], v)} testId="post-source-reach"/>
              <InRange table={table} from={picked[0]} range={rule.range}/>
            </>}
          </div>}
          {open && <div className="post-map-tools">
            <Slider label={t('post.rowReach')} help={t('post.rowReachHelp')} min={0} max={30} step={0.5} value={reach?.range ?? 0}
              onChange={v => setReach(rgb, v)} testId="post-reach"/>
            <div className="inline">
              {isPalette(rgb) && <NativeSelect size="sm" aria-label={t('post.rowMergeInto')} value=""
                onChange={e => {if (e.target.value) {mergeInto(rgb, e.target.value); select(e.target.value);}}}>
                <option value="">{t('post.rowMergeInto')}</option>
                {used.filter(c => c !== rgb && isPalette(c)).map(c => <option key={c} value={c}>{c}</option>)}
              </NativeSelect>}
            </div>
            {inMerged.length > 0 && <div className="inline"><small>{t('post.rowMerged')}</small>
              {inMerged.map(c => <Button key={c} size="sm" variant="ghost" onClick={() => unmerge(c)} title={t('post.unmerge', {target:rgb})}>
                <i className="post-chip" style={{background:c}}/>{c} ×</Button>)}</div>}
            {reach && <InRange table={table} from={rgb} range={reach.range}/>}
          </div>}
        </li>;
      })}
    </ul>
    <small className="field-hint">{t('post.mappingOrder')}</small>
  </div>;
}
