// Lossless migration from legacy "H3 Character Studio" userData to "Rift Frame".
// Copies preferences and lightweight workshop configs (including the 50 GB models.json
// pointer, engine choice, mirrors, and recent projects) and links heavy unpacked dirs
// (runtimes, engines, tools) without modifying or deleting the legacy directory.
const { copyFileSync, cpSync, existsSync, lstatSync, mkdirSync, symlinkSync } = require('node:fs');
const path = require('node:path');

const LEGACY_APP_NAME = 'H3 Character Studio';
const CONFIG_SENTINELS = [
  'studio-preferences.json',
  path.join('workshop', 'models.json'),
  path.join('workshop', 'engine.json'),
  path.join('workshop', 'recent.json'),
  path.join('workshop', 'download-sources.json'),
  path.join('workshop', 'local-runtime.json'),
];
const WORKSHOP_CONFIG_FILES = [
  'models.json',
  'engine.json',
  'download-sources.json',
  'recent.json',
  'local-runtime.json',
  'dev-runtime.json',
  'update-check.json',
];
const WORKSHOP_HEAVY_DIRS = ['runtimes', 'engines', 'tools'];

function isExistingDir(target) {
  try {
    return lstatSync(target).isDirectory();
  } catch {
    return false;
  }
}

function isExistingFile(target) {
  try {
    return lstatSync(target).isFile();
  } catch {
    return false;
  }
}

function hasAnyUserState(dir) {
  if (!existsSync(dir)) return false;
  if (CONFIG_SENTINELS.some(rel => existsSync(path.join(dir, rel)))) return true;
  return WORKSHOP_HEAVY_DIRS.some(name => existsSync(path.join(dir, 'workshop', name)));
}

function resolveLegacyUserDataDir({appDataDir, userDataDir, argv = process.argv, env = process.env}) {
  if (env.RIFTFRAME_LEGACY_USER_DATA) {
    return path.resolve(env.RIFTFRAME_LEGACY_USER_DATA);
  }
  const hasExplicitUserData = argv.some(arg => arg === '--user-data-dir' || arg.startsWith('--user-data-dir='));
  if (hasExplicitUserData) return null;
  if (!appDataDir) return null;
  const candidate = path.resolve(appDataDir, LEGACY_APP_NAME);
  if (userDataDir && path.resolve(userDataDir) === candidate) return null;
  return candidate;
}

function inheritLegacyUserData(targetDir, legacyDir, {platform = process.platform} = {}) {
  if (!targetDir || !legacyDir) return {migrated: false, reason: 'disabled', copied: [], linked: []};
  const dest = path.resolve(targetDir);
  const src = path.resolve(legacyDir);
  if (dest === src || !existsSync(src)) return {migrated: false, reason: 'no-legacy', copied: [], linked: []};
  if (hasAnyUserState(dest)) return {migrated: false, reason: 'already-configured', copied: [], linked: []};
  if (!hasAnyUserState(src)) return {migrated: false, reason: 'legacy-empty', copied: [], linked: []};

  const copied = [];
  const linked = [];
  mkdirSync(dest, {recursive: true});

  const srcPrefs = path.join(src, 'studio-preferences.json');
  const dstPrefs = path.join(dest, 'studio-preferences.json');
  if (isExistingFile(srcPrefs) && !existsSync(dstPrefs)) {
    copyFileSync(srcPrefs, dstPrefs);
    copied.push('studio-preferences.json');
  }

  const srcWorkshop = path.join(src, 'workshop');
  if (existsSync(srcWorkshop)) {
    const dstWorkshop = path.join(dest, 'workshop');
    mkdirSync(dstWorkshop, {recursive: true});

    for (const file of WORKSHOP_CONFIG_FILES) {
      const from = path.join(srcWorkshop, file);
      const to = path.join(dstWorkshop, file);
      if (isExistingFile(from) && !existsSync(to)) {
        copyFileSync(from, to);
        copied.push(path.join('workshop', file));
      }
    }

    const srcPost = path.join(srcWorkshop, 'postprocess');
    const dstPost = path.join(dstWorkshop, 'postprocess');
    if (isExistingDir(srcPost) && !existsSync(dstPost)) {
      cpSync(srcPost, dstPost, {recursive: true, errorOnExist: false});
      copied.push(path.join('workshop', 'postprocess'));
    }

    for (const dir of WORKSHOP_HEAVY_DIRS) {
      const from = path.join(srcWorkshop, dir);
      const to = path.join(dstWorkshop, dir);
      if (isExistingDir(from) && !existsSync(to)) {
        try {
          symlinkSync(from, to, platform === 'win32' ? 'junction' : 'dir');
          linked.push(path.join('workshop', dir));
        } catch {
          // Non-fatal: config and model paths are already inherited.
        }
      }
    }
  }

  return {migrated: copied.length > 0 || linked.length > 0, reason: 'migrated', copied, linked};
}

module.exports = {LEGACY_APP_NAME, inheritLegacyUserData, resolveLegacyUserDataDir};
