'use strict';
const get = id => document.getElementById(id);
let current = null;
let timer = null;
let submission = null;
let requestConfig = null;
let publicMode = false;
let sessionPromise = null;
let selectedReview = null;
const modePromise = fetch('/api/v1/live/mode').then(response => response.json()).then(mode => {
    publicMode = mode.public;
    if (publicMode) {
        get('token-row').hidden = true;
        get('token').required = false;
        get('public-notice').hidden = false;
        get('authorization-row').hidden = false;
        get('authorized').required = true;
        get('budget').max = 65536;
        get('workspace-mode').textContent = 'Public preview · private runs';
        get('research-link').href = 'https://webbench-theta.vercel.app/catalog.html';
        get('study-link').href = 'https://webbench-theta.vercel.app/';
    }
    if (!mode.enabled) get('availability-result').textContent = 'Live execution is disabled on this deployment.';
});

async function ensureSession() {
    await modePromise;
    if (!publicMode) return;
    if (!sessionPromise) sessionPromise = fetch('/api/v1/live/session', {method: 'POST', body: '{}',
        headers: {'Content-Type': 'application/json'}}).then(response => {
        if (!response.ok) throw new Error('Could not create a private workspace. Please retry later.');
    }).catch(error => { sessionPromise = null; throw error; });
    await sessionPromise;
}

async function api(path, options = {}) {
    await ensureSession();
    const response = await fetch('/api/v1/live/' + path, {...options, headers: {
        ...(publicMode ? {} : {Authorization: 'Bearer ' + get('token').value}),
        ...options.headers
    }});
    if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        const validation = Array.isArray(body.detail) ? body.detail.map(item => item.msg).join(' · ') : '';
        throw new Error(typeof body.detail === 'string' ? body.detail : validation || `Request failed (${response.status})`);
    }
    return response;
}

function showError(error) {
    get('error').textContent = error.message;
}

function render(report) {
    if (!current || current.id !== report.id) {
        get('review-panel').hidden = true;
        get('share-link').textContent = '';
        selectedReview = null;
    }
    current = report;
    get('workspace').hidden = false;
    const counts = {};
    for (const job of report.jobs) counts[job.state] = (counts[job.state] || 0) + 1;
    const elapsed = Math.round(((report.ended || Date.now() / 1000) - report.started));
    get('progress').textContent = `${report.state} · ${elapsed} s · ` + Object.entries(counts).map(([key, n]) => `${n} ${key}`).join(' · ');
    get('cancel-run').disabled = !['queued', 'running'].includes(report.state);
    get('start').disabled = ['queued', 'running'].includes(report.state);
    get('report-json').disabled = ['queued', 'running'].includes(report.state);
    get('delete-run').disabled = ['queued', 'running'].includes(report.state);
    get('sharing').hidden = report.state !== 'completed';
    get('schedule-panel').hidden = !publicMode || report.state !== 'completed';
    const summary = get('summary');
    summary.replaceChildren();
    get('charts').replaceChildren(); get('quality').replaceChildren();
    const ms = value => value == null ? 'Unavailable' : `${Math.round(value)} ms`;
    const pct = value => value == null ? 'Unavailable' : `${Math.round(value*100)}%`;
    const maxLatency = Math.max(1, ...report.summary.map(row => row.p95_ms || row.median_ms || 0));
    for (const row of report.summary) {
        const tr = document.createElement('tr');
        for (const value of [row.provider, `${row.successful}/${row.attempts}`, ms(row.median_ms), ms(row.p95_ms), `${ms(row.min_ms)} / ${ms(row.max_ms)}`, ms(row.stdev_ms), row.median_retained_bytes ?? 'Unavailable', row.literal_coverage === null ? (row.coverage_status || 'Unavailable').replaceAll('_',' ') : pct(row.literal_coverage)]) {
            const td = document.createElement('td');
            td.textContent = value;
            tr.append(td);
        }
        summary.append(tr);
        const chart = document.createElement('p'); chart.textContent = `${row.provider} median ${ms(row.median_ms)} `;
        if (row.median_ms != null) { const bar = document.createElement('meter'); bar.max = maxLatency; bar.value = row.median_ms; chart.append(bar); }
        get('charts').append(chart);
        const details = document.createElement('details'); const title = document.createElement('summary');
        title.textContent = `${row.provider} quality and URL coverage · ${row.truncated_requests || 0} truncated · ${row.successful < 5 ? 'small sample' : 'measured sample'}`;
        const body = document.createElement('pre'); body.textContent = JSON.stringify({quality: row.quality, per_url: row.per_url}, null, 2);
        details.append(title, body); get('quality').append(details);
    }
    get('recommendation').textContent = (report.recommendation ? `Fastest eligible observed path: ${report.recommendation}. ` : 'No eligible recommendation yet. ') + report.limitations;
    const jobs = get('jobs');
    jobs.replaceChildren();
    for (const job of report.jobs) {
        const button = document.createElement('button');
        button.type = 'button';
        button.textContent = `${job.n + 1}. ${job.provider} · ${job.warmup ? 'warm-up · ' : ''}${job.state} · ${ms(job.result?.ms)} · ${job.result?.error || ''} ${job.result?.truncated ? 'truncated · ' : ''}${job.source}`;
        button.onclick = async () => {
            const {text, ...details} = job.result || {};
            get('evidence').textContent = JSON.stringify({...job, result: details}, null, 2) + (text ? '\n\nRetrieved text\n\n' + text : '');
            get('review-panel').hidden = job.state !== 'done';
            if (job.state === 'done') {
                selectedReview = {run: report.id, job: job.n, revision: 0};
                try { await loadReviews(); } catch (error) { showError(error); }
            }
        };
        jobs.append(button);
    }
    if (report.state === 'completed') {
        loadShares().catch(showError);
        if (publicMode) loadSchedule().catch(showError);
    }
}

async function refresh(id) {
    clearTimeout(timer);
    try {
        let report = await (await api('runs/' + id + '/status')).json();
        if (!['queued', 'running'].includes(report.state)) report = await (await api('runs/' + id)).json();
        render(report);
        if (['queued', 'running'].includes(report.state)) timer = setTimeout(() => refresh(id), 2500);
    } catch (error) { showError(error); }
}

get('builder').onsubmit = async event => {
    event.preventDefault();
    get('start').disabled = true;
    get('error').textContent = '';
    try {
        const config = JSON.stringify({urls: get('urls').value.split(/\r?\n/).map(s => s.trim()).filter(Boolean),
            objective: get('objective').value, expected: JSON.parse(get('expected').value || '{}'),
            providers: [...document.querySelectorAll('[name=provider]:checked')].map(box => box.value),
            deadline_ms: Number(get('deadline').value), text_budget: Number(get('budget').value),
            repetitions: Number(get('repetitions').value), warmups: Number(get('warmups').value), minimum_reliability: Number(get('reliability').value), minimum_coverage: Number(get('coverage').value),
            authorized: get('authorized').checked});
        if (!submission || config !== requestConfig) { submission = crypto.randomUUID(); requestConfig = config; }
        const report = await (await api('runs', {method: 'POST', body: config, headers: {'Content-Type': 'application/json', 'Idempotency-Key': submission}})).json();
        submission = null;
        clearTimeout(timer);
        render(report);
        await refresh(report.id);
    } catch (error) { showError(error); }
    finally { get('start').disabled = Boolean(current && ['queued', 'running'].includes(current.state)); }
};

get('cancel-run').onclick = async () => {
    try {
        await api('runs/' + current.id + '/cancel', {method: 'POST', body: '{}', headers: {'Content-Type': 'application/json'}});
        await refresh(current.id);
    } catch (error) { showError(error); }
};

get('example').onclick = () => {
    get('urls').value = 'https://peps.python.org/pep-0440/';
    get('objective').value = 'Retrieve version specification identifiers';
    get('expected').value = '{"date":"18-Mar-2013","suffix":".postN"}';
    get('urls').focus();
};

async function post(path, body = {}) {
    return (await api(path, {method: 'POST', body: JSON.stringify(body), headers: {'Content-Type': 'application/json'}})).json();
}
async function loadReviews() {
    const selection = selectedReview;
    const rows = await (await api(`runs/${selection.run}/reviews/${selection.job}`)).json();
    const calibration = await (await api(`runs/${selection.run}/calibration`)).json();
    if (selectedReview !== selection) return;
    selection.revision = rows.at(-1)?.revision || 0;
    get('review-history').textContent = rows.map(r => `Revision ${r.revision} · ${r.verdict}\n${r.rationale}`).join('\n\n') || 'No human review yet.';
    get('calibration').textContent = `Human versus literal baseline: ${calibration.decisions} decisions · ${calibration.agreement === null ? 'no agreement estimate' : Math.round(calibration.agreement*100)+'% agreement'}`;
}
get('review-form').onsubmit = async event => {
    event.preventDefault();
    const selection = selectedReview;
    try {
        await post(`runs/${selection.run}/reviews/${selection.job}`, {base_revision: selection.revision, verdict: get('verdict').value, rationale: get('rationale').value});
        get('rationale').value = '';
        if (selectedReview === selection) await loadReviews();
    } catch (error) { showError(error); }
};
async function loadShares() {
    const id = current.id;
    const rows = await (await api(`runs/${id}/shares`)).json();
    if (current?.id !== id) return;
    get('share-list').replaceChildren();
    for (const row of rows) {
        const button = document.createElement('button');
        button.type = 'button';
        button.textContent = `Revoke link expiring ${new Date(row.expires*1000).toLocaleString()}`;
        button.onclick = async () => {
            try { await post(`runs/${id}/shares/${row.id}/revoke`); get('share-link').textContent = ''; await loadShares(); }
            catch (error) { showError(error); }
        };
        get('share-list').append(button);
    }
}
get('create-share').onclick = async () => {
    if (!get('share-consent').checked) return showError(new Error('Confirm summary sharing first.'));
    try {
        const share = await post(`runs/${current.id}/shares`, {hours:24, consent:true});
        get('share-link').textContent = new URL(share.path, location.origin).href;
        await loadShares();
    } catch (error) { showError(error); }
};
async function loadSchedule() {
    const row = await (await api('schedule')).json();
    get('schedule-status').textContent = row ? `Next due ${new Date(row.next_due*1000).toLocaleString()} · ${row.last_status || 'pending'}` : 'No active schedule.';
}
get('create-schedule').onclick = async () => {
    if (!confirm('Repeat these authorized requests daily until your workspace expires?')) return;
    try { await post(`runs/${current.id}/schedule`); await loadSchedule(); } catch (error) { showError(error); }
};
get('cancel-schedule').onclick = async () => {
    try { await post('schedule/cancel'); await loadSchedule(); } catch (error) { showError(error); }
};

get('delete-run').onclick = async () => {
    if (!confirm('Delete this run and its stored evidence?')) return;
    try {
        await api('runs/' + current.id + '/delete', {method: 'POST', body: '{}', headers: {'Content-Type': 'application/json'}});
        current = null;
        get('workspace').hidden = true;
        get('history-button').click();
    } catch (error) { showError(error); }
};

get('reuse').onclick = () => {
    const config = current.config;
    get('urls').value = config.urls.join('\n');
    get('objective').value = config.objective;
    get('expected').value = JSON.stringify(config.expected, null, 2);
    get('deadline').value = config.deadline_ms;
    get('budget').value = config.text_budget;
    get('repetitions').value = config.repetitions;
    get('warmups').value = config.warmups || 0;
    get('reliability').value = config.minimum_reliability;
    get('coverage').value = config.minimum_coverage;
    for (const box of document.querySelectorAll('[name=provider]')) box.checked = config.providers.includes(box.value);
    get('authorized').checked = false;
    get('urls').focus();
};

get('compare-run').onclick = async () => {
    if (!get('baseline').value) { showError(new Error('Choose a previous completed run.')); return; }
    try {
        const params = new URLSearchParams({before:get('baseline').value, after:current.id});
        const comparison = await (await api('compare?' + params)).json();
        get('comparison').hidden = false;
        get('comparison').textContent = JSON.stringify(comparison, null, 2);
    } catch (error) { showError(error); }
};

get('availability').onclick = async () => {
    try {
        const result = await (await api('providers')).json();
        get('availability-result').textContent = Object.values(result).map(p => `${p.label}: ${p.available ? 'enabled' : 'disabled'}`).join(' · ');
    } catch (error) { showError(error); }
};

get('history-button').onclick = async () => {
    try {
        const runs = await (await api('runs')).json();
        get('history').hidden = false;
        get('history-list').replaceChildren();
        get('baseline').replaceChildren(new Option('Choose baseline', ''));
        for (const run of runs) {
            const button = document.createElement('button');
            button.type = 'button';
            button.textContent = `${new Date(run.started * 1000).toLocaleString()} · ${run.state}`;
            button.onclick = () => refresh(run.id);
            get('history-list').append(button);
            if (run.state === 'completed') get('baseline').append(new Option(new Date(run.started * 1000).toLocaleString(), run.id));
        }
        if (!runs.length) get('history-list').textContent = 'No private runs yet.';
    } catch (error) { showError(error); }
};

function download(blob, filename) {
    const anchor = document.createElement('a');
    const url = URL.createObjectURL(blob);
    anchor.href = url;
    anchor.download = filename;
    anchor.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
}

get('report-json').onclick = () => download(new Blob([JSON.stringify(current, null, 2)], {type: 'application/json'}), 'webbench-live.json');
get('report-csv').onclick = async () => {
    try { download(await (await api('runs/' + current.id + '/csv')).blob(), 'webbench-live.csv'); }
    catch (error) { showError(error); }
};
get('report-pdf').onclick = async () => {
    try { download(await (await api('runs/' + current.id + '/pdf')).blob(), 'webbench-live.pdf'); }
    catch (error) { showError(error); }
};
