#!/usr/bin/env python3
"""使用本机 ~/.secrets/gemini_api_key 并发生成《满城风雪，世子执棋问罪》（图 1 暗黑清冷 3D 国风，0 GPU 消耗）：
1) 1 张 100% 空无一人的水墨山水屏风 + 紫檀圈椅暗黑清冷书房母版 + 1 张原创清冷暗黑美型世子沈砚核心定妆图
2) 8 张锁定沈砚颜面/微湿光泽墨发/暗银刺绣玄黑宽袍与水墨书房环境的 9:16 极美首帧（零水印零擦边）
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
from scripts import render_shenyan_dark_chess as sy

KEY_FILE = Path.home() / ".secrets" / "gemini_api_key"
MODELS = ["nano-banana-pro-preview", "gemini-3-pro-image", "gemini-3.1-flash-image"]
ASSETS_DIR = sy.LOCAL_SERIES_DIR / "assets"
STYLE_REF = Path("/tmp/memento_images/08cc7ad3-d84b-4383-8517-7d377a599298/image_6b06d2e97f2e_1.jpg")
SCENE_PLATE_NAME = "scene_ink_study.jpg"

DARK_3D_STYLE_GUARD = (
    "Semi-realistic 3D Chinese historical dark-aesthetic CGI donghua film frame (Unreal Engine 5 cinematic rendering), "
    "ethereal cold-jade East Asian aristocratic beauty, hyper-fine silky tousled ink-black hair strands, "
    "obsidian black silk robes richly embroidered with delicate silver-thread clouds, carved dark rosewood Ming-style official armchair, "
    "grand monochrome Chinese ink-wash mountain painting screen, cool silvery-pale slant afternoon window daylight with subtle floating dust motes and refined moody shadows. "
    "Strictly ZERO watermarks, ZERO logos, ZERO Douyin handles, ZERO calligraphy stamps, ZERO text overlays."
)

ASSET_PROMPTS = {
    SCENE_PLATE_NAME: (
        f"{DARK_3D_STYLE_GUARD} "
        "Completely EMPTY serene 9:16 vertical establishing master background plate of a classical austere Chinese nobleman study "
        "(STRICTLY ZERO PEOPLE, ZERO CHARACTERS, ZERO WATERMARKS): "
        "a tall refined monochrome Chinese ink-wash misty mountain painting screen spanning the rear wall softly bathed in diagonal cool pale afternoon sunlight beams, "
        "centered before the screen is an empty carved dark rosewood official armchair with antique brass corner fittings, "
        "in the lower foreground sits a dark polished wooden low desk holding an antique wooden Go board with scattered glossy black obsidian and white jade Go stones beside a dark glazed Jian-ware porcelain teacup emitting faint wisps of steam."
    ),
    "char_shen_yan.jpg": (
        f"{DARK_3D_STYLE_GUARD} "
        "Use the attached reference ONLY for its semi-realistic 3D Chinese dark-aesthetic CGI rendering polish, silky tousled ink-black hair physics, cool pale window daylight, rosewood chair and ink-wash mountain screen atmosphere, and obsidian-silver silk embroidery richness "
        "(STRICTLY REMOVE any circular chest watermark stamp and any bottom text/logo; keep the obsidian silk robes tastefully draped and modestly layered at the collar showing only subtle refined collarbone — NEVER bare chest/abdomen). "
        "Create a COMPLETELY ORIGINAL waist-up centered portrait of Shen Yan, a breathtakingly handsome 22-year-old Chinese aristocratic schemer seated languidly in the carved dark rosewood official armchair from the empty study reference: "
        "cold-jade ethereal East Asian nobleman features, sharp straight dark eyebrows, narrow mesmerizing dark phoenix eyes with subtle muted crimson-amber shading at the outer eye corners, sculpted nose and cool sculpted lips; "
        "glossy slightly tousled ink-black long hair half-swept back and cascading over his shoulders with delicate stray wisps framing his forehead and temples; "
        "wearing heavy layered obsidian-black silk broad-sleeved robes intricately embroidered with faint antique-silver swirling cloud patterns, collar gracefully crossed showing only a tasteful hint of collarbone, resting one slender pale hand calmly on the wooden armrest. ZERO watermarks, ZERO text."
    ),
}

SHOT_VISUALS: dict[int, tuple[str, bool]] = {
    1: (
        "Iconic medium close-up centered on Shen Yan seated languidly in the carved dark rosewood official armchair before the monochrome ink-wash mountain painting screen from the empty study reference (ZERO text, ZERO watermarks, modestly draped obsidian-silver silk collar showing only subtle collarbone): "
        "exact ethereal cold-jade face, glossy tousled ink-black long hair with stray forehead strands, narrow crimson-tinted phoenix eyes, and obsidian silver-embroidered robes from the character sheet. "
        "Resting one arm casually on the dark wooden armrest while holding a glossy black obsidian Go stone lightly between his slender pale fingers, he tilts his chin subtly and fixes a lazy, dangerously amused gaze straight into camera.",
        True,
    ),
    2: (
        "High-angle hyper-detailed cinematic macro close-up over the antique wooden Go board on the dark desk from the study reference (NO face, ZERO text, ZERO watermarks): "
        "cool pale diagonal window light illuminates the wooden grid and clusters of smooth white jade Go stones; Shen Yan's pale slender right hand emerging from an obsidian silk broad sleeve embroidered with fine silver cloud thread holds a glossy black obsidian Go stone poised just as it clicks decisively onto the central intersection, sealing off the white stones.",
        True,
    ),
    3: (
        "Tight three-quarter dramatic close-up of Shen Yan inside the classical ink-wash study from the reference (ZERO text, ZERO watermarks): "
        "he leans subtly upright from the dark rosewood armchair as a crisp slash of cool pale window sunlight cuts across his sculpted cold-jade cheekbone and glossy tousled ink-black hair strands; "
        "his narrow dark crimson-cornered phoenix eyes look piercingly slightly off-camera with quiet lethal certainty.",
        True,
    ),
    4: (
        "Low tabletop cinematic macro close-up in cool slant window daylight from the study reference (NO face, ZERO text, ZERO watermarks): "
        "Shen Yan's pale slender fingers framed by silver-embroidered obsidian silk cuff rest delicately against the rim of a dark glazed Jian-ware porcelain teacup sliding smoothly across the polished dark wooden table toward foreground camera, pale translucent steam rising gently from the warm amber tea with blurred Go stones nearby.",
        True,
    ),
    5: (
        "Intimate overpowering first-person POV tight close-up inside the ink-wash study (ZERO text, ZERO watermarks): "
        "Shen Yan leans smoothly forward across the dark desk close to the lens, glossy tousled ink-black hair strands falling forward across his brow and jawline, cool pale window light catching the muted crimson tint at the corners of his heavy-lidded dark eyes as he stares straight down into camera with quiet inescapable dominance.",
        True,
    ),
    6: (
        "Slightly low-angle atmospheric medium shot inside the classical ink-wash study from the reference (ZERO text, ZERO watermarks): "
        "Shen Yan reclines gracefully back into the carved dark rosewood official armchair centered before the grand monochrome ink-wash mountain screen, voluminous obsidian silk sleeves with fine silver embroidery draped lazily over both armrests, delicate dust motes drifting in cool diagonal sunbeams around his motionless sovereign posture.",
        True,
    ),
    7: (
        "Ultra-tight mesmerizing facial close-up filling the 9:16 vertical frame with Shen Yan's ethereal cold-jade face, sharp dark brows, narrow crimson-cornered phoenix eyes, and glossy black stray hair wisps (ZERO text, ZERO watermarks): "
        "head tilted slightly to one side in cool chiaroscuro window light, the icy stillness in his dark eyes warming into a slow, dangerous, playfully amused half-smile aimed directly at camera.",
        True,
    ),
    8: (
        "Tight waist-up cinematic medium close-up (NOT wide full-body, crop tightly from chest up across the wooden Go board, ZERO text, ZERO watermarks): "
        "seated forward with effortless sovereign poise before the blurred monochrome ink-wash mountain screen, Shen Yan's upper torso fills the vertical frame as his pale slender fingertips rest lightly atop a glossy black Go stone on the board in the lower foreground, diagonal cool afternoon light sculpted across his cold-jade cheekbones, glossy dark hair strands, and silver-embroidered obsidian lapels as he looks straight into camera with languid unshakeable dominance.",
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
        "Generate a breathtaking 9:16 vertical semi-realistic 3D Chinese dark-aesthetic historical CGI donghua film frame. "
        "Strictly ZERO watermarks, ZERO logos, ZERO chest stamps, ZERO Douyin text, ZERO Chinese characters. "
        "Keep robes modestly layered at the collar showing at most a tasteful subtle collarbone (NEVER bare torso). "
        "When character and empty study references are attached, strictly preserve the EXACT facial identity, glossy tousled ink-black hair, crimson-tinted phoenix eyes, obsidian silver-embroidered robes, rosewood official armchair, and ink-wash mountain screen.\n\n"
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
        ASSETS_DIR / "char_shen_yan.jpg",
    ]
    cast_sheet = sy.ARTIFACT_DIR / f"{sy.SERIES_SLUG}_cast_and_scene_sheet.jpg"
    args = [ff, "-y", "-v", "error"]
    for p in cast_imgs:
        args += ["-i", str(p)]
    args += [
        "-filter_complex",
        "[0:v]scale=480:854[v0];[1:v]scale=480:854[v1];[v0][v1]hstack=inputs=2[out]",
        "-map", "[out]", "-q:v", "2", str(cast_sheet),
    ]
    vid.run(args)

    kf_dir = sy.LOCAL_SERIES_DIR / sy.EP_SLUG / "keyframes"
    kf_imgs = [kf_dir / f"shot_{i:02d}.jpg" for i in range(1, 9)]
    board_sheet = sy.ARTIFACT_DIR / f"{sy.SERIES_SLUG}_8shots_storyboard_sheet.jpg"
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

    print("=== STEP 1: Generating EMPTY Ink-Wash Study plate + Shen Yan 3D dark hero portrait ===", flush=True)
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    plate_path = ASSETS_DIR / SCENE_PLATE_NAME
    char_path = ASSETS_DIR / "char_shen_yan.jpg"

    # 空景绝不传入带人物的风格图，杜绝背景出现残影
    print(" ", generate_one(key, ASSET_PROMPTS[SCENE_PLATE_NAME], [], plate_path, SCENE_PLATE_NAME), flush=True)
    style_refs = [STYLE_REF] if STYLE_REF.is_file() else []
    print(" ", generate_one(key, ASSET_PROMPTS["char_shen_yan.jpg"], style_refs + [plate_path], char_path, "char_shen_yan.jpg"), flush=True)

    print("=== STEP 2: Generating 8 clean dark-3D guofeng 9:16 keyframes ===", flush=True)
    jobs = []
    for s in sy.SHOTS:
        idx = s["idx"]
        vis, inc_char = SHOT_VISUALS[idx]
        refs: list[Path] = [char_path, plate_path] if inc_char else [plate_path]
        out_p = sy.LOCAL_SERIES_DIR / sy.EP_SLUG / "keyframes" / f"shot_{idx:02d}.jpg"
        jobs.append((idx, vis, refs, out_p, f"s{idx:02d}"))

    done = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        futs = [ex.submit(generate_one, key, vis, refs, out_p, tag) for _idx, vis, refs, out_p, tag in jobs]
        for fut in concurrent.futures.as_completed(futs):
            done += 1
            print(f"  [{done}/{len(jobs)}] {fut.result()}", flush=True)

    cast_sheet, board_sheet = build_contact_sheets()
    print(f"CONTACT_SHEETS: cast={cast_sheet} board={board_sheet}", flush=True)
    print(f"=== ALL 10 DARK-3D GUOFENG ASSETS DONE in {time.time()-t0:.1f}s -> Staging to k3s-nas Studio ===", flush=True)
    sy.stage_to_pod(allow_missing_kf=False)


if __name__ == "__main__":
    main()
