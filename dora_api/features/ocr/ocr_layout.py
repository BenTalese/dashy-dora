"""Turn the engine's loose text boxes into the page's reading order.

The engine returns one box per printed line fragment, in no useful order for a
recipe: a cookbook spread puts ingredients in one column and the method in the
next, and reading straight across would shuffle them together. This works out
the columns, puts fragments of one printed line back together, and joins a
sentence that wrapped onto the next line, so the text can go through the same
parser as a pasted recipe.

Pure geometry over plain tuples: no engine import, so it is testable without
the optional OCR package.
"""
import math
import re
from dataclasses import dataclass
from statistics import median


@dataclass(frozen=True, slots=True)
class TextBox:
    text: str
    left: float
    top: float
    right: float
    bottom: float

    @property
    def height(self) -> float:
        return self.bottom - self.top

    @property
    def middle(self) -> float:
        return (self.top + self.bottom) / 2


# Fewer lines than this on either side is a stray fragment, not a column.
_MIN_COLUMN_LINES = 3

_CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff]")
# "200g", "1/2 cup", "3个", "适量": the amount column of an ingredient table.
_AMOUNT_ONLY_RE = re.compile(r"^(?:[\d½¼¾⅓⅔⅛⅜⅝⅞].{0,11}|适量|適量|少许|少許|半.{1,3})$")
# Starts something new: a number, a bullet, or a heading that ends in a colon.
_NEW_ITEM_RE = re.compile(r"^\s*(?:[\d½¼¾⅓⅔⅛⅜⅝⅞]|[-•*·▢✓✔#]|step\b|第.步)", re.I)
_HEADING_RE = re.compile(
    r"^\W*(?:ingredients?|method|directions?|instructions?|steps?|preparation|notes?|"
    r"食材|用料|材料|配料|原料|调料|調料|做法|步骤|步驟)\W*$", re.I)
# "4 garlic cloves, bashed": an ingredient row, as opposed to "4 Heat the oven".
_AMOUNT_ROW_RE = re.compile(r"^[\d½¼¾⅓⅔⅛⅜⅝⅞][\d\s./½¼¾⅓⅔⅛⅜⅝⅞–-]*[a-z]")
# An ingredient row that stops mid-phrase.
_UNFINISHED_RE = re.compile(r"(?:[,(&]|\b(?:and|or|into|in|with|of|for|to|plus|the|a|\w+ly))$", re.I)
# Fragments that sat apart on one printed line.
_FRAGMENT_GAP = "  "
_SENTENCE_END = tuple(".!?:。！？：；")


def boxes_from_quads(quads, texts) -> list[TextBox]:
    """Engine quads (four [x, y] corners from the top left) to upright boxes,
    with the photo's overall tilt taken out first. A page shot three degrees
    off square drifts by more than a line height across its width, which would
    otherwise pair the left of one line with the right of the next."""
    lines = [([(float(x), float(y)) for x, y in quad], text.strip())
             for quad, text in zip(quads, texts) if text.strip()]
    if not lines:
        return []
    # Long lines give the steadiest angle.
    widest = sorted(lines, key=lambda q: q[0][0][0] - q[0][1][0])[:max(3, len(lines) // 2)]
    angle = median(math.atan2(q[1][1] - q[0][1], q[1][0] - q[0][0]) for q, _ in widest)
    cos, sin = math.cos(-angle), math.sin(-angle)
    boxes = []
    for quad, text in lines:
        points = [(x * cos - y * sin, x * sin + y * cos) for x, y in quad]
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        boxes.append(TextBox(text, min(xs), min(ys), max(xs), max(ys)))
    return boxes


def text_from_boxes(boxes: list[TextBox]) -> str:
    """The page as text, columns read one after the other."""
    if not boxes:
        return ""
    return "\n".join(line for block in _blocks(boxes) for line in _block_lines(block))


# ── Columns ─────────────────────────────────────────────────────────────


def _blocks(boxes: list[TextBox]) -> list[list[TextBox]]:
    """Split into blocks in reading order. Tries a column split first; when a
    title or a photo caption spans the columns, peels off the band above or
    below them and tries again."""
    columns = _split_columns(boxes)
    if columns:
        return [block for column in columns for block in _blocks(column)]
    ordered = sorted(boxes, key=lambda b: b.top)
    for i in range(1, len(ordered)):
        above, below = ordered[:i], ordered[i:]
        if max(b.bottom for b in above) > below[0].middle:
            continue  # the cut would run through a line of text
        if len(below) >= 2 * _MIN_COLUMN_LINES and _split_columns(below):
            return [above, *_blocks(below)]
        if len(above) >= 2 * _MIN_COLUMN_LINES and _split_columns(above):
            return [*_blocks(above), *_blocks(below)]
    return [boxes]


def _split_columns(boxes: list[TextBox]) -> tuple[list[TextBox], list[TextBox]] | None:
    """Left and right of the widest clear gutter, or None when there isn't one."""
    if len(boxes) < 2 * _MIN_COLUMN_LINES:
        return None
    gutter = median(b.height for b in boxes)
    best: tuple[float, float] | None = None
    reach = -math.inf
    for box in sorted(boxes, key=lambda b: b.left):
        gap = box.left - reach
        if reach > -math.inf and gap >= gutter and (best is None or gap > best[0]):
            best = (gap, reach + gap / 2)
        reach = max(reach, box.right)
    if best is None:
        return None
    left = [b for b in boxes if b.right <= best[1]]
    right = [b for b in boxes if b.left >= best[1]]
    if min(len(left), len(right)) < _MIN_COLUMN_LINES:
        return None
    # A table of names and amounts is read across, not down.
    if _mostly_amounts(left) or _mostly_amounts(right):
        return None
    return left, right


def _mostly_amounts(boxes: list[TextBox]) -> bool:
    hits = sum(1 for b in boxes if _AMOUNT_ONLY_RE.match(b.text))
    return hits * 2 > len(boxes)


# ── Lines ───────────────────────────────────────────────────────────────


def _block_lines(boxes: list[TextBox]) -> list[str]:
    rows = _rows(boxes)
    edge = max(row.right for row in rows)
    out: list[str] = []
    previous: TextBox | None = None
    for row in rows:
        if previous is not None and _continues(previous, row, edge, started_as=out[-1]):
            glue = "" if _CJK_RE.search(previous.text[-1]) or _CJK_RE.match(row.text) else " "
            # A word hyphenated across the break.
            if re.search(r"[a-z]-$", out[-1]) and row.text[0].islower():
                out[-1] = out[-1][:-1] + row.text
            else:
                out[-1] += glue + row.text
        else:
            if previous is not None and row.top - previous.bottom > previous.height:
                out.append("")
            out.append(row.text)
        previous = row
    return out


def _rows(boxes: list[TextBox]) -> list[TextBox]:
    """Fragments that share a printed line, joined left to right."""
    rows: list[list[TextBox]] = []
    for box in sorted(boxes, key=lambda b: b.middle):
        if rows:
            line = median(b.middle for b in rows[-1])
            if abs(box.middle - line) < 0.5 * min(box.height, rows[-1][0].height):
                rows[-1].append(box)
                continue
        rows.append([box])
    out = []
    for row in rows:
        row.sort(key=lambda b: b.left)
        out.append(TextBox(
            _FRAGMENT_GAP.join(b.text for b in row),
            min(b.left for b in row), min(b.top for b in row),
            max(b.right for b in row), max(b.bottom for b in row),
        ))
    return out


def _continues(previous: TextBox, row: TextBox, edge: float, *, started_as: str) -> bool:
    """Did `previous` wrap onto `row`? It did if the next word wouldn't have
    fitted before the block's right edge, and nothing says `row` is new."""
    if _HEADING_RE.match(previous.text) or _HEADING_RE.match(row.text):
        return False
    if _NEW_ITEM_RE.match(row.text) or row.top - previous.bottom > previous.height:
        return False
    if _FRAGMENT_GAP in previous.text or _FRAGMENT_GAP in row.text:
        return False  # a row of a table
    # Where a list's column ends is a guess, and gluing two ingredients
    # together is worse than leaving a stray word on its own line.
    if (_AMOUNT_ROW_RE.match(started_as) and len(started_as) < 60
            and not _UNFINISHED_RE.search(previous.text)):
        return False
    if not _CJK_RE.search(row.text) and not row.text[0].islower():
        # A capital mid-sentence is rare; a capital after a full stop is the
        # same paragraph only when that paragraph is prose, not a list row.
        if not previous.text.endswith(_SENTENCE_END) or len(started_as) < 40:
            return False
    char = (row.right - row.left) / max(len(row.text), 1)
    first_word = 1 if _CJK_RE.match(row.text) else len(row.text.split()[0]) + 1
    return previous.right + first_word * char > edge - char
