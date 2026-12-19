"""Build a read-only Vercel site from published results with Python 3.12."""
import gzip
import json
import re
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from webbench.data import dataset, digest

STATIC = Path("webbench/static")
SOURCE = Path("experiments")
REPO = "https://github.com/anuraag45/scraper"
LIVE_APP = "https://webbench-live-preview.onrender.com/"
ARCHIVE = Path(".local/webbench.zip")


def build(out):
    def emit(name, text):
        (out/name).write_text(text, encoding="utf-8")

    for name in ("style.css", "live.js", "live.html", "index.html", "app.js"):
        assert (STATIC/name).is_file()
    emit("style.css", (STATIC/"style.css").read_text(encoding="utf-8"))
    study = (STATIC/"live.html").read_text(encoding="utf-8")
    study = study.replace('href="/">← Catalog benchmark', 'href="/catalog.html">Explore synthetic benchmark')
    study = study.replace('<a href="/catalog.html">Explore synthetic benchmark</a>',
                          f'<div class="bar"><a class="action" href="{LIVE_APP}">Run Benchmark</a> '
                          '<a href="/catalog.html">Explore synthetic benchmark</a></div>')
    study = study.replace("All three identifiers", "All three facts")
    emit("index.html", study)
    live = (STATIC/"live.js").read_text(encoding="utf-8")
    emit("live.js", live.replace("'/api/v1/public-studies/'+trial", "'/pep-'+trial+'.json'"))
    for trial in ("first", "second"):
        file = f"pep-{trial}.json"
        emit(file, (SOURCE/file).read_text(encoding="utf-8"))

    catalog = (STATIC/"index.html").read_text(encoding="utf-8")
    catalog = re.sub(r"<dialog.*?</dialog>", "", catalog, flags=re.S)
    catalog = catalog.replace('<button id="new">New run</button>', "")
    catalog = catalog.replace('<a href="/benchmark.html" class="action">Run Benchmark</a>',
                              f'<a href="{LIVE_APP}" class="action">Run Benchmark</a>')
    catalog = catalog.replace('href="/live.html"', 'href="/"')
    catalog = catalog.replace('href="/docs">API reference', f'href="{REPO}/tree/webbench">Source and API')
    catalog = catalog.replace("Matched runs recorded with the compare command.",
                              "Verify lost table data in the fault run. This comparison covers both runs.")
    emit("catalog.html", catalog)
    js = (STATIC/"app.js").read_text(encoding="utf-8")
    adapter = Path("scripts/snapshots.js").read_text(encoding="utf-8")
    js = js[:js.index("async function api(")] + adapter + js[js.index("function guard"):]
    js = js[:js.index("el('new').onclick")] + js[js.index("for (const id of ['suite'"):]
    js = js.replace("'/api/v1/runs/'+run+'/report'", "'/'+run+'.json'")
    js = js.replace("new Date(r.started*1000).toLocaleString()+' · '+r.id.slice(0,8)",
                    "r.id==='control'?'Control':'Table loss'")
    js = js.replace("a.current.slice(0,8)", "'Table loss'")
    js = js.replace("All three tools are needed to compare policies. See By task.",
                    "The fault run measures table loss. Choose By task or Drift to inspect it.")
    emit("app.js", js)
    findings = json.loads((SOURCE/"findings.json").read_text())
    emit("alerts.json", json.dumps(findings["alerts"]))
    cases = dataset()
    for name in ("control", "fault"):
        file = f"{name}.json.gz"
        raw = (SOURCE/file).read_bytes()
        if sha256(raw).hexdigest() != findings["sha256"][file]:
            raise ValueError("archive hash mismatch")
        report = json.loads(gzip.decompress(raw))
        if any(digest(cases[r["id"]]) != r["case_hash"] for r in report["rows"]):
            raise ValueError("dataset changed")
        emit(name+".json", json.dumps(report, separators=(",", ":")))
    emit("cases.json", json.dumps(cases, separators=(",", ":")))
    for f in out.iterdir():
        if "/api/" in f.read_text(encoding="utf-8") or "WEBBENCH_TOKEN" in f.read_text():
            raise ValueError("unexpected backend reference in "+f.name)


if __name__ == "__main__":
    ARCHIVE.parent.mkdir(exist_ok=True)
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        build(folder)
        with ZipFile(ARCHIVE, "w", ZIP_DEFLATED) as z:
            for file in sorted(folder.iterdir()):
                z.write(file, file.name)
    print(ARCHIVE)
