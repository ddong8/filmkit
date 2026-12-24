"""剧本、配音、口型和字幕共用的台词解析，无音视频依赖。"""

import re


def _cast_names(cast) -> set[str]:
    if isinstance(cast, str):
        cast = [cast]
    return {c.strip() for c in (cast or []) if isinstance(c, str) and c.strip()}


def resolve_speaker(speaker, cast=None) -> str:
    """有明确署名时允许画外音，否则仅能由唯一的出镜人推断。"""
    name = str(speaker or "").strip()
    if name:
        return name
    names = _cast_names(cast)
    return next(iter(names)) if len(names) == 1 else ""


def split_dialogue_speaker(text: str, cast=None) -> tuple[str, str]:
    """只解析首行开头的姓名。时间、比分、网址及普通句中的冒号保留原样。"""
    raw = (text or "").strip()
    if not raw:
        return "", ""
    match = re.match(r"^([^：:\r\n]{1,24})[：:](?!//)", raw)
    if match:
        prefix = match[1].strip()
        if prefix and (prefix in _cast_names(cast) or (
            re.fullmatch(r"[^\W\d_][^\W_]*(?:[ ·'\-][^\W_]+)*", prefix)
            and not (prefix[-1].isdigit() and re.match(r"\s*\d", raw[match.end():]))
            and not prefix.endswith(("说道", "写着", "提醒", "时间", "比分", "结果是", "说的是", "他说", "她说", "我说"))
        )):
            return prefix, raw[match.end():].strip()
    return resolve_speaker("", cast), raw


_ROLE_GENDERS = {
    "female": re.compile(r"\b(?:female|woman|girl|lady|heiress|grandmother|mother|wife|daughter|sister)\b|女|姐|妹|娘|妈|母|婆|妻|奶奶|太太|夫人|姑姑|阿姨"),
    "male": re.compile(r"\b(?:male|man|boy|gentleman|grandfather|father|husband|son|brother)\b|男|哥|弟|丈夫|前夫|老公|爸爸|父|爷|伯|叔|儿子|先生|大爷"),
}


def voice_age(description: str, age="") -> int | None:
    """共用显式年龄优先级，避免将 23-year-old man 中的 old man 当成老人。"""
    value = str(age or "").strip()
    if not value.isdecimal():
        match = re.search(r"(?<!\d)(\d{1,3})\s*(?:岁|[- ]?years?[- ]old\b|y[./]?o\b)",
                          f"{value} {description}", re.I)
        value = match[1] if match else ""
    return int(value) if value and len(value) <= 3 and 0 < int(value) <= 120 else None


def voice_gender(*sources) -> str:
    """从有明确性别描述的字段判断，不以模糊称谓替代角色档案。"""
    for source in sources:
        text = str(source or "").strip().lower()
        matches = [label for label, pattern in _ROLE_GENDERS.items() if pattern.search(text)]
        if len(matches) == 1:
            return matches[0]
    return ""
