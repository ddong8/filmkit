"""官方 Google Colab 命令行工具（google-colab-cli）驱动层。

和 colab-mcp 的区别：不需要本机开着 Chrome、不用手动把运行时切到 GPU，直接 `colab new --gpu A100`
要一台 GPU 机器；`colab exec` 在同一个内核里跑代码（后台线程在 exec 之间一直活着）；`colab stop`
释放机器，再用 `colab sessions` 核实已经没了。授权是一次性的 OAuth（令牌在 ~/.config/colab-cli/）。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Callable

from filmkit.serve.colab_keyring import ensure_colab_config_dir

GPU_FALLBACK_DEFAULT = "G4,A100,H100"
# Google Colab 后端对单一内存规格卡型（G4/H100/L4/TPU）传入 shape=hm (--high-mem) 会直接 HTTP 400 拒签
SINGLE_SHAPE_GPUS = frozenset({"G4", "H100", "L4", "V5E1", "V6E1"})
_REPO_ROOT = str(Path(__file__).resolve().parents[2])


def resolve_colab_cli(configured: str = "") -> str:
    cand = (configured or os.environ.get("FILMKIT_COLAB_CLI") or "").strip()
    if cand and Path(cand).expanduser().is_file():
        return str(Path(cand).expanduser())
    default = Path.home() / ".local" / "bin" / "colab"
    if default.is_file():
        return str(default)
    found = shutil.which("colab")
    return found or ""


class ColabCliError(RuntimeError):
    pass


class ColabCli:
    def __init__(self, binary: str = "", *, log: Callable[[str], None] = print, config_path: str = "") -> None:
        self.bin = resolve_colab_cli(binary)
        self.log = log
        self.config_path = config_path or os.environ.get("FILMKIT_COLAB_CLI_CONFIG", "")

    @property
    def installed(self) -> bool:
        return bool(self.bin)

    def _base(self) -> list[str]:
        cmd = [self.bin]
        if self.config_path:
            cmd += ["--config", self.config_path]
        return cmd

    def _run(self, args: list[str], *, timeout: float, input_text: str | None = None) -> tuple[int, str]:
        if not self.bin:
            raise ColabCliError("本机没有装 Colab 命令行工具：uv tool install google-colab-cli")
        ensure_colab_config_dir()
        env = {**os.environ, "NO_COLOR": "1", "TERM": "dumb", "COLUMNS": "200"}
        if sys.platform == "linux":
            env.setdefault("PYTHON_KEYRING_BACKEND", "filmkit.serve.colab_keyring.FileKeyring")
            cur_pp = env.get("PYTHONPATH", "")
            if _REPO_ROOT not in cur_pp.split(os.pathsep):
                env["PYTHONPATH"] = f"{_REPO_ROOT}{os.pathsep}{cur_pp}" if cur_pp else _REPO_ROOT
        colab_proxy = (os.environ.get("FILMKIT_COLAB_PROXY") or "").strip()
        if colab_proxy:
            for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
                env.setdefault(k, colab_proxy)
            env.setdefault("NO_PROXY", "127.0.0.1,localhost,.svc,.cluster.local,10.0.0.0/8,192.168.0.0/16")
        try:
            p = subprocess.run(
                self._base() + args,
                input=input_text if input_text is not None else "",
                capture_output=True,
                text=True,
                timeout=timeout,
                env=env,
            )
        except subprocess.TimeoutExpired as e:
            out = (e.stdout or "") + (e.stderr or "") if isinstance(e.stdout, str) else ""
            raise ColabCliError(f"colab {args[0]} 超时（{int(timeout)} 秒）：{out[-300:]}") from e
        return p.returncode, (p.stdout or "") + (("\n" + p.stderr) if p.stderr else "")

    def authorized(self) -> bool:
        """已做过一次性 OAuth 授权：sessions 能直接列出，不再要授权码。"""
        if not self.bin:
            return False
        try:
            rc, out = self._run(["sessions"], timeout=30)
        except ColabCliError:
            return False
        return rc == 0 and "authorize" not in out.lower() and "authorization code" not in out.lower()

    def sessions_text(self) -> str:
        rc, out = self._run(["sessions"], timeout=40)
        if rc != 0:
            raise ColabCliError(f"colab sessions 失败：{out[-300:]}")
        return out

    def session_exists(self, name: str) -> bool:
        out = self.sessions_text()
        return bool(re.search(rf"(^|[\s│|\[]){re.escape(name)}([\s│|\]]|$)", out, re.M))

    def get_session_endpoint(self, name: str) -> str:
        """从本机 colab-cli 的 sessions.json 读取会话对应的云端 endpoint ID（如 m-s-xxxx），便于跨机核实停机。"""
        cfg_file = Path(self.config_path).expanduser() if self.config_path else (ensure_colab_config_dir() / "sessions.json")
        if not cfg_file.is_file():
            return ""
        try:
            data = json.loads(cfg_file.read_text(encoding="utf-8"))
        except Exception:
            return ""
        if isinstance(data, dict):
            entry = data.get(name)
            if isinstance(entry, dict):
                return str(entry.get("endpoint") or "").strip()
        return ""

    def _tool_python(self) -> str:
        """从 colab CLI 脚本的 shebang 提取 google-colab-cli 虚拟环境 Python 路径。"""
        if not self.bin:
            return ""
        try:
            first_line = Path(self.bin).read_text(encoding="utf-8", errors="ignore").splitlines()[0].strip()
            if first_line.startswith("#!"):
                parts = first_line[2:].strip().split()
                if parts:
                    cand = parts[1] if parts[0].endswith("/env") and len(parts) > 1 else parts[0]
                    if Path(cand).is_file():
                        return cand
        except Exception:
            pass
        return ""

    def attach_existing_assignment(
        self, name: str, *, preferred_gpus: str = GPU_FALLBACK_DEFAULT
    ) -> dict[str, str] | None:
        """扫描 Google Colab 云端已活跃的 GPU 实例（例如浏览器里手动开的 G4）并一键挂接到本地会话名。

        场景：当 Colab CLI `/tun/m/assign` 出现 503 时，用户在 Chrome Colab 点好 GPU 后，
        系统无需重开或手工写脚本，自动把云端活跃 GPU 实例绑定到 `name` 供 `colab exec` 与 `colab stop` 全权接管。
        """
        tool_py = self._tool_python()
        if not tool_py:
            return None
        ensure_colab_config_dir()
        env = {**os.environ, "NO_COLOR": "1", "TERM": "dumb"}
        if sys.platform == "linux":
            env.setdefault("PYTHON_KEYRING_BACKEND", "filmkit.serve.colab_keyring.FileKeyring")
            cur_pp = env.get("PYTHONPATH", "")
            if _REPO_ROOT not in cur_pp.split(os.pathsep):
                env["PYTHONPATH"] = f"{_REPO_ROOT}{os.pathsep}{cur_pp}" if cur_pp else _REPO_ROOT
        colab_proxy = (os.environ.get("FILMKIT_COLAB_PROXY") or "").strip()
        if colab_proxy:
            for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
                env.setdefault(k, colab_proxy)
            env.setdefault("NO_PROXY", "127.0.0.1,localhost,.svc,.cluster.local,10.0.0.0/8,192.168.0.0/16")

        prefs = [g.strip().upper() for g in (preferred_gpus or "").split(",") if g.strip()]
        helper = (
            "import json, sys\n"
            "from colab_cli.common import State, _apply_proxy_info\n"
            "from colab_cli.state import SessionState\n"
            "name, cfg_path, prefs_json = sys.argv[1], sys.argv[2], sys.argv[3]\n"
            "prefs = json.loads(prefs_json)\n"
            "st = State()\n"
            "if cfg_path:\n"
            "    st.config_path = cfg_path\n"
            "assigns = st.client.list_assignments()\n"
            "def _hw(a):\n"
            "    v = getattr(a, 'accelerator', '')\n"
            "    s = getattr(v, 'value', str(v))\n"
            "    return str(s).split('.')[-1].upper()\n"
            "def _var(a):\n"
            "    v = getattr(a, 'variant', '')\n"
            "    s = getattr(v, 'value', str(v))\n"
            "    return str(s).split('.')[-1].upper()\n"
            "gpu_assigns = [a for a in assigns if _var(a) == 'GPU' or _hw(a) not in ('', 'NONE', 'CPU')]\n"
            "if not gpu_assigns:\n"
            "    print('ATTACH_NONE')\n"
            "    raise SystemExit(0)\n"
            "def _rank(a):\n"
            "    hw = _hw(a)\n"
            "    return prefs.index(hw) if hw in prefs else len(prefs) + 1\n"
            "gpu_assigns.sort(key=_rank)\n"
            "a = gpu_assigns[0]\n"
            "s = SessionState(name=name, endpoint=a.endpoint, url='', token='')\n"
            "_apply_proxy_info(s, a.runtime_proxy_info)\n"
            "st.store.add(s)\n"
            "out = {\n"
            "    'name': name,\n"
            "    'endpoint': str(a.endpoint),\n"
            "    'hardware': _hw(a),\n"
            "    'shape': str(getattr(getattr(a, 'machine_shape', ''), 'value', getattr(a, 'machine_shape', ''))),\n"
            "}\n"
            "print('ATTACH_OK:' + json.dumps(out, ensure_ascii=False))\n"
        )
        try:
            p = subprocess.run(
                [tool_py, "-c", helper, name, self.config_path or "", json.dumps(prefs)],
                capture_output=True, text=True, timeout=35, env=env,
            )
        except Exception as exc:
            self.log(f"扫描云端活跃 Colab 实例跳过：{exc}")
            return None
        if p.returncode != 0:
            return None
        for line in reversed((p.stdout or "").splitlines()):
            if line.startswith("ATTACH_OK:"):
                try:
                    info = json.loads(line[len("ATTACH_OK:"):])
                    self.log(
                        f"已自动接管云端活跃 Colab 实例：{info.get('hardware') or 'GPU'} "
                        f"({info.get('endpoint')}) -> 会话 {name}"
                    )
                    return info
                except Exception:
                    return None
        return None

    def new(self, name: str, gpu_order: str = GPU_FALLBACK_DEFAULT, *, high_mem: bool = True,
            cancelled: Callable[[], bool] | None = None) -> str:
        """按顺序要 GPU（默认 A100，没容量/额度就换 L4），返回拿到的型号。"""
        errors: list[str] = []
        for gpu in [g.strip().upper() for g in gpu_order.split(",") if g.strip()]:
            if cancelled and cancelled():
                raise ColabCliError("已取消")
            use_hm = bool(high_mem and gpu not in SINGLE_SHAPE_GPUS)
            attempts = [True, False] if use_hm else [False]
            last_msg = ""
            for hm_flag in attempts:
                if cancelled and cancelled():
                    raise ColabCliError("已取消")
                args = ["new", "-s", name, "--gpu", gpu]
                if hm_flag:
                    args.append("--high-mem")
                self.log(f"向 Colab 申请 {gpu}{'（高内存）' if hm_flag else ''} 运行时…")
                rc, out = self._run(args, timeout=900)
                if rc == 0:
                    self.log(f"已拿到 Colab {gpu} 运行时（会话 {name}）")
                    return gpu
                last_msg = out.strip().splitlines()[-1] if out.strip() else f"退出码 {rc}"
                self.log(f"{gpu}{'（高内存）' if hm_flag else ''} 申请失败：{last_msg[:200]}")
                # 仅在疑似 shape/--high-mem 被拒时去掉 --high-mem 重试同卡型；纯容量不足直接切下一款 GPU
                low = out.lower()
                if not hm_flag or not any(k in low for k in ("rejected", "shape", "high-mem", "high_mem", "entitlement")):
                    break
            errors.append(f"{gpu}: {last_msg[:200]}")
        raise ColabCliError("所有候选 GPU 都没申请到（可能是容量不足、额度或计算单元用完）：" + "；".join(errors))

    def exec_code(self, name: str, code: str, *, idle_timeout: float = 0, overall_timeout: float = 1800) -> str:
        """在会话内核里执行一段代码，返回输出。idle_timeout=0 表示长时间没输出也不判失败。"""
        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as f:
            f.write(code)
            path = f.name
        try:
            rc, out = self._run(["exec", "-s", name, "-f", path, "--timeout", str(float(idle_timeout))],
                                timeout=overall_timeout)
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass
        if rc != 0:
            raise ColabCliError(f"云端执行失败（退出码 {rc}）：{out.strip()[-500:]}")
        return out

    def keepalive(self, name: str, *, timeout: float = 45.0, gpu_touch: bool = True) -> bool:
        """向 Colab 运行时发送轻量内核 + 极轻 GPU 活性保活：续期 1 小时 proxy token 并重置内核与 GPU 闲置回收计时。"""
        sess = (name or "").strip()
        if not sess or not self.installed:
            return False
        gpu_snip = (
            "try:\n"
            "    import torch\n"
            "    if torch.cuda.is_available():\n"
            "        _t = torch.zeros((16, 16), device='cuda')\n"
            "        _ = float((_t + 1.0).sum().item())\n"
            "        del _t\n"
            "except Exception:\n"
            "    pass\n"
            if gpu_touch else ""
        )
        code = f"import time\n{gpu_snip}print('FILMKIT_KEEPALIVE:' + str(int(time.time())), flush=True)\n"
        try:
            out = self.exec_code(sess, code, idle_timeout=timeout, overall_timeout=timeout + 20.0)
        except Exception as e:
            self.log(f"Colab 保活心跳失败（会话 {sess}）：{str(e)[-180:]}")
            return False
        return "FILMKIT_KEEPALIVE:" in out

    def drivemount(self, name: str, path: str = "/content/drive") -> bool:
        try:
            rc, out = self._run(["drivemount", "-s", name, path], timeout=120)
        except ColabCliError as e:
            self.log(f"挂载 Google Drive 超时，改用临时盘：{e}")
            return False
        if rc != 0:
            self.log(f"挂载 Google Drive 失败，改用临时盘：{out.strip()[-200:]}")
            return False
        return True

    def stop_endpoint(self, endpoint: str, *, verify_sec: float = 60, poll_sec: float = 5) -> bool:
        """按云端 endpoint ID 直接释放会话并核实消失（适用于 Mac 申请、k3s 容器停机的跨主机场景）。"""
        ep = (endpoint or "").strip()
        if not ep:
            return False
        tmp_cfg = ""
        try:
            with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
                json.dump({"_release": {"name": "_release", "token": "", "url": "", "endpoint": ep}}, f)
                tmp_cfg = f.name
            ep_cli = ColabCli(self.bin, log=self.log, config_path=tmp_cfg)
            rc, out = ep_cli._run(["stop", "-s", "_release"], timeout=120)
            if rc != 0:
                self.log(f"colab stop (endpoint={ep}) 返回 {rc}：{out.strip()[-200:]}")
        except ColabCliError as e:
            self.log(f"colab stop (endpoint={ep}) 出错：{e}")
        finally:
            if tmp_cfg:
                for p in (tmp_cfg, tmp_cfg + ".lock"):
                    try:
                        os.unlink(p)
                    except OSError:
                        pass
        deadline = time.time() + verify_sec
        while True:
            try:
                if not self.session_exists(ep):
                    self.log(f"已核实 Colab 云端实例 {ep} 已释放，不再计费")
                    return True
            except ColabCliError as e:
                self.log(f"核实释放时查询会话失败：{e}")
            if time.time() >= deadline:
                return False
            time.sleep(poll_sec)

    def stop(self, name: str, *, endpoint: str = "", verify_sec: float = 60, poll_sec: float = 5) -> bool:
        """释放运行时并核实它已从会话列表消失；核实不了返回 False（可能仍在计费）。"""
        ep = (endpoint or "").strip() or (self.get_session_endpoint(name) if name else "")
        not_found_locally = False
        if name:
            try:
                rc, out = self._run(["stop", "-s", name], timeout=120)
                if "not found" in out.lower():
                    not_found_locally = True
                elif rc != 0:
                    self.log(f"colab stop 返回 {rc}：{out.strip()[-200:]}")
            except ColabCliError as e:
                self.log(f"colab stop 出错：{e}")
        else:
            not_found_locally = True

        # 本机 sessions.json 没记录该会话名时，绝不把「列表里没匹配到名字」误判为已停机：
        # 有云端 endpoint 就直接按 endpoint 停机核实，没有则返回 False 交由控制通道兜底。
        if not_found_locally:
            if ep:
                return self.stop_endpoint(ep, verify_sec=verify_sec, poll_sec=poll_sec)
            return False

        deadline = time.time() + verify_sec
        while True:
            try:
                gone = not self.session_exists(name) and (not ep or not self.session_exists(ep))
                if gone:
                    self.log(f"已核实 Colab 会话 {name} 已释放，不再计费")
                    return True
            except ColabCliError as e:
                self.log(f"核实释放时查询会话失败：{e}")
            if time.time() >= deadline:
                return False
            time.sleep(poll_sec)

    def usage_text(self) -> str:
        rc, out = self._run(["usage"], timeout=40)
        return out.strip() if rc == 0 else ""

    def account_overview(self) -> dict[str, object]:
        """从 Google Colab 服务端实时获取计算单元余额、消耗速率与全部活跃实例。"""
        now = time.time()
        base: dict[str, object] = {
            "cli_installed": self.installed,
            "cli_authorized": False,
            "balance_cu": None,
            "usage_rate_per_hr": None,
            "active_assignments": 0,
            "sessions": [],
            "checked_at": now,
            "error": "",
        }
        if not self.installed:
            base["error"] = "未安装 google-colab-cli"
            return base
        try:
            rc_s, out_s = self._run(["sessions"], timeout=35)
        except ColabCliError as e:
            base["error"] = str(e)
            return base
        if rc_s != 0 or "authorize" in out_s.lower() or "authorization code" in out_s.lower():
            base["error"] = "Colab CLI 尚未完成 OAuth 授权"
            return base
        base["cli_authorized"] = True
        sessions = parse_sessions_text(out_s)
        base["sessions"] = sessions
        base["active_assignments"] = len(sessions)
        try:
            rc_u, out_u = self._run(["usage"], timeout=35)
            if rc_u == 0 and out_u.strip():
                u = parse_usage_text(out_u)
                base["balance_cu"] = u["balance_cu"]
                base["usage_rate_per_hr"] = u["usage_rate_per_hr"]
                if u["active_assignments"] is not None:
                    base["active_assignments"] = u["active_assignments"]
        except ColabCliError as e:
            base["error"] = str(e)
        return base


def parse_usage_text(txt: str) -> dict[str, object]:
    """解析 `colab usage` 输出的余额、每小时消耗速率与活跃分配数。"""
    balance: float | None = None
    rate: float | None = None
    active: int | None = None
    m_bal = re.search(r"Current balance:\s*([0-9]+(?:\.[0-9]+)?)", txt, re.I)
    if m_bal:
        balance = float(m_bal.group(1))
    m_rate = re.search(r"Usage rate:\s*([0-9]+(?:\.[0-9]+)?)", txt, re.I)
    if m_rate:
        rate = float(m_rate.group(1))
    m_act = re.search(r"Active assignments:\s*(\d+)", txt, re.I)
    if m_act:
        active = int(m_act.group(1))
    return {
        "balance_cu": balance,
        "usage_rate_per_hr": rate,
        "active_assignments": active,
        "raw": txt.strip(),
    }


def parse_sessions_text(txt: str) -> list[dict[str, str]]:
    """解析 `colab sessions` 输出：支持官方 `[name] endpoint | Hardware: X | Shape: Y | Variant: Z` 与简化表格。"""
    out: list[dict[str, str]] = []
    for raw_line in (txt or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        low = line.lower()
        if (
            "no active sessions" in low
            or low.startswith("name ")
            or low.startswith("name\t")
            or line.startswith("─")
            or line.startswith("╭")
            or line.startswith("╰")
        ):
            continue
        # 官方 0.8+ 格式: [filmkit] m-s-abc123 | Hardware: G4 | Shape: High-RAM | Variant: GPU
        m = re.match(r"^\[([^\]]+)\]\s+(\S+)(?:\s*\|\s*(.*))?$", line)
        if m:
            name, endpoint, rest = m.group(1).strip(), m.group(2).strip(), (m.group(3) or "")
            fields: dict[str, str] = {}
            for part in rest.split("|"):
                if ":" in part:
                    k, v = part.split(":", 1)
                    fields[k.strip().lower()] = v.strip()
            out.append({
                "name": "" if name == "?" else name,
                "endpoint": endpoint,
                "hardware": fields.get("hardware", ""),
                "shape": fields.get("shape", ""),
                "variant": fields.get("variant", ""),
                "status": fields.get("status", "ACTIVE"),
                "raw": line,
            })
            continue
        # 兼容自定义/测试简化格式: "? | m-s-abc | G4" 或 "filmkit  GPU"
        if "|" in line:
            cols = [c.strip() for c in line.split("|") if c.strip()]
            if len(cols) >= 2:
                nm = "" if cols[0] == "?" else cols[0]
                out.append({
                    "name": nm,
                    "endpoint": cols[1],
                    "hardware": cols[2] if len(cols) > 2 else "",
                    "shape": cols[3] if len(cols) > 3 else "",
                    "variant": "GPU",
                    "status": "ACTIVE",
                    "raw": line,
                })
                continue
        parts = line.split()
        if len(parts) >= 2 and not parts[0].startswith("["):
            out.append({
                "name": parts[0],
                "endpoint": "",
                "hardware": parts[1],
                "shape": "",
                "variant": parts[1],
                "status": "ACTIVE",
                "raw": line,
            })
    return out
