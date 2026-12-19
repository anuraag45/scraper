'use strict';
(async () => {
    const status = document.getElementById('share-status');
    try {
        const token = location.hash.slice(1);
        const response = await fetch('/api/v1/live/shared', {headers:{Authorization:'Share '+token}});
        if (!response.ok) throw new Error('This share link is invalid, expired or revoked.');
        const report = await response.json();
        status.textContent = `Completed ${new Date(report.ended*1000).toLocaleString()} · Link expires ${new Date(report.expires*1000).toLocaleString()}`;
        for (const row of report.summary) {
            const tr = document.createElement('tr');
            for (const value of [row.provider, `${row.successful}/${row.attempts}`, row.median_ms === null ? '—' : `${Math.round(row.median_ms)} ms`, row.literal_coverage === null ? '—' : `${Math.round(row.literal_coverage*100)}%`]) {
                const td = document.createElement('td');
                td.textContent = value;
                tr.append(td);
            }
            document.getElementById('shared-summary').append(tr);
        }
        document.getElementById('share-limits').textContent = report.limitations;
    } catch (error) { status.textContent = error.message; }
})();
