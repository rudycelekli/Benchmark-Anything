"""Prepare a deterministic synthetic workflow and expected verdicts for CI."""

import argparse
from pathlib import Path

from benchmark_anything.ci_demo import prepare_ci_fixture

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    report = prepare_ci_fixture(parser.parse_args().out)
    raise SystemExit(0 if report["passed"] else 1)
