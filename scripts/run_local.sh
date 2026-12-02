#!/bin/bash
# 로컬 러너: 최신 상태로 pull → 브리핑(기술·비즈니스, 코인)마다 생성 → 커밋·push → 발송
# launchd 가 15분마다 부릅니다 (scripts/install_launchd.sh). 직접 실행해도 됩니다.
#   bash scripts/run_local.sh              # 지금 시각의 회차로 전부 실행
#   bash scripts/run_local.sh --no-notify  # main.py 옵션 그대로 전달
#
# 예약 실행(launchd 가 BRIEF_SCHEDULED=1 로 부름): 회차는 config 의 brief.schedule.
# 돌 차례인 회차가 있고(src/schedule.py) 인터넷이 될 때만 그 브리핑을 실행한다. 덮개를 닫은 Mac 이
# 잠깐 깨는 '다크 웨이크'에는 네트워크가 없어, 네트워크가 잡힐 때(보통 Mac 을 연 직후)로 미룬다.
#
# 전체를 함수로 감싸 bash 가 실행 전에 끝까지 읽어 두게 한다. git pull 이 실행 중에 이 파일을
# 바꿔도 뒤섞여 실행되지 않고, pull 뒤에는 새 버전으로 다시 시작한다.
set -uo pipefail

online() {
  # 10초 간격으로 최대 $1번 확인. sleep 은 잠자기 동안 멈추므로 '깨어 있는 시간'으로 센다:
  # 다크 웨이크에서 시작해 잠들어도 기다리던 중이면, Mac 을 여는 순간 이어서 확인하고 바로 실행한다
  local i
  for (( i = 1; i <= $1; i++ )); do
    curl -fsS -o /dev/null --max-time 10 https://github.com 2>/dev/null && return 0
    (( i < $1 )) && sleep 10
  done
  return 1
}

run() {
  export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:${PATH:-}"
  export LANG="${LANG:-ko_KR.UTF-8}"
  local repo py scheduled=""
  repo="$(cd "$(dirname "$0")/.." && pwd)"
  cd "$repo" || exit 1
  py="$repo/.venv/bin/python"
  [ -x "$py" ] || py="$(command -v python3)"
  # 브리핑마다 설정 파일 하나: 기술·비즈니스 → 코인 순서
  local configs=(config/sources.yaml config/crypto.yaml)
  [ -n "${BRIEF_SCHEDULED:-}${BRIEF_AT:-}" ] && scheduled=1

  if [ -z "${BRIEF_PULLED:-}" ]; then
    if [ -n "$scheduled" ] && [ -z "$("$py" src/schedule.py due "${configs[@]}")" ]; then
      exit 0
    fi
    if ! online 12; then
      echo "$(date '+%F %T') 인터넷 연결이 없어 건너뜁니다${scheduled:+ — 15분 뒤 다시 시도}"
      exit 0
    fi
    echo "===== $(date '+%F %T') 브리핑 시작 ====="
    git pull --rebase --autostash -q || echo "⚠️ git pull 실패 — 로컬 상태로 진행합니다"
    BRIEF_PULLED=1 exec /bin/bash "$repo/scripts/run_local.sh" "$@"
  fi

  # 동시 실행 방지 (수동 실행과 예약 실행이 겹칠 때)
  LOCK="$repo/.run.lock"
  if ! mkdir "$LOCK" 2>/dev/null; then
    echo "이미 실행 중입니다 ($LOCK). 이전 실행이 비정상 종료됐다면 이 폴더를 지우세요."
    exit 1
  fi
  trap 'rmdir "$LOCK"' EXIT
  # 실행 중에는 잠자기 방지 (이 셸이 끝나면 함께 풀림)
  command -v caffeinate >/dev/null && caffeinate -i -w $$ &

  # 실행할 것: 예약이면 돌 차례인 '설정파일 회차'만 (pull 뒤 설정으로 다시 판단), 직접 실행이면 전부
  local jobs status=0 cfg slot
  if [ -n "$scheduled" ]; then
    jobs="$("$py" src/schedule.py due "${configs[@]}")"
  else
    jobs="$(printf '%s\n' "${configs[@]}")"
  fi
  # 하나가 실패해도 다음 것은 돈다. main.py 가 이 목록(stdin)을 읽지 않게 /dev/null 을 준다
  while read -r cfg slot; do
    [ -f "$cfg" ] || continue
    "$py" src/main.py --config "$cfg" ${slot:+--slot "$slot"} --publish "$@" < /dev/null || status=1
  done <<< "$jobs"

  # main.py 가 못 올린 것이 있으면 마저 커밋·push (curated/ 의 작성 중인 노트는 건드리지 않음)
  local p
  for p in vault/raw state docs; do [ -e "$p" ] && git add "$p"; done
  if ! git diff --cached --quiet; then
    git commit -q -m "briefing: $(date '+%F %H:%M')" && echo "커밋 완료"
  fi
  if [ -n "$(git log --oneline '@{u}..' 2>/dev/null)" ]; then
    git push -q && echo "push 완료" || echo "⚠️ git push 실패 — 다음 실행 때 함께 올라갑니다"
  fi

  echo "===== $(date '+%F %T') 종료 (exit $status) ====="
  exit $status
}

run "$@"
