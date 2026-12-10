"""Replay a frozen, ID-ordered JSONL export without DB access, alerts, or AI.

The snapshot directory contains page-*.jsonl (news_articles source inputs and
stored labels), rules.json and feedback.json. Use the same export on both
revisions. Output contains row IDs and decisions, not source bodies.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import analyzer
import supabase_store
from tools.audit_classification_drift import article_from_row, current_classification
from tools.review_classification_replay import input_fingerprint


FIELDS = ("category", "tone", "own_mentioned", "negative_target", "alert_eligible")
feedback_index = {}
check_routing = False
check_pipeline = False


def configure(rules, feedback, challenge_routing=False, verify_pipeline=False):
    global feedback_index, check_routing, check_pipeline
    check_routing = challenge_routing
    check_pipeline = verify_pipeline
    os.environ.update(AI_CONTEXT_ENABLED="false", AI_CONTEXT_PRO_REVIEW="false",
                      AI_CONTEXT_CLASSIFICATION="rules")
    analyzer.configure_context_rules(rules)
    feedback_index = supabase_store.build_classification_feedback_index(feedback)


def changed_routing(row):
    """Keep article identity and original evidence fixed, vary only retrieval hints."""
    raw = dict(row.get("raw") or {})
    if raw.get("keyword_category") == "competitor":
        category, keyword = "regulation", "금융위원회"
    else:
        category, keyword = "competitor", "보험대리점"
    raw.update(keyword_category=category, keyword=keyword,
               summary="인카금융서비스 보험 판매수수료 규제 및 제재")
    return {**row, "keyword": keyword, "raw": raw}


def pipeline_differences(row, expected):
    """Replay conversion and selection only, without saving or dispatching anything."""
    import classification_normalizer
    import negative_watch

    article = article_from_row(row)
    if not supabase_store.apply_classification_feedback(article, feedback_index):
        article["_category"] = analyzer.categorize(article)
        article["_tone"] = analyzer.analyze_tone(article)
        analyzer.apply_context_safety_guardrails(article)
    stored = supabase_store.normalize_article(article, {"date": row["report_date"]})
    shown = classification_normalizer.normalize_article(dict(stored))
    errors = [f"{stage}.{field}" for stage, result in (("storage", stored), ("display", shown))
              for field in FIELDS if result.get(field) != expected.get(field)]
    watched = bool(negative_watch.direct_negative_articles([article]))
    if watched != bool(expected.get("alert_eligible")):
        errors.append("watch.alert_eligible")
    if watched and not negative_watch.should_persist_watch_article(article):
        errors.append("watch.persistence")
    return errors


def incomplete_source(row):
    """An isolated title fragment and a channel footer are not source evidence."""
    article = article_from_row(row)
    title = analyzer.source_headline(article)
    if len(title) > 5 and not title.endswith((",", "，")):
        return False
    lead = analyzer.original_article_lead(article).strip()
    return len(lead) < 15 or lead == title


def replay_page(path):
    data = path.read_bytes()
    decisions = []
    for line in data.splitlines():
        row = json.loads(line)
        stored = {field: row.get(field) for field in FIELDS}
        # Manual rows are reported, never silently scored as machine successes.
        manual = bool((row.get("raw") or {}).get("_feedback_applied"))
        predicted, matched = current_classification(row, feedback_index)
        manual = manual or matched
        evidence = bool(str(predicted.get("evidence") or "").strip())
        decisions.append({"id": row["id"], "article_hash": row.get("article_hash"),
                          "source_sha256": input_fingerprint(row), "incomplete_source": incomplete_source(row),
                          "manual": manual, "feedback_matched": matched,
                          "stored": stored,
                          "predicted": {f: predicted.get(f) for f in FIELDS},
                          "has_evidence": evidence})
        if check_routing:
            alternate, _ = current_classification(changed_routing(row), feedback_index)
            decisions[-1]["routing_differences"] = [f for f in FIELDS if predicted.get(f) != alternate.get(f)]
        if check_pipeline:
            decisions[-1]["pipeline_differences"] = pipeline_differences(row, predicted)
    return hashlib.sha256(data).digest(), decisions


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--expected-rows", type=int, required=True)
    parser.add_argument("--max-id", type=int, required=True)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--check-pipeline", action="store_true",
                        help="Compare classification with storage, display and alert selection offline")
    parser.add_argument("--check-routing", action="store_true",
                        help="Also check the same articles with alternate retrieval metadata and a stale summary")
    args = parser.parse_args()
    read = lambda name: (args.snapshot / name).read_bytes()
    rule_bytes, feedback_bytes = read("rules.json"), read("feedback.json")
    rules, feedback = json.loads(rule_bytes), json.loads(feedback_bytes)
    configure(rules, feedback)
    paths = sorted(args.snapshot.glob("page-*.jsonl"))
    if not paths or args.expected_rows < 1 or not 1 <= args.workers <= 8:
        parser.error("a nonempty snapshot, expected row count and 1-8 workers are required")
    output = args.output.resolve()
    if output.parent == args.snapshot.resolve() and (output.match("page-*.jsonl")
            or output.name.lower() in {"rules.json", "feedback.json"}):
        parser.error("output must not overwrite snapshot inputs")
    digest = hashlib.sha256(rule_bytes)
    digest.update(hashlib.sha256(feedback_bytes).digest())
    counts = Counter()
    last_id = 0
    args.output.parent.mkdir(parents=True, exist_ok=True)
    # Never leave a partial run at the requested results path.
    with TemporaryDirectory(prefix=".classification-replay-", dir=args.output.parent) as staging:
        temp = Path(staging) / "decisions.jsonl"
        worker_args = (rules, feedback, args.check_routing, args.check_pipeline)
        with ProcessPoolExecutor(args.workers, initializer=configure, initargs=worker_args) as pool, \
                temp.open("w", encoding="utf-8") as out:
            for page_digest, decisions in pool.map(replay_page, paths):
                digest.update(page_digest)
                for item in decisions:
                    if item["id"] <= last_id:
                        raise ValueError("duplicate or unordered article ID")
                    last_id = item["id"]
                    counts["rows"] += 1
                    counts["manual"] += int(item["manual"])
                    counts["feedback_matched"] += int(item["feedback_matched"])
                    if args.check_routing:
                        counts["routing_differences"] += int(bool(item["routing_differences"]))
                    if args.check_pipeline:
                        counts["pipeline_differences"] += int(bool(item["pipeline_differences"]))
                    predicted = item["predicted"]
                    counts["replayed_alerts"] += int(bool(predicted["alert_eligible"]))
                    counts["invalid_alerts"] += int(bool(predicted["alert_eligible"]) and not (
                        predicted["category"] == "own" and predicted["tone"] == "negative"
                        and predicted["negative_target"] == "own" and predicted["own_mentioned"]
                        and item["has_evidence"]))
                    if not item["manual"]:
                        counts["stored_differences"] += int(item["stored"] != predicted)
                        counts["alerts"] += int(bool(predicted["alert_eligible"]))
                    out.write(json.dumps(item, ensure_ascii=False) + "\n")
        if counts["rows"] != args.expected_rows or last_id != args.max_id:
            raise ValueError(f"incomplete snapshot: rows={counts['rows']}, last_id={last_id}")
        temp.replace(args.output)
    print(json.dumps(dict(counts, ruleset=analyzer.classification_ruleset_version(),
                          snapshot_sha256=digest.hexdigest(), max_id=last_id)))
    if counts["invalid_alerts"] or counts["routing_differences"] or counts["pipeline_differences"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
