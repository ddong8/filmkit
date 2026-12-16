"""Offline ASGI test for GET /api/tasks/{task_id} and GET /api/tasks/{task_id}/video (zero extra deps)."""
import asyncio
import json
import sys
import tempfile
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[1]
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

from filmkit.serve.server import FilmServer


async def _asgi_get(app, path: str, headers: dict[str, str] | None = None):
    raw_headers = [
        (k.lower().encode("latin1"), v.encode("latin1"))
        for k, v in (headers or {}).items()
    ]
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "headers": raw_headers,
        "client": ("127.0.0.1", 12345),
        "server": ("127.0.0.1", 8765),
    }
    sent = []
    first = True
    done = asyncio.Event()

    async def receive():
        nonlocal first
        if first:
            first = False
            return {"type": "http.request", "body": b"", "more_body": False}
        await done.wait()
        return {"type": "http.disconnect"}

    async def send(msg):
        sent.append(msg)
        if msg["type"] == "http.response.body" and not msg.get("more_body", False):
            done.set()

    await app(scope, receive, send)
    status = 0
    resp_headers = {}
    body = bytearray()
    for m in sent:
        if m["type"] == "http.response.start":
            status = m["status"]
            resp_headers = {k.decode("latin1").lower(): v.decode("latin1") for k, v in m.get("headers", [])}
        elif m["type"] == "http.response.body":
            body.extend(m.get("body") or b"")
    return status, resp_headers, bytes(body)


def test_task_id_and_video_routes():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        srv = FilmServer(root, auth_password="test-secret-password", vram_check=False)
        try:
            auth = {"Authorization": "Bearer test-secret-password"}
            task = srv.store.add_task(
                title="demo_ep01",
                config_text="title: demo_ep01\nshots: []\n",
                host="local",
                workdir="films/demo_ep01",
            )
            tid = task["id"]
            # 1. Unauth rejected
            st_unauth, _, _ = asyncio.run(_asgi_get(srv.app, f"/api/tasks/{tid}"))
            assert st_unauth == 401, f"Expected 401, got {st_unauth}"

            # 2. Invalid id -> 400; missing id -> 404
            st_bad, _, _ = asyncio.run(_asgi_get(srv.app, "/api/tasks/not-hex", auth))
            assert st_bad == 400, f"Expected 400, got {st_bad}"
            st_miss, _, _ = asyncio.run(_asgi_get(srv.app, "/api/tasks/deadbeef1234", auth))
            assert st_miss == 404, f"Expected 404, got {st_miss}"

            # 3. Valid id -> 200 {"task": {...}} without config_text
            st_ok, _, body = asyncio.run(_asgi_get(srv.app, f"/api/tasks/{tid}", auth))
            assert st_ok == 200, f"Expected 200, got {st_ok}"
            payload = json.loads(body.decode("utf-8"))
            assert "task" in payload and payload["task"]["id"] == tid
            assert "config_text" not in payload["task"]

            # 4. Before final_output exists -> /video returns 404
            st_no_vid, _, _ = asyncio.run(_asgi_get(srv.app, f"/api/tasks/{tid}/video", auth))
            assert st_no_vid == 404, f"Expected 404 before video ready, got {st_no_vid}"

            # 5. Once final_output exists -> /video supports full 200 and Range 206
            rel_mp4 = "films/demo_ep01/demo_ep01_final.mp4"
            abs_mp4 = root / rel_mp4
            abs_mp4.parent.mkdir(parents=True, exist_ok=True)
            fake_bytes = b"\x00\x00\x00\x18ftypmp42" + bytes(range(256)) * 4
            abs_mp4.write_bytes(fake_bytes)
            srv.store.claim(tid)
            srv.store.finish(tid, "succeeded", exit_code=0, final_output=rel_mp4)

            st_vid, hdrs_vid, body_vid = asyncio.run(_asgi_get(srv.app, f"/api/tasks/{tid}/video", auth))
            assert st_vid == 200 and body_vid == fake_bytes
            assert hdrs_vid.get("content-type") == "video/mp4"

            st_rng, hdrs_rng, body_rng = asyncio.run(
                _asgi_get(srv.app, f"/api/tasks/{tid}/video", {**auth, "Range": "bytes=0-15"})
            )
            assert st_rng == 206 and body_rng == fake_bytes[:16]
            assert hdrs_rng.get("content-range") == f"bytes 0-15/{len(fake_bytes)}"
        finally:
            srv.store.close()
            srv.studio.close()


if __name__ == "__main__":
    test_task_id_and_video_routes()
    print("ALL_TASK_ID_ROUTE_TESTS_PASSED")
