const { randomUUID } = require('node:crypto');
const { readFileSync, renameSync, rmSync, writeFileSync } = require('node:fs');
const catalogs = {en: require('./locales/en.json'), 'zh-CN': require('./locales/zh-CN.json')};
const themes = new Set(['system', 'light', 'dark', 'slassgear']);
const backgrounds = new Set(['checker', 'gray', 'black', 'white']);
const release = /^\d{1,4}\.\d{1,4}\.\d{1,6}$/;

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
  let updateCheck = typeof stored.updateCheck === 'boolean' ? stored.updateCheck : true;
  // The release the user chose not to be told about again; '' when none.
  let skippedUpdate = typeof stored.skippedUpdate === 'string' && release.test(stored.skippedUpdate) ? stored.skippedUpdate : '';
  const get = () => ({theme, locale: locale ?? systemLocale(systemLanguage), previewBackground, updateCheck, skippedUpdate});
  const valid = {theme: v => themes.has(v), locale: v => Object.hasOwn(catalogs, v), previewBackground: v => backgrounds.has(v),
    updateCheck: v => typeof v === 'boolean', skippedUpdate: v => typeof v === 'string' && (v === '' || release.test(v))};
  function set(change) {
    const keys = change && typeof change === 'object' ? Object.keys(change) : [];
    if (keys.length !== 1 || !Object.hasOwn(valid, keys[0]) || !valid[keys[0]](change[keys[0]])) {
      throw new Error('Invalid Studio preference');
    }
    const next = {theme, locale, previewBackground, updateCheck, skippedUpdate, ...change};
    const temporary = `${file}.${randomUUID()}.tmp`;
    try {
      writeFileSync(temporary, JSON.stringify(next) + '\n', {encoding: 'utf8', flag: 'wx'});
      renameSync(temporary, file);
    } finally {
      rmSync(temporary, {force: true});
    }
    ({theme, locale, previewBackground, updateCheck, skippedUpdate} = next);
    return get();
  }
  return {get, set, text: key => catalogs[get().locale][key] ?? catalogs.en[key]};
}

// Messages shown before the preferences can be read.
const textFor = systemLanguage => key => catalogs[systemLocale(systemLanguage)][key] ?? catalogs.en[key];

module.exports = {preferences, systemLocale, textFor};
