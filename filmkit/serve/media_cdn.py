"""自适应 HLS 分片流打包与纯标准库 S3/MinIO (AWS SigV4) 对象存储 CDN 分发模块。

1) 零 boto3 依赖（纯 Python 标准库 hmac/hashlib/urllib），直接对接集群内 MinIO (service/minio:9000) 或任意 S3 / R2 / OSS CDN。
2) 严禁写入或覆盖 filmkit-backups/ 目录（活跃工程备份红线保护）。
3) 自适应 2 秒 HLS 分片（~250KB/片），外网手机端拖动高清成片进度条秒级响应，告别单大 MP4 卡顿。
"""
from __future__ import annotations

import datetime
import hashlib
import hmac
import json
import mimetypes
import os
import posixpath
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from filmkit import video as vid
from filmkit.serve.security import validate_outbound_url

_FORBIDDEN_PREFIXES = ("filmkit-backups", "backups")


def sanitize_cdn_prefix(prefix: str) -> str:
    raw = (prefix or "filmkit-cdn").strip().replace("\\", "/")
    norm = posixpath.normpath(raw).strip("/")
    if not norm or norm == "." or norm.startswith("..") or "/../" in f"/{norm}/":
        raise ValueError(f"安全红线：非法 CDN 分发前缀 ({prefix})")
    parts = [p.lower() for p in norm.split("/") if p]
    if not parts or any(p in _FORBIDDEN_PREFIXES for p in parts):
        raise ValueError(f"安全红线：CDN 分发前缀禁止指向备份目录 ({norm})，请使用 filmkit-cdn 等独立前缀")
    return norm


@dataclass
class S3Config:
    endpoint: str
    bucket: str
    access_key: str
    secret_key: str
    region: str = "us-east-1"
    prefix: str = "filmkit-cdn"
    public_base_url: str = ""

    @classmethod
    def from_settings(cls, settings: dict[str, Any] | None) -> "S3Config | None":
        st = settings or {}
        ep = (st.get("cdn_s3_endpoint") or os.getenv("FILMKIT_S3_ENDPOINT") or "").strip().rstrip("/")
        bucket = (st.get("cdn_s3_bucket") or os.getenv("FILMKIT_S3_BUCKET") or "memento").strip().strip("/")
        ak = (st.get("cdn_s3_access_key") or os.getenv("FILMKIT_S3_ACCESS_KEY") or "").strip()
        sk = (st.get("cdn_s3_secret_key") or os.getenv("FILMKIT_S3_SECRET_KEY") or "").strip()
        region = (st.get("cdn_s3_region") or os.getenv("FILMKIT_S3_REGION") or "us-east-1").strip() or "us-east-1"
        prefix = sanitize_cdn_prefix(str(st.get("cdn_s3_prefix") or os.getenv("FILMKIT_S3_PREFIX") or "filmkit-cdn"))
        pub = (st.get("cdn_public_base_url") or os.getenv("FILMKIT_CDN_PUBLIC_URL") or "").strip().rstrip("/")
        if not ep or not bucket or not ak or not sk:
            return None
        return cls(
            endpoint=ep, bucket=bucket, access_key=ak, secret_key=sk,
            region=region, prefix=prefix, public_base_url=pub,
        )


def _hmac_sha256(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def _sigv4_signing_key(secret_key: str, date_stamp: str, region: str, service: str = "s3") -> bytes:
    k_date = _hmac_sha256(("AWS4" + secret_key).encode("utf-8"), date_stamp)
    k_region = _hmac_sha256(k_date, region)
    k_service = _hmac_sha256(k_region, service)
    return _hmac_sha256(k_service, "aws4_request")


def _sigv4_headers(
    cfg: S3Config,
    method: str,
    canonical_uri: str,
    payload_sha256: str,
    *,
    content_type: str = "",
    now_utc: datetime.datetime | None = None,
) -> dict[str, str]:
    now = now_utc or datetime.datetime.now(datetime.timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")
    parsed = urllib.parse.urlparse(cfg.endpoint)
    host = parsed.netloc

    hdrs: dict[str, str] = {
        "host": host,
        "x-amz-content-sha256": payload_sha256,
        "x-amz-date": amz_date,
    }
    if content_type:
        hdrs["content-type"] = content_type

    signed_keys = sorted(hdrs.keys())
    canonical_headers = "".join(f"{k}:{hdrs[k]}\n" for k in signed_keys)
    signed_headers = ";".join(signed_keys)
    canonical_request = "\n".join([
        method.upper(),
        canonical_uri,
        "",
        canonical_headers,
        signed_headers,
        payload_sha256,
    ])
    scope = f"{date_stamp}/{cfg.region}/s3/aws4_request"
    string_to_sign = "\n".join([
        "AWS4-HMAC-SHA256",
        amz_date,
        scope,
        hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
    ])
    signing_key = _sigv4_signing_key(cfg.secret_key, date_stamp, cfg.region, "s3")
    signature = hmac.new(signing_key, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

    out = {
        "x-amz-content-sha256": payload_sha256,
        "x-amz-date": amz_date,
        "Authorization": (
            f"AWS4-HMAC-SHA256 Credential={cfg.access_key}/{scope}, "
            f"SignedHeaders={signed_headers}, Signature={signature}"
        ),
    }
    if content_type:
        out["Content-Type"] = content_type
    return out


def s3_presign_get_url(cfg: S3Config, object_key: str, *, expires_sec: int = 3600) -> str:
    """生成纯标准库 S3/MinIO AWS SigV4 预签名下载链接（零额外依赖）。"""
    clean_key = object_key.lstrip("/")
    if cfg.public_base_url:
        return f"{cfg.public_base_url}/{clean_key}"
    now = datetime.datetime.now(datetime.timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")
    parsed = urllib.parse.urlparse(cfg.endpoint)
    host = parsed.netloc
    canonical_uri = f"/{urllib.parse.quote(cfg.bucket, safe='')}/{urllib.parse.quote(clean_key, safe='/')}"
    scope = f"{date_stamp}/{cfg.region}/s3/aws4_request"
    params = {
        "X-Amz-Algorithm": "AWS4-HMAC-SHA256",
        "X-Amz-Credential": f"{cfg.access_key}/{scope}",
        "X-Amz-Date": amz_date,
        "X-Amz-Expires": str(max(60, min(604800, int(expires_sec)))),
        "X-Amz-SignedHeaders": "host",
    }
    canonical_qs = "&".join(
        f"{urllib.parse.quote(k, safe='')}={urllib.parse.quote(params[k], safe='')}"
        for k in sorted(params.keys())
    )
    canonical_request = "\n".join([
        "GET", canonical_uri, canonical_qs, f"host:{host}\n", "host", "UNSIGNED-PAYLOAD",
    ])
    string_to_sign = "\n".join([
        "AWS4-HMAC-SHA256", amz_date, scope,
        hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
    ])
    sig = hmac.new(_sigv4_signing_key(cfg.secret_key, date_stamp, cfg.region, "s3"), string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{cfg.endpoint}{canonical_uri}?{canonical_qs}&X-Amz-Signature={sig}"


def s3_head_bucket(cfg: S3Config, timeout: float = 6.0) -> tuple[bool, str]:
    canonical_uri = f"/{urllib.parse.quote(cfg.bucket, safe='')}"
    empty_hash = hashlib.sha256(b"").hexdigest()
    headers = _sigv4_headers(cfg, "HEAD", canonical_uri, empty_hash)
    req = urllib.request.Request(f"{cfg.endpoint}{canonical_uri}", headers=headers, method="HEAD")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return (200 <= int(resp.status) < 300), f"HTTP {resp.status}"
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code}: {e.reason}"
    except Exception as e:
        return False, str(e)[:160]


def _sha256_file_streaming(local_path: Path) -> str:
    h = hashlib.sha256()
    with open(local_path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def s3_put_file(cfg: S3Config, local_path: Path, object_key: str, *, timeout: float = 120.0) -> str:
    import http.client

    validate_outbound_url(cfg.endpoint)
    clean_key = posixpath.normpath(object_key.replace("\\", "/")).lstrip("/")
    if clean_key.startswith("..") or any(p.lower() in _FORBIDDEN_PREFIXES for p in clean_key.split("/")):
        raise ValueError("安全红线：禁止写入 filmkit-backups/ 目录")
    lp = Path(local_path)
    file_size = lp.stat().st_size
    payload_hash = _sha256_file_streaming(lp)
    ctype = mimetypes.guess_type(str(lp))[0] or (
        "application/vnd.apple.mpegurl" if lp.suffix == ".m3u8"
        else ("video/mp2t" if lp.suffix == ".ts" else "application/octet-stream")
    )
    canonical_uri = f"/{urllib.parse.quote(cfg.bucket, safe='')}/{urllib.parse.quote(clean_key, safe='/')}"
    headers = _sigv4_headers(cfg, "PUT", canonical_uri, payload_hash, content_type=ctype)
    headers["Content-Length"] = str(file_size)

    # 小文件直接 PUT，大文件流式分块发送避免整片 MP4 驻留 RAM
    if file_size <= 8 * 1024 * 1024:
        data = lp.read_bytes()
        req = urllib.request.Request(f"{cfg.endpoint}{canonical_uri}", data=data, headers=headers, method="PUT")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if not (200 <= int(resp.status) < 300):
                raise RuntimeError(f"S3 PUT failed: HTTP {resp.status}")
        return clean_key

    parsed = urllib.parse.urlparse(cfg.endpoint)
    conn_cls = http.client.HTTPSConnection if parsed.scheme.lower() == "https" else http.client.HTTPConnection
    conn = conn_cls(parsed.hostname or "", parsed.port, timeout=timeout)
    try:
        conn.putrequest("PUT", canonical_uri)
        for hk, hv in headers.items():
            conn.putheader(hk, hv)
        conn.endheaders()
        with open(lp, "rb") as fh:
            for chunk in iter(lambda: fh.read(512 * 1024), b""):
                conn.send(chunk)
        resp = conn.getresponse()
        resp.read()
        if not (200 <= int(resp.status) < 300):
            raise RuntimeError(f"S3 PUT failed: HTTP {resp.status}")
    finally:
        conn.close()
    return clean_key


_HLS_LOCKS_GUARD = __import__("threading").Lock()
_HLS_TARGET_LOCKS: dict[str, __import__("threading").Lock] = {}


def _hls_lock_for(hls_dir: Path):
    import threading
    key = str(hls_dir.resolve())
    with _HLS_LOCKS_GUARD:
        lk = _HLS_TARGET_LOCKS.get(key)
        if lk is None:
            lk = threading.Lock()
            _HLS_TARGET_LOCKS[key] = lk
            if len(_HLS_TARGET_LOCKS) > 256:
                for old_k in list(_HLS_TARGET_LOCKS.keys())[:128]:
                    old_lk = _HLS_TARGET_LOCKS.get(old_k)
                    if old_lk is not None and not old_lk.locked():
                        _HLS_TARGET_LOCKS.pop(old_k, None)
        return lk


def ensure_hls_stream(
    ffmpeg: str,
    src_mp4: Path,
    hls_dir: Path,
    *,
    segment_time: int = 2,
    max_short_side: int = 1080,
    ffprobe: str | None = None,
) -> dict[str, Any]:
    """将成片 MP4 打包为移动端秒拖的 2 秒分片自适应 HLS（默认保真 1080P + Lanczos + BT.709 + 160k AAC），按源文件纳秒指纹与互斥锁原子缓存。"""
    src = Path(src_mp4)
    if not src.is_file():
        raise FileNotFoundError(f"成片不存在: {src}")
    hls_dir = Path(hls_dir)
    hls_dir.mkdir(parents=True, exist_ok=True)

    with _hls_lock_for(hls_dir):
        st = src.stat()
        sig = hashlib.sha256(
            f"v2_1080p_bt709:{src}:{st.st_size}:{st.st_mtime_ns}:{segment_time}:{max_short_side}".encode("utf-8")
        ).hexdigest()[:16]
        seg_prefix = f"seg_{sig[:8]}_"
        sig_file = hls_dir / ".hls_sig"
        master_p = hls_dir / "master.m3u8"
        index_p = hls_dir / "index.m3u8"

        if sig_file.is_file() and master_p.is_file() and index_p.is_file() and sig_file.read_text(encoding="utf-8").strip() == sig:
            segs = sorted(p.name for p in hls_dir.glob(f"{seg_prefix}*.ts"))
            if segs:
                return {"hls_dir": hls_dir, "master": master_p, "index": index_p, "segments": segs, "cached": True}

        fp = ffprobe or vid.find_ffprobe(ffmpeg)
        w, h = vid.probe_resolution(src, ffmpeg, fp)
        scale_expr = ""
        if w >= 120 and h >= 120:
            short_side = min(w, h)
            if short_side > max_short_side:
                if w <= h:
                    w_out = max_short_side - (max_short_side % 2)
                    h_out = max(2, int(round(w_out * h / w)) // 2 * 2)
                else:
                    h_out = max_short_side - (max_short_side % 2)
                    w_out = max(2, int(round(h_out * w / h)) // 2 * 2)
                scale_expr = f"scale={w_out}:{h_out}:flags=lanczos"
            else:
                w_out = w - (w % 2)
                h_out = h - (h % 2)
                if (w_out, h_out) != (w, h):
                    scale_expr = f"scale={w_out}:{h_out}:flags=lanczos"
        else:
            w_out = max_short_side - (max_short_side % 2)
            h_out = max(2, int(round(w_out * 16 / 9)) // 2 * 2)
            scale_expr = f"scale={w_out}:-2:flags=lanczos"

        tmp_index = hls_dir / f".index.{sig[:8]}.tmp.m3u8"
        seg_pat = str(hls_dir / f"{seg_prefix}%03d.ts")
        cmd = [str(ffmpeg), "-y", "-v", "error", "-i", str(src)]
        if scale_expr:
            cmd += ["-vf", scale_expr]
        cmd += [
            "-c:v", "libx264", "-preset", "medium", "-profile:v", "high",
            "-crf", "19", "-maxrate", "2800k", "-bufsize", "5600k", "-pix_fmt", "yuv420p",
            *vid._bt709_color_args(),
            "-g", "48", "-keyint_min", "48", "-sc_threshold", "0",
            "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2",
            "-f", "hls", "-hls_time", str(max(1, int(segment_time))),
            "-hls_playlist_type", "vod",
            "-hls_segment_filename", seg_pat,
            str(tmp_index),
        ]
        vid.run(cmd)

        tmp_index.replace(index_p)
        master_p.write_text(
            "#EXTM3U\n"
            "#EXT-X-VERSION:3\n"
            f"#EXT-X-STREAM-INF:BANDWIDTH=2600000,RESOLUTION={w_out}x{h_out}\n"
            "index.m3u8\n",
            encoding="utf-8",
        )
        sig_file.write_text(sig, encoding="utf-8")
        # 原子更新完成后再清理旧版本分片，避免并发读 404
        for old in hls_dir.glob("seg_*.ts"):
            if not old.name.startswith(seg_prefix):
                old.unlink(missing_ok=True)
        segs = sorted(p.name for p in hls_dir.glob(f"{seg_prefix}*.ts"))
        return {"hls_dir": hls_dir, "master": master_p, "index": index_p, "segments": segs, "cached": False}


def sync_episode_to_cdn(
    root: Path,
    proj: dict[str, Any],
    ep: dict[str, Any],
    src_mp4: Path,
    settings: dict[str, Any],
    *,
    ffmpeg: str | None = None,
) -> dict[str, Any]:
    """将剧集成片与自适应 HLS 分片上传到 S3/MinIO CDN，写入本地 _cdn_manifest.json 供边缘直出加速。"""
    cfg = S3Config.from_settings(settings)
    if cfg is None:
        raise ValueError("尚未配置对象存储 CDN（请先在设置中填写 S3/MinIO 端点、Bucket、Access Key 与 Secret Key）")

    ff = ffmpeg or vid.find_ffmpeg(None)
    slug = f"{proj['slug']}_{ep['slug']}"
    film_dir = (Path(root) / "films" / slug).resolve()
    hls_info = ensure_hls_stream(ff, src_mp4, film_dir / "_hls")

    base_key = f"{cfg.prefix}/{slug}"
    uploaded: list[str] = []
    mp4_key = s3_put_file(cfg, src_mp4, f"{base_key}/{src_mp4.name}")
    uploaded.append(mp4_key)

    hls_dir: Path = hls_info["hls_dir"]
    for name in hls_info["segments"]:
        p = hls_dir / name
        if p.is_file():
            k = s3_put_file(cfg, p, f"{base_key}/hls/{name}")
            uploaded.append(k)

    # 私有 S3/MinIO 桶无 public_base_url 时，将 m3u8 内的相对分片重写为预签名 URL，确保私有桶 HLS 可直接播放
    index_src = hls_dir / "index.m3u8"
    master_src = hls_dir / "master.m3u8"
    if not cfg.public_base_url and index_src.is_file() and master_src.is_file():
        signed_idx_lines = []
        for line in index_src.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if s and not s.startswith("#") and s.endswith(".ts"):
                signed_idx_lines.append(s3_presign_get_url(cfg, f"{base_key}/hls/{s}", expires_sec=86400))
            else:
                signed_idx_lines.append(line)
        signed_idx = hls_dir / "index.signed.m3u8"
        signed_idx.write_text("\n".join(signed_idx_lines) + "\n", encoding="utf-8")
        uploaded.append(s3_put_file(cfg, signed_idx, f"{base_key}/hls/index.m3u8"))
        signed_idx.unlink(missing_ok=True)

        idx_presigned = s3_presign_get_url(cfg, f"{base_key}/hls/index.m3u8", expires_sec=86400)
        signed_master_lines = [
            idx_presigned if line.strip() == "index.m3u8" else line
            for line in master_src.read_text(encoding="utf-8").splitlines()
        ]
        signed_master = hls_dir / "master.signed.m3u8"
        signed_master.write_text("\n".join(signed_master_lines) + "\n", encoding="utf-8")
        uploaded.append(s3_put_file(cfg, signed_master, f"{base_key}/hls/master.m3u8"))
        signed_master.unlink(missing_ok=True)
    else:
        for name in ("index.m3u8", "master.m3u8"):
            p = hls_dir / name
            if p.is_file():
                uploaded.append(s3_put_file(cfg, p, f"{base_key}/hls/{name}"))

    manifest = {
        "slug": slug,
        "bucket": cfg.bucket,
        "prefix": cfg.prefix,
        "mp4_key": mp4_key,
        "hls_master_key": f"{base_key}/hls/master.m3u8",
        "mp4_url": s3_presign_get_url(cfg, mp4_key, expires_sec=86400),
        "hls_url": s3_presign_get_url(cfg, f"{base_key}/hls/master.m3u8", expires_sec=86400),
        "public_base_url": cfg.public_base_url,
        "uploaded_files": len(uploaded),
        "synced_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }
    (film_dir / "_cdn_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest
