"""StudioStore 数据分析、观看留存与外部平台战报仓储混入模块（v6.2.0 从 studio_store.py 拆分独立）。"""
from __future__ import annotations

import json
import time
import uuid
from collections import Counter
from typing import Any

from filmkit.serve.audience_signal import (
    RATE_KEYS,
    ExternalMetricItemReq,
    ordered_sequels,
    sequel_metrics,
    snapshot_id,
    unpack_snapshot,
)


class StudioAnalyticsMixin:
    """负责 usage_logs 成本审计、公开放映厅观看留存漏斗及外部平台战报存取。"""

    def record_external_platform_metric(self, project_id: str, **fields: Any) -> dict[str, Any]:
        item = ExternalMetricItemReq(**fields)
        if item.episode_id and (self.get_episode(item.episode_id) or {}).get("project_id") != project_id:
            raise ValueError("剧集不属于当前项目")
        row = item.model_dump()
        row.update(
            project_id=project_id, recorded_at=time.time(), note=item.note[:240],
            window=item.window or "cumulative", available_metrics=[k for k in RATE_KEYS if row[k] is not None],
        )
        for key in RATE_KEYS:
            row[key] = round(float(row[key] or 0.0), 1 if key == "avg_watch_sec" else 2)
        row["id"] = snapshot_id(row)
        meta = {k: row[k] for k in ("version", "window", "available_metrics", "note")}
        with self._lock, self._conn:
            cur = self._conn.execute(
                "INSERT INTO external_platform_metrics "
                "(id, project_id, episode_id, platform, views, hook_3s_rate, retention_30s_rate, "
                "completion_rate, avg_watch_sec, likes, shares, comments, note, recorded_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO NOTHING",
                (
                    row["id"], project_id, row["episode_id"], row["platform"], row["views"],
                    *(row[key] for key in RATE_KEYS), row["likes"], row["shares"], row["comments"],
                    json.dumps(meta, ensure_ascii=False), row["recorded_at"],
                ),
            )
            if cur.rowcount == 0:
                previous = self._conn.execute(
                    "SELECT * FROM external_platform_metrics WHERE id=?", (row["id"],)
                ).fetchone()
                return {**unpack_snapshot(dict(previous)), "duplicate": True}
        return {**row, "duplicate": False}

    def list_external_platform_metrics(
        self,
        project_id: str | None = None,
        *,
        days: int = 90,
        limit: int | None = 200,
    ) -> list[dict[str, Any]]:
        since = time.time() - max(1, min(90, int(days or 90))) * 86400.0
        params: list[Any] = [since]
        sql = "SELECT * FROM external_platform_metrics WHERE recorded_at >= ?"
        if project_id is not None:
            sql += " AND project_id = ?"
            params.append(project_id)
        sql += " ORDER BY recorded_at DESC, id DESC"
        if limit is not None:
            sql += " LIMIT ?"
            params.append(max(1, min(1000, int(limit))))
        with self._lock:
            rows = self._conn.execute(sql, tuple(params)).fetchall()
        return [unpack_snapshot(dict(r)) for r in rows]

    # ---------- Usage & Cost Audit ----------
    def record_usage(
        self,
        *,
        action: str,
        engine: str = "",
        model: str = "",
        target_id: str = "",
        duration_ms: int = 0,
        status: str = "ok",
        est_cost_usd: float = 0.0,
        detail: str = "",
        project_id: str = "",
        episode_id: str = "",
        compute_units: float = 0.0,
    ) -> dict[str, Any]:
        uid = uuid.uuid4().hex[:12]
        now = time.time()
        with self._lock:
            self._conn.execute(
                "INSERT INTO usage_logs(id,action,engine,model,target_id,duration_ms,status,est_cost_usd,detail,"
                "project_id,episode_id,compute_units,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    uid, action, engine, model, target_id, int(duration_ms), status,
                    float(est_cost_usd), detail[:300], str(project_id or ""), str(episode_id or ""),
                    float(compute_units or 0.0), now,
                ),
            )
            self._conn.commit()
        return {"id": uid, "action": action, "engine": engine, "model": model, "status": status, "created_at": now}

    def get_usage_summary(self, limit: int = 40) -> dict[str, Any]:
        now = time.time()
        day_since = now - 86400.0
        month_since = now - 30.0 * 86400.0
        st = self.get_settings()
        with self._lock:
            projects_cnt = self._conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0]
            episodes_cnt = self._conn.execute("SELECT COUNT(*) FROM episodes").fetchone()[0]
            shots_cnt = self._conn.execute("SELECT COUNT(*) FROM shots").fetchone()[0]
            chars_cnt = self._conn.execute("SELECT COUNT(*) FROM characters").fetchone()[0]
            scenes_cnt = self._conn.execute("SELECT COUNT(*) FROM scenes").fetchone()[0]

            by_engine = [
                dict(r)
                for r in self._conn.execute(
                    "SELECT action, engine, model, COUNT(*) AS calls, "
                    "SUM(CASE WHEN status='ok' THEN 1 ELSE 0 END) AS ok_calls, "
                    "ROUND(SUM(est_cost_usd), 4) AS total_cost_usd, "
                    "ROUND(SUM(compute_units), 3) AS total_cu, "
                    "ROUND(AVG(duration_ms), 0) AS avg_ms "
                    "FROM usage_logs GROUP BY action, engine, model ORDER BY calls DESC"
                ).fetchall()
            ]
            by_episode = [
                dict(r)
                for r in self._conn.execute(
                    "SELECT u.episode_id, COALESCE(MAX(e.title), u.episode_id) AS episode_title, "
                    "COALESCE(MAX(p.name), '') AS project_name, "
                    "COUNT(*) AS calls, "
                    "SUM(CASE WHEN u.status='ok' THEN 1 ELSE 0 END) AS ok_calls, "
                    "ROUND(SUM(u.est_cost_usd), 4) AS total_cost_usd, "
                    "ROUND(SUM(u.compute_units), 3) AS total_cu, "
                    "SUM(u.duration_ms) AS total_ms, "
                    "GROUP_CONCAT(DISTINCT u.engine) AS engines "
                    "FROM usage_logs u "
                    "LEFT JOIN episodes e ON e.id = u.episode_id "
                    "LEFT JOIN projects p ON p.id = COALESCE(NULLIF(u.project_id, ''), e.project_id) "
                    "WHERE u.episode_id != '' "
                    "GROUP BY u.episode_id ORDER BY MAX(u.created_at) DESC LIMIT 30"
                ).fetchall()
            ]
            totals = self._conn.execute(
                "SELECT COUNT(*) AS total_calls, "
                "SUM(CASE WHEN status='ok' THEN 1 ELSE 0 END) AS ok_calls, "
                "ROUND(COALESCE(SUM(est_cost_usd), 0), 4) AS total_cost_usd, "
                "ROUND(COALESCE(SUM(compute_units), 0), 3) AS total_cu "
                "FROM usage_logs"
            ).fetchone()
            month_cost = float(self._conn.execute(
                "SELECT ROUND(COALESCE(SUM(est_cost_usd), 0), 4) FROM usage_logs WHERE created_at >= ?",
                (month_since,),
            ).fetchone()[0] or 0.0)
            day_cu = float(self._conn.execute(
                "SELECT ROUND(COALESCE(SUM(compute_units), 0), 3) FROM usage_logs WHERE created_at >= ?",
                (day_since,),
            ).fetchone()[0] or 0.0)
            recent = [
                dict(r)
                for r in self._conn.execute(
                    "SELECT * FROM usage_logs ORDER BY created_at DESC LIMIT ?", (int(limit),)
                ).fetchall()
            ]
        monthly_limit = float(st.get("monthly_budget_usd") or 0.0)
        daily_cu_limit = float(st.get("daily_cu_limit") or 0.0)
        return {
            "inventory": {
                "projects": projects_cnt,
                "episodes": episodes_cnt,
                "shots": shots_cnt,
                "characters": chars_cnt,
                "scenes": scenes_cnt,
            },
            "totals": {
                "calls": int(totals["total_calls"] or 0),
                "ok_calls": int(totals["ok_calls"] or 0),
                "est_cost_usd": float(totals["total_cost_usd"] or 0.0),
                "total_cu": float(totals["total_cu"] or 0.0),
            },
            "budget": {
                "month_cost_usd": month_cost,
                "monthly_budget_usd": monthly_limit,
                "month_over_budget": bool(monthly_limit > 0 and month_cost >= monthly_limit),
                "day_cu": day_cu,
                "daily_cu_limit": daily_cu_limit,
                "day_over_cu": bool(daily_cu_limit > 0 and day_cu >= daily_cu_limit),
            },
            "by_engine": by_engine,
            "by_episode": by_episode,
            "recent": recent,
        }

    # ---------- Website Watch Analytics (Public Theater Views & Retention) ----------
    def record_watch_view(
        self,
        *,
        project_id: str,
        episode_id: str,
        visitor_hash: str,
        device_type: str = "desktop",
        referrer: str = "",
        dedup_sec: float = 1800.0,
    ) -> dict[str, Any]:
        """记录一次公开放映厅剧集观看（同访客+同剧集在 dedup_sec 窗口内自动去重防刷）。"""
        now = time.time()
        vis = str(visitor_hash or "").strip()[:64] or "anon"
        dev = "mobile" if str(device_type or "").strip().lower() == "mobile" else "desktop"
        ref = str(referrer or "").strip()[:200]
        deduplicated = False
        with self._lock:
            recent_row = self._conn.execute(
                "SELECT id FROM watch_events WHERE episode_id=? AND visitor_hash=? AND created_at>=? LIMIT 1",
                (episode_id, vis, now - max(0.0, float(dedup_sec))),
            ).fetchone()
            if recent_row:
                deduplicated = True
            else:
                self._conn.execute(
                    "INSERT INTO watch_events(id,project_id,episode_id,visitor_hash,device_type,referrer,created_at) "
                    "VALUES(?,?,?,?,?,?,?)",
                    (uuid.uuid4().hex[:12], project_id, episode_id, vis, dev, ref, now),
                )
            self._conn.execute(
                "INSERT OR IGNORE INTO watch_progress("
                "visitor_hash,episode_id,project_id,max_pct,watched_sec,duration_sec,completed,continued_next,device_type,updated_at"
                ") VALUES(?,?,?,?,?,?,?,?,?,?)",
                (vis, episode_id, project_id, 0.0, 0.0, 0.0, 0, 0, dev, now),
            )
            self._conn.commit()
            cnt_row = self._conn.execute(
                "SELECT COUNT(*) FROM watch_events WHERE episode_id=?",
                (episode_id,),
            ).fetchone()
            views_count = int(cnt_row[0] if cnt_row else 0)
        return {"ok": True, "deduplicated": deduplicated, "views_count": views_count}

    def record_watch_progress(
        self,
        *,
        project_id: str,
        episode_id: str,
        visitor_hash: str,
        watched_sec: float = 0.0,
        duration_sec: float = 0.0,
        pct: float | None = None,
        continued_next: bool = False,
        device_type: str = "desktop",
    ) -> dict[str, Any]:
        """单调上报观众完播进度与追更下一集转化行为（同访客同剧集保留最高完播占比）。"""
        now = time.time()
        vis = str(visitor_hash or "").strip()[:64] or "anon"
        dev = "mobile" if str(device_type or "").strip().lower() == "mobile" else "desktop"
        w_sec = max(0.0, float(watched_sec or 0.0))
        d_sec = max(0.0, float(duration_sec or 0.0))
        if pct is not None:
            eff_pct = max(0.0, min(100.0, float(pct)))
        elif d_sec > 0.1:
            eff_pct = max(0.0, min(100.0, (w_sec / d_sec) * 100.0))
        else:
            eff_pct = 0.0
        comp = 1 if eff_pct >= 85.0 else 0
        cont = 1 if continued_next else 0
        fin_at = now if eff_pct >= 100.0 else 0.0
        with self._lock:
            self._conn.execute(
                "INSERT INTO watch_progress("
                "visitor_hash,episode_id,project_id,max_pct,watched_sec,duration_sec,completed,continued_next,device_type,updated_at,finished_at"
                ") VALUES(?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(visitor_hash, episode_id) DO UPDATE SET "
                "max_pct=MAX(watch_progress.max_pct, excluded.max_pct), "
                "watched_sec=MAX(watch_progress.watched_sec, excluded.watched_sec), "
                "duration_sec=MAX(watch_progress.duration_sec, excluded.duration_sec), "
                "completed=MAX(watch_progress.completed, excluded.completed), "
                "continued_next=MAX(watch_progress.continued_next, excluded.continued_next), "
                "device_type=excluded.device_type, "
                "updated_at=excluded.updated_at, "
                "finished_at=CASE WHEN watch_progress.finished_at > 0 THEN watch_progress.finished_at ELSE excluded.finished_at END",
                (vis, episode_id, project_id, round(eff_pct, 2), round(w_sec, 2), round(d_sec, 2), comp, cont, dev, now, fin_at),
            )
            self._conn.commit()
        return {"ok": True, "max_pct": round(eff_pct, 2), "completed": bool(comp), "continued_next": bool(cont)}

    def get_public_watch_stats_map(self) -> dict[str, Any]:
        """为公开目录提供极轻量实时播放量、UV、完播率与热播分映射。"""
        recent_cutoff = time.time() - 7.0 * 86400.0
        with self._lock:
            ep_ev = self._conn.execute(
                "SELECT episode_id, COUNT(*) AS views_count, COUNT(DISTINCT visitor_hash) AS uv "
                "FROM watch_events GROUP BY episode_id"
            ).fetchall()
            ep_pr = self._conn.execute(
                "SELECT episode_id, COUNT(*) AS n, AVG(completed) AS comp_rate "
                "FROM watch_progress GROUP BY episode_id"
            ).fetchall()
            proj_ev = self._conn.execute(
                "SELECT project_id, COUNT(*) AS views_count, COUNT(DISTINCT visitor_hash) AS uv, "
                "SUM(CASE WHEN created_at >= ? THEN 1 ELSE 0 END) AS recent_views "
                "FROM watch_events GROUP BY project_id",
                (recent_cutoff,),
            ).fetchall()
            proj_pr = self._conn.execute(
                "SELECT project_id, COUNT(*) AS n, AVG(completed) AS comp_rate "
                "FROM watch_progress GROUP BY project_id"
            ).fetchall()

        ep_comp = {str(r["episode_id"]): round(float(r["comp_rate"] or 0.0) * 100.0, 1) for r in ep_pr}
        proj_comp = {str(r["project_id"]): round(float(r["comp_rate"] or 0.0) * 100.0, 1) for r in proj_pr}

        by_episode: dict[str, dict[str, Any]] = {}
        for r in ep_ev:
            eid = str(r["episode_id"])
            by_episode[eid] = {
                "views_count": int(r["views_count"] or 0),
                "unique_viewers": int(r["uv"] or 0),
                "completion_rate": ep_comp.get(eid, 0.0),
            }

        by_project: dict[str, dict[str, Any]] = {}
        for r in proj_ev:
            pid = str(r["project_id"])
            total_v = int(r["views_count"] or 0)
            recent_v = int(r["recent_views"] or 0)
            cr = proj_comp.get(pid, 0.0)
            by_project[pid] = {
                "views_count": total_v,
                "unique_viewers": int(r["uv"] or 0),
                "completion_rate": cr,
                "hot_score": round(recent_v * 3.0 + total_v + cr * 0.25, 2),
            }
        return {"by_episode": by_episode, "by_project": by_project}

    def get_watch_analytics_overview(
        self,
        *,
        days: int = 30,
        allowed_project_ids: set[str] | None = None,
    ) -> dict[str, Any]:
        """汇总网站观看数据看板指标（总播放、独立访客 UV、完播率、平均时长、追更转化率、终端分布、剧集榜与每日趋势）。"""
        win_days = max(1, min(90, int(days or 30)))
        now = time.time()
        since = now - win_days * 86400.0
        scope = ""
        params: list[Any] = [since, now]
        if allowed_project_ids is not None:
            if not allowed_project_ids:
                scope = " AND 1=0"
            else:
                scope = " AND project_id IN (" + ",".join("?" for _ in allowed_project_ids) + ")"
                params.extend(sorted(allowed_project_ids))
        with self._lock:
            ev_rows = [
                dict(r)
                for r in self._conn.execute(
                    "SELECT project_id, episode_id, visitor_hash, device_type, created_at FROM watch_events "
                    "WHERE created_at BETWEEN ? AND ?" + scope, tuple(params),
                ).fetchall()
            ]
            pr_rows = [
                dict(r)
                for r in self._conn.execute(
                    "SELECT project_id, episode_id, visitor_hash, max_pct, watched_sec, duration_sec, "
                    "completed, continued_next, device_type, updated_at, finished_at FROM watch_progress "
                    "WHERE updated_at BETWEEN ? AND ?" + scope, tuple(params),
                ).fetchall()
            ]
            proj_map = {
                str(r["id"]): {"name": str(r["name"] or ""), "slug": str(r["slug"] or "")}
                for r in self._conn.execute(
                    "SELECT id, name, slug FROM projects WHERE 1=1" + scope.replace("project_id", "id"), tuple(params[2:])
                ).fetchall()
            }
            ep_map = {
                str(r["id"]): {
                    "title": str(r["title"] or ""),
                    "slug": str(r["slug"] or ""),
                    "project_id": str(r["project_id"] or ""),
                    "created_at": float(r["created_at"] or 0.0),
                }
                for r in self._conn.execute(
                    "SELECT id, title, slug, project_id, created_at FROM episodes WHERE 1=1" + scope, tuple(params[2:])
                ).fetchall()
            }

        total_views = len(ev_rows)
        all_uv = {r["visitor_hash"] for r in ev_rows}
        # 进度按访客与剧集去重。旧进度不能拿来证明本窗口内又看完了一次。
        starts = {(r["visitor_hash"], r["episode_id"]): r for r in ev_rows}
        active = {(r["visitor_hash"], r["episode_id"]): r for r in pr_rows}
        pr_rows = [
            active.get(key) or dict(event, max_pct=0.0, watched_sec=0.0, duration_sec=0.0,
                                    completed=0, continued_next=0, updated_at=event["created_at"], finished_at=0.0)
            for key, event in starts.items()
        ]
        period_evs = ev_rows
        period_views = total_views
        period_uv = len(all_uv)

        mobile_views = sum(1 for r in ev_rows if r["device_type"] == "mobile")
        desktop_views = total_views - mobile_views
        mobile_ratio = round((mobile_views / total_views) * 100.0, 1) if total_views > 0 else 0.0

        pr_total = len(pr_rows)
        avg_completion_rate = (
            round(sum(int(r["completed"] or 0) for r in pr_rows) / pr_total * 100.0, 1) if pr_total > 0 else 0.0
        )
        avg_watch_sec = (
            round(sum(float(r["watched_sec"] or 0.0) for r in pr_rows) / pr_total, 1) if pr_total > 0 else 0.0
        )
        sequel_conversion_rate = (
            round(sum(int(r["continued_next"] or 0) for r in pr_rows) / pr_total * 100.0, 1) if pr_total > 0 else 0.0
        )
        # 缺片长的开播也包括早退访客。用同集、同窗口的片长或实际播放下界
        # 判断能否达到对应秒数，不能根据百分比猜测片长。
        observed_length: dict[str, float] = {}
        for r in pr_rows:
            eid = r["episode_id"]
            observed_length[eid] = max(observed_length.get(eid, 0.0), r["duration_sec"], r["watched_sec"])
        hook_visitors: set[str] = set()
        stay_visitors: set[str] = set()
        mid_50pct_n = sum(r["max_pct"] >= 50.0 for r in pr_rows)
        full_n = sum(r["max_pct"] >= 100.0 for r in pr_rows)
        full_watch_rate = round(full_n * 100 / max(1, pr_total), 1)
        funnel_base = pr_total
        retention_50pct_rate = round(mid_50pct_n * 100 / max(1, pr_total), 1)
        sequels = ordered_sequels(ep_map, ev_rows, pr_rows)
        totals = Counter()
        for counts in sequels.values():
            totals.update(counts)
        sequence = sequel_metrics(totals)

        drama_agg: dict[str, dict[str, Any]] = {}
        ep_agg: dict[str, dict[str, Any]] = {}
        for r in ev_rows:
            pid = str(r["project_id"])
            eid = str(r["episode_id"])
            d_ent = drama_agg.setdefault(
                pid, {"views": 0, "uv": set(), "pr_n": 0, "h3": 0, "s30": 0, "comp": 0, "cont": 0, "w_sum": 0.0}
            )
            d_ent["views"] += 1
            d_ent["uv"].add(r["visitor_hash"])
            e_ent = ep_agg.setdefault(
                eid, {"project_id": pid, "views": 0, "uv": set(), "pr_n": 0, "h3": 0, "s30": 0, "comp": 0, "cont": 0, "w_sum": 0.0}
            )
            e_ent["views"] += 1
            e_ent["uv"].add(r["visitor_hash"])

        for r in pr_rows:
            pid = str(r["project_id"])
            eid = str(r["episode_id"])
            length = r["duration_sec"] or observed_length[eid]
            if length >= 3:
                hook_visitors.add(r["visitor_hash"])
            if length >= 30:
                stay_visitors.add(r["visitor_hash"])
            for ent in (drama_agg[pid], ep_agg[eid]):
                ent["pr_n"] += 1
                ent["h3_base"] = ent.get("h3_base", 0) + int(length >= 3)
                ent["s30_base"] = ent.get("s30_base", 0) + int(length >= 30)
                ent["h3"] += int(length >= 3 and r["watched_sec"] >= 3)
                ent["s30"] += int(length >= 30 and r["watched_sec"] >= 30)
                ent["comp"] += int(r["completed"])
                ent["full"] = ent.get("full", 0) + int(r["max_pct"] >= 100.0)
                ent["cont"] += int(r["continued_next"])
                ent["w_sum"] += float(r["watched_sec"])

        hook_3s_n = sum(agg["h3"] for agg in drama_agg.values())
        stay_30s_n = sum(agg["s30"] for agg in drama_agg.values())
        hook_3s_base = sum(agg["h3_base"] for agg in drama_agg.values())
        stay_30s_base = sum(agg["s30_base"] for agg in drama_agg.values())
        hook_3s_rate = round(hook_3s_n * 100 / max(1, hook_3s_base), 1)
        retention_30s_rate = round(stay_30s_n * 100 / max(1, stay_30s_base), 1)

        by_drama: list[dict[str, Any]] = []
        for pid, agg in drama_agg.items():
            pm = proj_map.get(pid) or {"name": pid, "slug": pid}
            n_pr = agg["pr_n"]
            h3_r = round(agg["h3"] * 100 / max(1, agg["h3_base"]), 1)
            s30_r = round(agg["s30"] * 100 / max(1, agg["s30_base"]), 1)
            comp_r = round(agg["comp"] / n_pr * 100.0, 1) if n_pr > 0 else 0.0
            seq_r = round(agg["cont"] / n_pr * 100.0, 1) if n_pr > 0 else 0.0
            progression = sequel_metrics(sequels.get(pid, {}))
            d_ep12_r = progression["ep1_to_ep2_rate"]
            hit_score = round(0.25 * h3_r + 0.25 * s30_r + 0.30 * comp_r + 0.20 * d_ep12_r, 1) if n_pr > 0 else 0.0
            by_drama.append({
                "project_id": pid,
                "project_name": pm["name"] or pid,
                "slug": pm["slug"] or pid,
                "views_count": agg["views"],
                "unique_viewers": len(agg["uv"]),
                "hook_3s_rate": h3_r,
                "retention_30s_rate": s30_r,
                "hook_3s_samples": agg["h3_base"],
                "retention_30s_samples": agg["s30_base"],
                "completion_rate": comp_r,
                "avg_watch_sec": round(agg["w_sum"] / n_pr, 1) if n_pr > 0 else 0.0,
                "sequel_rate": seq_r,
                "full_watch_rate": round(agg.get("full", 0) * 100 / max(1, n_pr), 1),
                **progression,
                "hit_score": hit_score,
            })
        by_drama.sort(key=lambda x: (x["views_count"], x["hit_score"], x["unique_viewers"]), reverse=True)

        by_episode: list[dict[str, Any]] = []
        for eid, agg in ep_agg.items():
            em = ep_map.get(eid) or {"title": eid, "slug": eid, "project_id": agg["project_id"]}
            pid = em["project_id"] or agg["project_id"]
            pm = proj_map.get(pid) or {"name": pid, "slug": pid}
            n_pr = agg["pr_n"]
            by_episode.append({
                "episode_id": eid,
                "project_id": pid,
                "project_name": pm["name"] or pid,
                "episode_title": em["title"] or eid,
                "views_count": agg["views"],
                "unique_viewers": len(agg["uv"]),
                "hook_3s_rate": round(agg["h3"] * 100 / max(1, agg["h3_base"]), 1),
                "retention_30s_rate": round(agg["s30"] * 100 / max(1, agg["s30_base"]), 1),
                "hook_3s_samples": agg["h3_base"],
                "retention_30s_samples": agg["s30_base"],
                "completion_rate": round(agg["comp"] / n_pr * 100.0, 1) if n_pr > 0 else 0.0,
                "avg_watch_sec": round(agg["w_sum"] / n_pr, 1) if n_pr > 0 else 0.0,
                "full_watch_rate": round(agg.get("full", 0) * 100 / max(1, n_pr), 1),
                "continued_next_count": agg["cont"],
                "sequel_rate": round(agg["cont"] / n_pr * 100.0, 1) if n_pr > 0 else 0.0,
            })
        by_episode.sort(key=lambda x: (x["views_count"], x["completion_rate"]), reverse=True)

        day_buckets: dict[str, dict[str, Any]] = {}
        for offset in range(min(win_days, 30) - 1, -1, -1):
            day_str = time.strftime("%Y-%m-%d", time.localtime(now - offset * 86400.0))
            day_buckets[day_str] = {"views": 0, "uv": set()}
        for r in period_evs:
            day_str = time.strftime("%Y-%m-%d", time.localtime(float(r["created_at"] or 0.0)))
            if day_str in day_buckets:
                day_buckets[day_str]["views"] += 1
                day_buckets[day_str]["uv"].add(r["visitor_hash"])
        daily_trend = [
            {"date": d_str, "views": b["views"], "uv": len(b["uv"])}
            for d_str, b in day_buckets.items()
        ]
        retention_funnel = [
            {"stage": "play", "label": "开始播放", "count": funnel_base, "rate": 100.0 if funnel_base > 0 else 0.0},
            {"stage": "hook_3s", "label": "3秒钩子留存", "count": hook_3s_n, "rate": hook_3s_rate, "base": hook_3s_base},
            {"stage": "stay_30s", "label": "30秒剧情留存", "count": stay_30s_n, "rate": retention_30s_rate, "base": stay_30s_base},
            {"stage": "complete", "label": "观看至片尾", "count": full_n, "rate": full_watch_rate},
            {"stage": "sequel", "label": "首集看完后 24 小时内进入次集并观看至少 3 秒",
             "count": sequence["ep2_after_finish_24h_uv"], "rate": sequence["ep2_after_finish_24h_rate"],
             "base": sequence["ep1_finished_uv"]},
        ]

        return {
            "days": win_days,
            "summary": {
                "total_views": total_views,
                "unique_viewers": len(all_uv),
                "period_views": period_views,
                "period_uv": period_uv,
                "hook_3s_rate": hook_3s_rate,
                "retention_30s_rate": retention_30s_rate,
                "hook_3s_samples": hook_3s_base,
                "retention_30s_samples": stay_30s_base,
                "hook_3s_uv": len(hook_visitors),
                "retention_30s_uv": len(stay_visitors),
                "retention_50pct_rate": retention_50pct_rate,
                "avg_completion_rate": avg_completion_rate,
                "avg_watch_sec": avg_watch_sec,
                "sequel_conversion_rate": sequel_conversion_rate,
                "full_watch_rate": full_watch_rate,
                "progress_samples": pr_total,
                **sequence,
                "mobile_ratio": mobile_ratio,
                "mobile_views": mobile_views,
                "desktop_views": desktop_views,
            },
            "retention_funnel": retention_funnel,
            "device_breakdown": [
                {"device": "mobile", "label": "移动端", "views": mobile_views, "pct": mobile_ratio},
                {
                    "device": "desktop",
                    "label": "桌面端",
                    "views": desktop_views,
                    "pct": round(100.0 - mobile_ratio, 1) if total_views > 0 else 0.0,
                },
            ],
            "by_drama": by_drama[:40],
            "by_episode": by_episode[:60],
            "daily_trend": daily_trend,
        }
