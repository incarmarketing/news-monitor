import { displayHeadline } from "./publisherIdentity.js";

const organizations = [
  ["인카금융서비스", /인카금융(?:서비스)?/gi], ["에이플러스에셋", /에이플러스에셋/gi],
  ["한화생명금융서비스", /한화생명금융서비스/gi], ["글로벌금융판매", /글로벌금융판매/gi],
  ["지에이코리아", /지에이코리아|GA코리아/gi], ["한국보험금융", /한국보험금융/gi],
  ["프라임에셋", /프라임에셋/gi], ["KGA에셋", /KGA에셋/gi], ["메가", /메가금융서비스|메가인포에셋/gi],
  ["DB손해보험", /DB손해보험|DB손보/gi], ["KB손해보험", /KB손해보험|KB손보/gi],
  ["한화손해보험", /한화손해보험|한화손보/gi], ["삼성화재", /삼성화재/gi], ["현대해상", /현대해상/gi],
  ["메리츠화재", /메리츠화재/gi], ["롯데손해보험", /롯데손해보험|롯데손보/gi],
  ["삼성생명", /삼성생명/gi], ["한화생명", /한화생명(?!금융서비스)/gi], ["교보생명", /교보생명/gi],
  ["미래에셋생명", /미래에셋생명/gi], ["동양생명", /동양생명/gi], ["푸본현대생명", /푸본현대생명/gi],
  ["NH농협생명", /NH농협생명|농협생명/gi], ["NH농협손해보험", /NH농협손해보험|농협손해보험/gi],
  ["아이지넷", /아이지넷/gi], ["KDB생명", /KDB생명/gi], ["KB라이프", /KB라이프/gi],
  ["코리안리", /코리안리/gi], ["흥국화재", /흥국화재/gi], ["흥국생명", /흥국생명/gi],
];
const actionRules = [
  ["fraud", /보험사기|고의.{0,3}(?:사고|자해)|보험금.{0,4}편취/],
  ["arrest", /검거|구속|적발|압수수색|수사의뢰|수사 의뢰/],
  ["admission", /결격|전력자|전과자|진입.{0,5}(?:차단|제한)|설계사.{0,5}(?:금지|못|퇴출)/],
  ["sanction", /제재|과징금|영업정지|업무정지|등록.?취소/],
  ["commission-cap", /수수료.{0,7}(?:한도|상한)|지급한도|사업비.{0,6}공시/],
  ["1200", /1200\s*%|1200\s*룰/], ["installment", /분급|이연.?수당/],
  ["recruiting", /정착지원금|스카우트|리쿠르팅/], ["partnership", /협약|MOU|제휴/],
  ["donation", /후원|기부|사회공헌|성금|기탁|나눔|이웃돕기|봉사/], ["performance", /실적|매출|순이익|순익|손익|CSM/i],
  ["award", /수상|어워즈|인증|지속가능성|등급.{0,4}획득/],
  ["product", /출시|신상품|특약|배타적사용권/], ["seminar", /토론회|설명회|세미나|포럼/],
];
const riskActions = new Set(["fraud", "arrest", "admission", "sanction"]);
// A negative story must never be folded into a routine announcement of the same company.
const riskWords = /논란|의혹|피해|소송|분쟁|횡령|유출|적자|손실|부실|불완전판매|민원|반발|우려|그늘|리스크|하락|급락|휴지조각|행방묘연|날려|날리|무담보|차입|고발|기소|징계|해고|갑질|폭로/;
// Personnel and notice briefs name different people under one template; never merge them by anchor.
const notice = /^\s*\[(?:프로필|인사|부고|동정|포토|게시판|오늘의[^\]]*)\]/;
const generic = new Set(("보험 금융 서비스 보험업계 보험사 보험설계사 설계사 대리점 보험대리점 법인보험대리점 GA 업계 시장 소비자 보호 강화 확대 지원 관련 기준 관리 판매 상품 실적 규제 정책 회사 기업 대표 최근 오늘 이번 지난 국내 전체 분석 공시 기사 보도 뉴스 생명보험 손해보험 금융위 금융위원회 금감원 금융감독원 금융당국 발표 추진 시행 개편 제도 논란 우려 성장 최대 역대 신규 올해 내년 내일부터 다음달 부터 대한 위한 통해 한다 했다 된다 나선다 늘린다 1위 2위 3위 기자 종합 단독 속보 영상 뉴스픽 팩트체크").toLowerCase().split(" "));
const day = 86400000;
const evidenceCache = new WeakMap();
const commonCount = (a, b) => [...a].filter(value => b.has(value)).length;

function normalizeTitle(value) {
  return String(value).normalize("NFKC").toLowerCase()
    .replace(/\[(?:단독|종합|속보|뉴스픽|팩트체크|영상)\]|\(종합\)|\(영상\+?\)/g, " ")
    .replace(/(\d),(?=\d{3}(?:\D|$))/g, "$1")
    .replace(/(\d+(?:\.\d+)?)\s*(억|조|만)\s*(?:원|명|건)?/g, "$1$2")
    .replace(/[^\p{L}\p{N}%\s]/gu, " ").replace(/\s+/g, " ").trim();
}

export function issueEventEvidence(article = {}) {
  if (evidenceCache.has(article)) return evidenceCache.get(article);
  const headline = displayHeadline(article);
  const canonical = normalizeTitle(headline);
  const named = new Set();
  let detail = canonical;
  for (const [name, pattern] of organizations) {
    if (new RegExp(pattern.source, "i").test(headline)) named.add(name);
    detail = detail.replace(new RegExp(pattern.source, "gi"), " ");
  }
  for (const match of detail.matchAll(/[가-힣a-z0-9]{2,24}(?:농협|축협|에셋|금융그룹|사업단|사업국|복지관|인슈어런스)/g)) {
    named.add(match[0]);
  }
  const tokens = new Set(detail.split(/\s+/).map(value => value.replace(/(?:에서는|으로는|으로|에서|까지|부터|에게|에도|은|는|이|가|을|를|의|에|와|과)$/, ""))
    .filter(value => value.length >= 3 && !generic.has(value) && !/^\d+$/.test(value)));
  const compact = canonical.replace(/\s/g, "");
  const grams = new Set(Array.from({ length: Math.max(0, compact.length - 2) }, (_, index) => compact.slice(index, index + 3)));
  const actions = new Set(actionRules.filter(([, rule]) => rule.test(headline)).map(([key]) => key));
  const facts = new Set([...normalizeTitle(headline).matchAll(/\d+(?:\.\d+)?(?:억|조|만|%)/g)].map(match => match[0]));
  // A release's exact tally ("155건") travels unchanged across outlets; two-digit minimum avoids chance hits.
  const counts = new Set([...canonical.matchAll(/(^|[^\d.])(\d{2,}(?:건|명|곳|개사|가구))/g)].map(match => match[2]));
  // An insider holding filing ("최동락 상무 1800주 감소") keeps the exact share count in every rewrite.
  const shares = /지분|주식|소유|보유|처분|취득|장내\s*매[도수]/.test(headline)
    ? new Set([...canonical.matchAll(/(?<![\d.만])((?:\d+만)?\d{2,})주(?![가-힣])/g)].map(match => match[1])) : new Set();
  const periods = {};
  for (const [key, rule] of [["year", /20\d{2}\s*년/g], ["month", /\d{1,2}\s*월/g], ["quarter", /[1-4]\s*분기/g], ["half", /상반기|하반기/g], ["day", /\d{1,2}\s*월\s*\d{1,2}\s*일/g]]) {
    periods[key] = new Set([...headline.matchAll(rule)].map(match => match[0].replace(/\s/g, "")));
  }
  const series = headline.match(/\[([^\]]{4,60}?)[\s-]*([①-⑳]|\d{1,2})\s*\]/);
  const reportSubject = headline.match(/\[[^\]]*(?:M\s*\/\s*S|실적)[^\]]*\]\s*([가-힣A-Za-z0-9]+)(?:[,…]|\.{2,})/i)?.[1] || "";
  const brand = /브랜드\s*평판|GA\s*평판/i.test(headline);
  const brandRisk = brand && /보험사기|횡령|제재|불법|과징금|영업정지|압수수색|기소|유출|논란|의혹|적자/.test(headline);
  const date = String(article.date || article.pubDate || article.pub_date || "");
  const timestamp = /^\d{4}-\d{2}-\d{2}/.test(date) ? Date.parse(date.slice(0, 10)) : Date.parse(date);
  const evidence = { canonical, compact, tokens, grams, named, actions, facts, counts, shares, periods, brand, brandRisk,
    reportSubject, daily: /마감시황|업앤다운|자사주.{0,25}매수\s*신청|시즌\s*우승자\s*명단/.test(headline),
    series: series ? [normalizeTitle(series[1]), series[2]].join(":") : "",
    timestamp: Number.isFinite(timestamp) ? timestamp : null,
    truncated: /(?:\.{3}|…)\s*$/.test(headline),
    risk: [...actions].some(key => riskActions.has(key)) || riskWords.test(headline),
    notice: notice.test(headline),
  };
  evidenceCache.set(article, evidence);
  return evidence;
}

export function sameIssueEvent(a, b) {
  if (!a?.canonical || !b?.canonical || a.brand !== b.brand || a.brandRisk !== b.brandRisk) return false;
  if (a.reportSubject && b.reportSubject && a.reportSubject !== b.reportSubject) return false;
  if (a.series && b.series && a.series !== b.series) return false;
  for (const key of Object.keys(a.periods)) {
    if (a.periods[key].size && b.periods[key].size && !commonCount(a.periods[key], b.periods[key])) return false;
  }
  const age = a.timestamp !== null && b.timestamp !== null ? Math.abs(a.timestamp - b.timestamp) / day : null;
  if (age !== null && age > 7) return false;
  if ((a.daily || b.daily) && age !== 0) return false;
  const sharedNamed = commonCount(a.named, b.named);
  if (a.named.size && b.named.size && !sharedNamed) return false;
  if (age !== null && age <= 3 && sharedNamed && commonCount(a.shares, b.shares) && !a.daily && !b.daily
      && commonCount(a.tokens, b.tokens) >= 2) return true;
  const sharedFacts = commonCount(a.facts, b.facts);
  if (a.facts.size && b.facts.size && !sharedFacts) return false;
  if (a.compact === b.compact && a.compact.length >= 16) return true;
  const short = a.compact.length < b.compact.length ? a : b;
  const long = short === a ? b : a;
  if (short.truncated && short.compact.length >= 28 && long.compact.startsWith(short.compact)) return true;
  const shared = commonCount(a.tokens, b.tokens);
  const tokenRatio = shared / Math.max(1, Math.min(a.tokens.size, b.tokens.size));
  const similarity = 2 * commonCount(a.grams, b.grams) / Math.max(1, a.grams.size + b.grams.size);
  if (shared >= 2 && tokenRatio >= 0.65 && similarity >= 0.52) return true;
  // Different descriptions of a loss can share the issuer, investment target and amount.
  if (age !== null && age <= 3 && sharedNamed && sharedFacts && !a.brand &&
      [a, b].every(item => /투자|투입|공모자금|전환사채/.test(item.compact)) &&
      [...a.facts].some(value => /[억조]$/.test(value) && b.facts.has(value))) {
    const target = /[가-힣a-z]{2,}(?:채널|사업단|사업부|프로젝트|펀드|플랫폼|리조트|개발사업)$/;
    if ([...a.tokens, ...b.tokens].some(token => target.test(token) && a.compact.includes(token) && b.compact.includes(token))) return true;
  }
  // Several outlets rewrite one company announcement under different headlines. Only a single
  // named company, no risk wording, and a shared headline anchor (amount, place, count) qualify.
  if (age !== null && age <= 2 && a.named.size === 1 && b.named.size === 1 && sharedNamed === 1
      && !a.risk && !b.risk && !a.brand && !a.notice && !b.notice) {
    if ((commonCount(a.actions, b.actions) && (sharedFacts || shared)) || shared >= 2) return true;
  }
  // A regulator or industry release names no company, but every outlet keeps its exact tally.
  if (age !== null && age <= 1 && !a.named.size && !b.named.size && !a.notice && !b.notice
      && !a.brand && commonCount(a.actions, b.actions) && commonCount(a.counts, b.counts)) return true;
  // A topic or company alone is only a search bucket, never proof of the same event.
  if (age === null || age > 3 || !commonCount(a.actions, b.actions)) return false;
  if (sharedNamed && shared >= 3 && tokenRatio >= 0.5 && similarity >= 0.3) return true;
  if (sharedNamed >= 2 && shared >= 2 && similarity >= 0.25) return true;
  if (sharedFacts && shared >= 2 && similarity >= 0.25 && (sharedNamed || (a.actions.has("fraud") && b.actions.has("fraud")))) return true;
  return false;
}
