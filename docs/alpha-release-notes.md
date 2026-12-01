An alpha of BenchmarkAnything, an MIT-licensed toolkit for turning authorized source
material into reproducible benchmarks.

### Try the offline demo

Install the wheel attached below with Python 3.11 or newer.

```sh
python -m pip install https://github.com/rudycelekli/Benchmark-Anything/releases/download/@@ALPHA_TAG@@/benchmark_anything-@@ALPHA_VERSION@@-py3-none-any.whl
benchmark-anything demo
benchmark-anything baseline
benchmark-anything ci-demo
```

The demo shows three submissions that produce the same final state. The evaluator accepts the
correct action order and rejects a reversed order and a duplicate write. No model, Docker, or
service credentials are needed.

### Included

- Dataset and workflow conversion, including optional AI drafting with deliberate operator review.
- Disconnected stateful tool replay, private evaluator evidence and reproducible verdicts.
- Blinded evaluator review, adjudication, and paired native or external grader comparisons.
- Editable starters, before-and-after file capture, and frozen CI verdict checks with a reusable GitHub Action.

This alpha includes engineering checks and synthetic examples. Scientific qualification,
live connected-app evaluation and official benchmark parity remain open. The attached checksum
manifest and source commit identify the distribution.
