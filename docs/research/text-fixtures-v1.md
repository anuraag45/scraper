# Independent static extraction stress suite

The [versioned report](../../experiments/text-fixtures-v1.json) contains 60 independently generated synthetic pages, 20 in each development, calibration and holdout split. The 12 layout families are disjoint between splits. The manifest records each stable case identifier, generation seed, synthetic source reference, content hash, split, expected literals and distractors. The cases contain no copied publisher content.

Both public retrieval paths reuse the same bounded text extraction function used to score these fixtures. Each case runs through both paths, giving 120 fixture observations. The scoring policy uses literal presence within 4 KiB of retained static text and reports distractor presence separately.

| Split | Path | Cases | Mean literal coverage | Distractor occurrences |
|---|---|---:|---:|---:|
| Development | Direct document text | 20 | 100% | 20 |
| Development | Main content | 20 | 100% | 0 |
| Calibration | Direct document text | 20 | 87.5% | 15 |
| Calibration | Main content | 20 | 87.5% | 5 |
| Holdout | Direct document text | 20 | 100% | 10 |
| Holdout | Main content | 20 | 100% | 10 |

Navigation removal reduces irrelevant text on the development and calibration families. Both paths miss compact identifiers containing zero-width characters. Both retain some negated or untrusted statements in holdout cases. This exposes the limitation of literal coverage. It does not test agent interpretation, JavaScript execution, reference correctness, or multi-page traversal. The original 720-case routing experiments remain a separately versioned study, and these 60 cases are a separate extraction stress suite.

Reproduce with:

```sh
python -m webbench.fixture_lab --out experiments/text-fixtures-v1.json
```

The goal is to isolate failure patterns before proposing parser changes. Do not tune the current parser to the held-out cases and then report a held-out improvement on the same cases.
