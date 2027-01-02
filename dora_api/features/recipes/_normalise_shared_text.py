"""Tidy a social caption or an OCR'd page into the shape the parser expects.

``_parse_recipe_from_text`` was built on whole recipe web pages: English
headings alone on their line, amounts first. A Facebook caption, a RedNote
(小红书) note or a photographed page says the same things differently: emoji for
bullets, hashtags, "What you need 👇", ``【食材】``, "鸡蛋 3个". This rewrites those
into the page shape and leaves the parsing to the parser.

Only applied to *compact* text (see ``is_compact``). A pasted web page is
hundreds of lines and has headings of its own, so it goes through untouched.
"""
import re

# The shortest whole-page paste in the corpus is 137 lines; captions and
# photographed recipes sit well under this.
_COMPACT_MAX_LINES = 100


def is_compact(text: str) -> bool:
    return sum(1 for line in text.splitlines() if line.strip()) <= _COMPACT_MAX_LINES


CJK_RE = re.compile(r"[\u3400-\u9fff]")

# ── Decoration ──────────────────────────────────────────────────────────

_KEYCAP_RE = re.compile(r"(\d)\ufe0f?\u20e3\s*[.:]?\s*")
_CIRCLED = {chr(0x2460 + i): f"{i + 1}. " for i in range(20)}  # ① … ⑳
_EMOJI_RE = re.compile(
    "[\U0001f000-\U0001faff\u2600-\u27bf\u2b00-\u2bff\u2190-\u21ff"
    "\u231a-\u23ff\u25aa-\u25ab\u25b6\u25c0\u25fb-\u25fe\ufe0f\u200d\u20e3]+")
_FULL_WIDTH = str.maketrans("０１２３４５６７８９：（）．／～", "0123456789:()./~")
_TRAILING_TAGS_RE = re.compile(r"(?:\s*#[^\s#]+#?)+\s*$")
_URL_RE = re.compile(r"https?://[^\s，。]+", re.I)

# Whole lines the apps add around a post.
_APP_LINE_RE = re.compile(
    r"""^\W*(?:
        see\s+(?:more|less|translation|original) | show\s+more | rate\s+this\s+translation
      | all\s+reactions:? .* | like | reply | share | follow(?:ing)? | comment | save
      | write\s+a\s+comment .* | view\s+(?:more|all)\s+.*comments?
      | link\s+in\s+(?:my\s+)?bio .* | follow\s+(?:me|@).* | (?:save|share)\s+this\s+(?:post|recipe|reel).*
      | .*复制本条信息.* | .*打开【?小红书】?.* | 展开 | 收起 | 关注 | 点赞.*收藏.*
    )\W*$""", re.I | re.VERBOSE)
# RedNote's web share: 【番茄炒蛋 - author | 小红书 - 你的生活指南】
_REDNOTE_TITLE_RE = re.compile(r"【([^】|]+?)(?:\s+-\s+[^】|]*)?\|\s*小红书[^】]*】")

# ── Headings ────────────────────────────────────────────────────────────

_ING_WORDS = (
    r"ingredients?(?:\s+list)?|(?:what\s+)?you(?:\s*['’]?ll|\s+will)?\s+need|"
    r"食材(?:清单)?|用料|材料|配料|原料|准备食材|食材准备|準備材料")
_STEP_WORDS = (
    r"instructions?|directions?|method|steps?|procedure|preparation|"
    r"how\s+to\s+(?:make|cook)(?:\s+(?:it|this))?|"
    r"(?:制作|製作|烹饪|烹飪|具体|详细)?(?:做法|步骤|步驟|方法|过程)(?:步骤)?")
_HEADER_RE = re.compile(
    rf"""^\W*(?:(?P<ing>{_ING_WORDS})|(?P<step>{_STEP_WORDS}))
    \s*(?:\((?P<aside>[^)]*)\)|】|\]|\*|_)*\s*
    (?:$|(?P<colon>[:\-–])\s*(?P<rest>.*)$)""", re.I | re.VERBOSE)
_META_WORD_RE = re.compile(r"(?:prep|cook|total|serves|servings?|makes|yield)\b.*\d", re.I)
_CJK_SERVES_RE = re.compile(r"(\d+)\s*(?:[-~–]\s*\d+\s*)?(?:人份|人食|人量)")
_CJK_TIME_LABELS = (
    (re.compile(r"^\W*(?:准备|準備|备菜)时?間?(?:时间|時間)?\s*:?\s*(?=\d)"), "Prep time: "),
    (re.compile(r"^\W*(?:烹饪|烹飪|烹调|制作|製作)(?:时间|時間)\s*:?\s*(?=\d)"), "Cook time: "),
    (re.compile(r"^\W*(?:总|總|全部)?(?:时间|時間|用时|耗时)\s*:?\s*(?=\d)"), "Total time: "),
)

# ── Chinese amounts ─────────────────────────────────────────────────────

_CJK_NUMBERS = {"半": "0.5", "一": "1", "二": "2", "两": "2", "兩": "2", "三": "3", "四": "4",
                "五": "5", "六": "6", "七": "7", "八": "8", "九": "9", "十": "10"}
# Measure word → (the parser's unit, multiplier).
_CJK_UNITS = {
    "克": ("g", 1), "g": ("g", 1), "千克": ("kg", 1), "公斤": ("kg", 1), "kg": ("kg", 1),
    "斤": ("g", 500), "两": ("g", 50), "兩": ("g", 50),
    "毫升": ("ml", 1), "ml": ("ml", 1), "升": ("l", 1),
    "大勺": ("tbsp", 1), "汤匙": ("tbsp", 1), "湯匙": ("tbsp", 1), "大匙": ("tbsp", 1),
    "汤勺": ("tbsp", 1), "勺": ("tbsp", 1), "匙": ("tbsp", 1),
    "小勺": ("tsp", 1), "茶匙": ("tsp", 1), "小匙": ("tsp", 1),
    "杯": ("cup", 1), "瓣": ("cloves", 1), "片": ("slices", 1),
}
# Plain counters: "3个" is just three.
_CJK_COUNTERS = "个個颗顆只隻根条條棵枚粒朵头頭"
# Counters that say something ("one bunch", "one box"), kept beside the name.
_CJK_PACKS = "把块塊盒包罐袋瓶张張份段节節"
_UNIT_ALT = "|".join(sorted(_CJK_UNITS, key=len, reverse=True))
_NUM = rf"\d+(?:\.\d+)?(?:\s*/\s*\d+)?|[{''.join(_CJK_NUMBERS)}]"
_AMOUNT = (rf"(?P<num>{_NUM})(?:\s*[-~–到至]\s*(?P<num_max>{_NUM}))?\s*"
           rf"(?:(?P<unit>{_UNIT_ALT})|(?P<count>[{_CJK_COUNTERS}{_CJK_PACKS}]))?")
_NAME_THEN_AMOUNT_RE = re.compile(rf"^(?P<name>.*?[^\s:]) ?\s*:?\s*{_AMOUNT}(?P<tail>\s*\(.*\))?$", re.I)
_AMOUNT_THEN_NAME_RE = re.compile(rf"^{_AMOUNT}\s*(?P<name>[^\d\s].*?)(?P<tail>)$", re.I)


# A comma inside a number ("1,000 g") doesn't separate anything.
_LIST_COMMA = r"(?:(?<!\d),|,(?!\d))"


def normalise_shared_text(text: str) -> str:
    """The caption or page, rewritten line by line into the parser's shape."""
    title = _REDNOTE_TITLE_RE.search(text)
    out: list[str] = [title.group(1).strip()] if title else []
    if title:
        text = text.replace(title.group(0), "")
    section: str | None = None
    for raw in text.splitlines():
        line = _undecorate(raw)
        if not line:
            out.append("")
            continue
        if _APP_LINE_RE.match(line):
            continue
        header = _HEADER_RE.match(line)
        if header:
            section = "ingredients" if header.group("ing") else "steps"
            aside, rest = header.group("aside") or "", (header.group("rest") or "").strip()
            serves = re.search(r"\d+", aside) if re.search(r"serve|make|人", aside, re.I) else None
            if serves:
                out.append(f"Serves {serves.group(0)}")
            out.append("Ingredients" if section == "ingredients" else "Method")
            if rest and section == "ingredients":
                out.extend(_ingredient_lines(rest, inline=True))
            elif rest:
                out.append(rest)
            continue
        meta = _meta_line(line)
        if meta == line and section == "ingredients" and not re.match(r"^\d+[.)、]\s*\D", line):
            out.extend(_ingredient_lines(line))
        elif section == "steps":
            # "1 Heat the oven": cookbooks often number steps without a dot.
            out.append(re.sub(r"^(\d{1,2})\s*(?=[A-Z][a-z]+\s)", r"\1. ", meta))
        else:
            out.append(meta)
    return "\n".join(out)


def _undecorate(raw: str) -> str:
    line = raw.translate(_FULL_WIDTH)
    line = _KEYCAP_RE.sub(r"\1. ", line)
    for glyph, number in _CIRCLED.items():
        line = line.replace(glyph, number)
    line = _URL_RE.sub("", line)
    line = _EMOJI_RE.sub(" ", line)
    line = _TRAILING_TAGS_RE.sub("", line)
    # Markdown emphasis and headings, as pasted from some apps.
    line = re.sub(r"\*\*|__|^\s*#+\s+", "", line)
    # "1、切菜" and "第一步：切菜" number a step.
    line = re.sub(r"^\s*(\d+)、\s*", r"\1. ", line)
    line = re.sub(r"^\s*(?:第[一二三四五六七八九十\d]+步|step\s+\d+)\s*[:.]\s*", "", line, flags=re.I)
    return re.sub(r"[ \t]{2,}", " ", line).strip()


def _meta_line(line: str) -> str:
    if not CJK_RE.search(line):
        # "SERVES 4 | PREP 15 MINS | COOK 1 HR" is three facts on one line.
        parts = [p.strip() for p in re.split(r"\s*[|•·]\s*", line)]
        if len(parts) > 1 and any(_META_WORD_RE.match(p) for p in parts):
            return "\n".join(p for p in parts if p)
        return line
    for label, replacement in _CJK_TIME_LABELS:
        if label.match(line):
            value = label.sub("", line)
            return replacement + re.sub(r"小时|小時", " hours ", re.sub(r"分钟|分鐘|分", " minutes ", value))
    serves = _CJK_SERVES_RE.search(line)
    if serves and len(line) <= 16:
        return f"Serves {serves.group(1)}"
    return line


def _ingredient_lines(line: str, *, inline: bool = False) -> list[str]:
    if CJK_RE.search(line):
        parts = [p.strip() for p in re.split(rf"[、，；;]|{_LIST_COMMA}", line) if p.strip()]
        # "番茄 2个(切块，去皮)" is one ingredient with a comma in its note.
        if "(" in line or any(len(p) > 16 for p in parts):
            parts = [line]
        return [_amount_first(p) for p in parts]
    if inline:
        # A comma before a number starts the next ingredient; "1 onion,
        # chopped" keeps its comma. With no numbers at all, every comma counts.
        splitter = (rf"\s*(?:{_LIST_COMMA}|;)\s*(?=[\d½¼¾⅓⅔⅛⅜⅝⅞])"
                    if re.search(r"[\d½¼¾⅓⅔⅛⅜⅝⅞]", line) else r"\s*[,;]\s*")
        return [p.strip() for p in re.split(splitter, line) if p.strip()]
    return [line]


def _amount_first(line: str) -> str:
    """"鸡蛋 3个" → "3 鸡蛋"; "盐 1小勺" → "1 tsp 盐". Left alone when there is no
    amount to move ("葱花 适量")."""
    text = re.sub(r"^[\-•*·\s]+", "", line)
    # Amount last is tried first: "五花肉500克" opens with a numeral that is
    # part of the name.
    match = _NAME_THEN_AMOUNT_RE.match(text) or _AMOUNT_THEN_NAME_RE.match(text)
    if not match:
        return text
    name, unit, count = match.group("name").strip(), match.group("unit"), match.group("count")
    # A numeral inside a name ("五花肉", "三文鱼") is not an amount unless a
    # measure word follows it.
    if match.group("num") in _CJK_NUMBERS and not (unit or count):
        return text
    unit_name, factor = _CJK_UNITS[unit.lower()] if unit else ("", 1)
    amount = _scaled(match.group("num"), factor)
    if match.group("num_max"):
        amount += "-" + _scaled(match.group("num_max"), factor)
    if count and count in _CJK_PACKS:
        name += f" ({count})"
    return " ".join(p for p in (amount, unit_name, name + (match.group("tail") or "")) if p)


def _scaled(number: str, factor: int) -> str:
    number = _CJK_NUMBERS.get(number, number).replace(" ", "")
    if factor == 1:
        return number
    if "/" in number:
        top, bottom = number.split("/")
        return f"{float(top) / float(bottom) * factor:g}" if float(bottom) else number
    return f"{float(number) * factor:g}"
