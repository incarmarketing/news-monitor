from __future__ import annotations

import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

import negative_watch
import requests
import supabase_store


class WatchRecoveryTests(unittest.TestCase):
    def test_total_failure_is_not_a_completed_checkpoint_and_partial_keeps_articles(self):
        failed = Mock(side_effect=requests.ReadTimeout())
        with patch.object(negative_watch.time, "sleep"):
            scan = negative_watch.WatchCoverage()
            for source in ("Naver", "Google"):
                self.assertEqual(scan.search(source, failed, "인카금융서비스"), [])
            self.assertEqual(scan.result("no new negative article")[0], "failed")
            self.assertEqual(scan.search("Google", Mock(return_value=[{"id":1}]), "인카금융"), [{"id":1}])
            status, msg = scan.result("no new negative article")
            self.assertEqual(status, "partial")
            self.assertNotIn("no new negative", msg)
            recovered = negative_watch.WatchCoverage()
            transient = Mock(side_effect=[requests.ReadTimeout(), []])
            self.assertEqual(recovered.search("Google", transient, "인카금융"), [])
            self.assertEqual(transient.call_count, 2)
            self.assertEqual(recovered.result("empty")[0], "success")

    def test_watch_run_fails_closed_on_critical_database_timeout(self):
        with patch.dict(os.environ, {"NEGATIVE_WATCH_REQUIRE_DB_LOG": "true"}), \
                patch.object(supabase_store, "is_enabled", return_value=True), \
                patch.object(supabase_store.time, "sleep"), \
                patch.object(supabase_store, "request", side_effect=requests.ReadTimeout()) as request:
            with self.assertRaises(requests.ReadTimeout):
                supabase_store.load_recent_negative_articles(10)
            self.assertEqual(request.call_count, 2)
            self.assertIn("_duplicate_of=is.null", request.call_args.args[1])
            with self.assertRaises(requests.ReadTimeout):
                supabase_store.load_article_observation_index([{"title":"보험사 제재"}])
            with self.assertRaises(requests.ReadTimeout):
                supabase_store.load_classification_feedback_index()

    def test_all_failed_requests_log_a_failure_not_a_success(self):
        watch = negative_watch
        with patch.dict(os.environ, {"NEGATIVE_WATCH_ALWAYS_ON":"true"}, clear=True), \
                patch.object(watch, "load_dotenv"), patch.object(watch.time, "sleep"), \
                patch.object(watch.news_collector, "configure_context_rules_from_supabase"), \
                patch.object(watch.news_collector, "fetch_naver_news", side_effect=requests.ReadTimeout()), \
                patch.object(watch.news_collector, "fetch_google_news", side_effect=requests.ReadTimeout()), \
                patch.object(watch.news_collector, "fetch_own_press_search_news", return_value=[]), \
                patch.object(watch, "finish_watch_run") as finish, patch.object(watch, "save_state"), \
                patch.object(watch, "stage_telegram_candidates") as stage:
            with self.assertRaises(SystemExit):
                watch.main()
            self.assertEqual(finish.call_args.kwargs["status"], "failed")
            stage.assert_not_called()

    def test_google_suffix_and_verified_alias_receipts_block_duplicate_alert(self):
        direct = {"title":"인카금융서비스 보험모집 위반 지적", "source":"녹색경제신문",
                  "link":"https://www.greened.kr/news/articleView.html?idxno=12345"}
        copy = {**direct, "title":direct["title"]+" - 녹색경제신문", "link":"https://news.google.com/rss/articles/copy"}
        self.assertEqual(negative_watch.article_key(copy), negative_watch.article_key(direct))
        direct["articleAliases"] = [{"link":copy["link"]}]
        with patch.object(negative_watch, "notification_already_sent", return_value=False), \
                patch.object(negative_watch, "negative_alert_link_already_sent", side_effect=lambda link, channel: link == copy["link"]):
            self.assertFalse(negative_watch.filter_unsent_negative_articles([direct], set()))

    def test_future_feed_rejected_without_original_timestamp(self):
        now = datetime.now(timezone.utc)
        future = {"title":"test", "pub_date": (now + timedelta(days=2)).isoformat()}
        with patch.object(negative_watch, "original_publish_date", return_value=None):
            self.assertEqual(negative_watch.filter_stale_negative_reexposures([future], now=now), [])
        self.assertEqual(future["_excluded_reason"], "feed_timestamp_is_in_the_future")


class NegativeWatchRefreshTests(unittest.TestCase):
    def test_default_refresh_skips_clean_runs(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(
                negative_watch.dashboard_refresh_due(
                    "2026-06-15T21:00:00+09:00",
                    negative_count=0,
                    new_negative_count=0,
                    status="success",
                )
            )

    def test_on_alert_refresh_skips_clean_runs(self) -> None:
        with patch.dict(os.environ, {"NEGATIVE_WATCH_DASHBOARD_REFRESH": "on_alert"}, clear=False):
            self.assertFalse(
                negative_watch.dashboard_refresh_due(
                    "2026-06-15T21:00:00+09:00",
                    negative_count=0,
                    new_negative_count=0,
                    status="success",
                )
            )

    def test_on_alert_refresh_runs_for_new_negative(self) -> None:
        with patch.dict(os.environ, {"NEGATIVE_WATCH_DASHBOARD_REFRESH": "on_alert"}, clear=False):
            self.assertTrue(
                negative_watch.dashboard_refresh_due(
                    "2026-06-15T21:00:00+09:00",
                    negative_count=1,
                    new_negative_count=1,
                    status="alert_sent",
                )
            )


class NegativeWatchDelayedExposureTests(unittest.TestCase):
    def test_restored_headline_reuses_successful_alert_for_same_article_link(self) -> None:
        article = {"title": "인카금융서비스 공모자금 사용처 불투명", "link": "https://example.com/article?id=23"}
        with patch.object(negative_watch, "notification_already_sent", return_value=False), patch.object(
            negative_watch, "negative_alert_link_already_sent", return_value=True
        ) as by_link:
            self.assertTrue(negative_watch.notification_already_sent_for_article(article))
            by_link.assert_called_once_with(article["link"], channel="telegram")

    def test_risk_query_window_defaults_to_24_hours(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(negative_watch.risk_query_minutes_back(10), 1440)

    def test_risk_query_window_never_smaller_than_base_window(self) -> None:
        with patch.dict(os.environ, {"NEGATIVE_WATCH_RISK_QUERY_MINUTES": "60"}, clear=True):
            self.assertEqual(negative_watch.risk_query_minutes_back(120), 120)

    def test_specific_risk_query_article_is_marked_for_wide_window(self) -> None:
        article = {
            "keyword_query": "인카금융서비스 과제 직면",
            "portal": "naver",
        }

        self.assertTrue(negative_watch.is_own_risk_query_article(article))

    def test_company_name_query_article_is_marked_for_wide_window(self) -> None:
        article = {
            "keyword_query": "인카금융서비스",
            "portal": "naver",
        }

        self.assertTrue(negative_watch.is_own_risk_query_article(article))

    def test_alert_identity_is_stable_when_portal_link_changes(self) -> None:
        first = {
            "title": "[인카금융스캔들] 불법 사채놀이까지 - wikyung.com",
            "link": "https://news.google.com/rss/articles/first",
        }
        second = {
            "title": "[인카금융스캔들] 불법 사채놀이까지 - wikyung.com",
            "link": "https://news.google.com/rss/articles/second",
        }

        self.assertEqual(negative_watch.article_key(first), negative_watch.article_key(second))

    def test_old_original_is_rejected_even_with_recent_rss_timestamp(self) -> None:
        now = datetime(2026, 8, 12, 10, 0, tzinfo=timezone.utc)
        article = {
            "title": "[인카금융스캔들] 불법 사채놀이까지",
            "link": "https://news.google.com/rss/articles/reexposed",
            "pub_date": "Wed, 12 Aug 2026 09:50:00 +0000",
        }
        with patch.object(
            negative_watch,
            "original_publish_date",
            return_value=now - timedelta(days=60),
        ):
            filtered = negative_watch.filter_stale_negative_reexposures(
                [article], max_age_minutes=1440, now=now
            )

        self.assertEqual(filtered, [])
        self.assertTrue(article["_stale_reexposure"])
        self.assertEqual(
            article["_excluded_reason"],
            "original_article_older_than_negative_watch_window",
        )

    def test_recent_original_remains_eligible(self) -> None:
        now = datetime(2026, 8, 12, 10, 0, tzinfo=timezone.utc)
        article = {"title": "인카금융서비스 신규 리스크 기사", "link": "https://example.com/current"}
        with patch.object(
            negative_watch,
            "original_publish_date",
            return_value=now - timedelta(hours=2),
        ):
            filtered = negative_watch.filter_stale_negative_reexposures(
                [article], max_age_minutes=1440, now=now
            )

        self.assertEqual(filtered, [article])

    def test_old_first_discovery_rejects_reexposure_when_source_date_is_unavailable(self) -> None:
        now = datetime(2026, 8, 12, 10, 0, tzinfo=timezone.utc)
        article = {
            "title": "[인카금융스캔들] 불법 사채놀이까지",
            "link": "https://news.google.com/rss/articles/new-wrapper",
            "pub_date": "Wed, 12 Aug 2026 09:50:00 +0000",
        }
        observation = {
            negative_watch.article_alert_identity(article): {
                "discovered_at": (now - timedelta(days=60)).isoformat(),
                "pub_date": (now - timedelta(days=60)).isoformat(),
            }
        }
        with patch.object(negative_watch, "original_publish_date", return_value=None):
            filtered = negative_watch.filter_stale_negative_reexposures(
                [article], max_age_minutes=1440, now=now, observations=observation
            )

        self.assertEqual(filtered, [])
        self.assertEqual(
            article["_excluded_reason"],
            "article_previously_discovered_outside_alert_window",
        )
        self.assertFalse(article["_alert_freshness"]["eligible"])

    def test_old_feed_timestamp_is_rejected_when_source_date_is_unavailable(self) -> None:
        now = datetime(2026, 8, 12, 10, 0, tzinfo=timezone.utc)
        article = {
            "title": "인카금융서비스 과거 제재 기사",
            "link": "https://example.com/old",
            "pub_date": (now - timedelta(days=3)).isoformat(),
        }
        with patch.object(negative_watch, "original_publish_date", return_value=None):
            filtered = negative_watch.filter_stale_negative_reexposures(
                [article], max_age_minutes=1440, now=now
            )

        self.assertEqual(filtered, [])
        self.assertEqual(article["_excluded_reason"], "feed_article_older_than_negative_watch_window")

    def test_recent_feed_with_new_identity_remains_eligible_without_source_date(self) -> None:
        now = datetime(2026, 8, 12, 10, 0, tzinfo=timezone.utc)
        article = {
            "title": "인카금융서비스 신규 제재 기사",
            "link": "https://example.com/new",
            "pub_date": (now - timedelta(minutes=5)).isoformat(),
        }
        with patch.object(negative_watch, "original_publish_date", return_value=None):
            filtered = negative_watch.filter_stale_negative_reexposures(
                [article], max_age_minutes=1440, now=now
            )

        self.assertEqual(filtered, [article])
        self.assertTrue(article["_alert_freshness"]["eligible"])

class NegativeWatchPersistenceTests(unittest.TestCase):
    def test_recent_db_alert_preserves_classification_contract(self) -> None:
        row = {
            "article_hash": "alert-hash",
            "title": "인카금융서비스 전직 설계사 보험사기 제재",
            "link": "https://example.com/alert",
            "category": "own",
            "tone": "negative",
            "own_mentioned": True,
            "negative_target": "own",
            "classification_ruleset_version": "classification-contract-v2:test",
            "document_type": "risk_event",
            "own_role": "primary",
            "risk_event_type": "fraud",
            "alert_eligible": True,
            "classification_decision_path": {"decision": "alert"},
            "raw": {"_ai_context": {"provider": "legacy-cache"}},
        }
        with (
            patch.object(negative_watch, "load_recent_negative_articles", return_value=[row]),
            patch.object(
                negative_watch.classification_normalizer,
                "normalize_articles",
                side_effect=lambda articles: articles,
            ),
        ):
            articles = negative_watch.collect_recent_db_negatives(10)

        self.assertEqual(len(articles), 1)
        context = articles[0]["_ai_context"]
        self.assertTrue(context["alert_eligible"])
        self.assertEqual(context["document_type"], "risk_event")
        self.assertEqual(context["own_role"], "primary")
        self.assertEqual(context["risk_event_type"], "fraud")
        self.assertEqual(context["provider"], "")

    def test_company_name_search_uses_max_naver_display_window(self) -> None:
        with (
            patch.object(negative_watch.analyzer, "OWN_NAMES", ["인카금융서비스"]),
            patch.object(negative_watch.news_collector, "fetch_naver_news", return_value=[]) as naver,
            patch.object(negative_watch.news_collector, "fetch_google_news", return_value=[]),
            patch.object(negative_watch.news_collector, "fetch_own_press_search_news", return_value=[]),
            patch.object(negative_watch.news_collector, "deduplicate", side_effect=lambda rows: rows),
            patch.object(negative_watch.news_collector, "apply_exclude_filter", side_effect=lambda rows: rows),
            patch.object(negative_watch.news_collector, "apply_recency_filter", side_effect=lambda rows, _hours: rows),
            patch.dict(os.environ, {"NEGATIVE_WATCH_OWN_QUERY_LIMIT": "100"}, clear=False),
        ):
            negative_watch.collect_recent_company_news(10)

        naver.assert_any_call(
            "인카금융서비스",
            keyword="인카금융서비스",
            keyword_category="own",
            display_count=100,
            raise_on_error=True,
        )

    def test_risk_watch_enriches_sensitive_bodies_before_classification(self) -> None:
        article = {
            "title": "대형 GA 전직 설계사 무더기 제재",
            "description": "보험사기 연루 설계사가 적발됐다.",
            "keyword_query": "인카금융서비스",
            "keyword_category": "own",
            "pub_date": datetime.now(timezone.utc).isoformat(),
        }
        with (
            patch.object(negative_watch.analyzer, "OWN_NAMES", ["인카금융서비스"]),
            patch.object(negative_watch.news_collector, "fetch_naver_news", return_value=[article]),
            patch.object(negative_watch.news_collector, "fetch_google_news", return_value=[]),
            patch.object(negative_watch.news_collector, "fetch_own_press_search_news", return_value=[]),
            patch.object(negative_watch.news_collector, "deduplicate", side_effect=lambda rows: rows),
            patch.object(negative_watch.news_collector, "apply_exclude_filter", side_effect=lambda rows: rows),
            patch.object(negative_watch.news_collector, "apply_recency_filter", side_effect=lambda rows, _hours: rows),
            patch.object(negative_watch.news_collector, "enrich_sensitive_article_bodies") as enrich,
        ):
            negative_watch.collect_recent_company_news(10)

        enrich.assert_called_once()
        self.assertIn(article, enrich.call_args.args[0])

    def test_watch_discovered_company_articles_are_persisted_without_alert(self) -> None:
        article = {
            "title": "인카금융서비스, 상반기 마지막 달 호실적 마감",
            "link": "https://example.com/own-positive",
            "keyword": "인카금융서비스",
            "keyword_category": "own",
            "_category": "own",
            "_tone": "positive",
        }
        with patch.object(negative_watch, "save_dashboard_articles") as save:
            count = negative_watch.persist_watch_articles(
                [article],
                {"risk_level": "LOW"},
                "2026-07-20T09:10:00+09:00",
                10,
            )

        self.assertEqual(count, 1)
        self.assertEqual(article["_discovered_at"], "2026-07-20T09:10:00+09:00")
        save.assert_called_once()
        self.assertEqual(save.call_args.kwargs["report_date"], "2026-07-20")
        self.assertEqual(save.call_args.kwargs["window"]["slot"], "watch")

    def test_routine_ga_market_share_article_never_enters_negative_alerts(self) -> None:
        article = {
            "title": "푸본현대생명 6월 GA 생보실적 M/S… 글로벌금융 1위 굳히기",
            "description": (
                "인카금융서비스는 점유율 11.4%로 두 계단 상승해 3위를 기록했다."
            ),
            "source": "보험저널",
            "keyword": "인카금융서비스",
            "keyword_category": "own",
            "_category": "own",
            "_tone": "negative",
            "_ai_context": {
                "category": "own",
                "tone": "negative",
                "own_mentioned": True,
                "negative_target": "own",
                "evidence": "과거 오분류 캐시",
            },
        }

        negatives, _metrics = negative_watch.find_negative_articles([article])

        self.assertEqual(negatives, [])
        self.assertEqual(article["_category"], "industry")
        self.assertEqual(article["_tone"], "neutral")

    def test_insjournal_monthly_market_share_series_never_alerts(self) -> None:
        titles = [
            "동양생명 6월 GA 생보실적 M/S… 영진에셋 22.6%로 1위 탈환, 상위 3개사 44.4% 점유",
            "푸본현대생명 6월 GA 생보실적 M/S… 글로벌금융 1위 굳히기, 메가인포에셋 2위",
            "메트라이프생명 6월 GA 생보실적 M/S… 상위 3사 점유율 30.4%, 뉴니케 2위",
            "IM라이프 6월 GA 생보실적 M/S… 에이플러스 선두 수성 속 아너스금융 탑5 진입",
            "KDB생명 6월 GA 생보실적 M/S… 지에이코리아 제친 사랑모아, 상위권 판도 요동",
            "DB생명 6월 GA 생보실적 M/S… 스카이블루에셋 36.4%",
        ]
        for title in titles:
            with self.subTest(title=title):
                article = {
                    "title": title,
                    "description": (
                        "월간 GA 채널별 판매실적과 시장점유율을 비교한 통계 기사이며 "
                        "인카금융서비스 순위와 점유율도 표에 함께 기재됐다."
                    ),
                    "source": "보험저널",
                    "keyword": "인카금융서비스",
                    "keyword_category": "own",
                    "_category": "own",
                    "_tone": "negative",
                    "_ai_context": {
                        "category": "own",
                        "tone": "negative",
                        "own_mentioned": True,
                        "negative_target": "own",
                        "provider": "legacy-cache",
                    },
                }

                negatives, _metrics = negative_watch.find_negative_articles([article])

                self.assertEqual(negatives, [])
                self.assertEqual(article["_category"], "industry")
                self.assertEqual(article["_tone"], "neutral")
                self.assertFalse(article["alert_eligible"])
                self.assertEqual(article["document_type"], "routine_statistics")


if __name__ == "__main__":
    unittest.main()
