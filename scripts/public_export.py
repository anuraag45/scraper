"""Generate an optional portable, read-only HTML report from the two public trials."""
import json
from pathlib import Path

static = Path("webbench/static")
source = (static/"live.html").read_text(encoding="utf-8")
styles = (static/"style.css").read_text(encoding="utf-8")
script = (static/"live.js").read_text(encoding="utf-8")
cache = {name: json.loads(Path("experiments", f"pep-{name}.json").read_text(encoding="utf-8"))
         for name in ("first", "second")}
embedded = json.dumps(cache, ensure_ascii=True).replace("<", "\\u003c")
script = script.replace("const cache = {};", "const cache = "+embedded+";")
script = script[:script.index("    if (!cache[trial])")] + script[script.index("    if (trial !=="):]
source = source.replace('<link rel="stylesheet" href="/style.css">', "<style>"+styles+"</style>")
source = source.replace('<script defer src="/live.js"></script>', "")
source = source.replace("</body>", "<script>"+script+"</script></body>")
source = source.replace('href="/">← Catalog benchmark', 'href="https://github.com/anuraag45/scraper/tree/webbench">WebBench on GitHub')
Path(".local").mkdir(exist_ok=True)
Path(".local/WebBench_Live_Study.html").write_text(source, encoding="utf-8")
