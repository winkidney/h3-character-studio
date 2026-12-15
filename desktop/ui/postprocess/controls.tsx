import {useEffect, useMemo, useRef} from 'react';
import {ArrowDownIcon, ArrowUpIcon, LockIcon, Trash2Icon, UnlockIcon} from 'lucide-react';
import {Button} from '@/components/ui/button';
import {Checkbox} from '@/components/ui/checkbox';
import {NativeSelect} from '@/components/ui/native-select';
import {translate, useI18n, type Issue, type Translator} from '../i18n';
import {deltaE, oklab, percent} from './colour';
import type {ColourRow, PaletteState, PostProfile, PostRule} from './types';

/** An error with the worker's reason, so the user can tell a missing sample from a broken file. */
export const describe = (t:Translator, issue:Issue) => translate(t, issue) + (issue.detail ? ' ' + issue.detail : '');


/** A colour picker that reports only the colour the user settles on (the native `change` event), not every
 * step of a drag: React's onChange on a colour input fires on each `input` event and would add a rule per step. */
export function ColourInput({value, onCommit, label}:{value?:string; onCommit:(rgb:string)=>void; label:string}) {
  const ref = useRef<HTMLInputElement>(null);
  const commit = useRef(onCommit);
  commit.current = onCommit;
  useEffect(() => {
    const input = ref.current;
    if (!input) return;
    const listener = () => commit.current(input.value);
    input.addEventListener('change', listener);
    return () => input.removeEventListener('change', listener);
  }, []);
  return <input ref={ref} type="color" defaultValue={value} aria-label={label}/>;
}

export function SwatchActions({rgb, profile, palette, locked, toggleLock, recolour, remove, mergeInto, unmerge, addRule, showMapping}:{
  rgb:string; profile:PostProfile; palette:PaletteState; locked:boolean; toggleLock:()=>void; recolour:(to:string)=>void;
  remove:()=>void; mergeInto:(to:string)=>void; unmerge:()=>void; addRule:()=>void; showMapping:()=>void;
}) {
  const {t} = useI18n();
  const entry = palette.colors.find(c => c.rgb === rgb);
  const targets = palette.colors.filter(c => c.rgb !== rgb && !c.merge);
  return <div className="post-swatch-actions" data-testid="post-swatch-actions">
    <i className="post-chip" style={{background:rgb}}/><span className="mono">{rgb}</span>
    {profile.palette.source === 'auto' && <Button size="sm" variant="ghost" onClick={toggleLock} title={t('post.lockHelp')}>
      {locked ? <UnlockIcon/> : <LockIcon/>}{t(locked ? 'post.unlock' : 'post.lock')}</Button>}
    <label className="post-add" title={t('post.editColourHelp')}>{t('post.editColour')}
      <ColourInput key={rgb} value={rgb} onCommit={recolour} label={t('post.editColour')}/></label>
    {entry?.merge ? <Button size="sm" variant="ghost" onClick={unmerge}>{t('post.unmerge', {target:entry.merge})}</Button>
      : <NativeSelect size="sm" aria-label={t('post.mergeInto')} value="" onChange={e => e.target.value && mergeInto(e.target.value)}>
        <option value="">{t('post.mergeInto')}</option>
        {targets.map(c => <option key={c.rgb} value={c.rgb}>{c.rgb}</option>)}
      </NativeSelect>}
    <Button size="sm" variant="ghost" onClick={showMapping}>{t('post.viewMapping')}</Button>
    <Button size="sm" variant="ghost" onClick={addRule}>{t('post.ruleFromColour')}</Button>
    <Button size="icon-sm" variant="ghost" onClick={remove} aria-label={t('post.removeColour')} title={t('post.removeColour')}><Trash2Icon/></Button>
    {profile.palette.source === 'auto' && <small className="field-hint">{t('post.editMakesFixed')}</small>}
  </div>;
}

export function RuleRow({rule, focused, first, last, palette, table, focus, change, move, remove}:{
  rule:PostRule; focused:boolean; first:boolean; last:boolean; palette:string[]; table:ColourRow[];
  focus:()=>void; change:(patch:Partial<PostRule>)=>void; move:(step:number)=>void; remove:()=>void;
}) {
  const {t} = useI18n();
  return <li className={`post-rule ${focused ? 'focused' : ''} ${rule.enabled ? '' : 'disabled'}`} onFocusCapture={focus} onClick={focus}
    data-testid="post-rule">
    <div className="inline">
      <Checkbox checked={rule.enabled} aria-label={t('post.ruleEnabled')} onCheckedChange={v => change({enabled:v === true})}/>
      <i className="post-chip" style={{background:rule.from}}/><span className="mono">{rule.from}</span>
      <NativeSelect size="sm" aria-label={t('post.ruleAction')} value={rule.action === 'keep' ? 'keep' : 'merge'}
        onChange={e => change(e.target.value === 'keep' ? {action:'keep', to:undefined} : {action:'merge', to:rule.to ?? palette[0]})}>
        <option value="keep">{t('post.keep')}</option><option value="merge">{t('post.mergeTo')}</option>
      </NativeSelect>
      {rule.action === 'merge' && <NativeSelect size="sm" aria-label={t('post.mergeTarget')} value={rule.to}
        onChange={e => change({to:e.target.value})}>
        {[...new Set([...(rule.to ? [rule.to] : []), ...palette])].map(c => <option key={c} value={c}>{c}</option>)}
      </NativeSelect>}
      {rule.action === 'merge' && rule.to && <i className="post-chip" style={{background:rule.to}}/>}
      <span className="post-rule-tools">
        <Button size="icon-sm" variant="ghost" disabled={first} aria-label={t('post.moveUp')} onClick={() => move(-1)}><ArrowUpIcon/></Button>
        <Button size="icon-sm" variant="ghost" disabled={last} aria-label={t('post.moveDown')} onClick={() => move(1)}><ArrowDownIcon/></Button>
        <Button size="icon-sm" variant="ghost" aria-label={t('post.removeRule')} onClick={remove}><Trash2Icon/></Button>
      </span>
    </div>
    <Slider label={t('post.similarity')} help={t('post.similarityHelp')} min={0} max={30} step={0.5} value={rule.range}
      onChange={v => change({range:v})} testId="post-range"/>
    <InRange table={table} from={rule.from} range={rule.range}/>
  </li>;
}

/** Source colours of the clip within `range` of `from`; follows a slider without waiting for the preview. */
export function InRange({table, from, range}:{table:ColourRow[]; from:string; range:number}) {
  const {t} = useI18n();
  const origin = useMemo(() => oklab(from), [from]);
  const inside = useMemo(() => table.filter(c => deltaE(c.lab, origin) <= range), [table, origin, range]);
  const share = inside.reduce((sum, c) => sum + c.share, 0);
  return <div className="post-inside" data-testid="post-inside">
    <small>{t('post.inside', {count:inside.length, share:percent(share)})}</small>
    <div>{inside.slice(0, 48).map(c => <i key={c.rgb} className="post-chip" style={{background:c.rgb}} title={`${c.rgb} · ${percent(c.share)}`}/>)}
      {inside.length > 48 && <small>+{inside.length - 48}</small>}</div>
  </div>;
}

export function Slider({label, help, min, max, step, value, onChange, extra, testId}:{label:string; help:string; min:number; max:number;
  step:number; value:number; onChange:(value:number)=>void; extra?:string; testId?:string}) {
  return <label className="post-slider" title={help}>
    <span>{label}<output className="mono">{Number(value.toFixed(3))}</output></span>
    <input type="range" min={min} max={max} step={step} value={value} data-testid={testId}
      onChange={e => onChange(Number(e.target.value))}/>
    <small className="field-hint">{extra ?? help}</small>
  </label>;
}
