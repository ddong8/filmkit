#!/usr/bin/env python3
"""《持械入宋·爆笑番外》第 1 集《步枪算农具，金将替交税》(iron_song_comedy_ep01) —— FilmKit v4.9.1 多智能体编剧室 91/100 爆笑定稿版。

核心亮点（死正经大片质感 × 极度荒诞北宋职场与激光 PTSD 喜剧）：
1) 剧本经 v4.9.1 编剧室 3 路提案择优胜出（综合 91/100，独立盲测台词归因 100% / 15 句全中，跨场 4 人动线零瞬移）；
2) 100% 原班主角《持械入宋》4 位演员晴朗晨光定妆（ArcFace 0.929~0.971）+ 3/4 侧脸参考照 + 原班 3 路声纹锚点；
3) 首次全片实装 v4.9.1 正向直视镜头提示词（零否定反噬）与 GNM 鲜活直视零扣分，让林昭的死鱼眼破第四面墙吐槽直戳镜头；
4) 4 场 × 345 帧 (14.4s) 总时长约 58 秒，采用 2 轮 Turbo(SolAttn tau=1.0) + 1 轮 24 步 Spectrum 精拍 + 48kHz 人声精修 + MMAudio v2 拟音 + Kodak 2383 24fps，约 1 小时出 768P 剧情版（先定剧情再决定是否 1080P 超分）。
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import cinematography as cine
from filmkit import graphs as _graphs

PROJECT_SLUG = "iron_song_comedy"
PROJECT_NAME = "持械入宋·爆笑番外"
EPISODE_SLUG = "ep01"
EPISODE_NUM = 1
ASPECT = "vertical"
FILM_SLUG = "iron_song_comedy_ep01"
FILM_TITLE = "步枪算农具，金将替交税"
FILM_DIR = ROOT / "films" / FILM_SLUG
ASSETS_DIR = FILM_DIR / "assets"
RAW_DIR = FILM_DIR / "clips_raw"
CAND_DIR = FILM_DIR / "_candidates"
ANCHOR_DIR = FILM_DIR / "voice_anchors"
WORK_DIR = FILM_DIR / "_work_768p_24fps"
STAGE_DIR = FILM_DIR / "_upload_stage"
SESSION_FILE = Path("/tmp/colab_g4_live_session.json")
ARTIFACT_DIR = Path("/Users/haixingdong/.gemini/antigravity/brain/a4a7f9c5-6ebe-4320-b86a-e92697a15efa")

STRICT_CINEMATOGRAPHY = False
AUTO_FIRST_FRAME = False
CHAIN_SCENE_KEYFRAMES = True
FILM_FINISH = "natural_2383"
OUTPUT_FPS = 24
TRIM_DEAD_AIR = True

LOOK_LIN = (
    "31-year-old sharp resolute mainland Chinese male special-operations captain Lin Zhao with short dark tactical haircut, calm steely deadpan bare eyes, dry matte skin with real pores, "
    "wearing dry matte charcoal-olive modern tactical plate-carrier vest with chest radio mic over dark combat jacket"
)
LOOK_XIE = (
    "25-year-old lean clean-shaven young mainland Chinese deadpan sniper Xie Changfeng with narrow oval face and calm eyes behind thin black-rimmed rectangular clear glasses, "
    "wearing a faded light desert-tan tactical baseball cap, a sand-beige cotton shemagh scarf loosely around his neck, and a light desert-khaki tactical field jacket with sandy-tan chest magazine pouches and black fingerless shooting gloves"
)
LOOK_ZHAO = (
    "42-year-old grizzled earnest Northern Song Dynasty Chinese garrison commander Zhao Tieshan with tied-up dark hair under dented dark iron Song helmet with metal cheek flaps, narrow weathered face with neat short goatee, "
    "wearing dry weathered Northern Song red-laced dark iron lamellar armor (Bu Ren Jia) over dark indigo tunic"
)
LOOK_WANYAN = (
    "39-year-old massive burly broad-faced northern Jurchen vanguard general Wanyan Lie with fierce bushy eyebrows, huge wild untamed full black beard and twin braided black sidelocks, "
    "wearing a distinctive pale silver-white wolf-fur-brimmed northern bronze-iron war helmet topped with a crimson red horsehair plume, and a huge lush pale silver-grey wolf-fur shoulder cloak over burnished bronze-brass studded steppe armor"
)

CAST_NAMES = {
    "lin": "Lin Zhao",
    "xie": "Xie Changfeng",
    "zhao": "Zhao Tieshan",
    "wanyan": "Wanyan Lie",
}
CAST_DESC = {
    "lin": LOOK_LIN,
    "xie": LOOK_XIE,
    "zhao": LOOK_ZHAO,
    "wanyan": LOOK_WANYAN,
}
VOICE_SPECS = {
    "lin": "deep, calm, deadpan-serious 31-year-old mainland Chinese special-ops captain male voice speaking crisp standard Mainland Mandarin with ironic military formality, zero regional accent",
    "xie": "cool, flat, dryly matter-of-fact 25-year-old mainland Chinese deadpan sniper male voice speaking crisp standard Mainland Mandarin with calm analytical detachment, zero regional accent",
    "zhao": "booming, earnest, fiercely officious 42-year-old Northern Song garrison officer male voice speaking resonant standard Mainland Mandarin like a strict historical drama bureaucrat, zero regional accent",
    "wanyan": "booming gruff 38-year-old northern general male voice speaking standard Mainland Mandarin that abruptly cracks from ferocious roar into frantic cowardly squeak and eager fanaticism, zero regional accent",
}
CHARACTERS_META = [
    {"name": "林昭", "look": LOOK_LIN, "voice": "zh-CN-YunxiNeural"},
    {"name": "谢长风", "look": LOOK_XIE, "voice": "zh-CN-YunjianNeural"},
    {"name": "赵铁山", "look": LOOK_ZHAO, "voice": "zh-CN-YunyangNeural"},
    {"name": "完颜烈", "look": LOOK_WANYAN, "voice": "zh-CN-YunyangNeural"},
]

STYLE_BASE = (
    "High-budget Chinese historical-action deadpan comedy cinema cinematography (ARRI Alexa 35, natural 35mm filmic texture, crisp bright golden-morning Northern Song Bianliang sunlit realism), "
    "played with 100% serious blockbuster lighting and dry comedic timing in bright golden morning sunlight at a weathered grey-stone Northern Song city gatehouse checkpoint, "
    "100% authentic dry-matte natural skin with real pores, zero plastic smoothing, zero rain, zero night lighting"
)

REF_FILES = {
    "lin": ASSETS_DIR / "char_lin.jpg",
    "xie": ASSETS_DIR / "char_xie.jpg",
    "zhao": ASSETS_DIR / "char_zhao.jpg",
    "wanyan": ASSETS_DIR / "char_wanyan.jpg",
}

INITIAL_ANCHORS: dict[str, Path] = {}
for _rk in ("lin", "xie", "zhao"):
    _ap = ANCHOR_DIR / f"{_rk}_voice_anchor.wav"
    if _ap.exists():
        INITIAL_ANCHORS[_rk] = _ap


def _scene(raw: dict[str, Any]) -> dict[str, Any]:
    refs = list(raw.get("refs") or [])
    return {
        **raw,
        "cast_names": CAST_NAMES,
        "cast_desc": {k: CAST_DESC[k] for k in refs if k in CAST_DESC},
        "voices": {k: VOICE_SPECS[k] for k in refs if k in VOICE_SPECS},
        "min_id": 0.65,
    }


_RAW_SHOTS: list[dict[str, Any]] = [
    {
        "idx": 1,
        "seed": 91101,
        "length": 345,
        "refs": ["zhao", "lin", "xie"],
        "scene_id": "bianliang_gate_tax_s01",
        "location": "Sunlit Northern Song Bianliang inner stone city gatehouse tax checkpoint in crisp golden morning light, weathered grey bluestone steps descending beside wooden barricades, heavy timber tax desk holding a large iron abacus and weathered blank wooden tax board, warm pancake-stall steam drifting outside the bright stone archway",
        "lighting": "bright crisp golden-morning sunlight slicing across the weathered grey stone archway with clean natural shadows",
        "emotion": "setup",
        "sound": "crisp tactical boots halting abruptly on stone steps, sharp whoosh of a wooden spear shaft snapping horizontally, loud metallic clatter of a heavy iron abacus slamming onto timber with rattling beads, sizzling flatbread griddle",
        "beats": [
            {
                "at": 0.0,
                "scale": "medium_wide",
                "eyeline": "each_other",
                "camera": "28mm sunlit vertical medium-wide shot at the stone gatehouse checkpoint, brisk whip-pan as {zhao} snaps his red-tasseled spear horizontally right across {lin}'s path and slams a big iron abacus onto the wooden tax desk",
                "action": "As {lin} and {xie} stride confidently down the sunlit stone steps carrying their modern black rifles, {zhao} steps briskly out from behind the wooden tax desk, thrusts his red-tasseled spear horizontally inches before {lin}'s chest, and slams a heavy iron abacus onto the timber desk with solemn bureaucratic authority",
                "micro_acting": "{zhao}'s bearded face stays dead-serious and stern like enforcing imperial law; {lin} freezes mid-stride with one tactical boot hovering above the bottom step",
                "speaker": "zhao",
                "focus": "zhao",
                "line": "天兵留步！铁烧火棍无印，交税三贯！",
                "tone": "booming, fiercely officious, dead-serious",
            },
            {
                "at": 3.8,
                "scale": "closeup",
                "eyeline": "to_camera",
                "camera": "85mm punch-in comedic deadpan vertical closeup on {lin} with the blurred red spear tassel right across the lower foreground",
                "action": "{lin} blinks slowly twice in utter disbelief, lowers his eyes briefly to the red spear blocking his stomach, then turns his bare face squarely straight into the camera lens with a completely soul-drained deadpan stare",
                "micro_acting": "Micro-twitch at the corner of his eye, slow deadpan blink, silent resigned exhale straight into the lens",
                "focus": "lin",
            },
            {
                "at": 6.0,
                "scale": "closeup",
                "eyeline": "at_prop",
                "camera": "50mm vertical closeup stepping beside {xie} raising his scoped precision rifle casually toward the sunny archway outside",
                "action": "{xie} steps calmly beside {lin}, lifts his long black sniper rifle to peer through the 8x optical scope out toward a steaming flatbread stall beyond the stone gate, swallowing hungrily while speaking completely flatly",
                "micro_acting": "Eye squinted calmly into the scope, throat swallows quietly at the sight of hot flatbread, completely unbothered expression",
                "speaker": "xie",
                "focus": "xie",
                "line": "热炊饼刚出炉，咱俩凑不出三文钱。",
                "tone": "flat, clinical, dryly matter-of-fact",
            },
            {
                "at": 9.8,
                "scale": "medium",
                "eyeline": "each_other",
                "camera": "50mm vertical medium shot smoothly reframing onto {lin} straightening up with formal military dignity and tapping the wooden tax-exemption plaque on the desk",
                "action": "{lin} draws a deep composed breath, straightens his tactical plate carrier with absolute military solemnity, and taps two fingers crisply onto the weathered wooden farm-exemption plaque beside {zhao}'s abacus",
                "micro_acting": "Chin tilts up with shameless iron-faced sincerity, steady unwavering gaze straight into {zhao}'s eyes",
                "speaker": "lin",
                "focus": "lin",
                "line": "报告校尉，这不是军械，是下地农具。",
                "tone": "dead-serious, formal military briefing",
            },
        ],
    },
    {
        "idx": 2,
        "seed": 91102,
        "length": 345,
        "refs": ["lin", "xie", "zhao", "wanyan"],
        "scene_id": "bianliang_gate_tax_s02",
        "location": "Sunlit Northern Song Bianliang stone gatehouse archway opening onto a bright cobbled market street with a steaming flatbread stall ten paces outside, mossy damp flagstones near the gate threshold, wooden tax desk with iron abacus in the shade of the arch",
        "lighting": "bright golden morning daylight with shaded stone gate arch where a crisp glowing red tactical laser dot reads vividly",
        "emotion": "tension",
        "sound": "crisp metallic double-tap on black rifle handguard, precise mechanical clicks of a rifle scope turret, sharp click of a tactical laser switch, heavy bronze-and-iron armor skidding loudly across mossy stone flagstones",
        "beats": [
            {
                "at": 0.0,
                "scale": "medium",
                "eyeline": "each_other",
                "camera": "40mm handheld vertical medium shot tracking {lin} holding his black assault rifle horizontally like an agricultural demonstration piece beside the wooden tax desk",
                "action": "{lin} solemnly holds up his straight matte-black modern assault rifle beside the timber tax desk and taps the top rail and magazine well twice with utter pedagogical seriousness in front of baffled {zhao}",
                "micro_acting": "Earliest trace of earnest lecturer cadence, dead-serious eyebrows, steady brisk finger taps on the steel rail",
                "speaker": "lin",
                "focus": "lin",
                "line": "祖传点豆犁，一扣扳机，黄豆入土三分。",
                "tone": "solemn, educational, utterly deadpan",
            },
            {
                "at": 3.8,
                "scale": "ots",
                "eyeline": "at_prop",
                "camera": "85mm vertical over-the-shoulder past {xie}'s 8x rifle scope turret looking out toward the sunny market street",
                "action": "{xie} keeps his cheek pressed calmly to his rifle stock, rolling the optical focus turret two crisp clicks with his gloved thumb while monitoring the flatbread stall outside with intense sniper focus",
                "micro_acting": "Zero blink, tiny methodical thumb twist on the turret, flat tactical reconnaissance voice",
                "speaker": "xie",
                "focus": "xie",
                "line": "八倍镜确认，那张饼少撒十二粒芝麻。",
                "tone": "calm, precise, dryly obsessive",
            },
            {
                "at": 7.2,
                "scale": "medium",
                "eyeline": "at_prop",
                "camera": "35mm lively two-shot swinging quickly as {zhao} leans closely over {xie}'s rifle barrel and pokes the optical scope and side laser module",
                "action": "{zhao} marches suspiciously around the tax desk, leans close to inspect the gleaming glass scope on {xie}'s rifle barrel, and his thick thumb accidentally clicks the side laser switch while nudging the barrel sideways toward the gate archway",
                "micro_acting": "Deep suspicious frown squinting at the glass lens, unintentional clumsy thumb press activating a bright red laser beam",
                "speaker": "zhao",
                "focus": "zhao",
                "line": "种地犁头，怎还嵌着西洋琉璃眼？",
                "tone": "suspicious, scrutinizing, stern",
            },
            {
                "at": 10.6,
                "scale": "closeup",
                "eyeline": "near_axis",
                "camera": "85mm comic whip-cut vertical closeup onto {wanyan} peeking awkwardly from behind the stone archway just as a bright glowing red laser dot snaps dead onto the bridge of his nose, then dropping fast as he skids onto his knees",
                "action": "Still unmistakably wearing his huge silver-white wolf-fur-brimmed red-plumed helmet, thick braids, bronze steppe armor and plush wolf-fur cloak while awkwardly pulling his fur collar up in a terrible disguise near the archway, {wanyan} sees a glowing bright red laser dot lock square onto his forehead between his eyebrows; his eyes pop wide in sheer terror and he skids wildly onto both knees across the damp stone clutching his fur-rimmed helmet",
                "micro_acting": "Fierce scowl evaporates in 0.2 seconds into pure wide-eyed panic, knees buckle instantly, voice cracks sky-high",
                "speaker": "wanyan",
                "focus": "wanyan",
                "line": "天雷饶命！本将——小的只是买炊饼！",
                "tone": "cracking high-pitched terror, panicked squeak",
            },
        ],
    },
    {
        "idx": 3,
        "seed": 91103,
        "length": 345,
        "refs": ["wanyan", "xie", "lin", "zhao"],
        "scene_id": "bianliang_gate_tax_s03",
        "location": "Shaded interior threshold of the sunlit Northern Song stone gatehouse archway, damp mossy flagstones, wooden barricade posts, heavy iron abacus held by the guard officer, glowing vivid red laser dot visible on the kneeling general's forehead",
        "lighting": "bright morning sunlight streaming behind the shaded stone archway so the vivid red laser dot glows clearly on forehead skin",
        "emotion": "confrontation",
        "sound": "clanking bronze-and-iron armor shifting clumsily on stone, crisp paper tax slip slapping bronze chestplate, jingling handful of heavy gold leaves poured onto an iron abacus",
        "beats": [
            {
                "at": 0.0,
                "scale": "closeup",
                "eyeline": "near_axis",
                "camera": "50mm slightly low-angle vertical closeup on {wanyan} half-crouched on the mossy stone trying desperately to look dignified while cross-eyed at the glowing red dot parked on his forehead",
                "action": "Cautiously lowering his hands off his wolf-fur-brimmed red-plumed helmet onto his knees to salvage his dignity, {wanyan} puffs out his broad bronze-armored chest half-crouched on the stone while his eyes dart nervously cross-eyed up at the bright red laser dot glowing dead-center on his forehead",
                "micro_acting": "Blustering proud jaw undercut completely by terrified eyes sneaking upward at the glowing red dot",
                "speaker": "wanyan",
                "focus": "wanyan",
                "line": "俺不是腿软，是汴梁城门青苔太滑！",
                "tone": "blustering, defensive, hilariously insecure",
            },
            {
                "at": 3.6,
                "scale": "closeup",
                "eyeline": "near_axis",
                "camera": "85mm compressed vertical two-shot framing {xie} steadying his sniper barrel while leaning calmly beside {lin}'s shoulder",
                "action": "Keeping his rifle barrel rock-steady so the red laser dot stays locked on {wanyan}'s brow, glasses-wearing {xie} in his desert-tan cap leans half a step toward {lin}'s shoulder and delivers a flat dry reconnaissance update without blinking",
                "micro_acting": "Utterly calm veteran whisper, slight dry glance toward {wanyan}'s bearded jaw",
                "speaker": "xie",
                "focus": "xie",
                "line": "昨晚断旗的金兵先锋，胡茬没刮净。",
                "tone": "cool, hushed, dry tactical intel",
            },
            {
                "at": 7.0,
                "scale": "medium",
                "eyeline": "each_other",
                "camera": "35mm low-angle push-in tracking {lin} stepping past the wooden barricade with grand solemnity to slap a yellow paper tax slip onto {wanyan}'s armored chest",
                "action": "{lin} casually snatches a triplicate tax slip off {zhao}'s desk, steps half a pace past the barricade towering over kneeling {wanyan}, and slaps the paper firmly onto {wanyan}'s iron chestplate with mystical deadpan gravitas",
                "micro_acting": "Serene unflinching confidence like a divine con artist, slight chin nod signaling {xie}",
                "speaker": "lin",
                "focus": "lin",
                "line": "代缴三贯税，天雷索命改红点赐福。",
                "tone": "aloof, cryptic, deadpan solemn",
            },
            {
                "at": 10.6,
                "scale": "closeup",
                "eyeline": "near_axis",
                "camera": "50mm lively handheld vertical closeup on {wanyan}'s ecstatic face as the glowing red laser dot traces two tiny playful circles across his forehead, dipping as he shoves gleaming gold leaves into {zhao}'s hands",
                "action": "As the glowing red laser dot traces two tidy little circles across his forehead, burly bearded {wanyan}'s terrified face transforms into manic awe-struck delight; cross-eyed tracking the red dot, he digs furiously into his silver wolf-fur-trimmed tunic and shoves a gleaming handful of thick gold leaves straight into {zhao}'s waiting hands",
                "micro_acting": "Eyes dance in circles following the red dot with breathless reverence, ecstatic eager grin",
                "speaker": "wanyan",
                "focus": "wanyan",
                "line": "税俺全包！这发光小红点卖不卖？",
                "tone": "ecstatic, flamboyant, fanatically eager",
            },
        ],
    },
    {
        "idx": 4,
        "seed": 91104,
        "length": 345,
        "refs": ["lin", "zhao", "wanyan", "xie"],
        "scene_id": "bianliang_gate_tax_s04",
        "location": "Sunlit Northern Song Bianliang stone city gatehouse checkpoint beside the wooden tax desk and barricades under crisp bright midday sun, gleaming stamped gold leaf, four Song iron-tipped spears snapping forward into a cordon ring, unstamped paper tax slip",
        "lighting": "bright direct crisp midday sunlight across the grey stone gatehouse with razor-sharp facial clarity",
        "emotion": "twist",
        "sound": "dull metallic clink of teeth biting soft gold leaf, sharp ringing hiss of a Song iron saber drawn fast, loud rattling clatter of four long wooden spear shafts locking together, crisp dry plastic snap of a scope dust cap shutting",
        "beats": [
            {
                "at": 0.0,
                "scale": "ots",
                "eyeline": "each_other",
                "camera": "50mm over-the-shoulder shot past {lin}'s confident turning shoulder as he waves casually toward {xie}, catching {zhao} biting down hard on a gold leaf in background focus",
                "action": "{lin} gives a breezy satisfied chin nod toward {wanyan} and turns crisply to walk out with {xie}, while right behind him {zhao} clamps a gleaming gold leaf between his front teeth to test its purity",
                "micro_acting": "{lin}'s rare micro-smirk of mission-accomplished smugness; {zhao}'s eyes suddenly freeze wide on the gold leaf",
                "speaker": "lin",
                "focus": "lin",
                "line": "谢了榜一大哥。长风，走，买饼。",
                "tone": "cool, breezy, deadpan modern slang",
            },
            {
                "at": 3.4,
                "scale": "medium",
                "eyeline": "each_other",
                "camera": "35mm whip-pan and sudden punch-in onto {zhao} spitting the dented gold leaf into his palm, leaping back and drawing his Song iron waist saber pointing straight at all three men",
                "action": "{zhao} spits the gold leaf into his palm, spots the northern wolf-head official stamp on its reverse, turns furious in a split second, leaps back, draws his iron Song saber with a sharp metallic ring, and bellows as four Song spear shafts snap around them",
                "micro_acting": "Eyebrows slam downward in righteous imperial outrage, veins rising on his neck as he brandishes the gold leaf",
                "speaker": "zhao",
                "focus": "zhao",
                "line": "女真官铸军饷！把细作和通敌天兵拿下！",
                "tone": "thunderous, righteous fury, iron-faced",
            },
            {
                "at": 7.0,
                "scale": "medium",
                "eyeline": "each_other",
                "camera": "50mm tight comedic two-shot boxed tightly by gleaming iron spearheads framing {wanyan} hunched meekly right against {lin}'s shoulder",
                "action": "Surrounded tightly by four gleaming iron spearheads pointed at their necks, massive wolf-fur-cloaked {wanyan} shrinks timidly shoulder-to-shoulder beside dark-vest {lin} and leans in softly with pathetic earnest eyes",
                "micro_acting": "Massive warrior hunching awkwardly like a scolded schoolboy, meek earnest brow looking sideways at {lin}",
                "speaker": "wanyan",
                "focus": "wanyan",
                "line": "上仙，俺钱交了，赐福还算数不？",
                "tone": "meek, aggrieved, hilariously earnest",
            },
            {
                "at": 10.2,
                "scale": "closeup",
                "eyeline": "to_camera",
                "camera": "85mm crisp comedic punch-in vertical shot: first catching {xie} calmly snapping his black scope dust cap shut beside a spear tip, then locking tight dead-center on {lin} clutching the unstamped yellow tax slip staring straight into the camera lens",
                "action": "Completely ignoring the gleaming iron spearhead inches from his neck, glasses-wearing desert-tan {xie} calmly flips the black dust cap shut over his 8x rifle scope with one gloved thumb; right beside him, bare-faced dark-vest {lin} clutches the useless unstamped paper tax slip and locks BOTH bare lifeless eyes squarely straight into the camera lens in absolute soul-departed deadpan defeat",
                "micro_acting": "{xie} delivers the calm fatalistic line with a tiny resigned sigh; {lin} holds rock-steady direct eye contact straight into the camera lens, one slow exhausted blink sealing the comedic catastrophe",
                "speaker": "xie",
                "focus": "lin",
                "line": "队长，对面那锅炊饼彻底凉了。",
                "tone": "serene, resigned, ultimate deadpan",
            },
        ],
    },
]
SHOTS: list[dict[str, Any]] = [_scene(x) for x in _RAW_SHOTS]


def h3_prompt(s: dict[str, Any], *, has_voice_anchor: bool) -> str:
    spk = str(s.get("speaker") or "")
    return cine.build_cinema_h3_prompt(
        s,
        style_base=STYLE_BASE,
        voice_spec=VOICE_SPECS.get(spk, ""),
        has_voice_anchor=has_voice_anchor,
        action_physics=False,
    )


PERSON_OF: dict[str, str] = {}
BGM_FILE = FILM_DIR / f"score_{FILM_SLUG}.mp3"
BGM_PROMPT = (
    "Witty prestige Chinese historical deadpan comedy film score blending playful plucked pipa, crisp wooden clapper percussion, "
    "quirky pizzicato strings and mock-heroic brass stabs for absurd tactical-meets-Song-bureaucracy humor, "
    "tight comedic punctuation and abrupt dramatic record-scratch cliffhanger sting; strictly instrumental, zero vocals, generous midrange pocket for crisp Mandarin comedy timing"
)
BGM_VOLUME = 0.24
ROOM_TONE = "warm_indoor"
COLOR_ANCHOR_SHOT = None
MOTION_STRIP_SPEAKER = "lin"
FACE_CLOSEUP_REFS = True
# 快速版直拍配置（8步 LightX2V Turbo Fusion + SolAttentionPatch tau=1.0 + Sol-H3-VAE，单场约 1.5~2 分钟，4 场总计约 7~8 分钟出 768P 剧情版）
H3_CFG = {
    **_graphs.H3_TURBO_PRESET,
    "loras": [("minimax_h3_ref2v_turbo_fusion_8step_v1.0_pruned_comfyui.safetensors", 1.0)],
    "h3_sol_attn": {"tau": 1.0, "thresh_type": "diag", "int8_qk": False, "int8_pv": False},
    "h3_safe_sage_attention": False,
    "h3_spectrum": False,
}
MIN_TAKES = 1
DRAFT_TAKES = 0
REFINE_TAKES = 1
MAX_TRIES = 1


if __name__ == "__main__":
    from filmkit.production import main as _prod_main

    _prod_main([__file__, *(sys.argv[1:] or ["preflight"])])
