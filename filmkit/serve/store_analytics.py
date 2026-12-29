"""StudioStore 数据分析、观看留存与外部平台战报仓储混入模块（v6.2.0 从 studio_store.py 拆分独立）。"""
from __future__ import annotations

import re
import time
import uuid
from typing import Any


class StudioAnalyticsMixin:
    """负责 usage_logs 成本审计、公开放映厅观看留存漏斗及外部平台战报存取。"""

    def record_external_platform_metric(
        self,
        project_id: str,
        *,
        platform: str,
        views: int,
        hook_3s_rate: float = 0.0,
        retention_30s_rate: float = 0.0,
        completion_rate: float = 0.0,
        avg_watch_sec: float = 0.0,
        likes: int = 0,
        shares: int = 0,
        comments: int = 0,
        episode_id: str = "",
        note: str = "",
    ) -> dict[str, Any]:
        mid = f"extm_{uuid.uuid4().hex[:10]}"
        now = time.time()
        plat = str(platform or "weixin_channels").strip().lower()
        row = {
            "id": mid,
            "project_id": str(project_id),
            "episode_id": str(episode_id or ""),
            "platform": plat,
            "views": max(0, int(views or 0)),
            "hook_3s_rate": round(max(0.0, min(100.0, float(hook_3s_rate or 0.0))), 2),
            "retention_30s_rate": round(max(0.0, min(100.0, float(retention_30s_rate or 0.0))), 2),
            "completion_rate": round(max(0.0, min(100.0, float(completion_rate or 0.0))), 2),
            "avg_watch_sec": round(max(0.0, float(avg_watch_sec or 0.0)), 1),
            "likes": max(0, int(likes or 0)),
            "shares": max(0, int(shares or 0)),
            "comments": max(0, int(comments or 0)),
            "note": str(note or "")[:240],
            "recorded_at": now,
        }
        with self._lock:
            self._conn.execute(
                "INSERT INTO external_platform_metrics "
                "(id, project_id, episode_id, platform, views, hook_3s_rate, retention_30s_rate, "
                "completion_rate, avg_watch_sec, likes, shares, comments, note, recorded_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    row["id"], row["project_id"], row["episode_id"], row["platform"],
                    row["views"], row["hook_3s_rate"], row["retention_30s_rate"],
                    row["completion_rate"], row["avg_watch_sec"],
                    row["likes"], row["shares"], row["comments"], row["note"], row["recorded_at"],
                ),
            )
            self._conn.commit()
        return row

    def list_external_platform_metrics(
        self,
        project_id: str | None = None,
        *,
        days: int = 90,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        since = time.time() - max(1, int(days or 90)) * 86400.0
        lim = max(1, min(1000, int(limit or 200)))
        with self._lock:
            if project_id:
                rows = self._conn.execute(
                    "SELECT * FROM external_platform_metrics "
                    "WHERE project_id = ? AND recorded_at >= ? ORDER BY recorded_at DESC LIMIT ?",
                    (str(project_id), since, lim),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM external_platform_metrics "
                    "WHERE recorded_at >= ? ORDER BY recorded_at DESC LIMIT ?",
                    (since, lim),
                ).fetchall()
        return [dict(r) for r in rows]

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
        with self._lock:
            self._conn.execute(
                "INSERT INTO watch_progress("
                "visitor_hash,episode_id,project_id,max_pct,watched_sec,duration_sec,completed,continued_next,device_type,updated_at"
                ") VALUES(?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(visitor_hash, episode_id) DO UPDATE SET "
                "max_pct=MAX(watch_progress.max_pct, excluded.max_pct), "
                "watched_sec=MAX(watch_progress.watched_sec, excluded.watched_sec), "
                "duration_sec=MAX(watch_progress.duration_sec, excluded.duration_sec), "
                "completed=MAX(watch_progress.completed, excluded.completed), "
                "continued_next=MAX(watch_progress.continued_next, excluded.continued_next), "
                "device_type=excluded.device_type, "
                "updated_at=excluded.updated_at",
                (vis, episode_id, project_id, round(eff_pct, 2), round(w_sec, 2), round(d_sec, 2), comp, cont, dev, now),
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
        with self._lock:
            ev_rows = [
                dict(r)
                for r in self._conn.execute(
                    "SELECT project_id, episode_id, visitor_hash, device_type, created_at FROM watch_events"
                ).fetchall()
            ]
            pr_rows = [
                dict(r)
                for r in self._conn.execute(
                    "SELECT project_id, episode_id, visitor_hash, max_pct, watched_sec, duration_sec, "
                    "completed, continued_next, device_type, updated_at FROM watch_progress"
                ).fetchall()
            ]
            proj_map = {
                str(r["id"]): {"name": str(r["name"] or ""), "slug": str(r["slug"] or "")}
                for r in self._conn.execute("SELECT id, name, slug FROM projects").fetchall()
            }
            ep_map = {
                str(r["id"]): {
                    "title": str(r["title"] or ""),
                    "slug": str(r["slug"] or ""),
                    "project_id": str(r["project_id"] or ""),
                    "created_at": float(r["created_at"] or 0.0),
                }
                for r in self._conn.execute("SELECT id, title, slug, project_id, created_at FROM episodes").fetchall()
            }

        if allowed_project_ids is not None:
            ev_rows = [r for r in ev_rows if r["project_id"] in allowed_project_ids]
            pr_rows = [r for r in pr_rows if r["project_id"] in allowed_project_ids]

        total_views = len(ev_rows)
        all_uv = {r["visitor_hash"] for r in ev_rows}
        period_evs = [r for r in ev_rows if float(r["created_at"] or 0.0) >= since]
        period_views = len(period_evs)
        period_uv = len({r["visitor_hash"] for r in period_evs})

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
        hook_3s_n = sum(
            1 for r in pr_rows if float(r["watched_sec"] or 0.0) >= 3.0 or float(r["max_pct"] or 0.0) >= 5.0
        )
        stay_30s_n = sum(
            1 for r in pr_rows if float(r["watched_sec"] or 0.0) >= 30.0 or float(r["max_pct"] or 0.0) >= 50.0
        )
        mid_50pct_n = sum(1 for r in pr_rows if float(r["max_pct"] or 0.0) >= 50.0)
        comp_total_n = sum(1 for r in pr_rows if int(r["completed"] or 0) > 0)
        cont_total_n = sum(1 for r in pr_rows if int(r["continued_next"] or 0) > 0)
        funnel_base = max(total_views, pr_total)
        hook_3s_rate = round((hook_3s_n / pr_total) * 100.0, 1) if pr_total > 0 else 0.0
        retention_30s_rate = round((stay_30s_n / pr_total) * 100.0, 1) if pr_total > 0 else 0.0
        retention_50pct_rate = round((mid_50pct_n / pr_total) * 100.0, 1) if pr_total > 0 else 0.0

        proj_eps_sorted: dict[str, list[tuple[int, float, str, str]]] = {}
        for eid_k, em_v in ep_map.items():
            pid_k = em_v["project_id"]
            if not pid_k:
                continue
            slug_l = em_v["slug"].lower()
            if "full" in slug_l or "compilation" in slug_l or "heji" in slug_l:
                continue
            m_ep = re.search(r"(?:ep|e)0*(\d+)", slug_l) or re.search(r"第\s*0*(\d+)\s*集", em_v["title"])
            ep_num = int(m_ep.group(1)) if m_ep else 9999
            proj_eps_sorted.setdefault(pid_k, []).append((ep_num, float(em_v.get("created_at") or 0.0), slug_l, eid_k))
        proj_ep1_id: dict[str, str] = {}
        proj_ep2_plus_ids: dict[str, set[str]] = {}
        for pid_k, items in proj_eps_sorted.items():
            items.sort(key=lambda x: (x[0], x[1], x[2]))
            if len(items) >= 2:
                proj_ep1_id[pid_k] = items[0][3]
                proj_ep2_plus_ids[pid_k] = {x[3] for x in items[1:]}

        proj_ep1_uv: dict[str, set[str]] = {}
        proj_ep2_uv: dict[str, set[str]] = {}
        for r in ev_rows:
            pid_k = str(r["project_id"])
            eid_k = str(r["episode_id"])
            vh = str(r["visitor_hash"])
            if proj_ep1_id.get(pid_k) == eid_k:
                proj_ep1_uv.setdefault(pid_k, set()).add(vh)
            elif eid_k in proj_ep2_plus_ids.get(pid_k, set()):
                proj_ep2_uv.setdefault(pid_k, set()).add(vh)
        ep1_uv_total = sum(len(s) for s in proj_ep1_uv.values())
        ep1_to_ep2_uv_total = sum(
            len(uv1 & proj_ep2_uv.get(pid_k, set())) for pid_k, uv1 in proj_ep1_uv.items()
        )
        ep1_to_ep2_rate = round((ep1_to_ep2_uv_total / ep1_uv_total) * 100.0, 1) if ep1_uv_total > 0 else 0.0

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
            is_h3 = 1 if (float(r["watched_sec"] or 0.0) >= 3.0 or float(r["max_pct"] or 0.0) >= 5.0) else 0
            is_s30 = 1 if (float(r["watched_sec"] or 0.0) >= 30.0 or float(r["max_pct"] or 0.0) >= 50.0) else 0
            d_ent = drama_agg.setdefault(
                pid, {"views": 0, "uv": set(), "pr_n": 0, "h3": 0, "s30": 0, "comp": 0, "cont": 0, "w_sum": 0.0}
            )
            d_ent["pr_n"] += 1
            d_ent["h3"] += is_h3
            d_ent["s30"] += is_s30
            d_ent["comp"] += int(r["completed"] or 0)
            d_ent["cont"] += int(r["continued_next"] or 0)
            d_ent["w_sum"] += float(r["watched_sec"] or 0.0)
            e_ent = ep_agg.setdefault(
                eid, {"project_id": pid, "views": 0, "uv": set(), "pr_n": 0, "h3": 0, "s30": 0, "comp": 0, "cont": 0, "w_sum": 0.0}
            )
            e_ent["pr_n"] += 1
            e_ent["h3"] += is_h3
            e_ent["s30"] += is_s30
            e_ent["comp"] += int(r["completed"] or 0)
            e_ent["cont"] += int(r["continued_next"] or 0)
            e_ent["w_sum"] += float(r["watched_sec"] or 0.0)

        by_drama: list[dict[str, Any]] = []
        for pid, agg in drama_agg.items():
            pm = proj_map.get(pid) or {"name": pid, "slug": pid}
            n_pr = agg["pr_n"]
            h3_r = round(agg["h3"] / n_pr * 100.0, 1) if n_pr > 0 else 0.0
            s30_r = round(agg["s30"] / n_pr * 100.0, 1) if n_pr > 0 else 0.0
            comp_r = round(agg["comp"] / n_pr * 100.0, 1) if n_pr > 0 else 0.0
            seq_r = round(agg["cont"] / n_pr * 100.0, 1) if n_pr > 0 else 0.0
            uv1 = proj_ep1_uv.get(pid, set())
            d_ep12_r = round(len(uv1 & proj_ep2_uv.get(pid, set())) / len(uv1) * 100.0, 1) if uv1 else seq_r
            hit_score = round(0.25 * h3_r + 0.25 * s30_r + 0.30 * comp_r + 0.20 * d_ep12_r, 1) if n_pr > 0 else 0.0
            by_drama.append({
                "project_id": pid,
                "project_name": pm["name"] or pid,
                "slug": pm["slug"] or pid,
                "views_count": agg["views"],
                "unique_viewers": len(agg["uv"]),
                "hook_3s_rate": h3_r,
                "retention_30s_rate": s30_r,
                "completion_rate": comp_r,
                "avg_watch_sec": round(agg["w_sum"] / n_pr, 1) if n_pr > 0 else 0.0,
                "sequel_rate": seq_r,
                "ep1_to_ep2_rate": d_ep12_r,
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
                "hook_3s_rate": round(agg["h3"] / n_pr * 100.0, 1) if n_pr > 0 else 0.0,
                "retention_30s_rate": round(agg["s30"] / n_pr * 100.0, 1) if n_pr > 0 else 0.0,
                "completion_rate": round(agg["comp"] / n_pr * 100.0, 1) if n_pr > 0 else 0.0,
                "avg_watch_sec": round(agg["w_sum"] / n_pr, 1) if n_pr > 0 else 0.0,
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
            {"stage": "hook_3s", "label": "3秒钩子留存", "count": hook_3s_n, "rate": hook_3s_rate},
            {"stage": "stay_30s", "label": "30秒剧情留存", "count": stay_30s_n, "rate": retention_30s_rate},
            {"stage": "complete", "label": "单集完播(≥85%)", "count": comp_total_n, "rate": avg_completion_rate},
            {"stage": "sequel", "label": "追更连播下集", "count": cont_total_n, "rate": sequel_conversion_rate},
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
                "retention_50pct_rate": retention_50pct_rate,
                "avg_completion_rate": avg_completion_rate,
                "avg_watch_sec": avg_watch_sec,
                "sequel_conversion_rate": sequel_conversion_rate,
                "ep1_to_ep2_rate": ep1_to_ep2_rate,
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
