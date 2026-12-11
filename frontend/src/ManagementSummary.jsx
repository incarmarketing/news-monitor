import { Building2, FilePenLine, Megaphone, Users, WalletCards } from "lucide-react";
import { keywordGroups } from "./data";

const asArray = value => Array.isArray(value) ? value : [];
const moneyLabel = value => `${Number(value || 0).toLocaleString("ko-KR")}원`;

function SummaryStatCard({ icon: Icon, label, value }) {
  return <article className="stat-card"><Icon aria-hidden="true"/><span>{label}</span><b>{value}</b></article>;
}

export default function ManagementSummary({ management = {}, operations = {}, registry, loading = false, StatCard = SummaryStatCard, formatMoney = moneyLabel }) {
  const rows = key => asArray(management[key]).length ? management[key] : asArray(operations[{ media: "mediaRelations", reporters: "reporters", ads: "ads" }[key]]);
  const totalAd = rows("ads").reduce((sum, row) => sum + Number(row.amount || 0), 0);
  const values = [
    [Building2, "당사 보도 매체", `${(registry?.media?.length ?? rows("media").length).toLocaleString("ko-KR")}곳`],
    [Users, "확인된 작성 기자", `${(registry?.reporters?.length ?? rows("reporters").length).toLocaleString("ko-KR")}명`],
    [WalletCards, "광고비 누적", formatMoney(totalAd)],
    [Megaphone, "문맥 규칙", `${keywordGroups.length}개 그룹`],
    [FilePenLine, "분류 피드백", `${asArray(operations.feedback).length.toLocaleString("ko-KR")}건`],
  ];
  return <section className="management-summary" data-mobile-folder="운영 지표" aria-hidden={loading || undefined}>{values.map(([Icon, label, value]) => <StatCard key={label} icon={Icon} label={label} value={loading ? <span className="management-summary-placeholder">{value}</span> : value}/>)}</section>;
}
