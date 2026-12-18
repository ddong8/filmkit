#!/usr/bin/env python3
"""serve 回归冒烟:改 filmkit/serve/ 后跑这个,不烧卡、不连 ComfyUI,秒级出结果。

    python scripts/serve_smoke.py

覆盖(都是之前真机验证过的行为,固化下来防回归):
  A. store 状态机      add/claim 幂等/cancel/retry/finish/recover/delete
  B. 调度并发规则      同实例互斥 + 全局上限 + 优先级
  C. 失败自动重试      失败后成功即停 / 一直失败到上限落 failed
  F. 显存感知调度      峰值估算 + 空闲显存门(fake 值)+ 不足不 spawn
  D. HTTP API          首页/tasks/configs/submit/批量提交/无效 submit 400/cancel
  E. SSE 广播          订阅/发布/退订

全标准库 + 临时目录,退出码 0 = 全过。
"""
import json
import os
import socket
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from filmkit.serve.store import TaskStore          # noqa: E402
from filmkit.serve import scheduler as S          # noqa: E402
from filmkit.serve.server import FilmServer, SSEHub  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
FAILS = []


def check(name, cond, detail=""):
    ok = "PASS" if cond else "FAIL"
    print(f"  [{ok}] {name}" + (f"  {detail}" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


# ---------------- A. store 状态机 ----------------
def test_store():
    print("\nA. store 状态机")
    d = tempfile.mkdtemp()
    s = TaskStore(os.path.join(d, "t.db"))
    t = s.add_task("demo", "title: demo\nshots: []", "http://h:1", "w")
    check("add -> queued", t["status"] == "queued")
    check("首次 claim 成功", s.claim(t["id"]) is True)
    check("二次 claim 拒绝(幂等)", s.claim(t["id"]) is False)
    check("cancel running 成功", s.cancel(t["id"]) is True)
    check("retry 终态回 queued", s.retry(t["id"]) is True)
    check("re-claim 成功", s.claim(t["id"]) is True)
    s.finish(t["id"], "succeeded", exit_code=0, final_output="films/x/x.mp4")
    g = s.get(t["id"])
    check("finish succeeded", g["status"] == "succeeded" and g["final_output"])
    t2 = s.add_task("r", "x", "h", "w"); s.claim(t2["id"])
    check("requeue running 回 queued",
          s.requeue(t2["id"], error="fault") is True and s.get(t2["id"])["status"] == "queued")
    # 只有租约过期后的任务才能回收
    t3 = s.add_task("run", "x", "h", "w"); s.claim(t3["id"])
    check("recover 不抢活跃任务", not s.recover())
    from unittest.mock import patch
    import time
    with patch("filmkit.serve.store.time.time", return_value=time.time()+100):
        rec = s.recover()
    check("recover 回收 running -> queued",
          t3["id"] in rec and s.get(t3["id"])["status"] == "queued")
    check("delete 删记录", s.delete(t3["id"]) is True)
    s.close()


# ---------------- B. 调度并发规则 ----------------
def test_sched_rules():
    print("\nB. 调度并发规则(同实例互斥 + 全局上限 + 优先级)")
    d = tempfile.mkdtemp()
    store = TaskStore(os.path.join(d, "t.db"))
    sc = S.Scheduler(store, ROOT, workers=2, vram_check=False)
    sc._spawn = lambda tid, lp, slot: None
    sc._active['A'] = {'host': 'http://h:1', 'slot': 'http://h:1'}
    sc._active['B'] = {'host': 'http://h:2', 'slot': 'http://h:2'}
    t1 = sc.submit("same-host", "x", "http://h:1", "w")      # 与 A 同实例
    t2 = sc.submit("new-host", "x", "http://h:3", "w2", priority=9)  # 新实例 + 高优先级
    sc._dispatch_once()
    check("满员(workers=2)时都排队",
          store.get(t1["id"])["status"] == "queued" and store.get(t2["id"])["status"] == "queued")
    del sc._active['A']   # 释放 h:1;但 t2(优先级9) 应优先于 t1(0)
    sc._dispatch_once()
    check("高优先级先抢槽", store.get(t2["id"])["status"] == "running")
    check("低优先级仍排队", store.get(t1["id"])["status"] == "queued")
    del sc._active['B']
    sc._dispatch_once()
    check("再释放后补位", store.get(t1["id"])["status"] == "running")
    store.close()


# ---------------- C. 失败自动重试 ----------------
def test_retry():
    print("\nC. 失败自动重试(max_attempts)")
    d = tempfile.mkdtemp()
    store = TaskStore(os.path.join(d, "t.db"))
    sc = S.Scheduler(store, ROOT, workers=2, max_attempts=3, vram_check=False,
                     log=lambda *a: None)

    def drive(fail_times):
        from unittest.mock import patch
        calls = {"n": 0}
        class FakeWorker:
            def __init__(self, task, root, broadcast, python=None):
                self.task = task; self.cancel_event = threading.Event()
            def request_cancel(self): self.cancel_event.set()
            def run(self):
                calls["n"] += 1
                if calls["n"] <= fail_times:
                    return {"status": "failed", "exit_code": 1, "final_output": None,
                            "error": f"fault #{calls['n']}"}
                return {"status": "succeeded", "exit_code": 0, "final_output": "films/x/x.mp4",
                        "error": None}
        t = store.add_task("r", "x", "http://h:1", "w")
        with patch.object(S, "Worker", FakeWorker):
            for _ in range(60):
                sc._dispatch_once()
                if store.get(t["id"])["status"] in ("succeeded", "failed"):
                    break
                time.sleep(0.2)
        g = store.get(t["id"])
        return g["status"], g.get("attempts", 0), calls["n"]

    st, att, n = drive(2)   # 失败 2 次后成功
    check("失败2次后成功 -> succeeded", st == "succeeded", st)
    check("成功即停(worker 调 3 次)", n == 3, f"n={n}")
    check("attempts 累加到 3", att == 3, f"att={att}")

    st, att, n = drive(99)  # 一直失败
    check("一直失败 -> failed(不无限重试)", st == "failed", st)
    check("到上限即停(worker 只调 3 次)", n == 3, f"n={n}")
    store.close()


# ---------------- 显存感知调度 ----------------
def test_vram():
    print("\nF. 显存感知调度(fake 显存值,不连真机)")
    from filmkit.pipeline import budget as B
    d = tempfile.mkdtemp()
    store = TaskStore(os.path.join(d, "t.db"))
    sc = S.Scheduler(store, ROOT, workers=2, vram_check=True,
                     vram_margin_gb=2.0, log=lambda *a: None)
    h3 = "title: x\nengine: h3\nwidth: 832\nheight: 480\nlength: 39\nupscale: false\nshots:\n  - prompt: demo\n"

    # 峰值估算(复用 budget 实测系数)
    check("H3 峰值 19.5", abs(sc._est_peak({"config_text": h3}) - B.H3_PEAK_GB) < 0.01)
    up = h3.replace("upscale: false", "upscale: true")
    check("H3+超分 峰值 20.3", abs(sc._est_peak({"config_text": up}) - B.UPSCALE_PEAK_GB) < 0.01)

    # 显存门(fake free):22G>=21.5 派 / 20G<21.5 暂缓 / None 暂缓
    task = {"config_text": h3, "host": "http://h:1"}
    sc._vram_cache = {"http://h:1": (22.0, time.time())}
    check("空闲 22G >= 需 21.5G -> 派", sc._vram_ok(task) is True)
    sc._vram_cache = {"http://h:1": (20.0, time.time())}
    check("空闲 20G < 需 21.5G -> 暂缓", sc._vram_ok(task) is False)
    sc._vram_cache = {"http://h:1": (None, time.time())}
    check("空闲 None(不可达)-> 暂缓", sc._vram_ok(task) is False)

    # 调度集成:显存不足不 spawn,够了才 spawn
    spawned = []
    sc._spawn = lambda tid, lp, slot: spawned.append(tid)
    t = store.add_task("x", h3, "http://h:1", "w")
    sc._vram_cache = {"http://h:1": (20.0, time.time())}
    sc._dispatch_once()
    check("显存不足 -> 不 spawn(仍 queued)",
          t["id"] not in spawned and store.get(t["id"])["status"] == "queued")
    sc._vram_cache = {"http://h:1": (22.0, time.time())}
    sc._dispatch_once()
    check("显存够 -> spawn", t["id"] in spawned, f"spawned={spawned}")
    store.close()


# ---------------- D/E. HTTP API + SSE ----------------
def test_http():
    print("\nD. HTTP API  +  E. SSE 广播")
    port = free_port()
    # serve 根用隔离的临时目录:不能直接用 ROOT,否则会和正式 serve 共用
    # 仓库根的 .filmkit_serve/queue.db,库里历史任务会让「队列应为空」断言挂。
    tmp_root = tempfile.mkdtemp(prefix="filmkit_smoke_")
    # configs 端点读 <root>/configs,把仓库的 configs 复制进来供测试用
    import shutil
    shutil.copytree(ROOT / "configs", Path(tmp_root) / "configs")
    srv = FilmServer(tmp_root, port=port, workers=2, vram_check=False, auth_password="", log=lambda *a: None)
    # 不让真实任务起 make_film:spawn 记下来但不起进程
    spawned = []
    srv.scheduler._spawn = lambda tid, lp, slot: spawned.append(tid)
    srv.start()
    threading.Thread(target=srv.run_forever, daemon=True).start()
    time.sleep(0.6)
    base = f"http://127.0.0.1:{port}"

    def get(p):
        with urllib.request.urlopen(base + p, timeout=5) as r:
            return r.status, r.read().decode("utf-8", "replace")

    code, body = get("/")
    check("GET / 返回首页", code == 200 and "filmkit" in body.lower())
    code, body = get("/api/tasks")
    check("GET /api/tasks", code == 200 and json.loads(body)["tasks"] == [])
    code, body = get("/api/configs")
    check("GET /api/configs 列配置", code == 200 and len(json.loads(body)["files"]) >= 1)

    # 提交一个有效任务
    cfg = open(ROOT / "configs" / "malang_test.yaml", encoding="utf-8").read()
    payload = json.dumps({"title": "smoke", "host": "http://127.0.0.1:8188",
                          "priority": 0, "config_text": cfg}).encode()
    req = urllib.request.Request(base + "/api/tasks", data=payload,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            j = json.loads(r.read().decode())
            tid = j["task"]["id"]
            check("POST submit -> 201 queued", r.status == 201 and j["task"]["status"] == "queued")
    except urllib.error.HTTPError as e:
        check("POST submit -> 201 queued", False, f"{e.code} {e.read().decode()[:120]}")
        srv.stop(); return

    # 等调度把它 claim + spawn
    time.sleep(2.5)
    check("调度器已 spawn 该任务", tid in spawned, f"spawned={spawned}")
    code, body = get(f"/api/task?id={tid}")
    t = json.loads(body)
    check("GET /api/task 返回详情+config", code == 200 and "config_text" in t)

    # 无效 submit -> 400
    bad = json.dumps({"title": "bad", "config_text": "no_title: 1"}).encode()
    req2 = urllib.request.Request(base + "/api/tasks", data=bad,
                                  headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req2, timeout=5)
        check("无效 config -> 400", False, "expected 400")
    except urllib.error.HTTPError as e:
        check("无效 config -> 400", e.code == 400)

    # 取消(此时 running 或 queued,都能落到 canceled)
    req3 = urllib.request.Request(base + f"/api/cancel?id={tid}", data=b"", method="POST")
    try:
        with urllib.request.urlopen(req3, timeout=5) as r:
            cj = json.loads(r.read().decode())
            check("POST cancel -> 200", r.status == 200)
            check("cancel 后状态 canceled",
                  (cj.get("task") or {}).get("status") == "canceled", str(cj)[:100])
    except urllib.error.HTTPError as e:
        check("POST cancel -> 200", False, f"{e.code} {e.read().decode()[:120]}")

    # ---- 批量提交 ----
    def post(path, body):
        req = urllib.request.Request(base + path, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode() or "{}")

    single = ("title: a1\nshots:\n  - {seed:1,length:39,prompt: x}\n")
    code, j = post("/api/tasks", {"host": "http://h:1", "config_text": single})
    check("单份 submit 仍返回 task(向后兼容)", code == 201 and "task" in j, f"{code}")
    multi = ("title: m1\nshots:\n  - {seed:1,length:39,prompt: a}\n---\n"
             "title: m2\nshots:\n  - {seed:2,length:39,prompt: b}\n---\n"
             "title: m3\nshots:\n  - {seed:3,length:39,prompt: c}\n")
    code, j = post("/api/tasks", {"host": "http://h:1", "priority": 5, "config_text": multi})
    check("多份(--- 分隔)submit -> created=3", code == 201 and j.get("created") == 3, f"{code} {j.get('created')}")
    check("多份返回 3 个 task 且标题对", [t["title"] for t in j.get("tasks", [])] == ["m1", "m2", "m3"],
          str([t.get("title") for t in j.get("tasks", [])]))
    code, j = post("/api/tasks/batch", {"items": [
        {"title": "b1", "config_text": single, "host": "http://h:2"},
        {"title": "b2", "config_text": single, "host": "http://h:3"},
    ]})
    check("/api/tasks/batch -> created=2 且 host 独立",
          code == 201 and j.get("created") == 2 and
          [t["host"] for t in j.get("tasks", [])] == ["http://h:2", "http://h:3"], f"{code}")
    code, j = post("/api/tasks", {"host": "h", "config_text": "   "})
    check("空 config -> 400", code == 400, f"{code}")
    code, j = post("/api/tasks", {"host": "h", "config_text": "shots:\n  - {seed:1,length:39,prompt:a}\n---\ntitle:ok\nshots:\n  - {seed:2,length:39,prompt:b}\n"})
    check("多份缺 title -> 400", code == 400, f"{code}")
    code, j = post("/api/tasks/batch", {"items": []})
    check("batch 空 items -> 400", code == 400, f"{code}")

    # SSE 广播
    h = srv.hub
    q = h.subscribe("xyz")
    h.publish("xyz", "hello")
    check("SSE 订阅收到广播", q.get_nowait() == "hello")
    h.unsubscribe("xyz", q)
    h.publish("xyz", "after-unsub")
    check("退订后不再收到", q.empty())

    srv.stop()


def main():
    t0 = time.time()
    test_store()
    test_sched_rules()
    test_retry()
    test_vram()
    test_http()
    print(f"\n{'='*40}")
    if FAILS:
        print(f"SMOKE FAIL:{len(FAILS)} 项未过 -> {FAILS}")
        sys.exit(1)
    print(f"SMOKE PASS:全部通过 ({time.time()-t0:.1f}s)")


if __name__ == "__main__":
    main()
