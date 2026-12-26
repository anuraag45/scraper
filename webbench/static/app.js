'use strict';
const el = id => document.getElementById(id);
const pct = n => (100*n).toFixed(1)+'%';
const put = (node, text) => { node.textContent = text; };
const node = (tag, text) => {
  const result = document.createElement(tag);
  put(result, text);
  return result;
};
let run, offset = 0, timer, generation = 0;
async function api(route, options) {
  const res = await fetch('/api/v1/'+route, options);
  if (!res.ok) throw Error('Request failed ('+res.status+'). Check the run and write token.');
  return res.json();
}
function guard(fn) {
  return async (...args) => {
    try { await fn(...args); }
    catch (e) { put(el('status'), e.message); }
  };
}
function table(id, headers, rows) {
  const tbl = node('table','');
  const head = tbl.createTHead().insertRow();
  headers.forEach(h => head.append(node('th',h)));
  const body = tbl.createTBody();
  for (const row of rows) {
    const tr = body.insertRow();
    if (row[0] === 'evidence') tr.className = 'chosen';
    row.forEach((value,index) => {
      const cell = tr.insertCell();
      if (headers[index] === 'Success') {
        const bar = node('progress','');
        bar.value = value;
        bar.setAttribute('aria-label','Success rate');
        cell.append(bar,pct(value));
      } else put(cell,value);
    });
  }
  el(id).className = 'scroll';
  el(id).replaceChildren(tbl);
}
function render(summary, experiment) {
  table('summary',['Task','Tool','Success','95% interval','N','P95 ms','Units / win'],
    summary.map(r=>[r.suite,r.tool,r.success,r.ci.map(pct).join(' – '),r.n,r.p95_ms.toFixed(3),r.units_per_success?.toFixed(2) ?? '—']));
  const p = experiment.policies;
  for (const name of ['stats','lead','decision','policies']) put(el(name),'');
  if (!p) return put(el('lead'),'All three tools are needed to compare policies. See By task.');
  const a = p.evidence, b = p.verify;
  put(el('lead'),'Holdout · compare evidence routing with verifying every request. Costs use modeled units.');
  const peak = Math.max(a.units,b.units,1);
  for(const [label,policy] of [['Evidence routing',a],['Always verify',b]]){
    const row=node('div','');
    row.className='policy-row';
    const track=node('div','');
    const fill=node('i','');
    fill.style.width=100*policy.units/peak+'%';
    track.append(fill);
    row.append(node('b',label),node('span',Math.round(policy.success*policy.n)+'/'+policy.n+' solved'),track,node('strong',policy.units.toLocaleString('en-US')+' units'));
    el('stats').append(row);
  }
  for (const [name,value] of [['Evidence success',pct(a.success)],['Always Verify',pct(b.success)],['Modeled unit reduction',pct(1-a.units/b.units)]]) {
    const card = node('article',name);
    card.append(node('strong',value));
    el('stats').append(card);
  }
  const order = ['evidence','verify','learned','rules','capped','basic','markup','random','first','reordered','optimized'];
  table('policies',['Policy','Success','95% interval','N','Total units','Units / win'],
    order.map(k=>[k,p[k].success,p[k].ci.map(pct).join(' – '),p[k].n,p[k].units,p[k].units_per_success?.toFixed(2) ?? '—']));
  put(el('decision'),'Calibration '+(experiment.accepted?'accepted':'rejected')+' the proposed cost penalty. Units are hypothetical, not vendor prices.');
}
async function cases() {
  const version = ++generation;
  const params = new URLSearchParams({run,limit:12,offset,suite:el('suite').value,tool:el('tool').value,failures:el('failed').checked});
  const data = await api('results?'+params);
  if (version !== generation) return;
  put(el('count'),data.total+' matches · page '+(offset/12+1));
  el('prev').disabled = offset === 0;
  el('next').disabled = offset+12 >= data.total;
  el('list').replaceChildren();
  put(el('detail'),'Select a result to inspect its source and score.');
  for (const row of data.items) {
    const btn = node('button',row.id+' / '+row.tool);
    btn.onclick = guard(async () => {
      const result = await api('evidence/'+row.id+'?run='+run+'&tool='+row.tool);
      if (version !== generation) return;
      for(const item of el('list').children) item.setAttribute('aria-pressed',String(item===btn));
      const detail=el('detail');
      const full=node('details','');
      full.append(node('summary','Source documents and full record'),node('pre',JSON.stringify({source:result.case,observation:result.result},null,2)));
      const compare=node('div','');
      compare.className='answers';
      for(const [label,answer] of [['Expected',result.case.expected],['Retrieved',result.result.output?.answer]]){
        const group=node('div','');
        const text=JSON.stringify(answer,null,2) ?? 'No answer';
        group.append(node('strong',label),node('pre',text.replaceAll('\u200b','[zero-width space]')));
        compare.append(group);
      }
      detail.replaceChildren(node('h3',result.case.query || row.id),node('p',row.tool+' · '+result.case.split+' · '+(result.result.metrics?.success ? 'Solved' : 'Missed')),compare,full);
    });
    el('list').append(btn);
  }
}
async function load() {
  clearTimeout(timer);
  const id = run = el('run').value;
  el('results').hidden = el('export').hidden = true;
  if (!id) return put(el('status'),'No runs yet. Queue a run or use python -m webbench run.');
  const info = await api('runs/'+id);
  if (run !== id) return;
  put(el('status'),(info.config.fault?'FAULT INJECTION':'CONTROL')+' · '+info.state+' · '+(info.counts.done||0)+' completed · '+(info.counts.dead||0)+' dead · seed '+info.config.seed);
  if (!info.ended) { timer = setTimeout(guard(load),1200); return; }
  el('export').hidden = false;
  el('export').href='/api/v1/runs/'+run+'/report';
  if (info.state !== 'completed') return;
  const [summary,experiment,alerts] = await Promise.all(['leaderboards?run='+id,'experiments?run='+id,'drift'].map(path=>api(path)));
  if (run !== id) return;
  render(summary,experiment);
  const rows = alerts.flatMap(a=>a.alerts.map(x=>[a.current.slice(0,8),x.suite,x.tool,pct(x.delta),x.n,x.severity]));
  if (rows.length) table('alerts',['Run','Task','Tool','Change','N','Severity'],rows);
  else put(el('alerts'),'No recorded alerts.');
  el('results').hidden=false;
  offset=0;
  await cases();
}
async function refresh() {
  const runs = await api('runs?limit=100');
  el('run').replaceChildren(...runs.map(r=>new Option(new Date(r.started*1000).toLocaleString()+' · '+r.id.slice(0,8),r.id)));
  await load();
}
document.querySelectorAll('[data-tab]').forEach(b=>b.onclick=()=>{
  document.querySelectorAll('[data-tab]').forEach(x=>{
    x.setAttribute('aria-pressed',String(x===b));
    el(x.dataset.tab).hidden = x!==b;
  });
});
el('run').onchange=guard(load);
el('new').onclick=()=>el('setup').showModal();
el('close').onclick=()=>el('setup').close();
el('setup').onclose=()=>el('form').reset();
async function write(cancel) {
  const headers = {'Authorization':'Bearer '+el('key').value,'Content-Type':'application/json'};
  const body = JSON.stringify({fault:el('fault').checked});
  el('setup').close();
  await api(cancel?'runs/'+run+'/cancel':'runs',{method:'POST',headers,body});
  await refresh();
}
el('form').onsubmit=guard(async e=>{e.preventDefault();await write(false);});
el('cancel').onclick=guard(()=>write(true));
for (const id of ['suite','tool','failed']) el(id).onchange=guard(()=>{offset=0;return cases();});
el('prev').onclick=guard(()=>{offset-=12;return cases();});
el('next').onclick=guard(()=>{offset+=12;return cases();});
guard(refresh)();
