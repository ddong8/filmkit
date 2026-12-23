"""ComfyUI HTTP 客户端(只用标准库,Windows / Linux / macOS 通用)。

编排器不碰 ComfyUI 的文件系统:提交图、等结果、下载产物、上传素材全走 HTTP,
所以 ComfyUI 跑在本机还是另一台机器都一样。
"""
import hashlib
import http.client
import json
import mimetypes
import os
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

DEFAULT_PORTS = (8188, 8189, 8000)


class ComfyError(RuntimeError):
    """ComfyUI 侧的错误(连不上 / HTTP 错误 / 任务失败)。"""


class ComfyUnreachable(ComfyError):
    """连不上后端 —— 通常是它崩了或正在重启,而不是这一镜本身有问题。

    单独分出来是因为处理方式完全不同:任务失败该跳过这一镜,连不上则应该
    等后端回来再重试同一镜。显存爆掉时 ComfyUI 是整个进程消失的,表现就是这个
    异常;若不区分,一次抖动会让剩下所有镜在几秒内全部"失败跳过"。
    继承 ComfyError,所以原有的 except ComfyError 照常兜得住。
    """


class ComfyClient:
    def __init__(self, host, client_id=None, timeout=60, stall_timeout=45.0):
        self.host = host.rstrip("/")
        self.client_id = client_id or os.environ.get("FILMKIT_COMFY_CLIENT_ID") or f"filmkit-{uuid.uuid4().hex[:8]}"
        self.timeout = timeout
        self.stall_timeout = max(10.0, float(stall_timeout))
        self._object_info = {}
        self._active_model_key = ""
        self._model_lock = threading.Lock()

    # ---------- 底层 ----------
    def _request(self, path, data=None, headers=None, method=None, timeout=None, raw=False):
        req = urllib.request.Request(self.host + path, data=data, headers=headers or {}, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as resp:
                body = resp.read()
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")
            if e.code in (408, 429, 502, 503, 504, 520, 521, 522, 523, 524, 525, 526, 530):
                raise ComfyUnreachable(f"{method or 'GET'} {path} -> HTTP {e.code} (网关/隧道瞬断)") from None
            raise ComfyError(f"{method or 'GET'} {path} -> HTTP {e.code}\n{detail[:4000]}") from None
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError) as e:
            raise ComfyUnreachable(f"{method or 'GET'} {path} 连接失败: {e}") from None
        if raw:
            return body
        return json.loads(body) if body else None

    def probe_alive(self, timeout=8.0):
        """独立短超时心跳探测，用于快速识别 Cloudflare 隧道半开死连接。"""
        try:
            self.get("/system_stats", timeout=timeout)
            return True
        except ComfyError:
            return False

    def get(self, path, **kw):
        return self._request(path, **kw)

    def post(self, path, obj, **kw):
        return self._request(path, data=json.dumps(obj).encode("utf-8"),
                             headers={"Content-Type": "application/json"}, method="POST", **kw)

    # ---------- 发现 ----------
    @classmethod
    def discover(cls, host=None, timeout=4):
        """按 显式指定 -> $COMFY_HOST -> 本机常用端口 的顺序找一个活着的 ComfyUI。"""
        candidates = []
        for h in (host, os.environ.get("COMFY_HOST")):
            if h:
                candidates.append(h if "://" in h else "http://" + h)
        if not candidates:
            candidates = [f"http://127.0.0.1:{p}" for p in DEFAULT_PORTS]
        errors = []
        for cand in candidates:
            client = cls(cand, timeout=timeout)
            try:
                client.system_stats()
            except ComfyError as e:
                errors.append(f"  {cand}: {e}")
                continue
            client.timeout = 60
            return client
        raise ComfyError("找不到可用的 ComfyUI,试过:\n" + "\n".join(errors) +
                         "\n用 --host http://<ip>:<port> 指定,或先把 ComfyUI 起起来。")

    # ---------- 元信息 ----------
    def system_stats(self):
        return self.get("/system_stats")

    def object_info(self, node=None):
        """取节点定义。整表很大(>1MB),所以按节点缓存着取。"""
        if node is None:
            return self.get("/object_info")
        if node not in self._object_info:
            try:
                info = self.get(f"/object_info/{urllib.parse.quote(node)}")
            except ComfyUnreachable:
                # 网关瞬断或隧道 DNS 尚未传播时切勿把 None 永久写进缓存，否则后续重试永远拿到空列表
                return None
            except ComfyError:
                info = None
            val = (info or {}).get(node) if info else None
            if val is not None:
                self._object_info[node] = val
            return val
        return self._object_info[node]

    def has_node(self, node):
        return self.object_info(node) is not None

    def combo_options(self, node, input_name):
        """某个 COMBO 输入的可选值 —— 用来发现服务端实际装了哪些权重。"""
        info = self.object_info(node)
        if not info:
            return []
        for section in ("required", "optional"):
            spec = info.get("input", {}).get(section, {}).get(input_name)
            if not spec:
                continue
            # 老格式: [[选项...], {...}];新格式(如 LatentUpscaleModelLoader): ["COMBO", {"options": [...]}]
            if isinstance(spec[0], list):
                return list(spec[0])
            if len(spec) > 1 and isinstance(spec[1], dict) and isinstance(spec[1].get("options"), list):
                return list(spec[1]["options"])
        return []

    # ---------- 文件进出 ----------
    def upload(self, path, subfolder="", overwrite=True, retries=4):
        """把本地文件塞进 ComfyUI 的 input 目录（带合理单次超时上限 + 隧道瞬断快退避重试，避免死等 600s）。"""
        path = Path(path)
        raw_bytes = path.read_bytes()
        boundary = "----filmkit" + uuid.uuid4().hex
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        parts = []
        for key, value in (("type", "input"), ("subfolder", subfolder),
                           ("overwrite", "true" if overwrite else "false")):
            parts.append((f"--{boundary}\r\n"
                          f'Content-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n').encode())
        safe_fname = path.name.replace("\\", "_").replace('"', "_")
        parts.append((f"--{boundary}\r\n"
                      f'Content-Disposition: form-data; name="image"; filename="{safe_fname}"\r\n'
                      f"Content-Type: {mime}\r\n\r\n").encode())
        parts.append(raw_bytes)
        parts.append(f"\r\n--{boundary}--\r\n".encode())
        body = b"".join(parts)
        size_mb = len(body) / (1024.0 * 1024.0)
        # 按体积动态设定单次超时（60s~240s），隧道半死时快速断掉重连而非卡死 10 分钟
        req_timeout = max(60.0, min(240.0, 60.0 + size_mb * 4.0))
        headers = {
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Content-Length": str(len(body)),
        }
        attempts = max(1, int(retries))
        for attempt in range(attempts):
            try:
                return self._request("/upload/image", data=body, headers=headers, method="POST", timeout=req_timeout)
            except ComfyUnreachable:
                if attempt + 1 >= attempts:
                    raise
                time.sleep(min(10.0, 1.5 * (2 ** attempt)))

    def upload_chunked_to_remote(
        self,
        path,
        remote_dest: str,
        exec_fn,
        *,
        chunk_mb: int = 70,
        threshold_mb: int = 80,
        overwrite: bool = True,
        log=None,
    ) -> dict:
        """大文件（如 >80MB 的 LoRA/权重）自动按 <=70MB 分片上传并在远端校验 SHA256 合并，彻底规避 Cloudflare 隧道 100MB HTTP 413 上限。"""
        src = Path(path)
        if not src.is_file():
            raise FileNotFoundError(f"待上传文件不存在: {src}")
        raw = src.read_bytes()
        sha = hashlib.sha256(raw).hexdigest()
        total_bytes = len(raw)
        chunk_bytes = max(1, int(chunk_mb)) * 1024 * 1024
        threshold_bytes = max(chunk_bytes, int(threshold_mb) * 1024 * 1024)
        part_names: list[str] = []
        if total_bytes <= threshold_bytes:
            up = self.upload(src, overwrite=overwrite)
            part_names.append(up["name"] if isinstance(up, dict) else str(up))
        else:
            stem = f"_chunk_{uuid.uuid4().hex[:8]}"
            with tempfile.TemporaryDirectory(prefix="filmkit_chunk_") as td:
                for idx, off in enumerate(range(0, total_bytes, chunk_bytes)):
                    slice_bytes = raw[off : off + chunk_bytes]
                    part_file = Path(td) / f"{stem}_{idx:03d}.bin"
                    part_file.write_bytes(slice_bytes)
                    up = self.upload(part_file, overwrite=True)
                    nm = up["name"] if isinstance(up, dict) else str(up)
                    part_names.append(nm)
                    if log:
                        log(f"[comfy:chunk] 已上传分片 {idx + 1} ({len(slice_bytes) / 1e6:.1f} MB) -> {nm}")
        reasm_code = (
            "import hashlib, os\n"
            f"parts = {part_names!r}\n"
            f"dst = {str(remote_dest)!r}\n"
            "os.makedirs(os.path.dirname(dst), exist_ok=True)\n"
            "h = hashlib.sha256()\n"
            "with open(dst, 'wb') as out:\n"
            "    for nm in parts:\n"
            "        fp = os.path.join('/content/ComfyUI/input', nm)\n"
            "        data = open(fp, 'rb').read()\n"
            "        out.write(data)\n"
            "        h.update(data)\n"
            "        try:\n"
            "            os.remove(fp)\n"
            "        except OSError:\n"
            "            pass\n"
            "os.chmod(dst, 0o644)\n"
            f"assert h.hexdigest() == {sha!r}, f'SHA256 mismatch: {{h.hexdigest()}}'\n"
            "print('CHUNK_REASM_OK', os.path.getsize(dst), h.hexdigest()[:12])\n"
        )
        out = str(exec_fn(reasm_code) or "")
        if "CHUNK_REASM_OK" not in out:
            raise ComfyError(f"远端分片合并校验失败: {out[-300:]}")
        return {
            "remote_dest": str(remote_dest),
            "bytes": total_bytes,
            "sha256": sha,
            "chunks": len(part_names),
        }

    def download(self, ref, dest, retries=5, chunk_size=262144):
        """按 history 引用流式分块下载产物：支持单块卡顿快速超时、HTTP Range 断点续传与瞬断快退避重试。"""
        query = urllib.parse.urlencode({"filename": ref["filename"],
                                        "subfolder": ref.get("subfolder", ""),
                                        "type": ref.get("type", "output")})
        url = self.host + "/view?" + query
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(dest.suffix + ".part")
        if tmp.exists():
            tmp.unlink(missing_ok=True)

        attempts = max(1, int(retries))
        for attempt in range(attempts):
            existing = tmp.stat().st_size if tmp.is_file() else 0
            headers = {"Range": f"bytes={existing}-"} if existing > 0 else {}
            req = urllib.request.Request(url, headers=headers, method="GET")
            try:
                with urllib.request.urlopen(req, timeout=self.stall_timeout) as resp:
                    status = getattr(resp, "status", 200) or 200
                    expected_len = resp.headers.get("Content-Length")
                    expected_int = int(expected_len) if expected_len and str(expected_len).isdigit() else None
                    # 校验 Content-Range 起始字节确实等于 existing 才续写，防止网关返回偏移错位写坏文件
                    mode = "wb"
                    if existing > 0 and status == 206:
                        cr = str(resp.headers.get("Content-Range") or "")
                        if cr.startswith(f"bytes {existing}-"):
                            mode = "ab"
                    got = 0
                    with open(tmp, mode) as fh:
                        while True:
                            chunk = resp.read(chunk_size)
                            if not chunk:
                                break
                            fh.write(chunk)
                            got += len(chunk)
                    if expected_int is not None and got < expected_int:
                        raise ComfyUnreachable(f"GET /view 传输截断 ({got}/{expected_int} bytes)")
                os.replace(tmp, dest)
                return dest
            except urllib.error.HTTPError as e:
                if e.code == 416 and tmp.is_file() and tmp.stat().st_size > 0:
                    # 本地分片已等于目标长度，重新完整校验一次
                    tmp.unlink(missing_ok=True)
                    if attempt + 1 < attempts:
                        continue
                detail = e.read().decode("utf-8", "replace")
                if e.code in (408, 429, 502, 503, 504, 520, 521, 522, 523, 524, 525, 526, 530):
                    if attempt + 1 >= attempts:
                        tmp.unlink(missing_ok=True)
                        raise ComfyUnreachable(f"GET /view -> HTTP {e.code} (网关/隧道瞬断)") from None
                    time.sleep(min(10.0, 1.5 * (2 ** attempt)))
                    continue
                tmp.unlink(missing_ok=True)
                raise ComfyError(f"GET /view -> HTTP {e.code}\n{detail[:4000]}") from None
            except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError, ComfyUnreachable) as e:
                if attempt + 1 >= attempts:
                    tmp.unlink(missing_ok=True)
                    if isinstance(e, ComfyUnreachable):
                        raise
                    raise ComfyUnreachable(f"GET /view 下载连接中断: {e}") from None
                time.sleep(min(10.0, 1.5 * (2 ** attempt)))
        return dest

    # ---------- 跑图 ----------
    def submit(self, graph, retries=3):
        attempts = max(1, int(retries))
        for attempt in range(attempts):
            try:
                resp = self.post("/prompt", {"prompt": graph, "client_id": self.client_id}, timeout=min(45, self.timeout))
                break
            except ComfyUnreachable:
                if attempt + 1 >= attempts:
                    raise
                time.sleep(min(8.0, 1.5 * (2 ** attempt)))
        if "prompt_id" not in resp:
            raise ComfyError(f"/prompt 没返回 prompt_id: {json.dumps(resp, ensure_ascii=False)[:2000]}")
        return resp["prompt_id"]

    def history(self, prompt_id, timeout=None):
        return self.get(f"/history/{prompt_id}", timeout=timeout) or {}

    def in_queue(self, prompt_id, timeout=None):
        queue = self.get("/queue", timeout=timeout) or {}
        for key in ("queue_running", "queue_pending"):
            for item in queue.get(key, []):
                if len(item) > 1 and item[1] == prompt_id:
                    return True
        return False

    def wait(self, prompt_id, timeout=7200, poll=3.0, on_tick=None):
        """等一个 prompt 跑完。单次轮询使用短超时（<=20s）防隧道假死卡顿；失败/超时抛 ComfyError。"""
        start = time.time()
        poll_timeout = min(20.0, float(self.timeout))
        # ComfyUI 在开始执行时就建 history 条目,完成前 completed 还是 false;
        # 而它离开队列到写完 history 之间有个空隙。所以「不在队列又没完成」要连着看到几次才算数,
        # 否则跑了半小时的镜头会在最后一秒被误判成失败。
        limbo = 0
        net_errors = 0
        while time.time() - start < timeout:
            try:
                entry = self.history(prompt_id, timeout=poll_timeout).get(prompt_id)
                net_errors = 0
            except ComfyUnreachable:
                net_errors += 1
                if net_errors >= 15:
                    raise
                time.sleep(min(10.0, poll * (1.0 + 0.25 * min(net_errors, 6))))
                continue
            status = (entry or {}).get("status", {})
            if status.get("status_str") == "error":
                raise ComfyError("任务失败:\n" + self._error_detail(status))
            if status.get("completed"):
                return entry
            try:
                queued = self.in_queue(prompt_id, timeout=poll_timeout)
            except ComfyUnreachable:
                net_errors += 1
                if net_errors >= 15:
                    raise
                time.sleep(min(10.0, poll * (1.0 + 0.25 * min(net_errors, 6))))
                continue
            if queued:
                limbo = 0
            else:
                limbo += 1
                if limbo >= 3:
                    if entry:
                        raise ComfyError("任务既没完成也不在队列里(多半被中断了):\n"
                                         + self._error_detail(status))
                    raise ComfyError("任务从队列里消失了,也没有 history —— ComfyUI 多半重启或崩了。")
            if on_tick:
                on_tick(time.time() - start)
            time.sleep(poll)
        raise ComfyError(f"等待超时({timeout}s)。")

    @staticmethod
    def _error_detail(status):
        lines = []
        for message in status.get("messages", []):
            if len(message) > 1 and message[0] in ("execution_error", "execution_interrupted"):
                info = message[1]
                lines.append(f"  节点 {info.get('node_type')} ({info.get('node_id')}): "
                             f"{info.get('exception_message')}")
                for frame in (info.get("traceback") or [])[-3:]:
                    lines.append("    " + str(frame).strip())
        return "\n".join(lines) or f"  {json.dumps(status, ensure_ascii=False)[:1500]}"

    @staticmethod
    def outputs(entry, kinds=("videos", "images", "gifs", "audio")):
        """把 history 记录里所有产物文件引用摊平成一个列表，存在 type=='output' 时仅返回真实输出（避免 LoadVideo 的 type=='input' 预览混入导致 outs[-1] 下回未超分原片）。"""
        primary, fallback = [], []
        for node_output in (entry.get("outputs") or {}).values():
            for kind in kinds:
                for ref in node_output.get(kind, []) or []:
                    if isinstance(ref, dict) and ref.get("type", "output") == "output":
                        primary.append(ref)
                    else:
                        fallback.append(ref)
        return primary if primary else fallback

    # ---------- 显存 ----------
    def busy(self):
        """后端是否正在跑或排着任务。查不到就当它忙(宁可不释放,也别打断别人)。"""
        try:
            q = self.get("/queue") or {}
        except ComfyError:
            return True
        return bool(q.get("queue_running") or q.get("queue_pending"))

    def ensure_model_clean(self, model_key):
        """跨重型工作流切换（如 ref2va_bf16 <-> fl2va_bf16 / h3 <-> seedvr2）且后端空闲时主动卸载显存，
        避免 80GB 显存上双 40GB UNet 并存触发首次 OOM 重试；后端正忙时绝不调用 /free（遵守 R-NO-FREE-BUSY-BACKEND）。"""
        key = str(model_key or "").strip()
        if not key:
            return False
        need_free = False
        with self._model_lock:
            prev = self._active_model_key
            if prev and prev != key:
                need_free = True
            else:
                self._active_model_key = key
        if not need_free:
            return False
        if self.busy():
            return False
        freed = self.free()
        with self._model_lock:
            self._active_model_key = key
        return freed

    def free(self, unload_models=True, free_memory=True):
        """让 ComfyUI 卸模型放显存。单卡机上生成/超分换阶段时很关键。"""
        try:
            self.post("/free", {"unload_models": unload_models, "free_memory": free_memory}, timeout=120)
            if unload_models:
                with self._model_lock:
                    self._active_model_key = ""
            return True
        except ComfyError:
            return False

    def free_cache_if_idle(self):
        """后端空闲时做轻量显存碎片回收（unload_models=False, free_memory=True），不卸载已驻留主权重且严守 R-NO-FREE-BUSY-BACKEND。"""
        if self.busy():
            return False
        return self.free(unload_models=False, free_memory=True)

    def cancel_owned(self):
        """仅撤回当前 worker 这一次运行的图，绝不发全局 interrupt。"""
        def read_queue():
            result = self.get("/queue")
            if not isinstance(result, dict):
                raise ComfyError("无法确认 ComfyUI 工作流归属")
            return result

        def owned(items):
            if not isinstance(items, list):
                return []
            return [item[1] for item in items
                    if isinstance(item, (list, tuple)) and len(item) > 3
                    and isinstance(item[1], str) and item[1]
                    and isinstance(item[3], dict) and item[3].get("client_id") == self.client_id]

        queue = read_queue()
        pending = owned(queue.get("queue_pending"))
        if pending:
            self.post("/queue", {"delete": pending})
            # 排队中的图可能恰好已转入运行状态。
            queue = read_queue()
        for prompt_id in owned(queue.get("queue_running")):
            self.post("/interrupt", {"prompt_id": prompt_id})

    def interrupt(self):
        """保留原接口，只中断本客户端的工作流。"""
        try:
            self.cancel_owned()
        except ComfyError:
            pass
