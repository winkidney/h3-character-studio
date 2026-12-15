import {asset, type Project} from '../types';

/** A finished sprite frame, shown through palette post-processing when the project turns it on. */
// A shared project arrives enabled but without a palette: 'pending' still routes through post-processing, which
// resolves the palette on first use (the next state poll then brings the real digest and fresh URLs).
export const frameAsset = (project:Project, path:string) => project.postprocess?.enabled
  ? 'studio-asset://project/preview?' + new URLSearchParams({id:project.id, path, post:project.postprocess.digest ?? 'pending'})
  : asset(project.id, path);
