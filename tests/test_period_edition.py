import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import archiver
import period_edition as edition
import period_report
import publish_report
import supabase_store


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


if __name__ == "__main__":
    unittest.main()
