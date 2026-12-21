"""Compact, printable PDF summaries for an authorized live report."""
import io
from datetime import datetime, timezone
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def printable(value):
    # The PDF overview uses a standard PDF font; JSON preserves all Unicode text.
    ascii_text = str(value).encode("ascii", errors="backslashreplace").decode("ascii")
    clean = "".join(c if 32 <= ord(c) < 127 else f"\\x{ord(c):02x}" for c in ascii_text)
    return escape(clean)


def number(value, suffix=""):
    return "Unavailable" if value is None else f"{value:.2f}{suffix}"


def pdf_report(report):
    output = io.BytesIO()
    document = SimpleDocTemplate(output, title="WebBench retrieval report",
                                 leftMargin=.65*inch, rightMargin=.65*inch, topMargin=.65*inch, bottomMargin=.65*inch)
    styles = getSampleStyleSheet()
    styles["Title"].textColor = colors.HexColor("#112f39")
    styles["Heading2"].textColor = colors.HexColor("#006959")
    styles["BodyText"].spaceAfter = 6
    story = [Paragraph("WebBench retrieval report", styles["Title"]),
             Paragraph(f"Run {printable(report['id'])} | {printable(report['state'])}", styles["BodyText"]),
             Paragraph("Started " + datetime.fromtimestamp(report["started"], timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), styles["BodyText"]),
             Paragraph("Objective", styles["Heading2"]), Paragraph(printable(report["config"]["objective"]), styles["BodyText"]),
             Paragraph("Provider comparison", styles["Heading2"])]
    table_rows = [["Path", "Successful", "Median latency", "Literal coverage"]]
    for row in report["summary"]:
        coverage = None if row["literal_coverage"] is None else row["literal_coverage"] * 100
        table_rows.append([str(row["provider"]), f"{row['successful']}/{row['attempts']}", number(row["median_ms"], " ms"), number(coverage, "%")])
    table = Table(table_rows, colWidths=[1.35*inch, 1.2*inch, 1.65*inch, 1.5*inch], repeatRows=1, hAlign="LEFT")
    table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#112f39")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.HexColor("#edf3f0"), colors.white]),
        ("TOPPADDING", (0, 0), (-1, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 8)]))
    story += [table, Spacer(1, 9), Paragraph("Recommendation: " + printable(report["recommendation"] or "Insufficient evidence"), styles["BodyText"]),
              Paragraph(printable(report["limitations"]), styles["BodyText"]), Paragraph("Request evidence", styles["Heading2"])]
    for row in report["summary"]:
        story.append(Paragraph(printable(f"{row['provider']} statistics: " + str({key: row.get(key) for key in ('p95_ms','min_ms','max_ms','stdev_ms','success_rate','truncated_requests','quality','per_url')})), styles["BodyText"]))
    for job in report["jobs"]:
        result = job["result"] or {}
        story.append(Paragraph(f"<b>{printable(job['provider'])}</b> | {printable(job['state'])} | {number(result.get('ms'), ' ms')}", styles["BodyText"]))
        story.append(Paragraph(printable(job["source"]), styles["BodyText"]))
        if result.get("sha256"):
            story.append(Paragraph("SHA-256: " + printable(result["sha256"]), styles["BodyText"]))
        if result.get("error"):
            story.append(Paragraph("Error: " + printable(result["error"]), styles["BodyText"]))
        story.append(Paragraph(printable({key: result.get(key) for key in ('body_bytes','text_bytes','retained_bytes','truncated','coverage_status','keyword_coverage','duplicate_content_ratio','boilerplate_ratio')}), styles["BodyText"]))
        for key, check in result.get("literal_checks", {}).items():
            story.append(Paragraph(f"{printable(key)} = {printable(check['expected'])}: {'present' if check['present'] else 'missing'}", styles["BodyText"]))
        story.append(Spacer(1, 3))
    story.append(Paragraph("The JSON export contains full retained text and original Unicode values.", styles["BodyText"]))
    document.build(story)
    return output.getvalue()
