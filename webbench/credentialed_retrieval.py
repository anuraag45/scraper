"""Private, capped credentialed extraction against curated public documentation."""
import argparse
import json

from .data import digest
from .real_eval import CASES
from .vendors import Gateway


def run(names):
    sources = list(dict.fromkeys(case[0] for case in CASES))
    gateway = Gateway(attempts=len(names)*len(sources))
    for name in names:
        for source in sources:
            result = gateway.call(name, retrieval_url=source)
            data = result.pop("data")
            text = data[0]["text"] if data else None
            literals = [case[3] for case in CASES if case[0] == source and case[3] is not None]
            yield dict(result, source=source, response_hash=digest(text) if text else None,
                       text_bytes=len(text.encode()) if text else None,
                       literal_presence={value: value.casefold() in text.casefold() for value in literals} if text else None)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("providers", nargs="+", choices=["firecrawl", "tavily_extract"])
    args = parser.parse_args()
    if len(set(args.providers)) != len(args.providers):
        parser.error("choose unique providers")
    for row in run(args.providers):
        print(json.dumps(row))
