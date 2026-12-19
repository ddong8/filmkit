"""worker:把 make_film.py 当子进程跑一个任务。

- 逐行捕获 stdout(已合并 stderr)-> 追加日志文件 + 广播(server 转成 SSE)+ 维护有界 tail
- 取消:先让 ComfyUI 中断当前生成,再终止子进程树(Windows 用 taskkill /F /T)
- 退出码 0 = 成功;收到取消 = canceled;其它 = failed(取 tail 末尾做错误摘要)
"""
import os
import signal
import subprocess
import sys
import threading
import time
import sqlite3
from collections import deque
from pathlib import Path

from filmkit import comfy


class NonRetryableTaskError(RuntimeError):
    """终态校验/业务前置条件失败，调度器不得自动重试。"""


_NON_RETRYABLE_PATTERNS = (
    "排队期间剧情确认已改变",
    "尚未确认当前剧情",
    "请重新出剧情版并确认",
    "请先使用 --no-upscale",
    "请重新提交渲染",
)


def _child_env():
    env = dict(os.environ)
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _kill_tree(proc):
    """终止子进程及其完整子进程树（Windows 用 taskkill /F /T，POSIX 用进程组 os.killpg 防孤儿 ffmpeg）。"""
    try:
        if proc.poll() is None:
            if os.name == "nt":
                proc.terminate()
            else:
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
                except OSError:
                    proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                                   capture_output=True, timeout=8)
                else:
                    try:
                        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                    except OSError:
                        proc.kill()
                proc.wait(timeout=5)
    except (subprocess.SubprocessError, OSError, ValueError):
        pass


def _extract_final_output(tail):
    """从末尾几行里抠 '成片 -> <path>  (NM)' 的产物路径。"""
    for line in reversed(tail):
        if "成片 ->" in line:
            rest = line.split("成片 ->", 1)[1].strip()
            return rest.rsplit("  (", 1)[0] if rest else None
    return None


class Worker:
    def __init__(self, task, root, broadcast, python=None):
        self.task = task
        self.root = Path(root)
        self.broadcast = broadcast          # fn(task_id, text)
        self.python = python or sys.executable   # 必须是有 pyyaml 的解释器
        self.cancel_event = threading.Event()
        self._proc = None
        self.renew_lease = None
        self.on_pid = None
        self.stop_event = None
        self._reader = None
        self._tail = deque(maxlen=200)
        self.log_path = Path(task["log_path"])

    def _emit(self, text):
        if not text:
            return
        text = text.rstrip("\n")
        self._tail.append(text)
        try:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.log_path, "a", encoding="utf-8") as f:
                f.write(text + "\n")
        except OSError:
            pass
        if self.broadcast:
            try:
                self.broadcast(self.task["id"], text)
            except Exception:
                pass

    def _pump(self):
        try:
            for line in self._proc.stdout:
                self._emit(line)
        finally:
            try:
                self._proc.stdout.close()
            except OSError:
                pass

    def request_cancel(self):
        self.cancel_event.set()

    def run(self):
        if self.renew_lease and not self.renew_lease():
            raise RuntimeError("任务已由其它实例接管")
        next_renewal = time.monotonic() + 10
        task = self.task
        import yaml
        cfg = yaml.safe_load(task["config_text"])
        if isinstance(cfg, dict) and cfg.get("upscale") and cfg.get("studio_episode"):
            db = self.root / ".filmkit_serve" / "studio.db"
            conn = sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True, timeout=15.0)
            try:
                conn.execute("PRAGMA busy_timeout=15000")
                current = conn.execute(
                    "SELECT 1 FROM episodes WHERE id=? AND story_confirmed=1 AND story_confirmed_at=?",
                    (cfg["studio_episode"], cfg.get("studio_confirmed_at"))).fetchone()
                selection = conn.execute(
                    "SELECT id, active_candidate_id FROM shots WHERE episode_id=? ORDER BY sort_order, id",
                    (cfg["studio_episode"],)).fetchall()
                if not current or [list(row) for row in selection] != cfg.get("studio_selection"):
                    raise NonRetryableTaskError("排队期间剧情确认已改变，请重新提交渲染")
            finally:
                conn.close()
        config_path = self.log_path.parent / f"{task['id']}.config.yaml"
        config_path.write_text(task["config_text"], encoding="utf-8")
        script_path = self.root / "make_film.py"
        if not script_path.is_file():
            script_path = Path(__file__).resolve().parents[2] / "make_film.py"
        # 运行期安全注入 tts_api_key，避免明文写入 YAML 配置与前端回显
        child_env = _child_env()
        try:
            db = self.root / ".filmkit_serve" / "studio.db"
            if db.is_file() and not child_env.get("FILMKIT_TTS_API_KEY"):
                sconn = sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True, timeout=5.0)
                try:
                    sconn.execute("PRAGMA busy_timeout=5000")
                    row_k = sconn.execute("SELECT value FROM settings WHERE key='tts_api_key'").fetchone()
                    if row_k and row_k[0]:
                        val_k = str(row_k[0]).strip().strip('"')
                        if val_k:
                            child_env["FILMKIT_TTS_API_KEY"] = val_k
                finally:
                    sconn.close()
        except Exception:
            pass
        cmd = [self.python, str(script_path),
               str(config_path), "--host", task["host"], "--workdir", task["workdir"]]
        self._emit("$ " + " ".join(cmd))
        popen_kw = {"start_new_session": True} if os.name != "nt" else {}
        self._proc = subprocess.Popen(
            cmd, cwd=str(self.root), env=child_env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", **popen_kw)
        if self.on_pid and self._proc.pid:
            try:
                self.on_pid(self._proc.pid)
            except Exception:
                pass
        self._reader = threading.Thread(target=self._pump, daemon=True)
        self._reader.start()

        # 等它跑完,期间响应取消
        while True:
            if self.renew_lease and time.monotonic() >= next_renewal:
                try:
                    if not self.renew_lease():
                        raise RuntimeError("渲染任务租约已失效")
                except Exception:
                    _kill_tree(self._proc)
                    raise
                next_renewal = time.monotonic() + 10
            if self.cancel_event.is_set():
                self._cancel_proc()
            elif self.stop_event and self.stop_event.is_set() and self._proc.poll() is None:
                _kill_tree(self._proc)
                self._reader.join(timeout=2)
                return {"status": "failed", "exit_code": self._proc.returncode, "final_output": None,
                        "error": "演播台停止，等待续跑"}
            try:
                self._proc.wait(timeout=0.5)
                break
            except subprocess.TimeoutExpired:
                continue

        self._reader.join(timeout=5)
        return self._finalize(self._proc.returncode)

    def _cancel_proc(self):
        try:
            comfy.ComfyClient(self.task["host"]).interrupt()
        except Exception:
            pass
        self._emit("  ! 收到取消,通知 ComfyUI 中断并终止子进程…")
        _kill_tree(self._proc)

    def _finalize(self, code):
        if self.cancel_event.is_set():
            return {"status": "canceled", "exit_code": code, "final_output": None,
                    "error": "canceled by user"}
        if code == 0:
            return {"status": "succeeded", "exit_code": 0,
                    "final_output": _extract_final_output(list(self._tail)), "error": None}
        err = "\n".join(list(self._tail)[-8:]).strip() or f"make_film 退出码 {code}"
        retryable = not any(pat in err for pat in _NON_RETRYABLE_PATTERNS)
        return {"status": "failed", "exit_code": code, "final_output": None,
                "error": err[:2000], "retryable": retryable}
