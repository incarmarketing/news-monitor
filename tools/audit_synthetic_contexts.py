"""Offline synthetic contrast test. Run with python -m tools.audit_synthetic_contexts.

The fixture's names are placeholders. Only expand them in memory; no ingestion,
feedback, delivery or live database reads. IDs ending 08a..10b are held apart.
"""
import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from tools import replay_classification_snapshot as replay
from tools.review_classification_replay import CATEGORIES, TONES, safe_cell

FIXTURE = Path(__file__).resolve().parents[1] / "tests/fixtures/synthetic_news_contexts.tsv"
NAMES = {"당사": "인카금융서비스", "다른GA": "지에이코리아", "손보": "삼성화재", "생보": "한화생명"}
FIELDS = ("category", "tone", "own_mentioned", "alert_eligible")
TEXT = ("title", "description", "body")
LABELS = {v: k for table in (CATEGORIES, TONES) for k, v in table.items()}


def load_cases(fixture=FIXTURE):
    with fixture.open(encoding="utf-8") as stream:
        cases = list(csv.DictReader(stream, delimiter="\t"))
    for row in cases:
        for key in ("own_mentioned", "alert_eligible"):
            row[key] = {"0": False, "1": True}[row[key]]
        row["split"] = "reserve" if int(row["id"][1:3]) >= 8 else "development"
    return cases


def article(case):
    title, lead, body = (case[k].format_map(NAMES).replace("\\n", "\n") for k in TEXT)
    digest = hashlib.sha256(json.dumps([title, lead, body]).encode()).hexdigest()
    return {"id": case["id"], "article_hash": digest, "title": title,
            "source": "가상신문", "link": f"https://synthetic.invalid/{case['id']}",
            "report_date": "2026-12-09", "pub_date": "2026-12-09T10:00:00+09:00",
            "raw": {"description": lead, "body": body}}


def alert_challenges(case, *, event_first=False):
    """Paired perturbations, not additional independent stories."""
    original = replay.article_from_row(article(case))
    body = original["body"] or original["description"]
    company = NAMES["당사"]
    event = f"금융위원회는 별도의 불법 모집을 확인하고 {company}에 과징금을 부과했다."
    # Add evidence before any footer that may already be in the fixture.
    texts = (
        f"{body}\n관련 기사\n{company}의 위법 모집 적발로 과징금 부과",
        f"{event}\n{body}" if event_first else f"{body}\n{event}",
    )
    return tuple({**original, "body": text, "raw": {**original["raw"], "body": text}} for text in texts)


def evaluate(case):
    row = article(case)
    result, _ = replay.current_classification(row, {})
    alternate, _ = replay.current_classification(replay.changed_routing(row), {})
    return {
        "case": case,
        "prediction": {k: result[k] for k in FIELDS},
        "errors": [k for k in FIELDS if case[k] != result[k]],
        "routing": [k for k in replay.FIELDS if result.get(k) != alternate.get(k)],
        "pipeline": replay.pipeline_differences(row, result),
        "reason": str(result.get("reason") or "").strip(),
    }


def metrics(results):
    pair_errors = defaultdict(bool)
    errors = Counter()
    for r in results:
        pair_errors[r["case"]["id"][:-1]] |= bool(r["errors"])
        errors.update(r["errors"])
    missed = sum("alert_eligible" in r["errors"] and r["case"]["alert_eligible"] for r in results)
    return {
        "articles": len(results),
        "correct": sum(not r["errors"] for r in results),
        "correct_without_mention": sum(not set(r["errors"]) - {"own_mentioned"} for r in results),
        "pairs": len(pair_errors), "pairs_correct": sum(not e for e in pair_errors.values()),
        "field_errors": {field: errors[field] for field in FIELDS},
        "alerts_expected": sum(r["case"]["alert_eligible"] for r in results),
        "alerts_missed": missed, "alerts_spurious": errors["alert_eligible"] - missed,
        "routing_differences": sum(bool(r["routing"]) for r in results),
        "pipeline_differences": sum(bool(r["pipeline"]) for r in results),
    }


def format_label(item):
    return " / ".join([LABELS[item["category"]], LABELS[item["tone"]],
                       "당사 언급" if item["own_mentioned"] else "당사 아님",
                       "경보" if item["alert_eligible"] else "비경보"])


def write_cases(path, results):
    labels = dict(zip(FIELDS, ("분류", "논조", "당사 언급", "경보")))
    with path.open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["가상 ID", "구분", "유형", "대조 기준", "가상 제목", "발췌문", "가상 본문",
                         "예상", "실제", "불일치", "판정 근거", "검색어 변경 차이", "단계별 차이"])
        for r in results:
            c = r["case"]
            reason = r["reason"]
            for key, name in NAMES.items():
                reason = reason.replace(name, "{" + key + "}")
            writer.writerow([safe_cell(v) for v in [
                c["id"], {"reserve": "유보", "development": "개발"}.get(c["split"], c["split"]),
                c["family"], c["contrast"],
                c["title"], c["description"], c["body"].replace("\\n", "\n"), format_label(c),
                format_label(r["prediction"]), ", ".join(labels[k] for k in r["errors"]),
                reason, ", ".join(r["routing"]), ", ".join(r["pipeline"])]])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new local results directory")
    parser.add_argument("--rules", type=Path, required=True, help="frozen rules.json")
    parser.add_argument("--split", choices=("development", "reserve", "all"), default="all")
    args = parser.parse_args()
    rules = args.rules.read_bytes()
    replay.configure(json.loads(rules), [])
    cases = [c for c in load_cases() if args.split in ("all", c["split"])]
    results = [evaluate(case) for case in cases]
    summary = {
        "ruleset": replay.analyzer.classification_ruleset_version(),
        "rules_sha256": hashlib.sha256(rules).hexdigest(),
        "cases_sha256": hashlib.sha256(FIXTURE.read_text(encoding="utf-8").encode()).hexdigest(),
        "split": args.split, "total": metrics(results),
        "families": {f: metrics([r for r in results if r["case"]["family"] == f])
                     for f in dict.fromkeys(c["family"] for c in cases)},
    }
    args.output.mkdir(parents=True, exist_ok=False)
    (args.output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2),
                                              encoding="utf-8")
    write_cases(args.output / "cases.csv", results)
    write_cases(args.output / "disagreements.csv", [r for r in results if r["errors"]])
    print(json.dumps({k: v for k, v in summary.items() if k != "families"}, ensure_ascii=False))
    if any(r["routing"] or r["pipeline"] for r in results):
        raise SystemExit("Routing or pipeline inconsistency detected")


if __name__ == "__main__":
    main()
