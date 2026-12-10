import csv
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from tools.review_classification_replay import export, first_pass_cohort, grade, input_fingerprint, main, release_gate, snippet_conflicts
from tools import replay_classification_snapshot as replay


class ReplayReviewTests(unittest.TestCase):
    def setUp(self):
        self.predictions = {1: {"article_hash": "a", "predicted": {
            "category": "own", "tone": "caution", "own_mentioned": True, "alert_eligible": False}}}
        self.row = {"기사 해시": "a", "ID": "1", "분류 정답": "당사", "논조 정답": "주의",
                    "당사 언급 정답": "예", "부정 경보 정답": "아니오"}

    def test_incomplete_and_manual_answers_do_not_count_as_correct(self):
        self.assertTrue(grade(self.predictions, [self.row])["passed"])
        for k in ("당사 언급 정답", "부정 경보 정답", "분류 정답", "논조 정답"):
            result = grade(self.predictions, [{**self.row, k: ""}])
            self.assertFalse(result["passed"])
            self.assertIsNone(result["full_accuracy"])
            self.assertIsNone(result["meets_99_9"])
        for key in ("feedback_matched", "manual"):
            item = dict(self.predictions[1], **{key: True})
            result = grade({1: item}, [self.row])
            self.assertEqual(result["reviewed"], 0)
            self.assertEqual(result["manual_matches_excluded"], 1)
            self.assertIsNone(result["meets_99_9"])

    def test_fragment_with_no_supporting_text_cannot_be_scored_as_a_match(self):
        row = dict(title="12월", raw={"description": "※ 유튜브 채널"})
        self.assertTrue(replay.incomplete_source(row))
        self.assertTrue(replay.incomplete_source(dict(row, title="보험업계,")))
        self.assertFalse(replay.incomplete_source(dict(row, title="12월 신계약 판매 실적 비교")))
        self.assertFalse(replay.incomplete_source(dict(row, raw={"description": "보험사별 신계약 판매실적을 분석한 기사입니다."})))
        predictions = {1: dict(self.predictions[1], incomplete_source=True)}
        result = grade(predictions, [self.row])
        self.assertEqual(result["incomplete_source_ids"], [1])
        self.assertEqual((result["rows"], result["reviewed"], result["unreviewed"]), (1, 0, 1))
        self.assertIn("incomplete_source", release_gate(predictions, result)["failures"])

    def test_target_uses_unrounded_joint_matches_and_keeps_strict_gate(self):
        for count, wrong, meets in [(705, 1, False), (1000, 1, True), (4036, 4, True), (4036, 5, False)]:
            with self.subTest(count=count, wrong=wrong):
                predictions = {i: self.predictions[1] for i in range(count)}
                reviews = [{**self.row, "ID": str(i)} for i in predictions]
                for row in reviews[:wrong]:
                    row.update({"논조 정답": "중립", "당사 언급 정답": "아니오"})
                result = grade(predictions, reviews)
                self.assertEqual(result["correct"], count - wrong)
                self.assertIs(result["meets_99_9"], meets)
                self.assertFalse(result["passed"])

    def test_reviewed_alerts_distinguish_misses_from_false_positives(self):
        predictions = {i: {"article_hash": "a", "predicted": {
            **self.predictions[1]["predicted"], "alert_eligible": i in (2, 3)}} for i in range(1, 5)}
        reviews = [{**self.row, "ID": str(i), "부정 경보 정답": expected}
                   for i, expected in enumerate(["예", "예", "아니오", "예"], 1)]
        reviews[-1]["분류 정답"] = ""
        result = grade(predictions, reviews)
        self.assertEqual(result["reviewed_alerts"], {"expected": 2, "missed": 1, "spurious": 1})
        self.assertIsNone(result["meets_99_9"])

    def test_mismatches_and_stale_data_are_not_silently_accepted(self):
        result = grade(self.predictions, [{**self.row, "논조 정답": "부정"}])
        self.assertEqual(result["mismatches"], [{"id": 1, "fields": ["tone"]}])
        for answers in [[], [self.row, self.row], [{**self.row, "기사 해시": "b"}],
                        [{**self.row, "분류 정답": "unknown"}]]:
            with self.assertRaises(ValueError):
                grade(self.predictions, answers)

    def test_unrelated_headlines_sharing_a_long_excerpt_require_review_not_auto_deletion(self):
        raw = {"description": "보험설계사와 병원 관계자가 공동으로 보험금 허위 청구를 시도한 사실이 확인돼 수사기관이 조사에 착수했다."}
        first = dict(source="지역뉴스", raw=raw, title="보험금 허위 청구 조사 - 지역뉴스", link="a")
        second = dict(first, title="강원도에 첫눈 소식 - 지역뉴스", link="b")
        self.assertEqual(snippet_conflicts({1: first, 2: second}), {1: [2], 2: [1]})
        for other in [dict(second, source="타매체"), dict(second, link="a"),
                      dict(second, title="보험금 허위 청구 추가 적발"), dict(second, raw={})]:
            self.assertEqual(snippet_conflicts({1: first, 2: other}), {})

    def test_offline_replay_detects_each_stage_and_preserves_issuing_department(self):
        row = {"id": 1, "title": "자동차 보험사기, 이렇게 예방하세요", "source": "금융감독원",
               "raw": {"regulator_department": "보험사기대응단"}, "report_date": "2026-12-08",
               "link": "https://example.invalid/1", "article_hash": "abc"}
        prediction, _ = replay.current_classification(row, {})
        self.assertEqual(prediction["category"], "regulation")
        self.assertEqual(replay.pipeline_differences(row, prediction), [])
        wrong = dict(prediction, category="industry", alert_eligible=True)
        self.assertCountEqual(replay.pipeline_differences(row, wrong), [
            "storage.category", "storage.alert_eligible", "display.category",
            "display.alert_eligible", "watch.alert_eligible",
        ])
        routed = replay.changed_routing(row)
        self.assertNotIn("summary", row["raw"])
        alternate, _ = replay.current_classification(routed, {})
        for key in replay.FIELDS:
            self.assertEqual(prediction[key], alternate[key])

    def test_export_has_no_prediction_or_formula(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "review.csv"
            rows = {1: {"id": 1, "title": "=2+2", "article_hash": "a", "tone": "negative"}}
            export(rows, path)
            with path.open(encoding="utf-8-sig", newline="") as stream:
                row = next(csv.DictReader(stream))
            self.assertEqual(row["제목"], "'=2+2")
            self.assertEqual(row["논조 정답"], "")
            self.assertFalse(grade(self.predictions, [row])["passed"])
            with self.assertRaises(FileExistsError):
                export(rows, path)

    def test_first_pass_rejects_prior_articles_overrides_and_changed_predictions(self):
        old = {1: dict(article_hash="old", title="기존 기사", link="old", report_date="2026-12-09")}
        row = dict(article_hash="a", title="신규 기사", link="new", report_date="2026-12-10")
        item = dict(self.predictions[1], manual=False, feedback_matched=False, source_sha256=input_fingerprint(row))
        first = first_pass_cohort(old, {2: row}, {2: item})
        self.assertNotEqual(first, first_pass_cohort(old, {2: row}, {2: dict(item, predicted={})}))
        for change in (dict(link="old#copy"), dict(source="매체", title="기존기사 - 매체"),
                       dict(report_date="2026-12-09"), dict(raw={"_feedback_applied": True})):
            with self.subTest(change=change), self.assertRaises(ValueError):
                altered = dict(row, **change)
                first_pass_cohort(old, {2: altered}, {2: dict(item, source_sha256=input_fingerprint(altered))})
        for flag in ("manual", "feedback_matched"):
            with self.assertRaises(ValueError):
                first_pass_cohort(old, {2: row}, {2: dict(item, **{flag: True})})
        kept, manifest = first_pass_cohort(old, {3: row, 2: row}, {2: item, 3: item})
        self.assertEqual(list(kept), [2])
        self.assertEqual(manifest["excluded"], {"overlap": 1})
        for broken in (dict(item, manual=None), dict(item, article_hash="different")):
            with self.assertRaises(ValueError):
                first_pass_cohort(old, {2: row}, {2: broken})

    def test_new_collection_requires_actual_time_and_unseen_identity(self):
        def article(i, when="2026-12-10T02:00:00+00:00", **changes):
            return {**dict(article_hash=str(i), title=f"제목{i}", link=f"link{i}",
                           report_date="2026-12-10", created_at=when), **changes}

        prior = {1: article(1, report_date="2026-12-09")}
        rows = {3: article(3, "2026-12-10T01:49:57Z"), 4: article(4, link="link2#copy"),
                5: article(5, raw={"_duplicate_of": 1}), 6: article(6), 7: article(7, title="제목3")}
        def select(cutoff, batches):
            preds = {i: dict(article_hash=r["article_hash"], manual=False, feedback_matched=False,
                             source_sha256=input_fingerprint(r)) for i, r in rows.items()}
            return first_pass_cohort(prior, rows, preds, collected_after=cutoff, seen_batches=batches)

        batches = [{2: article(2)}]
        cutoff = "2026-12-10T10:49:57+09:00"
        kept, manifest = select(cutoff, batches)
        self.assertEqual(list(kept), [6])
        self.assertEqual(manifest["excluded"], {"before_collection_cutoff": 1, "overlap": 2, "duplicate": 1})
        self.assertNotEqual(manifest, select(cutoff, [{2: article(2, source="changed")}])[1])
        for invalid in ("2026-12-10T11:00:00", "", None):
            with self.assertRaises(ValueError):
                rows[6]["created_at"] = invalid
                select(cutoff, batches)

    def test_late_manual_and_old_copies_cannot_make_an_earlier_alias_blind(self):
        old = {1: dict(article_hash="old", title="기존 기사", link="old", report_date="2026-12-09")}
        row = dict(article_hash="a", title="새 보도", link="new", report_date="2026-12-10")
        for change in (dict(report_date="2026-12-09"), dict(raw={"_feedback_applied": True})):
            rows = {2: row, 3: dict(row, article_hash="b", link="copy", **change),
                    4: dict(row, article_hash="c", title="다른 기사", link="next")}
            predictions = {i: dict(article_hash=r["article_hash"], manual=False, feedback_matched=False,
                                   source_sha256=input_fingerprint(r)) for i, r in rows.items()}
            cohort, manifest = first_pass_cohort(old, rows, predictions)
            self.assertEqual(list(cohort), [4])
            self.assertEqual(manifest["excluded"]["overlap"], 1)

    def test_same_link_and_hash_cannot_mask_different_evidence_at_first_export(self):
        old = {1: dict(article_hash="old", title="기존 기사", link="old", report_date="2026-12-09")}
        row = dict(id=2, article_hash="a", title="신규 기사", source="보험저널", link="https://example.invalid/news/2",
                   report_date="2026-12-10", raw={"description": "보험료 인상 계획 발표"})
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "page-1.jsonl"
            path.write_text(json.dumps(row), encoding="utf-8")
            _, decisions = replay.replay_page(path)
        item = decisions[0]
        self.assertEqual(item["source_sha256"], input_fingerprint(row))
        self.assertEqual(first_pass_cohort(old, {2: row}, {2: item})[0], {2: row})
        for change in (dict(title="정정 기사"), dict(raw={"description": "인상 계획 철회"})):
            with self.assertRaisesRegex(ValueError, "changed source input"):
                first_pass_cohort(old, {2: dict(row, **change)}, {2: item})
        item.pop("source_sha256")
        with self.assertRaisesRegex(ValueError, "missing"):
            first_pass_cohort(old, {2: row}, {2: item})

    def test_zero_mismatch_gate_cannot_hide_an_alert_or_a_skipped_check(self):
        predictions, reviews = {}, []
        for i in range(300):
            alert = i < 5
            article = dict(self.predictions[1]["predicted"], alert_eligible=alert,
                           tone="negative" if alert else "caution", negative_target="own" if alert else "")
            predictions[i] = dict(article_hash=str(i), predicted=article, has_evidence=alert,
                                  routing_differences=[], pipeline_differences=[])
            reviews.append({**self.row, "기사 해시": str(i), "ID": str(i),
                            "논조 정답": "부정" if alert else "주의", "부정 경보 정답": "예" if alert else "아니오"})
        def check():
            return release_gate(predictions, grade(predictions, reviews))

        self.assertTrue(check()["passed"])
        for i in range(3):
            reviews[10 + i]["논조 정답"] = "중립"
            self.assertEqual(check()["failures"], ["classification_mismatch"])
        self.assertFalse(grade(predictions, reviews)["passed"])
        reviews[13]["논조 정답"] = "중립"
        self.assertIn("classification_mismatch", check()["failures"])
        reviews[13]["논조 정답"] = ""
        self.assertIn("incomplete_review", check()["failures"])
        self.assertNotIn("classification_mismatch", check()["failures"])
        for row in reviews[10:14]:
            row["논조 정답"] = "주의"
        for index, label in ((0, "아니오"), (5, "예")):
            previous = reviews[index]["부정 경보 정답"]
            reviews[index]["부정 경보 정답"] = label
            self.assertIn("alert_mismatch", check()["failures"])
            reviews[index]["부정 경보 정답"] = previous
        predictions[0]["has_evidence"] = False
        predictions[1].pop("routing_differences")
        predictions[2]["pipeline_differences"] = ["watch.alert_eligible"]
        self.assertCountEqual(check()["failures"],
                              ["unsupported_alert", "routing_differences", "pipeline_differences"])
        predictions.pop(0)
        reviews.pop(0)
        self.assertCountEqual(check()["failures"], ["sample_below_300", "insufficient_alert_coverage",
                                                    "routing_differences", "pipeline_differences"])

    def test_cli_blind_review_cannot_regrade_a_changed_replay(self):
        with tempfile.TemporaryDirectory() as folder:
            prior, current = Path(folder) / "prior", Path(folder) / "current"
            prior.mkdir()
            current.mkdir()
            for key, snapshot in enumerate((prior, current), 1):
                article = dict(id=key, article_hash=str(key), title=f"제목 {key}",
                               link=f"https://example.invalid/{key}", report_date=f"2026-12-0{key}")
                (snapshot / "page-1.jsonl").write_text(json.dumps(article), encoding="utf-8")
            decisions, review = current / "run.jsonl", current / "review.csv"
            item = dict(self.predictions[1], id=2, article_hash="2", manual=False, feedback_matched=False,
                        source_sha256=input_fingerprint(article))
            decisions.write_text(json.dumps(item), encoding="utf-8")
            args = ["review", str(current), str(decisions), "--expected-rows", "1",
                    "--first-pass-after", str(prior)]
            with patch("sys.argv", args + ["--export", str(review)]), redirect_stdout(io.StringIO()):
                main()
            with patch("sys.argv", args + ["--reviewed", str(review)]):
                output = io.StringIO()
                with redirect_stdout(output), self.assertRaises(SystemExit) as blocked:
                    main()
                self.assertEqual(blocked.exception.code, 1)
                self.assertIsNone(json.loads(output.getvalue())["full_accuracy"])
                item["predicted"]["tone"] = "neutral"
                decisions.write_text(json.dumps(item), encoding="utf-8")
                with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as changed:
                    main()
                self.assertEqual(changed.exception.code, 2)
