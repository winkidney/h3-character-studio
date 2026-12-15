const { randomUUID } = require('node:crypto');
const { readFileSync, renameSync, rmSync, writeFileSync } = require('node:fs');
const catalogs = {en: require('./locales/en.json'), 'zh-CN': require('./locales/zh-CN.json')};
const themes = new Set(['system', 'light', 'dark']);
const backgrounds = new Set(['checker', 'gray', 'black', 'white']);

function systemLocale(locale) {
  return /^zh(?:[-_]|$)/i.test(locale) ? 'zh-CN' : 'en';
}

function preferences(file, systemLanguage) {
  let stored = {};
  try { stored = JSON.parse(readFileSync(file, 'utf8')) || {}; } catch (error) {
    if (error.code !== 'ENOENT' && !(error instanceof SyntaxError)) throw error;
  }
  let theme = themes.has(stored.theme) ? stored.theme : 'system';
  let locale = Object.hasOwn(catalogs, stored.locale) ? stored.locale : undefined;
  let previewBackground = backgrounds.has(stored.previewBackground) ? stored.previewBackground : 'checker';
  const get = () => ({theme, locale: locale ?? systemLocale(systemLanguage), previewBackground});
  const valid = {theme: v => themes.has(v), locale: v => Object.hasOwn(catalogs, v), previewBackground: v => backgrounds.has(v)};
  function set(change) {
    const keys = change && typeof change === 'object' ? Object.keys(change) : [];
    if (keys.length !== 1 || !Object.hasOwn(valid, keys[0]) || !valid[keys[0]](change[keys[0]])) {
      throw new Error('Invalid Studio preference');
    }
    const next = {theme, locale, previewBackground, ...change};
    const temporary = `${file}.${randomUUID()}.tmp`;
    try {
      writeFileSync(temporary, JSON.stringify(next) + '\n', {encoding: 'utf8', flag: 'wx'});
      renameSync(temporary, file);
    } finally {
      rmSync(temporary, {force: true});
    }
    ({theme, locale, previewBackground} = next);
    return get();
  }
  return {get, set, text: key => catalogs[get().locale][key] ?? catalogs.en[key]};
}

module.exports = {preferences, systemLocale};
