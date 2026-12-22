import assert from 'node:assert/strict';
import test from 'node:test';
import { collapsePortalArticleAliases } from '../src/articleAliases.js';
import { normalizeMonitoringSourceRows } from '../src/liveData.js';
import { articleMatchesDeepLink } from '../src/routeUtils.js';

test('publisher feed posts never enter live monitoring, but syndicated articles still do', () => {
  const base = { title:'GA 수수료 체계 개편', category:'industry', tone:'neutral',
    report_date:'2026-12-16', source:'쿠키뉴스', link:'https://news.google.com/rss/articles/news' };
  const feed = 'https://www.kukinews.com/feed/kuk202612110157';
  for (const row of [{link:feed}, {link:feed.replace('/feed/', '/%66eed/')},
    {raw:{_original_url:feed}}, {status:'excluded_feed'}]) {
    assert.equal(normalizeMonitoringSourceRows([{...base,...row}]).length, 0);
  }
  for (const link of [base.link, 'https://www.kukinews.com/article/view/kuk202611100178?ref=/feed/']) {
    assert.equal(normalizeMonitoringSourceRows([{...base,link}]).length, 1);
  }
});

test('one Fins article across watch and scheduled collection, including saved IDs and portal aliases', () => {
  const daily = { article_hash:'daily', title:'피델리티는 현대해상, 머스트는 인카금융…보험株 주목하는 기관들',
    source:'보험매일', link:'https://www.fins.co.kr/news/articleView.html?idxno=110948',
    report_slot:'13', pub_date:'2026-12-14T00:29:22Z', category:'own', tone:'caution' };
  const watch = { ...daily, article_hash:'watch', link:daily.link.replace('https:', 'http:'),
    report_slot:'watch', pub_date:'2026-12-14T00:30:00Z', articleAliases:[{articleHash:'legacy'}] };
  const rss = { ...daily, article_hash:'portal', link:'https://news.google.com/rss/articles/fins' };
  for (const rows of [[watch,daily], [daily,watch], [rss,watch,daily]]) {
    const result = normalizeMonitoringSourceRows(rows);
    assert.equal(result.length,1);
    assert.equal(result[0].link,daily.link);
    for (const id of ['daily','watch','legacy', ...rows.map(row=>row.article_hash)]) {
      assert.ok(articleMatchesDeepLink(result[0],id));
    }
    assert.ok(articleMatchesDeepLink(result[0],'',watch.link));
  }
});

test('policy coverage keeps each publisher ID and both links before regulator title deduplication', () => {
  const daily = {article_hash:'policy-daily', category:'regulation', tone:'caution', source:'보험매일',
    pub_date:'2026-12-02T01:00:00Z', title:'수수료 규제 앞둔 연말, 절판 경쟁 심화하나',
    link:'https://www.fins.co.kr/news/articleView.html?idxno=110782'};
  const live = {...daily,article_hash:'policy-live',link:daily.link.replace('https:', 'http:')};
  const followup = {...daily,article_hash:'policy-followup',link:daily.link+'1'};
  for(const input of [[live,daily,followup],[daily,live,followup]]) {
    const rows = normalizeMonitoringSourceRows(input);
    assert.equal(rows.length,2);
    assert.equal(rows[0].link,daily.link);
    assert.ok(articleMatchesDeepLink(rows[0],'policy-live'));
    assert.ok(articleMatchesDeepLink(rows[0],'policy-daily'));
    assert.ok(!articleMatchesDeepLink(rows[0],'policy-followup'));
  }
});

test('indexed publisher URLs do not merge other publishers or article IDs, or drop a negative', () => {
  const link='https://www.insjournal.co.kr/news/articleView.html?idxno=1432';
  const alternate=link.replace('https:', 'http:');
  for(const other of [alternate+'3', alternate.replace('insjournal','fins'),alternate+'&version=2',
    alternate.replace('articleView','articleList')]) {
    assert.equal(collapsePortalArticleAliases([{link},{link:other}]).length,2);
  }
  const [row] = collapsePortalArticleAliases([{link,tone:'중립'},{link:alternate,tone:'부정'}]);
  assert.equal(row.tone,'부정');
});

test('two address forms of one publisher story are one article and keep the tone that was read', () => {
  const title='[더밸류 브리핑] 오늘의 금융계 소식...인카금융서비스·팀네이버';
  const read={title,link:'http://www.thevaluenews.co.kr/news/view.php?idx=204690',tone:'긍정',aiContext:{evidence:'성동구청에 성금 1000만원을 전달했다.'}};
  const bare={title,link:'https://www.thevaluenews.co.kr/news/204690',tone:'중립',aiContext:{evidence:''}};
  for (const rows of [[read,bare],[bare,read]]) {
    const result=collapsePortalArticleAliases(rows);
    assert.equal(result.length,1);
    assert.equal(result[0].tone,'긍정');
  }
  assert.equal(collapsePortalArticleAliases([read,{...bare,link:bare.link+'1'}]).length,2);
  const nocut='https://www.nocutnews.co.kr/news/6586657?utm_source=naver&utm_campaign=';
  assert.equal(collapsePortalArticleAliases([{title,link:nocut+'1'},{title,link:nocut+'2'}]).length,1);
});

const headline = '"인카금융 3708명 위반해도 영업정지 피할 수 있나"…금융위 GA 과징금 개정안 논란';
test('a registered feed copy follows its publisher even after a correction, but not if disputed', () => {
  const feed = { ...portal, title:'수정 전 제목', date:'2026-11-24' };
  const saved = { ...original, articleAliases:[{articleHash:feed.articleHash, link:feed.link}] };
  assert.deepEqual(collapsePortalArticleAliases([feed, saved]), [saved]);
  assert.equal(collapsePortalArticleAliases([feed, saved, {...saved, link:saved.link+'1'}]).length, 3);
});

test('match short personnel notices and edited quote cutoffs only with corroborating timestamps', () => {
  const title = '[인사] 인카금융서비스';
  const rss = { ...portal, title, pubDate:'2026-11-25T07:40:01Z' };
  assert.equal(collapsePortalArticleAliases([{...original,title}, rss]).length, 1);
  assert.equal(collapsePortalArticleAliases([{...original,title}, {...portal,title}]).length, 2);
  const cut = '사망보험금 최대 4배·진단금 100% 선지급… ABL생명, 종신보험 4종';
  const full = { ...portal, title:cut+" '보장 차별화'", pubDate:original.pubDate };
  assert.equal(collapsePortalArticleAliases([{...original,title:cut},full]).length, 1);
  assert.equal(collapsePortalArticleAliases([{...original,title:cut},{...full,title:cut+' 후속'}]).length, 2);
});
const original = { articleHash:'original', title:'"인카금융 3708명 위반해도 영업정지 피할 수 있나"…금융위 GA 과징금 ...', source:'녹색경제신문', date:'2026-11-25', pubDate:'2026-11-25T07:40:00Z', link:'https://www.greened.kr/news/articleView.html?idxno=355569' };
const portal = { ...original, articleHash:'portal', title:`${headline} - 녹색경제신문`, pubDate:'2026-11-25T07:40:22Z', link:'https://news.google.com/rss/articles/copy?oc=5' };

test('a late monthly share table requires one exact original including month and percentage', () => {
  const title = '[11월 생보사 GA M/S] 삼성생명…지에이코리아 15.2% 1위, 나머지 모두 한 자릿수';
  const direct = { ...original, title, pubDate:'2026-11-25T02:00:00Z' };
  const rss = { ...portal, title, pubDate:'2026-11-25T04:21:11Z' };
  const result = collapsePortalArticleAliases([rss, direct]);
  assert.equal(result.length, 1);
  assert.equal(result[0].link, direct.link);
  assert.equal(result[0].articleAliases[0].link, rss.link);
  assert.equal(collapsePortalArticleAliases([direct, rss, { ...direct, link:direct.link+'2' }]).length, 3);
  for (const changes of [{ title:title.replace('15.2%', '15.3%') }, { title:title.replace('11월', '10월') }, { pubDate:'2026-11-25T05:00:00Z' }]) {
    assert.equal(collapsePortalArticleAliases([direct, { ...rss, ...changes }]).length, 2);
  }
});

test('long complete titles tolerate delayed RSS but never another publisher or an ambiguous original', () => {
  const canonical = { ...original, title:headline };
  const delayed = { ...portal, pubDate:'2026-11-25T07:58:39Z' };
  assert.equal(collapsePortalArticleAliases([canonical, delayed]).length, 1);
  assert.equal(collapsePortalArticleAliases([canonical, { ...delayed, source:'보험매일' }]).length, 2);
  assert.equal(collapsePortalArticleAliases([canonical, delayed, { ...canonical, link:canonical.link+'2' }]).length, 3);
  assert.equal(collapsePortalArticleAliases([canonical, { ...delayed, pubDate:'2026-11-25T08:10:00Z' }]).length, 2);
});

test('the GA commission story is one original despite a 19-second minute-boundary difference', () => {
  const original = { articleHash:'commission-original', title:'[GA 수수료 대전환②] 상장 GA 실적 최대치…내년 하반기 이연 수당 부담...', source:'뉴스투데이', date:'2026-11-25', pubDate:'2026-11-24T21:42:00Z', link:'https://www.news2day.co.kr/article/20261124500202' };
  const fullTitle = '[GA 수수료 대전환②] 상장 GA 실적 최대치…내년 하반기 이연 수당 부담 본격화';
  const portal = { ...original, articleHash:'commission-portal', title:`${fullTitle} - 뉴스투데이`, pubDate:'2026-11-24T21:41:41Z', link:'https://news.google.com/rss/articles/commission' };
  const result = collapsePortalArticleAliases([portal, original]);
  assert.equal(result.length, 1);
  assert.equal(result[0].link, original.link);
  assert.equal(result[0].title, fullTitle);
  assert.equal(result[0].articleAliases[0].articleHash, portal.articleHash);
  assert.deepEqual(collapsePortalArticleAliases(result), result);
  assert.equal(collapsePortalArticleAliases([original, { ...portal, title:portal.title.replace('②', '①') }]).length, 2);
  for (const pubDate of ['2026-11-24T21:41:00Z', '2026-11-24T21:43:00Z']) assert.equal(collapsePortalArticleAliases([original, { ...portal, pubDate }]).length, 2);
});

test('nearby seconds never resolve ambiguous publisher IDs or different series episodes', () => {
  const boundary = { ...portal, pubDate:'2026-11-25T07:39:41Z' };
  assert.equal(collapsePortalArticleAliases([original, boundary]).length, 1);
  assert.equal(collapsePortalArticleAliases([original, boundary, { ...original, link:original.link+'2', pubDate:'2026-11-25T07:39:59Z' }]).length, 3);
  assert.equal(collapsePortalArticleAliases([original, { ...boundary, source:'보험매일' }]).length, 2);
});

test('verified long truncated title, same publisher and minute resolves to the full headline and original URL', () => {
  const rows = collapsePortalArticleAliases([portal, original]);
  assert.equal(rows.length, 1);
  assert.equal(rows[0].link, original.link);
  assert.equal(rows[0].articleHash, 'original');
  assert.equal(rows[0].title, headline);
  assert.equal(rows[0].articleAliases[0].articleHash, 'portal');
  assert.deepEqual(collapsePortalArticleAliases(rows), rows);
});

test('ambiguous follow-up titles or different original IDs are never combined', () => {
  assert.equal(collapsePortalArticleAliases([original, portal, {...portal, articleHash:'follow-up', link:`${portal.link}2`, title:`${headline} 후속 조치`}]).length, 3);
  assert.equal(collapsePortalArticleAliases([original, portal, {...original, articleHash:'original2', link:original.link.replace('355569','355570')}]).length, 3);
});

test('truncated matches require known publisher, explicit same minute, same day and a long prefix', () => {
  for (const change of [{source:'다른 언론사'}, {pubDate:'2026-11-25T07:41:22Z'}, {pubDate:'2026-11-25'}, {pubDate:'2026-11-25 16:40:00'}, {date:'2026-11-24'}, {title:'인카금융 ...'}]) {
    assert.equal(collapsePortalArticleAliases([original, {...portal, ...change}]).length, 2, JSON.stringify(change));
  }
  assert.equal(collapsePortalArticleAliases([original, {...portal, title:original.title}]).length, 2);
});

test('large full-title batches do not scan unrelated timed-prefix candidates', () => {
  const rows=Array.from({length:5000},(_,i)=>[
    {...original,articleHash:`o${i}`,title:`${headline} ${i}`,link:`${original.link}${i}`},
    {...portal,articleHash:`p${i}`,title:`${headline} ${i}`,link:`${portal.link}${i}`},
  ]).flat();
  assert.equal(collapsePortalArticleAliases(rows).length,5000);
});

test('29-character Korean headline keeps one original despite its truncated search title', () => {
  const original = {articleHash:'fntimes-original',source:'한국금융신문',date:'2026-11-30',pubDate:'2026-11-29T15:00:00Z',title:'인카금융서비스 발 GA 제재 전운…정상영업 설계사 피해 최소화 한목소...',link:'https://www.fntimes.com/html/view.php?ud=2026112923185127708a55064dd1_18'};
  const fullTitle = '인카금융서비스 발 GA 제재 전운…정상영업 설계사 피해 최소화 한목소리 [금융당국 GA 정책 점검 - ①]';
  const portal = {...original,articleHash:'fntimes-portal',title:`${fullTitle} - 한국금융신문`,link:'https://news.google.com/rss/articles/fntimes-portal?oc=5'};
  const result = collapsePortalArticleAliases([portal,original]);
  assert.equal(result.length,1);
  assert.equal(result[0].title,fullTitle);
  assert.equal(result[0].link,original.link);
  assert.equal(result[0].articleAliases[0].articleHash,portal.articleHash);
  for (const patch of [{source:'보험매일'},{pubDate:'2026-11-29T15:01:00Z'},{date:'2026-11-29'},{pubDate:''}]) assert.equal(collapsePortalArticleAliases([original,{...portal,...patch}]).length,2);
  assert.equal(collapsePortalArticleAliases([original,portal,{...portal,link:portal.link+'2',title:fullTitle+' 후속 조치'}]).length,3);
});

test('identical full headlines with known different publication times remain distinct', () => {
  assert.equal(collapsePortalArticleAliases([{...original,title:headline},{...portal,pubDate:'2026-11-25T08:40:00Z'}]).length,2);
});

test('image assets cannot become the canonical article URL', () => {
  for (const link of ['https://www.greened.kr/photo.jpg', 'https://www.greened.kr/image_popup.php?id=123']) {
    const rows = collapsePortalArticleAliases([portal, {...original, link}]);
    assert.equal(rows.length, 2);
    assert.equal(rows[0].link, portal.link);
    assert.equal(rows[0].articleAliases, undefined);
  }
});

test('one delayed Herald original with two Google URLs, even in a mixed publisher feed', () => {
  const title = '인카금융서비스, 성동구청에 성금 1000만원 기부…“이웃에게 새 희망되길”';
  const direct = { source:'헤럴드경제', date:'2026-12-14', title:title.slice(0,-2)+'...', articleHash:'direct',
    link:'https://biz.heraldcorp.com/article/10968487?ref=naver', pubDate:'2026-12-14T14:44:00+09:00' };
  const variants = ['desktop','mobile'].map(id => ({ ...direct, articleHash:id, pubDate:'2026-12-14T01:46:25Z',
    title:title+' - 헤럴드경제', link:'https://news.google.com/rss/articles/'+id }));
  for (const row of [direct, { ...direct, title }]) {
    const result = collapsePortalArticleAliases([...variants, row]);
    assert.equal(result.length, 1);
    assert.equal(result[0].title, title);
    assert.equal(result[0].link, direct.link);
    assert.deepEqual(result[0].articleAliases.map(a => a.articleHash).sort(), ['desktop', 'mobile']);
  }
  assert.equal(collapsePortalArticleAliases([{...direct, title:'다른 보험사 소식입니다'}, ...variants]).length, 2);
  for (const change of [{source:'보험매일'}, {title:title.replace('1000','2000')}, {title:title+' 후속 취재'}, {pubDate:'2026-12-14T06:46:25Z'}]) {
    assert.equal(collapsePortalArticleAliases([direct, {...variants[0], ...change}]).length, 2);
  }
  assert.equal(collapsePortalArticleAliases([direct, variants[0], {...direct, link:direct.link+'2'}]).length, 3);
  assert.equal(collapsePortalArticleAliases([direct, variants[0], {...variants[1], title:title.slice(0,-2)+'다”'}]).length, 3);
});

test('regenerated portal URLs collapse only with complete same-minute publisher headlines', () => {
  const second = { ...portal, articleHash:'portal2', link:portal.link+'2' };
  const result = collapsePortalArticleAliases([second, portal]);
  assert.equal(result.length, 1);
  assert.equal(result[0].link, portal.link);
  assert.equal(result[0].articleAliases[0].articleHash, 'portal2');
  assert.equal(collapsePortalArticleAliases([portal, { ...second, pubDate:'2026-11-25T07:41:00Z' }]).length, 2);
  assert.equal(collapsePortalArticleAliases([portal, { ...second, title:original.title }]).length, 2);
});
