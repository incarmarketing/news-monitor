"""Regular editions: fixed boundaries, delayed publications and bounded precomputation."""

import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

import requests

import ai_briefing
import analyzer
import archiver
import dashboard_builder as dashboard
import news_collector as collector
import publish_report
import report_window
import run_once
import supabase_store as store


NOON = datetime(2026, 12, 10, 13, tzinfo=report_window.KST)


def window(end):
    with patch.dict(os.environ, {"REPORT_SLOT": end.strftime("%H")}):
        return report_window.current_window(end)


def article(stamp, number=1):
    return {
        "title": f"인카금융서비스, 보험설계사 교육 지원 확대 계획 발표 {number}",
        "source": "보험저널", "keyword": "인카금융서비스", "keyword_category": "own",
        "link": f"https://www.insjournal.co.kr/news/articleView.html?idxno={number}",
        "pub_date": stamp.isoformat(), "discovered_at": (stamp + timedelta(minutes=5)).isoformat(),
    }


class DailyCoverageTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(archiver, "ARCHIVE_DIR", Path(directory)))
        self.enterContext(patch.object(store, "is_enabled", return_value=False))
        self.enterContext(patch.object(collector, "fetch_article_html", side_effect=AssertionError("unexpected fetch")))

    def record(self, end, observed, ranked):
        with (patch.object(archiver, "today_kst", return_value=end.date()),
              patch.object(archiver.report_window, "current_window", return_value=window(end))):
            path = archiver.save_daily(ranked, "", {}, observed=observed)
        return json.loads(path.read_text(encoding="utf-8"))

    def test_all_boundaries_belong_to_exactly_one_edition(self):
        for hour, length in [(8, 5), (13, 5), (18, 14)]:
            edge = NOON.replace(hour=hour)
            rows = [article(edge + timedelta(seconds=delta), delta) for delta in (-1, 0, 1)]
            earlier = collector.reconcile_daily_articles(rows, window(edge), [])
            later = collector.reconcile_daily_articles(rows, window(edge + timedelta(hours=length)), [])
            self.assertEqual(earlier, rows[:1])
            self.assertEqual(later, rows[1:])
            self.assertTrue(all("_late_publication" not in row for row in earlier + later))
        self.assertTrue(collector.apply_collection_window_filter([article(NOON)], {**window(NOON), "slot": "live"}))

    def test_late_search_reclaims_once_but_never_replays_lower_ranked_or_aliases(self):
        stamp = NOON - timedelta(minutes=2)
        original, below_cut, delayed = [article(stamp, n) for n in (1, 2, 3)]
        original["articleAliases"] = [{"link": "https://news.google.com/rss/articles/original"}]
        data = self.record(NOON, [original, below_cut], [original])
        self.assertNotIn(below_cut["title"], json.dumps(data, ensure_ascii=False))
        self.assertTrue(archiver.collection_keys(below_cut).issubset(data["collection_keys"]))
        portal = {**original, "link": "https://news.google.com/rss/articles/alias"}
        same_source = {**original, "link": original["link"] + "&utm_source=news", "title": "제목 변경"}
        second_outlet = {**original, "source": "보험매일", "link": "https://www.fins.co.kr/news/2", "articleAliases": []}
        end = NOON.replace(hour=18)
        result = collector.reconcile_daily_articles(
            [portal, same_source, below_cut, delayed, second_outlet], window(end), [])
        self.assertEqual(result, [delayed, second_outlet])
        self.assertEqual(delayed["_late_publication"], "12.10 12:58")
        view = ai_briefing.edition_story_view(delayed)
        # The late stamp is a badge next to the headline, never part of the headline text.
        self.assertEqual(view["late"], "12.10 12:58")
        self.assertNotIn("추가 확인", view["title"])
        self.record(end, result, result)
        self.assertEqual(collector.reconcile_daily_articles(result, window(end + timedelta(hours=14)), []), [])

    def test_first_deployment_requires_first_seen_evidence_and_enforces_24h_limit(self):
        end = NOON.replace(hour=18)
        missed = article(NOON - timedelta(minutes=2))
        old = article(end - timedelta(hours=24, seconds=1), 2)
        old["discovered_at"] = NOON.isoformat()
        known = article(NOON - timedelta(hours=2), 3)
        future = article(NOON - timedelta(minutes=3), 4)
        future["discovered_at"] = end.isoformat()
        result = collector.reconcile_daily_articles([known], window(end), [missed, old, known, future])
        self.assertEqual([a["link"] for a in result], [missed["link"]])
        self.assertEqual(result[0]["discovered_at"], missed["discovered_at"])

    def test_fresh_search_and_stored_copy_use_original_timestamp(self):
        end = NOON.replace(hour=18)
        fresh = article(NOON + timedelta(minutes=1))
        watched = {**fresh, "source_published_at": (NOON - timedelta(minutes=2)).isoformat()}
        result = collector.reconcile_daily_articles([fresh.copy()], window(end), [watched])
        self.assertEqual(len(result), 1)
        self.assertEqual(datetime.fromisoformat(result[0]["pub_date"]), datetime.fromisoformat(watched["source_published_at"]))
        self.assertEqual(result[0]["_late_publication"], "12.10 12:58")
        watched["source_published_at"] = (NOON - timedelta(days=5)).isoformat()
        self.assertEqual(collector.reconcile_daily_articles([fresh.copy()], window(end), [watched]), [])

    def test_morning_rejects_reindexed_originals_but_keeps_genuine_late_hits(self):
        end = NOON.replace(day=21, hour=8)
        cases = [
            ("전자신문", "인카금융서비스, 심두섭 각자대표 선임…영업 추진·관리 조직 분리",
             "https://www.etnews.com/20261201000427", "2026-12-01T17:02:00+09:00", "2026-12-20T13:16:30+09:00"),
            ("머니투데이", "뱅크샐러드, '3000명' 토스인슈 설계사 키운 영업총괄 영입",
             "https://www.mt.co.kr/finance/2026/12/19/2026121714063948319",
             "2026-12-19T07:10:00+09:00", "2026-12-20T19:00:25+09:00"),
        ]
        originals, feeds = [], []
        for i, (source, title, url, published, feed) in enumerate(cases):
            originals.append(dict(source=source, title=title, link=url, pub_date=published, discovered_at=published))
            feeds.append({**article(end), "title": f"{title} - {source}", "source": source, "pub_date": feed,
                          "portal": "google", "link": f"https://news.google.com/rss/articles/{i}",
                          "discovered_at": "2026-12-20T23:03:26+09:00"})
        late = {**feeds[0], "title": "인카금융서비스, 심두섭 각자대표 선임 후 첫 회의 개최 - 전자신문",
                "link": "https://news.google.com/rss/articles/new"}
        with (patch.object(store, "is_enabled", return_value=True),
              patch.object(store, "resolve_stored_article_aliases", side_effect=lambda rows: rows),
              patch.object(store, "request", return_value=Mock(json=lambda: originals)) as get):
            result = collector.reconcile_daily_articles([feeds[1]], window(end), [feeds[0], late])
        self.assertEqual([row["link"] for row in result], [late["link"]])
        self.assertEqual(result[0]["_late_publication"], "12.20 13:16")
        self.assertEqual(get.call_count, 1)
        self.assertIn("alert_identity=in.", get.call_args.args[1])

    def test_registered_portal_cannot_refresh_an_old_publisher_record(self):
        old = {**article(NOON - timedelta(days=19)), "_portal_link": "https://news.google.com/rss/articles/old"}
        current = {**article(NOON - timedelta(hours=24), 2), "_portal_link": "https://news.google.com/rss/articles/current"}
        with patch.object(store, "resolve_stored_article_aliases", return_value=[old, current]):
            kept = collector.resolve_collected_articles([article(NOON)], not_before=NOON - timedelta(hours=24))
        self.assertEqual(kept, [current])

    def test_replay_check_preserves_other_outlets_updates_and_uncertain_history(self):
        title = "인카금융서비스, 보험설계사 교육 지원 사업 전국 지점 확대 계획 발표"
        original = {**article(NOON - timedelta(days=10)), "title": title}
        feed = {**article(NOON), "title": title, "link": "https://news.google.com/rss/articles/late"}
        other = article(NOON - timedelta(days=5), number=2)
        with patch.object(store, "load_publisher_history", return_value=[original]):
            self.assertEqual(collector.resolve_collected_articles([feed.copy()]), [])
        for changes, history in [
            ({"source": "다른신문"}, [original]),
            ({"title": feed["title"] + " 후속"}, [original]),
            ({"_original_pub_date": NOON.isoformat()}, [original]),
            ({"_original_url": other["link"]}, [original]),
            ({}, [original, {**other, "title": original["title"]}]),
            ({}, [{**original, "discovered_at": NOON.isoformat()}]),
            ({}, [{**original, "link": "https://news.google.com/rss/articles/old"}]),
            ({}, [original] * 100),
        ]:
            row = {**feed, **changes}
            with (self.subTest(changes=changes, count=len(history)),
                  patch.object(store, "is_enabled", return_value=True),
                  patch.object(store, "resolve_stored_article_aliases", return_value=[row]),
                  patch.object(store, "request", return_value=Mock(json=lambda: history))):
                self.assertEqual(collector.resolve_collected_articles([row]), [row])

    def test_replay_check_skips_ambiguous_titles_and_fails_open_on_timeout(self):
        feed = {**article(NOON), "title": "인카금융서비스, 보험설계사 교육 지원 사업 전국 지점 확대 계획 발표",
                "link": "https://news.google.com/rss/articles/late"}
        with (patch.object(store, "is_enabled", return_value=True),
              patch.object(store, "resolve_stored_article_aliases", side_effect=lambda rows: rows),
              patch.object(store, "request", side_effect=requests.Timeout) as get):
            for title in ("보험업계 동향", feed["title"] + "...", "[속보] " + feed["title"], "② " + feed["title"]):
                row = {**feed, "title": title}
                self.assertEqual(collector.resolve_collected_articles([row]), [row])
            get.assert_not_called()
            self.assertEqual(collector.resolve_collected_articles([feed]), [feed])
            self.assertEqual(get.call_count, 1)

    def test_confirmed_late_insurance_lending_result_not_an_own_or_bank_story(self):
        delayed = article(NOON - timedelta(seconds=97))
        delayed.update(title="보험권 11월 가계대출 2000억원으로 둔화…당국, 은행 고위험 주담대 위험가중치 최대 4배 상향 - 보험저널",
                       keyword="인카금융", portal="google", discovered_at="2026-12-10T15:01:10+09:00")
        bank = {**delayed, "title": "은행 가계대출 2000억원 증가 - 보험저널", "link": "https://example.org/2"}
        with patch.object(collector, "ENABLE_TRADE_PRESS_SOURCES", True):
            result = collector.reconcile_daily_articles([], window(NOON.replace(hour=18)), [bank, delayed])
        self.assertEqual(len(result), 1)
        self.assertFalse(analyzer.is_own_article(result[0]))
        self.assertEqual((analyzer.categorize(result[0]), analyzer.analyze_tone(result[0])), ("industry", "neutral"))
        self.assertTrue(analyzer.is_non_business_noise(bank))

    def test_morning_includes_evening_straggler_and_midnight(self):
        end = NOON.replace(hour=18)
        morning = window(end + timedelta(hours=14))
        delayed = article(end - timedelta(seconds=10))
        midnight = article(end + timedelta(hours=6), 2)
        rows = collector.reconcile_daily_articles([midnight], morning, [delayed])
        self.assertEqual([a.get("_late_publication") for a in rows], [None, "12.10 17:59"])

    def test_recheck_trade_headlines_without_promoting_passive_market_lists(self):
        ga = article(NOON - timedelta(minutes=1))
        ga.update(title="[11월 GA 생보사 실적 M/S] NH농협생명, 판매 비중 상위 3사", keyword="보험", portal="trade_press")
        market = article(NOON - timedelta(minutes=1), 2)
        market.update(title="[리스트] MVP 상위 20선…종목 분석", description="8 인카금융서비스 10,670원 ▼1.5%",
                      source="아이투자", portal="naver")
        with patch.object(collector, "ENABLE_TRADE_PRESS_SOURCES", True):
            articles = collector.reconcile_daily_articles([], window(NOON.replace(hour=18)), [ga, market])
        self.assertEqual([r["link"] for r in articles], [ga["link"]])
        self.assertEqual(articles[0]["keyword_category"], "industry")

    def test_lookup_timeout_preserves_ordinary_search(self):
        with patch.object(store, "load_daily_observations", side_effect=requests.Timeout):
            seen = collector._daily_observations(window(NOON))
        row = article(NOON - timedelta(seconds=30))
        self.assertEqual(collector.reconcile_daily_articles([row], window(NOON), seen), [row])


class PrebuildTests(unittest.TestCase):
    def test_daily_publication_overlaps_work_and_requires_both_results(self):
        events = []
        with (tempfile.TemporaryDirectory() as directory,
              patch.dict(os.environ, {"DAILY_DELIVERY_SLOT": "13"}),
              patch.object(publish_report, "PUBLIC_DIR", Path(directory)),
              patch.object(publish_report, "REPORTS_DIR", Path(directory) / "reports"),
              patch.object(publish_report, "publish_assets"),
              patch.object(publish_report, "repair_daily_notification_history") as repair,
              patch.object(publish_report, "ProcessPoolExecutor") as pool,
              patch.object(publish_report, "_publish_reports", side_effect=lambda: events.append("report"))):
            job = Mock()
            job.result.side_effect = lambda: events.append("join")
            submit = pool.return_value.__enter__.return_value.submit
            submit.side_effect = lambda fn: events.append(fn.__name__) or job
            publish_report.publish()
            self.assertEqual(events, ["_build_dashboard", "report", "join"])
            repair.assert_not_called()
            job.result.side_effect = RuntimeError("broken dashboard")
            with self.assertRaisesRegex(RuntimeError, "broken dashboard"):
                publish_report.publish()

    def test_early_primary_without_watchdog_waits_even_on_press_failure(self):
        start = NOON - timedelta(minutes=5)
        events = []
        with (patch.dict(os.environ, {"REPORT_SLOT": "13"}, clear=True),
              patch.object(run_once, "datetime") as clock,
              patch.object(run_once, "prepare_press_cache", side_effect=TimeoutError),
              patch.object(run_once, "prebuild", return_value=5),
              patch.object(run_once.schedule_guard, "github_output"),
              patch.object(run_once.time, "sleep", side_effect=lambda delay: events.append(delay)),
              patch.object(run_once, "finalize", side_effect=lambda cache: events.append(cache))):
            clock.now.side_effect = [start, start, NOON]
            run_once.main()
        self.assertEqual(events, [300, {}])

    def test_late_primary_and_live_collection_do_not_wait(self):
        with (patch.dict(os.environ, {"REPORT_SLOT": "13"}, clear=True),
              patch.object(run_once, "datetime") as clock,
              patch.object(run_once, "prebuild") as prebuild,
              patch.object(run_once, "finalize") as finalize):
            clock.now.return_value = NOON + timedelta(minutes=16)
            run_once.main()
            finalize.assert_called_once_with({})
            os.environ["REPORT_SLOT"] = "live"
            run_once.main()
            finalize.assert_called_with()
            prebuild.assert_not_called()

    def test_only_transient_prebuild_read_errors_are_retried(self):
        with (tempfile.TemporaryDirectory() as directory,
              patch.object(publish_report, "REPORTS_DIR", Path(directory)),
              patch.object(publish_report, "publish_all_daily_slots") as build,
              patch.object(publish_report.time, "sleep") as sleep,
              patch.object(store, "load_article_consistency_overrides") as load):
            load.side_effect = [requests.HTTPError(response=Mock(status_code=503)), []]
            publish_report.prepare_history()
            sleep.assert_called_once_with(1)
            build.assert_called_once()
            load.side_effect = requests.HTTPError(response=Mock(status_code=401))
            with self.assertRaises(requests.HTTPError):
                publish_report.prepare_history()
            self.assertEqual(load.call_count, 3)

    def test_dashboard_timeout_does_not_discard_complete_archive(self):
        with (patch.dict(os.environ, {"RUNNER_TEMP": "temp", "GITHUB_RUN_ID": "123"}),
              patch.object(run_once, "datetime") as clock,
              patch.object(publish_report, "prepare_history", return_value=99),
              patch.object(run_once.subprocess, "run", side_effect=run_once.subprocess.TimeoutExpired("test", 10)) as run):
            clock.now.return_value = NOON - timedelta(minutes=10)
            self.assertEqual(run_once.prebuild(NOON), 99)
            self.assertEqual(run.call_args.kwargs["timeout"], 570)
            clock.now.return_value = NOON - timedelta(minutes=1)
            self.assertEqual(run_once.prebuild(NOON), 99)
            run.assert_called_once()

    def test_warming_never_writes_and_keeps_both_recent_days_live(self):
        response = Mock()
        response.json.return_value = [{"title": "과거 기사"}]
        with (patch.object(store, "is_enabled", return_value=True),
              patch.object(store, "request", return_value=response) as request,
              patch.object(store, "save_own_media_relations") as save):
            store.load_dashboard_articles(before_date="2026-12-09")
            save.assert_not_called()
            self.assertEqual(request.call_args.args[0], "GET")
            self.assertIn("report_date=lt.2026-12-09", request.call_args.args[1])
            response.headers = {"Content-Range": "0-0/31"}
            response.json.return_value = [{"updated_at": "2026-12-01T00:00:00Z"}]
            self.assertEqual(store.dashboard_history_version("2026-12-09"), (31, "2026-12-01T00:00:00Z"))

    def test_cached_dashboard_matches_full_build_and_invalidates_on_correction(self):
        past = {**article(NOON - timedelta(days=3)), "article_hash": "a", "report_date": "2026-12-07"}
        today = {**article(NOON, 2), "article_hash": "b", "report_date": "2026-12-10"}
        with (tempfile.TemporaryDirectory() as directory,
              patch.dict(os.environ, {"RUNNER_TEMP": directory, "GITHUB_RUN_ID": "100"}),
              patch.object(dashboard, "_history_cutoff", return_value="2026-12-09"),
              patch.object(dashboard.publisher_identity, "ALIASES", {}),
              patch.object(dashboard, "load_dashboard_aliases", return_value=[]),
              patch.object(store, "is_enabled", return_value=True),
              patch.object(store, "save_own_media_relations") as save,
              patch.object(store, "load_classification_feedback_index", return_value={}) as feedback,
              patch.object(store, "dashboard_history_version", return_value=(1, "v1")) as version,
              patch.object(store, "load_dashboard_articles") as load):
            load.return_value = [today, past]
            expected = dashboard.load_supabase_articles()
            self.assertEqual(len(expected), 2)
            load.return_value = [past]
            dashboard.prepare_dashboard_history()
            save.assert_not_called()
            load.return_value = [today]
            self.assertEqual(dashboard.load_supabase_articles(), expected)
            self.assertEqual(load.call_args.kwargs["start_date"], "2026-12-09")
            load.return_value = [today, past]
            version.return_value = (1, "v2")
            self.assertEqual(dashboard.load_supabase_articles(), expected)
            self.assertEqual(load.call_args.kwargs["start_date"], "")
            version.return_value = (1, "v1")
            feedback.return_value = {"unrelated": {"corrected_category": "industry"}}
            self.assertEqual(dashboard.load_supabase_articles(), expected)
            self.assertEqual(load.call_args.kwargs["start_date"], "")
