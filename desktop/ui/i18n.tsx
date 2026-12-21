import {createContext, useContext, type ReactNode} from 'react';
import en from '../locales/en.json';
import zh from '../locales/zh-CN.json';
import postEn from './postprocess/locales/en.json';
import postZh from './postprocess/locales/zh-CN.json';
import type {Image, Job, Source, Template} from './types';

// Tool modules keep their own text; the interface sees one table per language.
const english = {...en, ...postEn};
export type MessageKey = keyof typeof english;
export type Values = Record<string, string | number | string[]>;
export type Translator = (key: MessageKey, values?: Values) => string;
export type Message = {key: string; values?: Values};
export type Issue = Message & {detail?: string};
// A problem with one named field reads "Field: problem".
export type Problem = Message & {field?: string; label?: MessageKey};
export type Locale = 'en' | 'zh-CN';
export type Theme = 'system' | 'light' | 'dark' | 'slassgear';
export type PreviewBackground = 'checker' | 'gray' | 'black' | 'white';
export type Preferences = {locale: Locale; theme: Theme; previewBackground: PreviewBackground; updateCheck: boolean; skippedUpdate: string};

const catalogs: Record<Locale, typeof english> = {en: english, 'zh-CN': {...zh, ...postZh}};
// List values (canvas sides, colors) read as one phrase; side names are translated.
const listValue = (locale: Locale, name: string, items: string[]) => items
  .map(item => name === 'sides' ? catalogs[locale][`side.${item}` as MessageKey] ?? item : item).join(locale === 'zh-CN' ? '、' : ', ');
const makeTranslator = (locale: Locale): Translator => (key, values) => catalogs[locale][key]
  .replace(/\{(\w+)\}/g, (_, name: string) => {
    const value = values?.[name];
    return value === undefined ? `{${name}}` : Array.isArray(value) ? listValue(locale, name, value) : String(value);
  });
const translators = {en: makeTranslator('en'), 'zh-CN': makeTranslator('zh-CN')};
const I18n = createContext({locale: 'en' as Locale, t: translators.en});

export function Language({locale, children}: {locale: Locale; children: ReactNode}) {
  return <I18n.Provider value={{locale, t: translators[locale]}}>{children}</I18n.Provider>;
}

export const useI18n = () => useContext(I18n);
export const knownMessage = (key: string): key is MessageKey => Object.hasOwn(english, key);
export const translate = (t: Translator, message: Message) =>
  t(knownMessage(message.key) ? message.key : 'error.operation', message.values);
export const explain = (t: Translator, problem: Problem) => problem.label
  ? t('board.fieldIssue', {field: t(problem.label), problem: translate(t, problem)}) : translate(t, problem);

export function templateTitle(t: Translator, template: Template, builtIn: boolean) {
  const key = `template.${template.id}`;
  return builtIn && knownMessage(key) ? t(key) : template.title;
}

export function jobTitle(t: Translator, job: Job) {
  if (job.name && job.direction) return `${job.name} · ${job.direction}`;
  if (job.kind === 'h3' && job.action && job.direction) return `${t(`motion.${job.action}`)} · ${job.direction}`;
  if (job.kind === 'image') return job.direction ? t('masters.candidate', {direction: job.direction}) : t('design.conceptCandidate');
  return job.label;
}

export function imageTitle(t: Translator, image: Image) {
  const {provider, direction, job} = image.provenance;
  if (provider === 'approved-master' && direction) return t('masters.approved', {direction});
  if (provider === 'codex-cli-imagegen' && job) return direction ? t('masters.candidate', {direction}) : t('design.conceptCandidate');
  return image.label;
}

export function clipTitle(t: Translator, label: string, source?: Source) {
  if(source?.provenance.name) return `${source.provenance.name} · ${source.direction}`;
  if(source?.provenance.action && knownMessage(`motion.${source.provenance.action}`)) return `${t(`motion.${source.provenance.action}`)} · ${source.direction}`;
  return label;
}
