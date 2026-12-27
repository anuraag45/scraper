"""Printable, text-only reports with embedded evidence and no image decoder."""
import io
from datetime import datetime, timezone
from textwrap import wrap

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject as Name


def number(value, suffix=""):
    return "Unavailable" if value is None else f"{value:.2f}{suffix}"


def pdf_report(report):
    writer = PdfWriter()
    writer.add_metadata({"/Title": "WebBench retrieval report"})
    fonts = DictionaryObject()
    for key, face in (("/Body", "/Courier"), ("/Head", "/Helvetica-Bold")):
        fonts[Name(key)] = DictionaryObject({
            Name("/Type"): Name("/Font"), Name("/Subtype"): Name("/Type1"),
            Name("/BaseFont"): Name(face),
        })
    lines = []

    def add(text, heading=False):
        # Encode as PDF hex strings so report text cannot become drawing commands.
        safe = str(text).encode("ascii", "backslashreplace").decode("ascii")
        safe = "".join(c if 32 <= ord(c) < 127 else f"\\x{ord(c):02x}" for c in safe)
        for line in wrap(safe, width=54 if heading else 92):
            lines.append((line, heading))

    add("WebBench retrieval report", True)
    add(f"Run {report['id']} | {report['state']}")
    add(datetime.fromtimestamp(report["started"], timezone.utc).strftime("Started %Y-%m-%d %H:%M UTC"))
    add("Objective", True)
    add(report["config"]["objective"])
    add("Provider comparison", True)
    add(f"{'Path':<22}{'Successful':<16}{'Median latency':<22}Literal coverage")
    for row in report["summary"]:
        coverage = row["literal_coverage"]
        ratio = f"{row['successful']}/{row['attempts']}"
        add(f"{row['provider']:<22}{ratio:<16}{number(row['median_ms'], ' ms'):<22}"
            + number(None if coverage is None else coverage * 100, "%"))
    add("Recommendation", True)
    add(report["recommendation"] or "Insufficient evidence")
    add(report["limitations"])
    add("Request evidence", True)
    for row in report["summary"]:
        keys = ("p95_ms", "min_ms", "max_ms", "stdev_ms", "success_rate",
                "truncated_requests", "quality", "per_url")
        add(f"{row['provider']} statistics: " + str({k: row.get(k) for k in keys}))
    for job in report["jobs"]:
        result = job["result"] or {}
        add(f"{job['provider']} | {job['state']} | {number(result.get('ms'), ' ms')}", True)
        add(job["source"])
        if result.get("sha256"):
            add("SHA-256: " + str(result["sha256"]))
        if result.get("error"):
            add("Error: " + str(result["error"]))
        keys = ("body_bytes", "text_bytes", "retained_bytes", "truncated", "coverage_status",
                "keyword_coverage", "duplicate_content_ratio", "boilerplate_ratio")
        add({k: result.get(k) for k in keys})
        for key, check in result.get("literal_checks", {}).items():
            add(f"{key} = {check['expected']}: {'present' if check['present'] else 'missing'}")
    add("The JSON export contains full retained text and original Unicode values.")

    for start in range(0, len(lines), 50):
        page = writer.add_blank_page(width=612, height=792)
        page[Name("/Resources")] = DictionaryObject({Name("/Font"): fonts})
        commands = []
        for index, (line, heading) in enumerate(lines[start:start+50]):
            style = "/Head 11 Tf 0 .36 .36 rg" if heading else "/Body 9 Tf .07 .18 .22 rg"
            commands.append(f"BT {style} 48 {744-14*index} Td <{line.encode().hex()}> Tj ET")
        stream = DecodedStreamObject()
        stream.set_data("\n".join(commands).encode())
        page.replace_contents(stream)
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()
