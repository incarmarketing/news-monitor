import tempfile
import unittest
import os
from datetime import date
from pathlib import Path
from unittest.mock import patch

import archiver
import monthly_briefing
import period_edition as edition
import period_report
import publish_report
import supabase_store
import weekly_briefing


START, END = date(2026, 12, 7), date(2026, 12, 13)


def windows(a=START, b=END, value=2):
    return [{"date": day, "window": {"slot": slot}, "articles": [],
             "metrics": {"total_after_cluster": value, "by_category": {"own": 1}, "own_negative": 0}}
            for day, slot in sorted(edition.expected_slots(a, b))]


class PeriodEditionTests(unittest.TestCase):
    def test_calendar_boundaries_and_partial_preview(self):
        a, b = edition.previous_period("monthly", date(2024, 3, 1))
        self.assertEqual(b, date(2024, 2, 29))
        self.assertEqual(edition.edition_key("monthly", a, b), "2024-02")
        self.assertEqual(edition.previous_period("weekly", date(2027, 1, 4)),
                         (date(2026, 12, 28), date(2027, 1, 3)))
        self.assertEqual(edition.edition_key("weekly", START, START, preview=True), "2026-12-07-to-2026-12-07")
        with self.assertRaises(ValueError):
            edition.edition_key("weekly", START, START)

    def test_missing_window_uses_only_missing_run_snapshot(self):
        rows = windows()[:-1]
        runs = [{"report_date": str(END), "report_slot": slot,
                 "metrics": {"total_after_cluster": 30, "by_category": {"own": 3}, "own_negative": 2}}
                for slot in ("13", "18", "18")]
        with patch.object(archiver, "load_between", return_value=rows), \
                patch.object(supabase_store, "load_report_run_archives", return_value=runs):
            result = edition.load_windows(START, END)
        self.assertEqual(len(result), 21)
        self.assertEqual(edition.counts(archiver.aggregate_metrics(result)), (70, 23, 2))
        self.assertEqual(sum(bool(r.get("counts_only")) for r in result), 1)

    def test_compare_complete_like_periods_only(self):
        previous = windows(*edition.previous_period("weekly", START), value=1)
        rows = windows()
        with patch.object(edition, "load_windows", return_value=previous) as history:
            cover = edition.make_cover("weekly", START, END, rows, archiver.aggregate_metrics(rows))
            self.assertEqual(cover["stats"][0]["change"], "전주 +21건")
            self.assertEqual(cover["stats"][2]["change"], "전주 동일")
            history.return_value = previous[1:]
            cover = edition.make_cover("weekly", START, END, rows, archiver.aggregate_metrics(rows))
            self.assertFalse(any(s["change"] for s in cover["stats"]))
            self.assertIn("자료 불충분", cover["note"])
            rows.pop()
            cover = edition.make_cover("weekly", START, END, rows, archiver.aggregate_metrics(rows))
            self.assertIn("20/21", cover["note"])

    def test_company_first_with_different_events_and_original_links(self):
        rows = windows()
        rows[0]["articles"] = [
            {"title": title, "link": f"https://example.org/news/{index}", "_score": score,
             "_tone": tone, "_category": category, "source": "보험저널"}
            for index, (title, score, tone, category) in enumerate([
                ("금융위, 보험 판매수수료 규제 강화", 100, "caution", "regulation"),
                ("인카금융서비스 12월 브랜드평판 1위", 1, "positive", "own"),
                ("인카금융서비스 공모자금 투자 손실", 5, "negative", "own"),
                ("35억 볼링채널 투자 손실…인카금융서비스", 2, "negative", "own"),
                ("인카금융서비스, 연말 기부 행사 진행", 2, "positive", "own"),
            ])
        ]
        with patch.object(supabase_store, "load_article_consistency_overrides", return_value=[
            {"link": "https://example.org/news/1", "title": "인카금융서비스 12월 브랜드평판 1위 유지",
             "category": "own", "tone": "positive", "article_hash": "reviewed"}
        ]):
            stories = edition.representative_stories(rows)
        self.assertEqual(len(stories), 3)
        self.assertTrue(all(s["own"] for s in stories))
        self.assertTrue(stories[0]["link"].endswith("/2"))
        self.assertNotIn("볼링채널", str(stories))
        self.assertIn("1위 유지", str(stories))

    def test_daily_republish_never_promotes_preview_or_overwrites_sent_detail(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            frozen, public = root / "archives", root / "public"
            self.enterContext(patch.object(publish_report, "PUBLIC_DIR", public))
            self.enterContext(patch.object(publish_report, "PERIOD_DIR", frozen))
            self.enterContext(patch.object(edition, "ARCHIVES", frozen))
            self.enterContext(patch.object(period_report, "LOG_DIR", root))
            self.enterContext(patch.object(period_report, "today_kst", return_value=date(2026, 12, 14)))
            meta = {"id": "weekly-2026-12-07", "start": str(START), "end": str(END), "label": "주간",
                    "summary": "</script><b>test</b>", "stats": [], "stories": [], "note": ""}
            original = '<head></head><main class="sheet">기존 상세 분석</main>'
            target = frozen / "weekly-2026-12-07.html"
            html = edition.save_edition(target, original, meta)
            self.assertNotIn(meta["summary"], html)
            self.assertIn('<main class="sheet">기존 상세 분석</main>', html)
            with self.assertRaises(FileExistsError):
                edition.save_edition(target, original, meta)
            with self.assertRaises(ValueError):
                edition.read_cover(html.replace("기존 상세 분석", "다른 발행본"), target.stem)
            self.assertEqual(period_report.run("weekly_previous"), target)
            (frozen / "weekly-2026-12-14-to-2026-12-14.html").write_text("preview", encoding="utf-8")
            (frozen / "monthly-2026-11.html").write_text("November", encoding="utf-8")
            (frozen / "monthly-2026-10.html").write_text("October", encoding="utf-8")
            for kind in ("weekly", "monthly"):
                publish_report.publish_period_report(kind)
            self.assertEqual((public / "weekly.html").read_text(encoding="utf-8"), html)
            self.assertEqual((public / "weekly/2026-12-07.html").read_bytes(), target.read_bytes())
            self.assertEqual((public / "monthly.html").read_text(encoding="utf-8"), "November")
            self.assertEqual((public / "monthly/2026-10.html").read_text(encoding="utf-8"), "October")


class WeeklyBriefingTests(unittest.TestCase):
    @staticmethod
    def article(day, title, tone="negative", category="own", **overrides):
        return {"_date": f"2026-12-{day:02d} 13", "link": f"https://example.org/article/{day}",
                "title": title, "_tone": tone, "_category": category, "source": "보험저널", **overrides}

    def test_comparison_includes_unchanged_and_zero_without_false_direction(self):
        self.assertIn("29건에서 22건으로 줄었지만", weekly_briefing.comparison(22, 3, (845, 29, 1)))
        self.assertEqual(weekly_briefing.comparison(1, 0, (0, 1, 0)),
                         "당사 언급은 전주와 같은 1건이며, 당사 부정 보도는 전주와 같은 0건입니다.")
        self.assertNotIn("전주", weekly_briefing.comparison(0, 0, None))
        self.assertIn("2건에서 0건으로 줄었습니다", weekly_briefing.comparison(0, 0, (9, 5, 2)))

    def test_topic_timeline_uses_distinct_direct_articles_and_actual_amounts(self):
        first = self.article(8, "인카금융서비스 공모자금 23억 원 볼링채널 투자")
        rows = [first, first, self.article(9, "인카금융서비스 공모자금 볼링 채널 23억 투자"),
                self.article(10, "인카금융서비스 대표 친인척 회사 41억 무담보 차입·공모자금 투자 손실"),
                self.article(11, "타사 공모자금 손실", category="industry"),
                self.article(12, "공모자금 사용", negative_target="other"),
                self.article(13, "공모자금", _ai_context={"own_role": "incidental"})]
        result = weekly_briefing.build(rows, (20, 3, 3))
        self.assertEqual(len(result["groups"][0]["articles"]), 3)
        notes = " ".join(result["highlights"])
        for expected in ("12월 8~10일", "3일 연속", "23억 원", "41억 원", "3건 모두"):
            self.assertIn(expected, notes)
        self.assertIn("공모자금", result["checks"][0])

    def test_nonconsecutive_and_distinct_subjects_are_not_a_single_event(self):
        rows = [self.article(8, "인카금융서비스 공모자금 투자"),
                self.article(10, "인카금융서비스 공모자금 운용"),
                self.article(11, "인카금융서비스 모집질서 과징금", keyword="공모자금")]
        result = weekly_briefing.build(rows, (10, 3, 3))
        notes = " ".join(result["highlights"])
        self.assertNotIn("연속", notes)
        self.assertNotIn("모두", notes)
        self.assertIn("3건 중 2건", notes)
        self.assertIn("과징금", notes)
        self.assertEqual(len(result["checks"]), 2)

    def test_brand_rank_must_belong_to_company_not_another_rank_or_search_term(self):
        rows = [self.article(7, "인카금융서비스, 12월 GA 브랜드평판 1위", "positive"),
                self.article(8, "독립 보험대리점 브랜드평판 1위 인카금융서비스, 2위 타사", "positive")]
        result = weekly_briefing.build(rows, (12, 2, 0))
        self.assertIn("GA 브랜드평판 1위", result["highlights"][0])
        self.assertNotIn("공모자금", str(result))
        for other in ("타사 1위, 인카금융서비스 2위", "인카금융서비스 11위"):
            rows[1]["title"] = "GA 브랜드평판 " + other
            self.assertNotIn("1위", weekly_briefing.build(rows, (12, 2, 0))["highlights"][0])

    def test_counts_only_or_no_direct_articles_never_invent_an_event(self):
        result = weekly_briefing.build([], (10, 2, 1))
        self.assertIn("원문", result["checks"][0])
        self.assertEqual(result["groups"], [])
        self.assertEqual(weekly_briefing.build([], (0, 0, 0))["checks"], [])

    def test_issued_weekly_is_based_on_all_slots_with_no_ai_and_safe_evidence(self):
        rows = windows()
        rows[0]["metrics"]["own_negative"] = 1
        rows[0]["articles"] = [
            self.article(7, "주간 보험 뉴스", "neutral", "industry", _score=50,
                         link=f"https://example.org/industry/{i}") for i in range(801)
        ] + [self.article(7, "인카금융서비스 새 쟁점 <script>위험</script>", _score=0)]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.enterContext(patch.dict(os.environ, CI="1"))
            self.enterContext(patch.object(period_report, "LOG_DIR", root))
            self.enterContext(patch.object(edition, "ARCHIVES", root))
            self.enterContext(patch.object(period_report, "today_kst", return_value=date(2026, 12, 14)))
            self.enterContext(patch.object(edition, "load_windows", side_effect=[rows, windows(*edition.previous_period("weekly", START))]))
            self.enterContext(patch.object(edition, "representative_stories", return_value=[]))
            self.enterContext(patch.object(period_report, "generate_ai_report", side_effect=AssertionError("No external summary")))
            period_report.run("weekly_previous")
            path = root / "weekly-2026-12-07.html"
            document = path.read_text(encoding="utf-8")
            cover, _ = edition.read_cover(document, path.stem)
            self.assertIn("차주 확인 사항", edition.caption(cover, include_stories=True))
            self.assertIn("0건에서 1건으로 늘었습니다", cover["summary"])
            for expected in ("금주 핵심 동향", "전주 대비 기사량", "차주 확인 사항", "새 쟁점", "&lt;script&gt;"):
                self.assertIn(expected, document)
            for obsolete in ("종합 판독 메모", "분석 전환율", "최대 노출일", "나머지는 업계", "<script>위험"):
                self.assertNotIn(obsolete, document)


class MonthlyBriefingTests(unittest.TestCase):
    start, end = date(2026, 11, 1), date(2026, 11, 30)

    @staticmethod
    def article(day, title, **overrides):
        return {"_date": day, "link": f"https://example.org/news/{day}", "title": title,
                "_category": "own", "_tone": "negative", "source": "보험저널", **overrides}

    def test_week_buckets_cover_both_partial_weeks_without_leaking_other_months(self):
        rows = windows(self.start, self.end)
        rows[6]["metrics"].update(own_negative=1, risk_level="HIGH")
        weeks = monthly_briefing.weekly_totals(archiver.aggregate_metrics(rows)["daily_volume"])
        self.assertEqual([w["label"] for w in weeks], ["1", "2~8", "9~15", "16~22", "23~29", "30"])
        self.assertEqual(sum(w["analyzed"] for w in weeks), 180)
        self.assertEqual(sum(w["own"] for w in weeks), 90)
        self.assertEqual((weeks[1]["risk"], weeks[1]["own_negative"]), ("HIGH", 1))
        self.assertEqual(weeks[0]["risk"], "LOW")

    def test_topic_comparison_requires_matching_headlines_not_only_run_counts(self):
        current = [self.article("2026-11-05", "인카금융서비스 기관경고"),
                   self.article("2026-11-06", "타사 과징금", _category="industry"),
                   self.article("2026-11-07", "타사 기관경고", negative_target="other")]
        previous = [{"date": "2026-10-01", "metrics": {"own_negative": 1, "by_category": {"own": 1}},
                     "articles": [], "counts_only": True}]
        result = monthly_briefing.build(current, (6, 1, 1), previous)
        self.assertNotIn("0건에서", str(result))
        self.assertIn("1건 중 1건은 제재", result["highlights"][0])
        previous[0]["metrics"]["own_negative"] = 0
        result = monthly_briefing.build(current, (6, 1, 1), previous)
        self.assertIn("0건에서 1건으로", result["highlights"][0])
        result = monthly_briefing.build(current + current, (6, 2, 2), previous)
        self.assertNotIn("0건에서", str(result))
        self.assertIn("원문", result["checks"][0])
        self.assertEqual(len(result["groups"][0]["articles"]), 1)

    def test_partial_preview_and_missing_previous_month_do_not_compare(self):
        rows = windows(self.start, self.end)
        older = windows(*edition.previous_period("monthly", self.start))
        with patch.object(edition, "load_windows", return_value=older[:-1]) as history:
            preview = edition.make_cover("monthly", self.start, self.end, rows, archiver.aggregate_metrics(rows),
                                         preview=True)
            history.assert_not_called()
            self.assertNotIn("전월", preview["summary"])
            cover = edition.make_cover("monthly", self.start, self.end, rows, archiver.aggregate_metrics(rows))
            self.assertTrue(all(s["previous"] is None and not s["change"] for s in cover["stats"]))
            self.assertIn("전월 비교 자료 불충분", cover["note"])
        self.assertEqual(weekly_briefing.comparison(2, 0, (20, 2, 0), previous_label="전월"),
                         "당사 언급은 전월과 같은 2건이며, 당사 부정 보도는 전월과 같은 0건입니다.")

    def test_monthly_report_comparison_evidence_and_telegram_without_external_summary(self):
        rows = windows(self.start, self.end)
        older = windows(*edition.previous_period("monthly", self.start))
        for row in rows + older:
            row["metrics"]["by_category"]["own"] = 0
        for row, title in [(rows[12], "인카금융서비스 기관경고"), (rows[72], "인카금융서비스 영업정지 가능성…GA 과징금 ..."),
                           (older[3], "인카금융서비스 제재"), (older[9], "인카금융서비스 국감 증인 출석"),
                           (older[12], "인카금융서비스 국정감사 후속 보도")]:
            row["metrics"].update(own_negative=1, by_category={"own": 1})
            row["articles"].append(self.article(row["date"], title, _score=1))
        rows[0]["articles"] = [
            self.article("2026-11-01", "보험 산업 동향", _category="industry", _tone="neutral",
                         link=f"https://example.org/other/{n}", _score=50) for n in range(801)]
        stories = [{**rows[72]["articles"][0], "title": "인카금융서비스 영업정지 가능성…GA 과징금 개정안"}]
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.enterContext(patch.dict(os.environ, CI="1"))
            self.enterContext(patch.object(period_report, "LOG_DIR", root))
            self.enterContext(patch.object(edition, "ARCHIVES", root))
            self.enterContext(patch.object(period_report, "today_kst", return_value=date(2026, 12, 1)))
            self.enterContext(patch.object(edition, "load_windows", side_effect=[rows, older]))
            self.enterContext(patch.object(edition, "representative_stories", return_value=stories))
            self.enterContext(patch.object(period_report, "generate_ai_report", side_effect=AssertionError("No AI")))
            period_report.run("monthly_previous")
            path = root / "monthly-2026-11.html"
            html = path.read_text(encoding="utf-8")
            cover, _ = edition.read_cover(html, path.stem)
            caption = edition.caption(cover, include_stories=True)
            for text in ("전월 3건에서 2건", "제재 관련 기사는 1건에서 2건", "다음 달 확인 사항: GA 과징금 개정안"):
                self.assertIn(text, caption)
            self.assertEqual([s["previous"] for s in cover["stats"]], [186, 3, 3])
            for text in ("이달 주요 이슈", "전월 대비 기사량", "전월에 2건이었던 국정감사", "11월 5일에는 기관경고",
                         "25일에는 과징금 개정안", "https://example.org/news/2026-10-05", "주별 기사량", "30일"):
                self.assertIn(text, html)
            for text in ("차주 확인", "전주 대비", "종합 판독 메모", "최근 최대 12일", "분석 전환율"):
                self.assertNotIn(text, html)


if __name__ == "__main__":
    unittest.main()
