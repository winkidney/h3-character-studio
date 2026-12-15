// Palette post-processing in the main process, kept apart from main.cjs like the matting tool:
// the worker operations the renderer may call, the frames it serves over studio-asset:// and the profile files
// the user picks. The worker side is h3_character_studio.studio.postprocess.

const ops = [
  'post.state', 'post.preview', 'post.colors', 'post.pick', 'post.save', 'post.profiles', 'post.profile.save',
  'post.profile.delete', 'post.profile.import', 'post.profile.export',
];

// studio-asset://post/preview serves dialog previews.
const hosts = ['post'];

// The file behind a studio-asset:// request when post-processing owns it, else undefined. A project frame URL with a
// `post` parameter is a finished sprite frame shown through post-processing; the value only busts the cache.
async function asset(url, call) {
  const id = url.searchParams.get('id');
  if (url.host === 'post') return call('post.file', {batch: id, name: url.searchParams.get('name')});
  if (url.host === 'project' && url.searchParams.has('post')) return call('post.asset', {project: id, path: url.searchParams.get('path')});
  return undefined;
}

const picks = new Set(['post.profile.import', 'post.profile.export']);

// Profile files are chosen here, never named by the renderer. Returns the worker arguments, or null when cancelled.
async function prepare(method, args, {dialog, win, text}) {
  const filters = [{name: text('picker.postProfile'), extensions: ['json']}];
  if (method === 'post.profile.import') {
    const picked = await dialog.showOpenDialog(win, {properties: ['openFile'], filters});
    return picked.canceled || !picked.filePaths[0] ? null : {path: picked.filePaths[0]};
  }
  const name = String(args.profile?.name ?? 'profile').replace(/[^\p{L}\p{N}_-]+/gu, '-').slice(0, 60) || 'profile';
  const picked = await dialog.showSaveDialog(win, {defaultPath: `${name}.json`, filters});
  return picked.canceled || !picked.filePath ? null : {profile: args.profile, path: picked.filePath};
}

module.exports = {ops, hosts, asset, picks, prepare};
