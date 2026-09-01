"""Web 面板:提交任务 / 看队列 / 实时日志(SSE) / 取消 / 在线播成片。

全标准库(http.server + 队列广播),不引 flask。ThreadingHTTPServer 起一个,
worker 的日志行经 Scheduler._broadcast -> SSE hub -> 推给每个订阅了该任务的连接。
"""
import json
import queue
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

from filmkit.serve.scheduler import Scheduler
from filmkit.serve.store import TaskStore

_ID = re.compile(r"^[0-9a-f]{8,}$")


def _split_configs(text):
    """把一份 yaml 文本(可含 --- 分隔的多文档)拆成 [(title, config_text), ...]。

    每个文档都要有 title 和 shots;title 缺了用文档序号兜底。
    返回 (docs, error):error 非空则 docs 为 None(yaml 本身解析失败)。
    """
    import yaml
    try:
        raw_docs = list(yaml.safe_load_all(text))
    except yaml.YAMLError as e:
        return None, f"config 不是合法 yaml: {e}"
    docs, empty = [], 0
    for d in raw_docs:
        if not d or not isinstance(d, dict):
            continue
        shots = d.get("shots")
        if not shots:
            return None, "config 里必须有非空的 shots 列表"
        title = str(d.get("title") or "").strip()
        empty += 1
        if not title:
            return None, f"第 {empty} 份配置缺 title"
        docs.append((title, d))
    if not docs:
        return None, "config 为空或没有有效的 shots"
    return docs, None


def _doc_config_text(doc):
    """把解析后的文档重新序列化成 config 文本(批量拆分时每个任务存自己的那份)。"""
    import yaml
    return yaml.safe_dump(doc, allow_unicode=True, sort_keys=False)


class SSEHub:
    """每个 task_id 一组订阅者;广播某任务的日志行给它的订阅者。"""

    def __init__(self):
        self._subs = {}
        self._lock = threading.Lock()

    def subscribe(self, task_id):
        q = queue.Queue(maxsize=1000)
        with self._lock:
            self._subs.setdefault(task_id, set()).add(q)
        return q

    def unsubscribe(self, task_id, q):
        with self._lock:
            s = self._subs.get(task_id)
            if s:
                s.discard(q)

    def publish(self, task_id, text):
        with self._lock:
            subs = list(self._subs.get(task_id, ()))
        for q in subs:
            try:
                q.put_nowait(text)
            except queue.Full:
                pass


class FilmServer:
    def __init__(self, root, port=8765, workers=2, max_attempts=3,
                 vram_check=True, vram_margin_gb=2.0, db_name="queue.db", log=None):
        self.root = Path(root).resolve()
        self.port = port
        self.log = log or (lambda *a, **k: None)
        base = self.root / ".filmkit_serve"
        self.store = TaskStore(base / db_name)
        self.hub = SSEHub()
        self.scheduler = Scheduler(self.store, self.root, workers=workers,
                                   max_attempts=max_attempts, vram_check=vram_check,
                                   vram_margin_gb=vram_margin_gb, log=self.log)
        self.scheduler._sse = self.hub.publish
        self._httpd = None

    def start(self):
        self.scheduler.start()
        handler = _make_handler(self)
        self._httpd = ThreadingHTTPServer(("0.0.0.0", self.port), handler)
        self._httpd.daemon_threads = True
        self.log(f"  Web 面板: http://127.0.0.1:{self.port}")
        self.log(f"  队列库: {self.store.db_path}")

    def run_forever(self):
        self._httpd.serve_forever()

    def stop(self):
        self.scheduler.stop()
        if self._httpd:
            self._httpd.shutdown()
            self._httpd.server_close()
        self.store.close()

    # ---------- 供 handler 调用的数据接口 ----------
    def public_task(self, t):
        d = dict(t)
        d.pop("config_text", None)   # 列表里不吐整份 config,减小体积
        return d


def _make_handler(srv: "FilmServer"):
    class Handler(BaseHTTPRequestHandler):
        server_version = "filmkit/1.0"

        # ---------- 基础 ----------
        def log_message(self, *a):   # 静默默认访问日志,改用 srv.log 的关键行
            pass

        def _send(self, code, body, ctype="application/json; charset=utf-8", extra=None):
            data = body if isinstance(body, bytes) else body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Access-Control-Allow-Origin", "*")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)

        def _json(self, code, obj):
            self._send(code, json.dumps(obj, ensure_ascii=False))

        def _body_json(self):
            n = int(self.headers.get("Content-Length") or 0)
            if not n:
                return {}
            try:
                return json.loads(self.rfile.read(n).decode("utf-8"))
            except (OSError, json.JSONDecodeError):
                return {}

        def _tid(self):
            q = parse_qs(urlparse(self.path).query)
            v = (q.get("id") or [""])[0]
            return v if _ID.match(v) else None

        # ---------- 路由 ----------
        def do_GET(self):
            path = urlparse(self.path).path
            try:
                if path in ("/", "/index.html"):
                    return self._index()
                if path == "/api/tasks":
                    return self._json(200, {"tasks": [srv.public_task(t)
                                                      for t in srv.store.list_tasks()]})
                if path == "/api/task":
                    return self._task(self._tid())
                if path == "/api/log":
                    return self._sse_log(self._tid())
                if path == "/api/film":
                    return self._serve_film(self._tid())
                if path == "/api/configs":
                    return self._configs()
                return self._json(404, {"error": "not found"})
            except Exception as e:
                return self._json(500, {"error": str(e)})

        def do_POST(self):
            path = urlparse(self.path).path
            try:
                if path == "/api/tasks":
                    return self._submit()
                if path == "/api/tasks/batch":
                    return self._submit_batch()
                if path == "/api/cancel":
                    return self._action(self._tid(), "cancel")
                if path == "/api/retry":
                    return self._action(self._tid(), "retry")
                if path == "/api/delete":
                    return self._action(self._tid(), "delete")
                return self._json(404, {"error": "not found"})
            except Exception as e:
                import traceback; traceback.print_exc()
                return self._json(500, {"error": str(e)})

        def do_DELETE(self):
            return self._action(self._tid(), "delete")

        def do_OPTIONS(self):
            self._send(204, b"", extra={"Access-Control-Allow-Methods": "GET,POST,DELETE,OPTIONS",
                                        "Access-Control-Allow-Headers": "Content-Type"})

        # ---------- 端点 ----------
        def _index(self):
            html = Path(__file__).with_name("ui.html").read_text(encoding="utf-8")
            self._send(200, html, "text/html; charset=utf-8")

        def _task(self, tid):
            if not tid:
                return self._json(400, {"error": "需要 id"})
            t = srv.store.get(tid)
            if not t:
                return self._json(404, {"error": "没有这个任务"})
            out = srv.public_task(t)
            out["config_text"] = t["config_text"]   # 详情页才给整份 config
            return self._json(200, out)

        def _submit(self):
            body = self._body_json()
            host = (body.get("host") or "").strip() or "http://127.0.0.1:8188"
            priority = int(body.get("priority") or 0)
            config_text = body.get("config_text") or ""
            if not config_text.strip():
                return self._json(400, {"error": "config 不能空"})
            docs, err = _split_configs(config_text)
            if err:
                return self._json(400, {"error": err})
            workdir = (body.get("workdir") or "").strip()
            # 单份:沿用旧行为(返回 task);多份(--- 分隔):批量入队(返回 tasks)
            if len(docs) == 1:
                title = docs[0][0]
                wd = workdir or f"films/{title}"
                task = srv.scheduler.submit(title, config_text, host, wd, priority)
                return self._json(201, {"task": srv.public_task(task)})
            created, failed = srv.scheduler.submit_many(
                [{"title": t, "config_text": _doc_config_text(d), "host": host,
                  "workdir": workdir or f"films/{t}", "priority": priority}
                 for t, d in docs])
            return self._json(201, {"tasks": [srv.public_task(t) for t in created],
                                    "failed": failed,
                                    "created": len(created), "total": len(docs)})

        def _submit_batch(self):
            body = self._body_json()
            items = body.get("items")
            if not isinstance(items, list) or not items:
                return self._json(400, {"error": "items 必须是非空数组"})
            created, failed = srv.scheduler.submit_many(items)
            return self._json(201, {"tasks": [srv.public_task(t) for t in created],
                                    "failed": failed,
                                    "created": len(created), "total": len(items)})

        def _action(self, tid, kind):
            if not tid:
                return self._json(400, {"error": "需要 id"})
            if kind == "cancel":
                t = srv.scheduler.cancel(tid)
                return self._json(200, {"task": srv.public_task(t) if t else None,
                                        "error": None if t else "没有这个任务"})
            ok = getattr(srv.store, kind)(tid)
            return self._json(200 if ok else 404, {"ok": bool(ok),
                                                   "error": None if ok else "没有这个任务或状态不符"})

        def _sse_log(self, tid):
            if not tid:
                return self._json(400, {"error": "需要 id"})
            t = srv.store.get(tid)
            if not t:
                return self._json(404, {"error": "没有这个任务"})
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()

            # 先把日志文件里已有的历史推一遍,再接实时
            lp = Path(t.get("log_path") or "")
            if lp.is_file():
                for line in lp.read_text(encoding="utf-8", errors="replace").splitlines():
                    self._sse_event(line)
            q = srv.hub.subscribe(tid)
            try:
                while True:
                    try:
                        line = q.get(timeout=15)
                        self._sse_event(line)
                    except queue.Empty:
                        self.wfile.write(b": keep-alive\n\n")
                        self.wfile.flush()
                    # 终态就结束流
                    if srv.store.get(tid)["status"] in ("succeeded", "failed", "canceled"):
                        self._sse_event("__DONE__")
                        break
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            finally:
                srv.hub.unsubscribe(tid, q)

        def _sse_event(self, text):
            self.wfile.write(f"data: {text}\n\n".encode("utf-8", "replace"))
            self.wfile.flush()

        def _serve_film(self, tid):
            t = srv.store.get(tid) if tid else None
            out = t.get("final_output") if t else None
            if not out:
                return self._json(404, {"error": "这个任务没有成片"})
            p = (srv.root / out).resolve()
            if not str(p).startswith(str(srv.root)) or not p.is_file():
                return self._json(404, {"error": "成片不存在"})
            self._send_file(p, "video/mp4")

        def _configs(self):
            """列 configs/ 下的 yaml,或 ?file= 取某份内容(供 Web 一键载入)。"""
            cfg_dir = srv.root / "configs"
            q = parse_qs(urlparse(self.path).query)
            fname = (q.get("file") or [""])[0]
            if fname:
                p = (cfg_dir / fname).resolve()
                if not str(p).startswith(str(cfg_dir)) or not p.is_file():
                    return self._json(404, {"error": "没有这个配置"})
                text = p.read_text(encoding="utf-8")
                title = ""
                try:
                    import yaml
                    title = (yaml.safe_load(text) or {}).get("title", "")
                except Exception:
                    pass
                return self._json(200, {"file": fname, "title": title, "content": text})
            files = sorted(p.name for p in cfg_dir.glob("*.yaml")) if cfg_dir.is_dir() else []
            files += sorted(p.name for p in cfg_dir.glob("*.yml")) if cfg_dir.is_dir() else []
            return self._json(200, {"files": files})

        def _send_file(self, p, ctype):
            data = p.read_bytes()
            self._send(200, data, ctype)

    return Handler


def serve(root, port=8765, workers=2, max_attempts=3, vram_check=True, vram_margin_gb=2.0, log=print):
    """起服务并阻塞运行(Ctrl-C 退出)。返回 server 句柄(测试可用)。"""
    vram_note = "显存感知开" if vram_check else "显存感知关"
    log(f"=== filmkit 出片队列 (workers={workers}, 同实例最多 1 个并行, "
        f"失败自动重试到 {max_attempts} 次, {vram_note}) ===")
    srv = FilmServer(root, port=port, workers=workers, max_attempts=max_attempts,
                     vram_check=vram_check, vram_margin_gb=vram_margin_gb, log=log)
    srv.start()
    try:
        srv.run_forever()
    except KeyboardInterrupt:
        log("\n关闭中…")
    finally:
        srv.stop()
    return srv
