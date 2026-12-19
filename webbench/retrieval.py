"""These local providers receive no labels or split identifiers."""
import re
from math import log2
from unicodedata import normalize

from lxml import html

from .data import UNITS


def legacy(document):
    """Port the original product and quote selectors, without remote requests."""
    root = html.fromstring(document)
    for node in root.find_class("product_pod"):
        link = node.find(".//h3/a")
        if link is not None:
            yield {"name": link.get("title") or link.text_content().strip(),
                   "price": field(node, "price_color"), "stock": field(node, "availability")}
    for node in root.find_class("quote"):
        yield {"text": field(node, "text"), "author": field(node, "author"),
               "tags": [tag.text_content().strip() for tag in node.find_class("tag")]}


def field(node, name):
    return next((x.text_content().strip() or None for x in node.find_class(name)), None)


def extract(pages, tool):
    key = "p1"
    if tool == "verify":
        target = html.fromstring(pages[key]).xpath('//a[@rel="next"]/@href')
        if target and target[0] in pages:
            key = target[0]
    root = html.fromstring(pages[key])
    if tool != "verify":
        for element in root.xpath("//template"):
            element.drop_tree()
    card = next(legacy(html.tostring(root, encoding="unicode")), {})
    if tool != "basic" and not card:
        card = {tr.findtext("th"): tr.findtext("td") or None for tr in root.xpath("//tr[th and td]")}
    return card, key


def retrieve(tool, request):
    if tool not in UNITS:
        raise ValueError("unknown tool")
    suite, pages = request["suite"], request["pages"]
    if suite == "search":
        terms = set(request["query"].casefold().split())

        def relevance(key):
            words = pages[key].casefold().split()
            if tool == "basic":
                return sum(word in terms for word in words)
            return len(terms.intersection(words))

        refs = sorted(pages, key=relevance, reverse=True)[:2]
        answer = refs
    elif suite == "research":
        refs = list(pages)[:{"basic": 1, "markup": 2, "verify": 3}[tool]]
        values = [int(re.search(r"days=(\d+)", pages[key])[1]) for key in refs]
        answer = values[0] if len(set(values)) == 1 and (tool == "basic" or len(values) > 1) else None
    else:
        card, key = extract(pages, tool)
        answer = {"name": card.get("name")} if suite == "page" else card
        refs = [key] if card else []
    return {"answer": answer, "refs": refs}


def normalized(value):
    if isinstance(value, dict):
        return {k: normalized(v) for k, v in value.items()}
    if isinstance(value, str):
        return " ".join(normalize("NFKC", value).casefold().split())
    return value


def score(row, output):
    truth, actual = row["expected"], output["answer"]
    targets, cited = set(row["evidence"]), output["refs"]
    hits = len(targets.intersection(cited))
    coverage = hits / len(targets)
    precision = hits / len(cited) if cited else 0
    exact = actual == truth
    match = normalized(actual) == normalized(truth)
    metrics = dict(exact=int(exact), normalized=int(match), citation_precision=precision,
                   citation_coverage=coverage)
    if row["suite"] == "search":
        ranked = actual[:2]
        ranks = [i for i, key in enumerate(ranked, 1)
                 if key in targets and key not in ranked[:i-1]]
        gain = sum(1 / log2(i + 1) for i in ranks)
        ideal = sum(1 / log2(i + 1) for i in range(1, min(2, len(targets)) + 1))
        metrics.update(mrr=1 / ranks[0] if ranks else 0, ndcg2=gain / ideal,
                       recall2=len(ranks) / len(targets),
                       duplicate_rate=1 - len(set(ranked)) / max(len(ranked), 1))
        match = set(actual) == targets and len(actual) == len(targets)
    elif isinstance(truth, dict):
        correct = sum(k in actual and actual[k] == v for k, v in truth.items())
        metrics.update(field_accuracy=correct / len(truth),
                       precision=correct / max(len(actual), 1), recall=correct / len(truth),
                       f1=2 * correct / (len(truth) + len(actual)))
    else:
        metrics["abstention_correct"] = int((actual is None) == (truth is None))
    metrics["success"] = int(match and precision == coverage == 1)
    return metrics
