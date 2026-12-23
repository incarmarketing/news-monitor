"""Score, classify, cluster, and summarize news articles before AI analysis."""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
from collections import Counter

import deterministic_risk
import insurance_scope


OWN_NAMES = ["인카금융", "인카금융서비스"]
SHORT_INCAR_PATTERN = re.compile(r"(?<![0-9A-Za-z가-힣])인카(?![0-9A-Za-z가-힣])", re.I)

REGULATION_WORDS = [
    "금감원", "금융위", "금융감독원", "금융소비자보호", "규제", "법안", "1200%",
    "정착률", "공시", "보험업법", "감독", "제재", "처분", "GA 내부통제",
    "근로자성", "특수고용", "설계사 고용", "수수료", "불완전판매",
]

GA_COMPETITOR_WORDS = [
    "굿리치", "에이플러스에셋", "리치앤코", "한화생명금융서비스", "마이금융파트너",
    "DB금융서비스", "메가", "메가금융서비스", "글로벌금융판매", "지에이코리아", "GA코리아",
    "한국보험금융", "프라임에셋", "리더스금융판매", "유퍼스트",
    "피플라이프", "메트라이프금융서비스", "삼성생명금융서비스", "메트리치",
    "더블유에셋", "라이프원", "더비전에셋", "DB MnS", "유금융서비스",
    "글로벌금융판매AGENCY", "인블룸에셋", "더베스트금융서비스",
    "동양생명금융서비스", "더비금융서비스", "에즈금융서비스", "맘스",
    "베라금융서비스", "서울법인재무설계센터", "시에프에셋", "에이비엘라이프",
    "우리인슈맨라이프", "인슈코아", "인스밸리", "인포유금융서비스",
]
INSURER_WORDS = [
    "삼성생명", "한화생명", "교보생명", "신한라이프", "미래에셋생명",
    "KB라이프생명", "NH농협생명", "농협생명", "흥국생명", "동양생명",
    "ABL생명", "AIA생명", "라이나생명", "메트라이프생명", "DB생명",
    "KDB생명", "하나생명", "IBK연금",
    "삼성화재", "현대해상", "DB손해보험", "DB손보", "KB손해보험", "KB손보",
    "메리츠화재", "한화손해보험", "한화손보", "흥국화재", "롯데손해보험",
    "롯데손보", "NH농협손해보험", "농협손보", "MG손해보험", "AXA손해보험",
    "악사손보", "AIG손해보험", "캐롯손해보험", "카카오페이손해보험",
]
COMPETITOR_WORDS = GA_COMPETITOR_WORDS + INSURER_WORDS
_INSURER_SUBJECTS = (*INSURER_WORDS, "카카오페이손보", "AXA손보", "DB생보", "KB라이프",
                     "푸본현대생명", "iM라이프", "IM라이프")
_AGENCY_SUBJECTS = tuple(name for name in GA_COMPETITOR_WORDS if name not in {"메가", "맘스"}) + (
    "키움에셋플래너", "아이에프에이", "서울법인금융센터", "지금융코리아",
)

AMBIGUOUS_COMPETITOR_WORDS = {"메가"}

DOMAIN_CONTEXT_WORDS = [
    "보험", "보험사", "생명보험", "손해보험", "보험대리점", "법인보험대리점",
    "GA", "보험GA", "보험설계사", "설계사", "전속설계사", "전속 설계사",
    "GA설계사", "GA 설계사", "보험모집인", "보험 모집인", "모집인",
    "영업가족", "금융서비스",
    "금감원", "금융감독원", "금융위", "금융위원회", "보험업법", "1200%",
    "수수료", "정착지원금", "불완전판매", "내부통제",
]

INDUSTRY_WORDS = [
    "보험", "보험사", "GA", "보험설계사", "설계사", "전속설계사",
    "전속 설계사", "GA설계사", "GA 설계사", "보험모집인", "보험 모집인",
    "생명보험", "손해보험", "보험대리점", "프로모션", "보험 영업",
    "보험금", "보험료",
]

MAJOR_PRESS = [
    "조선", "중앙", "동아", "한국경제", "매일경제", "서울경제", "서울신문",
    "연합뉴스", "이데일리", "뉴스1", "머니투데이", "디지털투데이",
    "한국금융신문", "더벨", "비즈워치", "아주경제", "경향신문",
]

NEGATIVE_WORDS = [
    "불법", "갑질", "사기", "횡령", "과징금", "고발", "논란", "압수수색",
    "제재", "하락", "최하위", "악화", "감소", "부진", "위반", "리스크",
    "급락", "추락", "관리부실", "관리 부실", "무단", "징계", "소송",
    "오류", "먹통", "기관주의", "경고", "조사", "검사", "점검", "전격",
    "보따리", "과열", "영업 관행", "정착지원금", "이직", "턴다",
]

SEVERE_NEGATIVE_WORDS = [
    "불법", "갑질", "사기", "사칭", "횡령", "배임", "고발", "압수수색",
    "제재", "처분", "과징금", "과태료", "기관주의", "위반", "징계",
    "소송", "논란", "스캔들", "피해", "민원", "고객 DB", "고객DB",
    "고객정보", "개인정보", "불완전판매", "관리부실", "관리 부실",
    "무단", "먹통", "오류",
]

PREVENTIVE_SECURITY_WORDS = [
    "예방", "사전예방", "사전 예방", "보완", "보안 강화", "보안 체계",
    "보안 역량", "취약점 점검", "가입", "회원사", "대응훈련",
]

SECURITY_RISK_WORDS = [
    "해킹", "침해", "정보보안", "개인정보", "고객정보", "금융보안원",
    "보안", "사이버", "취약점",
]

DIRECT_SECURITY_INCIDENT_WORDS = [
    "유출", "발생", "확인", "다크웹", "피해 확산", "사고 발생", "해킹 발생",
    "해킹당", "침해사고 발생", "개인정보 유출", "고객정보 유출",
]

CAUTION_WORDS = [
    "하락", "급락", "약세", "추락", "낙폭", "신저가", "최하위", "악화",
    "감소", "부진", "리스크", "경고", "조사", "검사", "점검", "전격",
    "보따리", "과열", "영업 관행", "정착지원금", "정착률", "이직", "수수료",
    "환수", "부담", "둔화", "후퇴", "우려", "경계감",
]

POSITIVE_WORDS = [
    "성장", "증가", "수상", "최고", "1위", "흑자", "강세", "신기록",
    "상승", "혁신", "급증", "호조", "개선", "안정", "개척", "돌파",
    "사회공헌", "기부", "후원", "지원", "협약", "최다", "우수", "인증",
    "배출", "완전판매", "전문성", "성과", "선도", "기록", "호실적", "양호",
    "회복",
]

CSR_CONTEXT_WORDS = ["사회공헌", "기부", "후원", "봉사", "지원", "캠페인", "협약"]

REPUTATION_WORDS = ["브랜드평판", "평판", "1위", "순위", "수성"]

RISK_CONTEXT_WORDS = [
    "금감원", "금융감독원", "금융위", "제재", "과태료", "기관주의", "검사",
    "점검", "조사", "논란", "고발", "소송", "불완전판매", "내부통제",
    "정착지원금", "이직", "보따리", "전격 점검", "영업 관행", "관리 부실",
]

SETTLEMENT_SUPPORT_CONTEXT_WORDS = [
    "정착지원금", "1200% 룰", "1200%룰", "판매수수료 상한", "수수료 상한",
    "보험GA협회", "정보공시", "GA들", "초대형 GA", "설계사 유치",
    "스카우트 경쟁",
]

SETTLEMENT_SUPPORT_SEVERE_WORDS = [
    "불법", "사기", "횡령", "제재", "처분", "과징금", "과태료", "기관주의",
    "검사", "조사", "고발", "소송", "불완전판매", "내부통제", "관리 부실",
    "약탈", "스캔들", "위반",
]

INVESTMENT_DOWNGRADE_CONTEXT_WORDS = [
    "투자의견", "목표주가", "목표가", "증권가", "리포트", "애널리스트",
    "매수", "보유", "홀드", "중립", "매도", "밸류에이션", "주가",
]

INVESTMENT_DOWNGRADE_WORDS = [
    "하향", "하향 조정", "낮아졌다", "낮췄다", "낮추", "후퇴", "매수 접",
    "매수 의견 후퇴", "상승 여력 제한", "추가 상승 여력은 제한", "밸류에이션 부담",
    "성장 모멘텀 둔화", "보수적인 시각", "경계감", "고평가", "과열",
]

STOCK_DECLINE_CONTEXT_WORDS = [
    "주가", "증시", "코스피", "코스닥", "상장", "시총", "시가총액", "거래",
]

STOCK_DECLINE_WORDS = [
    "하락", "급락", "약세", "낙폭", "신저가", "부진", "조정", "매도",
]

STOCK_LISTING_NOISE_TITLE_WORDS = [
    "52주 최저가", "52주 최고가", "장중 신저가", "장중 신고가",
    "강세 토픽", "약세 토픽", "특징주", "오전 이슈 [보험]",
]

POSITIVE_RANKING_WORDS = ["브랜드평판", "1위", "수상", "선정", "최고", "선두", "최다"]

PHOTO_SPORTS_NOISE_WORDS = [
    "포토", "화보", "갤러리", "골프", "여자오픈", "오픈", "라운드", "최종라운드",
    "1번홀", "홀에서", "리조트", "파72", "우승상금", "순위를 올린다",
    "프로야구", "프로농구", "프로배구", "KBO", "키움 감독", "두산", "마무리 투수",
    "더블 스토퍼", "선발투수", "타자", "홈런", "연패", "승리투수",
]

OWN_SPONSORED_SPORTS_TRIGGERS = [
    "인카금융 더헤븐 마스터즈", "인카금융 더 헤븐 마스터즈", "인카금융서비스 더헤븐 마스터즈",
    "인카금융 더 헤븐", "인카금융 더헤븐", "더헤븐CC", "더 헤븐",
    "KLPGA", "골프", "라운드", "티샷", "버디", "이글", "스윙", "선두", "공동", "순위",
    "우승", "상금", "홀", "언더파", "타수", "선수",
]

OWN_SPONSORED_SPORTS_KEEP_TERMS = [
    "기부", "확정형 기부", "사회공헌", "브랜드", "협약", "인카금융서비스가",
    "인카금융서비스는", "인카금융이", "인카금융은", "홍보", "마케팅", "ESG",
]

MATERIAL_CAUTION_CONTEXT_WORDS = [
    "투자의견", "목표주가", "목표가", "주가", "하향", "급락", "자본성증권",
    "발행 뚝", "자본 확충", "경영개선", "매각", "불완전판매", "보험사기",
    "금감원", "금융감독원", "금융위", "제재", "과태료", "소송", "민원",
    "손해율", "수수료", "규제", "1200% 룰", "정착지원금", "공시",
]

MATERIAL_BUSINESS_CONTEXT_WORDS = DOMAIN_CONTEXT_WORDS + MATERIAL_CAUTION_CONTEXT_WORDS + [
    "보험료", "보험금", "계약", "상품", "실손", "생명보험", "손해보험", "GA",
    "설계사", "대리점", "금융서비스", "실적", "영업", "채권", "증권",
]

SHORT_INCAR_BUSINESS_CONTEXT_WORDS = [
    "보험", "보험사", "생명보험", "손해보험", "보험대리점", "법인보험대리점",
    "GA", "보험GA", "설계사", "보험설계사", "금융서비스", "금감원",
    "금융감독원", "금융위", "금융위원회", "수수료", "정착지원금",
    "불완전판매", "부당승환", "브랜드평판", "우수인증설계사", "실적",
    "매출", "순익", "공시", "코스닥", "주가", "증권",
]

SHORT_INCAR_NOISE_WORDS = [
    "인카 게이밍", "인카게이밍", "in-car", "메르세데스", "벤츠", "Mercedes",
    "Mercedes pay", "메르세데스 페이", "차량 구매", "차량 결제", "내비게이션",
    "내비", "인포테인먼트", "모빌리티", "커넥티드카", "오토 차이나",
    "오비고", "NHN KCP", "현대차", "기아", "카&테크", "SBA",
    "후보 명단", "기초단체장 후보", "병역필", "전과", "프로볼링", "KPBA",
    "인카제국", "잉카", "마추픽추", "페루", "남미", "쿠스코", "안데스",
    "유적", "문명", "관광", "여행",
]

SALES_CONDUCT_TRIGGER_WORDS = [
    "1200%", "1200％", "1200% 룰", "1200%룰", "판매수수료", "모집수수료",
    "정착지원금", "부당승환", "승환계약", "설계사 영입", "스카우트 경쟁",
]

SALES_CONDUCT_REQUIRED_CONTEXT_WORDS = [
    "보험", "보험사", "생명보험", "손해보험", "보험대리점", "법인보험대리점",
    "GA", "보험GA", "보험설계사", "설계사", "보험모집인", "보험계약",
    "금감원", "금융감독원", "금융위", "금융위원회", "보험업법",
]

SALES_CONDUCT_NOISE_WORDS = [
    "수익률", "주식", "증권", "코스피", "코스닥", "SK하이닉스", "하이닉스",
    "삼성전자", "반도체", "제약바이오", "바이오", "신세계", "백화점",
    "가구", "유튜브", "숭실대", "대학생", "IPO", "공모주", "코인",
]

EXTERNAL_INSURANCE_NOISE_TRIGGERS = [
    "호르무즈", "호르무즈 해협", "이란", "통항", "선박", "해운", "유조선",
    "해협", "중동", "원유", "해상 통항", "해상", "항만", "항구", "화물", "물류",
    "운임", "항공", "항로",
]

EXTERNAL_INSURANCE_NOISE_TERMS = [
    "보험 수수료", "보험수수료", "보험증권", "보험 증권", "통항 수수료",
    "수수료 부과", "보험료", "보험료 부과", "보험사", "보험 가입 의무",
    "유료 보험", "보험 의무화", "통항료", "보험 제공", "보험 업계",
]

EXTERNAL_INSURANCE_KEEP_TERMS = [
    "보험대리점", "법인보험대리점", "보험설계사",
    "GA", "인카금융", "금융감독원", "금감원", "금융위원회", "금융위",
    "보험업법", "불완전판매", "보험사기", "실손", "손해율", "보험금 지급",
    "보험계약", "정착지원금", "1200%",
]

GENERAL_FINANCE_NOISE_RE = re.compile(
    r"빚투|반대매매|주식\s*빚투|한양증권|중앙일보|하나은행|은행권|은행업|카드사?|롯데카드|신용카드|한국투자증권|투자증권|증권사|금융투자|저축은행|새마을금고|어음|최종부도|부도\s*처리|워크아웃|환율|외환시장|코스피|코스닥|사이드카|채권시장|가계대출|주택담보대출|부동산|대부업|캐피탈|가상자산|코인|핀테크|전자금융|해킹|정보유출|개인정보\s*유출",
    re.I,
)
NON_INSURANCE_FINANCIAL_LEGAL_NOISE_RE = re.compile(
    r"\ucc44\uad8c\s*\uc0ac\uae30|\ud22c\uc790\uc790.{0,40}\ubc95\uc801\s*\ub300\uc751|\ubc95\uc801\s*\ub300\uc751.{0,40}\ud22c\uc790\uc790|\uc720\uc0ac\uc218\uc2e0|\ubd88\ubc95\s*\ub9ac\ub529\ubc29|\ucf54\uc778\s*\uc0ac\uae30|\ud22c\uc790\s*\uc0ac\uae30",
    re.I,
)
NON_INSURANCE_FINANCE_DISCLOSURE_NOISE_RE = re.compile(
    r"두나무|업비트|빗썸|코인원|코빗|가상자산|가상화폐|암호화폐|코인거래소|디지털자산|핀테크|전자금융|PG사|결제대행|전자공시시스템|DART|공시시스템",
    re.I,
)
NON_INSURANCE_FINANCE_DISCLOSURE_CONTEXT_RE = re.compile(
    r"금융감독원\s*전자공시시스템|전자공시시스템|DART|연결\s*기준\s*매출|영업이익|순이익|거래\s*급감|수수료\s*장사|가상자산|코인",
    re.I,
)
INSURANCE_GA_BUSINESS_KEEP_RE = re.compile(
    r"인카금융|생명보험|손해보험|보험사|보험회사|보험업계|보험상품|보험계약|보험대리점|법인보험대리점|보험설계사|보험GA|GA|보험업법|불완전판매|보험사기|실손|손해율|1200%|정착지원금|부당승환|승환계약|판매수수료",
    re.I,
)
INSURANCE_GA_KEEP_RE = re.compile(
    r"인카금융|생명보험|손해보험|보험사|보험회사|보험업계|보험상품|보험계약|보험대리점|법인보험대리점|보험설계사|GA|보험GA|설계사|보험업법|불완전판매|보험사기|실손|손해율|판매채널|자동차보험|종신보험|보장성보험|1200%|정착지원금|판매수수료|수수료\s*개편|부당승환|승환계약|보험금\s*(?:제3자|청구|지급|수령|편취|피해|리스크|대리\s*청구|누수)",
    re.I,
)
INCIDENTAL_INSURANCE_MENTION_RE = re.compile(
    r"보험|손해보험|생명보험|보험설계사|보험대리점|법인보험대리점|\bGA\b",
    re.I,
)
INCIDENTAL_INSURANCE_KEEP_RE = re.compile(
    r"보험금\s*(?:제3자|청구|지급|수령|편취|피해|리스크|대리|누수)|보험\s*페이백|보험대리점|법인보험대리점|\bGA\b|1200\s*%|판매수수료|부당승환|불완전판매|보험사기|정착지원금|모집질서|보험업법|보험상품|보험계약|설계사\s*(?:영입|육성|관리|제재|등록취소|업무정지)|(?:손해보험|생명보험|보험사)\s*(?:상품|출시|보장|보험료|시장|인수|매각|M&A)|(?:롯데손보|KDB생명|DB손해보험|삼성화재|한화생명|한화손보)\s*(?:인수|매각|M&A|상품|출시|보장)",
    re.I,
)
INCIDENTAL_INSURANCE_NOISE_RE = re.compile(
    r"보험설계사와\s*유사|투자권유대행인|공모주|회사채|채권|ELS|증권사|(?:CISO|CTO|CPO|최고기술책임자|최고개인정보책임자|선임|기용|출신|인사)\s*.*(?:손해보험|생명보험|보험)|(?:명품|루이비통|샤넬|배당|해외본사|배당금)\s*.*(?:생명보험|보험)|(?:마이데이터|슈퍼앱|금융\s*앱|브랜드평판)\s*.*(?:은행|카드|증권)\s*.*(?:손해보험|생명보험|보험)|(?:카드\s*뉴스브리핑|카드.*출시|카드\s*혜택|우대\s*서비스)\s*.*(?:손해보험|보험)|(?:ESG|지속가능경영|지속가능보고서|금융그룹)\s*.*(?:생명보험|손해보험|보험)|(?:노동3권|노무제공자|택배기사|화물차주|배달수수료|소상공인|공정거래법|단체활동)\s*.*보험설계사|(?:법무법인|리걸타임즈|변호사|국제소송|영업비밀|자문)\s*.*(?:생명보험|보험사|보험)",
    re.I | re.S,
)
INCIDENTAL_INSURANCE_OVERRIDE_RE = re.compile(
    r"투자권유대행인|금투협|증권사.*(?:공시|투자자|불완전판매)|(?:카드\s*뉴스브리핑|카드.*출시|카드\s*혜택|우대\s*서비스)|(?:주간브리핑|오늘의\s*\w+\s*소식)\s*.*(?:손해보험|생명보험|보험)|(?:금융\s*앱|슈퍼앱|마이데이터)\s*.*(?:주식|공모주|카드|은행)",
    re.I | re.S,
)

# The agency shorthand is also embedded in 종신보험 and publisher names like 보험신보.
_CREDIT_GUARANTEE_ABBR = re.compile(
    r"(?<![가-힣A-Za-z0-9])(?:지역|서울|경기|인천|부산|대구|울산|광주|대전|세종|강원|충북|충남|전북|전남|경북|경남|제주)?"
    r"신보(?:중앙회|재단)?(?:에서|에는|부터|까지|와의|와|가|는|의|도|를|에|만|로)?(?![가-힣A-Za-z0-9])"
)
ADMIN_AGENCY_NOISE_RE = re.compile(
    r"선관위|선거관리위원회|정부\s*위원회|위원회\s*수당|셀프증액|공공기관\s*경영평가|금융\s*공공기관\s*경영평가|예금보험공사|주택금융공사|주금공|신용보증기금",
    re.I,
)
INSURANCE_GA_MATERIAL_KEEP_RE = re.compile(
    r"인카금융|생명보험|손해보험|보험사|보험회사|보험업계|보험상품|보험계약|보험대리점|법인보험대리점|보험설계사|GA|보험GA|설계사|보험업법|불완전판매|보험사기|보험금|보험료|실손|손해율|판매채널|보장|민원|소비자보호|금융소비자|1200%|정착지원금|금감원|금융감독원",
    re.I,
)
PUBLIC_HEALTH_INSURANCE_NOISE_RE = re.compile(
    r"국민건강보험공단|건강보험공단|복지부|보건복지부|건강보험\s*부당\s*청구|가짜진료|요양급여|진료행위|환수\s*금액|신고\s*포상금",
    re.I,
)
PRIVATE_INSURANCE_KEEP_RE = re.compile(
    r"인카금융|생명보험|손해보험|보험사|보험회사|보험업계|보험상품|보험계약|보험대리점|법인보험대리점|보험설계사|GA|보험GA|설계사|보험업법|보험사기|보험금|보험료|실손|손해율|판매채널|1200%|정착지원금",
    re.I,
)
NON_INSURANCE_INVESTMENT_MISCONDUCT_NOISE_RE = re.compile(
    r"미래에셋|미래에셋증권|스페이스X|전문투자자|사채관리회사|회사채|채권자|증권사|금융투자|ELS|홍콩ELS|공모펀드",
    re.I,
)
AMBIGUOUS_COMPETITOR_HOMONYM_NOISE_RE = re.compile(
    r"메가박스|메가박스중앙|메가커피|메가MGC|메가스터디|메가\s*히트|메가\s*런치|메가\s*세일|메가\s*이벤트",
    re.I,
)
SPORTS_OCCUPATION_INSURANCE_AGENT_NOISE_RE = re.compile(
    r"손흥민|이강인|축구|월드컵|A매치|옐로카드|레드카드|퇴장|주심|심판|파울|경고|PSG|파리생제르맹",
    re.I,
)
STOCK_MARKET_SECTOR_NOISE_RE = re.compile(
    r"코스피|코스닥|공매도|지수선물|옵션|마감시황|장중\s*최고치|하락\s*출발|상승폭\s*반납|순매수|업종별|테마별|등락률|생명보험\(\+|손해보험\(\+|보험지수",
    re.I,
)
INSURANCE_STOCK_MARKET_KEEP_RE = re.compile(
    r"보험주|보험지수|손해보험업종|생명보험업종|주주환원|보험업종",
    re.I,
)
ENTERTAINMENT_MARKETING_NOISE_RE = re.compile(
    r"KT|위즈파크|뮤지컬|그날들|캠핑존|초청|충성\s*고객|프로야구\s*시즌|장기\s*고객|콘서트|팬미팅",
    re.I,
)
CELEBRITY_INSURANCE_AGENT_NOISE_RE = re.compile(
    r"조민아|쥬얼리|서인영|셀럽|싱글맘|인스타그램|SNS|좋아요|보험왕|연예인|가수|방송인",
    re.I,
)
POLITICAL_MEDIA_DIGEST_NOISE_RE = re.compile(
    r"지지율|국힘|민주당|부정선거론|민심|정치권|선거|대통령|중앙일보\s+민심|신문\s*사설|데스크\s*칼럼",
    re.I,
)
COMMUNITY_EVENT_ATTENDEE_NOISE_RE = re.compile(
    r"도민회|향우회|이[·ㆍ]?취임식|취임식|축하연|당선인|지방선거|구청장|도의원|주요\s*인사|자리를\s*빛냈",
    re.I,
)
SPORTS_SPONSORSHIP_INCIDENTAL_NOISE_RE = re.compile(
    r"월드컵|거리응원|치킨집|축구|국가대표팀|프로야구|KBO|스포츠마케팅|팬심|팬덤|하루틴|골프청사진|티샷|공동\s*선두",
    re.I,
)
OVERSEAS_LOCAL_INSURANCE_NOISE_RE = re.compile(
    r"미주중앙일보|JPA\s*Adjusters|Adjusters\s*&\s*Associates|어저스터|침수[·ㆍ]화재|보험사가\s*놓친\s*피해|미주|LA|뉴욕",
    re.I,
)
FOREIGN_MACRO_INSURANCE_INCIDENTAL_NOISE_RE = re.compile(
    r"대만|해외투자소득|환율\s*안정|해외서\s*돈\s*벌어도|생명보험사를\s*중심으로\s*한\s*증권투자|중앙은행|수출업체",
    re.I,
)
EXTERNAL_GEOPOLITICAL_SHIPPING_NOISE_RE = re.compile(
    r"호르무즈|이란|해협|유조선|해운|선박|통항|해상통항|해상\s*통항|중동|원유",
    re.I,
)
EXTERNAL_GEOPOLITICAL_SHIPPING_CONTEXT_RE = re.compile(
    r"보험|보험사|보험업계|해운[·ㆍ]보험업계|안전항로|유료\s*호위|위험해역|국제해사기구|IMO|보험\s*약관",
    re.I,
)
EXTERNAL_GEOPOLITICAL_SHIPPING_KEEP_RE = re.compile(
    r"인카금융|보험대리점|법인보험대리점|보험GA|보험설계사|설계사|1200%|정착지원금|불완전판매|보험사기|실손|손해율",
    re.I,
)
# '지배구조' and '분배구조' are not volleyball stories.
_VOLLEYBALL = r"배구(?!조)|V[- ]?리그"
GENERAL_SPORTS_NOISE_RE = re.compile(
    _VOLLEYBALL + r"|프로야구|프로농구|KBO|월드컵|축구|야구|농구|골프|KLPGA|US오픈|우천취소|구장|경기\s*진행|비거리|스포츠\s*바|비키니\s*미녀|황금\s*패치",
    re.I,
)
GENERAL_SPORTS_KEEP_RE = re.compile(
    r"인카금융|보험|보험사|생명보험|손해보험|보험대리점|법인보험대리점|보험설계사|보험GA|금융감독원|금감원|금융위원회|금융위|1200%|정착지원금|불완전판매|소비자보호",
    re.I,
)

CATEGORIES = {
    "own": OWN_NAMES,
    "regulation": REGULATION_WORDS,
    "competitor": COMPETITOR_WORDS,
    "industry": INDUSTRY_WORDS,
}
KEYWORD_CATEGORIES = {"own", "regulation", "competitor", "industry", "sponsorship", "other"}

AI_CONTEXT_CATEGORIES = {"own", "regulation", "competitor", "industry", "sponsorship", "other", "exclude"}
AI_CONTEXT_TONES = {"positive", "neutral", "caution", "negative", "exclude"}
AI_NEGATIVE_TARGETS = {"own", "industry", "competitor", "policy", "none"}
CLASSIFICATION_DOCUMENT_TYPES = {
    "risk_event",
    "routine_statistics",
    "brand_reputation",
    "certified_agent",
    "sponsorship",
    "regulatory",
    "industry_news",
    "company_profile",
    "other",
}
CLASSIFICATION_OWN_ROLES = {"primary", "secondary", "incidental", "absent"}
CLASSIFICATION_RISK_EVENTS = {
    "sanction",
    "fraud",
    "consumer_harm",
    "legal",
    "governance",
    "reputational",
    "market",
    "none",
}
DIRECT_ALERT_RISK_EVENTS = {
    "sanction",
    "fraud",
    "consumer_harm",
    "legal",
    "governance",
    "reputational",
}
CONTEXT_RULES: list[dict] = []
CLASSIFICATION_RULESET_BASE_VERSION = "classification-contract-v19-own-body-review-2026-12-23-r92"


def configure_context_rules(rows: list[dict] | None) -> None:
    """Load DB-backed context rules. Invalid rows are ignored and code defaults remain active."""
    global CONTEXT_RULES
    cleaned = []
    for row in rows or []:
        if not isinstance(row, dict) or row.get("enabled") is False:
            continue
        triggers = [str(item).strip() for item in row.get("trigger_terms") or [] if str(item).strip()]
        if not triggers:
            continue
        cleaned.append(
            {
                "rule_key": str(row.get("rule_key") or "").strip(),
                "category": str(row.get("category") or "other").strip(),
                "tone": str(row.get("tone") or "neutral").strip(),
                "trigger_terms": triggers,
                "required_terms": [str(item).strip() for item in row.get("required_terms") or [] if str(item).strip()],
                "exclude_terms": [str(item).strip() for item in row.get("exclude_terms") or [] if str(item).strip()],
                "trigger_mode": str(row.get("trigger_mode") or "any").strip().lower(),
                "required_mode": str(row.get("required_mode") or "any").strip().lower(),
                "priority": int(row.get("priority") or 100),
                "rule_group": str(row.get("rule_group") or "").strip(),
                "rule_type": str(row.get("rule_type") or "classify").strip(),
                "decision": str(row.get("decision") or "").strip(),
                "dashboard_visible": row.get("dashboard_visible", True) is not False,
                "body_requirement": str(row.get("body_requirement") or "").strip(),
                "match_target": str(row.get("match_target") or "").strip(),
                "entity_type": str(row.get("entity_type") or "").strip(),
                "analysis_excluded": row.get("analysis_excluded", False) is True,
            }
        )
    CONTEXT_RULES = sorted(cleaned, key=lambda item: item.get("priority", 100))
    deterministic_risk.configure_rules(CONTEXT_RULES)


def classification_ruleset_version() -> str:
    if not CONTEXT_RULES:
        return f"{CLASSIFICATION_RULESET_BASE_VERSION}:code-default"
    payload = json.dumps(
        CONTEXT_RULES,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]
    return f"{CLASSIFICATION_RULESET_BASE_VERSION}:{digest}"


def ai_context_budget() -> int:
    """Limit per-run AI classification calls so scheduled jobs stay predictable."""
    try:
        return max(0, int(os.getenv("AI_CONTEXT_MAX_ARTICLES", "18")))
    except ValueError:
        return 18


def ai_context_provider_mode() -> str:
    """Return the provider used for contextual article classification."""
    value = os.getenv("AI_CONTEXT_CLASSIFICATION", "rules").strip().lower()
    if value in {"0", "false", "no", "off", "rules"}:
        return ""
    if value in {"groq", "llama"}:
        return ""
    if value == "gemini":
        return "gemini" if os.getenv("GEMINI_API_KEY", "").strip() else ""
    if value in {"1", "true", "yes", "on", "auto"}:
        if os.getenv("GEMINI_API_KEY", "").strip():
            return "gemini"
    return ""


def ai_context_enabled() -> bool:
    return bool(ai_context_provider_mode())


def ai_context_pro_review_enabled() -> bool:
    return os.getenv("AI_CONTEXT_PRO_REVIEW", "true").strip().lower() in {
        "1",
        "true",
        "yes",
        "y",
        "on",
    }


def should_pro_review_ai_context(article: dict, context: dict) -> bool:
    if not ai_context_pro_review_enabled():
        return False
    normalized = normalized_ai_context(article, context)
    rule_category = article.get("_category") or categorize(article)
    rule_tone = article.get("_tone") or analyze_tone(article)
    confidence = float(normalized.get("confidence") or 0)

    if normalized["negative_target"] == "own":
        return True
    if normalized["category"] == "own" and normalized["own_mentioned"] and normalized["tone"] in {"negative", "caution"}:
        return True
    if rule_category == "own" and rule_tone in {"negative", "caution"}:
        return True
    if confidence and confidence < 0.68 and (normalized["own_mentioned"] or normalized["tone"] in {"negative", "caution"}):
        return True
    return False


def analyze(articles: list[dict], top_n: int = 60) -> tuple[list[dict], dict]:
    remaining_ai_reviews = ai_context_budget() if ai_context_enabled() else 0
    for article in articles:
        if article.get("_feedback_applied"):
            article["_category"] = article.get("_category") or article.get("category") or categorize(article)
            article["_tone"] = article.get("_tone") or article.get("tone") or analyze_tone(article)
            article["_ai_context"] = normalized_ai_context(article, article.get("_ai_context"))
        elif article.get("_analysis_cache_applied"):
            article["_category"] = article.get("_category") or article.get("category") or categorize(article)
            article["_tone"] = article.get("_tone") or article.get("tone") or analyze_tone(article)
            apply_context_safety_guardrails(article, article.get("_ai_context"))
        else:
            article["_category"] = categorize(article)
            article["_tone"] = analyze_tone(article)
            if remaining_ai_reviews and should_ai_context_review(article):
                remaining_ai_reviews -= 1
                apply_ai_context_classification(article)
            else:
                apply_context_safety_guardrails(article)
        article["_score"] = score_article(article)
        if not article.get("_summary") or is_bad_cached_summary(article.get("_summary")):
            article["_summary"] = build_quality_summary(article)

    articles.sort(key=lambda x: x.get("_score", 0), reverse=True)
    clustered = cluster_articles(articles[:top_n])
    clustered.sort(key=lambda x: x.get("_score", 0), reverse=True)
    return clustered, build_metrics(articles, clustered)


def article_context_text(article: dict, limit: int = 1800) -> str:
    """Article evidence text.

    Do not include the collection keyword here. A search keyword is only a
    retrieval hint, not proof that the article itself mentions that entity.
    """
    parts = [
        article.get("title", ""),
        article.get("description", ""),
        deterministic_risk.article_body.verified_source_evidence(article),
        article.get("content", ""),
        article.get("body", ""),
        article.get("summary", ""),
        article.get("_summary", ""),
        article.get("source", ""),
    ]
    text = re.sub(r"\s+", " ", " ".join(str(part or "") for part in parts)).strip()
    return text[:limit]


def original_article_text(article: dict, limit: int = 12000) -> str:
    """Return only source text, excluding generated summaries and search keywords."""
    raw = article.get("raw") if isinstance(article.get("raw"), dict) else {}
    parts = [
        article.get("title", ""),
        article.get("description", ""),
        deterministic_risk.article_body.verified_source_evidence(article),
        article.get("content", ""),
        article.get("body", ""),
        raw.get("title", ""),
        raw.get("description", ""),
        raw.get("content", ""),
        raw.get("body", ""),
    ]
    return re.sub(r"\s+", " ", " ".join(str(part or "") for part in parts)).strip()[:limit]


def original_article_title(article: dict) -> str:
    raw = article.get("raw") if isinstance(article.get("raw"), dict) else {}
    return re.sub(
        r"\s+",
        " ",
        " ".join(str(value or "") for value in (article.get("title"), raw.get("title"))),
    ).strip()


_CHANNEL_NOTICE = re.compile(
    r"^[※▶\s]*(?:(?:유튜브|YouTube)\s*채널(?:\s*$|.{0,55}(?:구독|https?://))"
    r"|(?:새\s*)?영상(?:은|을)?\s*채널\s*구독.{0,20}(?:만나|확인|보세요))", re.I)


def original_article_lead(article: dict, limit: int = 480) -> str:
    """Return the source lead without generated summaries or retrieval metadata."""
    raw = article.get("raw") if isinstance(article.get("raw"), dict) else {}
    lead = next(
        (
            str(value).strip()
            for value in (
                article.get("description"),
                raw.get("description"),
                article.get("content"),
                raw.get("content"),
                article.get("body"),
                raw.get("body"),
            )
            if str(value or "").strip()
        ),
        "",
    )
    if _CHANNEL_NOTICE.match(lead):
        for value in (article.get("content"), raw.get("content"), article.get("body"), raw.get("body")):
            if not value:
                continue
            paragraphs = str(value).strip().splitlines()
            if len(paragraphs) > 1 and _CHANNEL_NOTICE.match(paragraphs[0]):
                paragraphs = paragraphs[1:]
            if any(line.strip() for line in paragraphs):
                lead = " ".join(paragraphs)
                break
    return re.sub(r"\s+", " ", lead).strip()[:limit]


def has_primary_own_lead(article: dict) -> bool:
    """True when the source lead starts with the company as the article subject."""
    lead = original_article_lead(article)
    if not lead:
        return False
    return bool(
        re.match(
            r"^(?:\[[^\]]{1,80}\]\s*)?(?:인카금융서비스|인카금융)(?:은|는|이|가|의|에서|,|\s)",
            lead,
            re.I,
        )
    )


def classify_own_role(article: dict) -> str:
    """Return the source-only company role from the deterministic contract."""
    return str(deterministic_risk.classify(article).get("own_role") or "absent")


def build_classification_contract(article: dict, context: dict | None = None) -> dict:
    """Build a durable decision contract separate from category and tone labels."""
    context = dict(context or {})
    deterministic = deterministic_risk.classify(article)
    own_role = str(deterministic.get("own_role") or "absent")
    risk_event_type = str(deterministic.get("risk_event_type") or "none")
    document_type = str(deterministic.get("document_type") or "other")
    source_evidence = str(deterministic.get("evidence") or "")
    negative_shape = (
        context.get("category") == "own"
        and context.get("tone") == "negative"
        and context.get("own_mentioned") is True
        and context.get("negative_target") == "own"
    )
    feedback_suppressed = bool(
        article.get("_feedback_applied")
        and ((article.get("_tone") or article.get("tone") or context.get("tone")) != "negative"
             or (article.get("_category") or article.get("category") or context.get("category")) != "own")
    )
    alert_eligible = bool(deterministic.get("alert_eligible") and not feedback_suppressed)
    return {
        "classification_ruleset_version": classification_ruleset_version(),
        "document_type": document_type,
        "own_role": own_role,
        "risk_event_type": risk_event_type,
        "alert_eligible": alert_eligible,
        "classification_decision_path": {
            "negative_shape": negative_shape,
            "own_is_primary": own_role == "primary",
            "own_reference_type": "credit_only" if deterministic.get("decision") == "credit_only_reference" else "substantive" if deterministic.get("own_mentioned") else "none",
            "direct_risk_event": bool(deterministic.get("alert_eligible")),
            "source_evidence": bool(source_evidence),
            "review_required": bool(deterministic.get("review_required")),
            "decision": deterministic.get("decision") or "no_alert",
            "confidence": deterministic.get("confidence") or 0,
            "matched_rule_keys": deterministic.get("matched_rule_keys") or [],
            "feedback_suppressed": feedback_suppressed,
            "relevance_exclusion_reason": source_role_noise_reason(article),
        },
    }


def apply_classification_contract(article: dict, context: dict) -> dict:
    """Enforce alert gates and downgrade stale/ambiguous direct-negative labels."""
    result = dict(context or {})
    contract = build_classification_contract(article, result)
    if (not article.get("_feedback_applied") and not contract["alert_eligible"]
            and not contract["classification_decision_path"]["review_required"]):
        signal = routine_company_signal(article)
        if (not signal and _market_title_subject(article)
                and not contract["classification_decision_path"]["matched_rule_keys"]):
            move = own_stock_move_tone(article)
            signal = ((move, source_headline(article), "당사 주가 상승 보도" if move == "positive" else "당사 주가 하락 보도")
                      if move else
                      ("neutral", source_headline(article), "시황 제목에 당사가 명시됐지만 당사의 등락 방향은 확인되지 않습니다."))
        if signal:
            tone, evidence, reason = signal
            result.update(category="own", tone=tone, own_mentioned=True, negative_target="none",
                          provider="rules:company-subject", evidence=evidence[:500], reason=reason,
                          clipping_recommended=False, clipping_reason="")
            contract = build_classification_contract(article, result)
        elif (not contract["classification_decision_path"]["matched_rule_keys"]
                and _passive_stock_listing(article)):
            result.update(category="other" if _GENERAL_MARKET_LIST.search(source_headline(article)) else "industry",
                          tone="neutral", own_mentioned=False, negative_target="none",
                          provider="rules:market-listing", clipping_recommended=False, clipping_reason="",
                          reason="시황의 종목 나열이며 제목이나 등락률 선두에 당사가 없습니다.",
                          evidence=source_headline(article)[:500])
            contract["own_role"] = "incidental"
            contract["classification_decision_path"].update(own_is_primary=False, own_reference_type="market_listing")
    if (contract["classification_decision_path"]["decision"] == "non_incident_role"
            and not article.get("_feedback_applied")):
        result.update(category="own", tone="neutral", own_mentioned=True, negative_target="none",
                      provider="rules:source-event-role", evidence="", clipping_recommended=False,
                      reason="교육·외부 사건 신고 또는 무혐의 종결 문맥으로 당사 위반 근거와 구분했습니다.",
                      clipping_reason="")
        contract = build_classification_contract(article, result)
    if ("own_governance_review" in contract["classification_decision_path"]["matched_rule_keys"]
            and not article.get("_feedback_applied")):
        result.update(category="own", tone="caution", own_mentioned=True, negative_target="none",
                      provider="rules:governance-review", evidence=original_article_title(article)[:500],
                      reason="당사의 경영·관리상 부담을 지적한 기사로, 구체적 피해나 처분과 구분합니다.",
                      clipping_recommended=False, clipping_reason="")
        contract = build_classification_contract(article, result)
    if ("guardrail_own_social_contribution" in contract["classification_decision_path"]["matched_rule_keys"]
            and not article.get("_feedback_applied")):
        result.update(category="own", tone="positive", own_mentioned=True, negative_target="none",
                      provider="rules:source-social-contribution-v1", confidence=0.995,
                      evidence=deterministic_risk.social_contribution_evidence(article),
                      reason="원문에서 당사가 기부·봉사·사회공헌 활동의 주체로 구체적으로 다뤄진 보도입니다.",
                      clipping_recommended=True, clipping_reason="당사 사회공헌 활동을 다룬 긍정 보도입니다.")
        contract = build_classification_contract(article, result)
    if contract["classification_decision_path"]["own_reference_type"] == "credit_only" and not article.get("_feedback_applied"):
        # Rebuild from original evidence: the incoming reason can be a cached
        # company alert, and this contract also runs during persistence.
        reason = "회사명은 자료협조·자료제공·사진 출처에만 있으며 당사를 다룬 본문 언급이 아닙니다."
        if result.get("category") == "regulation" and result.get("tone") == "caution":
            title, lead = source_headline(article), original_article_lead(article)
            if insurance_scope.coverage_limit_change(title, lead):
                reason = insurance_scope.headline_reason(title, lead, "", "regulation", "caution") + " " + reason
        result.update(own_mentioned=False, negative_target="none", provider="rules:source-credit-v1",
                      reason=reason, evidence="", clipping_recommended=False, clipping_reason="")
        if result.get("category") in {"own", "sponsorship"}:
            result.update(category="industry", tone="neutral")
        contract = build_classification_contract(article, result)
    # A confirmed source event must not coexist with sponsorship/market labels.
    # All early-return branches pass here; explicit operator feedback still wins.
    if contract["alert_eligible"] and not article.get("_feedback_applied"):
        decision = deterministic_risk.classify(article)
        result.update(category="own", tone="negative", own_mentioned=True,
                      negative_target="own", evidence=decision["evidence"],
                      confidence=decision["confidence"], clipping_recommended=True,
                      clipping_reason="당사 직접 리스크로 사실관계와 대응 필요성을 우선 확인할 기사입니다.")
        if not str(result.get("provider") or "").startswith(("groq:", "gemini:")):
            result["provider"] = "rules:deterministic-risk-v1"
        contract = build_classification_contract(article, result)
    direct_negative_shape = (
        result.get("category") == "own"
        and result.get("tone") == "negative"
        and result.get("negative_target") == "own"
    )
    if direct_negative_shape and not contract["alert_eligible"]:
        if contract["own_role"] == "incidental":
            result["category"] = "other"
            result["tone"] = "neutral"
            result["clipping_recommended"] = False
        elif contract["document_type"] in {
            "routine_statistics",
            "brand_reputation",
            "certified_agent",
            "sponsorship",
            "company_profile",
        }:
            result["tone"] = "neutral"
        else:
            result["tone"] = "caution"
        result["negative_target"] = "none"
        result["provider"] = "rules:classification_contract_v2"
        result["reason"] = (
            "당사 직접 리스크 경보 요건(당사 주체·구체적 사건·원문 근거)을 모두 충족하지 않아 경보에서 제외"
        )
        contract = build_classification_contract(article, result)
    result.update(contract)
    article["_category"] = result.get("category") or article.get("_category") or "other"
    article["_tone"] = result.get("tone") or article.get("_tone") or "neutral"
    article["category"] = article["_category"]
    article["tone"] = article["_tone"]
    article["_ai_context"] = result
    article["classification_ruleset_version"] = result["classification_ruleset_version"]
    article["document_type"] = result["document_type"]
    article["own_role"] = result["own_role"]
    article["risk_event_type"] = result["risk_event_type"]
    article["alert_eligible"] = result["alert_eligible"]
    article["classification_decision_path"] = result["classification_decision_path"]
    return result


def should_ai_context_review(article: dict) -> bool:
    """Send only decision-sensitive articles to Gemini.

    Rule-based collection still gathers candidates, but final tone/category for
    company-sensitive items should come from contextual analysis.
    """
    if article.get("_feedback_applied"):
        return False
    if is_non_business_noise(article):
        return False
    if (
        is_routine_ga_channel_performance_article(article)
        or is_own_brand_reputation_leader_article(article)
        or is_own_certified_agent_performance_article(article)
        or is_own_sponsored_sports_article(article)
        or classify_own_role(article) == "incidental"
    ):
        return False
    category = article.get("_category") or categorize(article)
    tone = article.get("_tone") or analyze_tone(article)
    text = article_context_text(article)
    if is_own_article(article):
        return True
    if category == "regulation":
        return tone in {"negative", "caution"} or has_priority_policy_context(text)
    if category in {"competitor", "industry"} and is_competitor_brand_reputation_against_own(article):
        return True
    if category in {"competitor", "industry"} and tone in {"negative", "caution"}:
        return has_material_business_context(text)
    if any(word in text for word in SEVERE_NEGATIVE_WORDS + CAUTION_WORDS + RISK_CONTEXT_WORDS):
        return has_material_business_context(text)
    return False


def build_ai_context_prompt(article: dict) -> str:
    title = str(article.get("title", "") or "").strip()
    source = str(article.get("source", "") or "").strip()
    keyword = str(article.get("keyword", "") or "").strip()
    category = article.get("_category") or categorize(article)
    tone = article.get("_tone") or analyze_tone(article)
    body = article_context_text(article)
    return f"""
당신은 인카금융서비스 언론 모니터링의 기사 문맥 분류 담당자입니다.
아래 기사 1건을 읽고, 반드시 JSON 하나만 반환하세요.

중요 원칙:
- 인카금융서비스가 직접 언급되지 않은 기사는 당사 긍정 또는 당사 부정으로 분류하지 않습니다.
- 부정 키워드가 있어도 기사에서 비판, 의혹, 제재, 피해, 위반의 대상이 인카금융서비스가 아니면 당사 부정이 아닙니다.
- 업계 규제, 보험사기, 소비자 피해, 법안, 감독 동향은 당사 직접 언급이 없으면 보통 주의 또는 중립입니다.
- 전세사기 피해 지원, 기부, 사회공헌, 보호, ESG 지원은 부정이 아닙니다.
- 당사 주가 하락, 목표가 하향, 정착지원금 증가, 업계 과열 속 명단 언급은 부정이 아니라 주의입니다.
- 당사 성과, 수상, 우수인증설계사, 브랜드평판, 실적 개선처럼 당사에 우호적인 보도만 긍정입니다.
- 경쟁사가 브랜드평판 1위이고 인카금융서비스가 2위, 뒤이어, 초박빙 등으로 언급된 보도는 당사 긍정이 아니라 경쟁사/시장 평판 관찰 기사입니다.
- 당사 부정은 인카금융서비스가 기사에서 직접 비판/조사/제재/불완전판매/소비자 피해/불법 의혹의 대상으로 지목된 경우만 가능합니다.
- 근거 문장이 없으면 negative로 판정하지 마세요.

허용값:
category: own | regulation | competitor | industry | sponsorship | other | exclude
tone: positive | neutral | caution | negative | exclude
negative_target: own | industry | competitor | policy | none

반환 JSON 형식:
{{
  "category": "own",
  "tone": "caution",
  "own_mentioned": true,
  "negative_target": "none",
  "evidence": "기사에서 판정 근거가 되는 짧은 원문 문장",
  "reason": "짧은 판단 사유",
  "clipping_recommended": true,
  "clipping_reason": "임원 클리핑에 넣을지 판단한 짧은 이유",
  "confidence": 0.82
}}

기사:
- 제목: {title}
- 출처: {source}
- 검색 키워드: {keyword}
- 기존 룰 분류: {category}/{tone}
- 본문/요약: {body}
""".strip()


def apply_ai_context_classification(article: dict) -> bool:
    prompt = build_ai_context_prompt(article)
    text, provider = generate_ai_context_text(prompt, purpose="article_context_classification", max_tokens=720)
    context = parse_ai_context_response(text)
    if not context:
        apply_context_safety_guardrails(article)
        return False
    context["provider"] = provider

    if should_pro_review_ai_context(article, context):
        pro_text, pro_provider = generate_ai_context_text(
            prompt,
            purpose="article_context_pro_review",
            max_tokens=900,
        )
        pro_context = parse_ai_context_response(pro_text)
        if pro_context:
            pro_context["provider"] = pro_provider
            pro_context["primary_provider"] = provider
            context = pro_context

    article["_ai_context"] = apply_context_safety_guardrails(article, context)
    article["_ai_context_reviewed"] = True
    return True


def generate_ai_context_text(prompt: str, *, purpose: str, max_tokens: int) -> tuple[str, str]:
    provider_mode = ai_context_provider_mode()
    if provider_mode == "gemini":
        try:
            from ai_fallback import generate_gemini_text
        except Exception:
            return "", ""
        return generate_gemini_text(
            prompt,
            max_tokens=max_tokens,
            temperature=0.0,
            purpose=purpose,
        )

    return "", ""


def parse_ai_context_response(text: object) -> dict:
    raw = str(text or "").strip()
    if not raw:
        return {}
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.I | re.S).strip()
    match = re.search(r"\{.*\}", raw, flags=re.S)
    if match:
        raw = match.group(0)
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return payload if isinstance(payload, dict) else {}


def normalize_ai_context_category(value: object) -> str:
    text = str(value or "").strip().lower()
    mapped = {
        "company": "own",
        "incar": "own",
        "policy": "regulation",
        "ga": "competitor",
        "market": "industry",
        "brand": "sponsorship",
        "sponsor": "sponsorship",
        "sponsorship": "sponsorship",
        "event": "sponsorship",
        "noise": "exclude",
    }.get(text, text)
    return mapped if mapped in AI_CONTEXT_CATEGORIES else ""


def normalize_ai_context_tone(value: object) -> str:
    text = str(value or "").strip().lower()
    mapped = {
        "warning": "caution",
        "risk": "caution",
        "high": "negative",
        "noise": "exclude",
    }.get(text, text)
    return mapped if mapped in AI_CONTEXT_TONES else ""


def normalize_ai_negative_target(value: object) -> str:
    text = str(value or "").strip().lower()
    mapped = {
        "company": "own",
        "incar": "own",
        "regulation": "policy",
        "policy/regulation": "policy",
        "ga": "industry",
        "market": "industry",
        "": "none",
    }.get(text, text)
    return mapped if mapped in AI_NEGATIVE_TARGETS else "none"


def normalized_ai_context(article: dict, context: dict | None = None) -> dict:
    context = context if isinstance(context, dict) else article.get("_ai_context")
    context = context if isinstance(context, dict) else article.get("ai_context")
    context = context if isinstance(context, dict) else {}
    category = normalize_ai_context_category(context.get("category")) or article.get("_category") or categorize(article)
    tone = normalize_ai_context_tone(context.get("tone")) or article.get("_tone") or analyze_tone(article)
    # Retrieval keywords and cached model output are not evidence.  A company
    # mention is valid only when it is present in the current source fields.
    own_mentioned = is_own_article(article)
    negative_target = normalize_ai_negative_target(context.get("negative_target"))
    if not own_mentioned and negative_target == "own":
        negative_target = "none"
    evidence = str(context.get("evidence") or "").strip()
    reason = str(context.get("reason") or "").strip()
    clipping_recommended = normalize_ai_bool(context.get("clipping_recommended"))
    clipping_reason = str(context.get("clipping_reason") or "").strip()
    try:
        confidence = float(context.get("confidence", 0) or 0)
    except (TypeError, ValueError):
        confidence = 0
    return {
        "category": category,
        "tone": tone,
        "own_mentioned": own_mentioned,
        "negative_target": negative_target,
        "evidence": evidence,
        "reason": reason,
        "clipping_recommended": clipping_recommended,
        "clipping_reason": clipping_reason,
        "confidence": round(max(0.0, min(confidence, 1.0)), 3),
        "provider": context.get("provider", ""),
    }


def normalize_ai_bool(value: object) -> bool | None:
    if isinstance(value, bool):
        return value
    text = str(value or "").strip().lower()
    if text in {"1", "true", "yes", "y", "recommended", "recommend"}:
        return True
    if text in {"0", "false", "no", "n", "none", "not_recommended"}:
        return False
    return None


def is_insider_holding_filing(title: str) -> bool:
    """임원·주주의 보유 주식 변동 공시 제목(주가 기사 아님)."""
    title = str(title or "")
    return bool(re.search(r"지분|소유\s*주식|보유\s*주식|주식\s*수량|\d\s*만?\s*주\s*(?:↓|↑|감소|증가|매도|매수|처분|취득)|"
                          r"장내\s*매[도수]|전량\s*매[도각]", title)
                and not re.search(r"주가|시황|업앤다운|특징주|상한가|하한가|보험주", title))


_STOCK_UP = re.compile(r"급등|상승|강세|신고가|상한가|반등|↑|오름|올라|껑충|뛰")
_STOCK_DOWN = re.compile(r"급락|하락|약세|신저가|하한가|↓|내림|내려|떨어|폭락|뚝|최저")
# 주가가 올라도 원인이 경영권 개입·분쟁·이상 급등이면 긍정이 아니라 주의다.
_STOCK_RISE_RISK_CAUSE = re.compile(
    r"행동주의|경영권|지분\s*매집|공개\s*매수|적대적|주주\s*제안|위임장|표\s*대결|"
    r"이사회\s*(?:개편|교체|진입)|이사\s*선임\s*요구|감사\s*선임|소액\s*주주\s*연대|주주\s*행동|"
    r"투자\s*(?:경고|위험|주의)\s*종목|이상\s*(?:급등|과열)|시세\s*조종|작전|테마주|불공정\s*거래|"
    r"매각설|인수설|피인수|풍문|조회\s*공시|단기\s*과열|M&A"
)


def own_stock_move_tone(article: dict) -> str:
    """당사 주가 등락 제목: 오르면 긍정, 내리면 주의. 당사가 제목에 없거나 방향이 섞이면 판단하지 않는다."""
    title = str(article.get("title") or "")
    if not deterministic_risk.OWN_PATTERN.search(title) and not re.search(r"(?<![가-힣])인카(?![가-힣])", title):
        return ""
    if not (deterministic_risk.MARKET_ONLY_PATTERN.search(title)
            or re.search(r"마감시황|업앤다운|특징주|보험주|\d+(?:\.\d+)?\s*%\s*(?:↑|↓)|[↑↓]", title)):
        return ""
    # 임원·주주의 지분 변동 공시는 주가 등락이 아니다.
    if is_insider_holding_filing(title):
        return ""
    clauses = []
    for segment in re.split(r"…|⋯|\.{2,}|,|;|\|", title):
        parts = segment.split("·")
        for index, part in enumerate(parts):
            # "인카 4.39%·에이플러스 4.26% 상승세": the direction is written once, after the last name.
            while (re.search(r"\d\s*%\s*$", part) and index + 1 < len(parts)
                    and not (_STOCK_UP.search(part) or _STOCK_DOWN.search(part))):
                index += 1
                part += "·" + parts[index]
            clauses.append(part)
    for clause in clauses:
        if not re.match(r"^[^·]*(?:인카금융|(?<![가-힣])인카(?![가-힣]))", clause):
            continue
        up, down = bool(_STOCK_UP.search(clause)), bool(_STOCK_DOWN.search(clause))
        if up != down:
            if up and _STOCK_RISE_RISK_CAUSE.search(" ".join(deterministic_risk.source_values(article)) + " " + title):
                return "caution"
            return "positive" if up else "caution"
    return ""


_OWN_FINANCIAL_RISK = re.compile(
    r"선급\s*비용|대손|손상\s*차손|부실|미수금|환수|연체|충당금|대여금|징벌적|"
    r"감사\s*(?:조직|인력)[^.]{0,14}(?:없|않|두지)"
)
_OWN_GOOD_FIGURE = re.compile(r"개선됐|개선되|최대\s*실적|1위|선두|상승했|줄었|감소했")


def own_financial_risk_citation(article: dict) -> str:
    """A body/lead sentence that cites the company's own figures as a risk example (columns, analyses).

    The company is not in the headline, so the story is not about it, but its numbers are used to
    illustrate a risk (prepaid commissions, bad-debt jump). The company, the figure and the risk item
    must share one sentence: a sales figure next to an industry-wide worry is not a company risk.
    """
    title = original_article_title(article)
    if contains_own_name(title) or is_routine_ga_channel_performance_article(article):
        return ""
    raw = article.get("raw") if isinstance(article.get("raw"), dict) else {}
    for source in (article, raw):
        for key in ("description", "body", "content"):
            for sentence in re.split(r"(?<=[.!?다])\s+|\n+", str(source.get(key) or "")):
                if (contains_own_name(sentence) and re.search(r"\d", sentence)
                        and _OWN_FINANCIAL_RISK.search(sentence)
                        and not _OWN_GOOD_FIGURE.search(sentence) and not _IMPROVEMENT_PHRASE.search(sentence)):
                    return sentence.strip()
    return ""


_ADVERSE_TITLE = re.compile(
    r"제재|과징금|과태료|위반|적발|사기|횡령|배임|유출|해킹|논란|의혹|피해|부실|불법|환수|징계|미흡|취약(?!\s*계층)|"
    r"손실|편취|자작극|영업\s*정지|날리|휴지|질타|뭇매|호갱|소송|분쟁|구속|기소|허점|경고|주의보|하락|급락|적자")
_OWN_GIVING = re.compile(
    r"성금|기부(?!채납)|기탁|이웃\s*돕기|나눔(?!헬스)|봉사|사회\s*공헌|지역\s*사회\s*상생|장학금")
_INVESTOR_BUYING = re.compile(
    r"(?:운용|기관|펀드|투자자|피델리티|머스트).{0,30}(?:매수|사들|담았|주목|러브콜)|"
    r"(?:매수|사들|주목|러브콜).{0,16}(?:운용|기관|펀드)")
_GOOD_HEADLINE = re.compile(
    r"['‘’\"“”]\s*(?:양호|우수|최우수)\s*['‘’\"“”]|(?:양호|우수|최우수)\s*등급|호평|공모전|최고상|"
    r"(?:대상|최우수상|우수상|표창|금감원장상)\s*(?:수상|선정|\d관왕|$)")
_BREACH_HEADLINE = re.compile(r"유출|해킹|침해\s*사고")
_BREACH_NOT_INCIDENT = re.compile(
    r"예방|방지|차단|막는|대비|보상|훈련|교육|캠페인|주문|우려부터|낮춘|미발생|사실무근|"
    r"(?:유출|피해)\s*(?:사실|정황)?(?:은|이)?\s*(?:없|아니)")
_COVERAGE_TITLE = re.compile(
    r"보험|GA|설계사|수수료|금감원|금융감독원|금융위|금융당국|당국|금융|은행|증권|카드|펀드|예보|예금|대출|"
    r"생명|화재|손보|생보|라이프|실손|연금|약관|K-?ICS|킥스|분급|1200|승환|모집|판매|배당|주가|금리|"
    r"회계|감독|검사|규제|법안|개정|국회|국감|의원|계약\s*체결\s*비용|사업비|준비금|해약|FAQ|"
    r"코리안리|현대해상|인슈어|CSM|민원|나이롱|합의금|환자|비급여|상품설명서", re.I)


# One release is copied by many outlets with different excerpts. For these company
# announcements the headline topic decides, not a word that a longer excerpt happens to hold.
_OWN_TRAINING_NEWS = re.compile(r"사내\s*강사|(?:설계사|인재|내부|신인).{0,8}육성|전문성\s*강화")
_OWN_PERSONNEL_NEWS = re.compile(
    r"조직\s*(?:개편|재편|신설)|(?:영업|경영진|조직)\S{0,6}\s*(?:개편|재정비)|임원\s*(?:인사|재배치)|정기\s*인사|"
    r"각자\s*대표|(?:부회장|사장|대표이?사?)\s*(?:승진|선임)|^\W*인사\W")


def own_announcement_tone(article: dict, provider: str = "") -> tuple[str, str] | None:
    title = source_headline(article)
    if (not contains_own_name(title) or _ADVERSE_TITLE.search(title) or provider.startswith("rules:governance")
            or re.search(r"숙제|과제|우려|부담|비판|갈등|경질|사임|해임", title) or _body_names_own_risk(article)):
        return None
    if _OWN_PERSONNEL_NEWS.search(title):
        return "neutral", "당사의 조직개편·인사를 알리는 보도입니다."
    if _OWN_TRAINING_NEWS.search(title):
        return "positive", "당사의 설계사 교육·인재 육성을 알리는 보도입니다."
    return None


def reviewed_tone_correction(article: dict, category: str, tone: str, provider: str = "") -> tuple[str, str, str] | None:
    """Headline-level corrections from the 2026-12-22 review of a month of edition stories.

    Returns (category, tone, reason) or None. Never called for an alert or a manual decision.
    """
    title = source_headline(article)
    adverse = bool(_ADVERSE_TITLE.search(title))
    if contains_own_name(title) and not adverse:
        text = title + " " + original_article_lead(article)
        own_giving = any(contains_own_name(part) and _OWN_GIVING.search(part)
                         for part in re.split(r"(?<=[.!?다])\s+|\n+|◆", text))
        if tone != "positive" and own_giving:
            return "own", "positive", "당사가 기부·나눔 활동의 주체로 다뤄진 보도입니다."
        if tone != "positive" and _INVESTOR_BUYING.search(title) and not _STOCK_RISE_RISK_CAUSE.search(text):
            return "own", "positive", "경영 개입 목적이 아닌 기관투자자의 당사 주식 매수 보도입니다."
        announcement = own_announcement_tone(article, provider) if category == "own" else None
        if announcement and announcement[0] != tone and not own_giving:
            return "own", *announcement
    if not contains_own_name(title) and category == "own" and tone in {"neutral", "positive"}:
        lead = original_article_lead(article)
        partner = re.search(r"(?:인카금융서비스|인카금융)(?:와|과)\s", lead)
        if partner and re.search(r"협약|제휴|공동\s*개발|MOU", lead) and not re.match(r"^\W*인카", lead):
            return "industry", "neutral", "당사는 다른 회사 기사의 협약 상대방으로만 언급됐습니다."
    if category == "own":
        return None
    insurer = category == "competitor" or bool(_GA_SUBJECT.search(title)) or any(n in title for n in _INSURER_SUBJECTS)
    if tone == "neutral" and insurer and _BREACH_HEADLINE.search(title) and not _BREACH_NOT_INCIDENT.search(title):
        return category, "caution", "보험사·GA의 정보 유출 또는 침해사고 보도입니다."
    if tone == "caution" and not adverse:
        if _GOOD_HEADLINE.search(title):
            return category, "neutral", "수상·우수 평가를 알리는 보도입니다."
        if category != "competitor" and provider != "rules:insurance-headline" and not _COVERAGE_TITLE.search(title):
            return category, "neutral", "제목이 보험·금융감독과 무관하고 본문에서만 관련 단어가 언급됐습니다."
    return None


def apply_context_safety_guardrails(article: dict, context: dict | None = None) -> dict:
    """Apply non-negotiable company-risk rules after rules or AI classification."""
    result = normalized_ai_context(article, context)
    source_rule_article = dict(article)
    for key in ("_category", "category", "_tone", "tone", "_ai_context", "ai_context"):
        source_rule_article.pop(key, None)
    rule_category = categorize(source_rule_article)
    source_rule_article["_category"] = rule_category
    rule_tone = analyze_tone(source_rule_article)
    source_own_mentioned = is_own_article(article)
    source_own_role = classify_own_role(article)
    own_in_title = has_own_name_in_title(article)

    def force_own_direct_negative_context() -> None:
        deterministic = deterministic_risk.classify(article)
        explicit_provider = str(result.get("provider") or "")
        result["category"] = "own"
        result["tone"] = "negative"
        result["own_mentioned"] = True
        result["negative_target"] = "own"
        result["clipping_recommended"] = True
        result["evidence"] = str(deterministic.get("evidence") or "")
        if not explicit_provider.startswith(("groq:", "gemini:")):
            result["provider"] = "rules:deterministic-risk-v1"
        result["confidence"] = deterministic.get("confidence") or 0.995
        if not result.get("clipping_reason"):
            result["clipping_reason"] = "당사 직접 리스크로 사실관계와 대응 필요성을 우선 확인할 기사입니다."

    cached_own_scope = (
        result.get("own_mentioned") is True
        or result.get("category") in {"own", "sponsorship"}
        or result.get("negative_target") == "own"
    )
    if not source_own_mentioned:
        result["own_mentioned"] = False
        if result.get("negative_target") == "own":
            result["negative_target"] = "none"
        if result.get("category") in {"own", "sponsorship"}:
            result["category"] = rule_category if rule_category not in {"own", "sponsorship"} else "other"
        if result.get("tone") == "positive":
            result["tone"] = rule_tone if rule_tone != "positive" else "neutral"
        if cached_own_scope:
            result["provider"] = "rules:source_evidence_guard_v1"
            result["reason"] = "제목·본문 원문에 당사명이 없어 과거 캐시의 당사 판정을 폐기"
            result["clipping_recommended"] = False
            result["clipping_reason"] = ""

    if is_external_insurance_noise_article(article):
        result["category"] = "other"
        result["tone"] = "exclude"
        result["own_mentioned"] = False
        result["negative_target"] = "none"
        result["clipping_recommended"] = False
        result["clipping_reason"] = ""
        article["_category"] = result["category"]
        article["_tone"] = result["tone"]
        article["category"] = result["category"]
        article["tone"] = result["tone"]
        return apply_classification_contract(article, result)

    if is_own_sponsored_sports_article(article):
        result["category"] = "sponsorship"
        result["tone"] = "positive" if is_own_sponsored_sports_brand_article(article) else "neutral"
        result["own_mentioned"] = True
        result["negative_target"] = "none"
        result["clipping_recommended"] = is_own_sponsored_sports_brand_article(article)
        if result["clipping_recommended"] and not result.get("clipping_reason"):
            result["clipping_reason"] = "당사 주최 대회의 브랜드·스폰서십 노출 성과로 보존할 기사입니다."
        article["_category"] = result["category"]
        article["_tone"] = result["tone"]
        article["category"] = result["category"]
        article["tone"] = result["tone"]
        return apply_classification_contract(article, result)

    if is_routine_ga_channel_performance_article(article):
        result["category"] = routine_ga_channel_performance_category(article)
        result["tone"] = routine_ga_channel_performance_tone(article)
        result["own_mentioned"] = is_own_article(article)
        result["negative_target"] = "none"
        result["clipping_recommended"] = (
            result["category"] == "own" and result["tone"] == "positive"
        )
        result["clipping_reason"] = (
            "당사가 제목에서 우수한 GA 채널 실적으로 직접 부각된 정기 통계 보도입니다."
            if result["clipping_recommended"]
            else ""
        )
        result["evidence"] = str(article.get("title") or "")[:500]
        table_reason = {
            "own": "당사의 실적 또는 순위가 직접 언급된 통계입니다.",
            "competitor": "특정 GA의 실적 또는 판매 순위 경쟁이 중심인 통계입니다.",
            "industry": "보험사의 판매 채널별 실적을 비교한 통계입니다.",
        }
        result["reason"] = table_reason[result["category"]] + " 순위 등락 자체는 당사 부정 경보 사유가 아닙니다."
        result["confidence"] = 1.0
        result["provider"] = "rules:routine_ga_channel_performance_v1"
        article["_category"] = result["category"]
        article["_tone"] = result["tone"]
        article["category"] = result["category"]
        article["tone"] = result["tone"]
        return apply_classification_contract(article, result)

    if is_own_article(article):
        result["own_mentioned"] = True
        if source_own_role == "primary" and own_in_title and result["category"] not in {"sponsorship"}:
            result["category"] = "own"
        elif source_own_role == "primary" and result["category"] in {"other", "exclude"}:
            result["category"] = "own"
        elif (source_own_role in {"secondary", "incidental"} and result["category"] in {"own", "sponsorship"}
              and not is_substantive_list_mention(article, source_own_role)):
            result["category"] = (rule_category if rule_category not in {"own", "sponsorship"}
                                  else insurance_subject_category(article) or "other")

    if is_own_brand_reputation_leader_article(article):
        result["category"] = "own"
        result["tone"] = "positive"
        result["own_mentioned"] = True
        result["negative_target"] = "none"
        result["clipping_recommended"] = True
        if not result.get("classification_reason"):
            result["classification_reason"] = "당사가 브랜드평판 1위로 직접 노출된 성과성 보도입니다."

    if is_competitor_brand_reputation_against_own(article):
        result["category"] = "competitor"
        result["tone"] = "caution"
        result["negative_target"] = "none"
        result["own_mentioned"] = True

    if is_settlement_support_list_article(article):
        result["category"] = "regulation"
        result["tone"] = "caution"
        result["negative_target"] = "none"
        result["own_mentioned"] = is_own_article(article)

    if is_non_business_noise(article):
        result["category"] = "other"
        result["tone"] = "neutral"
        result["negative_target"] = "none"
        result["clipping_recommended"] = False
        result["clipping_reason"] = ""
        relevance_reason = source_role_noise_reason(article)
        if relevance_reason:
            result["provider"] = "rules:source-role-v1"
            result["reason"] = relevance_reason
            result["evidence"] = original_article_title(article)[:500]

    if is_own_sales_performance_positive_article(article):
        result["category"] = "own"
        result["tone"] = "positive"
        result["own_mentioned"] = True
        result["negative_target"] = "none"
        result["clipping_recommended"] = True

    if is_own_direct_negative_article(article):
        force_own_direct_negative_context()

    if is_relief_support_article(article):
        result["tone"] = "positive" if is_own_positive_focus_article(article) else "neutral"
        result["negative_target"] = "none"

    if is_preventive_security_article(article):
        result["tone"] = "neutral"
        result["negative_target"] = "none"

    if is_investment_downgrade_article(article) or is_stock_decline_article(article) or is_settlement_support_caution_article(article):
        result["tone"] = "caution"
        if result["negative_target"] == "own":
            result["negative_target"] = "none"

    if is_own_brand_reputation_leader_article(article):
        result["category"] = "own"
        result["tone"] = "positive"
        result["own_mentioned"] = True
        result["negative_target"] = "none"
        result["clipping_recommended"] = True

    if is_own_certified_agent_performance_article(article):
        result["category"] = "own"
        result["tone"] = "positive"
        result["own_mentioned"] = True
        result["negative_target"] = "none"
        result["clipping_recommended"] = True
        result["confidence"] = 1.0
        result["provider"] = "rules:own_certified_agent_performance_v2"
        result["reason"] = "당사 우수인증설계사 인증·성과 보도로 직접 리스크와 분리"

    if is_own_direct_negative_article(article):
        force_own_direct_negative_context()

    quality_decision = deterministic_risk.classify(article)
    if (not article.get("_feedback_applied") and not quality_decision["alert_eligible"]
            and source_own_role != "primary" and not own_in_title
            and not is_substantive_list_mention(article, source_own_role)
            and result.get("provider") != "rules:source-role-v1"):
        focus = insurance_headline_focus(article)
        if focus:
            category, tone = focus
            lead = original_article_lead(article)
            result.update(category=category, tone=tone, negative_target="none",
                          provider="rules:insurance-headline",
                          evidence=f"{article.get('title') or ''} {lead}".strip()[:500],
                          reason=insurance_scope.headline_reason(source_headline(article), lead,
                                                                str(article.get("source") or ""), category, tone),
                          clipping_recommended=False, clipping_reason="")
    if (not article.get("_feedback_applied")
            and "contextual_risk_reference" in quality_decision["matched_rule_keys"]):
        topic = rule_category
        if not deterministic_risk.OWN_PATTERN.search(str(article.get("title") or "")):
            topic = ("regulation" if re.search(r"등록\s*취소|영업\s*정지|과태료|과징금|제재", str(article.get("title") or ""))
                     else insurance_subject_category(article) or "industry")
        result.update(category=topic, tone="caution", negative_target="none",
                      evidence=quality_decision["evidence"], provider="rules:risk-background-v1",
                      reason="과거 제재나 향후 가능성을 인용한 보도이며, 새로운 당사 사건의 근거는 확인되지 않았습니다.",
                      clipping_recommended=False, clipping_reason="")
    if (not article.get("_feedback_applied") and not quality_decision["alert_eligible"]
            and "guardrail_sales_quality_improvement" in quality_decision["matched_rule_keys"]):
        result.update(tone=quality_decision["suggested_tone"], negative_target="none", clipping_recommended=False,
                      clipping_reason="", provider="rules:sales-quality-statistics-v1",
                      reason="불완전판매비율 0%·감소·최저권은 판매품질 개선 지표이며 피해 발생과 구분합니다.")

    earnings_tone = deterministic_risk.financial_performance_tone(article)
    if not article.get("_feedback_applied") and earnings_tone and not quality_decision["alert_eligible"]:
        result.update(category="own", tone=earnings_tone, own_mentioned=True, negative_target="none",
                      clipping_recommended=earnings_tone == "positive", provider="rules:earnings-context-v1",
                      evidence=original_article_title(article)[:500], confidence=0.995,
                      reason="당사 실적 성장 중심 보도" if earnings_tone == "positive" else "당사 실적의 수익성 감소·악화 지표를 함께 다룬 보도")

    if (not article.get("_feedback_applied") and not quality_decision["alert_eligible"]
            and not quality_decision["review_required"] and is_confirmed_shareholder_return(article)):
        result.update(category="own", tone="positive", own_mentioned=True, negative_target="none",
                      clipping_recommended=True, provider="rules:shareholder-return-v1",
                      evidence=str(article.get("title") or "")[:500],
                      reason="당사가 자사주 소각을 결정했거나 주주환원 목적의 매입을 확정한 보도입니다.")

    if result["tone"] == "positive" and result["category"] != "own":
        result["tone"] = "neutral"
    if result["tone"] == "positive" and result["category"] == "own" and not is_own_positive_focus_article(article):
        result["tone"] = "neutral" if rule_tone != "caution" else "caution"

    stock_tone = own_stock_move_tone(article)
    if (stock_tone and not article.get("_feedback_applied") and not quality_decision["alert_eligible"]
            and not quality_decision["review_required"]):
        result.update(category="own", tone=stock_tone, own_mentioned=True, negative_target="none",
                      provider="rules:own-stock-move-v1", evidence=original_article_title(article)[:500],
                      reason="당사 주가 상승 보도" if stock_tone == "positive" else "당사 주가 하락 보도")

    citation = own_financial_risk_citation(article)
    if (citation and result["category"] != "own" and result["tone"] != "negative"
            and not article.get("_feedback_applied") and not quality_decision["alert_eligible"]):
        result.update(category="own", tone="caution", own_mentioned=True, own_role="secondary",
                      negative_target="none", provider="rules:own-financial-risk-citation-v1",
                      evidence=citation[:500], reason="당사 재무 지표가 업계 위험 사례로 인용됐습니다.")

    correction = (None if article.get("_feedback_applied") or result["tone"] == "negative"
                  or quality_decision["alert_eligible"] or quality_decision["review_required"]
                  else reviewed_tone_correction(article, result["category"], result["tone"], result.get("provider") or ""))
    if (result["category"] == "own" and result["tone"] == "positive" and quality_decision["review_required"]
            and not article.get("_feedback_applied")):
        # An unclear risk word never makes a personnel notice good news; a caution is left as it is.
        announcement = own_announcement_tone(article, result.get("provider") or "")
        correction = ("own", *announcement) if announcement and announcement[0] == "neutral" else None
    if correction:
        category, tone, reason = correction
        result.update(category=category, tone=tone, negative_target="none", reason=reason,
                      provider="rules:reviewed-headline-v1", evidence=source_headline(article)[:500])

    capacity_evidence = deterministic_risk.security_capacity_evidence(article)
    if capacity_evidence and not deterministic_risk.classify(article).get("alert_eligible"):
        result.update(category="own", tone="caution", own_mentioned=True,
                      negative_target="none", evidence=capacity_evidence,
                      reason="당사 정보보호 인력·투자 부족을 지적한 보도. 실제 침해 사고와 구분해 우선 확인",
                      provider="rules:own_security_capacity_review", confidence=0.95,
                      clipping_recommended=True,
                      clipping_reason="당사 정보보호 역량에 관한 원문 지적을 확인할 기사입니다.")

    direct_own_negative = (
        result["category"] == "own"
        and result["tone"] == "negative"
        and result["own_mentioned"]
        and result["negative_target"] == "own"
        and bool(result["evidence"])
    )
    if result["tone"] == "negative" and not direct_own_negative:
        if result["category"] in {"regulation", "competitor", "industry", "own"} or result["negative_target"] in {"industry", "competitor", "policy"}:
            result["tone"] = "caution"
        else:
            result["tone"] = "neutral"

    if result["category"] == "own" and not result["own_mentioned"]:
        result["category"] = rule_category if rule_category != "own" else "industry"

    recommended = result.get("clipping_recommended")
    if recommended is None:
        recommended = should_recommend_clipping(article, result)
    result["clipping_recommended"] = bool(recommended)
    if not result.get("clipping_reason"):
        result["clipping_reason"] = build_clipping_reason(article, result) if result["clipping_recommended"] else ""

    article["_category"] = result["category"]
    article["_tone"] = result["tone"]
    article["category"] = result["category"]
    article["tone"] = result["tone"]
    return apply_classification_contract(article, result)


def should_recommend_clipping(article: dict, context: dict) -> bool:
    """Recommend only articles that are useful for executive PR clipping."""
    if context.get("tone") == "exclude" or context.get("category") == "other":
        return False
    if context.get("category") == "sponsorship":
        return is_own_sponsored_sports_brand_article(article)
    if is_non_business_noise(article):
        return False
    if context.get("category") == "own":
        return context.get("tone") in {"positive", "caution", "negative", "neutral"}
    if context.get("tone") in {"negative", "caution"} and context.get("category") in {"regulation", "competitor", "industry"}:
        return True
    if context.get("category") == "regulation" and any(word in article_context_text(article) for word in ("수수료", "1200%", "설계사", "GA", "보험대리점", "내부통제", "불완전판매")):
        return True
    return False


def build_clipping_reason(article: dict, context: dict) -> str:
    category = context.get("category")
    tone = context.get("tone")
    if category == "own" and tone == "positive":
        return "당사 우호 보도로 홍보 활용 여부를 검토할 기사입니다."
    if category == "own" and tone == "negative":
        return "당사 직접 리스크로 사실관계와 대응 필요성을 우선 확인할 기사입니다."
    if category == "own" and tone == "caution":
        return "당사 언급이 포함된 주의 이슈로 임원 보고 후보입니다."
    if category == "own":
        return "당사 직접 언급 기사로 노출 맥락 확인이 필요합니다."
    if category == "sponsorship":
        return "당사 주최 대회의 브랜드·스폰서십 노출 성과로 별도 보존할 기사입니다."
    if category == "regulation":
        return "정책·감독 변화가 영업환경에 미칠 영향을 확인할 기사입니다."
    if category in {"competitor", "industry"} and tone in {"negative", "caution"}:
        return "GA·보험업계 리스크 흐름을 보여주는 관찰 기사입니다."
    return "언론 동향 판단에 참고할 기사입니다."


def is_direct_own_negative_article(article: dict) -> bool:
    context = apply_context_safety_guardrails(article, article.get("_ai_context"))
    return context.get("alert_eligible") is True


def score_article(article: dict) -> int:
    title = article.get("title", "")
    desc = article.get("description", "")
    text = f"{title} {desc}"
    score = 0

    if article.get("_category") == "sponsorship":
        score += 2
    elif is_routine_ga_channel_performance_article(article):
        score += 4
    elif is_own_article(article):
        score += 14
    elif article.get("_category") in {"regulation", "competitor"}:
        score += 8
    elif article.get("_category") == "industry":
        score += 4

    if article.get("keyword") and article["keyword"] in title:
        score += 4
    if any(press in text for press in MAJOR_PRESS):
        score += 3
    if article.get("_category") != "sponsorship" and is_own_article(article) and any(word in title for word in NEGATIVE_WORDS):
        score += 6
    if is_investment_downgrade_article(article):
        score += 8
    if any(word in title for word in REGULATION_WORDS):
        score += 4
    if any(word in text for word in REPUTATION_WORDS):
        score += 7
    if is_own_article(article) and any(word in text for word in REPUTATION_WORDS):
        score += 5
    if len(title) < 15:
        score -= 2
    if is_non_insurance_financial_legal_noise_article(article):
        score -= 30
    if is_non_business_noise(article):
        score -= 20
    return score


def is_substantive_list_mention(article: dict, own_role: str) -> bool:
    if own_role != "secondary" or not has_own_evidence(article):
        return False
    if is_investment_downgrade_article(article) or is_preventive_security_article(article):
        return True
    # Only an attributable, completed agreement, not a list of prospective partners.
    return bool(re.search(
        r"인카금융(?:서비스)?(?:와|과|는|가)\s*[^.!?…]{0,65}?(?:(?:업무|서비스|사업|제휴)\s*협약|MOU|공동\s*개발\s*계약)"
        r"(?:\s*\(MOU\))?[을를]?\s*(?:체결했|맺었|체결하였)(?!다는\s*(?:사실이\s*없|보도는\s*사실무근))",
        original_article_lead(article), re.I,
    ))


def _is_authority_release(article: dict) -> bool:
    raw = article.get("raw") if isinstance(article.get("raw"), dict) else {}
    # The stored projection retains the issuing department only in the source payload.
    return (article.get("source") in {"금융위원회", "금융감독원"}
            and bool(article.get("regulator_department") or raw.get("regulator_department")))


def categorize(article: dict) -> str:
    text = article_summary_text(article)
    if is_external_insurance_noise_article(article):
        return "other"
    if is_own_sponsored_sports_article(article):
        return "sponsorship"
    if is_non_business_noise(article):
        return "other"
    if is_own_brand_reputation_leader_article(article):
        return "own"
    if is_routine_ga_channel_performance_article(article):
        return routine_ga_channel_performance_category(article)
    if is_settlement_support_list_article(article):
        return "regulation"
    own_role = classify_own_role(article)
    if own_role == "primary" or is_substantive_list_mention(article, own_role):
        return "own"
    focus = insurance_headline_focus(article)
    if focus:
        return focus[0]
    if _is_authority_release(article):
        return "regulation"
    rule = matched_context_rule(text)
    rule_category = rule.get("category")
    if rule_category in {"exclude", "other"}:
        return "other"
    subject_category = insurance_subject_category(article)
    # Explicit policy rules and sales-conduct evidence outrank company type.
    if subject_category == "regulation":
        return "regulation"
    if subject_category and rule_category != "regulation" and not is_sales_conduct_context_text(text):
        return subject_category
    if rule_category in KEYWORD_CATEGORIES and rule_category != "own":
        return rule_category
    if is_competitor_brand_reputation_against_own(article):
        return "competitor"
    if is_sales_conduct_context_text(text):
        return "regulation"
    # The historic competitor list also contains carriers. Never use an insurer
    # name or the collection channel alone to infer a competing agency.
    if (_GA_SUBJECT.search(original_article_lead(article))
            and re.search(r"순위|선두|매출\s*\d+위|생산성|시장점유율", source_headline(article))
            and not _POLICY_ACT.search(text)):
        return "competitor"
    if any(name in text for name in _AGENCY_SUBJECTS):
        return "competitor"
    if any(name in text for name in _INSURER_SUBJECTS):
        return "industry"
    if any(keyword in text for keyword in REGULATION_WORDS):
        return "regulation"
    if any(keyword in text for keyword in INDUSTRY_WORDS) or insurance_scope.product_language(source_headline(article)):
        return "industry"
    return "other"


def source_headline(article: dict) -> str:
    """A syndicated publisher suffix is not part of the subject."""
    title = str(article.get("title") or "").strip()
    source = str(article.get("source") or "").strip()
    if source and title.endswith(" - " + source):
        return title[:-(len(source) + 3)].rstrip()
    return title


_GA_SUBJECT = re.compile(r"(?<![A-Za-z])GA(?![A-Za-z])|보험\s*대리점|보험판매전문회사|한보금|토스인슈어런스", re.I)
_POLICY_ACT = re.compile(
    r"과징금|과태료|제재|처분|등록\s*취소|업무\s*정지|법제화|보험업법|감독규정|규제\s*강화|"
    r"수수료.{0,20}(?:한도|상한|분급|공시|과당경쟁)|판매전문회사.{0,25}(?:논의|도입|책임|입법)|"
    r"권한.{0,18}당국\s*제동|광고\s*위반|제도\s*개선|준법\s*감시|감독국|감독\s*강화|"
    r"영업\s*실태\s*점검|계약체결비용.{0,24}(?:제동|한도|상한|공개)|위험계수")
_DATA_BREACH = re.compile(
    r"(?:개인|고객|계약자|가입자|설계사)\s*정보(?:가|도|까지|를)?\s*"
    r"(?:(?:[\d,.]+(?:만|천)?|수(?:십|백|천|만|십만|백만)|여러)\s*여?\s*(?:명|건)(?:분|의)?\s*)?"
    r"(?:유출|누출|노출|빠져나)"
)
_INSURANCE_DISTRESS = re.compile(
    r"(?:해킹|정보\s*유출|보안\s*(?:사고|점검)|개인정보\s*침해|고객\s*DB.{0,12}(?:유출|무단))|"
    r"(?:손해율|건전성|자본\s*확충|지급여력|보험업계|보험사|손보|생보).{0,38}(?:악화|부족|우려|한계|추가\s*손실|급락|뚫렸)|"
    r"(?:보험\s*사기|고의\s*사고|보험금.{0,10}(?:편취|꿀꺽)|꼼수\s*영업|실손24.{0,10}(?:차질|가로막))")
_BUSINESS_PRESSURE = re.compile(
    r"(?:성장|매출|실적|영업|투자손익|수익성|이익|배당|신계약).{0,14}(?:제약|부진|답보|둔화|출렁|정체|악화|차질|내리막|딜레마|할\s*수\s*없)|"
    r"손해율.{0,14}(?:급등|치솟|악화|배\s*높)|(?:적자|손실).{0,14}(?:지속|확대|키운|불어|늘어)|적자에도|"
    r"(?:연체율|부실률).{0,12}(?:상승|급증|두\s*배|쑥|치솟)|"
    r"보험금\s*청구.{0,8}(?:폭증|급증)|보험업계.{0,20}긴장|"
    r"(?:설계사|노조).{0,20}(?:갈등|분쟁).{0,10}(?:격화|재점화|확산)"
)
_INSURANCE_BUSINESS = re.compile(r"보험\s*(?:사|회사|금|료|모집|판매|계약|영업|설계사|업계|업법|협회|건전성|약관|상품)|"
                                 r"생보|손보|손해보험|생명보험|실손|종신보험|손해율|간병보험|퇴직연금")


def _insurer_financial_tone(title: str) -> str | None:
    """Assess the insurer's results, not sector regulation mentioned as background."""
    if (re.search(r"위반|과태료|제재|당국|금감원|금융위|보험업법|보험사기|불완전판매|분급제|감독규정", title)
            or _GA_SUBJECT.search(title) or any(name in title for name in _AGENCY_SUBJECTS)):
        return None
    if not (any(name in title for name in _INSURER_SUBJECTS)
            or re.search(r"보험사|손보사|생보사|손해보험|생명보험|실손|보험업계|신계약.{0,28}CSM", title)):
        return None
    if re.search(r"(?:자본\s*확충|자본\s*구조|흑자\s*전환).{0,25}(?:부담|과제|난항)", title) and not re.search(
            r"(?:부담|과제|난항).{0,10}(?:해소|극복|해결|마무리)", title):
        return "caution"
    if re.search(r"흑자\s*전환|적자\s*(?:폭\s*)?(?:축소|해소|탈출)|손실.{0,10}(?:축소|감소|만회)", title):
        return None
    if (re.search(r"(?:지급\s*여력|가용\s*자본|자본\s*여력|건전성|킥스|K-?ICS).{0,32}"
                  r"(?:하락|감소|악화|급락|급감|증발|뒷걸음|↓)|후순위채.{0,18}(?:미달|유찰)", title, re.I)
            and not re.search(r"회복|반등|개선|방어|해소|오보|부인|전망|우려에\s*선제|감소\s*폭\s*축소|하락\s*아니", title)):
        return "caution"
    if re.search(r"순손실|적자\s*(?:전환|지속|확대)|매각\s*무산|"
                 r"(?:실적|매출|수익|손보사|생보사).{0,30}역성장|투자(?:손익|수익)?\s*꺾였|"
                 r"적자.{0,14}(?:후순위채|자본확충|유상증자)|사업\s*철수.{0,15}실적\s*방어|"
                 r"(?:CSM|순이익|영업이익|보험손익|순익|이익률).{0,18}(?:감소|하락|급감|악화|↓)|"
                 r"(?:실손|비급여).{0,12}손실.{0,12}(?:키우|늘어|확대)", title):
        return "caution"
    if (re.search(r"신계약\s*(?:건수|단가|규모)", title)
            and re.search(r"단가|판매량|보장성", title)
            and not re.search(r"급감|적자|악화|역성장|부진|논란|위기|우려|제재", title)):
        return "neutral"
    if (re.search(r"분기|상반기|하반기|결산|잠정\s*실적|반등|회복|개선|호조|증가|성장", title)
            and re.search(r"순이익|순익|영업이익|누적\s*매출|보험손익", title)
            and not re.search(r"부진|둔화|역성장|적자|악화|논란|의혹|우려|손실|하향|쇼크|실패|난항|무산|과제|부담|정체", title)):
        return "neutral"
    return None


def _pension_transfer_reform(title: str) -> bool:
    return bool(re.search(r"퇴직연금|개인형\s*퇴직연금|(?<![a-z])IRP(?![a-z])", title, re.I)
                and re.search(r"실물\s*이전|계좌\s*전환|이전\s*길|갈아타기|갈아탄다", title)
                and re.search(r"도입|허용|개선|열린다|확대|내년|시행|가능(?:해|$|[. …])", title)
                and not re.search(r"반대|실패|무산|금지|위반|제재|피해|사기|논란|불가능|가능성|안\s*돼|어렵", title))


def _insurance_action_focus(title: str, lead: str, insurance_subject: bool) -> tuple[str, str] | None:
    """Distinguish an administrative measure, a criminal case and a relief program."""
    authority = r"(?:금융감독원|금감원|금융위(?:원회)?|금융당국|감독당국)"
    if _pension_transfer_reform(title):
        return "regulation", "neutral"
    if (re.search(r"보험(?:상품)?\s*판매", title) and re.search(r"점검|검사", title)
            and re.search(authority + r"|(?<![가-힣])당국", title)):
        # Inspections of sales conduct are distinct from reviewing sales
        # statistics or maintaining the sales system.
        if (re.search(r"(?:점검|검사)(?:할)?\s*(?:계획|사실|예정)(?:이|은)?\s*없|"
                      r"(?:점검|검사)(?:을|를)?\s*(?:철회|취소)|(?:점검|검사)\s*보도.{0,8}(?:부인|사실무근)", title + " " + lead)
                or (re.search(r"판매(?:량|액|\s*(?:통계|시스템))\s*점검", title)
                    and not re.search(r"사고|위반|제재|차질|부실|중단|피해|적발|유출|불완전판매", title + lead))):
            return "regulation", "neutral"
        if (re.search(r"판매\s*(?:실태|관행|채널|과정)?\s*(?:현장|집중|특별)?\s*(?:점검(?!표)|검사)", title)
                and not re.search(r"모의|자율|자체|예방\s*교육|검토\s*중|계획\s*없|오보|사실무근", title)):
            return "regulation", "caution"
    if (_GA_SUBJECT.search(title) and re.search(r"법률|법적\s*책임|법령", title)
            and re.search(r"개인정보|고객정보|설명\s*의무", title)
            and re.search(r"책임|의무|위반", title)):
        return "regulation", "caution"
    if (re.search(r"의무보험|보험\s*의무화", title)
            and re.search(r"보험.{0,12}(?:가입|도입).{0,10}의무화|의무\s*가입.{0,10}시행", lead)):
        return "regulation", "caution"
    if (re.search(r"실손", title) and re.search(r"할인|반값", title)
            and re.search(authority + r".{0,120}(?:할인제도|할인\s*특약)", lead)
            and not re.search(r"위반|논란|제재|제한|중단|폐지|미흡|반발|갈등", title)):
        return "regulation", "neutral"
    if (re.search(r"보험.{0,14}대신.{0,20}(?:직접지원|공공지원)", title)
            and re.search(r"전환|추진|계획", lead) and "논란" in title):
        return "regulation", "caution"
    if (re.search(r"(?:보험)?판매전문회사.{0,16}(?:제도화|도입|입법)", title)
            and re.search(r"보험|법인보험대리점|GA\b", title + " " + lead, re.I)):
        return "regulation", "caution"
    if ("보험사기" in title and re.search(r"결격|자격\s*제한", title)
            and re.search(r"도입|강화|확대", title) and re.search(r"정부|금융위|금감원|당국", lead)
            and not re.search(r"무산|철회|오보|부인", title)):
        return "regulation", "caution"
    if (re.search(r"보험사기.{0,12}(?:전력|전과|이력)", title)
            and re.search(r"모집|설계사|진입|결격|자격", title)):
        return "regulation", "caution"
    if (re.search(r"비급여.{0,12}(?:관리|규제).{0,10}(?:강화|개편)", title) and "실손" in lead
            and re.search(r"규제|제도|정부|당국", lead)):
        return "regulation", "caution"
    if (re.search(r"보험|실손", title) and re.search(r"(?:규약|규정).{0,8}개정", lead)
            and re.search(r"제도\s*도입|후속\s*조치", lead) and not re.search(r"위반|제재|논란", title)):
        return "regulation", "neutral"
    if (re.search(r"전\s*업권|全\s*업권|모든\s*업권", title)
            and re.search(r"해킹|보안|정보\s*유출", title)
            and re.search(r"보험업|보험사|보험대리점", lead)
            and re.search(authority, title + " " + lead)):
        return "regulation", "caution"
    if (re.search(authority, title)
            and ((insurance_subject and re.search(r"제한.{0,10}논란|과잉\s*제한|부당\s*규제", title))
                 or re.search(r"금융상품.{0,50}판매\s*규제", title))):
        return "regulation", "caution"
    if re.search(r"(?:손해사정사?|보험모집|보험대리점)법.{0,14}(?:발의|제정|개정)", title):
        return "regulation", "caution"
    if insurance_subject:
        if (re.search(authority, title) and
                re.search(authority + r"[^.!?]{0,75}(?:등록\s*취소|업무\s*정지|과징금|과태료|영업\s*정지)", lead)
                and not re.search(r"무혐의|무죄|철회|취소\s*처분\s*취소|피했", title)):
            return "regulation", "caution"
        if (re.search(r"보험(?:상품|사|금|모집|판매).{0,30}점검", title)
                and re.search(authority + r"(?:이|은|가|는)\s*[^.!?]{0,80}(?:실태\s*점검|현장\s*검사|점검에\s*나)", lead)):
            return "regulation", "caution"
        if re.search(r"보험사.{0,15}(?:위험관리|건전성|자본적정성)\s*공시.{0,12}(?:의무|강화|개편)", title):
            return "regulation", "caution"
        if (re.search(r"실손보험(?:금|료)?.{0,35}(?:부담\s*완화|환급|청구\s*간소화)", title)
                and re.search(r"숙려기간|전환.{0,15}권유.{0,12}금지|제도\s*개선", lead)
                and not re.search(r"위반|제재|피해|분쟁|거절", title)):
            return "regulation", "neutral"
    if (re.search(r"종신|저축성보험|보험상품", title) and re.search(r"절판\s*(?:마케팅|몰이)", title)
            and re.search(authority + r"[^.!?]{0,50}(?:판매\s*중단|경고|단속|점검)", lead)):
        return "regulation", "caution"
    if (re.search(r"검거|기소|송치|구속", title)
            and not re.search(authority + r"|과징금|과태료|등록\s*취소|영업\s*정지|제재|보험업법", title)
            and (re.search(r"브로커|페이백|알선|리베이트|뒷돈|허위|편취|보험사기", title)
                 or re.search(r"브로커.{0,65}보험설계사", lead))
            and (re.search(r"보험\s*(?:가입|모집|계약|사기|금)", title)
                 or re.search(r"보험설계사.{0,40}(?:모집책|고용|가담|알선|연루|일당|경찰에\s*적발)|허위\s*보험금", lead))):
        return "industry", "caution"
    return None


_DIGEST_COMPANY = re.compile("|".join(map(re.escape, sorted(
    {*_AGENCY_SUBJECTS, *_INSURER_SUBJECTS, "토스인슈어런스"}, key=lambda name: (-len(name), name)
))))


def _sector_digest(title: str, lead: str) -> bool:
    """A list of companies in an industry bulletin has no single GA subject."""
    tag = re.match(r"^\[(?:보험|생보|손보)(?:업계|권|업권)?\s*(?:동향|소식|브리핑|뉴스|단신)\]\s*", title)
    if not tag or re.search(r"제재|위반|고발|적발|영업정지|거부|피해|논란|해킹|과징금|유출|"
                            r"공시\s*의무|과태료|규제|현장\s*검사|시정\s*명령|실태\s*점검", lead):
        return False
    # Use longest matches: a carrier's name may be the prefix of a GA's name.
    names = set(_DIGEST_COMPANY.findall(title[tag.end():]))
    return bool(len(names) > 1 and names.intersection(_INSURER_SUBJECTS)
                and not re.search(r"[가-힣A-Za-z]", _DIGEST_COMPANY.sub("", title[tag.end():])))


_OPERATING_SUBJECT = re.compile(
    r"^(?:\[[^\]]{1,45}\]\s*)*(?:대형|중소형|주요|국내|독립)?\s*"
    r"(?:(?P<ga>(?:법인\s*)?보험\s*대리점|GA(?:협회)?|" + "|".join(map(re.escape, _AGENCY_SUBJECTS))
    + r")|(?:생명|손해)?보험(?:회사|사|협회|업계)|(?:생보|손보)(?:사|업계|협회)|" + "|".join(map(re.escape, _INSURER_SUBJECTS))
    + r")(?=[,，…\s은는이가])", re.I
)


def insurance_headline_focus(article: dict) -> tuple[str, str] | None:
    """Specific headline evidence outranks a publisher suffix or a query routing hint."""
    title = source_headline(article)
    if deterministic_risk.OWN_PATTERN.search(title) or re.search(_VOLLEYBALL + r"|프로야구|선수단|경기장|시구|농구|스폰서|연예", title, re.I):
        return None
    ga = bool(_GA_SUBJECT.search(title))
    carrier = any(name in title for name in _INSURER_SUBJECTS) or bool(
        re.search(r"(?<![가-힣])메트라이프(?=[,·\s])", title))
    material = bool(_INSURANCE_BUSINESS.search(title)) or carrier
    regulator = bool(re.search(r"금감원|금융위(?:원회)?|금융감독원|금융당국", title))
    lead = original_article_lead(article)
    if (re.match(r"^\[(?:사회|사건|지역|뉴스|오늘의)?\s*(?:pick|픽|단신|브리핑|사건사고|뉴스종합)\]", title, re.I)
            and not regulator):
        # Only use a direct event in the digest, never an adjacent story or a generated summary.
        text = article.get("body") if deterministic_risk.article_body.verified_body(article) else lead
        text = re.split(r"관련\s*기사|함께\s*본|인기\s*(?:뉴스|기사)|많이\s*본|추천\s*기사", text or "", 1)[0]
        if (re.search(r"(?:경찰|검찰)[^.!?\n]{0,100}보험\s*사기\s*혐의[^.!?\n]{0,36}"
                      r"(?:검찰에\s*넘겼|구속했|적발했|기소했|송치했)", text)
                and not re.search(r"무혐의|무죄|오보|정정보도|사실무근", title + lead)):
            return "industry", "caution"
    if insurance_scope.confirmed_insurance_ad_finding(title, lead):
        return "regulation", "caution"
    if (ga or material or re.search(r"생보사|손보사", title)) and insurance_scope.enforcement_result(title, lead):
        return "regulation", "caution"
    if insurance_scope.aggregate_ga_performance(title):
        return "industry", _aggregate_ga_tone(title)
    if _digest_insurance_product(title, lead):
        return "industry", "neutral"
    if (not carrier and not ga and not regulator and not material
            and insurance_scope.non_insurance_reference(title, lead)):
        return "other", "neutral"
    if re.search(r"보험료|해지환급금", title) and "해지" in title:
        # A DB replay keeps the source stamp in raw. Never pair a newer title
        # or edited content with the evidence from an older article.
        raw = article.get("raw") if isinstance(article.get("raw"), dict) else {}
        body = article.get("body") or article.get("content")
        if body and (deterministic_risk.article_body.verified_body(article)
                     or (not article.get("_body_scope") and body == (raw.get("body") or raw.get("content"))
                         and raw.get("title") == article.get("title")
                         and raw.get("link") == article.get("link")
                         and deterministic_risk.article_body.verified_body(raw))):
            lead = body[:360]
    subject = _OPERATING_SUBJECT.match(title)
    carrier_actor = bool(subject and not subject["ga"] and carrier)
    event = insurance_scope.reported_event(
        title, lead, carrier=carrier, carrier_actor=carrier_actor, ga=ga,
    )
    if event:
        return event
    if subject and not regulator and insurance_scope.ordinary_operation(title, lead):
        return ("competitor" if subject["ga"] else "industry"), "neutral"
    if not regulator and not _POLICY_ACT.search(title):
        if (re.search(r"브랜드\s*평판|평판\s*지수", title)
                and re.search(r"\d+\s*위|상위권|선두|정상|순위|톱\s*\d+", title)
                and (ga or carrier or re.search(r"생보사|손보사|보험사|생명보험|손해보험", title))
                and not is_competitor_brand_reputation_against_own(article)
                and not re.search(r"의혹|하락|급락|논란|조작|경고|제재|실추|추락|폭락|부실", title)):
            return ("competitor" if ga else "industry"), "neutral"
        if (carrier and re.search(r"무상\s*감자|자본\s*잠식|지급여력.{0,10}(?:하락|미달)", title)
                and not re.search(r"해소|탈출|철회|무산|부인|사실무근", title)):
            return "industry", "caution"
        if (re.search(r"보험\s*계약\s*대출|보험을?\s*깼|해약\s*환급금", title)
                and re.search(r"급전|생활고|생계비|불황|불가피|불황형", title)
                and re.search(r"증가|급증|돌파|급감|깼|해지|늘어", title)):
            return "industry", "caution"
        if (not ga and re.search(r"보험", title) and re.search(r"리베이트|불법\s*모집|허위\s*계약|보험\s*사기", title)
                and re.search(r"일당.{0,14}(?:구속|검거|적발|송치|기소|덜미)|편취.{0,14}(?:구속|검거|적발|송치)", title)):
            return "industry", "caution"
    if _is_authority_release(article) and re.search(r"보험사기.{0,25}예방", title):
        if (re.search(r"고의\s*(?:충돌|접촉|사고)|표적\s*(?:사고|충돌)|사고\s*유발|허위\s*입원", title)
                and not re.search(r"모의|가상|무혐의|훈련|오해|사실무근", title)):
            return "regulation", "caution"
        return "regulation", "neutral"
    if ((carrier or re.search(r"생보사|손보사|보험사", title))
            and re.search(r"보험사기.{0,10}(?:탐지|예방|방지).{0,10}(?:시스템|솔루션|프로그램|기술로\s*방어)", title)
            and not re.search(r"실패|위반|적발|피해|미흡|제재|사고|오류|논란|부실|의혹|검거|편취|송치|기소", title + lead)):
        return "industry", "neutral"
    action = _insurance_action_focus(title, lead, ga or material)
    if action:
        return action
    if carrier and _sector_digest(title, lead):
        return "industry", "neutral"
    if (not _POLICY_ACT.search(title)
            and insurance_scope.consumer_fee_commentary(title, lead, str(article.get("source") or ""))):
        return "industry", "caution"
    impact_lead = lead
    if (re.search(r"(?:영업|업무)\s*정지|등록\s*취소", title)
            and re.search(r"검사|조사|모집\s*질서", title)):
        # The issuer of a sanction may first appear after a generic news deck.
        impact_lead = " ".join(deterministic_risk.source_values(article))[:900]
    impact = insurance_scope.insurance_impact(title, impact_lead, carrier=carrier, ga=ga)
    if impact:
        return impact
    if not ga and not carrier and lead and not any(name in title for name in _AGENCY_SUBJECTS):
        raw = article.get("raw") if isinstance(article.get("raw"), dict) else {}
        if (not any(source.get(key) for source in (article, raw) for key in ("body", "content"))
                and not deterministic_risk.article_body.verified_source_evidence(article)
                and not contains_own_name(lead)
                and insurance_scope.secondary_reference(title, lead, str(article.get("pub_date") or ""))):
            return "other", "neutral"
    # Quantities and particles can separate the affected records from the incident.
    if not regulator and not _POLICY_ACT.search(title):
        if (material or ga) and insurance_scope.security_nonincident(title, lead):
            return ("competitor" if ga else "industry"), "neutral"
        if (material or ga) and _DATA_BREACH.search(title):
            prevention = re.search(r"(?:유출|노출|누출).{0,10}(?:예방|방지|차단|훈련|미발생|사실무근|부인)|"
                                   r"(?:유출|노출|누출)\s*(?:사실|정황|흔적)?(?:이|은|도)?\s*(?:없|아니)", title)
            incident = re.search(r"(?:예방|방지|차단)\s*실패|피해자|유출\s*확인|유출.{0,12}적발|"
                                 r"\d+\s*명.{0,16}유출(?:돼|됐|되었)", title)
            return ("competitor" if ga else "industry"), ("neutral" if prevention and not incident else "caution")
        if (re.search(r"해킹|해커|정보\s*유출|보안\s*사고", title) and _DATA_BREACH.search(lead)
                and re.search(r"(?:생명보험|손해보험|보험사|손보사|생보사)[^.!?]{0,75}(?:유출|누출)(?:됐|되었|됐다)", lead)
                and not re.search(r"모의|가정|훈련|만약|예방|사실무근|오보", title + " " + lead)):
            return "industry", "caution"
    if material and re.search(r"기본\s*자본.{0,16}(?:규제|공시|의무)|사업비.{0,16}(?:공시|공개)", title):
        return "regulation", "caution"
    if (not regulator and not _POLICY_ACT.search(title)
            and not re.search(r"위반|제재|비위|분쟁|영업\s*정지|횡령|논란|조사|당국|의혹|정보\s*유출|사기", title)):
        if ((carrier or re.search(r"보험|생보|손보", title))
                and (re.search(r"(?:협회장|부회장|대표|사장).{0,24}(?:임기\s*만료|연임|재신임|인선|취임)", title)
                     or re.search(r"표창|포상|공로상|수상", title))
                and not re.search(r"무산|좌절|과제|불발|사퇴|우려|취소|급감|급락|감봉|징계|문책|위기|경고|"
                                  r"빨간불|피해|갈등|적발|부담|손실|부실|의결|해임|배임|하락|해킹", title)
                and not _BUSINESS_PRESSURE.search(title) and not _INSURANCE_DISTRESS.search(title)
                and _insurer_financial_tone(title) != "caution"):
            return "industry", "neutral"
    if (not regulator and not _POLICY_ACT.search(title)
            and not re.search(r"제재|위반|확정|무혐의|반박|철회|오보|무산된", title)):
        if (ga and re.search(r"보상체계|지점\s*운영비|M&A|인수합병", title, re.I)
                and re.search(r"과제|압박|올스톱|불확실|지연|난항", title)):
            return "competitor", "caution"
        if (re.search(r"보험료", title) and re.search(r"과다\s*(?:납부|징수)|더\s*냈|초과\s*징수|이중\s*납부", title)
                and not re.search(r"조회|찾아주기|돌려받는\s*법|정산\s*안내", title)):
            return "industry", "caution"
        if (re.search(r"특약.{0,14}(?:하향|축소|폐지)", title) and re.search(r"보험료.{0,10}(?:인상|부담|상승)", title)):
            return "industry", "caution"
        if (re.search(r"장애|복구|중단|차질", title)
                and re.search(r"손실.{0,30}보험금\s*청구|보험금\s*청구.{0,15}(?:급증|손실)", lead)):
            return "industry", "caution"
        if (re.search(r"병원|의원|성형외과", title)
                and re.search(r"보험설계사.{0,100}(?:모집책|환자\s*알선)", lead)
                and (re.search(r"진료(?:비|금액|비용)|수수료|리베이트", lead.replace(" ", ""))
                     or (re.search(r"브로커|일당|알선", title)
                         and re.search(r"경찰|검찰|범행", lead) and re.search(r"검거|구속|덜미|적발|송치", title)))):
            return "industry", "caution"
        if (ga and re.search(r"광고심의|협회", title) and "갈등" in title
                and not re.search(r"당국|규제|개정|법안", title)):
            return "competitor", "caution"
        if (re.search(r"보험대리점.{0,16}(?:인수|합병)", lead)
                and re.search(r"블라인드펀드|인수합병|사모펀드", title)
                and not re.search(r"무산|중단|반대|차질|우려|갈등|의혹", title + " " + lead)):
            return "competitor", "neutral"
    if re.search(r"손해율.{0,12}\d+(?:\.\d+)?배\s*높", title) and not regulator:
        return "industry", "caution"
    if (ga or material) and re.search(r"건전성\s*규제|보험업감독규정|보험\s*모집.{0,25}제재", title):
        return "regulation", "caution"
    if (re.search(r"보험|설계사|금소법|불완전판매", title)
            and re.search(r"과징금|과태료|제재|업무\s*정지|광고.{0,12}위반", title)
            and not re.search(r"무죄|혐의없음|제재\s*(?:취소|철회)|처분\s*취소", title)):
        return "regulation", "caution"
    if (re.search(r"보험|GA\b", title, re.I) and re.search(r"보험업법|보험\s*감독|금융청|금융당국|금융위", title)
            and re.search(r"계약자\s*보호|소비자\s*보호", title) and re.search(r"상시화|개편|제도\s*도입", title)):
        return "regulation", "neutral"
    if (material and not regulator and not _POLICY_ACT.search(title)
            and not re.search(r"철회|해결|해소|오해|무혐의|무죄|완화", title)):
        if (re.search(r"고지\s*의무.{0,8}위반", title) and re.search(r"쟁점|분쟁|논란|갈등", title)):
            return "industry", "caution"
        if (re.search(r"설계사.{0,12}환수|환수.{0,24}설계사", title)
                and re.search(r"기준|불투명|도마|분쟁|논란|일방", title + " " + lead)):
            return "industry", "caution"
        if (re.search(r"금통위|기준금리", title) and re.search(r"자본건전성|차환\s*비용|평가손익|지급여력", title)
                and re.search(r"긴장|촉각|불안|숨죽|부담|위기", title)):
            return "industry", "caution"
    if (re.search(r"장애|사고|재해|재난", title)
            and re.search(r"보험\s*(?:업계\s*)?손실.{0,90}\d+(?:억|조)", lead)):
        return "industry", "caution"
    if (not regulator and not _POLICY_ACT.search(title)
            and not re.search(r"위반|규제|당국|과징금|조사|적발|사고|논란|제도|불법", title)):
        if not re.search(r"피해|갈등|철회|규정|제재|허위|부진|우려|위기|부담|악화|분쟁|실패|무산|유출|위법|징계|해임", title):
            # Identify the operating company before interpreting its distribution channel.
            if (re.match(r"^(?:손해보험사|생명보험사|보험사|생보사|손보사)(?:들)?(?:가|는|,|\s)", title)
                    and (re.search(r"신임.{0,18}(?:전무|상무|임원|대표|부사장).{0,20}(?:선임|취임|임명)", title)
                         or re.search(r"GA(?:에\s|에$|\s*(?:담당|전용|영업망|전담)).{0,30}(?:제공|인수\s*완료|선임|확대|배치|지원)", title))):
                return "industry", "neutral"
            if (ga and re.search(r"(?:지원금|모집수수료).{0,10}지급.{0,10}(?:방식\s*비교|결정|앞당|변경)", title)
                    and not re.search(r"금융위|금감원|당국|의무|규제|분급|1200|과열|과당|상한|한도", title + lead)):
                return "competitor", "neutral"
        # A GA receiving education or support from a named carrier is not the actor.
        if (carrier and ga and re.search(r"제휴\s*GA|GA\s*(?:대상|와|(?:\d+\s*개사\s*)?초청)", title)
                and re.search(r"교육|세미나|협력|지원", title)
                and not re.search(r"피해|분쟁|급증|위기|경고|부실|중단|유출|적발|미흡|실패", title)):
            return "industry", "neutral"
        if (re.search(r"불완전판매|보험사기|민원", title)
                and re.search(r"사전\s*차단|원천\s*차단|예방|방지", title)
                and not re.search(r"실패|미흡|급증|피해|발생|유출|부실|줄지\s*않|갈등", title)):
            return ("competitor" if ga else "industry"), "neutral"
        if (carrier and not re.search(r"불법|부당|위반|제재|위기|부실|경고|사기|유출|적발|분쟁|급감|갈등|구멍", title)
                and (re.search(r"(?:고객|소비자)보호(?:지수|평가).{0,14}(?:우수|최고|선정)", title)
                     or (re.search(r"인사|프로필|신임\s*(?:부사장|임원|상무)", title)
                         and re.search(r"GA.{0,24}(?:거친|거쳐|경험|담당)", title)
                         and not re.search(r"보험대리점\s*대표|GA\s*대표", title))
                     or (re.search(r"세미나|발표회|설명회|교육", title)
                         and re.search(r"불완전판매.{0,18}(?:예방|차단|방지)", lead))
                     or (ga and re.search(r"(?:지분\s*투자|채널\s*총괄|채널\s*전담)", title)
                         and any(name in title.split("GA", 1)[0] for name in _INSURER_SUBJECTS)))):
            return "industry", "neutral"
        if (re.search(r"실손.{0,14}자기부담", title) and re.search(r"의료비\s*감소|진료비\s*감소", title)
                and not re.search(r"피해|부담\s*급증|반발", title)):
            return "industry", "neutral"
        if (re.search(r"실손", title) and re.search(r"\d+\s*%.{0,8}(?:오를|올라|인상|뛴다)", title)
                and re.search(r"보험료|손해율|적자상품", title + " " + lead)
                and not re.search(r"보험금|보장률|가입률|이익률|인상\s*(?:제한|억제|철회)", title)):
            return "industry", "caution"
        if ga and re.search(r"수수료.{0,10}(?:협상|교섭)", title):
            if re.search(r"판매전문회사.{0,18}(?:제도|도입|법안)|입법\s*예고|감독규정\s*개정", lead):
                return "regulation", "caution"
            if not re.search(r"협상권|교섭권|갈등|결렬|압박|차질|부담|급감|난항|위기|반발|불공정|논란|제재|과징금", title + " " + lead):
                return "competitor", "neutral"
        if ((ga or material) and _BUSINESS_PRESSURE.search(title)
                and not re.search(r"갈등\s*해소|급증\s*(?:억제|방지)|(?:부실|연체)률.{0,15}(?:개선|하락|안정)", title)):
            return ("competitor" if ga else "industry"), "caution"
        if (material and not ga and re.search(r"상품\s*경쟁|신상품\s*출시|임원\s*인사|인선|연임\s*추천|신임\s*대표", title)
                and not re.search(r"과제|우려|적자|부담|손실|경고", title)):
            return "industry", "neutral"
        if not material and not ga:
            if (re.search(r"영업|고객\s*매칭|설계사", title)
                    and any(name in lead[:90] for name in (*_AGENCY_SUBJECTS, "토스인슈어런스"))
                    and re.search(r"설계사.{0,40}(?:보장\s*분석|고객|보험상품)", lead)
                    and not re.search(r"제재|위반|민원|부당|불법|유출|사기|매매|불완전", title + lead)):
                return "competitor", "neutral"
            if (re.search(r"신입\s*(?:보험)?설계사.{0,8}(?:양성|교육)", title)
                    and _GA_SUBJECT.search(lead[:100]) and not re.search(r"실패|부실|논란|제재|위반", lead)):
                return "competitor", "neutral"
            if (re.search(r"인물|대표이사|인터뷰|인선", title) and _GA_SUBJECT.search(lead[:100])
                    and re.search(r"(?:강소|독립|대형|중소형)\s*GA|법인보험대리점", lead[:100])
                    and not re.search(r"보험사|생보사|손보사|은행|부실|분쟁|제재|위법|피해|환수", title + " " + lead)):
                return "competitor", "neutral"
            if (re.search(r"(?:책임보험|단체보험).{0,12}(?:사업자|주관사).{0,22}(?:선정|낙찰)", lead)
                    and not re.search(r"취소|특혜|논란|불공정|무효|수사|비리", title + " " + lead)):
                return "industry", "neutral"
            if (re.search(r"인공지능|AI\s*(?:도입|전환|활용)", title)
                    and re.search(r"보험금.{0,12}(?:심사|청구)|보험사기\s*탐지", lead)
                    and re.search(r"탐지|사전\s*예방|위험\s*예측", lead)
                    and not re.search(r"적발|제재|조사|실패|침해|피해|급증|과태료|당국|위반", title + " " + lead)):
                return "industry", "neutral"
            if re.search(r"내년|전망|예측", title) and insurance_scope.adverse_outlook(lead):
                return "industry", "caution"
            if (_GA_SUBJECT.search(lead[:95]) and re.search(r"영업\s*생산성|설계사\s*수|인당\s*생산성|정착률", lead)
                    and not re.search(r"제재|위반|과태료|불법|위법|환수|피해|과징금", lead)):
                return "competitor", "neutral"
    financial_tone = _insurer_financial_tone(title)
    if financial_tone:
        return "industry", financial_tone
    if not regulator and not _POLICY_ACT.search(title):
        if (re.search(r"보험사.{0,16}(?:책임.{0,8}(?:실종|회피)|폭리|불신)", title)
                or re.search(r"(?:종신|저축성보험|단기납).{0,38}환급률\s*(?:인하|하락|축소)", title)):
            return "industry", "caution"
    if re.search(r"(?:단체|개인)보험.{0,8}강요.{0,20}(?:의결|조사|제재)|"
                 r"보험사.{0,10}(?:건전성\s*평가|판매위탁\s*점검)|"
                 r"(?:금융권|보험업계|보험사).{0,30}예보료율.{0,10}(?:인상|낮춰|부담)", title):
        return "regulation", "caution"
    if re.search(r"보험료\s*체계\s*(?:정비|개편)|저축성보험.{0,32}전환\s*기한\s*확대", title):
        return "regulation", "neutral"
    if re.search(r"실시간\s*청구|치료\s*담보|여행\s*할인|해외\s*로밍", title):
        if (re.search(r"보험료|여행보험|보험상품", original_article_lead(article))
                and not re.search(r"제재|사기|청구\s*거절|문제|논란|피해|불법|위반", title)):
            return "industry", "neutral"
    if (re.search(r"마감시황|업앤다운|보험주\s*(?:시황|종가)", title)
            and (re.search(r"보험주|보험\s*(?:주요|관련|\d+\s*종목)", title) or contains_competitor_word(title))
            and re.search(r"등락|상승|하락|급등|폭등|반등|급락|폭락|거래일|↑|↓", title)
            and not re.search(r"제재|의혹|횡령|위반|매각|과징금|적발", title)):
        return "industry", "neutral"
    if (re.search(r"보험업감독규정.{0,16}(?:개정|시행)|계약체결비용.{0,24}(?:상한|한도|공개)", title)
            or (regulator and re.search(r"보험료|보험사|위험률", title) and re.search(r"지적|미흡|심사\s*기준", title))):
        return "regulation", "caution"
    if re.search(r"보험범죄|보험사기", title) and not regulator and re.search(r"조작|공모|편취|노린다", title):
        return "industry", "caution"
    if re.search(r"보험설계|보험모집|보험\s*판매", title) and re.search(r"무자격\s*모집|모집\s*자격|모집\s*규제", title):
        return "regulation", "caution"
    if ga and not regulator and not _POLICY_ACT.search(title):
        if re.search(r"수익\s*구조|인당\s*수수료|수수료\s*비중", title):
            return "competitor", "caution" if re.search(r"감소|압박|악화|부담", title) else "neutral"
        if re.search(r"(?:수수료|생산성).{0,24}(?:순위|톱\s*\d+)|실적.{0,28}(?:이연|수당).{0,12}부담", title):
            return "competitor", "caution" if "부담" in title else "neutral"
    if re.search(r"법안|규정|보안|입법|규율|법제화", title):
        if (re.search(r"발의|시행령|입법|법안|개정안", lead)
                and re.search(r"(?:보험대리점|보험회사|보험사에)[^.!?]{0,35}(?:보안규율|보안\s*의무|보안\s*규제)[^.!?]{0,15}(?:적용|부과|확대)", lead)
                and not re.search(r"적용\s*(?:제외|대상이\s*아니)|면제", lead)):
            return "regulation", "caution"
    # 수수료 개편이 인사·전략 기사의 배경으로만 나오면 정책 기사로 보지 않는다.
    policy_title = _FEE_TERM.sub(" ", title) if fee_mention_is_background(title, lead) else title
    if (ga or material) and (_POLICY_ACT.search(policy_title)
            or (regulator and re.search(r"보험사기|유의|주의보|실태|제3자|분쟁|반성문|부당|검사|점검|보험료.{0,25}받았", title))):
        return "regulation", "neutral" if "위험계수" in title and "낮" in title else "caution"
    if (re.search(r"(?:보험약관|실손보험금|보험료).{0,32}(?:간소화|찾아준|찾아주기|환급금\s*찾기)", title)
            or re.search(r"퇴직연금.{0,25}실물이전.{0,20}개선|예금자\s*보호\s*한(?:도|\.\.\.)", title)):
        return "regulation", "neutral"
    if re.search(r"시민안전보험|도민안전보험|구민안전보험|주민안전보험", title):
        return "industry", "neutral"
    if re.search(r"보험설계사.{0,15}(?:매입|구매|산)\s*(?:고객\s*)?DB|고객\s*DB.{0,15}(?:매매|불법\s*거래)", title):
        return "industry", "caution"
    if (re.search(r"실손보험료.{0,15}(?:아끼|할인|부담된다면)", title)
            and not re.search(r"피해|분쟁|민원|인상|위반", title)):
        return "industry", "neutral"
    if re.search(r"GA와\s*(?:손잡|협력)|설계사용.{0,12}(?:비서|플랫폼|시스템)|세전이익", title):
        if insurance_subject_category({"title": title.replace("GA와", "")}) == "industry":
            return "industry", "neutral"
    if _INSURANCE_DISTRESS.search(title):
        if (re.search(r"(?:유출|해킹|보험사기).{0,12}(?:예방|방지|모의훈련|차단)|유출\s*(?:없|아니)", title)
                and not re.search(r"(?:예방|방지|차단)\s*실패|피해자|유출\s*확인|유출.{0,12}적발|\d+\s*명.{0,16}유출", title)):
            return ("competitor" if ga else "industry", "neutral") if ga or material else None
        if ga:
            return "competitor", "caution"
        if material or insurance_subject_category({"title": title}) == "industry":
            return "industry", "caution"
    if ga and re.search(r"설계사\s*(?:교육|양성)|토스인슈어런스\s*대표", title):
        return "competitor", "neutral"
    # A description of how commissions work is not itself a new regulatory act.
    if not ga and not regulator and not material:
        if (re.search(r"보험설계사|보험계약", lead) and re.search(r"수수료|선지급", lead)
                and (re.search(r"해외\s*진출|현지화|해외\s*시장", title)
                     or re.search(r"^(?:과거|당시|예전).{0,100}(?:쓰였다|했었다|관행이었다)", lead))
                and not re.search(r"금융위|금감원|법안|제도|당국|규제|분급제|1200\s*%|위반|불법|논란|"
                                  r"시행|과징금|피해|강요|과도한|제재|적발|민원|불완전판매", title + " " + lead)):
            return "industry", "neutral"
    return None


def insurance_subject_category(article: dict) -> str:
    """Separate a publisher's main subject from search terms and old GA labels."""
    title = source_headline(article)
    insurer_subject = any(name in title for name in _INSURER_SUBJECTS) or bool(re.search(
        r"보험사|보험업계|보험주|생보사|손보사|(?:생보|손보)(?:협회|업계)|생명보험협회|손해보험협회|보험계약대출", title
    ))
    ga_subject = bool(_GA_SUBJECT.search(title)) or any(name in title for name in _AGENCY_SUBJECTS)
    insurance_subject = insurer_subject or ga_subject
    if not insurance_subject:
        return ""
    if (re.search(r"보험업법|시행령|법안|제재|과징금|과태료|불완전판매|부당승환|1200\s*%|노란봉투법|근로자추정제", title)
            or (re.search(r"금감원|금융감독원|금융위원회|금융위", title)
                and re.search(r"검사|점검|감독|제도|규정|지침|명령|가이드라인|실태평가|소비자\s*보호\s*평가|관리\s*강화|광고.{0,10}제동", title))
            or is_sales_conduct_context_text(title)):
        return "regulation"
    if ga_subject:
        return "competitor"
    if insurer_subject:
        return "industry"
    return ""


def normalize_keyword_category(value: object) -> str:
    category = str(value or "").strip()
    return category if category in KEYWORD_CATEGORIES else ""


def contains_own_name(text: object) -> bool:
    text = str(text or "")
    compact = re.sub(r"\s+", "", text)
    return any(name in text or name in compact for name in OWN_NAMES)


def has_own_name_in_title(article: dict) -> bool:
    raw = article.get("_raw") if isinstance(article.get("_raw"), dict) else {}
    title_text = " ".join(str(value or "") for value in (article.get("title"), raw.get("title")))
    return contains_own_name(title_text)


def is_own_brand_reputation_leader_article(article: dict) -> bool:
    """Own-company brand reputation #1 coverage is a positive own article.

    Competitor-led brand reputation articles often mention Incar as 2nd place
    or as a close follower. Those must stay as competitor/caution, while titles
    that put Incar before the leading-rank signal should be kept as own-positive.
    """
    title = str(article.get("title") or "")
    text = article_summary_text(article)
    if not contains_own_name(text):
        return False
    if not re.search(r"브랜드평판|평판\s*(?:랭킹|순위)", text, re.I):
        return False

    competitor_name_re = re.compile(
        r"한화생명금융서비스|에이플러스에셋|피플라이프|지에이코리아|글로벌금융판매|"
        r"메가금융서비스|리치앤코|한국보험금융|프라임에셋",
        re.I,
    )

    def segment_has_own_leader(segment: str) -> bool:
        compact = re.sub(r"\s+", "", str(segment or ""))
        if not compact or not re.search(r"브랜드평판|평판", compact, re.I):
            return False
        own_positions = [
            match.start()
            for match in re.finditer(
                r"인카금융서비스|인카금융",
                compact,
                re.I,
            )
        ]
        leader_positions = [
            match.start()
            for match in re.finditer(
                r"1위|선두|정상|최고|수성|탈환",
                compact,
                re.I,
            )
        ]
        follower_positions = [
            match.start()
            for match in re.finditer(
                r"2위|3위|뒤이어|초박빙|추격",
                compact,
                re.I,
            )
        ]
        for own_pos in own_positions:
            for leader_pos in leader_positions:
                own_before_leader = leader_pos >= own_pos and leader_pos - own_pos <= 90
                leader_before_own = own_pos > leader_pos and own_pos - leader_pos <= 60
                between = compact[min(own_pos, leader_pos):max(own_pos, leader_pos)]
                if (
                    own_before_leader
                    and not any(own_pos <= pos < leader_pos for pos in follower_positions)
                    and not competitor_name_re.search(between)
                ):
                    return True
                if (
                    leader_before_own
                    and not any(leader_pos <= pos < own_pos for pos in follower_positions)
                    and not competitor_name_re.search(compact[max(0, leader_pos - 70):leader_pos])
                    and not competitor_name_re.search(between)
                ):
                    return True
        return False

    if segment_has_own_leader(title):
        return True
    raw = article.get("raw") if isinstance(article.get("raw"), dict) else {}
    supporting_text = " ".join(
        str(value or "")
        for value in (
            article.get("description"),
            article.get("content"),
            article.get("body"),
            raw.get("description"),
            raw.get("content"),
            raw.get("body"),
        )
    )
    return any(
        segment_has_own_leader(segment)
        for segment in re.split(r"[.!?。！？\n]+", supporting_text)
    )


def contains_competitor_word(text: str) -> bool:
    for keyword in COMPETITOR_WORDS:
        if keyword in AMBIGUOUS_COMPETITOR_WORDS:
            if is_ambiguous_competitor_match(text, keyword):
                return True
            continue
        if keyword in text:
            return True
    return False


def contains_unambiguous_competitor_word(text: str) -> bool:
    return any(keyword in text for keyword in COMPETITOR_WORDS if keyword not in AMBIGUOUS_COMPETITOR_WORDS)


def is_ambiguous_competitor_match(text: str, keyword: str) -> bool:
    if re.search(rf"{re.escape(keyword)}(금융|보험|GA|에셋|대리점|서비스)", text):
        return True
    standalone = re.search(rf"(?<![0-9A-Za-z가-힣]){re.escape(keyword)}(?![0-9A-Za-z가-힣])", text)
    return bool(standalone and has_domain_context(text))


def is_sales_conduct_context_text(text: str) -> bool:
    """True when an ambiguous term such as 1200% is actually about insurance sales conduct."""
    text = str(text or "")
    if monitor_rule_matches(text, "ga_sales_commission_1200"):
        return True
    if not any(word in text for word in SALES_CONDUCT_TRIGGER_WORDS):
        return False
    return any(word in text for word in SALES_CONDUCT_REQUIRED_CONTEXT_WORDS)


def is_sales_conduct_noise_text(text: str) -> bool:
    """Suppress BigKinds-style 1200% noise such as stock return, retail, or semiconductor articles."""
    text = str(text or "")
    db_rule = monitor_rule_by_key("ga_sales_commission_1200")
    db_triggers = db_rule.get("trigger_terms", []) if db_rule else []
    has_db_trigger = bool(db_triggers) and any(term in text for term in db_triggers)
    if not has_db_trigger and not re.search(r"1200\s*[%％]|1200%룰|1200% 룰", text, re.I):
        return False
    if is_sales_conduct_context_text(text):
        return False
    exclude_terms = db_rule.get("exclude_terms", []) if db_rule else SALES_CONDUCT_NOISE_WORDS
    required_terms = db_rule.get("required_terms", []) if db_rule else SALES_CONDUCT_REQUIRED_CONTEXT_WORDS
    if any(word in text for word in exclude_terms):
        return True
    return not any(word in text for word in required_terms)


def is_external_insurance_noise_text(text: str) -> bool:
    text = str(text or "")
    if not any(word in text for word in EXTERNAL_INSURANCE_NOISE_TRIGGERS):
        return False
    if not any(word in text for word in EXTERNAL_INSURANCE_NOISE_TERMS):
        return False
    return not any(word in text for word in EXTERNAL_INSURANCE_KEEP_TERMS)


def source_intro_text(article: dict) -> str:
    """Source excerpts for noise checks. Do not use routing keys or generated summaries."""
    raw = article.get("raw") if isinstance(article.get("raw"), dict) else {}
    return " ".join(str(value) for value in (
        article.get("title"), article.get("description"), raw.get("title"), raw.get("description"),
    ) if value)


def is_external_insurance_noise_article(article: dict) -> bool:
    text = source_intro_text(article)
    if not is_external_insurance_noise_text(text):
        return False
    # A responder at a warehouse accident is not a story about shipping insurance.
    if ("물류" in text and not re.search(r"해운|선박|항로|통항|보험료|보험증권|보험\s*가입", text)
            and insurance_scope.secondary_reference(source_headline(article), original_article_lead(article),
                                                    str(article.get("pub_date") or ""))):
        return False
    return True


def is_general_finance_noise_text(text: str) -> bool:
    text = str(text or "")
    return bool(GENERAL_FINANCE_NOISE_RE.search(text)) and not bool(INSURANCE_GA_KEEP_RE.search(text))


def is_non_insurance_finance_disclosure_noise_text(text: str) -> bool:
    text = str(text or "")
    has_non_insurance_signal = bool(NON_INSURANCE_FINANCE_DISCLOSURE_NOISE_RE.search(text))
    has_disclosure_or_earnings_signal = bool(NON_INSURANCE_FINANCE_DISCLOSURE_CONTEXT_RE.search(text))
    if not (has_non_insurance_signal and has_disclosure_or_earnings_signal):
        return False
    return not bool(INSURANCE_GA_BUSINESS_KEEP_RE.search(text))


def is_non_insurance_finance_disclosure_noise_article(article: dict) -> bool:
    return is_non_insurance_finance_disclosure_noise_text(original_article_text(article))


def _insurer_lending_result(headline: str) -> bool:
    return bool(re.search(
        r"^(?:보험권|보험업계|보험사|생보사|손보사)[,\s]*(?:\d{1,2}월\s*)?"
        r"(?:가계대출|주택담보대출|주담대).{0,24}\d[\d,.]*\s*(?:조|억|%)", headline
    ))


def _insurance_is_headline_subject(article: dict) -> bool:
    headline = source_headline(article)
    if _insurer_lending_result(headline):
        return True
    if re.search(r"보험료|실손보험|보험금|보험약관|보험계약|보험상품", headline):
        return True
    if any(name in headline for name in _INSURER_SUBJECTS) or re.search(r"생보사|손보사", headline):
        return bool(re.search(r"인사|임원|프로필|선임|수상|선정|소비자보호|특약|진단비|급부|간병|채권|신상품", headline))
    return False


def is_general_finance_noise_article(article: dict) -> bool:
    return is_general_finance_noise_text(source_intro_text(article)) and not _insurance_is_headline_subject(article)


def is_non_insurance_financial_legal_noise_text(text: str) -> bool:
    text = str(text or "")
    if not NON_INSURANCE_FINANCIAL_LEGAL_NOISE_RE.search(text):
        return False
    if any(name in text for name in OWN_NAMES):
        return False
    return not bool(INSURANCE_GA_KEEP_RE.search(text))


def is_non_insurance_financial_legal_noise_article(article: dict) -> bool:
    return is_non_insurance_financial_legal_noise_text(original_article_text(article))


def _nonbusiness_format(headline: str, lead: str, text: str) -> str:
    """Recognize bulletins, fixtures and personal profiles before generic keyword matches."""
    if re.search(r"보험대리점|보험업법|보험상품|보험금|보험료|보험계약|실손|GA\b|방카슈랑스", headline, re.I):
        return ""
    if (re.search(r"(?:경제부처|금융당국|정부부처|금융위|금감원).{0,32}(?:주요\s*)?일정", headline)
            and (re.search(r"\d{1,2}:\d{2}|▲|※|조간|석간", lead)
                 or re.search(r"대출\s*중개(?:법인|업체)?.{0,15}(?:워크숍|간담회|연수)", text))
            and not re.search(r"제재|위반|과징금|보험사기|지급|손해율", headline)
            and not re.search(r"(?:보험|설계사|대리점|GA\b).{0,35}(?:제재|과징금|시정\s*명령|검사\s*착수|규제\s*강화)", text)):
        return "관계기관 일정표에서 단순 예고한 행사로, 별도 정책 발표가 아닙니다."
    if (re.search(r"대리점|불완전판매|부가\s*서비스|민원|분쟁|위약금", text)
            and re.search(r"유심|통신사|이동통신|\b통신\b|통신\s*(?:요금|서비스|대리점|분쟁|민원)|휴대폰|휴대전화|스마트폰", headline)
            and not re.search(r"보험|생보|손보|보상|배상|설계사|금융당국|금감원|금융위|방카슈랑스|GA\b", text, re.I)):
        return "통신 상품 판매점의 계약 관련 기사로 보험 모집과 구분했습니다."
    if re.search(r"보험료|보험금|보험사기|보험계약|보험모집|보험영업|방카슈랑스|손해율|퇴직연금|보험업법|"
                 r"법인보험대리점|실손|등록\s*취소|과징금|위반|정보\s*유출|기부(?!제)|후원|스폰서|협찬|보장|"
                 r"보험\s*판매|판매\s*(?:수수료|채널|위탁)|협약", text):
        return ""
    if (not re.search(r"보험|손보|생보|설계사", headline)
            and re.search(r"문장에서|기사에서", lead)
            and re.search(r"(?:보험사|생보사|손보사).{0,30}(?:표현|용어|표기)", lead)):
        return "보험사 명칭을 예로 든 기사 표현·용어에 관한 의견입니다."
    if (re.search(_VOLLEYBALL + r"|홈경기|경기에서|경기\s*후|풀세트|원정경기|셧아웃|아웃사이드\s*히터", text, re.I)
            and re.search(r"\d+\s*득점|공격\s*성공률|팀\s*승리|연승|풀세트\s*접전|블로킹|세트\s*스코어|"
                          r"복귀전|상대\s*경기|패배.{0,16}\d+점|(?:외국인|신인)\s*선수", text)
            and not re.search(r"보험사|손보사|생보사|경영|실적|매각", headline)):
        return "보험사명이 스포츠 구단 또는 상대 팀을 가리킵니다."
    if (re.search(r"공모전|시상식|기념식|개막식", headline)
            and not re.search(r"보험|손보|생보|보장|협약|대리점", headline)
            and len(re.findall(r"회장|사장|국장|전무|원장|이사장", lead)) >= 3
            and not re.search(r"보험상품|모집질서|보험산업|불완전판매|감독규정|보험업법", text)):
        return "여러 기관 관계자를 열거한 행사 소개로 보험업 자체가 주제는 아닙니다."
    if (re.search(r"(?:대체|외국인|신인)\s*선수", headline) and re.search(r"영입|반등|승리|출전|선발", headline)
            and not re.search(r"선수\s*보험|후원|계약금|보험\s*가입|보상", text)):
        return "보험사명이 스포츠 구단으로 언급된 선수 관련 기사입니다."
    if (re.search(r"(?:도|시|군|구|청|협회|농협)[·,，\s].{0,25}(?:생명보험|손해보험)에서", headline)
            and re.search(r"홍보\s*캠페인|유치\s*행사", headline)
            and not re.search(r"금융교육|금융사기|소비자|보험업|설계사|보험상품|주최|공동\s*주관|공동\s*개최|동참", text)):
        return "보험사가 다른 기관의 행사 장소로 등장합니다."
    if ("보험설계사" in text and not re.search(r"자격시험|모집|위촉|설계사|보험|영업|수수료", headline)
            and (re.search(r"자격증.{0,8}취득|사연자|소개팅|열애|출연자|예능|호감", text)
                 or re.search(r"보험설계사\s*사무실.{0,40}(?:입주|시설|업종)", lead))):
        return "보험설계사가 인물의 직업 또는 입주 업종의 예로만 등장합니다."
    if (re.search(r"리스트|상위\s*\d+선|종목\s*편입", headline)
            and re.search(r"편입된\s*종목|편입\s*종목|종목에\s*포함", lead)
            and lead.count(",") >= 3 and not re.search(r"보험|생보|손보", headline)):
        return "여러 종목을 나열한 투자 목록으로 보험사 개별 분석이 아닙니다."
    if (re.search(r"운전\s*경험률|음주운전\s*경험", headline)
            and re.search(r"응답|통계|조사", lead) and not re.search(r"특약|약관|자동차보험", text)):
        return "운전 습관 조사로 보험 계약이나 보상 사안이 아닙니다."
    if (re.search(r"전단채|상장폐지|저신용자|서민금융", headline)
            and re.search(r"상장규정|채권|투자자|자금\s*공급|가계부채", lead)
            and not re.search(r"보험|손보|생보|설계사|GA\b|전\s*금융권|전\s*업권", text, re.I)
            and not contains_competitor_word(text)):
        return "증권 상장·투자 또는 신용공급에 한정된 기사입니다."
    return ""


def _incidental_sector_role(headline: str, lead: str, text: str) -> str:
    """Only exclude a clearly unrelated subject when the insurer's role is incidental."""
    if (re.search(r"보험사\s*(?:CEO|대표|임원|직원).{0,8}(?:살해|살인)", headline)
            and re.search(r"피고인|탄원서|재판부|선고", lead)
            and not re.search(r"보험금|지급\s*거절|보상\s*분쟁|보험사기|보험계약|보장\s*거부", text)):
        return "개인 형사사건을 다루며 보험사는 사건 관계자의 직장으로만 등장합니다."
    if (_GA_SUBJECT.search(headline) or contains_competitor_word(headline)
            or re.search(r"보험|설계사|손보|생보|실손|퇴직연금|보상금|공제회|IRP", headline, re.I)
            or re.search(r"보험계약|보험금|보험료|실손|방카슈랑스|손해율|보험사기|보험모집|보험업법|"
                         r"불법\s*모집|등록\s*취소|과징금|정보\s*유출|보험사.{0,20}(?:손실|매각|제재|소송)", text)):
        return ""
    if not re.search(r"공동\s*사업|협약|업무\s*제휴|기부|기탁|후원|보험\s*(?:판매|가입|상품)|배상책임|위반|제재", text):
        if (re.search(r"기고|사설|칼럼|오피니언", headline)
                and re.search(r"(?:필자|글쓴이|저자)(?:는|가)\s*전직\s*보험\s*설계사", text)
                and not re.search(r"보험|설계사|수수료|금융|계약|영업|소비자|당국|연금|재무",
                                  re.sub(r"전직\s*보험\s*설계사", "", text))):
            return "필자의 과거 직업만 언급하며 보험 영업이나 상품에 관한 보도는 아닙니다."
        if (re.search(r"직장인|부업|자산가|재테크", headline) and re.search(r"투자|저축|재테크|월급", headline)
                and re.search(r"보험설계사.{0,14}(?:병행|부업|겸업)", lead)
                and not re.search(r"모집|수수료|위촉|영업|민원", lead)):
            return "개인 자산 형성 사례이며 설계사는 부업 또는 직업으로만 소개됩니다."
        if (re.search(r"은행장|은행\s*인사", headline) and re.search(r"인선|차기|후보|선임", headline)
                and re.search(r"생명보험|손해보험|생보사|손보사", lead)
                and re.search(r"전\s*행장|재임|역임|거쳐|지낸", lead)
                and not re.search(r"보험.{0,25}(?:취임|내정|겸직|신임)", lead)):
            return "은행 임원 인선에서 보험사 경력만 인용합니다."
        if (re.search(r"문학상|예술상|문화상|시상식|전시회", headline)
                and re.search(r"(?:생명|화재|손보|보험)의\s*(?:공익|문화|장학|복지)재단", lead)
                and re.search(r"재단.{0,60}(?:개최|주관|시상)", lead)):
            return "재단이 주관한 문화 행사로 보험사는 재단의 설립 배경입니다."
        if (re.search(r"해외\s*(?:진출|법인|점포)|국외\s*(?:점포|법인)", headline)
                and re.search(r"금융사|금융권|금융회사", headline)
                and re.search(r"보험|생보|손보", lead) and re.search(r"증권|카드|은행", lead)
                and len(re.findall(r"[,·]", lead)) >= 3 and re.search(r"등\s*\d+\s*(?:곳|개사|사)", lead)
                and not re.search(r"보험.{0,25}(?:실적|수익|투자|계약|매각|인수|규제)", lead)):
            return "전체 금융권의 해외 진출 기업 명단에만 보험사가 등장합니다."
    if (re.search(r"상조\s*서비스|장례용품|장례식장", headline) and re.search(r"장례|의전\s*인력", lead)
            and not re.search(r"보험|생보|손보|약관", text)):
        return "상조 서비스의 소비자 보호에 관한 보도이며 보험 계약을 다루지 않습니다."
    if (re.search(r"신분증|주민등록증|본인\s*인증|진위\s*확인", headline)
            and re.search(r"기존.{0,30}보험사.{0,20}(?:동일한|같은)\s*수준", lead)):
        return "보험사는 새 서비스의 비교 기준으로만 등장합니다."
    if (re.search(r"운전|면허|교통사고", headline) and re.search(r"손해보험.{0,35}(?:의식|설문|실태)\s*조사", lead)
            and not re.search(r"손해배상|보장|담보|특약|약관|자동차보험", text)):
        return "보험사는 교통 관련 설문조사의 출처입니다."
    if (re.search(r"매출|영업익|영업이익|분기\s*실적", headline)
            and re.search(r"보험사.{0,65}(?:포털|시스템|솔루션).{0,12}공급하고\s*있", lead)
            and not re.search(r"계약\s*체결|공동개발|업무협약|신규\s*도입|보험상품", text)):
        return "공급업체의 자체 실적 보도에서 보험사를 기존 고객으로 소개했습니다."
    return ""


def _digest_insurance_product(title: str, lead: str) -> bool:
    # In roundups a portal excerpt may describe a different item from the headline.
    if re.search(r"캐피탈|증권사|카드사|(?:^|\s)[□■◆▶]\s*\S+은행", lead):
        return False
    return bool(re.search(r"브리핑|단신|오늘의\s*은행|금융권\s*소식", title)
                and re.search(r"(?:손해보험|손보|생명|화재)(?:은|는|이|가)\s+[^.!?]{0,45}보험(?:을|상품을)\s*"
                              r"(?:마련|출시|선보|판매|제공)", lead)
                and not re.search(r"논란|사고|피해|부당|제재|철회|취소|위반", title + " " + lead))


def source_role_noise_reason(article: dict) -> str:
    """Require a non-insurance subject and role evidence, never query metadata."""
    text = original_article_text(article)
    title = original_article_title(article)
    if contains_own_name(text):
        if _player_record_only(source_headline(article), text):
            return "선수의 과거 성적에 대회명이 등장할 뿐 회사의 주최·후원 소식은 아닙니다."
        return ""
    headline = source_headline(article) or title
    lead = original_article_lead(article)
    if _digest_insurance_product(headline, lead):
        return ""
    incidental = _nonbusiness_format(headline, lead, text) or _incidental_sector_role(headline, lead, text)
    if incidental:
        return incidental
    if (not _GA_SUBJECT.search(headline) and not contains_competitor_word(headline)
            and not re.search(r"보험|실손|손보|생보|연금|설계사", headline)
            and not re.search(r"보험(?:계약|금|사기|모집|영업|판매|대리점|료|업법)|방카슈랑스|손해율|"
                              r"실손|부당승환|정보\s*유출|보험사.{0,20}(?:제재|위반|보상|매각|피해)", text)):
        reason = insurance_scope.incidental_role(headline, lead)
        if reason:
            return reason
    if (re.search(r"저축은행|카드사|증권사", headline) and re.search(r"조달비용|순익|이자마진", headline)
            and not re.search(r"보험|방카|설계사|GA\b", headline, re.I)
            and re.search(r"보험대리점.{0,14}중심.{0,35}(?:영업\s*시장|경쟁력|경쟁\s*환경)", lead)
            and not re.search(r"제휴|판매\s*계약|영업\s*개시|등록|인수|피해|제재|위반|보험료|방카슈랑스", text)):
        return "다른 금융사의 수익성 기사에서 보험대리점을 경쟁 환경으로만 언급했습니다."
    if not re.search(r"보험금|보험계약|보험상품|보험사기|보험모집|보험판매|보험대리점|방카슈랑스|약관|특약|보험업법|손해율", text):
        if (re.search(r"국민연금", headline) and re.search(r"가입기간|보험료\s*납부|가입\s*기간|추납", headline)
                and not re.search(r"개인연금|퇴직연금|연금보험|보험사|실손|변액보험", text)):
            return "국민연금의 납부와 가입기간을 설명하며 민영보험 사안은 없습니다."
        if (re.search(r"보험설계사\s*자격증", text)
                and re.search(r"취미|일상|연예|바리스타|미용사", text)
                and not re.search(r"영업|등록|자격\s*요건|시험|모집|전속|위촉", headline)):
            return "보험설계사 자격증은 인물의 취미와 자격 소개에 불과합니다."
        if ("보험설계사" in lead and not re.search(r"설계사|보험|수수료|영업|GA\b", headline, re.I)
                and not re.search(r"알선|모집책|브로커|범죄|일당|공모|검거|가담|연루|송치", headline + " " + lead)
                and ((lead.count("·") + lead.count(",") >= 4
                      and re.search(r"직종|직업군|종사자|특수고용|특고|프리랜서", headline + " " + lead)
                      and re.search(r"조사|설문|응답|직업군|노동자", headline + " " + lead))
                     or (re.search(r"불법사금융|고금리\s*대출", headline)
                         and re.search(r"보험설계사(?:가|로\s*일하[던는]).{0,40}(?:빌렸|대출을\s*받)", lead)))):
            return "설계사는 직업군 열거 또는 대출 피해자의 직업으로 등장합니다."
        if (re.search(r"시상식|기념\s*사진|단체\s*사진", headline)
                and re.search(r"왼쪽부터|오른쪽부터|앞줄|뒷줄", lead)
                and not re.search(r"보험|설계사|손보|생보|GA\b", headline, re.I)):
            return "보험 관계자가 기념사진의 참석자로만 등장합니다."
        if (re.search(r"온도탑|지역\s*모금|이웃돕기|나눔\s*열기|사랑의\s*열차", headline) and re.search(r"성금|기탁", lead)
                and len(re.findall(r"\d[\d,]*\s*만\s*원", lead)) >= 2
                and not re.search(r"보험|설계사|손보|생보|GA\b", headline, re.I) and not contains_competitor_word(headline)):
            return "지역 모금 행사에서 다른 기부자들과 함께 열거됐습니다."
    if (re.search(r"국민연금|고용보험|산재보험", headline)
            and re.search(r"보험설계사.{0,32}(?:프리랜서|특수고용|라이더)", text)
            and ("보험설계사" not in headline or re.search(r"납부예외|납부\s*서류|수급\s*자격", headline))
            and not re.search(r"보험계약|보험대리점|보험모집|설계사.{0,10}(?:민원|수수료)", text)):
        return "공적 사회보험 대상 직업군의 예시로 보험설계사를 열거했습니다."
    if not re.search(r"보험사기|보험금|계약자|보험계약|보험대리점|방카슈랑스|보험업법|보험상품", text):
        if ((re.search(r"드라마|예능", headline) and re.search(r"시청률|자체\s*최고|최종회|첫\s*방송", headline))
                or (re.search(r"형사들|방송|예능", headline)
                    and re.search(r"보험설계사.{0,12}(?:살인|살해|실종)", headline))):
            return "방송 줄거리나 출연 인물의 직업에 관한 보도입니다."
        if (re.search(r"은행", headline) and re.search(r"학회|연구\s*논문|논문.{0,10}발표", headline)
                and not re.search(r"보험|생보|손보|설계사|전\s*금융권|전\s*업권", text)
                and not _GA_SUBJECT.search(text) and not contains_competitor_word(text)):
            return "은행의 연구 발표에서 금융소비자보호 의무가 예시로 등장합니다."
    # The shareholder action must be about the named firm in the same sentence.
    if re.search(r"지분|감사위원|주주환원", text):
        for sentence in re.split(r"(?<=[.!?。])\s+|\.\.\.|…", text):
            if (contains_unambiguous_competitor_word(sentence)
                    and re.search(r"지분.{0,20}(?:매입|담고|인수|보유)|감사위원.{0,10}선임|주주환원.{0,8}요구", sentence)):
                return ""
    # An occupation, a previous employer or a sponsor in a guest list is not
    # a business subject. Require two contextual clues, not a blacklist of names.
    if not re.search(r"보험(?:상품|계약|금|사기|모집|영업|판매|대리점|료)|소비자\s*피해|설계사.{0,8}수수료|방카슈랑스", text):
        if (re.search(r"보험설계사(?:로\s*일했|\s*일을\s*병행|\s*자격증을?\s*땄|의\s*(?:죽음|참혹한))", text)
                and re.search(r"택시\s*기사|헌혈|사연자|방송|예능|형사들|생계를\s*이어", text)
                and not re.search(r"겸업|겸직|모집\s*자격|설계사\s*(?:수입|소득)", headline)):
            return "보험설계사라는 직업이 인물 소개나 방송 사연에만 등장합니다."
        if (re.search(r"손해보험|생명보험|보험협회", text)
                and re.search(r"연구소.{0,70}참여|전\s*.{0,10}보험협회.{0,55}출연|초청.{0,10}공연", text)
                and not re.search(r"보험|설계사|후원|협약", headline)):
            return "보험 업계 인사가 행사 참여자나 출연자로만 소개됐습니다."
    # A named insurer alone is not product, distribution, or regulatory evidence.
    if (re.search(r"은행.{0,20}(?:인사|임원|승진)", headline) and text.count("▲") >= 2
            and not re.search(r"보험|손보|생명|설계사|GA", headline, re.I)):
        # An agency channel in a department name is not the subject of a bank reshuffle.
        text = re.sub(r"(?:법인)?보험대리점\s*(?:\(GA\))?\s*사업부장|GA사업부장", "", text, flags=re.I)
    material = re.search(
        r"보험(?:상품|계약|료|금|사기|업법|대리점|설계사|소비자)|"
        r"(?:사이버|실손|펫|연금|자동차|배상책임|안심)보험|"
        r"방카슈랑스|금융소비자보호법|금소법|보험\s*(?:판매|모집|보장)|"
        r"손해배상책임공제|손해율|지급여력|K-ICS|CSM|IFRS\s*17|"
        r"1200\s*%|정착지원금|모집질서|부당승환|법인보험대리점|\bGA\b|"
        r"(?:보험사|보험업계|보험회사)[^.!?。…]{0,35}(?:제재|민원|인수|매각|실적|자본|내부통제)",
        text, re.I,
    )
    if material:
        return ""
    if (re.search(r"KPGA|KLPGA|프로골프|골프\s*시상식", headline, re.I)
            and re.search(r"신인상|상금왕|적중률|선수|수상자|트로피", text)
            and not re.search(r"스폰서|후원|주최|기부|보험\s*보장", text)):
        return "골프 기사에서 보험사명이 선수의 소속으로만 나옵니다."
    if (re.search(_VOLLEYBALL + r"|외국인\s*선수|\d+연승|\d+점\s*합작|\d+\s*[-:]\s*\d+\s*완파", headline, re.I)
            and re.search(r"선수\s*교체|외국인\s*선수|선수단|아시아쿼터|자유계약|세트|블로킹|"
                          r"\d+승\s*\d+패|\d+점\s*합작|완승|역전승|연승\s*행진|"
                          r"\d+\s*[-:]\s*\d+\s*완파|대표팀.{0,10}(?:감독|코치)|감독.{0,8}부임", text)
            and not re.search(r"협찬|후원|스폰서|기부|보험\s*보장|과징금|불완전판매|위반", text)):
        return "보험사가 참여하는 종목의 경기·선수 소식입니다."
    if (re.search(r"투표|선거|결선", headline)
            and re.search(r"노총|금융\s*노조|노조\s*위원장|상급\s*단체", text)
            and re.search(r"(?:보험(?:사|회사)?|생명|손보)\s*(?:노조|노동조합)?\s*지부", text)
            and not re.search(r"보험(?:사|회사).{0,16}(?:선거\s*개입|부당노동행위|투표\s*강요)|"
                              r"(?:영업|모집|계약|보험금\s*지급)(?:\s*업무)?(?:에|이|가|을|도)?\s*"
                              r"(?:차질|중단|지연|마비)|보험사기|불완전판매|고객정보\s*유출", text)):
        return "보험사 노조 지부가 상급 단체의 선거 참여자로 등장합니다."
    if (not _GA_SUBJECT.search(headline) and not contains_competitor_word(headline)
            and not re.search(r"보험|실손|보험료|생보|손보|설계사|퇴직연금|공제회", headline)):
        if (insurance_scope.cross_sector_policy(headline, lead)
                or insurance_scope.insurer_funding_commitment(headline, lead)):
            return ""
        if ("대출중개" in headline and not re.search(r"보험|방카슈랑스|전\s*업권|금융권\s*전반", text)
                and not _GA_SUBJECT.search(text)):
            return "대출 중개업체 대상의 조치이며 보험모집과 관련된 근거가 확인되지 않습니다."
        if (re.search(r"금융.{0,6}\d+\s*(?:개)?사|금융\s*계열", headline)
                and re.search(r"참가|출전|공동\s*진출|공동\s*개최", headline)
                and re.search(r"손해보험|생명보험|손보사|생보사", lead)
                and re.search(r"(?:계열|그룹).{0,12}(?:개사|회사).{0,80}(?:참가|공동\s*진출|공동\s*개최)", lead)
                and not insurance_scope.insurer_not_participating(lead)):
            return ""
        if (re.search(r"금융|은행|회장|지주", headline)
                and re.search(r"(?:손해보험|손보|생명보험|생명)\s*(?:대표|사장).{0,40}(?:지주|은행|금융그룹).{0,20}역임", lead)
                and re.search(r"이임|퇴임|취임|역임", headline + " " + lead)
                and not re.search(r"보험.{0,20}(?:실적|보장|판매|인수|매각|제재|사고|손실)", text)):
            return "보험사 직함이 금융지주 임원의 과거 이력에만 등장합니다."
        if (re.search(r"지주사|계열사|자회사", lead) and len(re.findall(r"\(\d+(?:\.\d+)?%\)", lead)) >= 3
                and re.search(r"증권|뱅크|은행", lead) and not re.search(r"지분|인수|투자|매각|증자", headline)):
            return "금융지주 산하 여러 계열사의 보유 비율만 열거했습니다."
        if (re.search(r"(?:보험|생명|손보).{0,6}(?:대표|사장|,)", lead)
                and (lead.count("대표") >= 3 or (lead.count("사장") >= 3 and re.search(r"승계|인사|인선", headline))
                     or ("계열사" in lead and re.search(r"포럼|행사|참여", lead)))
                and re.search(r"카드|증권|은행|자산운용", lead)
                and not re.search(r"보험.{0,28}(?:인수|매각|제재|손실|실적|판매|보장|합병)", text)):
            return "금융 계열사 대표 또는 행사 참가사 명단에서 보험사를 열거했습니다."
        if (re.search(r"(?:은행장|금융지주|[가-힣A-Z]{2,6}금융)", headline)
                and not insurance_scope.customer_rollout(headline, lead)
                and not re.search(r"보험.{0,20}(?:보장|판매|인수|매각|제재|사고|실적|손실)", text)
                and ((lead.count("·") >= 2 and re.search(r"(?:\d+개사|자회사|공동브랜드)", lead))
                     or ("은행장" in headline and re.search(r"한편|이외|이밖", lead)
                         and re.search(r"(?:보험|생명).{0,30}연임", lead)))):
            return "보험사는 금융그룹의 계열사·인사 명단에만 등장합니다."
        if (re.search(r"은행|금융|지주", headline)
                and re.search(r"보험사|생보사|손보사|손해보험|생명보험", lead)
                and insurance_scope.insurer_not_participating(lead)
                and not re.search(r"보험금|보험료|보험상품|보험사기|약관|계약|거절|제재|피해|논란|분쟁", text)):
            return "보험 계열사는 명단과 달리 실제 서비스 참여 대상이 아닙니다."
        if (re.search(r"모금|이웃돕기|온도탑|나눔\s*캠페인", headline)
                and len(re.findall(r"[△▲][^△▲]{1,45}(?:만\s*원|억\s*원)", lead)) >= 2):
            return "지역 모금 기사의 기부자 명단에만 나옵니다."
        retail_finance = re.search(
            r"증권|투자\s*성?\s*상품|은행|銀|금융\s*회장|증시|개인\s*(?:회생|파산)|채무\s*조정", headline
        )
        group_incident = ("금융" in headline and re.search(r"횡령|배임|부정\s*결제", headline)
                          and re.search(r"본사|직속|지주사|은행|카드사", headline + " " + lead))
        if ((retail_finance or group_incident)
                and not re.search(r"보험|생보|손보|설계사|약관|방카|모집인|전\s*금융권|전\s*업권|금융권\s*전반", text)
                and not _GA_SUBJECT.search(text) and not contains_competitor_word(text)
                and not any(name in text for name in _INSURER_SUBJECTS)):
            if retail_finance:
                return "은행·증권·개인 채무에 한정된 보도로 보험업에 대한 원문 근거가 없습니다."
            return "금융그룹 내부 사고이며 보험 계열사의 관여나 업권 공통 조치가 없습니다."
        if (re.search(r"(?:금융감독원|금감원)(?:\s*(?:직원|관계자|검사역|기관))?(?:을|를)?\s*(?:막연히\s*)?사칭", text)
                and "피싱" in text
                and not re.search(r"보험|생보|손보|설계사|금융회사", text)
                and not _GA_SUBJECT.search(text) and not contains_competitor_word(text)):
            return "금융감독원이 감독 주체가 아닌 사칭 대상으로만 등장합니다."
        if (re.search(r"운전면허|면허.{0,8}(?:반납|갱신)", headline)
                and re.search(r"고령\s*운전|고령자|운전자", text)
                and not re.search(r"보험사|특약|보험금|보상|보장|교통사고\s*처리|보험업계.{0,45}(?:지원|보급|대책)", text)):
            return "운전면허 제도에 관한 기사로 보험 보장이나 계약 사안은 없습니다."
        if (re.search(r"(?:어머니|아버지|가족|부모).{0,65}(?:생명보험|들었던\s*보험).{0,30}(?:깼다|깼어|해약했다)", text)
                and not re.search(r"해지환급|가입자|계약자|보험사|민원|분쟁", text)):
            return "가족 생계 사연에서 개인 보험을 언급했을 뿐 보험업을 다루지 않습니다."
        if (re.search(r"유언장|유서", text) and re.search(r"(?:가족|아이들|자녀).{0,20}생명보험", text)
                and not re.search(r"증여|상속|수익자|재무설계|가입|지급", text)):
            return "개인 가족사에서 보험을 언급한 것으로 계약·보험업 사안이 아닙니다."
        if (re.search(r"(?:입행|주요\s*보직|거쳐|이후).{0,65}(?:손해보험|손보|생명보험|생명)\s*(?:대표|사장)", text)
                and re.search(r"이후.{0,35}(?:지주|은행|그룹).{0,20}(?:역임|취임|지냈)", text)
                and not re.search(r"매각|인수|실적|감독|제재|검사", headline)):
            return "보험사 경력은 은행·금융지주 임원의 이전 보직입니다."
        if (re.search(r"금감원|금융감독원", headline) and "금융위" in headline
                and re.search(r"노조|노동조합", text) and re.search(r"기관\s*구성|민주적\s*통제|조직\s*개편", text)
                and not re.search(r"보험|설계사|생보|손보", text)):
            return "감독기관 내부의 조직·권한에 관한 기사입니다."
        if (re.search(r"주식\s*거래|증권.{0,22}(?:NCR|매각|인수)|디지털\s*자산\s*(?:기본법|법|발행)|"
                      r"오늘의\s*은행|투자증권.{0,15}증자", headline, re.I)
                and not re.search(r"보험업계|지급여력|보험사.{0,25}(?:투자손실|매각|경영권)|금융복합기업집단", text)):
            return "주식·증권·가상자산 또는 은행이 주제이며 보험 영업이나 계약과 연결되지 않습니다."
        if (re.search(r"지분\s*제한|지배구조|자회사|임원\s*책무", headline)
                and re.search(r"지배구조법|초과\s*지분", text)
                and not re.search(r"보험|손보|생보|설계사|GA\b", text, re.I) and not contains_competitor_word(text)):
            return "보험업 적용 근거가 없는 지분 보유·지배구조 관련 보도입니다."
        if (re.search(r"\bIR\b|기업설명회", headline, re.I)
                and re.search(r"증권이\s*(?:중심|주력)|증권사를\s*주력", text)):
            return "보험사는 증권사 실적 설명을 위한 비교 대상으로만 등장합니다."
        if re.search(r"은행연합회장|은행\s*(?:고위험|영업점|인사|여성\s*임원)|은행\s*뉴스브리핑|"
                     r"계좌\s*이체|카드사|체크카드|회계사\s*시험|내부회계|회계감리|"
                     r"랩어카운트|헤지펀드|(?:해외|부동산)\s*펀드|증안펀드|금융투자업|"
                     r"(?<![A-Za-z])(?:ELS|DLS|ETF|IB)(?![A-Za-z])|증권.{0,14}(?:지배력|지주)", headline, re.I):
            return "은행·증권·회계가 주제이며 보험 영업이나 보험계약에 대한 구체적 근거가 없습니다."
        if (re.search(r"금융지주|[가-힣A-Z]{2,6}금융|은행장", headline)
                and re.search(r"콘서트|세대교체|인적\s*쇄신|신임\s*회장|보고서.{0,8}발간", headline)):
            return "금융그룹 소식에서 계열 보험사는 배경으로만 언급됐습니다."
        if (re.search(r"건보공단|국민건강보험|의료기기|인슐린\s*펌프", headline)
                and re.search(r"법정\s*건강보험|의료계|건보공단|국민건강보험", text)):
            return "건강보험 행정·의료기기 관련 기사로 민영보험과의 관계가 확인되지 않습니다."
        if re.search(r"주요\s*일정", headline) and re.search(r"한은|장관|차관", headline):
            return "기관 일정표에만 보험 관련 기관이 나옵니다."
    if (re.search(r"은행|증권|\bA?IBK\b", title, re.I)
            and re.search(r"펀드|투자자|여신|대출|금융사고|불완전판매", text)
            and not _insurer_lending_result(headline)
            and not contains_competitor_word(text)):
        return "은행 여신·증권 투자상품 관련 기사이며 보험업 관련 원문 근거가 없음"
    if (re.search(r"연애|데이트|미혼|결혼정보|결혼\s*의향", title)
            and re.search(r"설문|조사|응답", text)
            and re.search(r"연구소|연구원|의뢰|인용", text)
            and re.search(r"손해보험|생명보험|보험사", text)):
        return "보험사 연구·설문을 출처로 인용한 연애·결혼 기사로 보험업 주제가 아님"
    if (re.search(_VOLLEYBALL + r"|아시아선수권", title, re.I)
            and re.search(r"세터|미들블로커|블로킹|서브\s*에이스|아포짓|세트|홈경기장", text)
            and re.search(r"KB손해보험|삼성화재|흥국생명", text)
            and not re.search(r"스폰서|후원|협찬|사회공헌|기부", text)):
        return "보험사명이 선수 소속팀으로 등장하는 배구 경기·구단 운영 기사"
    return ""


def is_incidental_insurance_mention_noise_text(text: str) -> bool:
    text = str(text or "")
    if not INCIDENTAL_INSURANCE_MENTION_RE.search(text):
        return False
    if any(name in text for name in OWN_NAMES):
        return False
    if INCIDENTAL_INSURANCE_OVERRIDE_RE.search(text):
        return True
    if INCIDENTAL_INSURANCE_KEEP_RE.search(text):
        return False
    return bool(INCIDENTAL_INSURANCE_NOISE_RE.search(text))


def is_incidental_insurance_mention_noise_article(article: dict) -> bool:
    text = original_article_text(article)
    return is_incidental_insurance_mention_noise_text(text) and (
        bool(INCIDENTAL_INSURANCE_OVERRIDE_RE.search(text)) or not _insurance_is_headline_subject(article)
    )


def is_admin_agency_noise_text(text: str) -> bool:
    text = str(text or "")
    agency = ADMIN_AGENCY_NOISE_RE.search(text) or ("신보" in text and _CREDIT_GUARANTEE_ABBR.search(text))
    return bool(agency and not INSURANCE_GA_MATERIAL_KEEP_RE.search(text))


def is_admin_agency_noise_article(article: dict) -> bool:
    return is_admin_agency_noise_text(source_intro_text(article))


def is_public_health_insurance_noise_text(text: str) -> bool:
    text = str(text or "")
    return bool(PUBLIC_HEALTH_INSURANCE_NOISE_RE.search(text)) and not bool(PRIVATE_INSURANCE_KEEP_RE.search(text))


def is_public_health_insurance_noise_article(article: dict) -> bool:
    return is_public_health_insurance_noise_text(source_intro_text(article))


def is_non_insurance_investment_misconduct_noise_text(text: str) -> bool:
    text = str(text or "")
    if PRIVATE_INSURANCE_KEEP_RE.search(text):
        return False
    if not NON_INSURANCE_INVESTMENT_MISCONDUCT_NOISE_RE.search(text):
        return False
    return bool(re.search(r"불완전판매|내부통제|고객보호|투자자\s*보호|전문투자자|회사채|사채관리회사|미배정|제재", text, re.I))


def is_non_insurance_investment_misconduct_noise_article(article: dict) -> bool:
    return is_non_insurance_investment_misconduct_noise_text(source_intro_text(article))


def is_ambiguous_competitor_homonym_noise_text(text: str) -> bool:
    text = str(text or "")
    return bool(AMBIGUOUS_COMPETITOR_HOMONYM_NOISE_RE.search(text)) and not bool(
        re.search(r"메가금융서비스|보험대리점|법인보험대리점|보험설계사|보험GA|GA|손해보험|생명보험", text, re.I)
    )


def is_ambiguous_competitor_homonym_noise_article(article: dict) -> bool:
    return is_ambiguous_competitor_homonym_noise_text(source_intro_text(article))


def is_sports_occupation_insurance_agent_noise_text(text: str) -> bool:
    text = str(text or "")
    if not SPORTS_OCCUPATION_INSURANCE_AGENT_NOISE_RE.search(text):
        return False
    if not re.search(r"보험설계사(?:로\s*알려진|인|로서|라는)\s*(?:테헤라\s*)?(?:주심|심판)|(?:주심|심판)[^.。!?]{0,30}보험설계사", text, re.I):
        return False
    return not bool(
        re.search(r"보험대리점|법인보험대리점|보험GA|GA|생명보험|손해보험|보험회사|보험업계|보험상품|보험계약|불완전판매|보험사기", text, re.I)
    )


def is_sports_occupation_insurance_agent_noise_article(article: dict) -> bool:
    return is_sports_occupation_insurance_agent_noise_text(source_intro_text(article))


def is_stock_market_sector_noise_text(text: str) -> bool:
    text = str(text or "")
    if not STOCK_MARKET_SECTOR_NOISE_RE.search(text):
        return False
    if INSURANCE_STOCK_MARKET_KEEP_RE.search(text):
        return False
    return bool(re.search(r"생명보험|손해보험|보험사|보험업종|보험지수", text, re.I))


def is_stock_market_sector_noise_article(article: dict) -> bool:
    return is_stock_market_sector_noise_text(source_intro_text(article))


def is_entertainment_marketing_noise_text(text: str) -> bool:
    text = str(text or "")
    if not ENTERTAINMENT_MARKETING_NOISE_RE.search(text):
        return False
    return not bool(re.search(r"인카금융|보험|GA|법인보험대리점|보험대리점|설계사", text, re.I))


def is_entertainment_marketing_noise_article(article: dict) -> bool:
    return is_entertainment_marketing_noise_text(source_intro_text(article))


def is_celeb_insurance_agent_noise_text(text: str) -> bool:
    text = str(text or "")
    if not CELEBRITY_INSURANCE_AGENT_NOISE_RE.search(text):
        return False
    if not re.search(r"보험\s*설계사|보험왕|MVP|QUEEN|수상|근황", text, re.I):
        return False
    return not bool(re.search(r"보험대리점|법인보험대리점|GA|보험GA|영업조직|불완전판매|소비자보호|보험업계", text, re.I))


def is_celeb_insurance_agent_noise_article(article: dict) -> bool:
    return is_celeb_insurance_agent_noise_text(source_intro_text(article))


def is_political_media_digest_noise_text(text: str) -> bool:
    text = str(text or "")
    if not POLITICAL_MEDIA_DIGEST_NOISE_RE.search(text):
        return False
    return not bool(re.search(r"인카금융|보험대리점|법인보험대리점|GA|보험GA|생명보험|손해보험|보험사기|보험금|실손|1200%|정착지원금", text, re.I))


def is_political_media_digest_noise_article(article: dict) -> bool:
    return is_political_media_digest_noise_text(source_intro_text(article))


def is_community_event_attendee_noise_text(text: str) -> bool:
    text = str(text or "")
    if not COMMUNITY_EVENT_ATTENDEE_NOISE_RE.search(text):
        return False
    return not bool(re.search(r"보험상품|보험계약|보험금|보험료|손해율|실손|보험사기|업무협약|캠페인|출시|판매|소비자보호|인카금융", text, re.I))


def is_community_event_attendee_noise_article(article: dict) -> bool:
    return is_community_event_attendee_noise_text(source_intro_text(article))


def is_sports_sponsorship_incidental_noise_text(text: str) -> bool:
    text = str(text or "")
    if not SPORTS_SPONSORSHIP_INCIDENTAL_NOISE_RE.search(text):
        return False
    if re.search(r"인카금융|보험대리점|법인보험대리점|보험GA|GA|보험설계사|설계사|1200%|정착지원금|불완전판매|보험사기", text, re.I):
        return False
    return bool(re.search(r"교보생명|KB금융|DB손해보험|손해보험|생명보험|보험업계|보험사", text, re.I)) and bool(
        re.search(r"공식\s*파트너|파트너|캠페인|후원|협찬|이모저모|거리응원|팬심|팬덤|티샷|공동\s*선두|라운드", text, re.I)
    )


def is_sports_sponsorship_incidental_noise_article(article: dict) -> bool:
    return is_sports_sponsorship_incidental_noise_text(source_intro_text(article))


def is_overseas_local_insurance_noise_text(text: str) -> bool:
    text = str(text or "")
    if not OVERSEAS_LOCAL_INSURANCE_NOISE_RE.search(text):
        return False
    return not bool(re.search(r"인카금융|국내\s*보험|금융감독원|금감원|금융위원회|금융위|GA|보험대리점|법인보험대리점|실손|1200%|정착지원금", text, re.I))


def is_overseas_local_insurance_noise_article(article: dict) -> bool:
    return is_overseas_local_insurance_noise_text(source_intro_text(article))


def is_foreign_macro_insurance_incidental_noise_text(text: str) -> bool:
    text = str(text or "")
    if not FOREIGN_MACRO_INSURANCE_INCIDENTAL_NOISE_RE.search(text):
        return False
    return not bool(re.search(r"인카금융|국내\s*보험|보험대리점|법인보험대리점|GA|보험설계사|실손|1200%|정착지원금|불완전판매|보험사기", text, re.I))


def is_foreign_macro_insurance_incidental_noise_article(article: dict) -> bool:
    return is_foreign_macro_insurance_incidental_noise_text(source_intro_text(article))


def is_external_geopolitical_shipping_noise_text(text: str) -> bool:
    text = str(text or "")
    if not EXTERNAL_GEOPOLITICAL_SHIPPING_NOISE_RE.search(text):
        return False
    if not EXTERNAL_GEOPOLITICAL_SHIPPING_CONTEXT_RE.search(text):
        return False
    return not bool(EXTERNAL_GEOPOLITICAL_SHIPPING_KEEP_RE.search(text))


def is_external_geopolitical_shipping_noise_article(article: dict) -> bool:
    return is_external_geopolitical_shipping_noise_text(source_intro_text(article))


def is_general_sports_noise_article(article: dict) -> bool:
    text = source_intro_text(article)
    return bool(GENERAL_SPORTS_NOISE_RE.search(text)) and not bool(GENERAL_SPORTS_KEEP_RE.search(text))


def own_sponsored_sports_text(article: dict) -> str:
    # Own sponsorship is an entity claim, so retrieval keywords and generated
    # summaries must never be allowed to create it.
    return original_article_text(article)


def _player_record_only(title: str, text: str) -> bool:
    """An athlete's past results do not make an interview a new sponsor event."""
    if not re.search(r"내년|다음\s*시즌|전관왕|다승왕|은퇴|인터뷰", title):
        return False
    if (re.search(r"인카|더\s*헤븐|마스터[즈스]|주최|후원|협찬|개막|개최|기부", title)
            or re.search(r"제재|위반|피해|논란|사기|의혹|주최|후원|협찬|기부|스폰서|업무협약", text)):
        return False
    event = r"인카금융(?:서비스)?\s*더\s*헤븐\s*마스터[즈스]"
    return bool(re.search(event + r".{0,24}(?:\d+승|우승|정상에|제패|다승)", text)
                and not contains_own_name(re.sub(event, "", text)))


def is_own_sponsored_sports_article(article: dict) -> bool:
    text = own_sponsored_sports_text(article)
    if not text.strip():
        return False
    has_own_tournament = bool(
        re.search(r"인카금융(?:서비스)?\s*더\s*헤븐|인카금융(?:서비스)?\s*더헤븐|인카금융(?:서비스)?[^.。!?]{0,35}마스터즈|더헤븐CC|인카금융(?:서비스)?[^.。!?]{0,35}슈퍼볼링|슈퍼볼링[^.。!?]{0,35}인카금융", text, re.I)
    )
    has_hosted_context = contains_own_name(text) and bool(
        re.search(r"KLPGA|골프|마스터즈|더헤븐|더\s*헤븐|슈퍼볼링|볼링|대회|라운드|티샷|버디|이글|스윙|언더파|타수|선수|프로암|갤러리|관람|협찬사", text, re.I)
    ) and bool(
        re.search(r"후원|주최|스폰서|협찬|개최|스포츠\s*마케팅|공동\s*주관", text, re.I)
    )
    if not (has_own_tournament or has_hosted_context):
        return False
    if _player_record_only(source_headline(article), text):
        return False
    # A past tournament expense in the body does not turn an earnings release into sports coverage.
    if (deterministic_risk.financial_performance_tone(article)
            and not re.search(r"대회|마스터즈|골프|볼링|KLPGA|후원|스폰서|스포츠|협찬", original_article_title(article), re.I)):
        return False
    return (not deterministic_risk.own_financial_context(article, preview_only=True)
            and not deterministic_risk.classify(article).get("alert_eligible"))


def is_own_sponsored_sports_brand_article(article: dict) -> bool:
    text = own_sponsored_sports_text(article)
    title = " ".join(
        str(value or "")
        for value in (
            article.get("title"),
            (article.get("raw") if isinstance(article.get("raw"), dict) else {}).get("title"),
        )
    )
    return bool(
        re.search(r"기부|확정형\s*기부|사회공헌|브랜드|협약|후원|스폰서|주최|홍보|마케팅|ESG|파트너십", title, re.I)
        or re.search(r"기부|확정형\s*기부|사회공헌|ESG|브랜드\s*홍보|스포츠마케팅|파트너십", text, re.I)
    )


def is_own_sponsored_sports_noise_text(text: str) -> bool:
    text = str(text or "")
    if not contains_own_name(text) and "인카금융 더헤븐 마스터즈" not in text and "인카금융 더 헤븐 마스터즈" not in text:
        return False
    if not any(term in text for term in OWN_SPONSORED_SPORTS_TRIGGERS):
        return False
    if any(term in text for term in OWN_SPONSORED_SPORTS_KEEP_TERMS):
        return False
    return True


def is_own_sponsored_sports_noise_article(article: dict) -> bool:
    return False


def monitor_rule_by_key(rule_key: str) -> dict:
    return next((rule for rule in CONTEXT_RULES if rule.get("rule_key") == rule_key), {})


def matched_context_rule(text: str, categories: set[str] | None = None) -> dict:
    text = str(text or "")
    for rule in CONTEXT_RULES:
        if categories and rule.get("category") not in categories:
            continue
        if context_rule_matches(text, rule):
            return rule
    return {}


def monitor_rule_matches(text: str, rule_key: str = "") -> bool:
    text = str(text or "")
    for rule in CONTEXT_RULES:
        if rule_key and rule.get("rule_key") != rule_key:
            continue
        if context_rule_matches(text, rule):
            return True
    return False


def _matches_context_terms(text: str, terms: list[str], mode: str = "any") -> bool:
    match = all if mode == "all" else any
    return match(term in text and (term != "신보" or _CREDIT_GUARANTEE_ABBR.search(text)) for term in terms)


def context_rule_matches(text: str, rule: dict) -> bool:
    triggers = rule.get("trigger_terms") or []
    required = rule.get("required_terms") or []
    excluded = rule.get("exclude_terms") or []
    if excluded and _matches_context_terms(text, excluded):
        return False
    trigger_mode = str(rule.get("trigger_mode") or "any").lower()
    required_mode = str(rule.get("required_mode") or "any").lower()
    if triggers and not _matches_context_terms(text, triggers, trigger_mode):
        return False
    if required and not _matches_context_terms(text, required, required_mode):
        return False
    return True


def has_domain_context(text: str) -> bool:
    if is_external_insurance_noise_text(text):
        return False
    if is_non_insurance_financial_legal_noise_text(text):
        return False
    if is_non_insurance_finance_disclosure_noise_text(text):
        return False
    if is_incidental_insurance_mention_noise_text(text):
        return False
    if is_own_sponsored_sports_noise_text(text):
        return False
    if is_sales_conduct_noise_text(text):
        return False
    if any(word in text for word in OWN_NAMES):
        return True
    if is_sales_conduct_context_text(text):
        return True
    if any(word in text for word in REGULATION_WORDS if word not in {"1200%"}):
        return True
    if any(word in text for word in INDUSTRY_WORDS):
        return True
    if any(word in text for word in DOMAIN_CONTEXT_WORDS if word not in {"1200%"}):
        return True
    return False


def has_material_business_context(text: str) -> bool:
    return any(word in text for word in MATERIAL_BUSINESS_CONTEXT_WORDS)


def contains_short_incar_keyword(text: str) -> bool:
    return bool(SHORT_INCAR_PATTERN.search(str(text or "")))


def is_short_incar_noise_text(text: str) -> bool:
    text = str(text or "")
    if not contains_short_incar_keyword(text):
        return False
    if contains_own_name(text):
        return False
    return any(word in text for word in SHORT_INCAR_NOISE_WORDS)


def has_short_incar_business_context(text: str) -> bool:
    text = str(text or "")
    if contains_own_name(text):
        return True
    if not contains_short_incar_keyword(text):
        return False
    if is_short_incar_noise_text(text):
        return False
    return any(word in text for word in SHORT_INCAR_BUSINESS_CONTEXT_WORDS)


def has_priority_policy_context(text: str) -> bool:
    if is_sales_conduct_context_text(text):
        return True
    return bool(
        re.search(
            r"불완전판매|내부통제|보험대리점|GA|설계사|금융감독원|금융위원회",
            text,
            re.I,
        )
    )


def is_non_business_noise(article: dict) -> bool:
    text = article.get("title", "") + " " + article.get("description", "")
    title = article.get("title", "")
    if not text.strip():
        return True
    if source_role_noise_reason(article):
        return True
    if is_external_insurance_noise_article(article):
        return True
    if is_own_sponsored_sports_article(article):
        return False
    if is_general_finance_noise_article(article):
        return True
    if is_non_insurance_financial_legal_noise_article(article):
        return True
    if is_non_insurance_finance_disclosure_noise_article(article):
        return True
    if is_incidental_insurance_mention_noise_article(article):
        return True
    if is_admin_agency_noise_article(article):
        return True
    if is_public_health_insurance_noise_article(article):
        return True
    if is_non_insurance_investment_misconduct_noise_article(article):
        return True
    if is_ambiguous_competitor_homonym_noise_article(article):
        return True
    if is_sports_occupation_insurance_agent_noise_article(article):
        return True
    if is_stock_market_sector_noise_article(article):
        return True
    if is_entertainment_marketing_noise_article(article):
        return True
    if is_celeb_insurance_agent_noise_article(article):
        return True
    if is_political_media_digest_noise_article(article):
        return True
    if is_community_event_attendee_noise_article(article):
        return True
    if is_sports_sponsorship_incidental_noise_article(article):
        return True
    if is_overseas_local_insurance_noise_article(article):
        return True
    if is_foreign_macro_insurance_incidental_noise_article(article):
        return True
    if is_external_geopolitical_shipping_noise_article(article):
        return True
    if is_general_sports_noise_article(article):
        return True
    if is_own_sponsored_sports_noise_article(article):
        return True
    if is_short_incar_noise_text(text):
        return True
    if matched_context_rule(text, {"exclude"}) and not _pension_transfer_reform(source_headline(article)):
        return True
    if is_sales_conduct_noise_text(text):
        return True
    if is_stock_listing_noise(article):
        return True
    has_photo_sports_signal = any(word in title or word in text for word in PHOTO_SPORTS_NOISE_WORDS)
    has_material_signal = any(word in text for word in MATERIAL_CAUTION_CONTEXT_WORDS) or any(name in text for name in OWN_NAMES)
    if has_photo_sports_signal and not has_material_signal:
        return True
    return False


def is_stock_listing_noise(article: dict) -> bool:
    title = article.get("title", "")
    text = title + " " + article.get("description", "")
    if not any(word in title for word in STOCK_LISTING_NOISE_TITLE_WORDS):
        return False
    if any(name in title for name in OWN_NAMES) and any(word in text for word in INVESTMENT_DOWNGRADE_CONTEXT_WORDS):
        return False
    return True


# 좋은 소식(불완전판매·민원·손해율이 줄거나 개선)은 위험 신호가 아니다.
_IMPROVEMENT_PHRASE = re.compile(
    r"(?:불완전\s*판매|민원|손해율|해지율|부당\s*승환)"
    r"(?:\s*(?:비율|비중|건수|계약률|률|발생|관련\s*민원|민원))?"
    r"\s*(?:이|가|은|는|도|을|를)?\s*(?:전년\s*(?:대비|보다|동기\s*대비)\s*)?"
    r"(?:\d[\d.,]*\s*(?:%p|%|％|건|포인트|배)\s*)?"
    r"(?:감소|줄|개선|낮아|낮은|낮았|하락|감축|완화|0\s*건|제로|최저|최소)"
)
_FEE_TERM = re.compile(r"(?:판매|모집|수입|유지관리|선지급|초년도)?\s*수수료|1200\s*[%％]\s*룰?|분급제?")
_FEE_MATERIAL_ACTION = re.compile(
    r"규제|한도|상한|제한|강화|개편안|개정|감독규정|제동|축소|삭감|깎|인하|인상|조정|감소|환수|"
    r"반발|청원|헌법소원|부글|폭발|충돌|공방|위반|부당|과열|절판|논란|갑질|리베이트|공시|불확실"
)
_FEE_BACKGROUND_FRAME = re.compile(r"대비|앞두고|앞둔|맞춰|맞춘|대응|시행을\s*앞")
_NON_INSURANCE_FEE = re.compile(r"가맹점|카드\s*수수료|카드사|배달|플랫폼|증권|은행|환전|송금|랩어카운트|펀드|중개\s*수수료")
_CLAUSE_SPLIT = re.compile(r"…|⋯|\.{2,}|[,;|]|\s-\s")
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?다])\s+|\n|…|⋯")


def _fee_clause_material(clause: str, *, headline: bool) -> bool:
    if not _FEE_TERM.search(clause) or _NON_INSURANCE_FEE.search(clause):
        return False
    if _FEE_MATERIAL_ACTION.search(clause):
        return not (not headline and _FEE_BACKGROUND_FRAME.search(clause))
    return headline and not _FEE_BACKGROUND_FRAME.search(clause)


def fee_mention_is_background(title: str, description: str) -> bool:
    """수수료가 기사 주제가 아니라 배경(인사·전략·통계)으로만 나오는지."""
    title, description = str(title or ""), str(description or "")
    if not _FEE_TERM.search(title + " " + description):
        return False
    if any(_fee_clause_material(c, headline=True) for c in _CLAUSE_SPLIT.split(title)):
        return False
    return not any(_fee_clause_material(s, headline=False) for s in _SENTENCE_SPLIT.split(description))


# 지분 매각(처분)과 전자공시 출처 표기는 제재·감독 행위가 아니다.
_SHARE_DISPOSAL = re.compile(
    r"((?:주식|지분|증권|\d\s*만?\s*주)(?:을|를)?\s*(?:각각|모두|전량|일부|전부)?\s*)처분"
    r"(?!\s*(?:명령|요구|조치|의무)|하(?:라|도록))"
)
_DISCLOSURE_SYSTEM = re.compile(r"(?:금융감독원|금감원)\s*(?=전자\s*공시|다트|DART)", re.I)


def _tone_text(value: str, strip_fee: bool) -> str:
    value = _IMPROVEMENT_PHRASE.sub(" ", str(value or ""))
    value = _DISCLOSURE_SYSTEM.sub("", _SHARE_DISPOSAL.sub(r"\1매각", value))
    return _FEE_TERM.sub(" ", value) if strip_fee else value


def tone_view(article: dict) -> dict:
    """논조 계산용 사본: 개선 표현과 배경성 수수료 언급을 판정 근거에서 뺀다."""
    title = str(article.get("title") or "")
    description = str(article.get("description") or "")
    strip_fee = fee_mention_is_background(title, description)
    # A fee rule that appears only deep in the body is background as well.
    strip_fee = strip_fee or not _FEE_TERM.search(title + " " + description)
    new_title = _tone_text(title, strip_fee)
    new_description = _tone_text(description, strip_fee)
    view = {**article, "title": new_title, "description": new_description}
    raw = article.get("raw")
    if isinstance(raw, dict):
        view["raw"] = {**raw, **{key: _tone_text(raw[key], strip_fee)
                                 for key in ("title", "description", "body", "summary", "content") if isinstance(raw.get(key), str)}}
    for key in ("body", "summary", "content"):
        if isinstance(article.get(key), str):
            view[key] = _tone_text(article[key], strip_fee)
    return article if view == article else view


def _positive_title_hits(title: str) -> int:
    hits = 0
    for word in POSITIVE_WORDS:
        if word == "완전판매":
            hits += bool(re.search(r"(?<!불)완전\s*판매", title))
        elif word in title:
            hits += 1
    return hits


def analyze_tone(article: dict) -> str:
    title = article.get("title", "")
    text = title + " " + article.get("description", "")
    category = article.get("_category") or categorize(article)

    if is_external_insurance_noise_article(article):
        return "exclude"
    if is_own_sponsored_sports_article(article):
        return "positive" if is_own_sponsored_sports_brand_article(article) else "neutral"
    if is_non_business_noise(article):
        return "neutral"
    if is_routine_ga_channel_performance_article(article):
        return routine_ga_channel_performance_tone(article)
    if is_preventive_security_article(article):
        return "neutral"
    article = tone_view(article)
    title = article.get("title", "")
    text = title + " " + article.get("description", "")
    if is_own_direct_negative_article(article):
        return "negative"
    if is_confirmed_shareholder_return(article) and not deterministic_risk.classify(article)["review_required"]:
        return "positive"
    if "guardrail_own_social_contribution" in deterministic_risk.classify(article)["matched_rule_keys"]:
        return "positive"
    earnings_tone = deterministic_risk.financial_performance_tone(article)
    if earnings_tone:
        return earnings_tone
    if "guardrail_sales_quality_improvement" in deterministic_risk.classify(article)["matched_rule_keys"]:
        return "neutral"
    if is_own_sales_performance_positive_article(article):
        return "positive"
    if is_own_brand_reputation_leader_article(article):
        return "positive"
    if is_own_certified_agent_performance_article(article):
        return "positive"
    if is_own_caution_article(article):
        return "caution"
    if is_relief_support_article(article):
        return "positive" if is_own_article(article) and is_own_positive_focus_article(article) else "neutral"
    if is_competitor_brand_reputation_against_own(article):
        return "caution"
    rule = matched_context_rule(text)
    rule_tone = rule.get("tone")
    if rule_tone in {"exclude", "neutral"}:
        return "neutral"
    if rule_tone == "positive" and rule.get("category") == "own":
        return "positive"
    if rule_tone == "caution" and category != "own":
        return "caution"
    if category == "regulation" and is_sales_conduct_context_text(text):
        return "caution"

    severe_score = 0
    caution_score = 0
    positive_score = 0

    severe_score += sum(4 for word in SEVERE_NEGATIVE_WORDS if word in title)
    severe_score += sum(2 for word in SEVERE_NEGATIVE_WORDS if word in text and word not in title)
    caution_score += sum(2 for word in CAUTION_WORDS if word in title)
    caution_score += sum(1 for word in CAUTION_WORDS if word in text and word not in title)
    caution_score += sum(1 for word in RISK_CONTEXT_WORDS if word in title)
    caution_score += sum(1 for word in RISK_CONTEXT_WORDS if word in text and word not in title)
    if is_investment_downgrade_article(article):
        caution_score += 7
    if is_stock_decline_article(article):
        caution_score += 5
    if is_settlement_support_caution_article(article):
        caution_score += 6

    positive_score += sum(2 for word in POSITIVE_RANKING_WORDS if word in title)
    positive_score += _positive_title_hits(title)
    positive_score += sum(1 for word in CSR_CONTEXT_WORDS if word in text)

    if is_zero_misconduct_positive_article(article) and is_own_positive_focus_article(article):
        return "positive"
    if is_zero_misconduct_positive_article(article) and not is_own_positive_focus_article(article):
        return "neutral"

    # 당사 직접 사고/제재성 이슈만 부정으로 둔다. 시장 약세나 투자의견 하향은 주의로 본다.
    if is_own_article(article) and is_own_direct_negative_article(article) and severe_score >= 4 and severe_score >= positive_score:
        return "negative"
    if (
        positive_score >= 2
        and severe_score == 0
        and caution_score <= 1
        and is_own_positive_focus_article(article)
    ):
        return "positive"
    if should_mark_caution(article, category, severe_score, caution_score):
        return "caution"
    return "neutral"


_GOOD_EVALUATION = re.compile(
    r"(?:평가|실태\s*평가|등급|검사\s*결과)\S{0,12}\s*(?:\S+\s*){0,3}?['‘’\"“”]?"
    r"(?:양호|우수|최우수|1\s*등급|A\s*등급|최고\s*등급|만점|합격)"
)


def should_mark_caution(article: dict, category: str, severe_score: int, caution_score: int) -> bool:
    text = article.get("title", "") + " " + article.get("description", "")
    if is_preventive_security_article(article):
        return False
    # 감독당국 평가에서 좋은 등급을 받은 기사는 감독기관 이름이 나와도 주의가 아니다.
    if severe_score == 0 and _GOOD_EVALUATION.search(article.get("title", "")):
        return False
    if is_relief_support_article(article):
        return False
    if is_investment_downgrade_article(article) or is_stock_decline_article(article):
        return True
    if is_settlement_support_caution_article(article):
        return True
    if matched_context_rule(text, {"own", "regulation", "competitor", "industry"}).get("tone") == "caution":
        return True
    if category == "regulation" and is_sales_conduct_context_text(text):
        return True
    if category == "own" and caution_score >= 2:
        return True
    if category == "regulation" and caution_score >= 2:
        return True
    if severe_score >= 4 and any(word in text for word in MATERIAL_CAUTION_CONTEXT_WORDS):
        return True
    if category in {"competitor", "industry"}:
        return caution_score >= 5 and any(word in text for word in MATERIAL_CAUTION_CONTEXT_WORDS)
    return False


def is_relief_support_article(article: dict) -> bool:
    text = article.get("title", "") + " " + article.get("description", "")
    relief_target = re.search(
        r"전세사기|사기\s*피해|피해\s*(?:청년|가구|계층|자|지원|복구)|금융취약계층|취약계층|재난|재해|수해|화재\s*피해|구호|구제",
        text,
        re.I,
    )
    support_action = re.search(
        r"지원|후원|기부|성금|사회공헌|구호|구제|보호|돕|나눔|캠페인|협약|ESG",
        text,
        re.I,
    )
    accusation = re.search(
        r"혐의|연루|가해|횡령|배임|고발|수사|제재|처분|논란|불법|사칭|피의|압수수색|기관주의|과태료|과징금",
        text,
        re.I,
    )
    return bool(relief_target and support_action and not accusation)


def is_zero_misconduct_positive_article(article: dict) -> bool:
    text = article.get("title", "") + " " + article.get("description", "")
    return "불완전판매" in text and any(word in text for word in ("0건", "제로", "우수", "인증", "선정"))


def is_own_positive_focus_article(article: dict) -> bool:
    """Only direct company-favorable coverage can be counted as positive."""
    if not is_own_article(article):
        return False
    if classify_own_role(article) != "primary":
        return False
    if is_confirmed_shareholder_return(article):
        return True
    if "guardrail_own_social_contribution" in deterministic_risk.classify(article)["matched_rule_keys"]:
        return True
    if is_own_sales_performance_positive_article(article):
        return True
    if is_own_brand_reputation_leader_article(article):
        return True
    if is_own_certified_agent_performance_article(article):
        return True
    if is_competitor_brand_reputation_against_own(article):
        return False

    title = article.get("title", "")
    text = title + " " + article.get("description", "")
    positive_signals = set(POSITIVE_WORDS + POSITIVE_RANKING_WORDS + CSR_CONTEXT_WORDS + REPUTATION_WORDS)

    if any(name in title for name in OWN_NAMES):
        return any(word in text for word in positive_signals)

    if contains_competitor_word(title):
        return False

    sentence_parts = re.split(r"[.!?。！？\n]|(?<=[가-힣])\s{2,}", text)
    for sentence in sentence_parts:
        if any(name in sentence for name in OWN_NAMES) and any(word in sentence for word in positive_signals):
            return True
    return False


_DIRECT_PRICE = re.compile(
    r"인카(?:금융(?:서비스)?)?(?:는|가|의)?\s*(?:주가\s*)?"
    r"(?:\d+(?:\.\d+)?\s*(?:%|만원선|원선)\s*)?['‘“]?"
    r"(?P<move>하락|떨어|밀려|급락|↓|뚝|상승|급등|회복|반등|↑)"
)


_OWN_PRICE_LEADER = re.compile(
    r"(?<![가-힣A-Za-z])인카금융(?:서비스)?(?:는|가|의)?\s*(?:주가(?:가|는)?\s*)?"
    r"(?P<sign>[+-]?)(?P<percent>\d{1,3}(?:\.\d+)?)\s*%\s*"
    r"(?:(?P<rise>올라|상승해?|급등해?|↑)\s*상승률|(?:내려|하락해?|급락해?|↓)\s*하락률)"
    r"\s*(?:1위|선두)(?!\d|권|(?:가|는)?\s*(?:실패|아니|아닌|못|정정|오보|탈락))"
)

_OWN_CLOSING_PRICE_LEADER = re.compile(
    r"(?<![가-힣A-Za-z])인카금융(?:서비스)?(?:는|가|의)?\s*(?:전\s*거래일\s*)?"
    r"(?:\d[\d,만]*원에서\s*)?\d[\d,]*원\s*\([+-]?\d+(?:\.\d+)?%\)\s*"
    r"(?P<move>내린|떨어진|오른)\s*\d[\d,만]*원(?:에|으로)\s*마감(?:해|하며|하면서)\s*"
    r"(?P<dir>하락|상승)\s*폭이\s*가장\s*(?:컸다|컸습니다)(?![가-힣])"
)


_COMPANY_SUBJECT = re.compile(r"^(?:\[[^\]]+\]\s*)*인카금융(?:서비스)?(?:[,，\s]|[은는이가]\s)")


_GENERAL_MARKET_LIST = re.compile(r"오늘의\s*메모\s*\[|(?:MVP|리스트).{0,22}(?:종목|주식|\d+선)", re.I)
_MARKET_ROUNDUP = re.compile(r"마감시황|업앤다운|보험주\s*(?:종가|시황|등락|상승|하락|\d+\s*종목)")


def _market_title_subject(article: dict) -> bool:
    if not _MARKET_ROUNDUP.search(str(article.get("title") or "")):
        return False
    title = source_headline(article)
    return bool(deterministic_risk.OWN_PATTERN.search(title)
                and not re.search(r"제재|과징금|의혹|위반|피해|논란|사기|횡령|공시|부실|유출", title))


def is_passive_market_list(article: dict) -> bool:
    """A broad stock list, not an insurance-market roundup or a company story."""
    return bool(_GENERAL_MARKET_LIST.search(source_headline(article)) and _passive_stock_listing(article))


def _passive_stock_listing(article: dict) -> bool:
    """Exclude only stock commentary. Keep the unmodified source available to the risk engine."""
    title = source_headline(article)
    general = _GENERAL_MARKET_LIST.search(title)
    if not general and not _MARKET_ROUNDUP.search(str(article.get("title") or "")):
        return False
    if deterministic_risk.OWN_PATTERN.search(title):
        return False
    mentions = [s for s in deterministic_risk.source_sentences(article)
                if deterministic_risk.OWN_PATTERN.search(s)]
    if not mentions or not re.search(r"보험|손보|생보|상장\s*GA|인카금융", title + " " + " ".join(mentions)):
        return False
    return all((re.search(r"%|종목|종가|거래일|주가|등락|상승|하락|급등|급락|보합|반등|오름세|낙폭|[↑↓]", s)
                or (general and "주권변경상장" in s and "·" in s))
               and not re.search(r"제재|위반|과징금|영업정지|사기|불법|혐의|횡령|부실|피해|해킹|유출|징계|"
                                 r"공시|실적|목표가|투자의견|매출|영업이익|순이익|기부|수상|협약|계약\s*체결", s)
               for s in mentions)


def _market_leader(article: dict) -> tuple[str, str, str] | None:
    # Keep the move and the ranking in the same clause. Skip yesterday's
    # rank and recommendations appended after the body.
    for value in deterministic_risk.source_values(article, preserve_lines=True):
        source = re.split(r"관련\s*기사|인기\s*기사|많이\s*본|함께\s*본|추천\s*기사", value, 1)[0]
        for sentence in re.split(r"(?<=[.!?。])\s+|\n", source):
            if "인카" not in sentence or re.search(r"전날|지난주|어제|전일에는|지난\s*\d+일", sentence):
                continue
            leader = _OWN_PRICE_LEADER.search(sentence)
            if leader and float(leader["percent"]) > 0 and leader["sign"] != ("-" if leader["rise"] else "+"):
                return ("positive" if leader["rise"] else "caution", leader[0],
                        "당사의 주가 등락과 해당 등락률 1위가 함께 확인됩니다.")
            close = _OWN_CLOSING_PRICE_LEADER.search(sentence)
            if close and (close["move"] == "오른") == (close["dir"] == "상승"):
                return ("positive" if close["dir"] == "상승" else "caution", close[0],
                        "시황에서 당사의 종가와 가장 큰 등락 폭이 함께 확인됩니다.")
            rank = re.search(r"(?<![가-힣A-Za-z])인카금융(?:서비스)?(?:는|가)?\s*(상승|하락)률\s*"
                             r"(?:1위|선두)(?!\d|권|(?:가|는)?\s*(?:실패|아니|아닌|못|정정|오보|탈락))", sentence)
            if rank:
                return ("positive" if rank[1] == "상승" else "caution", rank[0], "시황에서 당사의 등락률 선두가 명시됐습니다.")
    return None


def routine_company_signal(article: dict) -> tuple[str, str, str] | None:
    """Decide routine own-company news from its subject, not other firms or query terms."""
    title = deterministic_risk.strip_source_credits(article.get("title") or original_article_title(article))
    market_roundup = re.search(r"마감시황|업앤다운|보험주", title)
    if "인카" not in title and not market_roundup:
        return None
    # A rise in expenses is not a rise in profit, even in a sales article.
    if (_COMPANY_SUBJECT.match(title)
            and re.search(r"(?:인건비|사업비|고정비|조달\s*비용|운영비|비용|판관비)\s*(?:부담(?:이)?\s*)?"
                          r"(?:확대|급증|가중|증가|상승|커져|커진)", title)
            and not re.search(r"위반|제재|피해|적발|불법|해소|완화|아니|경쟁사|타사|고객|계약자|보험사|부인|무관", title)):
        return "caution", title, "당사의 비용 부담이 늘어나는 경영 신호로, 매출 증가나 직접 위반과 구분했습니다."
    if re.search(
        r"의혹|제재|위반|논란|과징금|과태료|질타|국감|해임|불법|강요|손실|악화|우려|부담|구멍|사기|철회", title
    ):
        return None
    if not deterministic_risk.OWN_PATTERN.search(title) and market_roundup:
        return _market_leader(article)
    if (re.search(r"(?:수익성|영업이익률|생산성)(?:은|는)\s*인카(?:금융(?:서비스)?)?(?:\s|[·…,]|$)", title)
            and re.search(r"GA|보험대리점", title, re.I)
            and re.search(r"비교|양강|성적표|우위|실적", title)
            and contains_own_name(original_article_lead(article))
            and not re.search(r"감소|낮|하락|뒤처|뒤쳐|꼴찌|밀려|적자|감점|부진|부족|최하|둔화|약점|부정", title)):
        return "positive", title, "GA 비교 보도에서 당사의 상대적 성과가 제목에 명시됐습니다."
    if (re.match(r"^인카금융서비스\s+.{1,24}(?:사업단|지점|영업본부)[,，\s]", title)
            and re.search(r"(?:인재|전문가|직원|설계사|FP)\s*(?:채용|모집)", title)
            and not re.search(r"급증|성과|수상|달성|돌파|감축|위기|난항|갈등|부진|비판", title)):
        return "neutral", title, "당사 영업 조직의 채용 안내로 확정된 실적이나 수상 보도와 구분했습니다."
    if market_roundup and deterministic_risk.OWN_PATTERN.search(title):
        for sentence in [title, *deterministic_risk.source_sentences(article)]:
            move = _DIRECT_PRICE.search(sentence)
            if move and not re.match(r"\s*(?:실패|못|아닌|하지\s*않)", sentence[move.end():]):
                up = move["move"] in {"상승", "급등", "회복", "반등", "↑"}
                return ("positive" if up else "caution", sentence, "시황에서 당사 종목에 직접 연결된 등락만 반영했습니다.")
    if (not contains_own_name(title) and deterministic_risk.OWN_PATTERN.search(title)
            and _GA_SUBJECT.search(title) and re.search(r"브랜드\s*평판|평판\s*순위", title)
            and re.search(r"에이플러스|프라임에셋|지에이코리아|한화생명금융서비스", title)):
        if not re.search(r"1위|선두|급락|하락|탈환|상승|떨어", title):
            return "neutral", title, "GA 평판 비교에 당사 약칭이 등장하나 순위·등락은 단정할 수 없습니다."
    if not contains_own_name(title):
        return None
    if (_COMPANY_SUBJECT.match(title)
            and re.search(r"(?:불완전\s*판매\s*(?:비율|율|률)|불판율).{0,12}\d+\s*(?:년|분기|개월)\s*연속\s*(?:하락|감소|개선)", title)
            and re.search(r"(?:불완전\s*판매|불판율).{0,32}(?:낮아|감소|줄어|절반|하락)", original_article_lead(article))
            and not re.search(r"부실|문제|적발|오보|허위|실패|목표|조작|은폐|피해|반면|급증|악화|사실무근", title + original_article_lead(article))):
        return "positive", title, "당사 판매 품질 지표가 연속 개선됐으며, 본문에도 비율 하락이 확인됩니다."
    if _COMPANY_SUBJECT.match(title) and insurance_scope.ordinary_operation(title, original_article_lead(article), own=True):
        return "neutral", title, "당사의 통상적인 업무 절차·예방 도구 변경으로 사고 발생이나 성과 보도와 구분했습니다."
    if (re.search(r"(?:협약|제휴|공동\s*사업|사업|계약|인수)\s*(?:추진\s*)?(?:무산|결렬|중단)", title)
            and re.search(r"무산|결렬|차질|불발", original_article_lead(article))
            and not re.search(r"위기\s*해소|재개|아니|부인|극복|반전|타사|경쟁사", title)):
        return "caution", title, "당사 사업의 중단·결렬 사실이 제목과 본문에서 함께 확인됩니다."
    if (re.search(r"(?:유동성|자금)\s*(?:경색|압박|부족).{0,35}(?:연기|보류|지연|차질)", title)
            and re.search(r"이익.{0,8}감소|연기|보류|늦췄|차질", original_article_lead(article))
            and not re.search(r"해소|극복|아니|부인|타사|경쟁사", title)):
        return "caution", title, "당사 자금 사정에 따른 사업 지연이 확인됩니다."
    if (re.search(r"처분\s*이익(?:을)?\s*(?:기록|실현|확보)", title)
            and re.search(r"(?:지분|자산|주식|부동산).{0,14}매각", original_article_lead(article))
            and not re.search(r"예상|가능|기대|전망|목표|실패|불발|허위|적자|하락|감소|반면|경쟁사", title)):
        return "positive", title, "당사 자산 매각에 따른 실현 이익으로, 행정 처분이 아닙니다."
    if re.search(r"조직\s*(?:개편|재편)|임원\s*인사|각자\s*대표.{0,14}(?:선임|체제|승진)|"
                 r"(?:회장|사장|전무|상무|이사)\s*(?:승진|선임)|영업\s*체계\s*손질", title):
        return "neutral", title, "정기 인사 및 조직 운영 소식으로, 분급제 대비나 역량 강화 문구와 구분했습니다."
    if re.search(r"소각.{0,18}변경\s*상장|(?:상무|전무|이사).{0,12}소유\s*주식\s*수량", title):
        return "neutral", title, "변경상장 또는 임원 보유 수량을 알리는 공시입니다."
    return None


def is_confirmed_shareholder_return(article: dict) -> bool:
    title = str(article.get("title") or "")
    if not re.match(r"^(?:\[[^\]]{1,50}\]\s*)*인카금융(?:서비스)?(?:\s*[,，]|[이가은는]\s|\s+)\s*"
                    r"(?:주주\s*(?:환원|가치\s*제고)(?:을|를)?\s*(?:위해|위한|목적(?:으로)?)\s*)?"
                    r"[\d.,억만천원\s]{0,32}(?:규모\s*)?(?:보유\s*)?(?:자사주|자기\s*주식|보통주)", title):
        return False
    if (re.search(r"검토|추진|요구|무산|철회|취소|해지|보류|의혹|논란|부담|우려|검증|대신|불발|미정|부인|거부|하지\s*않|\?", title)
            or any(p.search(title) for _, _, p in deterministic_risk.EVENT_PATTERNS)):
        return False
    if re.search(r"(?:자사주|자기\s*주식|보통주)\s*(?:[\d,.]+(?:[만억][\d,]*)?\s*주?\s*)?소각(?:\s*결정|을?\s*완료|[·ㆍ])", title):
        return True
    return bool(re.search(r"주주\s*(?:환원|가치\s*제고)", title)
                and re.search(r"(?:자사주|자기\s*주식)\s*(?:매입|취득).{0,30}(?:계약\s*체결|소각|완료|결정)", title))


def is_routine_ga_channel_performance_article(article: dict) -> bool:
    """Identify recurring insurer-by-insurer GA channel sales statistics.

    These articles may mention Incar in a long ranking table. Rank movement and
    insurer-wide sales changes are market statistics, not evidence of company
    misconduct or reputational harm.
    """
    title = re.sub(r"\s+", " ", str(article.get("title") or "")).strip()
    compact = re.sub(r"\s+", "", title)
    if not compact:
        return False
    has_period = bool(re.search(r"(?:20\d{2}년)?\d{1,2}월|상반기|하반기|\d분기", compact, re.I))
    has_ga_channel = bool(re.search(r"GA|보험대리점", compact, re.I))
    has_sales_metric = bool(
        re.search(
            r"생보실적|손보실적|신계약실적|판매실적|실적M/?S|M/?S|시장점유율|점유율",
            compact,
            re.I,
        )
    )
    direct_risk_in_title = bool(
        re.search(
            r"제재|처분|검사|조사|수사|압수수색|기소|소송|불완전판매|부당승환|"
            r"보험사기|횡령|배임|불법|위반|내부통제|소비자피해|민원|스캔들|사채",
            compact,
            re.I,
        )
    )
    return has_period and has_ga_channel and has_sales_metric and not direct_risk_in_title


# Only numeric measures and their modifiers may connect an actor to a ranking.
# An intervening publisher, insurer, or GA name ends the attribution.
_RANK_MEASURES = (
    r"^(?:(?:\d+(?:\.\d+)?\s*(?:%p?|계단|개월|위)(?:로|를|에|에서)?|"
    r"점유율|연속|압도적|독보적|나란히|공동|전월\s*대비|안팎|수직)\s*){0,8}"
)
_OWN_RANK_DOWN = re.compile(_RANK_MEASURES + r"(?:급락|하락|밀려|내려앉|후퇴|부진|감소|급감|추락|최하위|↓)")
_OWN_RANK_UP = re.compile(_RANK_MEASURES + r"(?:1위|선두(?!권)|선두권\s*형성|독주(?!권)|수성|탈환|도약|급등|상승|껑충|굳히기|호실적|증가|회복|↑)")


def _aggregate_ga_tone(title: str) -> str:
    if (re.search(r"급감|급락|반토막|영업적자|적자전환|적자\s*확대", title)
            and not re.search(r"흑자\s*전환|적자\s*(?:해소|축소|탈출)|회복|급감설\s*부인", title)):
        return "caution"
    return "neutral"


def routine_ga_channel_performance_tone(article: dict) -> str:
    """Attribute the reported change to Incar, not the winner of the table.

    A lower rank at one insurer is a market statistic, not a company risk: neutral.
    """
    change = _own_rank_change(article)
    return "neutral" if change == "down" else change


def _own_rank_change(article: dict) -> str:
    title = deterministic_risk.strip_source_credits(article.get("title"))
    own = deterministic_risk.OWN_PATTERN.search(title)
    if not own:
        return _aggregate_ga_tone(title) if insurance_scope.aggregate_ga_performance(title) else "neutral"
    clause = re.sub(r"^(?:은|는|이|가|와|과|도)?\s*,?\s*", "", title[own.end():])
    clause = re.sub(r"^\.\s+(?=나란히\s|공동\s)", "", clause)
    clause = re.sub(r"^[·ㆍ]\s*[가-힣A-Za-z]{2,14}\s+(?=\d+\s*계단|나란히)", "", clause)
    clause = re.split(r"[,·ㆍ…;|]|\.\.\.|\s+-\s+", clause, maxsplit=1)[0]
    clause = re.sub(r"""['"‘’“”]""", "", clause)
    if _OWN_RANK_DOWN.match(clause):
        return "down"
    if _OWN_RANK_UP.match(clause) and not re.search(r"실패|못했|못해|내줘|내줬|탈락", clause):
        return "positive"
    return "neutral"


def routine_ga_channel_performance_category(article: dict) -> str:
    # A bare abbreviation in a list of percentages is a mention, not the
    # subject of the table. Promote it only with an attributable performance.
    title = deterministic_risk.strip_source_credits(article.get("title"))
    if contains_own_name(title):
        return "own"
    if not deterministic_risk.OWN_PATTERN.search(title) and insurance_scope.aggregate_ga_performance(title):
        return "industry"
    if _own_rank_change(article) != "neutral":
        return "own"
    # In a GA-by-carrier table, the first firm after the label is the agency.
    # The reverse carrier-by-GA table remains a carrier/industry statistic.
    agency_table = re.match(
        r"^\s*\[[^]]{0,22}\bGA\s+(?:생보|손보)사?\s*(?:실적\s*)?M/?S\]\s*([^….,·\s]+)", title, re.I
    )
    if agency_table:
        # A carrier can lead the table even when the publisher reverses the label.
        if agency_table[1] in _INSURER_SUBJECTS:
            return "industry"
        return "own" if deterministic_risk.OWN_PATTERN.fullmatch(agency_table[1]) else "competitor"
    # Labels can be reversed. Prefer the subject shared by publisher and RSS
    # over a denominator only the full article carries.
    carrier_table = re.match(
        r"^\s*\[[^]]{0,22}(?:생보|손보)사?\s+GA\s*(?:실적\s*)?M/?S\]\s*([^….,·\s]+)(.*)", title, re.I
    )
    if carrier_table:
        subject, ranking = carrier_table.groups()
        if _named_ga(subject):
            return "competitor"
        # A rank alone is a table entry. Taking or defending the lead
        # must be attributed to a named agency in the same clause.
        change = r"(?:1위|선두)\s*(?:탈환|복귀|역전|독주|등극|수성)(?!\s*(?:실패|무산))"
        leader = re.match(change + r"\s*[,·ㆍ]\s*([^\s,·ㆍ]+)", ranking.lstrip(".… "))
        if leader and _named_ga(leader[1]):
            return "competitor"
        for clause in re.split(r"[,·ㆍ…]|\.\.\.", ranking):
            named = re.match(r"\s*(\S+)\s+(?:[‘']?\d+(?:\.\d+)?%p?(?:\s*차)?[’']?\s+)?" + change, clause)
            if named and _named_ga(named[1]):
                return "competitor"
    return "industry"


def _named_ga(name: str) -> bool:
    return (name in _AGENCY_SUBJECTS or bool(_GA_SUBJECT.fullmatch(name) and len(name) > 5)
            or bool(re.fullmatch(r"[가-힣A-Za-z0-9]+(?:금융서비스|보험대리점|금융판매)", name)))


def is_own_sales_performance_positive_article(article: dict) -> bool:
    """Treat own-company sales rebound/performance coverage as favorable, not risk.

    A headline can contain weak words such as "sluggish" while still saying the
    company recovered with strong monthly sales. That should never be sent as a
    direct negative alert unless the same article also alleges misconduct.
    """
    if not is_own_article(article):
        return False
    if classify_own_role(article) != "primary":
        return False
    if deterministic_risk.financial_performance_tone(article) == "positive":
        return not deterministic_risk.classify(article)["alert_eligible"]
    text = article_summary_text(article)
    compact = re.sub(r"\s+", "", text)

    positive_terms = (
        "\ud638\uc2e4\uc801",  # 호실적
        "\uc591\ud638\ud55c\uc2e4\uc801",  # 양호한 실적
        "\uc591\ud638",  # 양호
        "\ub9e4\ucd9c\uae09\uc99d",  # 매출 급증
        "\uae09\uc99d",  # 급증
        "\uc874\uc7ac\uac10\ud68c\ubcf5",  # 존재감 회복
        "\ud68c\ubcf5",  # 회복
        "\ud638\uc870",  # 호조
    )
    performance_terms = (
        "\ub9e4\ucd9c",  # 매출
        "\uc2e4\uc801",  # 실적
        "\uc0c1\ubc18\uae30",  # 상반기
        "\ub9c8\uc9c0\ub9c9\ub2ec",  # 마지막 달
        "6\uc6d4",  # 6월
        "\ube453",  # 빅3
        "\ub9c8\uac10",  # 마감
    )
    severe_terms = (
        "\uc81c\uc7ac",  # 제재
        "\ucc98\ubd84",  # 처분
        "\uac80\uc0ac",  # 검사
        "\uc870\uc0ac",  # 조사
        "\ubd88\uc644\uc804\ud310\ub9e4",  # 불완전판매
        "\ubcf4\ud5d8\uc0ac\uae30",  # 보험사기
        "\ubd80\ub2f9\uc2b9\ud658",  # 부당승환
        "\ubd88\ubc95",  # 불법
        "\uc704\ubc18",  # 위반
        "\ubbfc\uc6d0",  # 민원
        "\uc18c\uc1a1",  # 소송
        "\uc555\uc218\uc218\uc0c9",  # 압수수색
        "\ub4f1\ub85d\ucde8\uc18c",  # 등록 취소
        "\uc5c5\ubb34\uc815\uc9c0",  # 업무 정지
        "\uad00\ub9ac\uad6c\uba4d",  # 관리 구멍
        "\uc2a4\uce94\ub4e4",  # 스캔들
        "\uc0ac\ucc44",  # 사채
        "\uacfc\ud0dc\ub8cc",  # 과태료
        "\ub0b4\ubd80\ud1b5\uc81c",  # 내부통제
    )
    if any(term in compact for term in severe_terms):
        return False
    return any(term in compact for term in positive_terms) and any(
        term in compact for term in performance_terms
    )


def is_own_certified_agent_performance_article(article: dict) -> bool:
    """Treat own-company certified-agent coverage/interviews as favorable coverage.

    This catches titles such as:
    "보험GA협회 선정 '2026 우수인증설계사' 인터뷰 [김숙희 인카금융서비스 ... 지점장]"
    which are own-company reputation/quality articles, not caution or negative alerts.
    """
    text = article_summary_text(article)
    compact = re.sub(r"\s+", "", text)
    has_own = re.search(r"\uC778\uCE74\uAE08\uC735\uC11C\uBE44\uC2A4|\uC778\uCE74\uAE08\uC735", compact, re.I)
    if not has_own:
        return False
    if classify_own_role(article) != "primary":
        return False
    has_certified_agent = re.search(r"\uC6B0\uC218\uC778\uC99D\uC124\uACC4\uC0AC|\uC778\uC99D\uC124\uACC4\uC0AC", compact, re.I)
    if not has_certified_agent:
        return False
    # "우수인증설계사" 자체가 협회 인증 성과를 뜻한다. 수집 제목이
    # 말줄임표로 잘려도 선정/배출 같은 보조 단어를 추가로 요구하지 않는다.
    direct_negative_context = re.search(
        r"\uBD88\uC644\uC804\uD310\uB9E4|\uBD80\uB2F9\uC2B9\uD658|\uBCF4\uD5D8\uC0AC\uAE30|"
        r"\uC81C\uC7AC|\uCC98\uBD84|\uC870\uC0AC|\uAC80\uC0AC|\uBD88\uBC95|\uC704\uBC18|"
        r"\uC778\uC99D\s*\uCDE8\uC18C|\uC790\uACA9\s*\uCDE8\uC18C|\uBC15\uD0C8|\uD5C8\uC704|\uB17C\uB780|\uC9D5\uACC4|\uC0AC\uCE6D",
        compact,
        re.I,
    )
    return not bool(direct_negative_context)


def is_own_article(article: dict) -> bool:
    return has_own_evidence(article)


def is_own_direct_negative_article(article: dict) -> bool:
    """True only for a source-backed deterministic company-risk alert."""
    return deterministic_risk.classify(article).get("alert_eligible") is True


def is_own_supervisory_sanction_article(article: dict) -> bool:
    """Own risk when the article body names Incar in sanctions or fraud."""
    text = article_summary_text(article)
    own = "(?:\uc778\uce74\uae08\uc735\uc11c\ube44\uc2a4|\uc778\uce74\uae08\uc735)"
    agent = "(?:\uc804\uc9c1\\s*)?\uc124\uacc4\uc0ac"
    regulator = "(?:\uae08\uac10\uc6d0|\uae08\uc735\uac10\ub3c5\uc6d0|\uae08\uc735\ub2f9\uad6d)"
    sanction = "(?:\uc81c\uc7ac|\ucc98\ubd84|\ub4f1\ub85d\\s*\ucde8\uc18c|\uc5c5\ubb34\\s*\uc815\uc9c0)"
    fraud = "(?:\ubcf4\ud5d8\uc0ac\uae30|\uace0\uc758\\s*\uad50\ud1b5\uc0ac\uace0|\ubcf4\ud5d8\uae08|\ud3b8\ucde8|\ud5c8\uc704\\s*\uc785\uc6d0|\ub0b4\ubd80\ud1b5\uc81c|\uad00\ub9ac\\s*\uad6c\uba4d)"
    patterns = [
        rf"{regulator}.{{0,240}}{own}.{{0,180}}{agent}.{{0,180}}{sanction}",
        rf"{own}.{{0,120}}{agent}.{{0,160}}{sanction}",
        rf"{own}.{{0,180}}{fraud}",
        rf"{fraud}.{{0,180}}{own}.{{0,180}}{agent}",
    ]
    return any(re.search(pattern, text, re.I | re.S) for pattern in patterns)


_OWN_CAUTION_TERM = re.compile(
    r"금감원|금융감독원|금융위원회|금융위|1200%|정착지원금|부당승환|불완전판매|점검|검사|주가|최저가|하락|목표가\s*하향|VI\s*발동", re.I)
_REGULATOR = re.compile(r"금감원|금융감독원|금융위|금융당국|감독당국|국정감사|국감")
_SUPERVISORY_ACTION = re.compile(r"점검|검사|지적|제재|조사|적발|미흡|위반|시정|개선\s*(?:요구|명령|계획)")
_OWN_BODY_RISK = re.compile(
    r"정착지원금|부당\s*승환|불완전\s*판매|(?:주가|주식).{0,30}(?:하락|급락|약세)|최저가|목표가\s*하향|VI\s*발동|소송|민원|논란")
_RISK_PREVENTION = re.compile(r"예방|방지|근절|최소화|차단|줄이|낮추")


def _body_names_own_risk(article: dict) -> bool:
    """A body sentence that ties the company itself to supervision or a sales/market risk."""
    raw = article.get("raw") if isinstance(article.get("raw"), dict) else {}
    body = article.get("content") or article.get("body") or raw.get("content") or raw.get("body") or ""
    for sentence in re.split(r"(?<=[.!?다])\s+|\n+", str(body)):
        if not contains_own_name(sentence) or _RISK_PREVENTION.search(sentence):
            continue
        if _OWN_BODY_RISK.search(sentence) or (_REGULATOR.search(sentence) and _SUPERVISORY_ACTION.search(sentence)):
            return True
    return False


def is_own_caution_article(article: dict) -> bool:
    """Own mention with market/supervisory context is caution, not negative."""
    if not is_own_article(article):
        return False
    title = source_headline(article)
    if contains_own_name(title) and not _ADVERSE_TITLE.search(title):
        # The company's own announcement: how much of the text was collected must not decide the
        # tone, and "checking sales indicators" is its own work, not an inspection of the company.
        raw = article.get("raw") if isinstance(article.get("raw"), dict) else {}
        preview = title + " " + str(article.get("description") or raw.get("description") or "")
        return bool(_OWN_CAUTION_TERM.search(preview)) or _body_names_own_risk(article)
    return bool(_OWN_CAUTION_TERM.search(article_summary_text(article)))


def has_own_evidence(article: dict) -> bool:
    """Use only original article fields as own-company evidence, not generated summaries."""
    if contains_own_name(deterministic_risk.source_text(article)):
        return not ((_passive_stock_listing(article) and not routine_company_signal(article))
                    or _player_record_only(source_headline(article), original_article_text(article)))
    # A standalone '인카' in a GA league table names the company. Do not
    # expand the abbreviation globally (e.g. a stock, product or place name).
    title = str(article.get("title") or "")
    if "인카" in title and (_market_title_subject(article) or routine_company_signal(article)
                           or deterministic_risk.governance_review_headline(article)):
        return True
    return ("인카" in title and is_routine_ga_channel_performance_article(article)
            and bool(deterministic_risk.OWN_PATTERN.search(deterministic_risk.strip_source_credits(title))))


def contains_own_reference(value: object) -> bool:
    text = str(value or "")
    return contains_own_name(text) or "당사" in text


def is_unsupported_own_reference(article: dict, value: object) -> bool:
    return contains_own_reference(value) and not has_own_evidence(article)


def is_preventive_security_article(article: dict) -> bool:
    text = article.get("title", "") + " " + article.get("description", "")
    has_security_context = any(word in text for word in SECURITY_RISK_WORDS)
    has_preventive_context = any(word in text for word in PREVENTIVE_SECURITY_WORDS)
    has_direct_incident = any(word in text for word in DIRECT_SECURITY_INCIDENT_WORDS)
    has_financial_security_membership = (
        "금융보안원" in text
        and any(word in text for word in ("가입", "회원사", "설명회", "대상 확대", "대폭 확대", "보안 체계", "취약점 점검", "예방"))
    )
    own_direct_incident = any(name in text for name in OWN_NAMES) and any(
        phrase in text
        for phrase in (
            "인카금융서비스 개인정보 유출",
            "인카금융 개인정보 유출",
            "인카금융서비스 해킹",
            "인카금융 해킹",
            "인카금융서비스 침해사고",
            "인카금융 침해사고",
        )
    )
    if has_financial_security_membership and not own_direct_incident:
        return True
    return has_security_context and has_preventive_context and not has_direct_incident


def is_investment_downgrade_article(article: dict) -> bool:
    if not is_own_article(article):
        return False
    if is_insider_holding_filing(article.get("title", "")):
        return False
    text = article.get("title", "") + " " + article.get("description", "")
    has_market_context = any(word in text for word in INVESTMENT_DOWNGRADE_CONTEXT_WORDS)
    has_downgrade_signal = any(word in text for word in INVESTMENT_DOWNGRADE_WORDS)
    return has_market_context and has_downgrade_signal


def is_stock_decline_article(article: dict) -> bool:
    if not is_own_article(article):
        return False
    if is_insider_holding_filing(article.get("title", "")):
        return False
    text = article.get("title", "") + " " + article.get("description", "")
    has_market_context = any(word in text for word in STOCK_DECLINE_CONTEXT_WORDS)
    has_decline_signal = any(word in text for word in STOCK_DECLINE_WORDS)
    return has_market_context and has_decline_signal


def is_settlement_support_caution_article(article: dict) -> bool:
    if not is_own_article(article):
        return False
    text = article.get("title", "") + " " + article.get("description", "")
    if is_sales_conduct_article(article):
        return False
    has_context = any(word in text for word in SETTLEMENT_SUPPORT_CONTEXT_WORDS)
    has_severe_signal = any(word in text for word in SETTLEMENT_SUPPORT_SEVERE_WORDS)
    if not has_context or has_severe_signal:
        return False

    title = article.get("title", "")
    own_in_title = any(name in title for name in OWN_NAMES)
    own_list_mention = bool(re.search(r"[△,·]\s*인카금융서비스|\b인카금융서비스\(\d+억", text))
    industry_title = any(word in title for word in ("GA들", "초대형 GA", "GA ", "1200% 룰", "정착지원금"))
    return (not own_in_title and (own_list_mention or industry_title)) or (
        own_in_title and any(word in text for word in ("공시", "지급 규모", "순이다", "전년 동기"))
    )


def is_settlement_support_list_article(article: dict) -> bool:
    text = article.get("title", "") + " " + article.get("description", "")
    if is_sales_conduct_article(article):
        return False
    has_context = any(word in text for word in SETTLEMENT_SUPPORT_CONTEXT_WORDS)
    has_severe_signal = any(word in text for word in SETTLEMENT_SUPPORT_SEVERE_WORDS)
    if not has_context or has_severe_signal:
        return False

    title = article.get("title", "")
    own_in_title = any(name in title for name in OWN_NAMES)
    own_list_mention = bool(re.search(r"[△,·]\s*인카금융서비스|\b인카금융서비스\(\d+억", text))
    industry_title = any(word in title for word in ("GA들", "초대형 GA", "GA ", "GA설계사", "1200% 룰", "1200%룰", "정착지원금"))
    return not own_in_title and (own_list_mention or industry_title)


def cluster_articles(articles: list[dict], threshold: float = 0.62) -> list[dict]:
    used: set[int] = set()
    representatives = []

    for i, article in enumerate(articles):
        if i in used:
            continue
        cluster = [article]
        used.add(i)
        title = normalize_title(article.get("title", ""))

        for j in range(i + 1, len(articles)):
            if j in used:
                continue
            if not can_cluster_articles(article, articles[j]):
                continue
            other_title = normalize_title(articles[j].get("title", ""))
            if difflib.SequenceMatcher(None, title, other_title).ratio() >= threshold:
                cluster.append(articles[j])
                used.add(j)

        representative = max(cluster, key=lambda item: item.get("_score", 0))
        representative["_cluster_size"] = len(cluster)
        representatives.append(representative)

    return representatives


def can_cluster_articles(article: dict, other: dict) -> bool:
    own_sanction_a = is_own_supervisory_sanction_article(article)
    own_sanction_b = is_own_supervisory_sanction_article(other)
    if own_sanction_a or own_sanction_b:
        return own_sanction_a and own_sanction_b
    return True


def normalize_title(title: str) -> str:
    cleaned = re.sub(r"\[[^\]]+\]|\([^)]+\)|[^\w가-힣]", "", title)
    return cleaned[:45]


def build_metrics(all_articles: list[dict], clustered: list[dict]) -> dict:
    category_count = Counter(a.get("_category", "other") for a in all_articles)
    tone_count = Counter(a.get("_tone", "neutral") for a in all_articles)
    analysis_cache_hits = sum(1 for a in all_articles if a.get("_analysis_cache_applied"))
    ai_context_reviews = sum(1 for a in all_articles if a.get("_ai_context_reviewed"))
    own_tone_count = Counter(
        a.get("_tone", "neutral")
        for a in all_articles
        if a.get("_category") == "own"
    )
    own_negative = sum(
        1 for a in all_articles
        if a.get("_category") == "own" and a.get("_tone") == "negative"
    )

    return {
        "total_collected": len(all_articles),
        "total_after_cluster": len(clustered),
        "by_category": {
            "own": category_count.get("own", 0),
            "regulation": category_count.get("regulation", 0),
            "competitor": category_count.get("competitor", 0),
            "industry": category_count.get("industry", 0),
            "sponsorship": category_count.get("sponsorship", 0),
            "other": category_count.get("other", 0),
        },
        "by_tone": {
            "negative": tone_count.get("negative", 0),
            "caution": tone_count.get("caution", 0),
            "positive": tone_count.get("positive", 0),
            "neutral": tone_count.get("neutral", 0),
        },
        "own_negative": own_negative,
        "own_total": category_count.get("own", 0),
        "sponsorship_total": category_count.get("sponsorship", 0),
        "own_by_tone": {
            "positive": own_tone_count.get("positive", 0),
            "caution": own_tone_count.get("caution", 0),
            "neutral": own_tone_count.get("neutral", 0),
            "negative": own_tone_count.get("negative", 0),
        },
        "risk_level": calculate_risk_level(own_negative),
        "analysis_cache_hits": analysis_cache_hits,
        "ai_context_reviews": ai_context_reviews,
        "ai_context_budget": ai_context_budget(),
        "classification_ruleset_version": classification_ruleset_version(),
    }


def calculate_risk_level(own_negative: int) -> str:
    if own_negative >= 3:
        return "HIGH"
    if own_negative >= 1:
        return "MEDIUM"
    return "LOW"


GENERIC_SUMMARY_PHRASES = [
    "키워드 기준으로 수집된 기사입니다",
    "키워드로 수집되었습니다",
    "키워드로 수집됐습니다",
    "기사 원문만 요약되었습니다",
    "기준 핵심만 요약했습니다",
    "당사 직접 언급 기사입니다",
    "당사 직접 언급 기사로 보고서와 리스크 점검 근거",
    "경쟁사 키워드 기준",
    "정책·규제 변화가 영업 환경",
    "직접 부정은 아니지만 시장 평가",
    "시장 평가, 투자 의견, 규제성 신호",
    "보험사·GA 시장 흐름",
    "업계 동향 기사로 분리",
    "분석 대상에서 제외한 노이즈성 기사",
    "홍보 활용 가능성을 검토",
    "소비자 피해, 제재, 사칭, 법적 분쟁",
    "경쟁사가 GA 브랜드평판 1위",
    "브랜드평판 순위 변화와 경쟁사 노출",
    "경쟁 보험사의 특약이 출시 이후",
    "상품 경쟁력과 보장 수요 흐름",
    "손해보험사 브랜드평판 순위 변화",
    "직접 리스크보다 경쟁사 브랜드 노출",
    "1200%룰 시행을 앞두고",
    "판매채널 관리 리스크",
    "주가 판단용으로는",
    "정책·감독 방향성",
    "정책·감독 이슈로 영업 환경",
    "보험 관련 사고·사기 이슈로 소비자 신뢰",
]


def build_quality_summary(article: dict) -> str:
    """Build a concise, non-generic summary for dashboard/report cards."""
    raw = article.get("_raw") if isinstance(article.get("_raw"), dict) else {}
    title = clean_summary_fragment(article.get("title", ""))
    body_source = (
        article.get("description")
        or raw.get("description")
        or raw.get("summary")
        or article.get("content")
        or raw.get("content")
        or article.get("summary")
    )
    body = "" if is_external_insurance_noise_article(article) else clean_summary_fragment(body_source)
    contextual = [
        sentence
        for sentence in build_contextual_summary_sentences(article)
        if not is_unsupported_own_reference(article, sentence)
    ]
    sentences = [
        sentence
        for sentence in split_quality_sentences(body)
        if (
            sentence != title
            and not is_generic_quality_sentence(sentence)
            and not is_broken_quality_sentence(sentence)
            and not is_unsupported_own_reference(article, sentence)
        )
    ]
    fallback = "" if is_unsupported_own_reference(article, title) else headline_based_summary(title)
    candidates = [*sentences, fallback] if sentences else [fallback, *contextual]
    lines = unique_quality_sentences(candidates)
    return " ".join(ensure_summary_sentence(sentence) for sentence in lines[:3])


def headline_based_summary(title: str) -> str:
    clean = clean_summary_fragment(title)
    if not clean:
        return ""
    return ensure_summary_sentence(clean)


def clean_summary_fragment(value: object) -> str:
    text = str(value or "")
    text = (
        text.replace("&nbsp;", " ")
        .replace("&amp;nbsp;", " ")
        .replace("&quot;", '"')
        .replace("&#39;", "'")
    )
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\[[^\]]+\s+[^\]]*(?:기자|reporter)\]\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"^[^\s]+ (?:기자|reporter)\s*=\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+", " ", text).strip()
    return text.rstrip(".!? …")


def split_quality_sentences(value: object) -> list[str]:
    text = clean_summary_fragment(value)
    if not text:
        return []
    normalized = re.sub(r"([.!?])\s+", r"\1|", text)
    normalized = re.sub(r"(습니다|했습니다|합니다|됩니다|됐습니다|있습니다|없습니다|다|요|니다|함|됨)\s+", r"\1.|", normalized)
    return [
        clean_summary_fragment(chunk)
        for chunk in normalized.split("|")
        if len(clean_summary_fragment(chunk)) >= 8
    ]


def ensure_summary_sentence(value: str) -> str:
    text = clean_summary_fragment(value)
    if not text:
        return ""
    if re.search(r"([.!?]|다|요|함|됨)$", text):
        return text
    return f"{text}."


def is_generic_quality_sentence(value: object) -> bool:
    text = clean_summary_fragment(value)
    if not text or len(text) < 8:
        return True
    return any(phrase in text for phrase in GENERIC_SUMMARY_PHRASES)


def is_bad_cached_summary(value: object) -> bool:
    text = clean_summary_fragment(value)
    if not text:
        return True
    if len(text) > 240:
        return True
    if text.endswith("...") or text.endswith("…"):
        return True
    return is_generic_quality_sentence(text) or is_broken_quality_sentence(text)


def unique_quality_sentences(lines: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for line in lines:
        clean = clean_summary_fragment(line)
        if not clean or is_generic_quality_sentence(clean) or is_broken_quality_sentence(clean):
            continue
        if clean in seen:
            continue
        seen.add(clean)
        result.append(clean)
    return result


def is_broken_quality_sentence(value: object) -> bool:
    text = clean_summary_fragment(value)
    if not text or len(text) > 150:
        return True
    return bool(re.search(r"(대폭|위해|통해|으로|로|및|또한|이어|했고|하며|밝혀|설명|전했|강조)$", text))


def build_contextual_summary_sentences(article: dict) -> list[str]:
    lines: list[str] = []
    if is_competitor_brand_reputation_against_own(article):
        lines.append("경쟁사가 GA 브랜드평판 1위로 소개되고 인카금융서비스는 후순위 경쟁사로 언급된 평판 기사입니다")
        lines.append("인카 중심 성과 보도가 아니라 브랜드평판 순위 변화와 경쟁사 노출 흐름을 확인할 기사입니다")
    elif is_stock_volatility_article(article):
        lines.append("인카금융서비스 주가가 장중 급등해 변동성완화장치가 발동된 단기 시장 신호입니다")
        lines.append("직접 경영 이슈보다 거래량과 주가 변동성 관찰이 필요한 주가성 기사입니다")
    elif is_sales_conduct_article(article):
        lines.append("1200%룰 시행을 앞두고 설계사 영입 경쟁과 판매수수료 운영 부담이 함께 거론됐습니다")
        lines.append("소비자 피해, 불완전판매, 종신보험 판매 관행처럼 판매채널 관리 리스크를 확인해야 하는 기사입니다")
    elif is_own_consulting_profile_article(article):
        lines.append("인카금융서비스 Having사업단의 맞춤형 온라인 금융 컨설팅 사례를 소개한 인터뷰성 보도입니다")
        lines.append("보장성 보험을 노후 준비와 연결한 영업·컨설팅 메시지가 중심입니다")
    elif is_stock_disclosure_article(article):
        lines.append("인카금융서비스의 자사주, 배당 등 공시성 항목이 주식시장 주요공시 목록에 포함됐습니다")
        lines.append("주가 판단용으로는 공시 내용과 기준일, 규모를 별도 확인해야 하는 기사입니다")
    elif is_competitor_product_performance_article(article):
        lines.append("경쟁 보험사의 특약이 출시 이후 누적 가입 성과를 기록한 상품 반응 기사입니다")
        lines.append("상품 경쟁력과 보장 수요 흐름을 확인할 수 있는 경쟁사 동향으로 봅니다")
    elif is_brand_reputation_article(article):
        lines.append("손해보험사 브랜드평판 순위 변화와 소비자 인식 흐름을 다룬 기사입니다")
        lines.append("직접 리스크보다 경쟁사 브랜드 노출과 평판 추이를 관찰하는 자료로 봅니다")
    elif is_preventive_security_article(article):
        if is_own_article(article):
            lines.append("인카금융서비스가 포함된 GA의 금융보안원 가입 확대 내용입니다")
        lines.append("핵심은 해킹 사고 보도가 아니라 보안 점검과 피해 예방 체계 확대입니다")
    elif is_investment_downgrade_article(article):
        lines.append("증권가 투자의견이나 목표가 조정 등 시장 평가 변화가 기사 핵심입니다")
    elif is_settlement_support_caution_article(article):
        lines.append("GA별 정착지원금 지급 규모와 순위를 비교한 공시성 기사입니다")
    elif is_insurance_loss_context_article(article):
        lines.append("실손보험 계약, 손해율, 적자폭 변화가 중심인 보험업계 지표 기사입니다")
    return lines


def article_summary_text(article: dict) -> str:
    """Text for contextual classification.

    Use original article material only. Generated summaries can contain
    rule-based context from a different article cluster, so using them here can
    create a feedback loop where a product article becomes a policy article.
    """
    raw = article.get("raw") if isinstance(article.get("raw"), dict) else {}
    description = (
        article.get("description")
        or raw.get("description")
        or ""
    )
    body = (
        article.get("content")
        or article.get("body")
        or raw.get("content")
        or raw.get("body")
        or ""
    )
    # Google RSS repeats the headline followed by two non-breaking spaces
    # and the outlet. A publisher named 보험OO isn't evidence of insurance.
    title = source_headline(article)
    source = str(article.get("source") or "").strip()
    if source and description:
        excerpt = str(description).rstrip()
        if excerpt.endswith(source):
            prefix = excerpt[:-len(source)]
            if prefix.endswith((" - ", "&nbsp;&nbsp;", "\xa0\xa0")):
                description = prefix.removesuffix(" - ").removesuffix("&nbsp;&nbsp;").rstrip()
    return f"{title} {description} {body}"


def is_sales_conduct_article(article: dict) -> bool:
    text = article_summary_text(article)
    has_sales_risk = bool(re.search(r"불완전판매|소비자 피해|소비자보호|생보협회|손보협회|설계사 쟁탈전|쟁탈전|판매채널|보험업계 긴장|해소가 관건", text, re.I))
    has_product_sales_risk = bool(re.search(r"종신보험", text, re.I) and re.search(r"불완전판매|판매\s*관행|판매채널|해소가 관건|소비자\s*피해", text, re.I))
    return (has_sales_risk or has_product_sales_risk) and bool(
        re.search(r"GA|보험|설계사|생보|손보|협회|대리점", text, re.I)
    )


def is_stock_volatility_article(article: dict) -> bool:
    text = article_summary_text(article)
    return bool(re.search(r"VI 발동|변동성완화장치|주가 급등|주가 급락|\+\d+(?:\.\d+)?%|-\d+(?:\.\d+)?%", text, re.I)) and bool(
        re.search(r"인카금융|주가|조선비즈|Chosunbiz|증시|코스닥", text, re.I)
    )


def is_own_consulting_profile_article(article: dict) -> bool:
    text = article_summary_text(article)
    return bool(re.search(r"Having사업단|이화정|맞춤형 온라인 금융 컨설팅|온라인 금융 컨설팅|노후", text, re.I)) and bool(
        re.search(r"인카금융|금융 컨설팅|사업단", text, re.I)
    )


def is_stock_disclosure_article(article: dict) -> bool:
    text = article_summary_text(article)
    return bool(re.search(r"주식시장 주요공시|주요공시|자사주|현금배당|중간배당|공시", text, re.I)) and bool(
        re.search(r"인카금융|주식시장|공시|자사주|배당", text, re.I)
    )


def is_competitor_product_performance_article(article: dict) -> bool:
    text = article_summary_text(article)
    return bool(re.search(r"누적 가입|가입\s*\d|돌파|특약|출시|판매", text, re.I)) and bool(
        re.search(r"DB손해보험|KB손해보험|삼성화재|현대해상|한화생명|교보생명|보험", text, re.I)
    )


def is_brand_reputation_article(article: dict) -> bool:
    text = article_summary_text(article)
    return bool(re.search(r"브랜드평판|평판 판도|소비자 평판|브랜드 경쟁", text, re.I)) and bool(
        re.search(r"보험|손해보험|생명보험|금융", text, re.I)
    )


def is_competitor_brand_reputation_against_own(article: dict) -> bool:
    if is_own_brand_reputation_leader_article(article):
        return False
    text = article_summary_text(article)
    if not re.search(r"브랜드평판|평판\s*랭킹|평판\s*순위", text, re.I):
        return False
    if not any(name in text for name in OWN_NAMES):
        return False
    competitor_names = r"한화생명금융서비스|에이플러스에셋|피플라이프|지에이코리아|글로벌금융판매|메가금융서비스|리치앤코|한국보험금융|프라임에셋"
    competitor_first = re.search(
        rf"(?:({competitor_names})[^.。!?]{{0,45}}(?:1위|선두|탈환)|(?:1위|선두|탈환)[^.。!?]{{0,45}}({competitor_names}))",
        text,
        re.I,
    )
    own_first = re.search(
        r"인카금융(?:서비스)?\s*(?:가|은|는|,)?\s*(?:GA|독립 보험대리점|보험대리점|브랜드평판)?\s*(?:1위|선두|최고|최상위)",
        text,
    )
    if own_first and not competitor_first:
        return False
    own_follow = re.search(r"(?:인카금융(?:서비스)?[^.。!?]{0,45}(?:2위|뒤이어|초박빙|추격)|(?:2위|뒤이어|초박빙|추격)[^.。!?]{0,45}인카금융(?:서비스)?)", text)
    return bool(competitor_first and (own_follow or contains_own_name(text)))


def is_insurance_loss_context_article(article: dict) -> bool:
    text = article.get("title", "") + " " + article.get("description", "")
    return bool(re.search(r"실손|손해율|적자폭|보험 민원|민원", text)) and bool(re.search(r"보험|손보|생보|계약", text))
