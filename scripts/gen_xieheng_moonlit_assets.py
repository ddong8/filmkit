#!/usr/bin/env python3
"""使用本机 ~/.secrets/gemini_api_key 并发生成《满月红梅夜，少年将军一箭退万军》（0 GPU 消耗，纯净零重影版）：
1) 1 张 100% 空无一人的满月红梅镇北孤城箭楼母版 + 1 张对标顶流国漫盛世美颜的原创少年将军谢珩定妆图
2) 8 张仅引用纯净 [角色图 + 空景母版] 的 9:16 极燃首帧（杜绝背景残影与双弓重影，8 镜景别各异）
3) 拼出角色+场景总览图与 8 镜分镜总览图供目检，并同步至线上演播台
"""
from __future__ import annotations

import base64
import concurrent.futures
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import video as vid
from scripts import render_xieheng_moonlit_arrow as xh

KEY_FILE = Path.home() / ".secrets" / "gemini_api_key"
MODELS = ["nano-banana-pro-preview", "gemini-3-pro-image", "gemini-3.1-flash-image"]
ASSETS_DIR = xh.LOCAL_SERIES_DIR / "assets"
STYLE_REF = Path("/tmp/memento_images/08cc7ad3-d84b-4383-8517-7d377a599298/image_6b06d2e97f2e_2.jpg")
SCENE_PLATE_NAME = "scene_moonlit_fortress.jpg"

XUANHUAN_STYLE_GUARD = (
    "Ultra-detailed 2.5D/3D Chinese xuanhuan dark-fantasy donghua illustration and Unreal Engine 5 cinematic CGI film frame, "
    "hyper-fine painterly brushwork with crisp metallic reflections, luminous natural warm-ivory porcelain East Asian skin (NEVER greenish tint), "
    "silky individual ink-black hair strands, ornate midnight-obsidian and antique-gold brocade battle armor embroidered with golden stags, "
    "fluttering scarlet silk ribbons, colossal silver-blue full moon, warm glowing Chinese pagoda lanterns, and drifting crimson plum blossom petals. "
    "Strictly ZERO calligraphy text, ZERO Chinese characters, ZERO logos, ZERO watermarks."
)

ASSET_PROMPTS = {
    SCENE_PLATE_NAME: (
        f"{XUANHUAN_STYLE_GUARD} "
        "Completely EMPTY breathtaking 9:16 vertical establishing master background plate of an ancient northern frontier Chinese fortress watchtower at night "
        "(STRICTLY ZERO PEOPLE, ZERO CHARACTERS, ZERO SILHOUETTES, ZERO WEAPONS): "
        "a huge luminous silver-white full moon glowing through dramatic dark indigo storm clouds in the upper sky, "
        "majestic tiered Tang-Song upturned Chinese wooden pagoda watchtowers glowing warmly with amber lanterns in the misty mid-distance, "
        "weathered dark stone crenellated battlements across the lower foreground framed by dark gnarled plum tree branches bursting with vivid crimson blossoms, "
        "tattered dark-indigo war banners embroidered with golden stags whipping in the night gale, drifting red plum petals and tiny warm embers."
    ),
    "char_xie_heng.jpg": (
        f"{XUANHUAN_STYLE_GUARD} "
        "Use the attached reference ONLY for 2.5D/3D Chinese xuanhuan painting finesse, silky hair rendering, crimson-and-gold color palette, and ornate armor-embroidery richness (DO NOT copy the archery pose or any text). "
        "Generate a COMPLETELY ORIGINAL waist-up three-quarter regal character sheet portrait of Xie Heng, a breathtakingly handsome 20-year-old Chinese xuanhuan northern general standing calmly on the moonlit fortress wall: "
        "refined sharp-featured East Asian young nobleman face with warm-ivory jade complexion (NO greenish cast), crisp dark sword eyebrows, captivating fierce dark phoenix eyes with warm crimson-amber catchlights and subtle red-tinted lower eyelids; "
        "glossy ink-black long hair gathered in ONE single high windswept ponytail streaming gracefully back to the left (strictly ONE ponytail, NEVER twin pigtails), secured by an intricate antique-gold filigree crown with a crimson ruby, wearing a dark-crimson gold-embroidered forehead headband with long flowing scarlet silk ribbons; "
        "dressed in layered midnight-indigo and black brocade war robes richly embroidered with golden stags and swirling clouds, sculpted gilded shoulder armor with ruby inlays and red tassels, gilded obsidian wrist bracers, resting one hand calmly on the carved antique-gold and ruby recurve longbow held lowered vertically beside him. "
        "ZERO text, ZERO calligraphy, ZERO watermarks."
    ),
}

SHOT_VISUALS: dict[int, tuple[str, bool]] = {
    # idx: (prompt, include_char)
    1: (
        "Dramatic over-the-shoulder turning-back close-up atop the moonlit Chinese fortress battlements from the empty scene reference (ZERO duplicate bows, ZERO text): "
        "Xie Heng (EXACT handsome face, warm-ivory skin, single high black ponytail streaming to the side, gilded ruby crown, crimson-gold headband, fluttering red ribbons, obsidian-gold stag-embroidered robes and gilded shoulder armor from the character portrait) "
        "stands angled away from camera with the colossal glowing full moon and amber-lit Chinese pagoda tower behind him, snapping his head back over his gilded armored shoulder to stare directly at camera with icy aristocratic scorn and fierce crimson-tinted phoenix eyes. "
        "Glossy hair locks, red silk ribbons, and crimson plum blossom petals whip across the frame.",
        True,
    ),
    2: (
        "Heroic low-angle medium shot on the wind-swept fortress stone battlement from the empty scene reference (ONLY ONE single ornate bow in frame, ZERO text): "
        "warm amber brazier firelight glows from below onto Xie Heng's obsidian-gold stag-embroidered battle cloak as his heavy dark-and-crimson cloak billows dramatically in the night gale; "
        "standing tall and poised in profile-three-quarter view, he holds his SINGLE carved antique-gold and ruby longbow calmly raised at chest height in his right hand, gaze cool and commanding, with glowing pagoda towers, fluttering stag banners, and swirling red plum petals behind.",
        True,
    ),
    3: (
        "Hyper-detailed cinematic macro close-up focusing STRICTLY on Xie Heng's two graceful hands wearing sculpted antique-gold and obsidian wrist bracers (NO face, ONLY ONE bow grip and ONE arrow, ZERO text): "
        "set against a soft bokeh night backdrop of the lit Chinese watchtower and drifting red plum petals, his steady fingers nock a sleek gilded crimson-fletched arrow cleanly onto the taut luminous golden bowstring of his ornate ruby-inlaid bow, tiny golden embers sparkling around the arrow nock.",
        True,
    ),
    4: (
        "Iconic breathtaking three-quarter hero close-up of Xie Heng at FULL BOW DRAW atop the moonlit fortress from the empty scene reference (STRICTLY ONLY ONE ornate bow held in his hands, ZERO extra weapons, ZERO text): "
        "angled dynamically in three-quarter profile, Xie Heng pulls his massive carved antique-gold and ruby recurve longbow to full draw aimed toward the upper right foreground—front hand gripping the gilded riser cleanly, rear fingers anchoring the glowing golden bowstring beside his cheek; "
        "his single high ink-black ponytail and long scarlet silk ribbons stream wildly behind him against the giant silver full moon, golden stag embroidery shimmers on his billowing dark cloak, the sharp gilded arrowhead blazes with a crisp golden starburst spark, and his piercing crimson-tinted eyes lock fiercely down the arrow shaft.",
        True,
    ),
    5: (
        "Ultra-tight dramatic facial close-up filling the vertical frame with Xie Heng's breathtakingly handsome sharp eyes, sculpted nose, warm-ivory skin, and dark-crimson gold-embroidered forehead headband partially behind the vertical glowing golden bowstring (ZERO text): "
        "a single vivid crimson plum blossom petal drifts close across his cheek in soft focus, his fierce crimson-amber phoenix eyes narrow with lethal certainty, and his lips curve into a chilling fearless smirk right before release.",
        True,
    ),
    6: (
        "Explosive high-speed macro slow-motion close-up showing ONLY Xie Heng's gilded-bracer rear hand and glowing bowstring against dark stormy moonlight (NO full body, NO duplicate bows, ZERO text): "
        "captured at the split-second his fingers snap cleanly open from the taut golden bowstring, the vibrating string erupts in a blinding shockwave ring of golden sparks and crimson spirit light as the crimson-feathered arrow tail rockets explosively out of frame, blasting floating red plum petals radially outward.",
        True,
    ),
    7: (
        "Breathtaking sweeping low-angle wide epic xuanhuan shot across the moonlit northern fortress night sky from the empty scene reference (ZERO people, ZERO text): "
        "a single blazing gilded-and-crimson arrow streaks diagonally upward across the colossal luminous silver full moon and dark indigo storm clouds, trailing a radiant comet-like ribbon of golden firelight, sparks, and spiraling crimson plum petals that illuminates the glowing Chinese pagoda watchtowers and fluttering stag war banners below.",
        False,
    ),
    8: (
        "Serene poetic hero finale medium-close three-quarter profile atop the moonlit fortress battlements framed by dark gnarled plum tree branches bursting with vivid crimson blossoms in soft foreground bokeh (ONLY ONE bow lowered calmly at his side, ZERO text): "
        "storm clouds part behind the glowing full moon and warm lantern-lit pagoda tower; Xie Heng stands gracefully turned slightly sideways gazing out over the peaceful pass, his single ornate gilded longbow lowered relaxed at his side, ink-black hair and crimson ribbons drifting gently past his warm-ivory jawline with a faint proud fearless youthful half-smile.",
        True,
    ),
}


def generate_one(key: str, prompt: str, ref_paths: list[Path], out_path: Path, tag: str) -> str:
    if out_path.is_file() and out_path.stat().st_size > 20_000:
        return f"cached:{tag}"
    parts: list[dict] = []
    for rp in ref_paths[:3]:
        if rp and rp.is_file():
            parts.append({
                "inlineData": {
                    "mimeType": "image/jpeg",
                    "data": base64.b64encode(rp.read_bytes()).decode("ascii"),
                }
            })
    full_prompt = (
        "Generate a breathtaking 9:16 vertical high-precision 2.5D/3D Chinese xuanhuan donghua cinematic film frame. "
        "Strictly ZERO calligraphy text, ZERO Chinese characters, ZERO logos, ZERO watermarks, ZERO duplicate floating weapons. "
        "When character and empty background references are attached, strictly preserve the EXACT facial identity, warm-ivory porcelain complexion, single windswept high black ponytail, gilded ruby crown, crimson-gold headband, red ribbons, and obsidian-gold stag-embroidered armor of Xie Heng.\n\n"
        + prompt
    )
    parts.append({"text": full_prompt})

    last_err = ""
    for attempt in range(4):
        model = MODELS[min(attempt, len(MODELS) - 1)]
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        payload = {
            "contents": [{"parts": parts}],
            "generationConfig": {"responseModalities": ["IMAGE"], "imageConfig": {"aspectRatio": "9:16"}},
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": key},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                resp = json.loads(r.read().decode("utf-8"))
            for cand in resp.get("candidates", []):
                for p in cand.get("content", {}).get("parts", []):
                    inline = p.get("inlineData") or p.get("inline_data")
                    if inline and inline.get("data"):
                        raw = base64.b64decode(inline["data"])
                        if len(raw) > 20_000:
                            out_path.parent.mkdir(parents=True, exist_ok=True)
                            out_path.write_bytes(raw)
                            return f"ok:{tag} ({model}, {len(raw)//1024}KB)"
            last_err = "no inlineData"
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace")[:200]
            last_err = f"HTTP {e.code}: {body}"
            if e.code == 429:
                time.sleep(3 + attempt * 2)
        except Exception as e:
            last_err = str(e)
            time.sleep(2)
    raise RuntimeError(f"FAILED {tag}: {last_err}")


def build_contact_sheets() -> tuple[Path, Path]:
    ff = vid.find_ffmpeg(None)
    cast_imgs = [
        ASSETS_DIR / SCENE_PLATE_NAME,
        ASSETS_DIR / "char_xie_heng.jpg",
    ]
    cast_sheet = xh.ARTIFACT_DIR / f"{xh.SERIES_SLUG}_cast_and_scene_sheet.jpg"
    args = [ff, "-y", "-v", "error"]
    for p in cast_imgs:
        args += ["-i", str(p)]
    args += [
        "-filter_complex",
        "[0:v]scale=480:854[v0];[1:v]scale=480:854[v1];[v0][v1]hstack=inputs=2[out]",
        "-map", "[out]", "-q:v", "2", str(cast_sheet),
    ]
    vid.run(args)

    kf_dir = xh.LOCAL_SERIES_DIR / xh.EP_SLUG / "keyframes"
    kf_imgs = [kf_dir / f"shot_{i:02d}.jpg" for i in range(1, 9)]
    board_sheet = xh.ARTIFACT_DIR / f"{xh.SERIES_SLUG}_8shots_storyboard_sheet.jpg"
    args2 = [ff, "-y", "-v", "error"]
    for p in kf_imgs:
        args2 += ["-i", str(p)]
    fc_parts = [f"[{i}:v]scale=360:640[s{i}]" for i in range(8)]
    row1 = "".join(f"[s{i}]" for i in range(4)) + "hstack=inputs=4[r1]"
    row2 = "".join(f"[s{i}]" for i in range(4, 8)) + "hstack=inputs=4[r2]"
    fc = ";".join(fc_parts + [row1, row2, "[r1][r2]vstack=inputs=2[out]"])
    args2 += ["-filter_complex", fc, "-map", "[out]", "-q:v", "2", str(board_sheet)]
    vid.run(args2)
    return cast_sheet, board_sheet


def main():
    key = KEY_FILE.read_text(encoding="utf-8").strip()
    assert key, f"Missing key in {KEY_FILE}"
    t0 = time.time()

    print("=== STEP 1: Generating EMPTY Moonlit Fortress plate + Xie Heng hero portrait ===", flush=True)
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    plate_path = ASSETS_DIR / SCENE_PLATE_NAME
    char_path = ASSETS_DIR / "char_xie_heng.jpg"

    # 空景绝不传入带人物的风格图，杜绝背景出现残影射手
    print(" ", generate_one(key, ASSET_PROMPTS[SCENE_PLATE_NAME], [], plate_path, SCENE_PLATE_NAME), flush=True)
    style_refs = [STYLE_REF] if STYLE_REF.is_file() else []
    print(" ", generate_one(key, ASSET_PROMPTS["char_xie_heng.jpg"], style_refs + [plate_path], char_path, "char_xie_heng.jpg"), flush=True)

    print("=== STEP 2: Generating 8 clean epic xuanhuan 9:16 keyframes ===", flush=True)
    jobs = []
    for s in xh.SHOTS:
        idx = s["idx"]
        vis, inc_char = SHOT_VISUALS[idx]
        refs: list[Path] = [char_path, plate_path] if inc_char else [plate_path]
        out_p = xh.LOCAL_SERIES_DIR / xh.EP_SLUG / "keyframes" / f"shot_{idx:02d}.jpg"
        jobs.append((idx, vis, refs, out_p, f"s{idx:02d}"))

    done = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        futs = [ex.submit(generate_one, key, vis, refs, out_p, tag) for _idx, vis, refs, out_p, tag in jobs]
        for fut in concurrent.futures.as_completed(futs):
            done += 1
            print(f"  [{done}/{len(jobs)}] {fut.result()}", flush=True)

    cast_sheet, board_sheet = build_contact_sheets()
    print(f"CONTACT_SHEETS: cast={cast_sheet} board={board_sheet}", flush=True)
    print(f"=== ALL CLEAN XUANHUAN ASSETS DONE in {time.time()-t0:.1f}s -> Staging to k3s-nas Studio ===", flush=True)
    xh.stage_to_pod(allow_missing_kf=False)


if __name__ == "__main__":
    main()
