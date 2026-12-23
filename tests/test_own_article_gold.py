"""당사 기사 정답 세트(2026-11-22~12-22 보고서 기사). 규칙을 바꿀 때마다 전부 다시 판정한다.

사용자가 분류를 정정하면 tests/fixtures/own_article_gold.json에 그 기사를 추가한다.
category "!own"은 당사 기사로 분류되면 안 된다는 뜻이다.
"""
import json
import unittest
from pathlib import Path
from unittest import mock

import analyzer
import news_collector
from tools.audit_classification_drift import current_classification

FIXTURES = Path(__file__).parent / "fixtures"
GOLD = json.loads((FIXTURES / "own_article_gold.json").read_text(encoding="utf-8"))
RULES = json.loads((FIXTURES / "production_context_rules.json").read_text(encoding="utf-8"))


def classify(title, description="", body=None, date="2026-12-22"):
    raw = {"description": description}
    if body:
        raw.update(body=body, content=body)
    row = {"id": 1, "article_hash": "gold", "title": title, "source": "테스트", "keyword": "인카금융",
           "link": "https://example.invalid/a", "report_date": date, "pub_date": f"{date}T09:00:00+09:00", "raw": raw}
    return current_classification(row, {})[0]


class OwnArticleGoldTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        analyzer.configure_context_rules(RULES)

    @classmethod
    def tearDownClass(cls):
        analyzer.configure_context_rules([])

    def test_every_reviewed_company_story_keeps_its_answer(self):
        wrong = []
        for item in GOLD:
            got = classify(item["title"], item["description"], date=item["date"])
            category_ok = (got["category"] == "own") == (item["category"] == "own")
            if not category_ok or got["tone"] != item["tone"] or bool(got["alert_eligible"]) != item["alert"]:
                wrong.append(f"{got['category']}/{got['tone']}/{got['alert_eligible']} != "
                             f"{item['category']}/{item['tone']}/{item['alert']}: {item['title'][:60]}")
        self.assertEqual(wrong, [])

    def test_body_only_company_risk_figure_is_found_but_sales_figure_is_not(self):
        body = ("GA 업계의 회계 기준을 짚어 본다.\n인카금융서비스의 대손상각비는 2분기 5억원에서 3분기 56억원으로 뛰었다.\n"
                "수수료 규율이 필요하다.")
        result = classify("[칼럼] 보험회계의 이상과 현실", "GA 업계의 회계 기준을 짚어 본다.", body)
        self.assertEqual((result["category"], result["tone"], result["alert_eligible"]), ("own", "caution", False))
        body = ("업계의 부담이 커진다는 우려가 나온다.\n인카금융서비스는 2만5000명의 설계사를 두고 있다.\n"
                "보험사의 손실 위험도 커졌다.")
        self.assertNotEqual(classify("보험업계 내년 전망", "업계의 부담이 커진다는 우려가 나온다.", body)["category"], "own")

    def test_insurer_and_agency_breach_is_caution_but_prevention_is_not(self):
        self.assertEqual(classify("글로벌금융판매, API 공격으로 주민번호·계좌 유출 정황")["tone"], "caution")
        self.assertEqual(classify("한화생명, 고객정보 유출 예방 캠페인")["tone"], "neutral")

    def test_pending_sanction_mood_is_caution_and_real_sanction_alerts(self):
        mood = classify("인카금융서비스 발 GA 제재 전운…정상영업 설계사 피해 최소화 한목소리")
        self.assertEqual((mood["tone"], mood["alert_eligible"]), ("caution", False))
        real = classify("금감원, 인카금융서비스에 과태료 53억 부과", "금융위원회는 인카금융서비스에 과태료 53억원을 부과했다.")
        self.assertEqual((real["tone"], real["alert_eligible"]), ("negative", True))

    def test_reading_the_body_does_not_change_the_tone_of_a_company_announcement(self):
        # 2026-12-23: 같은 사내강사 보도자료 5건이 본문의 '1200%룰' 유무로 긍정·주의로 갈렸다.
        policy = "이번 선발은 1200%룰 확대 적용과 판매수수료 개편에 대응하기 위한 것이다.\n금융당국의 내부통제 강화 요구도 커졌다."
        own_check = "인카금융서비스는 완전판매와 유지율 등 영업지표를 체계적으로 점검하고 불완전판매 예방에 힘쓸 계획이다."
        for item in GOLD:
            if "사내강사" in item["description"] or "조직개편" in item["title"]:
                body = item["description"] + "\n" + policy + "\n" + own_check
                self.assertEqual(classify(item["title"], item["description"], body)["tone"], item["tone"], item["title"])

    def test_body_that_names_a_company_risk_is_still_caution(self):
        lead = "인카금융서비스가 신인 교육 과정을 개편했다."
        for risk in ("금융감독원은 인카금융서비스의 내부통제가 미흡하다고 지적했다.",
                     "인카금융서비스는 3분기 정착지원금으로 119억원을 지급했다."):
            self.assertEqual(classify("인카금융서비스, 신인 교육 과정 개편", lead, lead + "\n" + risk)["tone"], "caution", risk)


class OwnBodyCollectionTests(unittest.TestCase):
    BODY = "인카금융서비스의 대손상각비가 3분기 56억원으로 뛰었다. " * 8

    def collect(self, articles, **env):
        html = f'<html><body><div id="article-view-content-div">{self.BODY}</div></body></html>'
        with mock.patch.object(news_collector, "fetch_article_html",
                               side_effect=lambda link, timeout=6: (html, link)) as fetch, \
                mock.patch.dict("os.environ", {k: str(v) for k, v in env.items()}):
            news_collector.enrich_sensitive_article_bodies(articles)
        return [call.args[0] for call in fetch.call_args_list]

    def test_company_story_without_a_risk_word_is_read(self):
        # The preview never names the company; only its own search query returned the story.
        article = {"title": "[칼럼] 보험회계의 이상과 현실", "description": "회계 기준을 짚어 본다.",
                   "keyword": "인카금융", "link": "https://a.invalid/1"}
        self.collect([article])
        self.assertEqual(article["_body_status"], "read")
        self.assertIn("대손상각비", article["body"])

    def test_unrelated_story_is_not_fetched(self):
        article = {"title": "보험료 인상 전망", "description": "내년 보험료", "keyword": "보험", "link": "https://a.invalid/2"}
        self.assertEqual(self.collect([article]), [])
        self.assertNotIn("_body_status", article)

    def test_risk_candidates_are_read_before_plain_company_stories(self):
        plain = {"title": "인카금융서비스 신인 교육", "description": "", "keyword": "인카금융", "link": "https://a.invalid/plain"}
        risk = {"title": "인카금융서비스 내부통제 제재", "description": "", "keyword": "인카금융", "link": "https://a.invalid/risk"}
        self.assertEqual(self.collect([plain, risk])[0], risk["link"])

    def test_time_budget_skips_only_plain_company_stories(self):
        plain = {"title": "인카금융서비스 신인 교육", "description": "", "keyword": "인카금융", "link": "https://a.invalid/plain"}
        risk = {"title": "인카금융서비스 내부통제 제재", "description": "", "keyword": "인카금융", "link": "https://a.invalid/risk"}
        self.assertEqual(self.collect([plain, risk], ARTICLE_BODY_OWN_BUDGET_SECONDS=-1), [risk["link"]])
        self.assertEqual(plain["_body_status"], "skipped_time_budget")

    def test_blocked_publisher_is_marked_unread(self):
        article = {"title": "인카금융서비스 신인 교육", "description": "", "keyword": "인카금융", "link": "https://a.invalid/3"}
        with mock.patch.object(news_collector, "fetch_article_html", return_value=("", "")):
            news_collector.enrich_sensitive_article_bodies([article])
        self.assertEqual(article["_body_status"], "unavailable")


if __name__ == "__main__":
    unittest.main()
