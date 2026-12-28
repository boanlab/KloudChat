"""Perf verdicts from recent samples: issue, series/window, suggestion; thresholds from perf_* settings."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from app.services.perf.store import Key

Points = list[tuple[datetime, float]]

#: series read by the rules
NAMES = (
    "cpu_cores",
    "mem_limit_percent",
    "mem_percent",
    "disk_used_percent",
    "calls",
    "errors",
)

LEVELS = {"info": 0, "ok": 0, "warn": 1, "critical": 2}


@dataclass(frozen=True)
class Thresholds:
    api_cpu_max: float = 80
    mem_max: float = 90
    disk_warn: float = 85
    disk_critical: float = 95
    error_rate_max: float = 5
    # Below this many calls an error rate is too noisy to judge (status and tiles alike).
    error_min_calls: int = 20
    sustain_min: int = 10
    api_cpu_sustain_min: int = 15


@dataclass
class Verdict:
    level: str
    code: str
    title: str
    detail: str
    action: str
    evidence: list[dict] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "level": self.level,
            "code": self.code,
            "title": self.title,
            "detail": self.detail,
            "action": self.action,
            "evidence": self.evidence,
        }


def _within(points: Points, now: datetime, minutes: int) -> Points:
    since = now - timedelta(minutes=minutes)
    return [(t, v) for t, v in points if t >= since]


def sustained(points: Points, now: datetime, minutes: int, over: float) -> bool:
    """Half the window sampled and 80% of samples ≥ over."""
    window = _within(points, now, minutes)
    if len(window) < max(3, minutes // 2):
        return False
    return sum(1 for _, v in window if v >= over) >= 0.8 * len(window)


def _evidence(
    key: Key, points: Points, now: datetime, minutes: int, threshold: float | None
) -> dict:
    window = _within(points, now, minutes)
    values = [v for _, v in window]
    return {
        "source": key[0],
        "name": key[1],
        "subject": key[2],
        "windowMin": minutes,
        "threshold": threshold,
        "latest": values[-1] if values else None,
        "peak": max(values) if values else None,
        "points": [[int(t.timestamp() * 1000), round(v, 4)] for t, v in window],
    }


def _fmt(value: float | None, digits: int = 1) -> str:
    if value is None:
        return "-"
    return f"{value:,.{digits}f}".rstrip("0").rstrip(".") if digits else f"{value:,.0f}"


def evaluate(
    series: dict[Key, Points], now: datetime, th: Thresholds, last_sample: datetime | None
) -> list[Verdict]:
    out: list[Verdict] = []
    win = th.sustain_min

    if last_sample is None or now - last_sample > timedelta(minutes=5):
        out.append(
            Verdict(
                "warn",
                "collector_stalled",
                "수집이 멈췄습니다",
                "최근 5분 동안 새 표본이 없습니다."
                if last_sample
                else "아직 수집한 표본이 없습니다.",
                "api 컨테이너 로그에서 perf 수집기 오류를 확인하세요. 처음 켠 직후라면 몇 분 뒤 다시 보세요.",
            )
        )

    for key, points in series.items():
        source, name, subject = key
        if (
            source == "container"
            and name == "cpu_cores"
            and subject.startswith("api")
            and "다른 인스턴스" not in subject
        ):
            minutes = th.api_cpu_sustain_min
            if sustained(points, now, minutes, th.api_cpu_max / 100):
                out.append(
                    Verdict(
                        "critical" if sustained(points, now, minutes, 0.95) else "warn",
                        "api_cpu",
                        f"API 복제본 추가 검토 — {subject}",
                        f"이 복제본이 {minutes}분 동안 CPU 한 코어의 {_fmt(th.api_cpu_max, 0)}% 이상을 썼습니다 "
                        "(api 프로세스는 코어 하나로 요청을 처리합니다).",
                        "KCHAT_API_REPLICAS를 하나 늘리고 docker compose up -d로 복제본을 추가하세요. "
                        "DB 연결 수(복제본 × (DB_POOL_SIZE + DB_MAX_OVERFLOW))가 Postgres max_connections 안인지도 확인하세요.",
                        [_evidence(key, points, now, minutes, th.api_cpu_max / 100)],
                    )
                )
        elif source == "host" and name == "mem_percent" and sustained(points, now, win, th.mem_max):
            out.append(
                Verdict(
                    "critical",
                    "host_memory",
                    "호스트 메모리 부족",
                    f"호스트 메모리 사용률이 {win}분 동안 {_fmt(th.mem_max, 0)}% 이상입니다.",
                    "메모리를 많이 쓰는 컨테이너(아래 표)를 확인하고, 줄일 수 없다면 메모리 증설이나 서비스 분리를 검토하세요.",
                    [_evidence(key, points, now, win, th.mem_max)],
                )
            )
        elif (
            source == "container"
            and name == "mem_limit_percent"
            and sustained(points, now, win, th.mem_max)
        ):
            out.append(
                Verdict(
                    "warn",
                    "container_memory",
                    f"메모리 한도 근접 — {subject}",
                    f"한도의 {_fmt(th.mem_max, 0)}% 이상을 {win}분 동안 썼습니다. 넘으면 컨테이너가 강제 종료됩니다.",
                    "mem_limit을 올리거나 동시 작업 수를 줄이세요.",
                    [_evidence(key, points, now, win, th.mem_max)],
                )
            )
        elif source == "host" and name == "disk_used_percent" and points:
            used = points[-1][1]
            if used >= th.disk_warn:
                out.append(
                    Verdict(
                        "critical" if used >= th.disk_critical else "warn",
                        "disk_full",
                        f"디스크 공간 부족 — {subject}",
                        f"사용률 {_fmt(used)}% (주의 {_fmt(th.disk_warn, 0)}%, 위험 {_fmt(th.disk_critical, 0)}%).",
                        "사용량 화면의 저장 공간 정리, 오래된 도커 이미지·빌드 캐시 정리(docker system prune), 디스크 증설을 검토하세요.",
                        [_evidence(key, points, now, 60, th.disk_warn)],
                    )
                )
        elif source == "model" and name == "calls" and subject != "*":
            calls = sum(v for _, v in _within(points, now, 15))
            errors = sum(
                v for _, v in _within(series.get(("model", "errors", subject), []), now, 15)
            )
            if calls >= th.error_min_calls and 100 * errors / calls >= th.error_rate_max:
                rate = 100 * errors / calls
                out.append(
                    Verdict(
                        "critical" if rate >= 3 * th.error_rate_max else "warn",
                        "model_errors",
                        f"모델 오류율 — {subject}",
                        f"최근 15분 {_fmt(calls, 0)}건 중 {_fmt(errors, 0)}건 실패 ({_fmt(rate)}%).",
                        "LiteLLM 로그에서 오류 종류(한도 초과·시간 초과·공급자 장애)를 확인하고, 필요하면 대체 모델을 지정하세요.",
                        [
                            _evidence(
                                ("model", "errors", subject),
                                series.get(("model", "errors", subject), []),
                                now,
                                15,
                                None,
                            ),
                            _evidence(key, points, now, 15, None),
                        ],
                    )
                )
    out.sort(key=lambda v: -LEVELS.get(v.level, 0))
    return out


def overall(verdicts: list[Verdict]) -> str:
    worst = max((LEVELS.get(v.level, 0) for v in verdicts), default=0)
    return {0: "ok", 1: "warn", 2: "critical"}[worst]
