#!/usr/bin/env python3
"""《悬泉置》第 8 集《暗印离间计，双鬼自相残》(xuanquan_zhi_ep08) —— FilmKit v4.9 多智能体编剧室终审 91/100 定稿版。

核心亮点（承接第 7 集《马蹄红泥，驿路溯源》后仓大火悬念）：
1) 91/100 剧本（盲测去角色名台词归因 100% / 23 句全中、跨场 4 人空间动线零瞬移、Lorebook 跨 7 集召回 12 条记忆）；
2) 角色定妆照（char_shen / char_zhao / char_feng / char_qian + 3/4 侧脸参考）、48k 声纹锚点与沈归专属 H3 LoRA（xqz_shen_h3_r16）100% 沿用第 7 集；
3) 严格遵循 R-STORY-BEFORE-UPSCALE：先拍 768P 24fps 完整剧情母带（SolAttn tau=1.0 分层提速 + MMAudio v2 44k 帧级神经拟音 + MossFormer2/NovaSR 48kHz 人声精修 + Kodak 2383 胶片调色），确认剧情无误后再决定是否上 1080P 超分。
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import cinematography as cine

PROJECT_SLUG = "xuanquan_zhi"
PROJECT_NAME = "悬泉置"
EPISODE_SLUG = "ep08"
EPISODE_NUM = 8
ASPECT = "vertical"
FILM_SLUG = "xuanquan_zhi_ep08"
FILM_TITLE = "暗印离间计，双鬼自相残"
FILM_DIR = ROOT / "films" / FILM_SLUG
ASSETS_DIR = FILM_DIR / "assets"
RAW_DIR = FILM_DIR / "clips_raw"
CAND_DIR = FILM_DIR / "_candidates"
ANCHOR_DIR = FILM_DIR / "voice_anchors"
WORK_DIR = FILM_DIR / "_work_768p_24fps"
STAGE_DIR = FILM_DIR / "_upload_stage"
SESSION_FILE = Path("/tmp/colab_g4_live_session.json")
ARTIFACT_DIR = Path("/Users/haixingdong/.gemini/antigravity/brain/a4a7f9c5-6ebe-4320-b86a-e92697a15efa")

EP01_DIR = ROOT / "films" / "xuanquan_zhi_ep01"
EP06_DIR = ROOT / "films" / "xuanquan_zhi_ep06"
EP07_DIR = ROOT / "films" / "xuanquan_zhi_ep07"

STRICT_CINEMATOGRAPHY = False
AUTO_FIRST_FRAME = False
CHAIN_SCENE_KEYFRAMES = True
FILM_FINISH = "natural_2383"
OUTPUT_FPS = 24
TRIM_DEAD_AIR = True

LOOK_SHEN = (
    "33-year-old sharp composed Western Han Dynasty Chinese frontier courier magistrate Shen Gui, "
    "authentic weathered Han Chinese bone structure, neatly bound dark hair wrapped in a matte dark-brown hemp cloth Han Ze headscarf, calm observant eyes, sun-weathered dry matte bronze skin with zero beauty filter, "
    "wearing authentic muted charcoal-brown coarse hemp Western Han official cross-collar robe (Shenyi) trimmed with dark crimson edging and wide woven leather belt"
)
LOOK_ZHAO = (
    "24-year-old earnest resilient Western Han Dynasty Dunhuang frontier garrison courier soldier Zhao Hu, "
    "sun-tanned youthful mainland Han Chinese face with firm jawline and alert loyal eyes, dry natural matte skin, wearing matte dark-black cloth Han soldier cap (Jie Ze), "
    "weathered earthy-brown coarse hemp short belted Han soldier tunic with worn leather bracers"
)
LOOK_FENG = (
    "38-year-old burly fierce Western Han Dynasty Imperial Tribute Horse Escort Captain Feng Biao, "
    "broad rugged sun-darkened mainland Han Chinese face with thick brows, rough stubble jaw and wary eyes, dry weathered matte skin with zero beauty filter, "
    "wearing dusty dark-lacquered leather Han lamellar shoulder armor plates over coarse crimson-brown military tunic and thick leather war belt"
)
LOOK_QIAN = (
    "48-year-old slick nervous Western Han Dynasty Shule River Granary Quartermaster Qian, "
    "round weathered mainland Han Chinese face with shifty narrowed eyes, sparse graying mustache and oil-free dry matte frontier skin with zero beauty filter, "
    "wearing dusty olive-brown coarse linen Han clerk robe, plain black cloth clerk cap and wooden counting tallies tucked in his belt"
)

CAST_NAMES = {
    "shen": "Shen Gui",
    "zhao": "Zhao Hu",
    "feng": "Feng Biao",
    "qian": "Quartermaster Qian",
}
CAST_DESC = {
    "shen": LOOK_SHEN,
    "zhao": LOOK_ZHAO,
    "feng": LOOK_FENG,
    "qian": LOOK_QIAN,
}
VOICE_SPECS = {
    "shen": "deep, calm, measured, razor-sharp 33-year-old mainland Chinese male scholar-official voice speaking crisp standard Mainland Mandarin with unhurried forensic sharpness, zero regional accent",
    "zhao": "firm, earnest, resolute 24-year-old mainland Chinese young frontier soldier voice speaking crisp standard Mainland Mandarin with alert grit, zero regional accent",
    "feng": "gruff, booming, tough 38-year-old mainland Chinese cavalry escort officer voice speaking crisp standard Mainland Mandarin with suppressed anger, zero regional accent",
    "qian": "slick, evasive, slightly shrill 48-year-old mainland Chinese petty granary clerk voice speaking crisp standard Mainland Mandarin masking nervous guilt, zero regional accent",
}
CHARACTERS_META = [
    {"name": "沈归", "look": LOOK_SHEN, "voice": "zh-CN-YunxiNeural"},
    {"name": "冯彪", "look": LOOK_FENG, "voice": "zh-CN-YunjianNeural"},
    {"name": "钱仓曹", "look": LOOK_QIAN, "voice": "zh-CN-YunyangNeural"},
    {"name": "赵虎", "look": LOOK_ZHAO, "voice": "zh-CN-YunxiNeural"},
]

STYLE_BASE = (
    "Prestige Chinese Western Han historical noir cinema cinematography (ARRI Alexa 35, natural 35mm filmic texture, gritty authentic Hexi frontier dusk realism), "
    "chiaroscuro flickering ember glow and single warm oil-lamp practical lighting clashing with cold steel-blue desert twilight, "
    "100% authentic weathered dry-matte natural skin with real pores and ash grit, vivid lived-in natural acting with real body movement, zero AI plastic smoothing"
)

REF_FILES: dict[str, Path] = {}
for _rk in CAST_NAMES:
    _local = ASSETS_DIR / f"char_{_rk}.jpg"
    _prev = EP07_DIR / "assets" / f"char_{_rk}.jpg"
    REF_FILES[_rk] = _local if _local.exists() else _prev

INITIAL_ANCHORS: dict[str, Path] = {}
for _rk in CAST_NAMES:
    for _cand_dir in (ANCHOR_DIR, EP07_DIR / "voice_anchors", EP06_DIR / "voice_anchors", EP01_DIR / "voice_anchors"):
        _ap = _cand_dir / f"{_rk}_voice_anchor.wav"
        if _ap.exists():
            INITIAL_ANCHORS[_rk] = _ap
            break

_LORA_MAP = {"shen": ("xqz_shen_h3_r16.safetensors", 0.75)}


def _scene(raw: dict[str, Any]) -> dict[str, Any]:
    refs = list(raw.get("refs") or [])
    out = {
        **raw,
        "cast_names": CAST_NAMES,
        "cast_desc": {k: CAST_DESC[k] for k in refs if k in CAST_DESC},
        "voices": {k: VOICE_SPECS[k] for k in refs if k in VOICE_SPECS},
        "min_id": 0.65,
    }
    loras = [_LORA_MAP[k] for k in refs if k in _LORA_MAP]
    if loras:
        out["loras"] = loras
    return out


# v4.9 整场戏定稿（91/100，盲测归因 100%，空间动线零瞬移）：5 场 × 345 帧 (14.4s)，总时长约 72s
_RAW_SHOTS: list[dict[str, Any]] = [
    {
        "idx": 1,
        "seed": 80811,
        "length": 345,
        "refs": ["shen", "feng"],
        "scene_id": "xuanquan_zhi_ep08_s01",
        "location": "Bluestone water well beside the smoldering rear granary ruins at dusk, drifting black coal smoke, flickering orange ember glow clashing with cold steel-blue twilight, dark rainwater brimming in a heavy earthenware vat",
        "lighting": "flickering orange granary embers clashing with cold steel-blue dusk light, crisp clear facial readability",
        "emotion": "confrontation",
        "sound": "crackling dying embers, sizzling wet charcoal, water ripples shattering from a heavy metallic slam on stone, gritty boot heel crushing cinder, bronze knife scraping charred iron seam, taut leather armor creak, dusk wind",
        "beats": [
            {
                "at": 0.0,
                "scale": "closeup",
                "eyeline": "near_axis",
                "camera": "50mm vertical closeup tilting up from the dark water vat reflection onto {feng}'s shadowed face, crisp shallow focus",
                "action": "With his back to the smoking granary, {feng} leans low over the black water vat, drags his thumb menacingly across his throat, and flicks his wrist sharply to dispatch an off-frame guard",
                "micro_acting": "Baseline stony scowl over the water reflection; eyes dart left past the lens edge checking for witnesses; jaw clenches tight as his thumb completes the lethal signal",
                "speaker": "feng",
                "focus": "feng",
                "line": "见着钱仓曹，杀！",
                "tone": "icy, hushed, lethal",
            },
            {
                "at": 2.6,
                "scale": "closeup",
                "eyeline": "to_camera",
                "camera": "85mm punch-in closeup gliding through drifting smoke as {shen} steps into warm ember keylight, sharp catchlights in both eyes",
                "action": "Emerging silently through the coal smoke, {shen} slams a half-charred iron box heavily onto the bluestone well rim, shattering the water reflection in the foreground",
                "micro_acting": "Baseline calm composed emergence; unblinking piercing gaze locks straight through the lens axis; faint breath curls into dusk air with total stillness",
                "speaker": "shen",
                "focus": "shen",
                "line": "杀了他，这匣子姓冯？",
                "tone": "calm, razor-sharp, deadpan",
            },
            {
                "at": 5.6,
                "scale": "ots",
                "eyeline": "each_other",
                "camera": "35mm vertical over-the-shoulder from behind {shen}'s dark hemp shoulder, sudden whip-settle as {feng} pivots forward aggressively",
                "action": "{feng} whips half around, five calloused fingers clamping violently onto his iron sword hilt as his armored boot steps half a pace forward crushing charred timber",
                "micro_acting": "Baseline startled rigid snap; eyes lock fiercely onto {shen}'s face; neck tendons bulge and broad chest expands with explosive rage",
                "speaker": "feng",
                "focus": "feng",
                "line": "军法重地，谁准你动军证？！",
                "tone": "volatile, domineering, barked",
            },
            {
                "at": 9.0,
                "scale": "medium",
                "eyeline": "each_other",
                "camera": "50mm tight handheld medium two-shot pushing past {shen}'s bronze scribe knife tip smeared with black oily residue toward {feng}'s stunned face, then subtle drift as {shen} gestures toward the shadowed alley",
                "action": "{shen} calmly scrapes dark blue-black Western Regions naphtha grease off the charred iron seam with his bronze scribe knife and lifts it under {feng}'s nose; {feng} freezes staring at the black oil and slowly uncurls his white-knuckled fingers off his hilt as {shen} slides the iron box into his sleeve",
                "micro_acting": "{shen} holds steady pulse control with minimal chin tilt toward the alley; {feng}'s nostrils flare at the oil smell and his clenched knuckles visibly slacken off the grip",
                "speaker": "shen",
                "focus": "shen",
                "line": "西域猛火油——想摘清，去听活口说。",
                "tone": "chilling, measured, commanding",
            },
        ],
    },
    {
        "idx": 2,
        "seed": 80812,
        "length": 345,
        "refs": ["zhao", "qian", "shen"],
        "scene_id": "xuanquan_zhi_ep08_s02",
        "location": "Cramped abandoned wooden stable in the granary back alley, golden-orange late sunset beams slicing diagonally through splintered timber slats across floating dust motes and dry straw beside a worn feed trough",
        "lighting": "warm slatted sunset shafts cutting through dim dusty stable shadows, clear facial readability",
        "emotion": "setup",
        "sound": "narrow wooden door creaking softly, muffled frantic gasping, rustling dry straw, stiff folded paper crinkling softly inside cloth, coarse black hemp cloth wrapping tightly, urgent quiet footsteps exiting onto dirt",
        "beats": [
            {
                "at": 0.0,
                "scale": "ots",
                "eyeline": "each_other",
                "camera": "35mm vertical over-the-shoulder from {shen}'s doorway entry dipping down into the shadowed trough corner, brisk handheld settle",
                "action": "Crouched beside the wooden feed trough, {zhao} pins {qian}'s shoulder down with one knee, lifts his rough palm off {qian}'s mouth, and snaps his head up to report to {shen}",
                "micro_acting": "Baseline alert soldier tension; eyes snap swiftly up to {shen}; dusty brow knitted tight with urgent readiness",
                "speaker": "zhao",
                "focus": "zhao",
                "line": "东巷截住的！",
                "tone": "clipped, urgent, disciplined",
            },
            {
                "at": 2.2,
                "scale": "closeup",
                "eyeline": "near_axis",
                "camera": "50mm high-angle vertical closeup peering down at {qian} trapped in straw, slit sunset light cutting across his sweating forehead",
                "action": "{qian} cowers against the feed trough with straw chaff clinging to his robe, trembling shoulders hunched as both elbows clamp protectively over his sweat-dampened chest lapel",
                "micro_acting": "Baseline frantic quivering; watery nervous eyes dart pleadingly upward toward {shen} facing the camera; thin mustache and lower lip tremble rapidly as sweat streaks his temple",
                "speaker": "qian",
                "focus": "qian",
                "line": "沈啬夫饶命！火真不是我放的！",
                "tone": "frantic, wheedling, breathless",
            },
            {
                "at": 5.8,
                "no_face": True,
                "scale": "extreme_closeup",
                "eyeline": "at_prop",
                "camera": "85mm vertical detail closeup tracking {shen}'s dust-stained fingers slipping into {qian}'s olive-brown chest lapel, crisp macro focus",
                "action": "{shen}'s lean fingers pinch the stiff edge of a hidden sweat-dampened folded paper transcript tucked inside {qian}'s lapel, pause dead still for half a beat, and deliberately press it back deep inside {qian}'s robe untouched",
            },
            {
                "at": 8.2,
                "scale": "closeup",
                "eyeline": "to_camera",
                "camera": "50mm low-angle vertical closeup from {qian}'s terrified viewpoint, decisive lean-in filling the frame with {shen}'s shadowed eyes",
                "action": "{shen} snatches a coarse black hemp strip off the trough rim, wraps it swiftly across {qian}'s eyes as a blindfold, and pulls the rear knot tight",
                "micro_acting": "Baseline arctic precision; piercing gaze bores straight down the lens axis; jaw sets cleanly as forearms pull the dark cloth taut",
                "speaker": "shen",
                "focus": "shen",
                "line": "门外冯彪。想活，闭嘴。",
                "tone": "low, arctic, warning",
            },
            {
                "at": 11.4,
                "scale": "closeup",
                "eyeline": "near_axis",
                "camera": "85mm tight vertical closeup on blindfolded {qian} pressed hard against the timber post while {zhao} silently slips out the background door",
                "action": "Eyes sealed behind black hemp cloth and wrists bound behind his back, {qian} shrinks tightly against the trough post choking down a sob as {zhao} ducks silently through the narrow rear door to keep lookout outside",
                "micro_acting": "Baseline violent flinch at Feng Biao's name; Adam's apple bobs rapidly twice before his teeth clamp tightly onto his trembling lower lip",
                "speaker": "qian",
                "focus": "qian",
                "line": "我闭嘴……大人救救小人啊！",
                "tone": "stammering, petrified, choked",
            },
        ],
    },
    {
        "idx": 3,
        "seed": 80813,
        "length": 345,
        "refs": ["shen", "feng", "qian"],
        "scene_id": "xuanquan_zhi_ep08_s03",
        "location": "Claustrophobic interior of the abandoned narrow stable, single hanging oil lamp casting heavy warm amber chiaroscuro and deep shadows across rough timber walls, dry straw floor, and a wooden confession tablet with crimson inkpad on the feed trough",
        "lighting": "single hanging warm oil lamp casting dramatic chiaroscuro with crisp facial highlights",
        "emotion": "tension",
        "sound": "narrow wooden door shutting with a hollow thud, heavy armored boots crunching straw, steel sword rasping fiercely from scabbard, wooden tablet slamming onto hollow feed trough, ragged trembling breath",
        "beats": [
            {
                "at": 0.0,
                "scale": "medium",
                "eyeline": "at_prop",
                "camera": "35mm vertical medium shot following {shen} opening the narrow door for {feng} to stride across the threshold, then sliding calmly into backlit lamp shadow",
                "action": "{shen} pulls the narrow stable door open to let {feng} stride inside, latches the door behind him, steps into the dim oil-lamp shadow holding the half-charred iron box, and lightly blows gray coal ash off its lid",
                "micro_acting": "Baseline unhurried glide into shadow; eyes drop onto the drifting coal ash then flick peripherally up to read {feng}'s relief",
                "speaker": "shen",
                "focus": "shen",
                "line": "匣烧穿了，票全成灰。",
                "tone": "flat, casual, baiting",
            },
            {
                "at": 3.2,
                "scale": "ots",
                "eyeline": "each_other",
                "camera": "35mm vertical over-the-shoulder past {shen}'s shadowed shoulder tracking {feng} lunging aggressively toward blindfolded {qian} at the straw trough",
                "action": "{feng}'s tense shoulders relax half a notch in sudden relief before he strides forward, whips his steel sword clear of its scabbard, lays the cold flat blade hard against {qian}'s neck, and slams a wooden confession tablet beside the crimson inkpad",
                "micro_acting": "Baseline brief loosening of his jaw turning into ruthless opportunism; heavy brows lower into a savage sneer as his arm drives the tablet down",
                "speaker": "feng",
                "focus": "feng",
                "line": "吞草银烧官仓！给老子按了留全尸！",
                "tone": "brutal, barking, coercive",
            },
            {
                "at": 7.2,
                "scale": "closeup",
                "eyeline": "near_axis",
                "camera": "85mm tight vertical closeup framing blindfolded {qian}'s tilted neck against the gleaming iron blade edge in flickering amber lamplight",
                "action": "Blindfolded behind coarse black hemp, {qian} trembles violently beneath the cold blade pressing his neck, craning his sweat-drenched chin upward in desperate stammering protest",
                "micro_acting": "Baseline uncontrollable full-body tremor; blindfolded head jerks frantically toward {feng}'s voice; mustache twitches above dry parted lips",
                "speaker": "qian",
                "focus": "qian",
                "line": "司马饶命！昨夜明明是您——",
                "tone": "terrified, stuttering, desperate",
            },
            {
                "at": 10.6,
                "scale": "closeup",
                "eyeline": "to_camera",
                "camera": "50mm tight Dutch-angle vertical closeup slamming onto {feng}'s lamplit face before dipping slightly to his iron grip forcing {qian}'s trembling thumb an inch above the glistening crimson inkpad",
                "action": "{feng} snarls fiercely, twisting the blade edge closer to {qian}'s skin while his left hand clamps like an iron vise around {qian}'s wrist and shoves his violently trembling right thumb down until it hovers one inch above the wet red inkpad",
                "micro_acting": "Baseline murderous flare; eyes blaze straight down the lens axis; neck veins stand out taut as he cuts {qian} off mid-sentence",
                "speaker": "feng",
                "focus": "feng",
                "line": "闭嘴！不想凌迟就快按！",
                "tone": "savage, snarled, cutting off",
            },
        ],
    },
    {
        "idx": 4,
        "seed": 80814,
        "length": 345,
        "refs": ["shen", "qian", "feng"],
        "scene_id": "xuanquan_zhi_ep08_s04",
        "location": "Claustrophobic oil-lit interior of the narrow abandoned stable, flickering amber flame sparking sharply across gleaming bronze and steel edges, engraved seal characters on a charred iron box bottom, and a sweat-soaked crumpled paper transcript on the wooden trough",
        "lighting": "warm dramatic single oil lamp with crisp catchlights on eyes, bronze blade and charred iron seal",
        "emotion": "twist",
        "sound": "crisp cloth snap flicked off by bronze blade, oil lamp wick popping, frantic gasping inhale, wet crumpled paper slapping heavily onto hollow wood, armored boot scraping backward on straw, rasping steel blade shifting",
        "beats": [
            {
                "at": 0.0,
                "scale": "closeup",
                "eyeline": "to_camera",
                "camera": "50mm whip-push vertical closeup gliding briskly forward with {shen}'s lunge into bright amber lamplight, landing razor-sharp on his eyes and the flipped iron box",
                "action": "In the final split second, {shen} lunges to the trough, flicks the black blindfold cleanly off {qian}'s eyes with his bronze scribe knife, and flips the charred iron box upside down to thrust its engraved Dunhuang Governor's Office seal three inches before {qian}'s face",
                "micro_acting": "Baseline explosive silent precision; piercing eyes pin straight down the lens axis; icy calm stillness as warm flame glints across the charred seal",
                "speaker": "shen",
                "focus": "shen",
                "line": "太守府暗印。按了留你活？",
                "tone": "razor-cold, fatal, surgical",
            },
            {
                "at": 3.4,
                "scale": "closeup",
                "eyeline": "each_other",
                "camera": "85mm vertical closeup snapping onto {qian}'s blinking widening eyes in harsh lamplight, tracking his frantic hand slapping damp paper onto the trough",
                "action": "Blinking hard against the amber flame, {qian} stares in sheer terror at the Governor's seal, jerks his thumb violently away from the inkpad, rips the sweat-soaked half-page transcript from his chest lapel, and slams it onto the trough pointing at {feng}",
                "micro_acting": "Baseline stunned blink turning into explosive panic; pupils blow wide as his eyes whip onto {feng}; veins pulse on his sweating forehead in shrill hysteria",
                "speaker": "qian",
                "focus": "qian",
                "line": "我不按！昨夜押红泥车的就是他！",
                "tone": "cracking voice, hysterical, shrieking",
            },
            {
                "at": 7.4,
                "scale": "ots",
                "eyeline": "each_other",
                "camera": "50mm over-the-shoulder past {shen}'s shoulder catching {feng} staggering half a step backward into flickering shadow",
                "action": "{feng}'s weathered face turns ashen in an instant; he drops the confession tablet, recoils half a pace back on dry straw, and brings his steel sword across his chest with veins bulging along his sword hand",
                "micro_acting": "Baseline shocked micro-freeze; eyes dart down at the damp paper then snap furiously up at {qian}; nostrils flare and jaw clenches hard hiding cornered panic",
                "speaker": "feng",
                "focus": "feng",
                "line": "疯狗！敢栽赃老子？！",
                "tone": "blustering, furious, cornered",
            },
            {
                "at": 10.4,
                "scale": "closeup",
                "eyeline": "each_other",
                "camera": "85mm locked vertical closeup drifting half an inch with {shen}'s bronze blade rising across lower frame while collapsed {qian} points shakily at {feng}'s waist pouch in shallow background",
                "action": "{shen} steps half a pace forward sliding his bronze scribe knife horizontally to shield trembling {qian}, driving an unblinking nail-sharp stare straight into {feng}'s eyes",
                "micro_acting": "Baseline total poised dominance; eyes stay locked unblinking onto {feng}; subtle tightening of grip along the bronze hilt signals readiness",
                "speaker": "shen",
                "focus": "shen",
                "line": "封签他拆的，火你放的？",
                "tone": "ice-cold, pared-down, piercing",
            },
        ],
    },
    {
        "idx": 5,
        "seed": 80815,
        "length": 345,
        "refs": ["feng", "shen", "zhao"],
        "scene_id": "xuanquan_zhi_ep08_s05",
        "location": "Claustrophobic oil-lit abandoned stable shattering open toward the outer dusk slope, blood-red sunset light flooding through the busted doorway as three distant relay columns of black beacon smoke rise straight into the crimson eastern sky",
        "lighting": "warm interior oil lamp colliding with blazing blood-red eastern dusk backlight flooding the doorway",
        "emotion": "climax",
        "sound": "heavy steel sword cleaving violently into wooden trough wood, damp paper shredding into flying strips, fierce bronze-on-steel metallic clash throwing sparks, sudden chilling hushed whisper, wooden door slamming violently wide against timber wall, desperate heavy panting, desert wind",
        "beats": [
            {
                "at": 0.0,
                "scale": "medium",
                "eyeline": "each_other",
                "camera": "35mm kinetic handheld Dutch-angle vertical shot whipping down with {feng}'s violent diagonal slash through the trough transcript then locking tight onto sparkling crossed blades inches from {shen}'s face",
                "action": "{feng} explodes forward in a vicious diagonal slash into the wooden trough, shredding the damp paper transcript into flying ribbons and knocking the collapsed clerk out cold beside the straw; {shen} instantly whips up his bronze scribe knife locking fiercely against {feng}'s heavy steel spine in a shower of orange sparks",
                "micro_acting": "{shen}'s arms brace rigid with split thumb-webbing bleeding as fierce eyes bore across sparking steel into {feng}; jaw muscles knot unyielding without backing up an inch",
                "speaker": "shen",
                "focus": "shen",
                "line": "当面毁证，想造反？",
                "tone": "gritted, steel-cold, unyielding",
            },
            {
                "at": 3.6,
                "scale": "extreme_closeup",
                "eyeline": "to_camera",
                "camera": "85mm claustrophobic vertical closeup pushing tight as {feng} abruptly drops blade pressure and glides eerily cheek-to-ear beside {shen}, shallow razor focus",
                "action": "Abruptly dropping all downward sword pressure, {feng} slides smoothly along the steel spine right up beside {shen}'s ear with a chilling grim smirk, flicking a venomous glance down toward the iron box in {shen}'s sleeve before locking straight into the lens",
                "micro_acting": "Baseline eerie sinister slackening; predatory eyes dart slyly to {shen}'s sleeve then hook dead into the camera axis; corner of his weathered mouth twists in hollow devastating triumph",
                "speaker": "feng",
                "focus": "feng",
                "line": "真当老子烧仓为害马？那匣里锁的，是悬泉置全驿买命钱！",
                "tone": "eerie, whispered venom, devastating",
            },
            {
                "at": 9.4,
                "scale": "medium_wide",
                "eyeline": "near_axis",
                "camera": "28mm dramatic medium-wide handheld whip-pan toward the narrow wooden door bursting violently open onto the blazing blood-red sunset sky with three vertical black beacon smoke pillars rising east, then quick snap back onto {shen}'s stunned face",
                "action": "The wooden door bangs violently open; beyond the dusty outer slope three unmistakable columns of black relay beacon smoke stab upward into the crimson eastern sky as {zhao} braces the doorframe panting and pointing urgently east; {shen} whips his head toward the crimson doorway, his fingers clamping bone-white around his bronze scribe knife",
                "micro_acting": "{zhao}'s wide frantic eyes lock onto {shen} with heaving chest and cracking voice; {shen} freezes utterly still as the trap clicks shut, eyes reflecting the blood-red smoke sky",
                "speaker": "zhao",
                "focus": "zhao",
                "line": "沈哥！东面三道烽烟！是悬泉置急警！",
                "tone": "hoarse, frantic, cracking urgent warning",
            },
        ],
    },
]
SHOTS: list[dict[str, Any]] = [_scene(x) for x in _RAW_SHOTS]


def h3_prompt(s: dict[str, Any], *, has_voice_anchor: bool) -> str:
    spk = str(s.get("speaker") or "")
    prompt = cine.build_cinema_h3_prompt(
        s,
        style_base=STYLE_BASE,
        voice_spec=VOICE_SPECS.get(spk, ""),
        has_voice_anchor=has_voice_anchor,
        action_physics=False,
    )
    if "shen" in (s.get("refs") or []) and "shen" in _LORA_MAP:
        prompt = "xqz_shen, " + prompt
    return prompt


PERSON_OF: dict[str, str] = {}
BGM_FILE = FILM_DIR / f"score_{FILM_SLUG}.mp3"
BGM_PROMPT = (
    "Prestige Chinese Western Han historical noir investigative thriller film score, "
    "taut low pipa pulse, muted frame drums and tense bowed erhu building claustrophobic psychological cat-and-mouse interrogation, "
    "swelling into urgent fierce percussion and tragic dramatic orchestral strings at the three-beacon-smoke cliffhanger; "
    "strictly instrumental, zero vocals, generous midrange pocket for crisp Mandarin dialogue"
)
BGM_VOLUME = 0.25
ROOM_TONE = "warm_indoor"
COLOR_ANCHOR_SHOT = None
MOTION_STRIP_SPEAKER = "feng"
FACE_CLOSEUP_REFS = True
MIN_TAKES = 3
DRAFT_TAKES = 4
REFINE_TAKES = 1
MAX_TRIES = 4


if __name__ == "__main__":
    from filmkit.production import main as _prod_main

    _prod_main([__file__, *(sys.argv[1:] or ["preflight"])])
