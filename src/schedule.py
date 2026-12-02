"""하루 여러 번 도는 브리핑의 회차(예: 07:00 · 13:00 · 21:00)를 다룬다.

회차 목록은 config 의 brief.schedule (KST). launchd 가 15분마다 run_local.sh 를 부르면 여기서
'지금 돌 차례인 회차'를 고른다: 오늘 지난 회차 중 가장 늦은 것이 아직 안 돌았으면 그 회차.
잠자기로 여러 회차를 놓쳤어도 몰아서 보내지 않고 가장 최근 회차 하나만 보낸다.

  python src/schedule.py due config/sources.yaml config/crypto.yaml    # 돌 차례인 것만 '설정파일 회차' 한 줄씩
  python src/schedule.py first config/sources.yaml config/crypto.yaml  # 가장 이른 회차 (자동 깨우기 안내용)
  python src/schedule.py list config/sources.yaml config/crypto.yaml   # 브리핑별 회차 목록

무거운 모듈을 불러오지 않는다 (15분마다 불리므로).
"""

from __future__ import annotations

import json
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import yaml

KST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parent.parent
STATE_FILE = ROOT / ".run-done.json"  # 브리핑 이름 → 마지막으로 시작한 회차 'YYYY-MM-DD HH:MM' (git 에 올리지 않음)
LEGACY_FILE = ROOT / ".run.done"  # 예전 형식: 하루 한 번 돈 날짜
DEFAULT_SCHEDULE = ["07:00"]
_SLOT_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def parse_slot(value: object) -> str:
    if isinstance(value, int) and not isinstance(value, bool):
        value = f"{value // 60:02d}:{value % 60:02d}"  # YAML 1.1 은 따옴표 없는 13:00 을 60진수 780 으로 읽는다
    text = str(value).strip()
    if re.fullmatch(r"\d:\d\d", text):
        text = "0" + text
    if not _SLOT_RE.match(text):
        raise ValueError(f"회차는 'HH:MM' 형식이어야 합니다: {value!r}")
    return text


def parse_schedule(config: dict) -> list[str]:
    raw = (config.get("brief") or {}).get("schedule") or DEFAULT_SCHEDULE
    if not isinstance(raw, list):
        raw = [raw]
    return sorted({parse_slot(v) for v in raw})


def _hm(now: datetime) -> str:
    return now.astimezone(KST).strftime("%H:%M")


def current_slot(slots: list[str], now: datetime) -> str:
    """지금 시각의 회차: 오늘 지난 회차 중 가장 늦은 것. 첫 회차 전이면 첫 회차 (그 회차를 미리 돈 것으로 친다)."""
    passed = [s for s in slots if s <= _hm(now)]
    return passed[-1] if passed else slots[0]


def due_slot(slots: list[str], now: datetime, last: str) -> str | None:
    """돌 차례인 회차. 오늘 지난 회차가 없거나 가장 최근 회차를 이미 돌았으면 None."""
    passed = [s for s in slots if s <= _hm(now)]
    if not passed:
        return None
    return None if last >= stamp(now.astimezone(KST).date(), passed[-1]) else passed[-1]


def stamp(day: date, slot: str) -> str:
    return f"{day.isoformat()} {slot}"


def _key(name: str) -> str:
    return name or "default"


def _load(state_file: Path) -> dict:
    try:
        data = json.loads(state_file.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def last_done(name: str, slots: list[str], state_file: Path = STATE_FILE) -> str:
    if value := _load(state_file).get(_key(name)):
        return str(value)
    try:  # 예전 형식이면 그날 첫 회차를 돈 것으로 본다
        legacy = (state_file.parent / LEGACY_FILE.name).read_text(encoding="utf-8").strip()
    except OSError:
        return ""
    return stamp(date.fromisoformat(legacy), slots[0]) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", legacy) else ""


def mark_done(name: str, day: date, slot: str, state_file: Path = STATE_FILE) -> None:
    data = _load(state_file)
    # 앞 회차를 다시 돌려도 기록이 뒤로 가지 않게 (뒤로 가면 이미 보낸 회차가 또 돈다)
    data[_key(name)] = max(stamp(day, slot), str(data.get(_key(name), "")))
    state_file.write_text(json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[0] not in ("due", "first", "list"):
        print(__doc__, file=sys.stderr)
        return 2
    now = datetime.now(KST)
    firsts = []
    for path in argv[1:]:
        config = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        brief = config.get("brief") or {}
        slots = parse_schedule(config)
        if argv[0] == "list":
            off = " (꺼짐)" if brief.get("enabled") is False else ""
            print(f"  - {brief.get('title') or '모닝 브리핑'}: {' · '.join(slots)}{off}")
        if brief.get("enabled") is False:
            continue
        firsts.append(slots[0])
        if argv[0] == "due" and (slot := due_slot(slots, now, last_done(str(brief.get("name") or "").strip(), slots))):
            print(path, slot)
    if argv[0] == "first" and firsts:
        print(min(firsts))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
