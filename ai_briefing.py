"""Generate a compact Korean daily monitoring report and save it as printable HTML."""

from __future__ import annotations

import base64
import html
import json
import os
import re
import smtplib
import sys
from datetime import date, datetime, timedelta, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from functools import lru_cache
from pathlib import Path

import google.generativeai as genai
import issue_events
import publisher_identity
from article_aliases import cached_full_headline, collapse_portal_article_aliases, mark_reposts
from article_quality import is_non_article_result
from dotenv import load_dotenv
from jinja2 import Environment, FileSystemLoader
from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel

import analyzer
import archiver
import classification_normalizer
import config
import gemini_helper
import public_urls
import report_window
import supabase_store

if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

load_dotenv()
console = Console()

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
EMAIL_SENDER = os.getenv("EMAIL_SENDER")
EMAIL_PASSWORD = os.getenv("EMAIL_PASSWORD")
EMAIL_RECIPIENTS = [e.strip() for e in os.getenv("EMAIL_RECIPIENTS", "").split(",") if e.strip()]

if GEMINI_API_KEY:
    genai.configure(api_key=GEMINI_API_KEY)

BASE_DIR = Path(__file__).parent
LOG_DIR = BASE_DIR / "logs"
LOG_DIR.mkdir(exist_ok=True)
KST = timezone(timedelta(hours=9))

CATEGORY_LABELS = {
    "own": "당사",
    "regulation": "규제",
    "competitor": "경쟁",
    "industry": "업계",
    "other": "기타",
}

TONE_LABELS = {
    "negative": "부정",
    "caution": "주의",
    "positive": "긍정",
    "neutral": "중립",
}

# The report labels follow the headline counters: "정책" covers rules, supervision and the
# businesses adapting to them, so "규제" overstated an insurer's own strategy story.
EDITION_CATEGORY_LABELS = {**CATEGORY_LABELS, "regulation": "정책", "competitor": "GA", "industry": "보험"}
# "주의" on a non-company story is shown only when its headline itself carries a risk event;
# otherwise nine of twelve rows were "주의" and the badge stopped meaning anything.
EDITION_RISK_HEADLINE = re.compile(
    r"보험\s*사기|사기|횡령|유출|해킹|제재|과징금|과태료|영업\s*정지|등록\s*취소|위반|적발|검거|구속|기소|"
    r"압수수색|소송|분쟁|피해|민원|논란|의혹|부실|적자|손실|급락|불완전판매|갑질|폭로|징계")
# Topics close enough to read together, but not one report: shown under the first story.
EDITION_TOPIC_ACTIONS = {"fraud", "arrest", "sanction", "admission", "commission-cap", "1200", "installment", "recruiting"}


def run_briefing(articles: list[dict]) -> Path:
    from report_preflight import check_daily_edition

    console.print("\n[cyan]분석 단계: 스코어링 / 카테고리화 / 유사 기사 묶기[/]")
    feedback_index = supabase_store.load_classification_feedback_index()
    supabase_store.apply_classification_feedback_to_articles(articles, feedback_index)
    supabase_store.apply_cached_analysis_to_articles(articles)
    clustered, metrics = analyzer.analyze(articles, top_n=config.TOP_N_FOR_BRIEFING)
    clustered = classification_normalizer.normalize_articles(clustered)
    clustered = [publisher_identity.normalize_article(article) for article in clustered]
    clustered = mark_reposts(check_daily_edition(clustered, report_window.current_window()))
    metrics = classification_normalizer.recompute_metrics(metrics, clustered)
    assign_report_ids(clustered)
    yesterday = archiver.load_yesterday()

    risk_color = {"HIGH": "red", "MEDIUM": "yellow", "LOW": "green"}.get(metrics["risk_level"], "green")
    market_count = metrics["by_category"]["competitor"] + metrics["by_category"]["industry"]
    own_tone = metrics.get("own_by_tone", {})
    console.print(
        f"  수집 {metrics['total_collected']}건 -> 분석 기사 {metrics['total_after_cluster']}건 "
        f"(당사 {metrics['by_category']['own']} "
        f"긍정 {own_tone.get('positive', 0)}·중립 {own_tone.get('neutral', 0)}·부정 {own_tone.get('negative', 0)} / "
        f"경쟁·업계 {market_count} / 리스크 [{risk_color}]{metrics['risk_level']}[/] / "
        f"캐시 {metrics.get('analysis_cache_hits', 0)}·AI {metrics.get('ai_context_reviews', 0)})"
    )

    report = generate_report(clustered, metrics, yesterday)
    console.print(Panel(Markdown(report), title=f"일일 모니터링 보고서 [{metrics['risk_level']}]", border_style="cyan"))

    html_body = build_html_report(report, collapse_portal_article_aliases(clustered), metrics, yesterday)
    send_email(html_body, metrics)

    timestamp = datetime.now(KST).strftime("%Y%m%d_%H%M")
    html_path = LOG_DIR / f"briefing_{timestamp}.html"
    json_path = LOG_DIR / f"articles_{timestamp}.json"
    html_path.write_text(html_body, encoding="utf-8")
    json_path.write_text(json.dumps(clustered, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        window = report_window.current_window()
        supabase_store.save_dashboard_articles(
            clustered,
            report_date=datetime.now(KST).date().isoformat(),
            window={
                "slot": window["slot"],
                "label": window["label"],
                "short_label": window["short_label"],
                "start": window["start"].isoformat(),
                "end": window["end"].isoformat(),
            },
            metrics=metrics,
        )
    except Exception as exc:
        console.print(f"[yellow]Supabase full article archive skipped:[/] {exc}")
    archive_path = archiver.save_daily(clustered, report, metrics, observed=articles)

    console.print(f"[dim]저장: {html_path.name} / {json_path.name} / {archive_path.name}[/]")
    return html_path


def generate_report(clustered: list[dict], metrics: dict, yesterday: dict | None) -> str:
    if not clustered:
        window = report_window.current_window()
        return f"## 최종 결론\n{window['label']} 기준 주요 모니터링 대상 뉴스가 없습니다."
    baseline_report = fallback_report(clustered, metrics)
    if not GEMINI_API_KEY:
        return rules_report(clustered, metrics, baseline_report, reason="gemini_key_missing")

    is_open, circuit_state = gemini_helper.circuit_open()
    if is_open:
        console.print(f"[yellow]{gemini_helper.circuit_message(circuit_state)}[/]")
        gemini_helper.set_ai_failure_metrics(
            metrics,
            [{"model": "gemini", "error": gemini_helper.circuit_message(circuit_state), "quota": True}],
            used_model="rules_fallback",
        )
        return rules_report(clustered, metrics, baseline_report, reason="gemini_circuit_open")

    prompt = build_prompt(clustered, metrics, yesterday)
    failures: list[dict] = []
    for model_name in gemini_helper.model_candidates_for_purpose("daily_report"):
        try:
            with console.status(f"[cyan]Gemini {model_name} 보고서 작성 중...[/]", spinner="dots"):
                model = genai.GenerativeModel(model_name)
                response = model.generate_content(
                    prompt,
                    generation_config={"max_output_tokens": config.MAX_TOKENS, "temperature": 0.25},
                    request_options=gemini_helper.request_options(),
                )
            text = clean_markdown(getattr(response, "text", "") or "")
            if text:
                usage_state = gemini_helper.record_response(response, model=model_name, purpose="daily_report")
                if usage_state.get("usage"):
                    metrics["ai_usage_metadata"] = usage_state["usage"]
                    metrics["ai_response_model_version"] = usage_state.get("model_version", "")
                gemini_helper.set_ai_failure_metrics(metrics, failures, used_model=model_name)
                gemini_helper.reset_circuit()
                return text
            failures.append({"model": model_name, "error": "empty_response", "quota": False})
            console.print(f"[yellow]Gemini {model_name} 응답이 비어 있어 다음 모델을 시도합니다.[/]")
        except BaseException as exc:
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise
            quota = gemini_helper.is_quota_error(exc)
            failures.append(
                {
                    "model": model_name,
                    "error": gemini_helper.error_summary(exc),
                    "quota": quota,
                }
            )
            console.print(f"[yellow]Gemini {model_name} 보고서 생성 실패: {exc}[/]")
            if quota:
                state = gemini_helper.trip_circuit(exc, model=model_name)
                console.print(f"[yellow]{gemini_helper.circuit_message(state)}[/]")
                break
            console.print("[yellow]다음 백업 모델을 시도합니다.[/]")
    gemini_helper.set_ai_failure_metrics(metrics, failures, used_model="rules_fallback")
    console.print("[yellow]Gemini 사용 불가: 규칙 기반 백업 보고서로 전환해 발송 흐름을 계속합니다.[/]")
    return rules_report(clustered, metrics, baseline_report, reason="gemini_failed")


def rules_report(clustered: list[dict], metrics: dict, baseline_report: str, *, reason: str) -> str:
    metrics["ai_model_used"] = "rules_fallback"
    metrics["ai_fallback_used"] = True
    metrics["ai_fallback_reason"] = reason
    return baseline_report


def build_prompt(clustered: list[dict], metrics: dict, yesterday: dict | None) -> str:
    prompt_articles = select_prompt_articles(clustered, config.MAX_ARTICLES_FOR_PROMPT)
    articles_text = format_articles_for_prompt(prompt_articles)
    market_count = metrics["by_category"]["competitor"] + metrics["by_category"]["industry"]
    own_tone = metrics.get("own_by_tone", {})
    action_instruction = build_action_instruction(metrics)
    window = report_window.current_window()
    baseline_report = fallback_report(clustered, metrics)

    return f"""
당신은 {config.COMPANY_NAME} {config.TEAM_NAME}의 언론 모니터링 분석 담당자입니다.
아래 {window['label']} 기사만 근거로 사내 의사결정용 언론 모니터링 보고서를 작성하세요.

분류 기준:
- 긍정 기사는 {config.COMPANY_NAME}가 직접 언급되고, 당사 성과·수상·평판·우호 보도 맥락이 명확한 경우에만 인정하세요.
- {config.COMPANY_NAME}가 직접 언급되지 않은 기사는 절대 당사 긍정 기사로 쓰지 말고 업계/경쟁 동향으로만 해석하세요.
- 보험사기, 설계사 감소, 법안 동향 등 업계 이슈는 당사 직접 언급이 없으면 부정기사로 보지 마세요.
- 경쟁사 1위, 매출 증가, 수성은 당사 긍정 기사가 아니라 경쟁 동향입니다.
- 사회공헌/기부/지원 기사는 피해자나 사기 같은 단어가 있어도 당사 CSR 맥락이면 부정으로 보지 마세요.

데이터:
- 수집 구간: {window['label']}
- 총 수집: {metrics['total_collected']}건
- 분석 기사: {metrics['total_after_cluster']}건
- 당사 언급: {metrics['by_category']['own']}건
- 당사 톤: 긍정 {own_tone.get('positive', 0)}건, 중립 {own_tone.get('neutral', 0)}건, 부정 {own_tone.get('negative', 0)}건
- 경쟁/업계 동향: {market_count}건
- 리스크: {metrics['risk_level']}

주요 기사:
{articles_text}

고정 분석 초안:
{baseline_report}

모델 일관성 기준:
- 위 고정 분석 초안의 리스크 레벨, 핵심 이슈 선정, 당사/경쟁사/정책 구분을 유지하세요.
- 모델이 달라도 같은 판단이 나오도록 초안의 사실관계와 우선순위를 바꾸지 마세요.
- 문장만 더 자연스럽고 보고서답게 다듬되, 새로운 이슈를 만들거나 기사 목록에 없는 내용을 추가하지 마세요.

출력 규칙:
- 전체 700자 이내.
- 제목은 아래 지정된 제목만 사용. ###, ####, 번호형 대제목 금지.
- 굵게 표시용 ** 문법 금지.
- 기사 나열 금지. 중복 기사는 하나의 이슈로 설명.
- 기사 목록에 없는 이슈, 키워드, 법안, 사건은 절대 추가하지 마세요.
- 핵심 이슈에는 내부 매칭용 근거 기사 ID를 [N] 형식으로 붙이되, 이슈명과 판단은 짧게 작성하세요. 예: - [3] KDB생명 GA 실적: 당사 선두권 보도.
- 보고서 문장에는 [1, 2, 3] 같은 번호 표현을 설명처럼 반복하지 마세요.
- 매출/M/S/실적 1위 이슈는 대상 보험사나 회사명을 반드시 포함하세요. 예: KDB생명 GA 실적, 신한라이프 GA 실적.
- 불확실한 내용은 "확인 필요"라고 표현하세요.
- 액션/대응 섹션은 아래 조건을 따르세요.
{action_instruction}

반드시 이 형식:
## 최종 결론
한 문장. 55자 이내.

## 핵심 이슈
- [기사ID] 이슈명 18자 이내: 판단 35자 이내
- 최대 2개

## 지표 해석
1~2문장. 당사 보도 톤, 당사 부정, 경쟁/업계 동향 중심.

## 분석 키워드
키워드 3~5개만 쉼표로 나열. 매출/M/S/실적 이슈가 있으면 대상 보험사/회사명을 포함.
""".strip()


def build_action_instruction(metrics: dict) -> str:
    if should_show_action(metrics):
        return (
            "- 리스크가 MEDIUM 이상이거나 당사 부정 이슈가 있으므로 "
            "'## 대응 필요 사항' 섹션을 '## 분석 키워드' 바로 앞에 추가하세요.\n"
            "- 대응 필요 사항은 최대 2개 bullet로 작성하고, 각 bullet은 35자 이내로 제한하세요.\n"
            "- 일반적인 '모니터링 지속', '내부 공유' 같은 관성적 문구는 금지합니다."
        )
    return (
        "- 리스크가 LOW이고 당사 부정 이슈가 없으므로 액션/대응 섹션을 쓰지 마세요.\n"
        "- '모니터링 지속', '내부 공유', '추이 관찰' 같은 형식적 액션은 작성하지 마세요."
    )


def should_show_action(metrics: dict) -> bool:
    return metrics.get("risk_level") in {"MEDIUM", "HIGH"} or metrics.get("own_negative", 0) > 0


def assign_report_ids(articles: list[dict]) -> None:
    for idx, article in enumerate(articles, 1):
        article["_report_id"] = idx


def select_prompt_articles(clustered: list[dict], limit: int) -> list[dict]:
    selected: list[dict] = []
    seen_links: set[str] = set()

    def add(article: dict) -> None:
        link = article.get("link", "")
        key = link or article.get("title", "")
        if key in seen_links or len(selected) >= limit:
            return
        selected.append(article)
        seen_links.add(key)

    for article in select_fallback_highlights(clustered, limit):
        add(article)
    priority_terms = ("브랜드평판", "1위", "수성", "금감원", "금융위", "근로자성", "불완전판매")
    for article in clustered:
        text = article.get("title", "") + " " + article.get("description", "")
        if any(term in text for term in priority_terms):
            add(article)
    for category in ("regulation", "competitor", "industry"):
        for article in clustered:
            if article.get("_category") == category:
                add(article)
    for article in clustered:
        add(article)

    return selected[:limit]


def format_articles_for_prompt(articles: list[dict]) -> str:
    rows = []
    for article in articles:
        summary = article_summary(article, limit=90)
        rows.append(
            f"{article.get('_report_id')}. [{article.get('_category')}/{article.get('_tone')}/점수{article.get('_score')}] "
            f"{article.get('title', '')[:95]} "
            f"(출처 {article.get('source')}, 검색어 {article.get('keyword')}, 유사 {article.get('_cluster_size', 1)}건) "
            f"요약: {summary}"
        )
    return "\n".join(rows)


def clean_markdown(text: str) -> str:
    text = text.strip()
    text = re.sub(r"^#{3,6}\s*", "## ", text, flags=re.MULTILINE)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"```(?:markdown)?|```", "", text)
    text = text.replace("**", "")
    return text.strip()


def fallback_report(clustered: list[dict], metrics: dict) -> str:
    window = report_window.current_window()
    highlights = select_fallback_highlights(clustered, 2)
    issue_lines = "\n".join(fallback_issue_line(article) for article in highlights)
    if not issue_lines:
        issue_lines = "- 수집 기사 없음: 특이 리스크가 확인되지 않았습니다."
    response_section = ""
    if should_show_action(metrics):
        response_section = """
## 대응 필요 사항
- 당사 부정 기사 원문 확인
- 관련 부서 사실관계 점검
"""

    return f"""## 최종 결론
{build_fallback_conclusion(clustered, metrics, window)}

## 핵심 이슈
{issue_lines}

## 지표 해석
{build_fallback_interpretation(metrics)}
{response_section}

## 분석 키워드
{build_fallback_keywords(clustered)}"""


def select_fallback_highlights(clustered: list[dict], limit: int) -> list[dict]:
    selected = []
    seen: set[str] = set()
    for article in sorted(clustered, key=fallback_priority):
        key = dedupe_key(article)
        if key in seen:
            continue
        selected.append(article)
        seen.add(key)
        if len(selected) >= limit:
            break
    return selected


def fallback_priority(article: dict) -> tuple[int, int]:
    category = article.get("_category", "")
    tone = article.get("_tone", "")
    score = int(article.get("_score", 0) or 0)
    title = article.get("title", "")
    text = title + " " + article.get("description", "")
    own_in_title = contains_own_name(title)
    own_positive_signal = any(
        term in text
        for term in ("우수인증설계사", "GA업계 최다", "최다", "수상", "선정", "배출", "성장", "성과")
    )
    own_list_only = category == "own" and not own_in_title and re.search(r"[△,·]\s*인카금융서비스|인카금융", text)

    if category == "own" and tone == "negative":
        rank = 0
    elif category == "own" and tone == "positive" and own_in_title:
        rank = 1
    elif category == "own" and own_positive_signal and own_in_title:
        rank = 2
    elif category == "own" and tone == "caution":
        rank = 3
    elif category == "own" and not own_list_only:
        rank = 4
    elif tone == "negative":
        rank = 5
    elif category == "regulation" or tone == "caution":
        rank = 6
    elif category in {"competitor", "industry"}:
        rank = 7
    else:
        rank = 8
    direct_bonus = 10 if own_in_title else 0
    return (rank, -(score + direct_bonus))


def contains_own_name(value: object) -> bool:
    text = str(value or "")
    return any(name in text for name in analyzer.OWN_NAMES)


def dedupe_key(article: dict) -> str:
    title = re.sub(r"\[[^\]]+\]|\([^)]+\)|[^\w가-힣]", "", article.get("title", ""))
    title = re.sub(r"(인카금융서비스|인카금융|GA업계최다|기록|배출|우수인증설계사)", "", title)
    return title[:36] or article.get("link") or article.get("title", "")


def build_fallback_conclusion(clustered: list[dict], metrics: dict, window: dict) -> str:
    own_total = metrics.get("by_category", {}).get("own", 0)
    own_negative = metrics.get("own_negative", 0)
    own_tone = metrics.get("own_by_tone", {})
    risk = metrics.get("risk_level", "LOW")
    top = select_fallback_highlights(clustered, 1)[0] if clustered else None
    positive_top = first_matching_article(clustered, "own", "positive")
    caution_top = first_matching_article(clustered, "own", "caution")
    top_title = compact_text((top or {}).get("title", ""), 34)
    if own_negative:
        return f"당사 부정 {own_negative}건이 확인돼 {risk} 리스크입니다. 핵심은 \"{top_title}\"입니다."
    if own_tone.get("positive", 0):
        title = compact_text((positive_top or top or {}).get("title", ""), 34)
        return f"\"{title}\"가 당사 우호 보도의 중심입니다. 직접 부정은 없습니다."
    if own_tone.get("caution", 0):
        title = compact_text((caution_top or top or {}).get("title", ""), 34)
        return f"\"{title}\"는 부정과 분리해 주의 이슈로 추적합니다."
    if own_total:
        return f"당사 언급 {own_total}건이 확인됐고 직접 부정 이슈는 없습니다."
    if top_title:
        return f"당사 직접 이슈보다 \"{top_title}\" 등 업계 흐름이 중심입니다."
    return "주요 모니터링 이슈는 확인되지 않았습니다."


def first_matching_article(clustered: list[dict], category: str, tone: str | None = None) -> dict | None:
    for article in select_fallback_highlights(clustered, len(clustered)):
        if article.get("_category") != category:
            continue
        if tone and article.get("_tone") != tone:
            continue
        return article
    return None


def build_fallback_interpretation(metrics: dict) -> str:
    cats = metrics.get("by_category", {})
    tones = metrics.get("by_tone", {})
    own_tone = metrics.get("own_by_tone", {})
    market = cats.get("competitor", 0) + cats.get("industry", 0)
    return (
        f"전체 수집 {metrics.get('total_collected', 0)}건 중 분석 대상은 {metrics.get('total_after_cluster', 0)}건입니다. "
        f"당사 {cats.get('own', 0)}건은 긍정 {own_tone.get('positive', 0)}, 주의 {own_tone.get('caution', 0)}, 중립 {own_tone.get('neutral', 0)}, 부정 {own_tone.get('negative', metrics.get('own_negative', 0))}건으로 나눕니다. "
        f"정책/규제 {cats.get('regulation', 0)}건, 경쟁/업계 {market}건이며 전체 주의 {tones.get('caution', 0)}건과 부정 {tones.get('negative', 0)}건은 별도 관찰합니다."
    )


def build_fallback_keywords(clustered: list[dict]) -> str:
    keywords: list[str] = []
    for article in select_fallback_highlights(clustered, 5):
        keyword = str(article.get("keyword") or "").strip()
        if keyword and keyword not in keywords:
            keywords.append(keyword)
    if not keywords:
        keywords = ["인카금융서비스", "GA", "보험업계"]
    return ", ".join(keywords[:5])


def fallback_issue_line(article: dict) -> str:
    ref = article.get("_report_id", "")
    ref_label = f"[{ref}] " if ref else ""
    title = compact_text(article.get("title", ""), 30)
    return f"- {ref_label}{title}: {fallback_article_judgement(article)}"


def fallback_article_judgement(article: dict) -> str:
    category = article.get("_category", "")
    tone = article.get("_tone", "")
    text = f"{article.get('title', '')} {article.get('description', '')}"
    summary = article_summary(article, limit=58)
    if category == "own" and tone == "negative":
        return summary or "당사 직접 리스크로 원문 확인이 필요합니다."
    if category == "own" and tone == "positive":
        return summary or "당사 성과와 조직 경쟁력을 보여주는 우호 보도입니다."
    if category == "own" and tone == "caution":
        return summary or "부정 알림과 분리해 주의 이슈로 추적합니다."
    if category == "own":
        return summary or "당사 언급 흐름으로 함께 확인할 기사입니다."
    if any(term in text for term in ("투자의견", "목표가", "주가", "수수료", "정착지원금")):
        return summary or "시장 평가와 제도 신호로 분리 관찰합니다."
    if category == "regulation":
        return summary or "정책·감독 방향성 확인이 필요한 보도입니다."
    if category == "competitor":
        return summary or "경쟁사·GA 시장 흐름을 보여주는 기사입니다."
    return summary or "업계 동향으로 참고할 기사입니다."


def article_summary(article: dict, limit: int = 80) -> str:
    summary = str(article.get("_summary") or "").strip()
    if not summary:
        summary = analyzer.build_quality_summary(article)
    summary = remove_generic_report_phrases(summary)
    sentences = analyzer.unique_quality_sentences(analyzer.split_quality_sentences(summary))
    if not sentences:
        sentences = analyzer.unique_quality_sentences(
            analyzer.split_quality_sentences(article.get("description", "") or article.get("summary", ""))
        )
    text = " ".join(analyzer.ensure_summary_sentence(sentence) for sentence in sentences[:2])
    return compact_text(text, limit)


def remove_generic_report_phrases(value: str) -> str:
    text = value or ""
    banned = [
        "당사 직접 언급 기사로 보고서와 리스크 점검 근거에 우선 포함합니다.",
        "정책·규제 변화가 영업 환경에 미칠 수 있는 영향을 확인합니다.",
        "직접 부정은 아니지만 시장 평가, 투자 의견, 규제성 신호로 따로 추적합니다.",
        "경쟁사 키워드 기준으로 수집된 기사입니다.",
        "기준 핵심만 요약했습니다.",
    ]
    for phrase in banned:
        text = text.replace(phrase, "")
    return " ".join(text.split())


def build_html_report(
    report_md: str,
    clustered: list[dict],
    metrics: dict,
    yesterday: dict | None,
    window_override: dict | None = None,
    generated_at: datetime | None = None,
    preserve_classification: bool = False,
) -> str:
    if not preserve_classification:
        clustered = classification_normalizer.normalize_articles(clustered)
    clustered = [publisher_identity.normalize_article(article) for article in clustered]
    metrics = classification_normalizer.recompute_metrics(metrics, clustered)
    ensure_report_ids(clustered)
    metrics = normalize_metrics_for_template(metrics)
    env = Environment(loader=FileSystemLoader(BASE_DIR / "templates"), autoescape=True)
    template = env.get_template("email.html")
    window = window_override or report_window.current_window()
    report_md = normalize_window_phrasing(report_md, window)
    sections = validate_report_sections(parse_report_sections(report_md, metrics), clustered, metrics)
    generated_at = generated_at or datetime.now(KST)
    generated_at = generated_at.astimezone(KST) if generated_at.tzinfo else generated_at.replace(tzinfo=KST)

    featured, further = edition_stories(clustered, sections)
    # Publisher pages are fetched only for a fresh edition; rebuilding the archive must not crawl old pages.
    fresh = abs(datetime.now(KST) - generated_at) <= timedelta(hours=6)
    shown = _attach_same_topics(restore_truncated_headlines(featured + further) if fresh else featured + further)[:12]
    layout = edition_layout([edition_story_view(row) for row in shown], metrics, window, generated_at.date())
    slot = str(window.get("slot") or "")
    return template.render(
        **layout,
        mark=edition_brand_mark(),
        edition_time=f"{slot}:00" if slot in {"08", "13", "18"} else "",
        edition_date=str(window.get("edition_date") or window.get("end") or generated_at.date())[:10].replace("-", "."),
        date_str=generated_at.strftime("%Y.%m.%d %H:%M"),
        metrics=metrics,
        window=window,
        dashboard_url=public_urls.dashboard_url(),
    )


def normalize_metrics_for_template(metrics: dict | None) -> dict:
    normalized = dict(metrics or {})
    by_category = dict(normalized.get("by_category") or {})
    for key in ("own", "regulation", "competitor", "industry", "sponsorship", "other"):
        by_category.setdefault(key, 0)
    normalized["by_category"] = by_category

    own_by_tone = dict(normalized.get("own_by_tone") or {})
    for key in ("positive", "caution", "neutral", "negative"):
        own_by_tone.setdefault(key, 0)
    normalized["own_by_tone"] = own_by_tone
    normalized.setdefault("own_negative", own_by_tone.get("negative", 0))
    normalized.setdefault("risk_level", "LOW")
    normalized.setdefault("total_collected", 0)
    normalized.setdefault("total_after_cluster", 0)
    return normalized


def normalize_window_phrasing(markdown: str, window: dict) -> str:
    label = window.get("label", "")
    if not label:
        return markdown
    return re.sub(rf"{re.escape(label)}\s*기준", f"분석 대상 {label}", markdown or "")


def ensure_report_ids(articles: list[dict]) -> None:
    if all(isinstance(article.get("_report_id"), int) for article in articles):
        return
    assign_report_ids(articles)


def parse_report_sections(markdown: str, metrics: dict | None = None) -> dict:
    cleaned = clean_markdown(markdown)
    pattern = re.compile(r"^##\s+(.+?)\s*$", re.MULTILINE)
    matches = list(pattern.finditer(cleaned))
    raw = {}

    for idx, match in enumerate(matches):
        title = match.group(1).strip()
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(cleaned)
        raw[title] = cleaned[start:end].strip()

    action_text = raw.get("대응 필요 사항", "") or raw.get("액션", "")
    if metrics is not None and not should_show_action(metrics):
        action_text = ""

    return {
        "conclusion": raw.get("최종 결론", ""),
        "issues": parse_bullets(raw.get("핵심 이슈", "")),
        "interpretation_html": markdown_to_html("## 지표 해석\n" + raw.get("지표 해석", "")) if raw.get("지표 해석") else "",
        "action_html": markdown_to_html("## 대응 필요 사항\n" + action_text) if action_text else "",
        "keywords": parse_keywords(raw),
    }


ENTITY_SUFFIXES = (
    "생명", "손보", "손해보험", "화재", "보험", "금융서비스", "금융", "증권", "은행",
    "카드", "캐피탈", "에셋", "자산", "저축은행",
)
GENERIC_ENTITY_TERMS = {
    "보험사", "보험업계", "금융권", "금융사", "금융지주", "손보사", "생보사",
    "GA", "M&A", "S&P",
}


def validate_report_sections(sections: dict, clustered: list[dict], metrics: dict | None = None) -> dict:
    """Keep AI report sections grounded in the provided evidence articles."""
    ensure_report_ids(clustered)
    validated = dict(sections or {})
    issues = [dict(issue or {}) for issue in validated.get("issues", [])]
    by_id = {article.get("_report_id"): article for article in clustered if isinstance(article.get("_report_id"), int)}
    fallback_article = next((article for article in clustered if is_report_evidence_candidate(article)), clustered[0] if clustered else None)

    normalized_issues: list[dict] = []
    selected_articles: list[dict] = []

    for issue in issues:
        refs = [ref for ref in issue.get("refs", []) if ref in by_id]
        ref_articles = [by_id[ref] for ref in refs if is_report_evidence_candidate(by_id[ref])]
        refs = [article.get("_report_id") for article in ref_articles if isinstance(article.get("_report_id"), int)]
        if not ref_articles and fallback_article:
            ref_articles = [fallback_article]
            refs = [fallback_article.get("_report_id")]
            issue = issue_from_article(fallback_article)
        else:
            issue["title"] = sanitize_grounded_text(issue.get("title", ""), ref_articles)
            issue["detail"] = sanitize_grounded_text(issue.get("detail", ""), ref_articles)
            if not issue.get("title") and ref_articles:
                issue["title"] = compact_text(ref_articles[0].get("title", ""), 46)
            if not issue.get("detail") and ref_articles:
                issue["detail"] = compact_text(article_summary_for_validation(ref_articles[0]), 70)

        issue["refs"] = [ref for ref in refs if isinstance(ref, int)]
        normalized_issues.append(issue)
        selected_articles.extend(ref_articles)

    if not normalized_issues and fallback_article:
        normalized_issues = [issue_from_article(fallback_article)]
        selected_articles = [fallback_article]

    support_articles = selected_articles or clustered[:1]
    support_articles = [article for article in support_articles if is_report_evidence_candidate(article)] or support_articles
    validated["issues"] = normalized_issues[:2]
    validated["conclusion"] = sanitize_or_replace_conclusion(validated.get("conclusion", ""), support_articles)
    validated["interpretation_html"] = sanitize_grounded_text(validated.get("interpretation_html", ""), support_articles)
    validated["keywords"] = [
        keyword for keyword in validated.get("keywords", [])
        if not extract_unsupported_entities(keyword, support_articles)
    ]
    return validated


def is_report_evidence_candidate(article: dict) -> bool:
    if is_non_article_result(article):
        return False
    category = article.get("_category") or article.get("category")
    tone = article.get("_tone") or article.get("tone")
    if tone == "exclude":
        return False
    if category == "other" and tone in {"neutral", "exclude"} and not article.get("own_mentioned"):
        return False
    return True


def issue_from_article(article: dict) -> dict:
    return {
        "title": compact_text(article.get("title", ""), 46),
        "detail": compact_text(article_summary_for_validation(article), 70),
        "refs": [article.get("_report_id")] if isinstance(article.get("_report_id"), int) else [],
    }


def article_summary_for_validation(article: dict) -> str:
    return article.get("_summary") or article.get("description") or article.get("title") or ""


def sanitize_or_replace_conclusion(text: str, support_articles: list[dict]) -> str:
    if not text:
        return text
    cleaned = sanitize_grounded_text(text, support_articles)
    if cleaned.strip():
        return cleaned
    if not support_articles:
        return ""
    article = support_articles[0]
    return f"{article.get('title', '').strip()} 보도가 확인됐습니다."


def sanitize_grounded_text(text: str, support_articles: list[dict]) -> str:
    cleaned = str(text or "")
    for token in extract_unsupported_entities(cleaned, support_articles):
        cleaned = re.sub(rf"\s*,?\s*{re.escape(token)}", "", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    cleaned = re.sub(r"(<p>\s*)[,·\s]+", r"\1", cleaned)
    cleaned = re.sub(r"[,·\s]+(</p>)", r"\1", cleaned)
    return cleaned.strip(" ,·")


def extract_unsupported_entities(text: str, support_articles: list[dict]) -> set[str]:
    support = " ".join(
        f"{article.get('title', '')} {article.get('description', '')} {article.get('_summary', '')} {article.get('keyword', '')}"
        for article in support_articles
    )
    unsupported: set[str] = set()
    for token in extract_entity_tokens(text):
        if token in GENERIC_ENTITY_TERMS:
            continue
        if token and token not in support:
            unsupported.add(token)
    return unsupported


def extract_entity_tokens(text: str) -> set[str]:
    tokens = set(re.findall(r"[A-Z]{2,}[가-힣A-Za-z0-9&+·.-]*|[가-힣A-Za-z0-9&+·.-]{2,}", str(text or "")))
    normalized = {normalize_entity_token(token) for token in tokens}
    return {
        token
        for token in normalized
        if token and (
            re.match(r"^[A-Z]{2,}", token)
            or any(token.endswith(suffix) or suffix in token for suffix in ENTITY_SUFFIXES)
        )
    }


def normalize_entity_token(token: str) -> str:
    cleaned = str(token or "").strip(" ,·.")
    while len(cleaned) > 2 and cleaned[-1:] in {"와", "과", "은", "는", "이", "가", "을", "를", "의", "도", "에"}:
        cleaned = cleaned[:-1]
    return cleaned


def parse_keywords(raw: dict) -> list[str]:
    text = raw.get("분석 키워드", "") or raw.get("추적 키워드", "")
    return [item.strip() for item in text.replace("\n", ",").split(",") if item.strip()]


@lru_cache(maxsize=1)
def edition_brand_mark() -> str:
    return base64.b64encode((BASE_DIR / "assets" / "logo.png").read_bytes()).decode("ascii")


def edition_own(article: dict) -> bool:
    # Use the reviewed subject, not the collection keyword or a peer's market-share table.
    category = article.get("_category") or article.get("category")
    context = article.get("_ai_context") or {}
    if category == "own":
        return context.get("own_role") != "incidental"
    if category:
        return False
    return analyzer.has_own_name_in_title(article) or analyzer.has_primary_own_lead(article)


def edition_own_negative(article: dict) -> bool:
    target = article.get("negative_target") or (article.get("_ai_context") or {}).get("negative_target")
    return (edition_own(article) and classification_normalizer.article_tone(article) == "negative"
            and target in (None, "", "own"))


def edition_caution(row: dict) -> bool:
    """The tone shown on a report row: a company story keeps its tone, others need risk in the headline."""
    tone = classification_normalizer.article_tone(row)
    if tone not in {"negative", "caution"}:
        return False
    return edition_own(row) or bool(EDITION_RISK_HEADLINE.search(publisher_identity.display_headline(row)))


def edition_story_view(row: dict) -> dict:
    verified = row.get("_verified_display_headline")
    full = cached_full_headline(row, verified) if isinstance(verified, dict) else ""
    title = full or publisher_identity.display_headline(row)
    same = row.get("_same_story") or []
    topic = row.get("_same_topic") or []
    # One count, one meaning: outlets of this same report (listed below), or the older
    # "related" cluster size when nothing is listed.
    related = 1 + len(same) if same else int(row.get("_cluster_size") or 1)
    own = edition_own(row)
    tone = classification_normalizer.article_tone(row)
    shown_tone = TONE_LABELS.get(tone, "중립") if (own or edition_caution(row)) else ""
    sub = lambda item: {"link": item.get("link") or "", "title": publisher_identity.display_headline(item),
                        "source": report_source_label(item)}
    return {"link": row["link"], "title": title, "related": related,
            "late": str(row.get("_late_publication") or ""), "earlier": [
                {**sub(item), "date": str(item.get("date") or "")} for item in row.get("_repost_of") or []],
            "same_story": [sub(item) for item in same],
            "same_topic": [sub(item) for item in topic],
            "source": report_source_label(row), "own": own,
            "own_negative": edition_own_negative(row),
            "category": EDITION_CATEGORY_LABELS.get(classification_normalizer.article_category(row), "기타"),
            "tone": shown_tone, "caution_tone": TONE_LABELS.get(tone, "") if tone in {"negative", "caution"} else ""}


EDITION_CHECK_MIN = 5
EDITION_CARD_MAX = 8
EDITION_GROUPS = (("정책", "정책·감독"), ("보험", "보험업계"), ("GA", "GA업계"))
EDITION_WEEKDAYS = "월화수목금토일"


def edition_layout(stories: list[dict], metrics: dict, window: dict, today: date | None = None) -> dict:
    """Order stories company → needs-check → industry and derive every number the edition shows."""
    own = [story for story in stories if story.get("own")]
    check = [story for story in stories if not story.get("own") and story.get("tone")]
    # 제목에 위험 신호가 있는 기사가 EDITION_CHECK_MIN건이 안 되면 다른 주의 기사로 채우고, 그래도 부족하면
    # 중립 기사를 '참고 기사'로 따로 싣는다(확인 필요 기사와 섞으면 논조 숫자와 목록이 어긋나 보인다).
    reference: list[dict] = []
    for fill_tone in ("caution", "neutral"):
        if len(check) >= EDITION_CHECK_MIN:
            break
        target = check if fill_tone == "caution" else reference
        pool = [story for story in stories if not story.get("own") and story not in check
                and (bool(story.get("caution_tone")) if fill_tone == "caution" else not story.get("caution_tone"))]
        for story in pool[:EDITION_CHECK_MIN - len(check)]:
            story["tone"] = story["caution_tone"] if fill_tone == "caution" else "중립"
            target.append(story)
    rest = [story for story in stories if story not in own and story not in check and story not in reference]
    labels = dict(EDITION_GROUPS)
    groups = [(name, [story for story in rest if story.get("category") == key]) for key, name in EDITION_GROUPS]
    groups += [(label, [story for story in rest if story.get("category") == label])
               for label in dict.fromkeys(story.get("category") for story in rest) if label not in labels]
    rest = [story for _, rows in groups for story in rows]
    ordered = own + check + reference + rest
    # A quiet edition still shows its leading industry stories on the card instead of an empty list.
    # 카드만 봐도 알 수 있게: 당사 보도 + 확인 필요 기사를 최대 EDITION_CARD_MAX건까지 카드에 싣는다.
    cover_count = min(len(own) + len(check) + len(reference), EDITION_CARD_MAX) or min(len(rest), 4)
    for index, story in enumerate(ordered, 1):
        story["no"], story["cover"] = index, index <= cover_count
        # Stories from earlier days open under the button but are not part of this edition's count.
        story["folded"] = len(story.get("same_story") or []) + len(story.get("same_topic") or [])
        story["extra"] = story["folded"] + len(story.get("earlier") or [])
    by_category = metrics.get("by_category") or {}
    tone = metrics.get("own_by_tone") or {}
    own_count = int(by_category.get("own") or 0)
    chips = [("own", "당사", own_count), ("pos", "긍정", int(tone.get("positive") or 0)),
             ("neu", "중립", int(tone.get("neutral") or 0)), ("neg", "부정", int(metrics.get("own_negative") or 0)),
             ("chk", "주의", len(check) + int(tone.get("caution") or 0))]
    if not own and not own_count:
        # 긍정·중립·부정은 당사 보도만 센 값이라 당사 기사가 없으면 모두 0이 된다: 목록에 실린 업계 기사 수로 바꾼다.
        chips = [chips[0], ("ind", "업계", len(ordered)), chips[-1]]
    fields = [("당사", own_count, "own"), ("정책·감독", int(by_category.get("regulation") or 0), "reg"),
              ("보험업계", int(by_category.get("industry") or 0), "ins"), ("GA업계", int(by_category.get("competitor") or 0), "ga")]
    if by_category.get("sponsorship"):
        fields.append(("스폰서십", int(by_category["sponsorship"]), "spon"))
    slot = str(window.get("slot") or "")
    raw_day = str(window.get("edition_date") or window.get("end") or "")[:10]
    day = date.fromisoformat(raw_day) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw_day) else (today or datetime.now(KST).date())
    hour = f" {int(slot)}시" if slot.isdigit() else ""
    return {"own": own, "check": check, "reference": reference, "rest": rest, "rest_on_card": not (own or check or reference), "groups": [group for group in groups if group[1]],
            "cover_count": cover_count, "chips": chips, "fields": fields,
            "field_total": max(int(metrics.get("total_after_cluster") or 0), sum(field[1] for field in fields), 1),
            "industry": [(name, len(rows)) for name, rows in groups[:3]],
            "title": f"{day.month}월 {day.day}일{hour} 브리핑",
            "sent": f"{day:%Y.%m.%d}({EDITION_WEEKDAYS[day.weekday()]}){' ' + slot + ':00' if slot.isdigit() else ''}",
            "window_short": str(window.get("label") or "").replace("당일 ", "")}


def _attach_same_topics(rows: list[dict]) -> list[dict]:
    """Fold stories of one risk topic (two insurance-fraud cases) under the first one shown."""
    kept: list[dict] = []
    for row in rows:
        actions = issue_events.evidence(row)["actions"] & EDITION_TOPIC_ACTIONS
        host = None
        if actions and not edition_own(row):
            for candidate in kept:
                if not edition_own(candidate) and issue_events.evidence(candidate)["actions"] & actions:
                    host = candidate
                    break
        if host is None:
            kept.append(row)
            continue
        index = kept.index(host)
        kept[index] = {**host, "_same_topic": [*(host.get("_same_topic") or []), row]}
    return kept


def restore_truncated_headlines(rows: list[dict], fetch=None) -> list[dict]:
    """Replace a feed's cut headline ("…") with the publisher page title when the page proves it."""
    from concurrent.futures import ThreadPoolExecutor
    from article_aliases import verified_full_headline

    if os.getenv("REPORT_RESTORE_HEADLINES", "true").lower() not in {"1", "true", "yes"}:
        return rows

    def get(url: str) -> tuple[str, str]:
        import requests
        response = requests.get(url, timeout=4, headers={"User-Agent": "Mozilla/5.0 (compatible; NewsMonitor/1.0)"})
        response.raise_for_status()
        return response.text, response.url

    fetch = fetch or get
    cut = lambda row: (re.search(r"(?:…|\.{3})\s*$", publisher_identity.display_headline(row))
                       and not publisher_identity.is_portal(str(row.get("link") or "")))
    targets = [item for row in rows for item in [row, *(row.get("_same_story") or [])] if cut(item)]

    def restore(row: dict) -> tuple[str, str]:
        try:
            document, url = fetch(row["link"])
            return row["link"], verified_full_headline(row, document, url)
        except Exception:
            return row["link"], ""

    with ThreadPoolExecutor(max_workers=6) as pool:
        found = {link: title for link, title in pool.map(restore, targets[:24]) if title}
    fix = lambda row: {**row, "title": found[row.get("link")]} if row.get("link") in found else row
    return [{**fix(row), "_same_story": [fix(item) for item in row["_same_story"]]} if row.get("_same_story") else fix(row)
            for row in rows]


_EDITION_INSURANCE = re.compile(r"보험|실손|설계사|손해율|손해사정|모집수수료|판매수수료|분급제|계약체결비용|(?<![a-z])GA(?![a-z])", re.I)
_SOURCE_INSURANCE_FACT = re.compile(r"보험(?:료|금|상품|약관|계약|모집|설계사|대리점)|(?:화재|자동차|배상책임|실손)보험|손해사정")
_NON_EDITORIAL_TAIL = re.compile(r"(?:사진|자료)\s*(?:제공|출처)|관련\s*기사|많이\s*본\s*(?:기사|뉴스)|무단\s*전재|copyright", re.I)
_COMPANY_LEAD = re.compile(r"""^(?:\[[^\]]+\]\s*)*["'“‘]?인카금융""")
_EDITION_SERIES = re.compile(r"^\[([^]\n]{3,70}(?:M/S|점유율)[^]\n]{0,30})\]", re.I)


_RELEASE_TOPICS = (re.compile(r"사내\s*강사|내부\s*육성|(?:설계사|인재).{0,10}육성|(?:설계사|사내)\s*교육\s*(?:체계\s*)?(?:강화|정비)"), analyzer._OWN_PERSONNEL_NEWS)
_RELEASE_PLAIN = set("보험 손해 생명 금융 평균 내년 올해 지난 전년 인상 인하 상승 하락 증가 감소 최대 업계 가입 소비 기록 달라".split())
_RELEASE_SERIES = re.compile(r"M/S|점유율|마스터즈|KLPGA", re.I)
_RELEASE_WORD = re.compile(r"[가-힣A-Za-z0-9%]+")
_RELEASE_COMMON = re.compile(r"인카금융|보험|설계사|대리점|서비스|밝혔|이번|위해|대한|통해|지난|관련|강화|예정")


def _release_words(article: dict) -> set[str]:
    raw = article.get("raw") if isinstance(article.get("raw"), dict) else {}
    text = re.sub(r"<[^>]+>|&\w+;", " ", str(article.get("description") or raw.get("description") or ""))
    words = {issue_events._JOSA.sub("", word.lower()) for word in _RELEASE_WORD.findall(text)}
    return {word for word in words if len(word) >= 2 and not _RELEASE_COMMON.search(word)}


def group_report_stories(articles: list[dict]) -> list[list[dict]]:
    """Same-event groups, then join copies of one company release whose headlines were all rewritten.

    Outlets change the headline but keep the opening paragraph, so for the company's own routine
    news the opening paragraph and the announcement topic are compared too. Risk stories never join.
    """
    groups = issue_events.group_same_events(articles)
    seeds = {id(article): issue_events.evidence(article) for article in articles}

    def subjects(article: dict) -> set[str]:
        """실손의료보험 and 실손보험료 are one subject: compare how the headline words begin."""
        words = re.findall(r"[가-힣]{3,}", publisher_identity.display_headline(article))
        return {word[:2] for word in words} - _RELEASE_PLAIN

    def routine(article: dict) -> bool:
        seed = seeds[id(article)]
        return (edition_own(article) and "인카금융서비스" in seed["named"] and seed["timestamp"] is not None
                and classification_normalizer.article_tone(article) not in {"negative", "caution"}
                and not (seed["risk"] or seed["notice"] or seed["brand"] or seed["daily"] or seed["shares"]
                         or seed["report_subject"] or _RELEASE_SERIES.search(article.get("title") or "")))

    def announced_figure(a: dict, b: dict) -> bool:
        """An industry release without a company name keeps its exact decimal rate ("9.2%")."""
        first, second = seeds[id(a)], seeds[id(b)]
        if (edition_own(a) or edition_own(b) or first["named"] or second["named"] or first["daily"] or second["daily"]
                or any(_RELEASE_SERIES.search(article.get("title") or "") for article in (a, b))
                or first["timestamp"] is None or second["timestamp"] is None
                or abs(first["timestamp"] - second["timestamp"]) > issue_events.DAY):
            return False
        rates = [set(re.findall(r"\d+\.\d+%", publisher_identity.display_headline(article))) for article in (a, b)]
        return bool(rates[0] & rates[1]) and bool(subjects(a) & subjects(b))

    def copies(a: dict, b: dict) -> bool:
        first, second = seeds[id(a)], seeds[id(b)]
        if abs(first["timestamp"] - second["timestamp"]) > 2 * issue_events.DAY:
            return False
        if first["facts"] and second["facts"] and not first["facts"] & second["facts"]:
            return False
        titles = publisher_identity.display_headline(a), publisher_identity.display_headline(b)
        if any(all(topic.search(title) for title in titles) for topic in _RELEASE_TOPICS):
            return True
        words = _release_words(a), _release_words(b)
        shared = len(words[0] & words[1])
        return shared >= 6 and shared >= 0.4 * min(map(len, words))

    merged: list[list[dict]] = []
    for group in groups:
        hosts = [host for host in merged if any(
            announced_figure(a, b) or (routine(a) and routine(b) and copies(a, b)) for a in host for b in group)]
        if not hosts:
            merged.append(list(group))
            continue
        for extra in hosts[1:]:
            hosts[0].extend(extra)
            merged.remove(extra)
        hosts[0].extend(group)
    order = {id(article): index for index, article in enumerate(articles)}
    return [sorted(group, key=lambda article: order[id(article)]) for group in merged]


def edition_stories(clustered: list[dict], sections: dict, limit: int = 4) -> tuple[list[dict], list[dict]]:
    """Pick direct company stories first; keep remaining eligible originals in the report."""
    ensure_report_ids(clustered)
    refs = {ref for issue in sections.get("issues", []) for ref in issue.get("refs", [])}
    ranked = []
    for article in clustered:
        title = publisher_identity.display_headline(article)
        link = article.get("link") or ""
        if (not title or not re.match(r"^https?://[^/\s]+", link, re.I)
                or not is_report_evidence_candidate(article)):
            continue
        own = edition_own(article)
        category = classification_normalizer.article_category(article)
        tone = classification_normalizer.article_tone(article)
        title_scope = True
        if not own:
            if category not in {"regulation", "competitor", "industry"}:
                continue
            if (analyzer.is_celeb_insurance_agent_noise_article(article)
                    or analyzer.is_external_insurance_noise_article(article)):
                continue
            title_scope = bool(analyzer.insurance_subject_category(article) or _EDITION_INSURANCE.search(title))
            if not title_scope:
                lead = _NON_EDITORIAL_TAIL.split(analyzer.original_article_lead(article), maxsplit=1)[0]
                if not _SOURCE_INSURANCE_FACT.search(lead) or analyzer.is_incidental_insurance_mention_noise_article(article):
                    continue
        tier = 0 if edition_own_negative(article) else 1 if own else 2 if title_scope else 3
        flagged = (own and tone in {"negative", "caution"}) or edition_caution(article)
        # 확인 필요 기사를 최소 건수 채울 수 있도록 나머지 주의 기사도 일반 기사보다 앞에 둔다.
        rank = (tier, 0 if flagged else 1 if tone in {"negative", "caution"} else 2,
                own and not _COMPANY_LEAD.match(title),
                not own and category != "regulation",
                article.get("_report_id") not in refs, -int(article.get("_score") or 0))
        ranked.append((rank, article, title, own))

    ordered = []
    seen_links, seen_titles, seen_series = set(), set(), set()
    for _, article, title, own in sorted(ranked, key=lambda item: item[0]):
        key = re.sub(r"[^\w]", "", title).casefold()
        link = article["link"]
        if link in seen_links or key in seen_titles:
            continue
        seen_links.add(link)
        seen_titles.add(key)
        ordered.append((article, title, own))

    # One report rewritten by several outlets is one story: the best-ranked copy represents it and
    # the other outlets are listed under it instead of taking further priority slots.
    leads = {id(group[0]): group[1:] for group in group_report_stories([row[0] for row in ordered])}
    picked, further = [], []
    for article, title, own in ordered:
        if id(article) not in leads:
            continue
        if leads[id(article)]:
            article = {**article, "_same_story": leads[id(article)]}
        series = _EDITION_SERIES.match(title)
        series_key = (article.get("source"), series[1].casefold()) if series else None
        if len(picked) < limit and (own or not series_key or series_key not in seen_series):
            picked.append(article)
            if series_key:
                seen_series.add(series_key)
        else:
            further.append(article)
    return picked, further


def select_evidence_articles(clustered: list[dict], sections: dict, limit: int = 4) -> list[dict]:
    return edition_stories(clustered, sections, limit)[0]


def parse_bullets(text: str) -> list[dict]:
    items = []
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith(("-", "*")):
            continue
        body = line[1:].strip()
        if ":" in body:
            title, detail = body.split(":", 1)
        else:
            title, detail = body, ""
        refs = extract_refs(body)
        title = compact_text(strip_ref_marks(title), 28)
        detail = compact_text(strip_ref_marks(detail), 56)
        items.append({"title": title, "detail": detail, "refs": refs})
    return items[:2]


def extract_refs(text: str) -> list[int]:
    refs: list[int] = []
    for group in re.findall(r"\[([\d,\s]+)\]", text or ""):
        refs.extend(int(value) for value in re.findall(r"\d+", group))
    return refs


def strip_ref_marks(text: str) -> str:
    return re.sub(r"\[[\d,\s]+\]\s*", "", text or "").strip()


def compact_text(text: str, limit: int) -> str:
    cleaned = " ".join((text or "").split())
    return cleaned if len(cleaned) <= limit else cleaned[: limit - 1].rstrip() + "…"


def report_source_label(article: dict) -> str:
    raw_source = str(
        article.get("press")
        or article.get("publisher")
        or article.get("media")
        or article.get("source_name")
        or article.get("source")
        or ""
    ).strip()
    return publisher_identity.resolve_publisher({**article, "source": raw_source})["name"]


def markdown_to_html(markdown: str) -> str:
    text = clean_markdown(markdown)
    text = strip_ref_marks(text)
    text = html.escape(text)
    text = re.sub(r"^\s*##\s+(.+)$", r"<h2>\1</h2>", text, flags=re.MULTILINE)
    text = convert_tables(text)

    lines = text.splitlines()
    out = []
    in_ul = False

    for line in lines:
        bullet = re.match(r"^\s*[-*]\s+(.+)$", line)
        if bullet:
            if not in_ul:
                out.append("<ul>")
                in_ul = True
            out.append(f"<li>{bullet.group(1)}</li>")
            continue
        if in_ul:
            out.append("</ul>")
            in_ul = False
        out.append(line)

    if in_ul:
        out.append("</ul>")

    blocks = re.split(r"\n\s*\n", "\n".join(out))
    final = []
    for block in blocks:
        block = block.strip()
        if not block:
            continue
        if re.match(r"^<(h2|ul|table)", block):
            final.append(block)
        else:
            final.append(f"<p>{block.replace(chr(10), '<br>')}</p>")
    return "\n".join(final)


def convert_tables(text: str) -> str:
    pattern = re.compile(r"((?:^\|.*\|\s*$\n?){2,})", re.MULTILINE)

    def repl(match: re.Match) -> str:
        rows = [row.strip() for row in match.group(1).strip().splitlines()]
        html_rows = ["<table>"]
        header_done = False
        for row in rows:
            bare = row.replace("|", "").replace("-", "").replace(":", "").strip()
            if not bare:
                continue
            cells = [cell.strip() for cell in row.strip("|").split("|")]
            tag = "th" if not header_done else "td"
            html_rows.append("<tr>" + "".join(f"<{tag}>{cell}</{tag}>" for cell in cells) + "</tr>")
            header_done = True
        html_rows.append("</table>")
        return "\n".join(html_rows)

    return pattern.sub(repl, text)


def send_email(html_body: str, metrics: dict) -> bool:
    if not EMAIL_SENDER or not EMAIL_PASSWORD or not EMAIL_RECIPIENTS:
        console.print("[yellow]이메일 설정 없음: HTML 저장만 진행[/]")
        return False

    subject = (
        f"{config.EMAIL_SUBJECT_PREFIX} {datetime.now(KST).strftime('%Y.%m.%d')} "
        f"{metrics['risk_level']} 당사{metrics['by_category']['own']} 부정{metrics['own_negative']}"
    )
    message = MIMEMultipart("alternative")
    message["From"] = EMAIL_SENDER
    message["To"] = ", ".join(EMAIL_RECIPIENTS)
    message["Subject"] = subject
    message.attach(MIMEText(html_body, "html", "utf-8"))

    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
            server.login(EMAIL_SENDER, EMAIL_PASSWORD)
            server.sendmail(EMAIL_SENDER, EMAIL_RECIPIENTS, message.as_string())
        console.print(f"[green]이메일 발송 완료: {len(EMAIL_RECIPIENTS)}명[/]")
        return True
    except Exception as exc:
        console.print(f"[red]이메일 발송 실패:[/] {exc}")
        return False
