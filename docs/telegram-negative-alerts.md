# 텔레그램 부정기사 알림과 일일 언론 동향

10분 감시의 당사 직접 부정기사 경보와 정기보고서는 텔레그램으로만 보냅니다. 2026-12-11 전환 이전 Slack 원장은 보존하지만 현재 발송 여부와 홈 운영 현황에는 사용하지 않습니다.

## 정기보고서

- 매일 08·13·18시 회차의 공개 페이지 표식을 확인한 다음 신문형 이미지와 보고서·모니터링 버튼을 보냅니다. 이미지를 생성하지 못하면 텍스트와 버튼으로 대체합니다.
- 주간·월간 발송 회차에는 해당 보고서 링크를 보냅니다. 미리보기와 보관 전용 작업은 발송하지 않습니다. 기존 외부 스케줄러의 `send_slack` 입력은 호환을 위해 유지하되 Slack 웹후크를 호출하지 않습니다.
- 당일 미발송분은 [Telegram Daily Report](https://github.com/incarmarketing/news-monitor/actions/workflows/telegram-daily.yml)에서 main을 선택하고 발행본 ID(예: 2026-12-11-08)를 지정합니다.
- 발송 원장은 notification_sends의 channel=telegram, message_type=daily_report입니다. 회차별로 한 번만 예약합니다.
- **명확한 일시 오류**(연결 실패·연결 전 시간 초과·429·5xx 응답)는 같은 실행에서 10초, 30초 뒤 최대 2번 더 보냅니다. 그래도 실패하면 기록을 재시도 가능 상태로 남겨 다음 예약 복구가 이어서 보냅니다.
- **결과가 불분명한 경우**(응답 대기 초과, 응답 도중 연결 끊김, 텔레그램 응답이 JSON이 아님 등)는 이미 보였을 수 있어 자동으로 다시 보내지 않습니다(`unknown`, 보류). 이때 GitHub 실행은 실패로 표시되고, 예약 복구는 이 회차를 더 요청하지 않으며, 정시 20분 뒤부터 헬스 감시가 미발송으로 알립니다.
- 실패 사유는 종류별로 남습니다(예: `delivery_unconfirmed:read_timeout`, `delivery_unconfirmed:http_502_not_json`, `retry:api_502`). 같은 회차를 나중에 성공시켜도 이전 시도는 `provider_response.attempts`에 그대로 남습니다.

### 보류된 회차 재발송 (운영자)

1. 텔레그램 그룹에서 해당 회차가 정말 오지 않았는지 확인합니다. 왔다면 아무것도 하지 않습니다.
2. [Telegram Daily Report](https://github.com/incarmarketing/news-monitor/actions/workflows/telegram-daily.yml) → Run workflow → main, 발행본 ID(예: 2026-12-14-18)를 넣고 **confirmed_missing**을 체크합니다.
3. 보류 기록 1건만 풀려 한 번 보냅니다. 이미 성공한 회차는 건드리지 않으며, 누가 언제 풀었는지 이력에 남습니다. 다시 불분명하면 또 보류되므로 같은 확인부터 반복합니다.

## 최초 설정

1. 텔레그램 [공식 BotFather](https://t.me/BotFather)에서 `/newbot`을 보냅니다. 표시 이름과 `bot`으로 끝나는 고유 사용자 이름을 정합니다. 새 봇 전용 토큰을 안전하게 보관하세요. 토큰은 채팅, 브라우저 주소창, 명령줄에 넣지 마세요.
2. [GitHub 시크릿 등록](https://github.com/incarmarketing/news-monitor/settings/secrets/actions/new)에서 `TELEGRAM_BOT_TOKEN`에 BotFather 토큰을 등록합니다. 이미 등록했다면 다시 입력하지 않습니다.
3. 그룹 수신은 원하는 비공개 그룹에 만든 봇을 초대한 후 그 방에 `/chatid@실제봇사용자이름`을 보냅니다. 그룹 관리자 권한은 필요하지 않습니다. 개인 수신은 만든 봇과의 대화에서 Start를 누른 후 `/chatid`를 보냅니다.
4. 30분 안에 [Telegram Chat ID](https://github.com/incarmarketing/news-monitor/actions/workflows/telegram-chat-id.yml)에서 **Run workflow**를 누르고 main에서 group(그룹) 또는 private(개인)을 선택해 실행합니다. 명령만 보내면 자동으로 답하지 않습니다. 선택한 종류에서 한 대화방만 확인될 때 그 방의 마지막 명령에만 답장합니다. 그룹 구성원도 ID를 볼 수 있으며 GitHub 로그에는 ID가 표시되지 않습니다.
5. 답장의 **대화방 ID 복사** 버튼으로 숫자(음수면 앞의 - 포함)를 복사해 [새 시크릿](https://github.com/incarmarketing/news-monitor/settings/secrets/actions/new) `TELEGRAM_CHAT_ID`에 등록합니다.

GitHub에서 확인할 수 없는 경우에만 Windows [수신처 확인 도구](../tools/telegram_setup.cmd)를 사용합니다. Python 3이 필요하며 숨김 입력창에 토큰을 입력하고 안내를 따릅니다.

두 값이 모두 등록된 이후 시작하는 감시부터 적용됩니다. 별도로 PC를 켜 둘 필요가 없습니다. 처음에는 현재 감시 범위(기본 최대 24시간) 안에 있고 텔레그램 발송 이력이 없는 기사도 수신할 수 있습니다. 설정을 중단하려면 두 시크릿만 삭제하세요.

## 운영 확인

- [Negative Article Watch](https://github.com/incarmarketing/news-monitor/actions/workflows/negative-watch.yml)의 **Deliver Telegram negative alerts**에서 확인합니다. 후보가 없는 경우 이 단계는 건너뜁니다. 전송 시각은 한국시간이며 기사 원문 링크가 유효할 때만 원문 버튼을 표시합니다.
- 수집·판정 성공과 메시지 발송 성공은 별개입니다. 홈의 ‘발송완료’는 텔레그램 성공 기록이 있는 회차에만 표시합니다.
- 부정 경보는 `notification_sends`에서 `channel=telegram`, `message_type=negative_alert`만 확인합니다. 알림 토큰, 대화방 ID, API 원본 응답은 기록하지 않습니다. 다른 대화방으로 변경해도 성공한 기사를 재발송하지 않습니다.
- 연결 실패·연결 시간 초과나 명시적 일시 거절(429, 5xx)은 다음 감시에서도 같은 기사가 발송 대상일 때 한 번만 재시도합니다. `unknown` 또는 오래 남은 `pending`은 실제 수신을 확인하기 전까지 자동으로 재발송하지 않습니다.
- 401은 토큰, 400·403은 대화방 ID, 봇 참여 여부 및 전송 권한을 우선 확인하세요. 실제 경보를 다시 실행하지 말고 위의 ID 확인 답장으로 연결을 확인하세요.
