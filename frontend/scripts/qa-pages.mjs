import { setTimeout as delay } from "node:timers/promises";

// A Pages deployment can briefly return HTTP 200 with an empty, padded or partial file.
export function documentProblem(html, dashboard = false) {
  if (!html.trim() || html.includes("\0")) return "empty or NUL-filled HTML";
  if (!/<\/body\s*>/i.test(html) || !/<\/html\s*>/i.test(html)) return "incomplete HTML";
  if (dashboard && (!/\bid=["']root["']/i.test(html) || !/<script\b[^>]*\bsrc=/i.test(html))) {
    return "missing dashboard bootstrap";
  }
  return "";
}

const temporaryStatus = status => [404, 408, 429].includes(status) || status >= 500;
const temporaryNetwork = /net::ERR_(?:CONNECTION_(?:CLOSED|RESET|TIMED_OUT)|TIMED_OUT|NETWORK_CHANGED|EMPTY_RESPONSE|HTTP2_PROTOCOL_ERROR|CONTENT_LENGTH_MISMATCH|INCOMPLETE_CHUNKED_ENCODING)/;

export async function openDashboard(page, target, {
  retryDelays = [1500, 4000], waitUntil = "domcontentloaded", timeout = 30000, onRetry,
} = {}) {
  const url = new URL(target);
  const asset = request => ["script", "stylesheet"].includes(request.resourceType())
    && new URL(request.url()).origin === url.origin;
  let issue = "";
  const onResponse = response => {
    if (asset(response.request()) && temporaryStatus(response.status())) {
      issue = "asset HTTP " + response.status() + ": " + new URL(response.url()).pathname;
    }
  };
  const onFailure = request => {
    const error = request.failure()?.errorText || "";
    if (asset(request) && temporaryNetwork.test(error)) issue = error;
  };
  page.on("response", onResponse);
  page.on("requestfailed", onFailure);
  try {
    for (let attempt = 0; ; attempt++) {
      issue = "";
      try {
        const response = await page.goto(url.href, { waitUntil, timeout });
        if (!response) throw new Error("No dashboard response");
        if (!response.ok()) {
          if (!temporaryStatus(response.status())) throw new Error("Dashboard HTTP " + response.status());
          issue = "dashboard HTTP " + response.status();
        } else {
          const problem = documentProblem(await response.text(), true);
          if (!problem && !issue) return response;
          issue = problem || issue;
        }
      } catch (error) {
        if (!temporaryNetwork.test(error.message)) throw error;
        issue = error.message.split("\n")[0];
      }
      if (attempt >= retryDelays.length) throw new Error("Dashboard unavailable: " + issue);
      console.warn("Retry dashboard load " + (attempt + 1) + ": " + issue);
      onRetry?.();
      await delay(retryDelays[attempt]);
      url.searchParams.set("qa", String(Date.now()) + "-" + (attempt + 1));
    }
  } finally {
    page.off("response", onResponse);
    page.off("requestfailed", onFailure);
  }
}
