import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import dashboard_builder


class DashboardOperationsSnapshotTests(unittest.TestCase):
    def test_reviewed_issuer_classifications_survive_static_rebuild(self):
        source = dict(source="보험저널", report_date="2026-11-25", category="industry",
                      tone="neutral", review_decision="source_review")
        articles = [
            dict(source, article_hash="stocks", title="[25일 보험주 마감시황] 코스피 폭락에도 보험 관련 14종목 중 8개 상승"),
            dict(source, article_hash="comparison", title="초대형 GA 설계사 규모 톱5, 인당 수수료 순위는 딴판"),
            dict(source, article_hash="breach", title="한화생명·삼성화재 정보유출…교보생명 과태료", tone="caution"),
        ]
        built = dashboard_builder._dashboard_rows(articles)
        self.assertEqual([(r["id"], r["category"], r["tone"]) for r in built],
                         [(r["article_hash"], r["category"], r["tone"]) for r in articles])
        self.assertTrue(all("review_decision" not in row for row in built))
        with patch("dashboard_builder.analyzer.is_non_business_noise", return_value=True):
            self.assertFalse(dashboard_builder._dashboard_rows([dict(articles[0], review_decision="unreviewed")]))

    def test_only_verified_headline_evidence_survives_both_public_snapshots(self):
        row = dict(article_hash="archived", source="보험저널", title="인카금융서비스, 법위반 지적",
                   category="own", tone="negative", own_mentioned=True, negative_target="own",
                   review_decision="archived_direct_negative", alert_eligible=False)
        for evidence in ("인카금융서비스, 법위반 지적", "private note", ""):
            article = dict(row, classification_evidence=evidence)
            [built] = dashboard_builder._dashboard_rows([article])
            [core] = dashboard_builder.build_public_core_article_snapshot({}, [article])["articles"]
            for published in (built, core):
                self.assertEqual(published.get("classification_evidence"), evidence if evidence == row["title"] else None)
                self.assertNotIn("private note", json.dumps(published))

    def test_export_verified_google_link_but_not_arbitrary_alias_data(self):
        import hashlib
        url = "https://news.google.com/rss/articles/example?oc=5"
        alias = {"articleHash": hashlib.sha256(url.encode()).hexdigest(), "link": url}
        row = {"link": "https://publisher.example/news/9", "articleAliases": [
            {**alias, "note":"private"}, {**alias, "articleHash":"wrong"}, {**alias,"link":"https://example.com/"}]}
        self.assertEqual(dashboard_builder._publisher_alias_fields(row), {"articleAliases":[alias]})

    def test_merged_publisher_keeps_legacy_link_when_only_canonical_row_is_loaded(self) -> None:
        link = "https://www.fins.co.kr/news/articleView.html?idxno=110948"
        alias = {"articleHash": "watch-copy", "link": link.replace("https:", "http:")}
        article = {
            "article_hash": "scheduled-copy", "report_date": "2026-12-14", "report_slot": "13",
            "title": "피델리티는 현대해상, 머스트는 인카금융…보험株 주목하는 기관들",
            "source": "보험매일", "link": link, "category": "own", "tone": "caution",
            "own_mentioned": True, "articleAliases": [
                {**alias, "memo": "private"}, alias,
                {"articleHash": "other", "link": link.replace("110948", "110949")},
            ],
        }
        with patch("dashboard_builder.supabase_store.load_classification_feedback_index", return_value={}):
            archived = dashboard_builder.build_archive_articles([{"date": "2026-12-14", "articles": [dict(article)]}])
        stored = dashboard_builder._dashboard_rows([article])
        for rows in (stored, archived, [article]):
            [item] = dashboard_builder.build_public_core_article_snapshot({}, rows)["articles"]
            self.assertEqual(item["link"], link)
            self.assertEqual(item["articleAliases"], [alias])
        self.assertEqual(stored[0]["articleAliases"], [alias])
        self.assertEqual(archived[0]["articleAliases"], [alias])

    def test_public_snapshot_replaces_old_charity_labels_with_current_db_classification(self) -> None:
        identity = {
            "article_hash": "charity-article", "report_date": "2026-12-07",
            "title": "GA, ‘연말을 이웃과 더 따뜻하게’",
            "link": "https://www.insweek.co.kr/news/articleView.html?idxno=73258",
            "source": "보험신보", "pub_date": "2026-12-07T00:00:00+09:00",
            "summary": "인카금융서비스가 취약계층 후원과 사회공헌활동을 이어가고 있다.",
        }
        current = dict(identity, category="own", tone="positive", own_mentioned=True)
        old = dict(identity, category="other", tone="neutral", own_mentioned=True)
        with (patch("dashboard_builder.supabase_store.load_dashboard_articles", return_value=[current]),
              patch("dashboard_builder.supabase_store.apply_classification_feedback_to_articles"),
              patch("dashboard_builder.public_core_article_cutoff", return_value="2026-12-07")):
            articles = dashboard_builder.build_public_core_articles([{"date": "2026-12-07", "articles": [old]}])
        snapshot = dashboard_builder.build_public_core_article_snapshot({"articles": [old]}, articles)
        self.assertEqual(len(snapshot["articles"]), 1)
        article = snapshot["articles"][0]
        self.assertEqual((article["category"], article["tone"]), ("own", "positive"))
        self.assertTrue(article["own_mentioned"])
        self.assertEqual(snapshot["articles_refresh_status"], "ok")

    def test_public_watch_messages_keep_status_signal_without_private_details(self) -> None:
        runs = [
            {"status": "failed", "message": "request failed: private provider response"},
            {"status": "failed", "message": "no_new_negative_articles; private provider response"},
            {"status": "empty", "message": "신규 부정 기사가 없습니다. internal data"},
        ]
        snapshot = dashboard_builder.build_public_operations_snapshot([], runs, [], [])
        self.assertEqual([row["status"] for row in snapshot["watch_runs"]], ["failed", "failed", "empty"])
        self.assertEqual([row["message"] for row in snapshot["watch_runs"]], ["", "no_new_negative_articles", "no_new_negative_articles"])
        self.assertNotIn("private", json.dumps(snapshot))

    def test_snapshot_keeps_only_operational_ledgers(self) -> None:
        notifications = [{"id": 1, "status": "success", "body": "private body", "error": "private error"}]
        watch_runs = [{"run_key": "watch-1", "status": "success"}]
        report_runs = [{
            "run_key": "2026-08-20-08",
            "report_slot": "08",
            "metrics": {
                "total_collected": 12,
                "total_after_cluster": 10,
                "by_category": {"own": 2, "industry": 8},
                "by_tone": {"neutral": 9, "caution": 1},
                "private_summary": "must not be public",
            },
        }]
        job_runs = [{"run_key": "daily_report:2026-08-20:08", "status": "success", "error": "private error"}]

        snapshot = dashboard_builder.build_public_operations_snapshot(
            notifications,
            watch_runs,
            report_runs,
            job_runs,
        )

        self.assertIn("generated_at", snapshot)
        self.assertEqual(snapshot["notifications"], [{"id": 1, "status": "success"}])
        self.assertEqual(snapshot["watch_runs"], watch_runs)
        self.assertEqual(snapshot["report_runs"], [{
            "run_key": "2026-08-20-08",
            "report_slot": "08",
            "dashboard_metrics": {
                "total_collected": 12,
                "total_after_cluster": 10,
                "by_category": {"own": 2, "industry": 8},
                "by_tone": {"neutral": 9, "caution": 1},
            },
        }])
        self.assertNotIn("private_summary", snapshot["report_runs"][0]["dashboard_metrics"])
        self.assertEqual(snapshot["job_runs"], [{"run_key": "daily_report:2026-08-20:08", "status": "success"}])
        self.assertNotIn("articles", snapshot)
        self.assertNotIn("body", snapshot["notifications"][0])
        self.assertNotIn("error", snapshot["job_runs"][0])

    def test_core_article_snapshot_exposes_only_safe_fields(self) -> None:
        existing = {"generated_at": "2026-08-24T08:00:00+09:00", "notifications": []}
        articles = [{
            "id": "article-1",
            "date": "2026-08-24",
            "title": "보험시장 기사",
            "link": "https://example.com/article-1",
            "source": "테스트뉴스",
            "summary": "공개 가능한 요약",
            "category": "industry",
            "tone": "neutral",
            "raw": {"body": "공개하면 안 되는 원문"},
            "private_note": "공개하면 안 되는 운영 메모",
        }]

        snapshot = dashboard_builder.build_public_core_article_snapshot(
            existing,
            articles,
            generated_at="2026-08-24T08:05:00+09:00",
        )

        self.assertEqual(snapshot["generated_at"], existing["generated_at"])
        self.assertEqual(snapshot["articles_generated_at"], "2026-08-24T08:05:00+09:00")
        self.assertEqual(snapshot["articles_refresh_status"], "ok")
        self.assertEqual(snapshot["articles"][0]["title"], "보험시장 기사")
        self.assertNotIn("raw", snapshot["articles"][0])
        self.assertNotIn("private_note", snapshot["articles"][0])

    def test_empty_refresh_preserves_last_known_articles(self) -> None:
        existing = {"articles": [{"id": "last-good", "title": "마지막 정상 기사"}]}

        snapshot = dashboard_builder.build_public_core_article_snapshot(existing, [])

        self.assertEqual(snapshot["articles"], existing["articles"])
        self.assertEqual(snapshot["articles_refresh_status"], "preserved")

    def test_operations_refresh_keeps_last_known_article_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            target = Path(temp_dir) / "operations.json"
            target.write_text(
                json.dumps(
                    {
                        "articles": [{"id": "last-good", "title": "마지막 정상 기사"}],
                        "articles_generated_at": "2026-08-24T08:00:00+09:00",
                        "article_lookback_days": 14,
                        "articles_refresh_status": "ok",
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            dashboard_builder.write_public_operations_snapshot([], [], [], [], target)
            snapshot = json.loads(target.read_text(encoding="utf-8"))

            self.assertEqual(snapshot["articles"][0]["id"], "last-good")
            self.assertEqual(snapshot["articles_generated_at"], "2026-08-24T08:00:00+09:00")
            self.assertEqual(snapshot["articles_refresh_status"], "ok")


if __name__ == "__main__":
    unittest.main()
