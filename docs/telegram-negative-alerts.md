# 당사 부정기사 텔레그램 알림

기존 10분 감시가 당사 직접 부정으로 판정하고 재노출 검사를 통과한 기사만 보냅니다. Slack과 텔레그램은 같은 감시 결과를 사용하지만 발송 대상과 성공 이력은 별개입니다. 텔레그램으로 정기보고서, 주의·중립 기사, 내부 대응 초안이나 과거 수동 복구분은 보내지 않습니다.

## 최초 설정

1. 텔레그램 [공식 BotFather](https://t.me/BotFather)에서 `/newbot`을 보냅니다. 표시 이름과 `bot`으로 끝나는 고유 사용자 이름을 정합니다. 새 봇 전용 토큰을 안전하게 보관하세요. 토큰은 채팅, 브라우저 주소창, 명령줄에 넣지 마세요.
2. [GitHub 시크릿 등록](https://github.com/incarmarketing/news-monitor/settings/secrets/actions/new)에서 `TELEGRAM_BOT_TOKEN`에 BotFather 토큰을 등록합니다. 이미 등록했다면 다시 입력하지 않습니다.
3. 그룹 수신은 원하는 비공개 그룹에 만든 봇을 초대한 후 그 방에 `/chatid@실제봇사용자이름`을 보냅니다. 그룹 관리자 권한은 필요하지 않습니다. 개인 수신은 만든 봇과의 대화에서 Start를 누른 후 `/chatid`를 보냅니다.
4. 30분 안에 [Telegram Chat ID](https://github.com/incarmarketing/news-monitor/actions/workflows/telegram-chat-id.yml)에서 **Run workflow**를 누르고 main에서 group(그룹) 또는 private(개인)을 선택해 실행합니다. 명령만 보내면 자동으로 답하지 않습니다. 선택한 종류에서 한 대화방만 확인될 때 그 방의 마지막 명령에만 답장합니다. 그룹 구성원도 ID를 볼 수 있으며 GitHub 로그에는 ID가 표시되지 않습니다.
5. 답장의 **대화방 ID 복사** 버튼으로 숫자(음수면 앞의 - 포함)를 복사해 [새 시크릿](https://github.com/incarmarketing/news-monitor/settings/secrets/actions/new) `TELEGRAM_CHAT_ID`에 등록합니다. Slack 설정은 수정하지 않습니다.

GitHub에서 확인할 수 없는 경우에만 Windows [수신처 확인 도구](../tools/telegram_setup.cmd)를 사용합니다. Python 3이 필요하며 숨김 입력창에 토큰을 입력하고 안내를 따릅니다.

두 값이 모두 등록된 이후 시작하는 감시부터 적용됩니다. 별도로 PC를 켜 둘 필요가 없습니다. 처음에는 현재 감시 범위(기본 최대 24시간) 안에 있고 텔레그램 발송 이력이 없는 기사도 수신할 수 있습니다. 설정을 중단하려면 두 시크릿만 삭제하세요.

## 운영 확인

- [Negative Article Watch](https://github.com/incarmarketing/news-monitor/actions/workflows/negative-watch.yml)의 **Deliver Telegram negative alerts**에서 확인합니다. 후보가 없는 경우 이 단계는 건너뜁니다. 전송 시각은 한국시간이며 기사 원문 링크가 유효할 때만 원문 버튼을 표시합니다.
- 수집·판정은 공유합니다. Slack 발송이 실패해도 후보 전달이 끝났다면 텔레그램 단계를 실행합니다. 공통 수집 실패나 작업 취소는 양쪽 모두에 영향을 줄 수 있습니다.
- `notification_sends`에서 `channel=telegram`, `message_type=negative_alert`만 확인합니다. 알림 토큰, 대화방 ID, API 원본 응답은 기록하지 않습니다. 다른 대화방으로 변경해도 성공한 기사를 재발송하지 않습니다.
- 연결 시간 초과나 명시적 일시 거절(429, 5xx)은 다음 감시에서도 같은 기사가 발송 대상일 때 한 번만 재시도합니다. `unknown` 또는 오래 남은 `pending`은 실제 수신을 확인하기 전까지 자동으로 재발송하지 않습니다.
- 401은 토큰, 400·403은 대화방 ID, 봇 참여 여부 및 전송 권한을 우선 확인하세요. 실제 경보를 다시 실행하지 말고 위의 ID 확인 답장으로 연결을 확인하세요.
