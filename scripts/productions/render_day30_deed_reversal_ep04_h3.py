#!/usr/bin/env python3
"""《离婚冷静期最后一天，他带新欢来收房，我亮出了真正房本》第 4 集《离婚三小时后，他偷盖废章索赔两千万，我一元收走他全公司》(day30_deed_reversal_ep04) —— 由 FilmKit 多智能体编剧室自动导出。

终审评分：95/100 | 核心冲突：领完离婚证三小时后，陆景川携林薇薇闯入陆家嘴签约厅，拿偷盖旧公章的专利协议勒索两千万；沈知意先设套引两人亲口认下盖章与八十万对公刷卡，再连亮废章诈骗、赃物追缴与一元收购全公司债权三张王牌，令林薇薇当场甩包背刺逃离。
黄金 3 秒：陆景川携林薇薇闯入阳光签约厅，将盖着红印的专利归属书狠狠拍在沈知意面前勒索两千万！
结尾悬念：林薇薇甩包弃船逃离，陆景川瘫坐崩溃求饶，沈知意携暗红离婚证与收购核准函迈入金色阳光江景天际线。
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import cinematography as cine
from filmkit.production import initial_anchor_ok

PROJECT_SLUG = 'day30_deed_reversal'
PROJECT_NAME = '离婚冷静期最后一天，他带新欢来收房，我亮出了真正房本'
EPISODE_SLUG = 'ep04'
EPISODE_NUM = 4
ASPECT = 'vertical'
FILM_SLUG = 'day30_deed_reversal_ep04'
FILM_TITLE = '离婚三小时后，他偷盖废章索赔两千万，我一元收走他全公司'
FILM_DIR = ROOT / "films" / FILM_SLUG
ASSETS_DIR = FILM_DIR / "assets"
RAW_DIR = FILM_DIR / "clips_raw"
CAND_DIR = FILM_DIR / "_candidates"
ANCHOR_DIR = FILM_DIR / "voice_anchors"
WORK_DIR = FILM_DIR / "_work_768p_24fps"
STAGE_DIR = FILM_DIR / "_upload_stage"
SESSION_FILE = Path("/tmp/colab_g4_live_session.json")
ARTIFACT_DIR = Path('/Users/haixingdong/.gemini/antigravity/brain/a4a7f9c5-6ebe-4320-b86a-e92697a15efa')
ENDING_STYLE = "gentle_fade"

STRICT_CINEMATOGRAPHY = False
AUTO_FIRST_FRAME = False
CHAIN_SCENE_KEYFRAMES = True
FILM_FINISH = 'natural_2383'
PORTRAIT_LOOK = 'natural_balanced'
OUTPUT_FPS = 24
TRIM_DEAD_AIR = True
MULTI_ANGLE_REFS = False

CAST_NAMES = {
    "shen": "沈知意",
    "lu": "陆景川",
    "lin": "林薇薇",
    "zhou": "周衡"
}
CAST_DESC = {
    "shen": "31-year-old radiant high-status contemporary Chinese female executive Shen Zhiyi, fair clear translucent porcelain skin with natural luminous glow, glossy dark-brown softly waved shoulder-length hair tucked neatly behind her left ear revealing a delicate pearl stud earring, wearing an immaculate tailored ivory-cream silk blazer over a champagne silk camisole, serene poised gaze",
    "lu": "34-year-old refined contemporary Chinese urban businessman Lu Jingchuan, clean natural East Asian skin, neat side-parted short black hair, wearing a tailored dark navy-blue suit jacket over a crisp white open-collar dress shirt and silver steel wristwatch",
    "lin": "27-year-old glamorous contemporary Chinese young woman Lin Weiwei, fair luminous skin, glossy chestnut long wavy hair, wearing a blush-pink Chanel-style tweed cropped jacket over a crisp white pleated mini skirt with a beige quilted chain shoulder bag",
    "zhou": "39-year-old composed elite contemporary Chinese senior corporate lawyer Zhou Heng, neat short black hair with slender gold-rimmed eyeglasses, wearing a charcoal-grey three-piece suit over a pale blue shirt and deep navy silk tie, carrying a dark brown leather briefcase"
}
VOICE_SPECS = {
    "shen": "natural realistic poised 31-year-old mainland Chinese female executive voice speaking standard Mainland Mandarin with effortless cool grace, subtle sharp amusement and quiet lethal authority, zero regional accent",
    "lu": "natural realistic 34-year-old mainland Chinese urban businessman voice speaking standard Mainland Mandarin, arrogant boastful swagger early on cracking into hoarse trembling panic later, zero regional accent",
    "lin": "natural realistic 27-year-old mainland Chinese young woman voice speaking standard Mainland Mandarin, bright sugary-sarcastic flaunting early on snapping into shrill panicked self-preservation later, zero regional accent",
    "zhou": "natural realistic composed 39-year-old mainland Chinese senior corporate lawyer male voice speaking standard Mainland Mandarin with steady resonant legal precision and unhurried authority, zero regional accent"
}
CHARACTERS_META = [
    {
        "name": "沈知意",
        "look": "31-year-old radiant high-status contemporary Chinese female executive Shen Zhiyi, fair clear translucent porcelain skin with natural luminous glow, glossy dark-brown softly waved shoulder-length hair tucked neatly behind her left ear revealing a delicate pearl stud earring, wearing an immaculate tailored ivory-cream silk blazer over a champagne silk camisole, serene poised gaze",
        "voice": "zh-CN-XiaoxiaoNeural"
    },
    {
        "name": "陆景川",
        "look": "34-year-old refined contemporary Chinese urban businessman Lu Jingchuan, clean natural East Asian skin, neat side-parted short black hair, wearing a tailored dark navy-blue suit jacket over a crisp white open-collar dress shirt and silver steel wristwatch",
        "voice": "zh-CN-YunxiNeural"
    },
    {
        "name": "林薇薇",
        "look": "27-year-old glamorous contemporary Chinese young woman Lin Weiwei, fair luminous skin, glossy chestnut long wavy hair, wearing a blush-pink Chanel-style tweed cropped jacket over a crisp white pleated mini skirt with a beige quilted chain shoulder bag",
        "voice": "zh-CN-XiaoyiNeural"
    },
    {
        "name": "周衡",
        "look": "39-year-old composed elite contemporary Chinese senior corporate lawyer Zhou Heng, neat short black hair with slender gold-rimmed eyeglasses, wearing a charcoal-grey three-piece suit over a pale blue shirt and deep navy silk tie, carrying a dark brown leather briefcase",
        "voice": "zh-CN-YunjianNeural"
    }
]
STYLE_BASE = (
    "Contemporary Shanghai drama, sunlit Lujiazui signing lounge at 3 PM, river skyline visible through glass, "
    "beige marble table, ivory chairs and white orchids. Keep natural skin texture and the same window reflections. "
    "Actors answer each other's gestures, allowing small changes of expression between lines."
)
PREV_FILM_DIR = ROOT / "films" / f"{PROJECT_SLUG}_ep03"

_REF_KEYS = ['lin', 'lu', 'shen', 'zhou']
REF_FILES: dict[str, Path] = {}
for _rk in _REF_KEYS:
    _local = ASSETS_DIR / f"char_{_rk}.jpg"
    _prev = (PREV_FILM_DIR / "assets" / f"char_{_rk}.jpg") if str(PREV_FILM_DIR) else _local
    REF_FILES[_rk] = _local if _local.exists() else (_prev if _prev.exists() else _local)

INITIAL_ANCHORS: dict[str, Path] = {}
for _rk in CAST_NAMES:
    for _cand_dir in (PREV_FILM_DIR / "voice_anchors", ROOT / "films" / f"{PROJECT_SLUG}_ep01" / "voice_anchors"):
        _ap = _cand_dir / f"{_rk}_voice_anchor.wav"
        if _ap.is_file() and initial_anchor_ok(ANCHOR_DIR, _rk, _ap):
            INITIAL_ANCHORS[_rk] = _ap
            break

_LORA_MAP = {}


def _scene(raw: dict[str, Any]) -> dict[str, Any]:
    refs = list(raw.get("refs") or [])
    out = {
        **raw,
        "cast_names": CAST_NAMES,
        "cast_desc": {k: CAST_DESC[k] for k in refs if k in CAST_DESC},
        "voices": {k: VOICE_SPECS[k] for k in refs if k in VOICE_SPECS},
        "min_id": 0.65,
    }
    if raw["idx"] == 16:
        # 已交给陆景川的包不能再通过角色服装描述带回林薇薇身上。
        out["cast_desc"]["lin"] = CAST_DESC["lin"].removesuffix(" with a beige quilted chain shoulder bag")
    loras = [_LORA_MAP[k] for k in refs if k in _LORA_MAP]
    if loras:
        out["loras"] = loras
    return out


_RAW_SHOTS: list[dict[str, Any]] = [{'idx': 1, 'seed': 80401, 'length': 158, 'refs': ['lu', 'lin'], 'scene_id': 'day30_deed_reversal_ep04_s01_b01', 'color_group': 'day30_deed_reversal_ep04_signing_hall', 'location': 'Sunlit high-floor Lujiazui glass-walled executive signing hall overlooking the bright Shanghai river skyline at 3:00 PM golden daylight, warm beige travertine marble table and fresh white orchids', 'lighting': 'radiant bright high-key afternoon sunlight with soft flattering beauty fill', 'emotion': 'confrontation', 'sound': 'Crisp sunlit glass boardroom acoustics, sharp slap of paper contract hitting marble tabletop.', 'beats': [{'at': 0.0, 'scale': 'two_shot', 'eyeline': 'to_camera', 'camera': '35mm cinema prime lens, the camera trucks smoothly right with small amplitude at steady speed with zero forward push-in, framing a bright vertical two-shot across the beige marble table', 'action': '{lu} leans forward arrogantly in his navy suit and slaps a red-stamped patent document flat onto the marble tabletop while {lin} stands smugly beside his shoulder', 'micro_acting': 'arrogant raised chin, sharp condescending sneer and confident blinking', 'speaker': 'lu', 'focus': 'lu', 'line': '刚领完离婚证就想独吞专利？签了它，否则赔我两千万！', 'tone': 'arrogant, clipped, loud boastful intimidation'}], 'light_geography': 'Consistent 3D daylight geography: abundant warm 5400K afternoon sunlight streaming from panoramic windows on camera-left 3/4 with clean soft high-key bounce fill on camera-right, keeping faces bright, fair, and dimensional across all cuts'}, {'idx': 2, 'seed': 80402, 'length': 175, 'refs': ['lin', 'lu'], 'scene_id': 'day30_deed_reversal_ep04_s01_b02', 'color_group': 'day30_deed_reversal_ep04_signing_hall', 'location': 'Sunlit high-floor Lujiazui glass-walled executive signing hall overlooking the bright Shanghai river skyline at 3:00 PM golden daylight, warm beige travertine marble table and fresh white orchids', 'lighting': 'radiant bright high-key afternoon sunlight with soft flattering beauty fill', 'emotion': 'confrontation', 'sound': 'Crisp sunlit glass boardroom acoustics, sharp slap of paper contract hitting marble tabletop.', 'beats': [{'at': 0.0, 'scale': 'two_shot', 'eyeline': 'to_camera', 'camera': '35mm cinema prime lens, locked-off tripod vertical two-shot holding stationary camera distance with zero forward push-in or zoom', 'action': "{lin} links her arm possessively through {lu}'s navy sleeve and pats the beige quilted chain shoulder bag at her hip with a gloating smile", 'micro_acting': 'playful arched eyebrows, smug mocking grin and bright eye catchlights', 'speaker': 'lin', 'focus': 'lin', 'line': '宏泰马上两千万买断景川专利，我这新包刚刷了八十万呢！', 'tone': 'smug, sugary-sarcastic, flaunting and gloating'}], 'light_geography': 'Consistent 3D daylight geography: abundant warm 5400K afternoon sunlight streaming from panoramic windows on camera-left 3/4 with clean soft high-key bounce fill on camera-right, keeping faces bright, fair, and dimensional across all cuts'}, {'idx': 3, 'seed': 80403, 'length': 158, 'refs': ['shen'], 'scene_id': 'day30_deed_reversal_ep04_s01_b03', 'color_group': 'day30_deed_reversal_ep04_signing_hall', 'location': 'Sunlit high-floor Lujiazui glass-walled executive signing hall overlooking the bright Shanghai river skyline at 3:00 PM golden daylight, warm beige travertine marble table and fresh white orchids', 'lighting': 'radiant bright high-key afternoon sunlight with soft flattering beauty fill', 'emotion': 'confrontation', 'sound': 'Crisp sunlit glass boardroom acoustics, sharp slap of paper contract hitting marble tabletop.', 'beats': [{'at': 0.0, 'scale': 'closeup', 'eyeline': 'to_camera', 'camera': '85mm portrait cinema prime lens, locked-off tripod medium close-up holding stationary camera distance with zero forward push-in', 'action': 'Seated poised in sunlit ivory silk blazer, {shen} sets a white porcelain teacup gently onto its saucer and looks squarely into the lens with cool calm amusement', 'micro_acting': 'serene unhurried blink, faint composed smile at the corner of her lips', 'speaker': 'shen', 'focus': 'shen', 'line': '协议上这枚红印公章，是你陆景川今天亲手盖上去的？', 'tone': 'cool, unhurried, lightly amused with quiet poise'}], 'light_geography': 'Consistent 3D daylight geography: abundant warm 5400K afternoon sunlight streaming from panoramic windows on camera-left 3/4 with clean soft high-key bounce fill on camera-right, keeping faces bright, fair, and dimensional across all cuts'}, {'idx': 4, 'seed': 80404, 'length': 175, 'refs': ['lu'], 'scene_id': 'day30_deed_reversal_ep04_s01_b04', 'color_group': 'day30_deed_reversal_ep04_signing_hall', 'location': 'Sunlit high-floor Lujiazui glass-walled executive signing hall overlooking the bright Shanghai river skyline at 3:00 PM golden daylight, warm beige travertine marble table and fresh white orchids', 'lighting': 'radiant bright high-key afternoon sunlight with soft flattering beauty fill', 'emotion': 'confrontation', 'sound': 'Crisp sunlit glass boardroom acoustics, sharp slap of paper contract hitting marble tabletop.', 'beats': [{'at': 0.0, 'scale': 'medium', 'eyeline': 'to_camera', 'camera': '50mm cinema prime lens, the camera pulls steadily backward with small amplitude at measured speed revealing sunlit skyline windows behind him', 'action': 'Hands tucked arrogantly in his navy trouser pockets, {lu} scoffs aloud and lifts his chin in supreme overconfidence', 'micro_acting': 'boastful smirk, proud head nod and dismissive exhale', 'speaker': 'lu', 'focus': 'lu', 'line': '当然是我亲手盖的公章！核心算法本来就是我公司立的项！', 'tone': 'scoffing, loud, boastful and self-righteous'}], 'light_geography': 'Consistent 3D daylight geography: abundant warm 5400K afternoon sunlight streaming from panoramic windows on camera-left 3/4 with clean soft high-key bounce fill on camera-right, keeping faces bright, fair, and dimensional across all cuts'}, {'idx': 5, 'seed': 80405, 'length': 158, 'refs': ['shen'], 'scene_id': 'day30_deed_reversal_ep04_s02_b01', 'color_group': 'day30_deed_reversal_ep04_signing_hall', 'location': 'Sunlit high-floor Lujiazui glass-walled executive signing hall overlooking the bright Shanghai river skyline at 3:00 PM golden daylight, warm beige travertine marble table and fresh white orchids', 'lighting': 'radiant bright high-key afternoon sunlight with soft flattering beauty fill', 'emotion': 'tension', 'sound': 'Quiet sunlit luxury signing lounge room tone, soft crisp closure of leather folder.', 'beats': [{'at': 0.0, 'scale': 'closeup', 'eyeline': 'to_camera', 'camera': "85mm portrait cinema prime lens, stationary camera executing a crisp shallow-depth rack focus from the foreground porcelain teacup onto {shen}'s bright eyes with zero push-in", 'action': '{shen} rests her slender fingers lightly on the marble table in warm window light, asking her second trap question with effortless grace', 'micro_acting': 'crystal-clear steady gaze, subtle knowing eyebrow lift and natural blink', 'speaker': 'shen', 'focus': 'shen', 'line': '那林小姐这只八十万的新包，刷的也是你公司对公账户？', 'tone': 'calm, articulate, softly probing trap question'}], 'light_geography': 'Consistent 3D daylight geography: abundant warm 5400K afternoon sunlight streaming from panoramic windows on camera-left 3/4 with clean soft high-key bounce fill on camera-right, keeping faces bright, fair, and dimensional across all cuts'}, {'idx': 6, 'seed': 80406, 'length': 158, 'refs': ['shen'], 'scene_id': 'day30_deed_reversal_ep04_s02_b02', 'color_group': 'day30_deed_reversal_ep04_signing_hall', 'location': 'Sunlit high-floor Lujiazui glass-walled executive signing hall overlooking the bright Shanghai river skyline at 3:00 PM golden daylight, warm beige travertine marble table and fresh white orchids', 'lighting': 'radiant bright high-key afternoon sunlight with soft flattering beauty fill', 'emotion': 'tension', 'sound': 'Quiet sunlit luxury signing lounge room tone, soft crisp closure of leather folder.', 'beats': [{'at': 0.0, 'scale': 'medium', 'eyeline': 'to_camera', 'camera': '50mm cinema prime lens, subtle heroic low-angle locked-off tripod shot holding stationary distance with zero forward push-in', 'action': '{shen} smoothly closes the cream leather portfolio on the table with one poised hand, locking her cool luminous gaze straight ahead', 'micro_acting': 'deliberate half-beat pause, composed decisive nod', 'speaker': 'shen', 'focus': 'shen', 'line': '当着全签约厅的面说清楚，待会儿可别改口。', 'tone': 'cool, crisp, quietly commanding warning'}], 'light_geography': 'Consistent 3D daylight geography: abundant warm 5400K afternoon sunlight streaming from panoramic windows on camera-left 3/4 with clean soft high-key bounce fill on camera-right, keeping faces bright, fair, and dimensional across all cuts'}, {'idx': 7, 'seed': 80407, 'length': 158, 'refs': ['lin'], 'scene_id': 'day30_deed_reversal_ep04_s02_b03', 'color_group': 'day30_deed_reversal_ep04_signing_hall', 'location': 'Sunlit high-floor Lujiazui glass-walled executive signing hall overlooking the bright Shanghai river skyline at 3:00 PM golden daylight, warm beige travertine marble table and fresh white orchids', 'lighting': 'radiant bright high-key afternoon sunlight with soft flattering beauty fill', 'emotion': 'tension', 'sound': 'Quiet sunlit luxury signing lounge room tone, soft crisp closure of leather folder.', 'beats': [{'at': 0.0, 'scale': 'medium', 'eyeline': 'to_camera', 'camera': '50mm cinema prime lens, locked-off tripod medium close-up holding stationary distance with zero forward push-in', 'action': '{lin} flips her glossy chestnut waves over her blush-pink tweed shoulder and lifts her chin haughtily', 'micro_acting': 'condescending eye roll, smug entitled smile', 'speaker': 'lin', 'focus': 'lin', 'line': '景川刷自家公司卡给我买包怎么了？轮得到你个前妻管？', 'tone': 'haughty, shrill, entitled and dismissive'}], 'light_geography': 'Consistent 3D daylight geography: abundant warm 5400K afternoon sunlight streaming from panoramic windows on camera-left 3/4 with clean soft high-key bounce fill on camera-right, keeping faces bright, fair, and dimensional across all cuts'}, {'idx': 8, 'seed': 80408, 'length': 158, 'refs': ['zhou'], 'scene_id': 'day30_deed_reversal_ep04_s03_b01', 'color_group': 'day30_deed_reversal_ep04_signing_hall', 'location': 'Sunlit high-floor Lujiazui glass-walled executive signing hall overlooking the bright Shanghai river skyline at 3:00 PM golden daylight, warm beige travertine marble table and fresh white orchids', 'lighting': 'radiant bright high-key afternoon sunlight with soft flattering beauty fill', 'emotion': 'reveal', 'sound': 'Crisp dress shoes stepping onto polished marble, authoritative rustle of stamped legal dossier.', 'beats': [{'at': 0.0, 'scale': 'medium_wide', 'eyeline': 'to_camera', 'camera': '35mm cinema prime lens, the camera pans smoothly right with small amplitude at steady speed with zero forward zoom as he enters the sunlit glass doorway', 'action': 'Carrying his dark brown leather briefcase in a charcoal three-piece suit, {zhou} steps calmly into the signing hall and adjusts his gold-rimmed glasses', 'micro_acting': 'composed authoritative posture, steady legal gaze straight into the lens', 'speaker': 'zhou', 'focus': 'zhou', 'line': '前妻确实不管，但公司最大债权人和经侦部门，管得着。', 'tone': 'resonant, measured, calm authoritative entrance'}], 'light_geography': 'Consistent 3D daylight geography: abundant warm 5400K afternoon sunlight streaming from panoramic windows on camera-left 3/4 with clean soft high-key bounce fill on camera-right, keeping faces bright, fair, and dimensional across all cuts'}, {'idx': 9, 'seed': 80409, 'length': 175, 'refs': ['zhou', 'lu'], 'scene_id': 'day30_deed_reversal_ep04_s03_b02', 'color_group': 'day30_deed_reversal_ep04_signing_hall', 'location': 'Sunlit high-floor Lujiazui glass-walled executive signing hall overlooking the bright Shanghai river skyline at 3:00 PM golden daylight, warm beige travertine marble table and fresh white orchids', 'lighting': 'radiant bright high-key afternoon sunlight with soft flattering beauty fill', 'emotion': 'reveal', 'sound': 'Crisp dress shoes stepping onto polished marble, authoritative rustle of stamped legal dossier.', 'beats': [{'at': 0.0, 'scale': 'two_shot', 'eyeline': 'to_camera', 'camera': '35mm cinema prime lens, locked-off tripod vertical two-shot holding stationary camera distance with zero forward push-in', 'action': 'Standing beside frozen {lu}, {zhou} opens a navy legal folder and holds an official embossed notary certificate steady before {lu} while facing clearly toward the camera', 'micro_acting': "crisp courtroom composure while {lu}'s smile stiffens beside him", 'speaker': 'zhou', 'focus': 'zhou', 'line': '陆先生，那枚旧公章去年就登报作废并在司法中心备案了。', 'tone': 'crisp, courteous, legally ironclad delivery'}], 'light_geography': 'Consistent 3D daylight geography: abundant warm 5400K afternoon sunlight streaming from panoramic windows on camera-left 3/4 with clean soft high-key bounce fill on camera-right, keeping faces bright, fair, and dimensional across all cuts'}, {'idx': 10, 'seed': 80410, 'length': 158, 'refs': ['lu'], 'scene_id': 'day30_deed_reversal_ep04_s03_b03', 'color_group': 'day30_deed_reversal_ep04_signing_hall', 'location': 'Sunlit high-floor Lujiazui glass-walled executive signing hall overlooking the bright Shanghai river skyline at 3:00 PM golden daylight, warm beige travertine marble table and fresh white orchids', 'lighting': 'radiant bright high-key afternoon sunlight with soft flattering beauty fill', 'emotion': 'reveal', 'sound': 'Crisp dress shoes stepping onto polished marble, authoritative rustle of stamped legal dossier.', 'beats': [{'at': 0.0, 'scale': 'closeup', 'eyeline': 'to_camera', 'camera': '85mm cinema prime lens, locked-off tripod dramatic close-up holding stationary distance with zero forward push-in', 'action': "{lu}'s eyes widen in shock as he grips the edge of the paper contract with stiffening fingers, struggling to keep his voice steady", 'micro_acting': 'sharp involuntary breath intake, throat swallow and flickering panic in eyes', 'speaker': 'lu', 'focus': 'lu', 'line': '不可能！旧章怎么会作废？宏泰资本的人马上就来签约了！', 'tone': 'rattled, stammering, desperately clinging to hope'}], 'light_geography': 'Consistent 3D daylight geography: abundant warm 5400K afternoon sunlight streaming from panoramic windows on camera-left 3/4 with clean soft high-key bounce fill on camera-right, keeping faces bright, fair, and dimensional across all cuts'}, {'idx': 11, 'seed': 80411, 'length': 175, 'refs': ['shen'], 'scene_id': 'day30_deed_reversal_ep04_s04_b01', 'color_group': 'day30_deed_reversal_ep04_signing_hall', 'location': 'Sunlit high-floor Lujiazui glass-walled executive signing hall overlooking the bright Shanghai river skyline at 3:00 PM golden daylight, warm beige travertine marble table and fresh white orchids', 'lighting': 'radiant bright high-key afternoon sunlight with soft flattering beauty fill', 'emotion': 'climax', 'sound': 'Clean crisp slide of bank statement across marble table, sudden tense room silence.', 'beats': [{'at': 0.0, 'scale': 'closeup', 'eyeline': 'to_camera', 'camera': '85mm portrait cinema prime lens, locked-off tripod close-up in radiant window light holding stationary camera distance with zero forward push-in', 'action': '{shen} rises gracefully in her glowing ivory silk blazer, looking squarely straight into the lens with razor-sharp poise', 'micro_acting': 'unwavering luminous eye contact, calm steady breath before decisive words', 'speaker': 'shen', 'focus': 'shen', 'line': '拿早已备案作废的旧公章骗签两千万，这叫刑事合同诈骗。', 'tone': 'cool, crystal-clear, devastatingly calm authority'}], 'light_geography': 'Consistent 3D daylight geography: abundant warm 5400K afternoon sunlight streaming from panoramic windows on camera-left 3/4 with clean soft high-key bounce fill on camera-right, keeping faces bright, fair, and dimensional across all cuts'}, {'idx': 12, 'seed': 80412, 'length': 175, 'refs': ['shen'], 'scene_id': 'day30_deed_reversal_ep04_s04_b02', 'color_group': 'day30_deed_reversal_ep04_signing_hall', 'location': 'Sunlit high-floor Lujiazui glass-walled executive signing hall overlooking the bright Shanghai river skyline at 3:00 PM golden daylight, warm beige travertine marble table and fresh white orchids', 'lighting': 'radiant bright high-key afternoon sunlight with soft flattering beauty fill', 'emotion': 'climax', 'sound': 'Clean crisp slide of bank statement across marble table, sudden tense room silence.', 'beats': [{'at': 0.0, 'scale': 'medium', 'eyeline': 'to_camera', 'camera': '50mm cinema prime lens, the camera trucks smoothly left with small amplitude at steady speed maintaining constant distance with zero push-in', 'action': '{shen} slides a crisp stamped bank transaction slip cleanly across the beige marble tabletop toward the opposite side', 'micro_acting': 'effortless wrist precision, cool composed blink', 'speaker': 'shen', 'focus': 'shen', 'line': '至于那八十万对公刷卡属职务侵占，这只包按律全额追缴。', 'tone': 'measured, surgical, unhurried legal precision'}], 'light_geography': 'Consistent 3D daylight geography: abundant warm 5400K afternoon sunlight streaming from panoramic windows on camera-left 3/4 with clean soft high-key bounce fill on camera-right, keeping faces bright, fair, and dimensional across all cuts'}, {'idx': 13, 'seed': 80413, 'length': 175, 'refs': ['shen'], 'scene_id': 'day30_deed_reversal_ep04_s04_b03', 'color_group': 'day30_deed_reversal_ep04_signing_hall', 'location': 'Sunlit high-floor Lujiazui glass-walled executive signing hall overlooking the bright Shanghai river skyline at 3:00 PM golden daylight, warm beige travertine marble table and fresh white orchids', 'lighting': 'radiant bright high-key afternoon sunlight with soft flattering beauty fill', 'emotion': 'climax', 'sound': 'Clean crisp slide of bank statement across marble table, sudden tense room silence.', 'beats': [{'at': 0.0, 'scale': 'closeup', 'eyeline': 'to_camera', 'camera': '85mm portrait cinema prime lens, the camera pushes in deliberately with small amplitude at slow speed toward her luminous eyes for the ultimate reveal', 'action': '{shen} holds open a gold-embossed burgundy acquisition portfolio steady near her chest (strictly zero legible small text) as golden sunlight catches her pearl earrings', 'micro_acting': 'radiant commanding composure, subtle victorious lift of her chin', 'speaker': 'shen', 'focus': 'shen', 'line': '你苦等的宏泰买方就是我，你公司的银行债权，我一块钱收了。', 'tone': 'calm half-beat pause, resonant unstoppable finality'}], 'light_geography': 'Consistent 3D daylight geography: abundant warm 5400K afternoon sunlight streaming from panoramic windows on camera-left 3/4 with clean soft high-key bounce fill on camera-right, keeping faces bright, fair, and dimensional across all cuts'}, {'idx': 14, 'seed': 80414, 'length': 124, 'refs': ['lu'], 'scene_id': 'day30_deed_reversal_ep04_s04_b04', 'color_group': 'day30_deed_reversal_ep04_signing_hall', 'location': 'Sunlit high-floor Lujiazui glass-walled executive signing hall overlooking the bright Shanghai river skyline at 3:00 PM golden daylight, warm beige travertine marble table and fresh white orchids', 'lighting': 'radiant bright high-key afternoon sunlight with soft flattering beauty fill', 'emotion': 'climax', 'sound': 'Clean crisp slide of bank statement across marble table, sudden tense room silence.', 'beats': [{'at': 0.0, 'scale': 'closeup', 'eyeline': 'near_axis', 'camera': '85mm cinema prime lens, locked-off tripod close-up holding completely stationary distance with zero forward push-in', 'action': '{lu} stands frozen in silence as all color drains from his face, his trembling fingers releasing the voided paper contract onto the table without uttering a single sound', 'micro_acting': 'parted trembling lips, hollowed stunned eyes, silent heavy swallow', 'focus': 'lu'}], 'light_geography': 'Consistent 3D daylight geography: abundant warm 5400K afternoon sunlight streaming from panoramic windows on camera-left 3/4 with clean soft high-key bounce fill on camera-right, keeping faces bright, fair, and dimensional across all cuts'}, {'idx': 15, 'seed': 80415, 'length': 158, 'refs': ['lin', 'lu'], 'scene_id': 'day30_deed_reversal_ep04_s05_b01', 'color_group': 'day30_deed_reversal_ep04_signing_hall', 'location': 'Sunlit high-floor Lujiazui glass-walled executive signing hall overlooking the bright Shanghai river skyline at 3:00 PM golden daylight, warm beige travertine marble table and fresh white orchids', 'lighting': 'radiant bright golden afternoon sunlight streaming across glass skyline', 'emotion': 'twist', 'sound': 'Sharp thud of leather handbag shoved against suit chest, hurried heels fleeing on marble, uplifting airy skyline ambience.', 'beats': [{'at': 0.0, 'scale': 'two_shot', 'eyeline': 'to_camera', 'camera': '35mm cinema prime lens, locked-off tripod vertical two-shot holding stationary camera distance with zero forward push-in', 'action': "Pale with panic, {lin} yanks her arm out of {lu}'s sleeve and shoves the beige quilted chain handbag firmly back into {lu}'s chest, stepping back in alarm", 'micro_acting': 'wide panicked eyes, sharp recoiling shoulder turn', 'speaker': 'lin', 'focus': 'lin', 'line': '假公章是你自己盖的，这破包我还给你，别拖我下水坐牢！', 'tone': 'shrill, panicked, cold instant betrayal'}], 'light_geography': 'Consistent 3D daylight geography: abundant warm 5400K afternoon sunlight streaming from panoramic windows on camera-left 3/4 with clean soft high-key bounce fill on camera-right, keeping faces bright, fair, and dimensional across all cuts'}, {'idx': 16, 'seed': 80416, 'length': 158, 'refs': ['lin'], 'scene_id': 'day30_deed_reversal_ep04_s05_b02', 'color_group': 'day30_deed_reversal_ep04_signing_hall', 'location': 'Sunlit high-floor Lujiazui glass-walled executive signing hall overlooking the bright Shanghai river skyline at 3:00 PM golden daylight, warm beige travertine marble table and fresh white orchids', 'lighting': 'radiant bright golden afternoon sunlight streaming across glass skyline', 'emotion': 'twist', 'sound': 'Sharp thud of leather handbag shoved against suit chest, hurried heels fleeing on marble, uplifting airy skyline ambience.', 'beats': [{'at': 0.0, 'scale': 'medium_wide', 'eyeline': 'to_camera', 'camera': '35mm cinema prime lens, the camera pans smoothly left with medium amplitude at steady speed with zero forward zoom toward the sunlit glass exit', 'action': '{lin} clutches her pink tweed collar and hurries toward the glass doors, glancing back toward the camera one last time to cut all ties', 'micro_acting': 'flustered rapid blink, frantic self-preserving frown', 'speaker': 'lin', 'focus': 'lin', 'line': '我们早就没关系了，警察找也找你自己！', 'tone': 'sharp, flustered, rushing to distance herself'}], 'light_geography': 'Consistent 3D daylight geography: abundant warm 5400K afternoon sunlight streaming from panoramic windows on camera-left 3/4 with clean soft high-key bounce fill on camera-right, keeping faces bright, fair, and dimensional across all cuts'}, {'idx': 17, 'seed': 80417, 'length': 158, 'refs': ['lu'], 'scene_id': 'day30_deed_reversal_ep04_s05_b03', 'color_group': 'day30_deed_reversal_ep04_signing_hall', 'location': 'Sunlit high-floor Lujiazui glass-walled executive signing hall overlooking the bright Shanghai river skyline at 3:00 PM golden daylight, warm beige travertine marble table and fresh white orchids', 'lighting': 'radiant bright golden afternoon sunlight streaming across glass skyline', 'emotion': 'twist', 'sound': 'Sharp thud of leather handbag shoved against suit chest, hurried heels fleeing on marble, uplifting airy skyline ambience.', 'beats': [{'at': 0.0, 'scale': 'medium', 'eyeline': 'to_camera', 'camera': '50mm cinema prime lens, slight high-angle locked-off tripod medium shot holding stationary distance with zero forward push-in', 'action': 'Slumping helplessly back into the executive chair clutching the returned handbag against his rumpled navy suit, {lu} looks up with reddened desperate eyes', 'micro_acting': 'trembling jaw, broken hoarse exhale of regret', 'speaker': 'lu', 'focus': 'lu', 'line': '知意，是我鬼迷心窍，看在三年夫妻份上放我一马行不行……', 'tone': 'hoarse, broken, trembling quiet desperation'}], 'light_geography': 'Consistent 3D daylight geography: abundant warm 5400K afternoon sunlight streaming from panoramic windows on camera-left 3/4 with clean soft high-key bounce fill on camera-right, keeping faces bright, fair, and dimensional across all cuts'}, {'idx': 18, 'seed': 80418, 'length': 175, 'refs': ['zhou'], 'scene_id': 'day30_deed_reversal_ep04_s05_b04', 'color_group': 'day30_deed_reversal_ep04_signing_hall', 'location': 'Sunlit high-floor Lujiazui glass-walled executive signing hall overlooking the bright Shanghai river skyline at 3:00 PM golden daylight, warm beige travertine marble table and fresh white orchids', 'lighting': 'radiant bright golden afternoon sunlight streaming across glass skyline', 'emotion': 'twist', 'sound': 'Sharp thud of leather handbag shoved against suit chest, hurried heels fleeing on marble, uplifting airy skyline ambience.', 'beats': [{'at': 0.0, 'scale': 'medium', 'eyeline': 'to_camera', 'camera': '50mm cinema prime lens, locked-off tripod medium close-up holding stationary distance with zero forward push-in', 'action': '{zhou} snaps the brass latch of his dark-brown leather briefcase shut with crisp finality and looks squarely straight into the lens', 'micro_acting': 'unmoved professional composure, firm slight nod', 'speaker': 'zhou', 'focus': 'zhou', 'line': '陆先生，清算组已进驻接管，留着话去跟调查组慢慢解释吧。', 'tone': 'calm, firm, dignified final notice'}], 'light_geography': 'Consistent 3D daylight geography: abundant warm 5400K afternoon sunlight streaming from panoramic windows on camera-left 3/4 with clean soft high-key bounce fill on camera-right, keeping faces bright, fair, and dimensional across all cuts'}, {'idx': 19, 'seed': 80419, 'length': 158, 'refs': ['shen'], 'scene_id': 'day30_deed_reversal_ep04_s05_b05', 'color_group': 'day30_deed_reversal_ep04_signing_hall', 'location': 'Sunlit high-floor Lujiazui glass-walled executive signing hall overlooking the bright Shanghai river skyline at 3:00 PM golden daylight, warm beige travertine marble table and fresh white orchids', 'lighting': 'radiant bright golden afternoon sunlight streaming across glass skyline', 'emotion': 'twist', 'sound': 'Sharp thud of leather handbag shoved against suit chest, hurried heels fleeing on marble, uplifting airy skyline ambience.', 'beats': [{'at': 0.0, 'scale': 'closeup', 'eyeline': 'to_camera', 'camera': '85mm portrait cinema prime lens, locked-off tripod luminous close-up holding stationary distance with zero forward push-in', 'action': 'Bathed in warm golden window light, {shen} looks squarely into the camera with serene liberated clarity and effortless poise', 'micro_acting': 'soft radiant smile, bright clear eyes and relaxed breath', 'speaker': 'shen', 'focus': 'shen', 'line': '中午十二点情分就清零了，现在的我，只按商业规矩办事。', 'tone': 'serene, clear, liberated and warmly decisive'}], 'light_geography': 'Consistent 3D daylight geography: abundant warm 5400K afternoon sunlight streaming from panoramic windows on camera-left 3/4 with clean soft high-key bounce fill on camera-right, keeping faces bright, fair, and dimensional across all cuts'}, {'idx': 20, 'seed': 80420, 'length': 158, 'refs': ['shen'], 'scene_id': 'day30_deed_reversal_ep04_s05_b06', 'color_group': 'day30_deed_reversal_ep04_signing_hall', 'location': 'Sunlit high-floor Lujiazui glass-walled executive signing hall overlooking the bright Shanghai river skyline at 3:00 PM golden daylight, warm beige travertine marble table and fresh white orchids', 'lighting': 'radiant bright golden afternoon sunlight streaming across glass skyline', 'emotion': 'twist', 'sound': 'Sharp thud of leather handbag shoved against suit chest, hurried heels fleeing on marble, uplifting airy skyline ambience.', 'beats': [{'at': 0.0, 'scale': 'medium', 'eyeline': 'to_camera', 'camera': '50mm cinema prime lens, the camera pulls steadily backward with medium amplitude at measured speed revealing dazzling sunlit Lujiazui blue-sky skyline behind her', 'action': 'Wearing her glowing ivory silk blazer and pearl studs, {shen} holds her neat dark-crimson certificate booklet and burgundy folder gracefully at her side (zero legible text) and beams straight into the lens', 'micro_acting': 'luminous confident smile, gentle breeze lifting her dark-brown waves', 'speaker': 'shen', 'focus': 'shen', 'line': '偷来的筹码终究要还，自己挣来的江山，谁也抢不走。', 'tone': 'warm, radiant, inspiring and serenely empowered'}], 'light_geography': 'Consistent 3D daylight geography: abundant warm 5400K afternoon sunlight streaming from panoramic windows on camera-left 3/4 with clean soft high-key bounce fill on camera-right, keeping faces bright, fair, and dimensional across all cuts'}]
# 旧导出稿每拍独立，动作和道具连续性需要落实到实际交给 H3 的 beat。
_BAG = "the same small light beige quilted leather handbag with a single gold chain strap"
_BY_INDEX = {shot["idx"]: shot for shot in _RAW_SHOTS}
_BY_INDEX[1]["beats"][0].update(
    action="{lu} leans over the table and slaps the red-stamped patent document flat on the marble. {lin} stands at his shoulder.",
    listener="lin", reaction="At the slap her smile breaks. She steadies the chain and looks back up as he names the price.",
    micro_acting="His sneer tightens and his chin lifts just before the demand.",
    prop_state=f"The woman wears {_BAG} at her right hip",
)
_BY_INDEX[2]["beats"][0].update(
    listener="lu", reaction="His eyes dip at her boast. He checks himself before she can notice.",
    prop_state=f"The woman taps {_BAG} at her right hip",
)
_BY_INDEX[2]["sound"] = "A faint clink of the chain under her voice, quiet room tone."
_BY_INDEX[6]["refs"] = ["shen", "lin"]
_BY_INDEX[6]["beats"][0].update(
    scale="two_shot", camera="Locked-off 35mm two-shot across the corner of the table, both faces and hands readable.",
    listener="lin", reaction="Her thumb stops moving along the chain when the folder snaps shut. She lifts her chin to answer.",
    prop_state=f"The woman in pink still wears {_BAG} at her right hip",
)
_BY_INDEX[7]["beats"][0]["prop_state"] = f"{_BAG} stays at her right hip"
_BY_INDEX[9]["beats"][0].update(
    action="{zhou} opens a navy legal folder and angles the embossed certificate up for {lu} to see.",
    listener="lu", reaction="His smile fades at the date. He looks down at his own contract and reaches for it.",
    micro_acting="The lawyer pauses, giving him time to register the date.",
)
_BY_INDEX[12]["refs"] = ["shen", "lin"]
_BY_INDEX[12]["beats"][0].update(
    scale="two_shot", camera="35mm waist-up two-shot over the table corner. Pan a few degrees with the slip and settle on both women.",
    listener="lin", reaction="She follows the slip with her eyes. At the word for confiscation her hand closes over the chain.",
    prop_state=f"The woman in pink draws {_BAG} tight to her right side",
)
_BY_INDEX[14].update(reaction_cut=True, reaction_duration=2.4, sound="A small paper rustle, then room tone.")
_BY_INDEX[14]["beats"][0].update(
    scale="medium", camera="Locked-off waist-up shot across the table, hands at the lower frame edge, constant distance.",
    action="On hearing the price, {lu} loses his composure. His mouth corners fall, his grip opens and the voided contract slips onto the table within the first two seconds.",
    micro_acting="His jaw slackens in disbelief. He swallows in silence, visibly shaken.",
)
_BY_INDEX[15]["beats"][0].update(
    action="{lin} slips the chain off her shoulder, pushes the bag against {lu}'s chest and pulls her hands away in panic.",
    listener="lu", reaction="His hands come up late to catch the bag against his chest. His shoulders fold in.",
    prop_state=f"The woman releases {_BAG} into the man's hands. Its chain hangs over his wrist",
)
_BY_INDEX[16]["beats"][0]["prop_state"] = "The woman leaves empty-handed, her shoulder and right hip bare of accessories"
_BY_INDEX[16]["sound"] = "Her heels recede across the marble floor."
_BY_INDEX[17]["beats"][0].update(
    action=f"Still clutching {_BAG} to his navy suit, {{lu}} sinks back into the chair and looks up to plead.",
    prop_state=f"He holds {_BAG} against his chest, the chain still draped over his wrist",
)
_BY_INDEX[17]["sound"] = "The chair creaks once as he sinks into it, then his breath catches."
_BY_INDEX[20]["beats"][0].update(
    action="With the crimson booklet and burgundy folder at her side, {shen} finishes her line and takes a step into the window light.",
    micro_acting="Her shoulders drop as the tension leaves. A small smile briefly surfaces.",
)
for _idx in (1, 2, 6, 7, 12, 15, 16, 17):
    _shot = _BY_INDEX[_idx]
    _shot["prop_state"] = _shot["beats"][0]["prop_state"]
    if _idx in (2, 7, 16):
        _shot["previous_prop_state"] = _BY_INDEX[_idx - 1]["prop_state"]
_BY_INDEX[15]["previous_prop_state"] = _BY_INDEX[12]["prop_state"]
_BY_INDEX[17]["previous_prop_state"] = _BY_INDEX[15]["prop_state"]
_BY_INDEX[1]["must_show_events"] = [
    "The man in navy slaps the stamped document onto the marble table.",
    "The woman beside him visibly reacts to the slap, her smile breaking.",
]
_BY_INDEX[15]["must_show_events"] = [
    "The woman gives the light beige quilted handbag with a gold chain to the man in navy.",
    "The man catches the handbag against his chest and the woman releases it.",
]
_BY_INDEX[16]["must_show_events"] = ["The woman in pink walks away without the handbag."]
_BY_INDEX[17]["must_show_events"] = ["The seated man holds a light beige quilted handbag with a gold chain against his navy suit."]
# 整场拆成独立镜头时只留下镜内可见的动作声，避免每次切镜都重复拍桌、甩包。
for _idx, _sound in {
    3: "A single soft teacup clink.", 4: "A short breath before the reply.",
    5: "Quiet room tone.", 7: "Faint fabric movement as she tosses her hair.",
    8: "Measured footsteps on marble.", 9: "A folder opens with a soft paper rustle.",
    10: "Paper creases under his fingers.", 11: "A chair shifts as she stands.",
    13: "Quiet room tone and the soft turn of a page.", 15: "A muffled leather impact and a brief chain rattle.",
    18: "A single brass latch click.", 19: "Quiet room tone.", 20: "A single footstep after the final words.",
}.items():
    _BY_INDEX[_idx]["sound"] = _sound
for _shot in _RAW_SHOTS:
    _shot["lighting"] = "Soft afternoon daylight from camera left with gentle bounce, clear skin texture and preserved highlights."
# 保留原镜号、台词和发言人；在既有帧窗不够换气时仅扩到最近的合法长度。
_PACED_SHOTS, _ = cine.rebalance_scene_pacing(_RAW_SHOTS, target_cps=3.1)
SHOTS: list[dict[str, Any]] = [_scene(x) for x in _PACED_SHOTS]


def h3_prompt(s: dict[str, Any], *, has_voice_anchor: bool) -> str:
    spk = str(s.get("speaker") or "")
    prompt = cine.build_cinema_h3_prompt(
        s,
        style_base=STYLE_BASE,
        voice_spec=VOICE_SPECS.get(spk, ""),
        has_voice_anchor=has_voice_anchor,
        action_physics=False,
        portrait_look=PORTRAIT_LOOK,
    )
    for _rk in (s.get("refs") or []):
        if _rk in _LORA_MAP:
            _trig = str(_LORA_MAP[_rk][0]).split("_h3")[0].replace(".safetensors", "").strip("_")
            if _trig and _trig not in prompt:
                prompt = _trig + ", " + prompt
    return prompt


PERSON_OF: dict[str, str] = {}
BGM_FILE = FILM_DIR / f"score_{FILM_SLUG}.mp3"
BGM_PROMPT = 'Refined contemporary Chinese cinema drama score, warm acoustic piano, expressive solo cello and delicate modern strings with subtle emotional swells matching the scene beats; strictly instrumental, zero vocals'
BGM_VOLUME = 0.25
ROOM_TONE = "warm_indoor"
COLOR_ANCHOR_SHOT = None
FACE_CLOSEUP_REFS = True
MIN_TAKES = 1
DRAFT_TAKES = 2
REFINE_TAKES = 1
MAX_TRIES = 2


if __name__ == "__main__":
    from filmkit.production import main as _prod_main

    _prod_main([__file__, *(sys.argv[1:] or ["preflight"])])
