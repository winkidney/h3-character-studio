const { randomUUID } = require('node:crypto');
const { readFileSync, renameSync, rmSync, writeFileSync } = require('node:fs');
const catalogs = {en: require('./locales/en.json'), 'zh-CN': require('./locales/zh-CN.json')};
const themes = new Set(['system', 'light', 'dark']);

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
  const get = () => ({theme, locale: locale ?? systemLocale(systemLanguage)});
  function set(change) {
    const keys = change && typeof change === 'object' ? Object.keys(change) : [];
    if (keys.length !== 1 || !['theme', 'locale'].includes(keys[0]) ||
        (keys[0] === 'theme' && !themes.has(change.theme)) ||
        (keys[0] === 'locale' && !Object.hasOwn(catalogs, change.locale))) throw new Error('Invalid Studio preference');
    const next = {theme, locale, ...change};
    const temporary = `${file}.${randomUUID()}.tmp`;
    try {
      writeFileSync(temporary, JSON.stringify(next) + '\n', {encoding: 'utf8', flag: 'wx'});
      renameSync(temporary, file);
    } finally {
      rmSync(temporary, {force: true});
    }
    ({theme, locale} = next);
    return get();
  }
  return {get, set, text: key => catalogs[get().locale][key] ?? catalogs.en[key]};
}

module.exports = {preferences, systemLocale};
