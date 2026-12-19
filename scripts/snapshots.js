// Transport for the public build. All records are committed snapshots.
const snapshots = new Map();
async function readFile(name) {
  if (!snapshots.has(name)) {
    const res = await fetch('/'+name+'.json');
    if (!res.ok) throw Error('Could not load the published results. Reload to try again.');
    snapshots.set(name, await res.json());
  }
  return snapshots.get(name);
}
async function api(route) {
  const [path, query] = route.split('?');
  const params = new URLSearchParams(query);
  const [kind, key] = path.split('/');
  if (kind === 'runs' && !key) return [{id:'control'}, {id:'fault'}];
  if (kind === 'drift') return [{current:'fault', alerts:await readFile('alerts')}];
  const report = await readFile(kind==='runs' ? key : params.get('run'));
  if (kind==='runs') return report.run;
  if (kind==='leaderboards') return report.summary;
  if (kind==='experiments') return report.research;
  if (kind==='results') {
    const rows = report.rows.filter(r=>
      (!params.get('suite') || r.suite===params.get('suite')) &&
      (!params.get('tool') || r.tool===params.get('tool')) &&
      (params.get('failures')!=='true' || !r.metrics.success));
    const offset = Number(params.get('offset'));
    return {total:rows.length, items:rows.slice(offset,offset+Number(params.get('limit')))};
  }
  if (kind==='evidence') {
    const result = report.rows.find(r=>r.id===key && r.tool===params.get('tool'));
    return {case:(await readFile('cases'))[key], result};
  }
  throw Error('Unknown snapshot');
}
