"""Performance monitoring: readers, sustained-overload rules, admin routes and the migration."""

from __future__ import annotations

import importlib.util
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import HTTPException
from sqlalchemy import JSON, MetaData
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.deps import require_admin
from app.models.chat import ChatSession, PipelineRun
from app.models.metrics import MetricSample
from app.models.user import User, UserRole
from app.routers import perf as perf_router
from app.services.perf import host, live, rules, sources, store

NOW = datetime(2026, 10, 9, 12, 0, tzinfo=UTC)


# ── Prometheus text and vLLM ────────────────────────────────────────────


def _vllm(running: float, waiting: float, kv: float, gen: float, ttft: dict[str, float]) -> str:
    lines = [
        f'vllm:num_requests_running{{engine="0",model_name="local/qwen3.8-27b"}} {running}',
        f'vllm:num_requests_waiting{{engine="0",model_name="local/qwen3.8-27b"}} {waiting}',
        f'vllm:kv_cache_usage_perc{{engine="0",model_name="local/qwen3.8-27b"}} {kv}',
        f'vllm:generation_tokens_total{{engine="0",model_name="local/qwen3.8-27b"}} {gen}',
        'vllm:num_preemptions_total{engine="0",model_name="local/qwen3.8-27b"} 3',
    ]
    for le, count in ttft.items():
        lines.append(
            f'vllm:time_to_first_token_seconds_bucket{{engine="0",le="{le}",'
            f'model_name="local/qwen3.8-27b"}} {count}'
        )
    return "\n".join(lines) + "\n"


def test_the_model_log_becomes_latency_errors_and_a_minute_marker():
    start = NOW
    logs = [
        {
            "model_group": "local/qwen3.8-27b",
            "status": "success",
            "startTime": "2026-10-09T12:00:01+00:00",
            "endTime": "2026-10-09T12:00:05+00:00",
            "completionStartTime": "2026-10-09T12:00:02+00:00",
            "request_duration_ms": 4000,
            "completion_tokens": 100,
        },
        {
            "model_group": "local/qwen3.8-27b",
            "status": "failure",
            "startTime": "2026-10-09T12:00:30Z",
            "endTime": "2026-10-09T12:00:31Z",
            "completion_tokens": 0,
        },
        # Turned away by a busy model (asked again, or sent to the twin): neither call nor error.
        {
            "model": "local/qwen3.8-27b",
            "status": "failure",
            "startTime": "2026-10-09T12:00:40Z",
            "metadata": {"error_information": {"error_class": "LocalSaturatedError"}},
        },
        # Started in the next minute: left for that minute.
        {
            "model_group": "local/qwen3.8-27b",
            "status": "success",
            "startTime": "2026-10-09T12:01:00+00:00",
            "endTime": "2026-10-09T12:01:09+00:00",
        },
    ]
    rows = {
        (r[1], r[2]): r[3] for r in sources.model_rows(logs, start, start + timedelta(minutes=1))
    }
    assert rows[("calls", "*")] == 2 and rows[("calls", "local/qwen3.8-27b")] == 2
    assert rows[("errors", "local/qwen3.8-27b")] == 1
    assert rows[("latency_p95", "local/qwen3.8-27b")] == 4.0
    assert rows[("ttft_p50", "local/qwen3.8-27b")] == 1.0
    assert rows[("out_tokens", "local/qwen3.8-27b")] == 100
    assert sources.model_rows([], start, start + timedelta(minutes=1)) == [
        ("model", "calls", "*", 0.0)
    ]


# ── host and cgroups ────────────────────────────────────────────────────


def test_proc_parsers():
    stat = "cpu  100 0 100 700 100 0 0 0 0 0\ncpu0 1 1 1 1\ncpu1 1 1 1 1\nintr 5\n"
    assert host.cpu_ticks(stat) == (1000, 800, 2)
    net = (
        "Inter-|   Receive\n face |bytes\n"
        "    lo: 999 1 0 0 0 0 0 0 999 1 0 0 0 0 0 0\n"
        "  eth0: 100 1 0 0 0 0 0 0 50 1 0 0 0 0 0 0\n"
        "veth1a: 700 1 0 0 0 0 0 0 700 1 0 0 0 0 0 0\n"
    )
    assert host.net_dev(net) == (100, 50)
    assert host.net_dev(net, physical_only=False) == (800, 750)
    disks = host.diskstats(
        "   8       0 sda 10 0 200 0 5 0 300 0 0 40 0\n"
        "   8       1 sda1 10 0 200 0 5 0 300 0 0 40 0\n"
        " 259       0 nvme0n1 1 0 2 0 3 0 4 0 0 5 0\n"
        "   7       0 loop0 1 0 2 0 3 0 4 0 0 5 0\n"
    )
    assert disks == {"sda": (200, 300, 40), "nvme0n1": (2, 4, 5)}
    assert host.io_bytes("8:0 rbytes=10 wbytes=20 rios=1\n259:0 rbytes=1 wbytes=2\n") == (11, 22)
    assert host.cpu_quota("max 100000") is None and host.cpu_quota("200000 100000") == 2.0
    trie = (
        "Main:\n  +-- 0.0.0.0/0\n     |-- 172.19.0.4\n        /32 host LOCAL\n"
        "     |-- 127.0.0.1\n        /32 host LOCAL\n"
    )
    assert host.local_ipv4(trie) == {"172.19.0.4"}


@pytest.mark.parametrize(
    ("fp", "sources_", "label"),
    [
        (
            "python3.12 uvicorn app.main:app --host 0.0.0.0 | python3.12 |",
            ["/home/k/data/files"],
            "api",
        ),
        (
            "python3.12 uvicorn app.main:app | python3.12 |",
            ["/var/lib/docker/volumes/x/_data"],
            "api (다른 인스턴스)",
        ),
        ("postgres | postgres |", ["/home/k/data/postgres"], "db"),
        ("postgres | postgres |", ["/home/k-llm/data/litellm/postgres"], "litellm-db"),
        ("caddy run --config /etc/caddy/Caddyfile | caddy |", [], "gateway"),
        ("python3.13 litellm --config /app/config.yaml | python3.13 |", [], "litellm"),
        ("python3.11 uvicorn app:app --host 0.0.0.0 --port 9000 | uvicorn |", [], "whisper-shim"),
        ("python3.11 uvicorn app:app --port 8080 --no-access-log | uvicorn |", [], "search-shim"),
        ("python3.11 uvicorn app:app --port 8080 | chrome uvicorn |", [], "crawl4ai-shim"),
        # A test runner's browser is not the fetch shim.
        ("node cli.js test | chrome node |", [], "container"),
        ("| headless_shell node uvicorn |", [], "print"),
        ("nginx: master process | nginx |", [], "nginx"),
        ("mystery | x |", [], "container"),
    ],
)
def test_containers_are_named_from_their_processes(fp, sources_, label):
    assert host.classify(fp, sources_, "/home/k/data/files") == label


def _fake_host(root: Path, *, ticks: tuple[int, int], usage: int, net: int) -> None:
    proc, cg = root / "proc", root / "cgroup"
    (proc / "1" / "net").mkdir(parents=True, exist_ok=True)
    (proc / "4242" / "net").mkdir(parents=True, exist_ok=True)
    busy, idle = ticks
    (proc / "stat").write_text(
        f"cpu  {busy} 0 0 {idle} 0 0 0 0 0 0\ncpu0 1\ncpu1 1\ncpu2 1\ncpu3 1\n"
    )
    (proc / "meminfo").write_text("MemTotal: 1000 kB\nMemAvailable: 400 kB\n")
    (proc / "loadavg").write_text("1.50 1.0 0.5 1/100 4242\n")
    header = "Inter-|\n face |\n"
    (proc / "1" / "net" / "dev").write_text(
        header + f"  eth0: {net} 0 0 0 0 0 0 0 {net // 2} 0 0 0 0 0 0 0\n"
    )
    (proc / "diskstats").write_text("   8       0 sda 1 0 100 0 1 0 200 0 0 10 0\n")
    cid = "a" * 64
    (proc / "4242" / "cgroup").write_text(f"0::/../docker-{cid}.scope\n")
    (proc / "4242" / "cmdline").write_text("caddy\0run\0--config\0/etc/caddy/Caddyfile\0")
    (proc / "4242" / "comm").write_text("caddy\n")
    (proc / "4242" / "net" / "dev").write_text(
        header + f"  eth0: {net} 0 0 0 0 0 0 0 {net} 0 0 0 0 0 0 0\n"
    )
    scope = cg / "system.slice" / f"docker-{cid}.scope"
    scope.mkdir(parents=True, exist_ok=True)
    (scope / "cpu.stat").write_text(f"usage_usec {usage}\n")
    (scope / "cpu.max").write_text("max 100000\n")
    (scope / "memory.current").write_text("600000\n")
    (scope / "memory.stat").write_text("inactive_file 100000\n")
    (scope / "memory.max").write_text("1000000\n")
    (scope / "io.stat").write_text("8:0 rbytes=0 wbytes=0\n")


def test_the_host_reader_turns_two_readings_into_rates(tmp_path):
    _fake_host(tmp_path, ticks=(100, 900), usage=0, net=0)
    reader = host.HostReader(
        str(tmp_path / "proc"), str(tmp_path / "cgroup"), {"data": str(tmp_path)}, []
    )
    first = reader.sample(now=1000.0)
    assert ("host", "mem_percent", "host", 60.0) in first
    assert any(r[:3] == ("host", "disk_used_percent", "data") for r in first)
    assert not any(r[1] == "cpu_percent" for r in first)
    _fake_host(tmp_path, ticks=(400, 1600), usage=30_000_000, net=6000)
    rows = {(r[0], r[1], r[2]): r[3] for r in reader.sample(now=1060.0)}
    assert rows[("host", "cpu_percent", "host")] == 30.0
    assert rows[("host", "net_rx_bps", "host")] == 100.0
    assert rows[("container", "cpu_cores", "gateway")] == 0.5
    assert rows[("container", "cpu_percent", "gateway")] == 12.5  # of 4 CPUs
    assert rows[("container", "mem_bytes", "gateway")] == 500000
    assert rows[("container", "mem_limit_percent", "gateway")] == 50.0
    assert rows[("container", "net_tx_bps", "gateway")] == 100.0


def test_without_the_host_mount_nothing_is_read(tmp_path):
    reader = host.HostReader(str(tmp_path / "none"), str(tmp_path / "none"), {}, [])
    assert not reader.available()


# ── rules ───────────────────────────────────────────────────────────────


def _points(values: list[float], minutes_ago_first: int) -> list[tuple[datetime, float]]:
    start = NOW - timedelta(minutes=minutes_ago_first)
    return [(start + timedelta(minutes=i), v) for i, v in enumerate(values)]


def test_a_load_that_lasts_is_judged_but_a_spike_or_a_few_samples_are_not():
    th = rules.Thresholds()
    key = ("host", "mem_percent", "host")
    verdicts = rules.evaluate({key: _points([95] * 12, 11)}, NOW, th, NOW)
    assert [v.code for v in verdicts] == ["host_memory"]
    assert verdicts[0].evidence[0]["windowMin"] == 10 and verdicts[0].evidence[0]["latest"] == 95
    assert rules.overall(verdicts) == "critical"
    assert rules.evaluate({key: _points([20] * 9 + [99, 99, 20], 11)}, NOW, th, NOW) == []
    assert rules.evaluate({key: _points([99, 99], 1)}, NOW, th, NOW) == []


def test_a_stalled_collector_is_named():
    verdicts = rules.evaluate({}, NOW, rules.Thresholds(), NOW - timedelta(minutes=20))
    assert [(v.code, v.level) for v in verdicts] == [("collector_stalled", "warn")]


def test_api_cpu_disk_errors_and_memory():
    th = rules.Thresholds()
    series = {
        ("container", "cpu_cores", "api · f9ff31"): _points([0.85] * 16, 15),
        ("container", "cpu_cores", "api (다른 인스턴스) · ad8a76"): _points([1.0] * 16, 15),
        ("host", "disk_used_percent", "data"): _points([96.0], 0),
        ("model", "calls", "z-ai/glm-5.3"): _points([10, 10, 10], 2),
        ("model", "errors", "z-ai/glm-5.3"): _points([1, 1, 2], 2),
        ("host", "mem_percent", "host"): _points([95.0] * 11, 10),
    }
    found = {v.code: v for v in rules.evaluate(series, NOW, th, NOW)}
    assert set(found) == {"api_cpu", "disk_full", "model_errors", "host_memory"}
    assert "API 복제본 추가 검토" in found["api_cpu"].title and found["api_cpu"].level == "warn"
    assert "f9ff31" in found["api_cpu"].title
    assert found["disk_full"].level == "critical"
    assert "13.3%" in found["model_errors"].detail
    assert all(v.action for v in found.values())


# ── live counters ───────────────────────────────────────────────────────


async def test_streams_are_counted_until_their_last_byte():
    counters = live.Counters()
    live_counters, live.counters = live.counters, counters
    try:
        seen: list[int] = []

        async def app(scope, receive, send):
            kind = b"text/event-stream" if scope["path"] == "/s" else b"application/json"
            await send(
                {
                    "type": "http.response.start",
                    "status": 200 if kind != b"x" else 500,
                    "headers": [(b"content-type", kind)],
                }
            )
            seen.append(counters.streams)
            await send({"type": "http.response.body", "body": b"", "more_body": False})

        async def send(_message):
            pass

        middleware = live.LoadMiddleware(app)
        await middleware({"type": "http", "path": "/s"}, None, send)
        await middleware({"type": "http", "path": "/j"}, None, send)
        assert seen == [1, 0] and counters.streams == 0
        drained = counters.drain()
        assert (
            drained["streams_peak"] == 1 and drained["requests"] == 1 and "http_p95_ms" in drained
        )
        assert counters.drain()["requests"] == 0
    finally:
        live.counters = live_counters


# ── storage and routes ─────────────────────────────────────────────────


@pytest.fixture
async def db():
    metadata = MetaData()
    for table in SQLModel.metadata.sorted_tables:
        copy = table.to_metadata(metadata)
        for column in copy.columns:
            if isinstance(column.type, JSONB):
                column.type = JSON()
                column.server_default = None
    engine = create_async_engine(
        "sqlite+aiosqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    tables = [
        metadata.tables[m.__tablename__] for m in (User, ChatSession, PipelineRun, MetricSample)
    ]
    async with engine.begin() as conn:
        await conn.run_sync(metadata.create_all, tables=tables)
    async with AsyncSession(engine, expire_on_commit=False) as session:
        yield session
    await engine.dispose()


def _admin() -> User:
    return User(
        id="adm", email="a@example.com", name="관리자", password_hash="x", role=UserRole.admin
    )


async def test_every_perf_route_is_admin_only():
    for route in perf_router.router.routes:
        calls = {d.call for d in route.dependant.dependencies}
        assert require_admin in calls, route.path
    member = User(id="m", email="m@example.com", name="회원", password_hash="x")
    with pytest.raises(HTTPException) as caught:
        await require_admin(member)
    assert caught.value.status_code == 403


async def test_the_overview_reads_back_verdicts_tables_and_charts(db):
    now = store.minute(datetime.now(UTC))
    for i in range(12):
        at = now - timedelta(minutes=11 - i)
        await store.write(
            db,
            at,
            [
                ("host", "cpu_percent", "host", 40.0 + i),
                ("host", "mem_percent", "host", 95.0),
                ("container", "cpu_cores", "api · f9ff31", 0.3),
                ("container", "cpu_percent", "api · f9ff31", 3.0),
                ("container", "mem_bytes", "api · f9ff31", 4e8),
                ("app", "streams", "api · f9ff31", float(i)),
                ("model", "calls", "local/qwen3.5-122b", 5.0),
                ("model", "errors", "local/qwen3.5-122b", 0.0),
                ("model", "latency_p95", "local/qwen3.5-122b", 9.0),
            ],
        )
    db.add(
        PipelineRun(
            session_id="s",
            user_id="u",
            pipeline="report",
            stages=[
                {"stage": "outline", "status": "done", "ms": 12000},
                {"stage": "write", "status": "done", "ms": 60000},
                {"stage": "check", "status": "skipped", "ms": 0},
            ],
        )
    )
    await db.commit()

    out = await perf_router.overview(_admin(), db, range="1h")
    assert out["status"] == "critical"
    assert out["verdicts"][0]["code"] == "host_memory"
    assert out["host"]["cpuPercent"] == 51.0 and out["host"]["cpuPeak"] == 51.0
    assert out["components"][0]["name"] == "api · f9ff31"
    assert out["components"][0]["memPeak"] == 4e8
    model = out["models"][0]
    assert model["model"] == "local/qwen3.5-122b" and model["calls"] == 60 and model["errors"] == 0
    assert out["replicas"][0]["streams"] == 11
    assert {r["stage"] for r in out["pipeline"]} == {"outline", "write"}
    overlay = out["charts"][0]
    assert overlay["key"] == "sessions_latency"
    assert {s["axis"] for s in overlay["series"]} == {"left", "right"}

    found = await perf_router.series(_admin(), db, range="1h", names="calls", source="model")
    assert found["series"][0]["subject"] == "local/qwen3.5-122b"
    text = await perf_router.export(_admin(), db)
    assert 'kloudchat_perf_model_calls{subject="local/qwen3.5-122b"} 5' in text


async def test_old_minutes_fold_into_ten_minute_rows_with_counts_summed(db):
    old = datetime(2026, 10, 1, 3, 0, tzinfo=UTC)
    for i in range(20):
        await store.write(
            db,
            old + timedelta(minutes=i),
            [
                ("model", "calls", "m", 2.0),
                ("host", "cpu_percent", "host", float(i)),
            ],
        )
    folded = await store.rollup(db, old + timedelta(hours=50), raw_hours=48)
    assert folded == 40
    rows = (await db.exec(select(MetricSample).order_by(MetricSample.name, MetricSample.ts))).all()
    assert [(r.name, r.step, r.value, r.peak) for r in rows] == [
        ("calls", 600, 20.0, 2.0),
        ("calls", 600, 20.0, 2.0),
        ("cpu_percent", 600, 4.5, 9.0),
        ("cpu_percent", 600, 14.5, 19.0),
    ]
    await store.prune(db, old + timedelta(days=31), retention_days=30)
    assert (await db.exec(select(func.count()).select_from(MetricSample))).one() == 0


def test_the_migration_creates_and_drops_metric_samples_on_sqlite():
    path = Path(__file__).parents[1] / "alembic" / "versions" / "0056_metric_samples.py"
    spec = importlib.util.spec_from_file_location("metric_samples_0056", path)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    assert (migration.revision, migration.down_revision) == ("0056", "0055")
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            migration.upgrade()
        columns = {c["name"] for c in sa.inspect(conn).get_columns("metric_samples")}
        assert {c.name for c in MetricSample.__table__.columns} == columns
        indexes = {i["name"] for i in sa.inspect(conn).get_indexes("metric_samples")}
        assert {"ix_metric_samples_name_ts", "ix_metric_samples_ts"} <= indexes
        with Operations.context(MigrationContext.configure(conn)):
            migration.downgrade()
        assert "metric_samples" not in sa.inspect(conn).get_table_names()


async def test_the_overview_exposes_the_minimum_call_count_the_status_uses(db):
    out = await perf_router.overview(_admin(), db, range="1h")
    assert out["thresholds"]["errorMinCalls"] == rules.Thresholds().error_min_calls == 20


def test_a_small_sample_of_failures_is_not_judged_by_the_status():
    th = rules.Thresholds()
    few = {
        ("model", "calls", "m"): _points([4, 4, 8], 2),
        ("model", "errors", "m"): _points([1, 1, 2], 2),
    }
    assert "model_errors" not in {v.code for v in rules.evaluate(few, NOW, th, NOW)}
    enough = {
        ("model", "calls", "m"): _points([10, 10, 10], 2),
        ("model", "errors", "m"): _points([3, 3, 3], 2),
    }
    assert "model_errors" in {v.code for v in rules.evaluate(enough, NOW, th, NOW)}
