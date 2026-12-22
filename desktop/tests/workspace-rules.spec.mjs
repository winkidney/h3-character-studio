import { test, expect } from '@playwright/test';
import { readFile } from 'node:fs/promises';
import * as canvas from '../ui/canvas-model.ts';
import * as action from '../ui/action-model.ts';

// The command line applies the same rules in src/rift_frame/studio/workspace_ops.py (tests/test_workspace_ops.py).
const {project,draft,cases}=JSON.parse(await readFile(new URL('../../tests/fixtures/workspace-cases.json',import.meta.url),'utf8'));
const branches=d=>canvas.branchSources(project,d.action_nodes);
const picks=(p,d)=>canvas.exportPicks(p,d.action_nodes,d.canvas_draft);
const run={
  canvasDraft:canvas.canvasDraft,
  exportPicks:(p,d)=>picks(p,d).map(row=>({...row,render:row.render.id})),
  branchSources:(_,d)=>Object.fromEntries([...branches(d)].map(([id,rows])=>[id,rows.map(row=>row.id)])),
  rawChoice:(_,d)=>Object.fromEntries([...branches(d)].map(([id,rows])=>{
    const {source,pinned}=canvas.rawChoice(id,rows,d.canvas_draft.inputs);
    return [id,[source?.id??null,pinned]];
  })),
  exportFreshness:(p,d)=>Object.fromEntries(picks(p,d).map(row=>[row.group,
    canvas.exportFreshness(p,d.action_nodes,d.canvas_draft,row)??null])),
  exportSizes:(p,d,ids)=>canvas.exportSizes(d.canvas_draft,p.renders.filter(row=>ids.includes(row.id))),
  pinRender:(p,d,group,id)=>canvas.pinRender(d.canvas_draft,p,d.action_nodes,group,id),
  newAction:action.newAction,
  addAction:(d,node,from)=>action.addAction(d,node,from??undefined),
  dropAction:action.dropAction,
  actionFromRecipe:action.actionFromRecipe,
  ownReferences:action.ownReferences,
  firstFrame:action.firstFrame,
  followProject:(node,images)=>action.followProject(node,images??undefined),
  withMotionSource:(node,source,limit)=>action.withMotionSource(node,source??undefined,limit??undefined),
};
const shared={project,draft};
for(const {name,fn,args,expect:expected} of cases)test(`${fn}: ${name}`,()=>{
  const result=run[fn](...args.map(value=>value?.$ref?shared[value.$ref]:value));
  expect(JSON.parse(JSON.stringify(result))).toEqual(expected);
});
