#!/usr/bin/env python3
"""将本地 films/ 下各片核心资产、分镜原片、声纹、配乐与成片增量备份到 k3s-nas MinIO（支持断点增量与按片恢复）。

跳过可随时重算的临时目录（_work_* / _candidates / _upload_stage / _backup* / *.log），
通过远端 manifest.json 按 SHA-256 去重：未变动的文件零重复上传。

用法：
    python scripts/backup_films.py                 # 增量备份全部片子到 MinIO (local/memento/filmkit-backups/)
    python scripts/backup_films.py --films auction_reveal signing_pen_trap
    python scripts/backup_films.py --dry-run       # 仅统计将同步的文件数与体积
    python scripts/backup_films.py --restore auction_reveal
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
FILMS_DIR = ROOT / "films"
KUBECONFIG = Path.home() / ".kube" / "config-nas.yaml"
REMOTE_ROOT = "local/memento/filmkit-backups"

SKIP_DIR_PREFIXES = ("_work_", "_candidates", "_upload_stage", "_backup", "__pycache__", ".tmp")
SKIP_SUFFIXES = (".log", ".part", ".tmp")


def _minio_pod() -> str:
    pod = subprocess.check_output(
        ["kubectl", "--kubeconfig", str(KUBECONFIG), "-n", "memento", "get", "pod", "-l", "app=minio", "-o", "jsonpath={.items[0].metadata.name}"],
        text=True,
        timeout=15,
    ).strip()
    if not pod:
        raise RuntimeError("未找到 memento 命名空间下的 minio Pod")
    return pod


def _mc_exec(pod: str, cmd: str, *, stdin_bytes: bytes | None = None, check: bool = True) -> subprocess.CompletedProcess:
    sh = 'mc alias set local http://127.0.0.1:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" >/dev/null && ' + cmd
    return subprocess.run(
        ["kubectl", "--kubeconfig", str(KUBECONFIG), "-n", "memento", "exec", "-i", pod, "--", "sh", "-c", sh],
        input=stdin_bytes,
        capture_output=True,
        check=check,
    )


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def collect_film_files(film_dir: Path) -> list[Path]:
    """筛选单部片子值得长期备份的文件（跳过临时工作目录与日志）。"""
    out: list[Path] = []
    for p in sorted(film_dir.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(film_dir)
        if any(part.startswith(SKIP_DIR_PREFIXES) for part in rel.parts[:-1]):
            continue
        if p.name.startswith(".") and p.name != ".story_confirmed.json":
            continue
        if p.suffix.lower() in SKIP_SUFFIXES:
            continue
        out.append(p)
    return out


def _load_remote_manifest(pod: str, slug: str) -> dict[str, Any]:
    r = _mc_exec(pod, f'mc cat "{REMOTE_ROOT}/{slug}/manifest.json" 2>/dev/null || true', check=False)
    txt = (r.stdout or b"").decode("utf-8", "replace").strip()
    if not txt:
        return {"slug": slug, "files": {}}
    try:
        data = json.loads(txt)
        return data if isinstance(data, dict) else {"slug": slug, "files": {}}
    except Exception:
        return {"slug": slug, "files": {}}


def backup_film(pod: str | None, film_dir: Path, *, dry_run: bool = False) -> dict[str, Any]:
    slug = film_dir.name
    files = collect_film_files(film_dir)
    manifest = _load_remote_manifest(pod, slug) if (pod and not dry_run) else {"slug": slug, "files": {}}
    old_files: dict[str, Any] = manifest.get("files") or {}
    new_files: dict[str, Any] = dict(old_files)
    uploaded = 0
    skipped = 0
    total_bytes = 0
    upload_bytes = 0

    todo: list[tuple[Path, str, str, int]] = []
    for p in files:
        rel = p.relative_to(film_dir).as_posix()
        size = p.stat().st_size
        total_bytes += size
        sha = _sha256_file(p)
        prev = old_files.get(rel) or {}
        if prev.get("sha256") == sha and int(prev.get("size") or -1) == size:
            skipped += 1
            continue
        upload_bytes += size
        todo.append((p, rel, sha, size))

    if dry_run:
        uploaded = len(todo)
    elif todo:
        from concurrent.futures import ThreadPoolExecutor

        assert pod

        def _put(item: tuple[Path, str, str, int]) -> tuple[str, dict[str, Any]]:
            p, rel, sha, size = item
            remote_key = f"{REMOTE_ROOT}/{slug}/{rel}"
            _mc_exec(pod, f'mc pipe "{remote_key}" >/dev/null', stdin_bytes=p.read_bytes(), check=True)
            return rel, {"sha256": sha, "size": size, "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S")}

        with ThreadPoolExecutor(max_workers=6) as ex:
            for rel, meta in ex.map(_put, todo):
                new_files[rel] = meta
                uploaded += 1

    if not dry_run and uploaded > 0:
        assert pod
        manifest_out = {
            "slug": slug,
            "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "file_count": len(new_files),
            "files": new_files,
        }
        raw = json.dumps(manifest_out, ensure_ascii=False, indent=2).encode("utf-8")
        _mc_exec(pod, f'mc pipe "{REMOTE_ROOT}/{slug}/manifest.json" >/dev/null', stdin_bytes=raw, check=True)

    return {
        "slug": slug,
        "total_files": len(files),
        "uploaded": uploaded,
        "skipped": skipped,
        "total_mb": round(total_bytes / 1024 / 1024, 2),
        "upload_mb": round(upload_bytes / 1024 / 1024, 2),
    }


def restore_film(pod: str, slug: str, dest_root: Path = FILMS_DIR) -> dict[str, Any]:
    manifest = _load_remote_manifest(pod, slug)
    files: dict[str, Any] = manifest.get("files") or {}
    if not files:
        raise SystemExit(f"远端备份里找不到 {slug}/manifest.json")
    dst_dir = dest_root / slug
    restored = 0
    skipped = 0
    for rel, meta in sorted(files.items()):
        target = dst_dir / rel
        if target.is_file() and _sha256_file(target) == meta.get("sha256"):
            skipped += 1
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        r = _mc_exec(pod, f'mc cat "{REMOTE_ROOT}/{slug}/{rel}"', check=True)
        target.write_bytes(r.stdout)
        restored += 1
    return {"slug": slug, "restored": restored, "skipped": skipped, "total": len(files)}


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="filmkit 本地 films/ 增量备份至 k3s-nas MinIO")
    ap.add_argument("--films", nargs="*", help="仅备份指定片名目录（默认全部）")
    ap.add_argument("--dry-run", action="store_true", help="仅预览文件数与体积，不上传")
    ap.add_argument("--restore", default="", help="从 MinIO 恢复指定片名到本地 films/")
    args = ap.parse_args(argv)

    pod = None if args.dry_run else _minio_pod()
    if args.restore:
        assert pod
        res = restore_film(pod, args.restore)
        print(f"[RESTORE] {json.dumps(res, ensure_ascii=False)}", flush=True)
        return

    targets = [FILMS_DIR / s for s in args.films] if args.films else sorted(p for p in FILMS_DIR.iterdir() if p.is_dir())
    summary = []
    for d in targets:
        if not d.is_dir():
            print(f"[SKIP] 不存在: {d}", flush=True)
            continue
        res = backup_film(pod, d, dry_run=args.dry_run)
        summary.append(res)
        mode = "DRY" if args.dry_run else "OK"
        print(
            f"[{mode}] {res['slug']}: 文件 {res['total_files']}（新传 {res['uploaded']} / 跳过 {res['skipped']}）"
            f" 有效体积 {res['total_mb']} MB / 本次传输 {res['upload_mb']} MB",
            flush=True,
        )
    tot_mb = round(sum(x["total_mb"] for x in summary), 2)
    up_mb = round(sum(x["upload_mb"] for x in summary), 2)
    print(f"[SUMMARY] 共 {len(summary)} 部片，核心资产总计 {tot_mb} MB，本次传输 {up_mb} MB", flush=True)


if __name__ == "__main__":
    main()
