"""Shared food-name text handling.

Several consumers need the *same* notion of "these two words are the same
word": `recipe_rollup` matching a recipe's "3 cloves" against a dataset
portion's "clove", `suggestions` matching a stock item's "Bananas" against a
catalogue's "Banana, raw", the food picker, and the recipe importer matching
"2 onions" to the pantry. It lives here once so they can't disagree (R-002).
"""

# Deliberately tiny. These are the words that carry no identifying information
# in a food name, so counting them would let "Beans, of the garden" look like a
# better match for "beans" than "Beans, snap, raw". Anything with actual
# culinary meaning ("raw", "fresh", "dried") is NOT here — those distinguish
# real dataset rows from each other and must keep scoring.
STOPWORDS = frozenset({"a", "an", "the", "of", "and", "or", "with", "in"})


# Plurals the endings below get wrong.
_IRREGULAR_SINGULARS = {
    "leaves": "leaf", "loaves": "loaf", "halves": "half", "calves": "calf",
    "knives": "knife",
    "chillies": "chilli", "chilies": "chili",
    "cookies": "cookie", "brownies": "brownie", "smoothies": "smoothie",
    "veggies": "veggie", "pies": "pie",
    "quiches": "quiche", "brioches": "brioche",
}
_IRREGULAR_PLURALS = {one: many for many, one in _IRREGULAR_SINGULARS.items()}


def singular(word: str) -> str:
    """Crude de-pluralisation, applied to both sides of a match so recipe
    wording ("3 cloves") meets dataset wording ("clove"). Words shorter than
    four letters are left alone: stripping the s off "oz" or "cos" changes
    what they mean."""
    if word in _IRREGULAR_SINGULARS:
        return _IRREGULAR_SINGULARS[word]
    if len(word) <= 3 or not word.endswith("s") or word.endswith("ss"):
        return word
    if word.endswith("ies"):
        return word[:-3] + "y"
    if word.endswith(("oes", "xes", "sses", "zzes", "ches", "shes")):
        return word[:-2]
    return word[:-1]


def plural(word: str) -> str:
    """The plural of an already singular word."""
    if word in _IRREGULAR_PLURALS:
        return _IRREGULAR_PLURALS[word]
    if word.endswith("y") and word[-2:-1] not in ("", *"aeiou"):
        return word[:-1] + "ies"
    if word.endswith(("o", "x", "ss", "zz", "ch", "sh")):
        return word + "es"
    return word + "s"


def search_spellings(text: str) -> list[str]:
    """What to look for so that either number of the last word is found:
    "strawberry" → itself and "strawberries". A plural that only adds letters
    is already found by its singular, so "bananas" → "banana" alone."""
    text = " ".join((text or "").lower().split())
    head, _, last = text.rpartition(" ")
    prefix = f"{head} " if head else ""
    one = singular(last)
    many = plural(one)
    spellings = [prefix + one]
    if not many.startswith(one):
        spellings.append(prefix + many)
    return spellings


def tokens(text: str) -> set[str]:
    """A food name reduced to its comparable words.

    Non-letters become separators, because catalogue names are punctuation-
    heavy ("Chicken, broilers or fryers, breast") and stock-item names are not
    ("chicken breast"). Digits go the same way: "Milk 2%" and "Milk, 2% fat"
    should meet on `milk`, and a stray number is never what makes two foods the
    same thing.
    """
    cleaned = "".join(c if c.isalpha() else " " for c in (text or "").lower())
    return {
        singular(word) for word in cleaned.split()
        if word and word not in STOPWORDS
    }


def normalised(text: str) -> str:
    """The whole name as one comparable string — used only for the exact-match
    case, where word order still matters."""
    cleaned = "".join(c if c.isalpha() else " " for c in (text or "").lower())
    return " ".join(singular(word) for word in cleaned.split() if word)
