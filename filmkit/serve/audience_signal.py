"""平台战报的公共输入、版本化快照与观看归因。"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from pydantic import BaseModel, Field, field_validator

RATE_KEYS = ("hook_3s_rate", "retention_30s_rate", "completion_rate", "avg_watch_sec")


class ExternalMetricItemReq(BaseModel):
    platform: str = Field(..., min_length=1, max_length=40)
    episode_id: str = ""
    version: str = Field("", max_length=64)
    window: str = Field("cumulative", max_length=64)
    views: int = Field(0, ge=0, le=2**63 - 1)
    hook_3s_rate: float | None = Field(None, ge=0.0, le=100.0)
    retention_30s_rate: float | None = Field(None, ge=0.0, le=100.0)
    completion_rate: float | None = Field(None, ge=0.0, le=100.0)
    avg_watch_sec: float | None = Field(None, ge=0.0, allow_inf_nan=False)
    likes: int = Field(0, ge=0, le=2**63 - 1)
    shares: int = Field(0, ge=0, le=2**63 - 1)
    comments: int = Field(0, ge=0, le=2**63 - 1)
    note: str = ""

    @field_validator("platform")
    @classmethod
    def normalize_platform(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("平台不得为空")
        return value.strip().lower()

    @field_validator("episode_id", "version", "window")
    @classmethod
    def normalize_identifier(cls, value: str) -> str:
        return value.strip()


def snapshot_id(row: dict[str, Any]) -> str:
    """按测量值而非上传代理和时间去重，保留更正后的独立快照。"""
    payload = {k: v for k, v in row.items() if k not in ("note", "recorded_at", "id")}
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    return f"extm_v2_{digest[:32]}"


def unpack_snapshot(row: dict[str, Any]) -> dict[str, Any]:
    # 原表保留。新记录的 note 中保存变长元数据，旧记录中 0 与缺报无法区分。
    if str(row.get("id", "")).startswith("extm_v2_"):
        meta = json.loads(row["note"])
        row.update(meta)
    else:
        row.update(version="", window="cumulative", available_metrics=[k for k in RATE_KEYS if row[k] > 0])
    row["duplicate"] = False
    return row


def latest_segments(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """每个平台、剧集、版本只取最新上报窗口，避免累计数叠加和全剧/单集重叠。"""
    latest: dict[tuple[str, str, str], dict[str, Any]] = {}
    for row in rows:
        key = (row["platform"], row["episode_id"], row.get("version") or "")
        if key in latest:
            continue
        available = row.get("available_metrics", RATE_KEYS)
        latest[key] = {
            "platform": key[0], "episode_id": key[1], "version": key[2],
            "window": row.get("window") or "cumulative", "views": row["views"],
            **{name: row.get(name) if name in available else None for name in RATE_KEYS},
        }
    # 有明细时优先使用按集与版本拆分的记录。未标版本的总量同样不能与有版本的分项相加。
    detailed = {platform for platform, eid, version in latest if eid}
    versioned = {(platform, eid) for platform, eid, version in latest if version}
    return [
        row for (platform, eid, version), row in latest.items()
        if (eid or platform not in detailed) and (version or (platform, eid) not in versioned)
    ]


def ordered_sequels(
    episodes: dict[str, dict[str, Any]], events: list[dict[str, Any]], progress: list[dict[str, Any]],
) -> dict[str, dict[str, int | float]]:
    """每部剧按访客去重，只有明确的第 1 和第 2 集才能计入分母。"""
    pairs: dict[str, dict[int, str]] = {}
    for eid, episode in sorted(episodes.items(), key=lambda item: item[1]["created_at"]):
        slug = episode["slug"].lower()
        title = episode["title"]
        if re.search(r"full|compil|heji|合集|全集版", slug + title):
            continue
        match = re.search(r"(?<![a-z])(?:episode|ep|e)[_-]?0*(\d+)", slug) or re.search(r"第\s*0*(\d+)\s*集", title)
        if match and int(match[1]) in (1, 2):
            pairs.setdefault(episode["project_id"], {}).setdefault(int(match[1]), eid)

    pairs = {pid: pair for pid, pair in pairs.items() if len(pair) == 2}
    starts: dict[str, dict[str, float]] = {pid: {} for pid in pairs}
    entered: dict[str, set[str]] = {pid: set() for pid in pairs}
    finished: dict[str, dict[str, float]] = {pid: {} for pid in pairs}
    followup: dict[str, set[str]] = {pid: set() for pid in pairs}
    secondary: dict[tuple[str, str], float] = {}
    for rec in progress:
        pid, eid, vis = rec["project_id"], rec["episode_id"], rec["visitor_hash"]
        if pid not in pairs:
            continue
        if eid == pairs[pid][1] and rec["max_pct"] >= 100:
            fin_ts = float(rec.get("finished_at") or 0.0)
            finished[pid][vis] = fin_ts if fin_ts > 0 else float(rec["updated_at"])
        elif eid == pairs[pid][2] and rec["watched_sec"] >= 3:
            secondary[pid, vis] = float(rec["updated_at"])
    for rec in events:
        pid, eid, vis = rec["project_id"], rec["episode_id"], rec["visitor_hash"]
        if pid in pairs and eid == pairs[pid][1]:
            start = float(rec["created_at"])
            starts[pid][vis] = min(starts[pid].get(vis, start), start)
    for rec in events:
        pid, eid, vis = rec["project_id"], rec["episode_id"], rec["visitor_hash"]
        if pid not in pairs or eid != pairs[pid][2] or vis not in starts[pid]:
            continue
        t = float(rec["created_at"])
        if starts[pid][vis] < t:
            entered[pid].add(vis)
            end = finished[pid].get(vis)
            if end and starts[pid][vis] <= end and (end - 2.0) <= t <= end + 86400 and secondary.get((pid, vis), 0) >= t:
                followup[pid].add(vis)
    return {
        pid: {
            "ep1_uv": len(starts[pid]),
            "ep1_to_ep2_uv": len(entered[pid]),
            "ep1_finished_uv": sum(starts[pid].get(v, float("inf")) <= t for v, t in finished[pid].items()),
            "ep2_after_finish_24h_uv": len(followup[pid]),
        }
        for pid in pairs
    }


def sequel_metrics(counts: dict[str, int | float]) -> dict[str, int | float]:
    result = {
        key: int(counts.get(key, 0))
        for key in ("ep1_uv", "ep1_to_ep2_uv", "ep1_finished_uv", "ep2_after_finish_24h_uv")
    }
    return {
        **result,
        "ep1_to_ep2_rate": round(result["ep1_to_ep2_uv"] * 100 / max(1, result["ep1_uv"]), 1),
        "ep2_after_finish_24h_rate": round(result["ep2_after_finish_24h_uv"] * 100 / max(1, result["ep1_finished_uv"]), 1),
    }
