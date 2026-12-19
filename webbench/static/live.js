'use strict';
const byId = key => document.getElementById(key);
const labels = {html: 'Direct HTML', markdown: 'Markdown.new', defuddle: 'Defuddle', jina: 'Jina Reader'};
const cell = (tr, value, tag='td') => {
  const td = document.createElement(tag);
  td.textContent = value;
  tr.append(td);
};
let data;
function median(rows) {
  const ms = rows.filter(r => !r.error).map(r => r.ms).sort((a,b)=>a-b);
  const n = ms.length;
  return n ? Math.round((ms[Math.floor((n-1)/2)]+ms[Math.floor(n/2)])/2)+' ms' : '—';
}
function render() {
  const time = Number(byId('time').value);
  const size = Number(byId('size').value);
  byId('timeValue').textContent = time+' ms';
  byId('sizeValue').textContent = size+' KiB';
  if (!data) return;
  const names = ['html', data.protocol.endsWith('v1') ? 'jina' : 'defuddle', 'markdown'];
  const rows = data.rows.map(r => {
    const full = !r.error && r.ends.every(x=>x!==null);
    const needed = full ? Math.max(...r.ends) : null;
    const fast = full && r.ms <= time;
    const fits = full && needed <= size*1024;
    return {...r, fast, fits, needed, pass: fast && fits};
  });
  for (const key of ['columns','summary','cases']) byId(key).replaceChildren();
  const heading = byId('columns').insertRow();
  for (const name of ['Source', ...names.map(k=>labels[k])]) cell(heading,name,'th');
  const missing = [];
  for (const name of names) {
    const sample = rows.filter(r=>r.provider===name);
    const incomplete = sample.some(r=>r.error==='skipped');
    if (incomplete) missing.push(labels[name]);
    const tr = byId('summary').insertRow();
    cell(tr, labels[name]);
    for (const metric of ['pass','fast','fits']) {
      const successes = sample.filter(r=>r[metric]).length;
      cell(tr,incomplete ? '—' : successes+'/'+sample.length);
    }
    cell(tr,median(sample));
  }
  byId('status').textContent = missing.length ? missing.join(', ')+' excluded after an access refusal.' : 'All paths attempted the same documents.';
  for (const pep of Object.keys(data.anchors)) {
    const tr = byId('cases').insertRow();
    cell(tr,'PEP '+pep);
    for (const name of names) {
      const row = rows.find(r=>r.pep===Number(pep) && r.provider===name);
      if (row.error) cell(tr,row.status ? 'HTTP '+row.status : row.error);
      else cell(tr,(row.pass ? '✓ ' : '× ')+Math.round(row.ms)+' ms · '+(row.needed ? row.needed+' B' : 'missing fact'));
    }
  }
}
const cache = {};
async function loadStudy() {
  const trial = byId('study').value;
  data = null;
  try {
    if (!cache[trial]) {
      const res = await fetch('/api/v1/public-studies/'+trial);
      if (!res.ok) throw Error('request failed');
      cache[trial] = await res.json();
    }
    if (trial !== byId('study').value) return;
    data = cache[trial];
    render();
  } catch {
    for (const key of ['columns','summary','cases']) byId(key).replaceChildren();
    byId('status').textContent='Unable to load the study. Reload to try again.';
  }
}
byId('reset').onclick = () => {
  byId('time').value='5000';
  byId('size').value='16';
  render();
};
byId('study').onchange = loadStudy;
for (const key of ['time','size']) byId(key).oninput = render;
render();
loadStudy();
