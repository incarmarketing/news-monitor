export const toneChartSeries = [
  { key: "negative", label: "부정", color: "#b33739" },
  { key: "caution", label: "주의", color: "#ad6b28" },
  { key: "neutral", label: "중립", color: "#787b7c" },
  { key: "positive", label: "긍정", color: "#7b901c" },
].map(item => ({ ...item, series: [item] }));

const seriesCount = (row, key) => Math.max(0, Number(row[key]) || 0);
const toneCount = (row, key) => key === "total"
  ? toneChartSeries.reduce((sum, item) => sum + seriesCount(row, item.key), 0)
  : seriesCount(row, key);

export function tonePanelStats(rows, key) {
  return rows.reduce((result, row) => {
    const count = toneCount(row, key);
    return { total: result.total + count, days: result.days + (count > 0 ? 1 : 0) };
  }, { total: 0, days: 0 });
}

export const mediaDefaultDays = phone => phone ? 7 : 30;

export function dailyToneWindow(rows, tone, offset = 0) {
  const pages = Math.max(1, Math.ceil(rows.length / 7));
  const fromEnd = Math.min(Math.max(0, offset), pages - 1);
  const end = rows.length - fromEnd * 7;
  const value = row => toneCount(row, tone);
  return {
    days: rows.slice(Math.max(0, end - 7), end).map(row => ({ date: row.date, count: value(row) })),
    max: rows.reduce((max, row) => Math.max(max, value(row)), 0),
    fromEnd, pages,
  };
}
