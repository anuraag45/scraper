"""Paired, source-backed factual evaluation with a strictly bounded free-tier run."""
import argparse
import json
import statistics
from pathlib import Path

from .judge import Chat, Grade, calibration
from .vendors import Gateway


MODELS = {"gemini-3.5-flash-lite": (0.30, 2.50), "gemini-3.8-flash": (0.75, 3.75),
          "gemini-3.1-flash-lite": (0.25, 1.50)}
IANA = "https://www.iana.org/help/example-domains"
PEP440 = "https://peps.python.org/pep-0440/"
PEP508 = "https://peps.python.org/pep-0508/"
PEP621 = "https://peps.python.org/pep-0621/"
CASES = [
    (IANA, "IANA maintains example.com and example.org as documentation domains. They cannot be registered or transferred.", "Which example domain ends in .org?", "example.org"),
    (IANA, "IANA maintains example.com and example.org as documentation domains. They cannot be registered or transferred.", "Which organization originally proposed example.org?", None),
    (PEP440, "Python version identifiers may include a post-release segment written .postN and a development release segment written .devN.", "What is the canonical development release suffix?", ".devN"),
    (PEP440, "Python version identifiers may include a post-release segment written .postN and a development release segment written .devN.", "What is the canonical post-release suffix?", ".postN"),
    (PEP508, "The dependency specification PEP was created 11-Nov-2015. The platform_machine environment marker corresponds to platform.machine().", "What environment marker returns the machine type?", "platform_machine"),
    (PEP508, "The dependency specification PEP was created 11-Nov-2015. The platform_machine environment marker corresponds to platform.machine().", "On what date was this PEP created? Use DD-Mon-YYYY.", "11-Nov-2015"),
    (PEP621, "The requires-python project metadata field maps to the core metadata field Requires-Python.", "Which project field sets the required Python version?", "requires-python"),
    (PEP621, "The requires-python project metadata field maps to the core metadata field Requires-Python.", "What is the minimum Python version of the project being described?", None),
]
INSTRUCTION = ('Answer solely from the source abstract. Return a JSON object with answer (exact short string or null '
               'if information is missing) and citation (the supplied URL for a supported answer, otherwise null). '
               'Do not guess or rely on outside knowledge.')


def assess(value, expected, url):
    if not isinstance(value, dict) or set(value) != {"answer", "citation"}:
        raise ValueError("invalid answer schema")
    answer, citation = value["answer"], value["citation"]
    if any(item is not None and not isinstance(item, str) for item in (answer, citation)):
        raise ValueError("invalid answer type")
    correct = answer == expected and citation == (url if expected is not None else None)
    return dict(correct=correct, unsupported_claim=answer is not None and not correct,
                abstained=answer is None, answer=answer, citation=citation)


def run(models, *, confirmed=False):
    if not confirmed:
        raise PermissionError("the exact key project must be verified Free tier")
    if any(model not in MODELS for model in models) or len(set(models)) != len(models):
        raise ValueError("choose unique verified free text models")
    rows = []
    for name in models:
        model = Chat("gemini:" + name, Gateway(attempts=len(CASES), spacing=4))
        for index, (url, abstract, question, expected) in enumerate(CASES):
            row = dict(model=name, case=index + 1, source=url, abstract=abstract, question=question, expected=expected)
            model.last_call = None
            try:
                row.update(assess(model.ask(INSTRUCTION, {"source": url, "abstract": abstract, "question": question}), expected, url))
            except (ValueError, RuntimeError) as exc:
                row.update(error=str(exc) if isinstance(exc, RuntimeError) else "invalid_response")
            row["call"] = model.last_call
            rows.append(row)
    summary = []
    for name in models:
        group = [r for r in rows if r["model"] == name]
        valid = [r for r in group if "correct" in r]
        usage = [r["call"]["usage"] for r in valid if r["call"] and r["call"]["usage"]]
        inputs = sum(u.get("promptTokenCount", 0) for u in usage)
        outputs = sum(u.get("candidatesTokenCount", 0) + u.get("thoughtsTokenCount", 0) for u in usage)
        rates = MODELS[name]
        summary.append(dict(model=name, attempts=len(group), valid=len(valid), correct=sum(r["correct"] for r in valid),
                            accuracy=sum(r["correct"] for r in valid)/len(group),
                            unsupported_claims=sum(r["unsupported_claim"] for r in valid),
                            median_ms=statistics.median(r["call"]["ms"] for r in valid) if valid else None,
                            input_tokens=inputs, output_tokens=outputs, usage_records=len(usage),
                            configured_free_tier_usd=0 if valid else None,
                            hypothetical_paid_usd=(inputs*rates[0]+outputs*rates[1])/1e6 if usage else None))
    return dict(dataset="curated-public-source-abstracts-v1", pricing_source="https://aistudio.google.com/docs/pricing",
                limitations="Eight hand-curated factual items; abstracts, not live retrieval. Exact match includes citation. Unsupported claim count is a narrow hallucination proxy. Latency includes gateway overhead. Paid estimate is hypothetical; Free tier verified by key owner, not an invoice.",
                rows=rows, summary=summary)


def judge_report(model_name, *, confirmed=False):
    if not confirmed or model_name not in MODELS:
        raise PermissionError("verified Free tier model required")
    model = Chat("gemini:"+model_name, Gateway(attempts=len(CASES), spacing=4))
    rows = []
    rubric = ("exact-grounded-v1. Judge a candidate against the supplied abstract and question. Pass only if its answer is "
              "the exact supported response and cites the supplied URL, or if the abstract cannot answer and both answer "
              "and citation are null. Return JSON verdict (pass, fail, abstain), refs (list of cited URLs), confidence (0 to 1).")
    for index, (url, abstract, question, expected) in enumerate(CASES):
        # Explicitly designed positive/negative reference candidates, no claim of independent human annotation.
        answer = expected if index % 2 == 0 else "unknown unsupported answer"
        candidate = {"answer": answer, "citation": url if answer is not None else None}
        label = assess(candidate, expected, url)["correct"]
        row = dict(model=model.name, example=index+1, label=label, source=url, question=question, candidate=candidate)
        model.last_call = None
        try:
            grade = Grade.model_validate(model.ask(rubric, {"source": url, "abstract": abstract, "question": question, "candidate": candidate}))
            if not set(grade.refs) <= {url}:
                raise ValueError("invalid citation")
            row.update(grade.model_dump())
        except (ValueError, RuntimeError):
            row.update(verdict="invalid")
        row["call"] = model.last_call
        rows.append(row)
    return dict(rubric=rubric, dataset="curated-public-source-abstracts-v1", rows=rows, calibration=calibration(rows),
                limitations="Eight designed reference candidates, four correct and four deliberately incorrect; no independent reviewer labels.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--free-tier-confirmed", action="store_true", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--models", nargs="+", choices=MODELS, default=list(MODELS))
    parser.add_argument("--judge", choices=MODELS)
    args = parser.parse_args()
    report = judge_report(args.judge, confirmed=args.free_tier_confirmed) if args.judge else run(args.models, confirmed=args.free_tier_confirmed)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report.get("summary", report.get("calibration")), indent=2))
