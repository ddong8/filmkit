#!/usr/bin/env python3
"""《皮衣归来：我，黄仁勋，来应聘英伟达新 CEO》（单集 10 镜 · 约 60 秒 · 2026 年 11 月时事搞笑短片）
明亮美式硅谷轻喜剧实拍 + 双路并发 H3 (20 步 + 原生 Blackwell SDPA) + 自动声纹锁 + 双路 SeedVR2 7B FP16 1080P 超分
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import video as vid
from filmkit.pipeline.dialogue import detect_speech_pauses
from scripts import render_golden_anniversary_ep01_to_05 as base_mod

SERIES_SLUG = "jensen_returns_nvidia"
SERIES_NAME = "皮衣归来：我黄仁勋来应聘英伟达新CEO"
META_FILE = ROOT / "films" / SERIES_SLUG / "studio_meta_1min.json"
ARTIFACT_DIR = Path("/Users/haixingdong/.gemini/antigravity-cli/brain/79bd668f-9a95-4a72-829e-712184af9fe3")
LOCAL_SERIES_DIR = ROOT / "films" / SERIES_SLUG
POD_WORK = f"/data/filmkit/films/_batch_{SERIES_SLUG}_1min"

VOICE_JENSEN = (
    "natural charismatic 63-year-old Taiwanese-American tech founder male voice speaking brisk witty Mandarin with light upbeat Taiwanese-Mandarin charm, "
    "playfully deadpan, super confident, comedic timing like a Silicon Valley satire show, zero robotic tone"
)
VOICE_HARVEY = (
    "natural stern 70-year-old senior corporate board chairman male voice speaking crisp expressive Mandarin dubbing for a workplace comedy, "
    "deadpan stiff authority that cracks into flustered exasperation, comedic timing"
)
VOICE_COLETTE = (
    "natural sharp poised 59-year-old female corporate executive voice speaking crisp witty Mandarin dubbing for a workplace comedy, "
    "smart confident dry humor and playful authority"
)
VOICE_LISA = (
    "natural poised 57-year-old Asian-American female tech CEO voice speaking smooth amused Mandarin with subtle cheerful Taiwanese-Mandarin poise, "
    "delightfully amused and casually smug comedic delivery"
)

SCENE_HQ_LOBBY = (
    "Bright sunlit Silicon Valley tech headquarters glass entrance plaza and futuristic geometric green-accented atrium in crisp California daylight, "
    "vibrant high-key comedy cinema lighting like the HBO show Silicon Valley, lush green plants and colorful floral bouquets lined along the glass doors"
)
SCENE_BOARDROOM = (
    "Bright airy modern Silicon Valley glass-walled executive conference room flooded with crisp California sunlight, "
    "sleek white conference table, soft-focus green architectural beams outside, vibrant crisp workplace comedy cinematography"
)
SCENE_OPEN_OFFICE = (
    "Bright vibrant modern Silicon Valley open-plan engineering floor bathed in natural skylight, "
    "energetic young engineers at sleek desks with glowing green accent lighting, lively upbeat comedy cinema cinematography"
)
SCENE_RIVAL_OFFICE = (
    "Bright sunlit modern high-rise executive office with warm crimson-red modern art accents and floor-to-ceiling sunny California skyline view, "
    "crisp high-clarity workplace comedy cinematography"
)

CHARACTERS_SPEC = [
    {
        "name": "老黄",
        "role": "创始人应聘者 · 63岁标志性银白发黑皮衣科技大佬",
        "look": "63岁幽默自信的华裔科技大佬，标志性银白中分短发、细框眼镜、标志性黑色鳄鱼纹皮夹克配黑T恤",
        "voice": "zh-CN-YunjianNeural",
        "asset": "char_laohuang.jpg",
        "slug": "laohuang",
    },
    {
        "name": "哈维",
        "role": "独立董事长 · 70岁严肃老派白人董事长",
        "look": "70岁银发白人男性董事长，戴玳瑁老花镜，笔挺深灰三件套西装配深蓝领带",
        "voice": "zh-CN-YunyangNeural",
        "asset": "char_harvey.jpg",
        "slug": "harvey",
    },
    {
        "name": "科莱特",
        "role": "代理CEO · 59岁精明干练欧美女性高管",
        "look": "59岁干练优雅欧美女性高管，利落金棕色短发，明快宝蓝色职业西装内搭白色丝绸衬衫",
        "voice": "zh-CN-XiaoxiaoNeural",
        "asset": "char_colette.jpg",
        "slug": "colette",
    },
    {
        "name": "表妹苏妈",
        "role": "对手芯片厂掌门人 · 57岁红西装优雅女高管",
        "look": "57岁优雅从容华裔女性科技高管，及肩深色直发、珍珠耳钉，标志性亮红色修身西装",
        "voice": "zh-CN-XiaoyiNeural",
        "asset": "char_suma.jpg",
        "slug": "suma",
    },
]


def _h3(scene: str, action: str, voice: str, tone: str, line: str, sound: str, music: str) -> str:
    return (
        "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
        f"integrated_multimodal_description: [Shot 1] {scene}, {action} "
        f"Speaking in a {voice}, {tone}, (S1) says: <d>[Chinese] {line}</d>\n"
        f"overall_soundscape: {sound}\n"
        f"non_diegetic_music: {music}"
    )


EPISODES = [
    {
        "num": 1,
        "slug": "ep01",
        "title": "皮衣归来：我，黄仁勋，来应聘英伟达新CEO",
        "story_text": "2026年11月老黄卸任十一天后，穿标志性黑皮衣贴歪假胡子、手拿热狗重返总部面试新CEO，与强硬拒复职的独立董事长哈维、手握1158亿美元财报提前发12月加薪的代理CEO科莱特及吃瓜神补刀的表妹苏妈展开60秒爆笑对决，最后戴上首席皮衣实习生工牌回归。",
        "shots": [
            {
                "idx": 1, "speaker": "老黄", "cast": ["老黄"], "length": 141, "seed": 7101,
                "line": "走了十一天，总部门口花都摆满啦？别哭了，你们的皮衣男人回来应聘新 CEO 了！",
                "prompt": _h3(
                    SCENE_HQ_LOBBY,
                    "live-action lively bright comedy tracking medium shot. Striding confidently past colorful floral bouquets lining the glass entrance in his iconic black motorcycle leather jacket over black tee, tucking a paper resume folder under one arm and holding a classic American hot dog in the other hand, 63-year-old silver-haired tech founder (S1) pushes up his sunglasses with a mischievous triumphant grin.",
                    VOICE_JENSEN, "upbeat, swaggering, playfully dramatic and cheeky",
                    "走了十一天，总部门口花都摆满啦？别哭了，你们的皮衣男人回来应聘新 CEO 了！",
                    "Sunny outdoor plaza acoustics, confident footsteps and light sliding glass door chime.",
                    "Bouncy playful Silicon Valley sitcom pizzicato strings and upbeat synth bass low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 2, "speaker": "哈维", "cast": ["哈维", "老黄"], "length": 141, "seed": 7102,
                "line": "董事会刚宣布绝不让你复职！你贴个假胡子穿件黑皮衣，就想来面试新 CEO？",
                "prompt": _h3(
                    SCENE_BOARDROOM,
                    "live-action deadpan sitcom medium two-shot across the white glass conference table. Wearing his dark-grey suit and tortoiseshell reading glasses, 70-year-old stern board chairman Harvey (S1) leans forward staring in utter disbelief at silent black-leather-jacket founder (S2) sitting cheerfully across from him wearing a hilariously crooked fake mustache.",
                    VOICE_HARVEY, "exasperated, incredulous, deadpan corporate indignation",
                    "董事会刚宣布绝不让你复职！你贴个假胡子穿件黑皮衣，就想来面试新 CEO？",
                    "Crisp sunlit modern conference room acoustics, crisp paper slap on table.",
                    "Quirky deadpan office comedy bass pluck low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 3, "speaker": "老黄", "cast": ["老黄"], "length": 158, "seed": 7103,
                "line": "董事长看清楚，我简历写的是 J-E-N-S-O-N！网上十八万人联署保的也是这位拼错的哥们，跟我没关系！",
                "prompt": _h3(
                    SCENE_BOARDROOM,
                    "live-action comedic close-up at the sunlit conference table. Calmly peeling off the crooked fake mustache with a completely straight face, 63-year-old silver-haired founder in black leather jacket (S1) taps his paper resume earnestly with one hand and gestures proudly with comedic innocence.",
                    VOICE_JENSEN, "hilariously deadpan, earnestly persuasive and cheeky",
                    "董事长看清楚，我简历写的是 J-E-N-S-O-N！网上十八万人联署保的也是这位拼错的哥们，跟我没关系！",
                    "Crisp conference room acoustics, light flick of paper resume.",
                    "Playful cheeky sitcom woodwind and bass groove low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 4, "speaker": "科莱特", "cast": ["科莱特", "老黄"], "length": 158, "seed": 7104,
                "line": "老黄，你刚走五天，咱三季度营收干到一千一百五十八亿美元，下季指引一千三百亿——没你也照样起飞啊？",
                "prompt": _h3(
                    SCENE_BOARDROOM,
                    "live-action sharp sitcom medium two-shot. Striding brightly into the sunlit boardroom in her crisp royal-blue blazer, 59-year-old interim CEO Colette (S1) slams a thick financial binder with a glowing upward green chart onto the glass table and raises one eyebrow playfully toward silent black-leather-jacket founder (S2).",
                    VOICE_COLETTE, "smug, witty, crisp corporate banter with playful tease",
                    "老黄，你刚走五天，咱三季度营收干到一千一百五十八亿美元，下季指引一千三百亿——没你也照样起飞啊？",
                    "Bright conference room acoustics, crisp thud of thick earnings binder hitting the glass table.",
                    "Snappy upbeat tech-comedy percussion and bass low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 5, "speaker": "老黄", "cast": ["老黄"], "length": 158, "seed": 7105,
                "line": "醒醒！那是我的 Vera Rubin 首季狂卖两百亿！没有我亲自去夜市请台积电吃饭，下代芯片谁给你插队流片？",
                "prompt": _h3(
                    SCENE_BOARDROOM,
                    "live-action dramatic comedic close-up. Unzipping his black leather jacket with theatrical flair, 63-year-old silver-haired founder (S1) pulls out a gleaming oversized futuristic golden-black GPU chip module like a magic trick and props it proudly on the table with gleaming eyes.",
                    VOICE_JENSEN, "passionate, keynote-style swagger mixed with hilarious street-smart pride",
                    "醒醒！那是我的 Vera Rubin 首季狂卖两百亿！没有我亲自去夜市请台积电吃饭，下代芯片谁给你插队流片？",
                    "Bright conference room acoustics, crisp zipper zip and solid metallic clack of chip board on table.",
                    "Mock-epic playful orchestral synth hit transitioning to bouncy comedy beat low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 6, "speaker": "科莱特", "cast": ["科莱特"], "length": 141, "seed": 7106,
                "line": "别听老黄画饼！春天涨薪和股票咱们提前到十二月发！大家说，还需要他回来吗？",
                "prompt": _h3(
                    SCENE_OPEN_OFFICE,
                    "live-action energetic sunlit comedy medium shot on the bustling open engineering floor. Holding a sleek bright green megaphone in one hand and waving bonus envelopes in the other in her royal-blue blazer, 59-year-old Colette (S1) beams triumphantly while joyful young engineers cheer and raise hands around her.",
                    VOICE_COLETTE, "rallying, cheerful, playfully competitive and triumphant",
                    "别听老黄画饼！春天涨薪和股票咱们提前到十二月发！大家说，还需要他回来吗？",
                    "Lively bright open office acoustics, cheerful crowd applause and upbeat buzz.",
                    "Energetic playful tech-sitcom funk guitar and claps low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 7, "speaker": "表妹苏妈", "cast": ["表妹苏妈"], "length": 141, "seed": 7107,
                "line": "表哥可千万别回去！英伟达董事会继续硬气点，咱们 AMD 数据中心今年冲冠就靠你们神助攻了！",
                "prompt": _h3(
                    SCENE_RIVAL_OFFICE,
                    "live-action witty bright cameo close-up by sunny high-rise windows. Wearing her signature tailored crimson-red blazer and pearl studs, 57-year-old rival female chip CEO (S1) glances at breaking news on her smartphone, lets out an amused graceful laugh, and raises a white ceramic coffee mug playfully toward camera.",
                    VOICE_LISA, "delightedly amused, gracefully teasing, joyfully smug",
                    "表哥可千万别回去！英伟达董事会继续硬气点，咱们 AMD 数据中心今年冲冠就靠你们神助攻了！",
                    "Quiet bright sunlit executive office acoustics, gentle clink of porcelain coffee mug.",
                    "Sassy lighthearted comedy jazz-pizzicato cue low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 8, "speaker": "哈维", "cast": ["哈维"], "length": 141, "seed": 7108,
                "line": "咳……要回来也行，先回答外媒最关心的问题：你在食堂到底说没说过，热狗不算三明治？",
                "prompt": _h3(
                    SCENE_BOARDROOM,
                    "live-action hilarious flustered close-up in the sunlit boardroom. Glancing nervously down at his smartphone, 70-year-old chairman Harvey (S1) loosens his necktie sweating slightly, clears his throat awkwardly, and tries to sound terribly solemn as he asks an absurd tabloid question.",
                    VOICE_HARVEY, "nervously clearing throat, flustered yet hilariously overly serious",
                    "咳……要回来也行，先回答外媒最关心的问题：你在食堂到底说没说过，热狗不算三明治？",
                    "Quiet bright boardroom acoustics, comedic nervous throat clear.",
                    "Quirky suspenseful comedy timpani tap and playful bassoon low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 9, "speaker": "老黄", "cast": ["老黄"], "length": 141, "seed": 7109,
                "line": "热狗当然不是三明治！买得越多省得越多！再不签我入职，我明天就去帮马斯克手搓十万张卡！",
                "prompt": _h3(
                    SCENE_BOARDROOM,
                    "live-action laugh-out-loud heroic close-up. Taking a bold crisp bite out of his American hot dog with the solemn gravity of a keynote speech, 63-year-old silver-haired founder in black leather jacket (S1) points enthusiastically toward camera with a cheeky triumphant grin.",
                    VOICE_JENSEN, "booming keynote passion turned hilarious playful ultimatum",
                    "热狗当然不是三明治！买得越多省得越多！再不签我入职，我明天就去帮马斯克手搓十万张卡！",
                    "Bright conference room acoustics, light humorous crunch and confident desk tap.",
                    "Punchy upbeat Silicon Valley comedy groove swelling brightly beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 10, "speaker": "老黄", "cast": ["老黄", "哈维", "科莱特"], "length": 141, "seed": 7110,
                "line": "妥了！CEO 你们慢慢招，我先拿一美元年薪当首席皮衣实习生——兄弟们，Rubin 机柜给我拉满！",
                "prompt": _h3(
                    SCENE_HQ_LOBBY,
                    "live-action radiant comedic grand finale shot in the sunlit green tech lobby. In foreground, 63-year-old black-leather-jacket founder (S1) cheerfully loops a bright lime-green lanyard intern badge around his neck and flashes a huge enthusiastic thumbs-up directly to camera; slightly behind him in bright soft focus, silent Harvey (S2) facepalms helplessly while silent Colette (S3) shakes her head laughing.",
                    VOICE_JENSEN, "jubilant, hilarious, full keynote victory energy",
                    "妥了！CEO 你们慢慢招，我先拿一美元年薪当首席皮衣实习生——兄弟们，Rubin 机柜给我拉满！",
                    "Bright airy sunlit tech lobby acoustics, cheerful office cheers.",
                    "Upbeat celebratory sitcom theme brass and funky synth finale chord resolving crisply beneath the clear Mandarin dialogue.",
                ),
            },
        ],
    },
]


def stage_1min_to_pod(allow_missing_kf: bool = False):
    kube, pod = base_mod._kube_pod()
    assets_dir = LOCAL_SERIES_DIR / "assets"
    ep = EPISODES[0]
    slug = ep["slug"]
    mkdir_cmd = f"mkdir -p {POD_WORK} /data/filmkit/films/{SERIES_SLUG}/assets /data/filmkit/films/{SERIES_SLUG}_{slug}/keyframes /data/filmkit/films/{SERIES_SLUG}_{slug}/clips_h3"
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "sh", "-c", mkdir_cmd], check=True)

    up_chars = 0
    for ch in CHARACTERS_SPEC:
        p = assets_dir / ch["asset"]
        if p.is_file() and p.stat().st_size > 20_000:
            subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(p), f"memento/{pod}:/data/filmkit/films/{SERIES_SLUG}/assets/{ch['asset']}"], check=True)
            up_chars += 1
        elif not allow_missing_kf:
            raise FileNotFoundError(f"Missing char: {p}")

    up_kfs = 0
    for s in ep["shots"]:
        src = LOCAL_SERIES_DIR / slug / "keyframes" / f"shot_{s['idx']:02d}.jpg"
        if src.is_file() and src.stat().st_size > 20_000:
            subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(src), f"memento/{pod}:/data/filmkit/films/{SERIES_SLUG}_{slug}/keyframes/shot_{s['idx']:02d}.jpg"], check=True)
            up_kfs += 1
        elif not allow_missing_kf:
            raise FileNotFoundError(f"Missing kf: {src}")

    seed_payload = {
        "series_name": SERIES_NAME,
        "series_slug": SERIES_SLUG,
        "characters": [dict(ch, has_asset=bool((assets_dir / ch["asset"]).is_file())) for ch in CHARACTERS_SPEC],
        "episodes": [{
            "num": 1, "slug": slug, "title": ep["title"], "story_text": ep["story_text"],
            "shots": [
                {
                    "idx": s["idx"], "speaker": s["speaker"], "cast": s["cast"], "line": s["line"],
                    "duration": round(s["length"] / 24.0, 2), "prompt": s["prompt"],
                    "has_kf": bool((LOCAL_SERIES_DIR / slug / "keyframes" / f"shot_{s['idx']:02d}.jpg").is_file()),
                }
                for s in ep["shots"]
            ],
        }],
    }
    Path("/tmp/jensen1m_seed.json").write_text(json.dumps(seed_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", "/tmp/jensen1m_seed.json", f"memento/{pod}:{POD_WORK}/seed.json"], check=True)

    init_py = f"""
import json, sys
from pathlib import Path
sys.path.insert(0, '/app')
from filmkit.serve.studio_store import StudioStore

data = json.loads(Path('{POD_WORK}/seed.json').read_text(encoding='utf-8'))
s = StudioStore(Path('/data/filmkit/.filmkit_serve/studio.db'))
proj = next((p for p in s.list_projects() if p['slug'] == data['series_slug']), None)
if not proj:
    proj = s.create_project(
        name=data['series_name'], slug=data['series_slug'],
        style='Bright sunlit Silicon Valley workplace satire comedy, crisp high-key natural daylight, 85mm cinema lens',
        aspect='vertical', default_engine='h3', preset='live_action_drama',
    )
pid = proj['id']
existing_chars = {{c['name']: c for c in s.list_characters(pid)}}
for ch in data['characters']:
    ref_rel = f"films/{{data['series_slug']}}/assets/{{ch['asset']}}" if ch.get('has_asset') else ''
    if ch['name'] in existing_chars:
        s.update_character(existing_chars[ch['name']]['id'], role=ch['role'], look=ch['look'], voice=ch['voice'], reference_path=ref_rel)
    else:
        s.create_character(pid, name=ch['name'], role=ch['role'], look=ch['look'], voice=ch['voice'], reference_path=ref_rel)

ep = data['episodes'][0]
existing_eps = {{e['slug']: e for e in s.list_episodes(pid)}}
if ep['slug'] in existing_eps:
    eid = existing_eps[ep['slug']]['id']
    s.update_episode(eid, title=ep['title'], story_text=ep['story_text'], subtitle_preset='cinema_sub', export_profile='clean_film')
else:
    eid = s.create_episode(pid, title=ep['title'], slug=ep['slug'], aspect='vertical', engine='h3', subtitle_preset='cinema_sub', story_text=ep['story_text'], export_profile='clean_film')['id']

shots_in = [
    {{'shot_type': 'comfy', 'duration': sh['duration'], 'motion': 'none', 'cast': sh['cast'], 'dialogue': f"{{sh['speaker']}}：{{sh['line']}}", 'subtitle': sh['line'], 'prompt': sh['prompt']}}
    for sh in ep['shots']
]
created_shots = s.replace_episode_shots(eid, shots_in)
for sh, sh_meta in zip(created_shots, ep['shots']):
    if sh_meta.get('has_kf'):
        idx = sh['sort_order']
        s.add_shot_candidate(sh['id'], path=f"films/{{data['series_slug']}}_{{ep['slug']}}/keyframes/shot_{{idx:02d}}.jpg", kind='image', source='gemini_jensen1m_kf')
s.close()
print('JENSEN1M_META:' + json.dumps({{'project_id': pid, 'episode_ids': {{ep['slug']: eid}}}}, ensure_ascii=False))
"""
    out = subprocess.check_output(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", init_py], text=True)
    meta = next((json.loads(l.split("JENSEN1M_META:", 1)[1]) for l in out.splitlines() if l.startswith("JENSEN1M_META:")), None)
    if not meta:
        raise RuntimeError(f"stage failed: {out}")
    META_FILE.parent.mkdir(parents=True, exist_ok=True)
    META_FILE.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    total_sec = sum(s["length"] for s in ep["shots"]) / 24.0
    print(f"[stage-jensen1m] 已同步线上演播台 1 集 10 镜（约 {total_sec:.1f}s，角色 {up_chars}/4，关键帧 {up_kfs}/10）: {meta}", flush=True)
    return meta


def master_1min(use_1080p: bool = True):
    kube, pod = base_mod._kube_pod()
    meta = json.loads(META_FILE.read_text(encoding="utf-8"))
    ep = EPISODES[0]
    slug = ep["slug"]
    ep_id = meta["episode_ids"][slug]
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    w_out, h_out = (1080, 1920) if use_1080p else (576, 1024)
    tag = "1080p" if use_1080p else "nosr"
    clip_suffix = "1080p_seedvr2.mp4" if use_1080p else "h3_raw.mp4"
    min_bytes = 1_000_000 if use_1080p else 200_000

    local_out = LOCAL_SERIES_DIR / slug
    local_clips = local_out / f"clips_{tag}"
    local_clips.mkdir(parents=True, exist_ok=True)
    pod_ep_dir = f"/data/filmkit/films/{SERIES_SLUG}_{slug}"
    for s in ep["shots"]:
        idx = s["idx"]
        dst_local = local_clips / f"shot_{idx:02d}_{clip_suffix}"
        if not (dst_local.is_file() and dst_local.stat().st_size > min_bytes):
            subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", f"memento/{pod}:{pod_ep_dir}/clips_h3/shot_{idx:02d}_{clip_suffix}", str(dst_local)], check=True)

    work = local_out / f"_work_{tag}"
    work.mkdir(parents=True, exist_ok=True)
    segments, durations, sub_entries, sub_pauses = [], [], [], []
    cur_t = 0.0
    for s in ep["shots"]:
        idx = s["idx"]
        seg_name = f"seg_{idx:02d}.mp4"
        seg_path = work / seg_name
        vid.normalize_clip(ff, local_clips / f"shot_{idx:02d}_{clip_suffix}", seg_path, w_out, h_out, 24, crf=16, preset="medium", threads=4)
        dur = vid.probe_duration(seg_path, ff, fp)
        segments.append(seg_name)
        durations.append(dur)
        pauses = detect_speech_pauses(ff, seg_path, noise_db=-30.0, min_dur=0.18)
        sub_pauses.append([cur_t + t for t in pauses])
        sub_entries.append((cur_t + 0.14, max(cur_t + 1.0, cur_t + dur - 0.14), s["line"]))
        cur_t += dur

    total = sum(durations)
    ass_name = f"{SERIES_SLUG}_{slug}.ass"
    vid.write_ass(
        work / ass_name, sub_entries, width=w_out, height=h_out, preset="cinema_sub",
        title_banner="", split_sentences=True, highlight_keywords=(),
        subtitle_pauses=sub_pauses, strip_speaker=True,
    )
    vid.concat_video(ff, work, segments, "_cat.mp4")
    native_audio = vid.concat_audio(ff, work, segments, durations, "_cat_audio.m4a", fp)
    out_mp4 = vid.finalize(
        ff, work, "_cat.mp4", f"{SERIES_SLUG}_1min_{tag}_final.mp4",
        subtitle_filter=vid.build_ass_filter(ass_name), native_audio=native_audio, native_volume=1.0,
        fade_out=0.6, video_fade_out=0.6, total=total, crf=16, preset="medium", threads=4,
        loudnorm=True, target_lufs=-15.0, film_finish=False,
    )
    final_local = LOCAL_SERIES_DIR / f"{SERIES_SLUG}_1min_{tag}_final.mp4"
    shutil.copy2(out_mp4, final_local)
    shutil.copy2(out_mp4, ARTIFACT_DIR / final_local.name)
    print(f"MASTER_JENSEN1M_DONE [{tag}]: {final_local} ({total:.2f}s, {final_local.stat().st_size/1024/1024:.2f} MB)", flush=True)

    studio_ep_dir = f"/data/filmkit/films/{SERIES_SLUG}_{slug}"
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "mkdir", "-p", studio_ep_dir], check=True)
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(final_local), f"memento/{pod}:{studio_ep_dir}/{SERIES_SLUG}_{slug}_final.mp4"], check=True)
    src_tag = "comfy_h3+seedvr2:7b_fp16" if use_1080p else "comfy_h3:576p_nosr_20s"
    sync_py = f"""
import sys
from pathlib import Path
sys.path.insert(0, '/app')
from filmkit.serve.studio_store import StudioStore
s = StudioStore(Path('/data/filmkit/.filmkit_serve/studio.db'))
for sh in s.list_shots('{ep_id}'):
    idx = sh['sort_order']
    s.add_shot_candidate(sh['id'], path=f'films/{SERIES_SLUG}_{slug}/clips_h3/shot_{{idx:02d}}_{clip_suffix}', kind='clip', source='{src_tag}')
s.close()
print('STUDIO_SYNCED_JENSEN1M: 10')
"""
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", sync_py], check=True)


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "stage"
    if mode == "stage":
        stage_1min_to_pod(allow_missing_kf=False)
    elif mode == "master_1080p":
        master_1min(use_1080p=True)
    elif mode == "master_h3":
        master_1min(use_1080p=False)
    else:
        raise SystemExit(f"Unknown mode: {mode}")


if __name__ == "__main__":
    main()
