"""Export unlabelled articles for review or score an offline monthly replay.

Never infer missing truth from stored labels, feedback or a previous replay.
The input and reviewed data stay local. No network or AI clients are used.
"""

import argparse
import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from pathlib import Path


CATEGORIES = {"당사": "own", "GA": "competitor", "보험업계": "industry",
              "정책": "regulation", "스폰서십": "sponsorship", "기타": "other"}
TONES = {"긍정": "positive", "중립": "neutral", "주의": "caution", "부정": "negative", "제외": "exclude"}
OPTIONS = {"예": True, "아니오": False}
LABELS = {
    "분류 정답": ("category", CATEGORIES),
    "논조 정답": ("tone", TONES),
    "당사 언급 정답": ("own_mentioned", OPTIONS),
    "부정 경보 정답": ("alert_eligible", OPTIONS),
}


def safe_cell(value):
    text = str(value or "").strip()
    return "'" + text if text.startswith(("=", "-", "+", "@")) else text


def read_index(paths):
    index = {}
    for path in paths:
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                row = json.loads(line)
                if row["id"] in index or not row.get("article_hash"):
                    raise ValueError(f"Missing hash or duplicate ID: {row['id']}")
                index[row["id"]] = row
    return index


def snippet_conflicts(rows):
    """Flag copied snippets on unrelated same-publisher links; do not infer the correct copy."""
    groups = defaultdict(list)
    for key, row in rows.items():
        source = (row.get("source") or "").strip()
        title = (row.get("title") or "").removesuffix(" - " + source)
        title = re.sub(r"[\W_]+", "", title.casefold())
        raw = row.get("raw") or {}
        description = re.sub(r"\s+", " ", raw.get("description") or "").strip()
        if source and row.get("link") and len(description) >= 55 and len(title) >= 6:
            pairs = {title[i:i + 2] for i in range(len(title) - 1)}
            groups[(source, description)].append((key, row["link"], pairs))
    conflicts = defaultdict(set)
    for group in groups.values():
        for n, (a, link, tokens) in enumerate(group):
            for b, other_link, other_tokens in group[n + 1:]:
                if link != other_link and tokens.isdisjoint(other_tokens):
                    conflicts[a].add(b)
                    conflicts[b].add(a)
    return {key: sorted(ids) for key, ids in conflicts.items()}


def export(rows, path):
    # Refuse to overwrite an analyst's existing work.
    conflicts = snippet_conflicts(rows)
    with path.open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["ID", "보고일", "언론사", "제목", "기사 링크", *LABELS, "검수 메모", "기사 해시", "동일 발췌문 대조 ID"])
        for row in rows.values():
            writer.writerow([row["id"], *(safe_cell(row.get(f)) for f in ("report_date", "source", "title", "link")),
                             *([""] * len(LABELS)), "", safe_cell(row["article_hash"]),
                             ", ".join(map(str, conflicts.get(row["id"], [])))])


def grade(predictions, reviews):
    seen, mismatches = set(), []
    incomplete_source = []
    scored = feedback = 0
    alert_positive = alert_missed = alert_spurious = 0
    for row in reviews:
        key = int(row["ID"])
        if key in seen or key not in predictions or row["기사 해시"] != predictions[key]["article_hash"]:
            raise ValueError(f"Duplicate, foreign or stale article: {key}")
        seen.add(key)
        prediction = predictions[key]
        if prediction.get("manual") or prediction.get("feedback_matched"):
            feedback += 1
            continue
        if prediction.get("incomplete_source"):
            incomplete_source.append(key)
            continue
        errors = []
        complete = True
        for label, (field, mapping) in LABELS.items():
            value = row[label].strip()
            if not value:
                complete = False
            elif value not in mapping:
                raise ValueError(f"Invalid value for {label}, article {key}: {value}")
            elif prediction["predicted"][field] != mapping[value]:
                errors.append(field)
        if complete:
            scored += 1
            expected_alert = OPTIONS[row["부정 경보 정답"].strip()]
            alert_positive += expected_alert
            if "alert_eligible" in errors:
                if expected_alert:
                    alert_missed += 1
                else:
                    alert_spurious += 1
            if errors:
                mismatches.append({"id": key, "fields": errors})
    if seen != predictions.keys():
        raise ValueError("Review is missing articles from this snapshot")
    total = len(predictions)
    correct = scored - len(mismatches)
    fully_reviewed = total > 0 and scored == total
    # Never compare a rounded percentage: 704/705 displays as 99.9% at one decimal.
    return {"rows": total, "reviewed": scored, "manual_matches_excluded": feedback,
            "incomplete_source_ids": incomplete_source,
            "unreviewed": total - scored - feedback, "correct": correct, "mismatches": mismatches,
            "reviewed_alerts": {"expected": alert_positive, "missed": alert_missed,
                                "spurious": alert_spurious},
            "full_accuracy": correct / total if fully_reviewed else None,
            "meets_99_9": correct * 1000 >= 999 * total if fully_reviewed else None,
            "passed": bool(total and correct == total)}


def input_fingerprint(rows):
    payload = json.dumps(rows, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(payload.encode()).hexdigest()


def _identities(key, row):
    title = (row.get("title") or "").removesuffix(" - " + (row.get("source") or ""))
    title = re.sub(r"[\W_]+", "", title.casefold())
    link = (row.get("link") or "").strip().split("#")[0]
    identities = {("id", key), ("hash", row["article_hash"])}
    if title:
        identities.add(("headline", title[:16]))
    if link:
        identities.add(("link", link))
    return identities


def _instant(value):
    stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("Collection timestamps must include the time zone")
    return stamp.astimezone(timezone.utc)


def first_pass_cohort(prior, rows, predictions, *, collected_after=None, seen_batches=()):
    """Select in ID order without looking at predicted labels, and lock even the excluded inputs."""
    if not prior or not rows or rows.keys() != predictions.keys():
        raise ValueError("Incomplete first-pass input")
    cutoff = max(date.fromisoformat(row["report_date"]) for row in prior.values())
    seen = {token for key, row in prior.items() for token in _identities(key, row)}
    cutoff_time = _instant(collected_after) if collected_after is not None else None
    fingerprints = []
    for batch in seen_batches:
        if not batch:
            raise ValueError("Empty prior review batch")
        fingerprints.append(input_fingerprint(batch))
        seen.update(token for key, row in batch.items() for token in _identities(key, row))
    cohort, excluded = {}, Counter()
    eligible = []
    # An old or manually labelled copy may arrive under a later ID.
    # Block its aliases before selecting any candidate for blind review.
    for key in sorted(rows):
        row, item = rows[key], predictions[key]
        if (item["article_hash"] != row["article_hash"] or type(item.get("manual")) is not bool
                or type(item.get("feedback_matched")) is not bool):
            raise ValueError(f"Stale or incomplete replay metadata: {key}")
        identities = _identities(key, row)
        if date.fromisoformat(row["report_date"]) <= cutoff:
            excluded["old"] += 1
        elif cutoff_time and _instant(row.get("created_at")) <= cutoff_time:
            excluded["before_collection_cutoff"] += 1
        elif (row.get("raw") or {}).get("_duplicate_of"):
            excluded["duplicate"] += 1
        elif item["manual"] or item["feedback_matched"] or (row.get("raw") or {}).get("_feedback_applied"):
            excluded["manual"] += 1
        elif len(identities) < 4:
            raise ValueError(f"Missing headline or article URL: {key}")
        else:
            if item.get("source_sha256") != input_fingerprint(row):
                raise ValueError(f"Replay is missing or has changed source input: {key}")
            eligible.append((key, identities))
            continue
        seen.update(identities)
    for key, identities in eligible:
        if seen.isdisjoint(identities):
            cohort[key] = rows[key]
        else:
            excluded["overlap"] += 1
        seen.update(identities)
    if not cohort:
        raise ValueError(f"No new articles after {cutoff}: {dict(excluded)}")
    manifest = {"cutoff": cutoff.isoformat(), "input_rows": len(rows), "rows": len(cohort),
                "excluded": dict(excluded), "prior_sha256": input_fingerprint(prior),
                "input_sha256": input_fingerprint(rows), "cohort_sha256": input_fingerprint(cohort),
                "predictions_sha256": input_fingerprint(predictions)}
    if cutoff_time:
        manifest["collected_after"] = cutoff_time.isoformat()
    if fingerprints:
        manifest["seen_batches_sha256"] = sorted(fingerprints)
    return cohort, manifest


def release_gate(predictions, result):
    """Additional release check; the original perfect-match regression check stays strict."""
    failures = []
    total = len(predictions)
    if total < 300:
        failures.append("sample_below_300")
    if result.get("incomplete_source_ids"):
        failures.append("incomplete_source")
    if result["reviewed"] != total or result["rows"] != total:
        failures.append("incomplete_review")
    elif result["correct"] != total:
        failures.append("classification_mismatch")
    alerts = result["reviewed_alerts"]
    if alerts["expected"] < 5 or result["reviewed"] - alerts["expected"] < 20:
        failures.append("insufficient_alert_coverage")
    if alerts["missed"] or alerts["spurious"]:
        failures.append("alert_mismatch")
    for field in ("routing_differences", "pipeline_differences"):
        if any(item.get(field) != [] for item in predictions.values()):
            failures.append(field)
    for item in predictions.values():
        article = item["predicted"]
        if article["alert_eligible"] and not (
                item.get("has_evidence") is True and article["category"] == "own"
                and article["tone"] == "negative" and article.get("negative_target") == "own"
                and article["own_mentioned"] is True):
            failures.append("unsupported_alert")
            break
    return {"passed": not failures, "failures": failures}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("replay", type=Path)
    parser.add_argument("--expected-rows", type=int, required=True)
    parser.add_argument("--first-pass-after", type=Path, metavar="PRIOR_SNAPSHOT",
                        help="Lock a new blind cohort at export; verify zero disagreements on the same replay")
    parser.add_argument("--collected-after", help="Also require created_at later than this timezone-aware timestamp")
    parser.add_argument("--exclude-seen", type=Path, action="append", default=[], metavar="SNAPSHOT",
                        help="Exclude all identities seen in a prior batch, even on the same report day")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--export", type=Path)
    mode.add_argument("--reviewed", type=Path)
    args = parser.parse_args()
    if (args.collected_after is not None or args.exclude_seen) and not args.first_pass_after:
        parser.error("Collection cutoffs and batch exclusions require --first-pass-after")
    rows = read_index(sorted(args.snapshot.glob("page-*.jsonl")))
    predictions = read_index([args.replay])
    if (not rows or len(rows) != args.expected_rows or rows.keys() != predictions.keys()
            or any(row["article_hash"] != predictions[i]["article_hash"] or
                   (not args.first_pass_after and "source_sha256" in predictions[i] and predictions[i]["source_sha256"] != input_fingerprint(row))
                   for i, row in rows.items())):
        parser.error("Snapshot and replay are incomplete or do not match")
    if args.first_pass_after:
        prior = read_index(sorted(args.first_pass_after.glob("page-*.jsonl")))
        batches = (read_index(sorted(p.glob("page-*.jsonl"))) for p in args.exclude_seen)
        rows, manifest = first_pass_cohort(prior, rows, predictions, collected_after=args.collected_after,
                                           seen_batches=batches)
        predictions = {key: predictions[key] for key in rows}
        lock = args.replay.parent / ("first-pass-" + manifest["input_sha256"] + ".json")
        if args.export:
            if args.export.exists() or args.export == lock:
                parser.error("Choose a new path for the blind review")
            with lock.open("x", encoding="utf-8") as stream:
                json.dump(manifest, stream, indent=2)
        elif not lock.is_file() or json.loads(lock.read_text(encoding="utf-8")) != manifest:
            parser.error("First-pass lock missing or changed; do not rescore a tuned replay as new")
    if args.export:
        export(rows, args.export)
        info = {"exported": len(rows)}
        if args.first_pass_after:
            info.update(excluded=manifest["excluded"], lock=str(lock))
        print(json.dumps(info))
        return
    with args.reviewed.open(encoding="utf-8-sig", newline="") as stream:
        result = grade(predictions, csv.DictReader(stream))
    if args.first_pass_after:
        result["perfect_match"] = result["passed"]
        result["release_gate"] = release_gate(predictions, result)
        result["first_pass"] = manifest
        result["passed"] = result["release_gate"]["passed"]
    print(json.dumps(result, ensure_ascii=False))
    if not result["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
