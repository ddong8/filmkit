"""worker:把 make_film.py 当子进程跑一个任务。

- 逐行捕获 stdout(已合并 stderr)-> 追加日志文件 + 广播(server 转成 SSE)+ 维护有界 tail
- 取消:先让 ComfyUI 中断当前生成,再终止子进程树(Windows 用 taskkill /F /T)
- 退出码 0 = 成功;收到取消 = canceled;其它 = failed(取 tail 末尾做错误摘要)
"""
import os
import subprocess
import sys
import threading
from collections import deque
from pathlib import Path

from filmkit import comfy


def _child_env():
    env = dict(os.environ)
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _kill_tree(proc):
    """终止子进程及其子进程树。Windows 上 terminate 只杀直接进程,
    make_film 会再起 ffmpeg 等,所以要整树杀。"""
    try:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                                   capture_output=True, timeout=8)
                else:
                    proc.kill()
                proc.wait(timeout=5)
    except (subprocess.SubprocessError, OSError, ValueError):
        pass


def _extract_final_output(tail):
    """从末尾几行里抠 '成片 -> <path>  (NM)' 的产物路径。"""
    for line in reversed(tail):
        if "成片 ->" in line:
            rest = line.split("成片 ->", 1)[1].strip()
            return rest.split()[0] if rest else None
    return None


class Worker:
    def __init__(self, task, root, broadcast, python=None):
        self.task = task
        self.root = Path(root)
        self.broadcast = broadcast          # fn(task_id, text)
        self.python = python or sys.executable   # 必须是有 pyyaml 的解释器
        self.cancel_event = threading.Event()
        self._proc = None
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
        task = self.task
        config_path = self.log_path.parent / f"{task['id']}.config.yaml"
        config_path.write_text(task["config_text"], encoding="utf-8")
        script_path = self.root / "make_film.py"
        if not script_path.is_file():
            script_path = Path(__file__).resolve().parents[2] / "make_film.py"
        cmd = [self.python, str(script_path),
               str(config_path), "--host", task["host"], "--workdir", task["workdir"]]
        self._emit("$ " + " ".join(cmd))
        self._proc = subprocess.Popen(
            cmd, cwd=str(self.root), env=_child_env(),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace")
        self._reader = threading.Thread(target=self._pump, daemon=True)
        self._reader.start()

        # 等它跑完,期间响应取消
        while True:
            if self.cancel_event.is_set():
                self._cancel_proc()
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
        return {"status": "failed", "exit_code": code, "final_output": None,
                "error": err[:2000]}
