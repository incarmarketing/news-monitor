"""One first-exposure evaluation per wave of the frozen, fictional 2026-12-10 set."""
import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path

from tools import audit_synthetic_contexts as audit

FIXTURE = audit.FIXTURE.with_name("first_pass_news_20261210.tsv")
FINGERPRINT = "13329f0c5cc87912b32a651ddc735e8f24b45bc76427db16f95a9c9e21b3bf96"
EXTENSIONS = {
    "D": ("first_pass_extension_20261210.tsv", "1a0be6dc05712348e6dd8c3ce02c938f5da8fd724f8a6c895af4ec0cb2f821dd"),
    "E": ("first_pass_followup_20261210.tsv", "360abefbf34bde749089fdd51c3d2be7f1bfd1900214dd55da3179b0c5c5ad96"),
    "F": ("first_pass_verification_20261210.tsv", "5bf9c9f49f3d6c75bb2f069fdc362d3203ae80423157b898016be574c36bf709"),
}
ORDER = "ABC" + "".join(sorted(EXTENSIONS))
ROOT = FIXTURE.parents[2]
OUTPUT = ROOT / ".qa" / "first-pass-20261210"
RULES = ROOT / ".qa" / "month-replay-20261209" / "rules.json"
RULES_HASH = "9844db1eac52af8ac695a54f148010651ddb527c6edf0a4188217a7c96cc49ee"


def waves():
    if hashlib.sha256(FIXTURE.read_text(encoding="utf-8").encode()).hexdigest() != FINGERPRINT:
        raise ValueError("The locked evaluation data or expected labels have changed")
    pairs = defaultdict(lambda: defaultdict(list))
    for case in audit.load_cases(FIXTURE):
        pairs[case["family"]][case["id"][:-1]].append(case)
    result = {letter: [] for letter in "ABC"}
    for family in pairs.values():
        # Split by pair, never by label or model score. Ten contexts per family per wave.
        for i, key in enumerate(sorted(family, key=lambda k: hashlib.sha256(
                ("first-exposure-v1:" + k).encode()).digest())):
            split = "ABC"[i // 5]
            for case in family[key]:
                case["split"] = split
                result[split].append(case)
    for split, (name, digest) in EXTENSIONS.items():
        path = FIXTURE.with_name(name)
        if hashlib.sha256(path.read_text(encoding="utf-8").encode()).hexdigest() != digest:
            raise ValueError(f"The locked wave {split} has changed")
        result[split] = [dict(c, split=split) for c in audit.load_cases(path)]
    return result


def qualifies(score, expected=100):
    return (score["articles"] == score["correct"] == expected
            and not any(score[k] for k in ("alerts_missed", "alerts_spurious",
                                           "routing_differences", "pipeline_differences")))


def regression(output):
    """Never write a rerun into the first-exposure ledger."""
    groups = {**waves(), "prior": audit.load_cases()}
    if OUTPUT.resolve() in output.resolve().parents or output.resolve() == OUTPUT.resolve():
        raise ValueError("Use a separate directory for regression results")
    output.mkdir(parents=True, exist_ok=False)
    runs = {k: [audit.evaluate(c) for c in cases] for k, cases in groups.items()}
    summary = {"kind": "regression", "ruleset": audit.replay.analyzer.classification_ruleset_version(),
               "rules_sha256": RULES_HASH, "waves": {k: audit.metrics(v) for k, v in runs.items()}}
    results = [r for run in runs.values() for r in run]
    audit.write_cases(output / "cases.csv", results)
    audit.write_cases(output / "disagreements.csv", [r for r in results if r["errors"]])
    (output / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps({k: v["correct"] for k, v in summary["waves"].items()}))
    if any(not qualifies(summary["waves"][k], 200 if k == "prior" else 100) for k in groups):
        raise SystemExit("Regression gate failed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wave", choices=ORDER, nargs="?")
    parser.add_argument("--regression", type=Path, help="separate, new output directory for all seen data")
    args = parser.parse_args()
    if bool(args.wave) == bool(args.regression):
        parser.error("Choose one first-exposure wave or --regression")
    data = RULES.read_bytes()
    if hashlib.sha256(data).hexdigest() != RULES_HASH:
        parser.error("The offline rules snapshot has changed")
    audit.replay.configure(json.loads(data), [])
    if args.regression:
        return regression(args.regression)
    for prev in ORDER[:ORDER.index(args.wave)]:
        if not (OUTPUT / prev / "summary.json").is_file():
            parser.error(f"Wave {prev} has not run")
    cases = waves()[args.wave]
    dest = OUTPUT / args.wave
    if dest.exists():
        parser.error("First result already recorded; do not re-score this wave as unseen")
    dest.mkdir(parents=True)
    code = {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in
            ("analyzer.py", "insurance_scope.py", "deterministic_risk.py")}
    manifest = {"wave": args.wave, "ruleset": audit.replay.analyzer.classification_ruleset_version(),
                "fixture_sha256": EXTENSIONS.get(args.wave, (None, FINGERPRINT))[1],
                "rules_sha256": RULES_HASH, "code": code,
                "ids": [c["id"] for c in cases]}
    (dest / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    results = [audit.evaluate(case) for case in cases]
    total = audit.metrics(results)
    audit.write_cases(dest / "cases.csv", results)
    audit.write_cases(dest / "disagreements.csv", [r for r in results if r["errors"]])
    report = {"wave": args.wave, "ruleset": manifest["ruleset"], "total": total,
              "passed": qualifies(total)}
    (dest / "summary.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
