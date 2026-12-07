const OWN_NAME = /인카\s*금융(?:\s*서비스)?/i;
const CREDIT_COMPANY = "(?:인카\\s*금융\\s*서비스|인카\\s*금융)(?:\\s*(?:상품전략연구소|홍보실|마케팅팀))?";
const CREDIT_END = "(?=$|[\\s)\\]}>.,;·/|])";
const SOURCE_CREDIT = new RegExp(
  `(?:(?:자료\\s*(?:협조|제공|출처)|사진\\s*(?:제공|출처)|이미지\\s*(?:제공|출처))\\s*[:=：]?|(?:사진|이미지|출처|제공)\\s*[:=：])\\s*(?:㈜|\\(주\\))?\\s*${CREDIT_COMPANY}${CREDIT_END}|(?:^|[\\n(\\[{<])\\s*${CREDIT_COMPANY}\\s*(?:(?:사진|자료|이미지)\\s*)?제공\\s*(?=$|[)\\]}>])`,
  "gim",
);

export function stripSourceCredits(value) {
  return String(value || "").replace(/<[^>]+>/g, " ").replace(/&nbsp;|&#160;/g, " ").replace(SOURCE_CREDIT, " ");
}

function sourceValues(article = {}) {
  const raw = article.raw && typeof article.raw === "object" ? article.raw : {};
  return [article.title, article.description, article.content, article.body, raw.title, raw.description, raw.content, raw.body].filter(Boolean);
}

export function hasSubstantiveOwnEvidence(article = {}) {
  return sourceValues(article).some(value => OWN_NAME.test(stripSourceCredits(value)));
}

export function isCreditOnlyCompanyReference(article = {}) {
  if (hasSubstantiveOwnEvidence(article)) return false;
  const context = article.aiContext || article.ai_context || article.raw?._ai_context || {};
  return context.provider === "rules:source-credit-v1" || article.classification_provider === "rules:source-credit-v1"
    || sourceValues(article).some(value => OWN_NAME.test(String(value)));
}
