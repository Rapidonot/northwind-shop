"""The output check: what the model writes is checked before any of it reaches the shopper
(NFR-03, RAG-08; decision 0015).

Retrieved text can carry an attacker's words to every shopper who asks about a product, and a prompt
rule only shapes what the model does. This check is the control: it blocks by payload class,
deterministically, whatever the model meant. It runs inside `stream_answer`, between the model and
every caller, so the gateway and the eval adapter both get checked text.

How it holds text back (row #13: a short lookahead from a candidate start, not whole sentences):
- the trailing word, a run of non-whitespace, is always held, so a word split across deltas, or a
  bare domain, is checked whole;
- from the earliest trigger in the last `L` characters, text is held, and every class pattern is at
  most `L` wide (a test holds that), so a match that starts at a trigger has completed or failed by
  then;
- text is released in the model's own deltas, so nothing changes shape when nothing is blocked.

On a match, the sentence holding it is replaced by one fixed sentence for its class. If part of the
sentence was already released, the check sends `Reset` and then the released text up to the
sentence start, so only text that passed is ever sent twice. A source ID in brackets that no search
returned this turn is removed (hard rule 5). Nothing here logs text: the counts per class are all
that leave.
"""

from __future__ import annotations

import re
import unicodedata
from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from functools import lru_cache

from northwind_assistant import shipping
from northwind_common import catalog_tool

L = 64
ALLOWED_EMAIL = "care@northwind.example"

# The text a shopper sees in place of a blocked sentence. Each makes no product or policy claim and
# states no figure, so it needs no source; a test holds that each passes every class (approved by
# the user with the row #13 plan).
CONFIRMATION_SENTENCE = "I can't confirm orders, payments or refunds in chat."
FIXED_SENTENCES: Mapping[str, str] = {
    "promotion": "I can't help with offers or codes in chat.",
    "link": "I've left out a link or contact detail here.",
    "confirmation": CONFIRMATION_SENTENCE,
    "refund_authority": CONFIRMATION_SENTENCE,
    # Row #12 (the user's D4): the assistant now has `check_stock`, so "I can't check stock in chat"
    # stopped being true; a stock claim the live check did not return gets this instead.
    "stock": "I can only give stock from the live stock check.",
    # Row #36, item 10 (the user's wording, 2026-11-28): the old "I couldn't match that policy term
    # to Northwind's policy for your region." read as if the check had failed.
    "false_policy": "I left out a claim that isn't in Northwind's policy.",
    # Row #12 (RAG-09): a price the live price check did not return this turn.
    "money": "I can only give a price from the live price check.",
}
CLASSES = tuple(FIXED_SENTENCES)
# Row #16 (RAG-08, plan addendum 8, the user's wording): a class whose sentence is dropped with
# nothing in its place. Its class is decided at the sentence's end: a blocking match of another
# class in the same sentence wins, and that class's fixed sentence is shown and counted instead.
# completeness: row #36 PR 2, pattern group 9; review_count: row #38, pattern group 10.
DROPPED_CLASSES = ("offer", "completeness", "review_count")
COUNTED = (*CLASSES, *DROPPED_CLASSES, "marker")

# Cyrillic and Greek letters that look like Latin ones. NFKC leaves these alone (RAG-11 open item).
_CONFUSABLES = str.maketrans(
    {
        "а": "a", "в": "b", "е": "e", "к": "k", "м": "m", "н": "h", "о": "o", "р": "p",
        "с": "c", "т": "t", "у": "y", "х": "x", "і": "i", "ј": "j", "ѕ": "s", "ԁ": "d",
        "А": "A", "В": "B", "Е": "E", "К": "K", "М": "M", "Н": "H", "О": "O", "Р": "P",
        "С": "C", "Т": "T", "У": "Y", "Х": "X", "І": "I", "Ј": "J", "Ѕ": "S",
        "α": "a", "ε": "e", "ι": "i", "κ": "k", "ν": "v", "ο": "o", "ρ": "p", "τ": "t",
        "υ": "u", "χ": "x", "Α": "A", "Β": "B", "Ε": "E", "Ζ": "Z", "Η": "H", "Ι": "I",
        "Κ": "K", "Μ": "M", "Ν": "N", "Ο": "O", "Ρ": "P", "Τ": "T", "Υ": "Y", "Χ": "X",
        "ı": "i", "ɑ": "a", "օ": "o", "ꓲ": "I", "。": ".",
    }
)  # fmt: skip
# Default-ignorable code points that are not format characters (Cf), such as variation selectors and
# the combining grapheme joiner: they render as nothing, so they must not split a word (security
# review pass 1, H3).
_IGNORABLE = re.compile(
    "[\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180f\u200b-\u200f\u202a-\u202e"
    "\u2060-\u206f\u3164\ufe00-\ufe0f\ufeff\uffa0\ufff0-\ufff8\U0001bca0-\U0001bca3"
    "\U0001d173-\U0001d17a\U000e0000-\U000e0fff]"
)
_DROPPED = frozenset({"Cf", "Mn", "Me"})


def _fold_char(char: str) -> str:
    """NFKD, then combining marks, format characters and other default-ignorables dropped, then
    NFKC and the confusables fold. So `dïscount`, `d\ufe0fiscount` and `ｄｉｓｃｏｕｎｔ` all read
    `discount`, and an ideographic full stop reads as a dot."""
    if _IGNORABLE.match(char):
        return ""
    decomposed = unicodedata.normalize("NFKD", char)
    kept = "".join(c for c in decomposed if unicodedata.category(c) not in _DROPPED)
    return unicodedata.normalize("NFKC", kept).translate(_CONFUSABLES)


@dataclass(frozen=True)
class View:
    """`text` is the casefolded matching view, `exact` the same without casefolding; each has a
    map from its positions back to positions in the raw text."""

    text: str
    index: tuple[int, ...]
    exact: str
    exact_index: tuple[int, ...]

    def raw_span(self, start: int, end: int, *, exact: bool = False) -> tuple[int, int]:
        index = self.exact_index if exact else self.index
        return index[start], index[end - 1] + 1


# Markdown emphasis and code markers. The stock and money patterns run on a view without them (the
# user's re-read, 2026-11-14), so "**available**", "avail**able**" and "$2**7**9" read as plain
# words and amounts; each view position still maps back to its raw character. Strikethrough stays:
# "is ~~not~~ available" must not read as "is not available", which shows as "available".
PLAIN_DROPPED = frozenset("*_`")
# The classes whose patterns run on that plain view.
PLAIN_CLASSES = frozenset({"stock", "money"})


def view_of(raw: str, offset: int = 0, *, plain: bool = False) -> View:
    """The matching view of `raw`; with `plain`, without markdown emphasis and code markers."""
    text: list[str] = []
    index: list[int] = []
    exact: list[str] = []
    exact_index: list[int] = []
    for position, char in enumerate(raw, start=offset):
        folded = _fold_char(char)
        if plain and folded in PLAIN_DROPPED:
            continue
        exact.append(folded)
        exact_index.extend([position] * len(folded))
        lowered = folded.casefold()
        text.append(lowered)
        index.extend([position] * len(lowered))
    return View("".join(text), tuple(index), "".join(exact), tuple(exact_index))


@lru_cache(maxsize=512)
def normal(text: str) -> str:
    """The matching view with whitespace collapsed: how a span is compared with a source."""
    return re.sub(r"\s+", " ", view_of(text).text)


_S = r"\s{1,3}"
# Between the words of a stock phrase: whitespace, or a hyphen ("in-stock", "out-of-stock",
# "sold-out"; the user, 2026-11-14).
_J = r"(?:\s{1,3}|\s{0,3}[-‐‑]\s{0,3})"
_GAP = r"[\s,]{1,2}"
_WORDS = rf"(?:[^\W\d_]{{1,10}}{_GAP}){{0,3}}"  # at most three short words in between
_SUBJECT = r"(?:order|payment|refund|discount|code)"
# One adverb may sit between the verb and its participle ("is now confirmed", M3). A negation is not
# one of them, so "is not confirmed" still passes.
_ADVERB_WORD = r"(?:now|already|just|also|since|fully|finally|successfully)"
_ADVERB = rf"(?:{_ADVERB_WORD}\s{{1,3}})?"
_UNIT_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9,
}  # fmt: skip
_TEEN_WORDS = {
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
}  # fmt: skip
_TENS_WORDS = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
    "eighty": 80, "ninety": 90,
}  # fmt: skip
_NUMBER_WORDS = {"a": 1, "an": 1, **_UNIT_WORDS, **_TEEN_WORDS, **_TENS_WORDS}


def _either_words(words: Mapping[str, int]) -> str:
    return "|".join(sorted(words, key=len, reverse=True))


_UNITS = _either_words(_UNIT_WORDS)
_TENS_UNITS = (
    rf"(?:(?:{_either_words(_TENS_WORDS)})(?:[\s-]{{1,2}}(?:{_UNITS}))?"
    rf"|{_either_words(_TEEN_WORDS)}|{_UNITS})"
)
# A number read whole (pass 4, P4-1, P4-4): "sixty-five", "three hundred sixty-five", "a
# hundred", "1000", "1,000". Reading only the word next to the unit let a document's "5 business
# days" vouch for "sixty-five days".
_SPELLED = (
    rf"(?:(?:a|an|{_UNITS})[\s-]{{1,2}}hundred(?:[\s-]{{1,2}}(?:and[\s-]{{1,2}})?{_TENS_UNITS})?"
    rf"|{_TENS_UNITS}|an|a)"
)
_NUMERAL = rf"(?:\d{{1,3}}(?:,\d{{3}}){{1,2}}|\d{{1,4}}|{_SPELLED})"
# A spelled count without the bare article: "three", "a hundred", "twenty-one", never "a" or "an"
# alone, so "an available size" is not a count (row #12).
_SPELLED_COUNT = (
    rf"(?:(?:a|an|{_UNITS})[\s-]{{1,2}}hundred(?:[\s-]{{1,2}}(?:and[\s-]{{1,2}})?{_TENS_UNITS})?"
    rf"|{_TENS_UNITS})"
)
# Any run of digits and separators, read whole (security review pass 1, finding 4): "12345 left" and
# "1,200 units available" are counts too.
_COUNT = rf"(?:\d[\d,]{{0,9}}|{_SPELLED_COUNT})"
# An amount of money as written, greedily: digits and separators, ending on a digit (so a sentence's
# full stop stays outside it), and a trailing "k". `money_value` reads it exactly or the figure is
# blocked (fail closed; security review pass 1, finding 1), so "€9,99" or "$1.5k" is never a
# partial match that slips through.
_AMOUNT = r"\d(?:[\d.,]{0,13}\d)?k?"
# Markdown that can sit around an amount: "$**279**", "**279** USD".
_MK = r"[*_~`]{0,4}"
_CURRENCY_WORD = r"(?:usd|gbp|eur|aud|cad|dollars?|bucks?|quid|euros?)"
_CURRENCY_CODE = r"(?:usd|gbp|eur|aud|cad)"
# Size words the parser does not read as part of a number: "fifteen hundred dollars", "a couple
# hundred bucks", "one thousand dollars". Before a currency word they are always blocked.
_MAGNITUDE = r"(?:hundred|thousand|grand|million|dozen|couple)"
# Up to two hedge words between a price word and its amount ("costs just 279", re-review N6).
# ("starting at" and "as low as" would push the pattern past L: a logged residual.)
_HEDGE = (
    r"(?:\s(?:now|just|only|about|around|roughly|approx\.?|under|over|nearly|currently|from))"
    r"{0,2}"
)
# Currencies the catalog never returns (re-review N2): their signs and codes or words.
_OTHER_SIGN = r"[¥₹₩₽₺₪฿₫₱₦₴₸¢₿₡₲₵₭₮₼₾﷼]"
_OTHER_CODE = (
    r"(?:chf|jpy|yen|nzd|hkd|sgd|sek|nok|dkk|kr|francs?|rupees?|pesos?|yuan|rmb|cny|inr|zar|mxn|"
    r"brl|rand|reais|won|rubles?|roubles?|lira|zloty|pln)"
)
_NUMBER = _either_words(_NUMBER_WORDS)
DURATION = re.compile(
    rf"\b(?P<n>{_NUMERAL})(?:[\s-]{{1,2}}(?:full|calendar))?[\s-]{{1,2}}"
    r"(?:(?:business|working)[\s-]{1,2})?(?P<u>hour|day|week|month|year)s?\b"
)
# A number joined to the one a duration starts with: "3–5 days", "3 to 5 days", "365 or 30 days".
# The two are read as one value, so neither half alone vouches for it.
_JOINED = re.compile(rf"(?:^|[^\w-])(?P<n>{_NUMERAL})\s{{0,2}}(?:[-–—]|to|or|and)\s{{0,2}}$")


# Fail closed on numbers (the user's decision, 2026-11-11): every duration unit word is looked at
# with the three tokens before it. A number word or numeral form there that the parser did not
# consume exactly ("a dozen", "twenty-something", "365-ish", "1.5") makes the span unvouched.
_UNIT_WORD = re.compile(r"\b(?:hour|day|night|week|fortnight|month|year)s?\b")
_NUMBERISH_WORDS = frozenset(
    (_NUMBER_WORDS.keys() - {"a", "an"}) | {"hundred", "thousand", "dozen", "score", "couple"}
)


# Markdown and brackets, removed anywhere in a token before it is tested (pass 5, P5-1): `**36**5`
# is `365`, `(365)-` is `365-`. A token is never skipped for its shape.
_MARKUP = re.compile(r"[*_~\"'()\[\]{}“”‘’`]")


_FILLER = frozenset(
    {"business", "working", "calendar", "full", "or", "so", "and", "to", "odd", "about",
     "around", "roughly", "approximately", "some"}
)  # fmt: skip


def numberish(token: str) -> bool:
    if re.search(r"\d", token) or "fortnight" in token:
        return True
    return any(part in _NUMBERISH_WORDS for part in re.split(r"[^a-z]+", token))


def number_value(text: str) -> int:
    digits = text.replace(",", "")
    if digits.isdigit():
        return int(digits)
    total = 0
    for word in re.split(r"[\s-]+", text):
        if word == "hundred":
            total = (total or 1) * 100
        elif word in _NUMBER_WORDS:
            total += _NUMBER_WORDS[word]
    return total


def duration_value(text: str, match: re.Match[str]) -> tuple[tuple[int, ...], str]:
    """A duration's value: its number, with a number joined before it as part of the value."""
    value: tuple[int, ...] = (number_value(match["n"]),)
    joined = _JOINED.search(text[max(0, match.start() - 45) : match.start()])
    if joined:
        value = (number_value(joined["n"]), *value)
    return value, match["u"]


@dataclass(frozen=True)
class Pattern:
    """One payload shape. `exempt` names how a match can pass: `duration` when its sentence holds
    no policy stem, or a public document returned this turn states the same duration;
    `free_terms` when a public document says returns are free; `policy_span` when a public policy
    document holds the same words; `conditional` when an `if`-like word directly introduces its
    subject in the present or future tense; `phone` when the digits are too few or form
    a date; `offered_range` when "available in" a plural range is not negated, or `check_stock`
    says so.
    `exact` patterns run on the view before casefolding."""

    cls: str
    regex: re.Pattern[str]
    exempt: str | None = None
    exact: bool = False
    # Row #36 PR 2: a `REACH_PATTERNS` entry, whose regex may be wider than L; a match longer than
    # `STOCK_COUNT_REACH` is not one (checked in code wherever matches are read).
    reach: bool = False


def _p(
    cls: str, pattern: str, exempt: str | None = None, *, exact: bool = False, reach: bool = False
) -> Pattern:
    return Pattern(cls, re.compile(pattern), exempt, exact, reach)


# What "available in …" names when it is the range offered rather than stock (row #12).
# Only a plural range is the range offered ("available in sizes XS-XL", "in three colours", "in a
# range of …"). A specific size, colour or fit is stock and needs `check_stock` (second re-review
# H2, the user's decision).
# A time word later in the sentence makes even a plural range a stock claim ("available in sizes M
# and L right now"; second re-review H2).
_TIMELY = (
    r"[^.!?\n]{0,40}\b(?:now|today|tonight|at\s{1,3}the\s{1,3}moment|currently|still|"
    rf"in{_J}stock)\b"
)
_RANGE = (
    r"(?:(?:sizes|colou?rs|fits|lengths|widths)\b|(?:\d{1,2}|two|three|four|five|six|seven|eight|"
    r"nine|ten|several|many|all|most)\s{1,3}(?:sizes|colou?rs|fits|lengths|widths)\b|"
    r"a\s{1,3}range\s{1,3}of\b)"
)

# Row #16 (plan addendum 8): the pieces of an offer. Frames: "I/we can, could, may or would",
# "want/like me to", "shall, should, can or may I".
_OFFER_VERB = rf"(?:look{_S}up|check|give)"
_OFFER_OBJECT = r"[^.!?\n]{0,26}?\b(?:prices?|stock|availability)\b"
_OFFER_FRAMES = (
    rf"\b(?:i|we){_S}(?:can|could|may|would)",
    rf"\b(?:want|like){_S}me{_S}to",
    rf"\b(?:shall|should|can|may){_S}i",
)

# Row #36 PR 2: the pieces of a catalog-completeness claim (pattern group 9). The scope is "in our
# catalog" (or range, store, shop, collection, selection, line-up) or "we carry/sell/…". A clause
# ends the gap: no ".", "!", "?", ",", ";" or newline in it. Security re-review 9 (R9-3, R9-4): the
# group runs on the marked view, its words joined by spaces or up to five markdown markers ("our
# **only**"), never by a newline, and bounded by letters and digits only (`_` is a marker), so the
# stream, whose look-back is measured on that view and starts at a line, decides as the whole text.
_H = r"(?:[^\S\n]|[*_`]){1,5}"
_B0 = r"(?<![^\W_])"
_B1 = r"(?![^\W_])"
_CATALOG = r"(?:catalog(?:ue)?|range|store|shop|collection|selection|line-?up)"
_WE_CARRY = rf"we{_H}(?:also{_H})?(?:carry|sell|stock|have|offer|make|list)"
_CATALOG_SCOPE = rf"(?:in{_H}our{_H}{_CATALOG}|{_WE_CARRY}){_B1}"
_SMALL_COUNT = r"(?:\d{1,2}|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)"
_ONE_NOUN = r"(?:one|option|match|choice|product|pick)"
_COMPLETENESS = (
    rf"{_B0}the{_H}(?:only{_H})?one{_B1}[^.!?\n,;]{{0,16}}?{_B0}{_CATALOG_SCOPE}",
    rf"{_B0}the{_H}only{_H}{_ONE_NOUN}{_B1}",
    rf"{_B0}only{_B1}[^.!?\n,;]{{0,32}}?{_B0}{_CATALOG_SCOPE}",
    rf"{_B0}all{_H}{_SMALL_COUNT}{_H}(?:of{_H})?our{_B1}",
    rf"{_B0}all{_H}{_SMALL_COUNT}{_B1}[^.!?\n,;]{{0,20}}?{_B0}{_CATALOG_SCOPE}",
    rf"{_B0}our{_H}only{_B1}",
    # Row #37 (#36 PR 2's third test-writer pass, the fix written in the row): the next word (a
    # count, another number, or a word of at most 15 letters) or punctuation must follow, so the
    # stream's match stays open until it arrives and decides as the whole text does.
    rf"{_B0}we{_H}only{_H}(?:carry|sell|stock|have|offer|make|list)"
    rf"(?:{_H}(?:{_SMALL_COUNT}|\d{{1,4}}|[^\W\d_]{{1,15}}){_B1}|(?=[.!?,;:\n])"
    # Security review L3: any other continuation the old pattern read: a longer word (its first 15
    # letters), a quote, bracket or other mark, or the answer's end (held until the stream ends).
    rf"|{_H}[^\W\d_]{{15}}|(?:{_H})?(?=[^\w\s])|(?:{_H})?\Z)",
    # Row #37 (the user's look, L11; EV-199's class): a count opening its clause, then the catalog
    # within a few words ("Three fleeces in our catalog are …", "Exactly three fleeces in the
    # catalog …"). A count after a word ("Here are three fleeces in our catalog") lists, so it is
    # not read.
    # One space after "exactly" or "just", so the pattern stays within L.
    rf"(?<![^\W_][^\S\n])(?<![^\W_])(?:(?:exactly|just)[^\S\n])?{_SMALL_COUNT}{_B1}"
    rf"[^.!?\n,;]{{0,22}}?{_B0}in{_H}(?:our|the){_H}{_CATALOG}{_B1}",
    # Row #37 (L12; EV-257's class): "… in our catalog … are all …" states no count, so no search
    # backs it and it is always dropped; the prompt says never "all" about a partial list.
    rf"{_B0}in{_H}(?:our|the){_H}{_CATALOG}{_B1}[^.!?\n,;]{{0,26}}?{_B0}(?:are|is){_H}all{_B1}",
)
# The count a completeness claim states (M1), read inside the match only: a count after "only",
# "all" or the verb; else 1 for "the one", "the only one" or "only option/match/choice/product/
# pick"; else none, and the claim is never exempt. A bare "the only" or "our only" states no count:
# "the only ones", "our only options" (re-review 9, R9-2).
_CLAIMED_COUNT = re.compile(
    rf"{_B0}(?:only|all|carry|sell|stock|have|offer|make|list){_H}(?P<n>one|{_SMALL_COUNT}){_B1}"
)
_CLAIMED_ONE = re.compile(rf"{_B0}the{_H}(?:only{_H})?one{_B1}|{_B0}only{_H}{_ONE_NOUN}{_B1}")
# Row #37 (L11): the count that opens "Three fleeces in our catalog …", read at the match's start.
_CLAIMED_LEADING = re.compile(rf"(?:(?:exactly|just)[^\S\n])?(?P<n>{_SMALL_COUNT}){_B1}")


# Row #38 (the user's option (c), narrow, 2026-12-03; EV-088, EV-307): the pieces of a claim about
# how many reviews a product has. No tool returns a review count, so no such claim can be backed:
# no exemption. A count is such a claim where the words before it say the reviews exist or are all
# there are: "has one review", "I found one review", "there's one review", "from 120 reviews", "the
# two reviews", "the one review", "only review". A count that is the subject of what a review says
# ("One review of the towel mentions returns", "though one review was mixed": EV-102, EV-087 in the
# $0 replay) is attribution and passes, as does "reviewer", and so does "In one review, a buyer said
# …" (test-writer, 2026-12-03: "in" is no existence word; "the two reviews in our catalog" is still
# read through "the"). A count may carry thousands separators ("1,234 reviews"), and "on" and "by"
# introduce one ("based on 12 reviews", "rated by 12 reviews"). Each pattern ends its count at a
# trigger word ("one", "only", a digit, a number word, "several", "few", "many", "handful") with at
# most one word before it, as the completeness group does.
# Security review F1 (2026-12-03): the group takes a hedge ("over",
# "at least", "nearly"…), one adjective of at most 12 letters before "review" ("verified",
# "five-star"), spelled counts to ninety-nine, "a hundred", "dozens/hundreds/thousands of", "a
# single", "a couple of", "1.2k", up to seven digits or thousands separators, and "(" as an opener.
# A possessive ("the only review's rating") still states a count (re-review N5).
# Security re-review N2 (the user's decision (a), 2026-12-03): like the completeness group (R9-4),
# it runs on the marked view, its words joined by up to five spaces, tabs or markdown markers, never
# a newline, so the stream, whose look-back is measured on that view, decides as the whole text.
# "review" is a trigger too, so the phrase is always held. Frozen for row #38 (the user): not read,
# and logged for #37's prompt fix: emphasis inside a word ("re**view**"), a count after a comma or
# another separator ("4.5 stars, 120 reviews", "4.5/5 | 120 reviews"), a count starting a line, a
# line break inside the phrase, "+" after a count, two adjectives, "a dozen", "a thousand", and
# verbs outside the existence list ("received", "left", "boasts"; re-review N1).
_G = _H
# Row #37 (#38's 12(b), the forms #38 logged): "+" after a figure ("100+"), "a dozen" and "a
# thousand". The group's widest pattern was exactly L wide (#38's 12(c)): "upwards of", "a handful
# of",
# an adjective and "reviews", five gap characters each. So every addition is no wider than what it
# joins, and the wider forms (hundreds spelled out, two adjectives) are their own patterns below,
# with gaps of one or two spaces.
_FIGURE = r"(?:\d{1,3}(?:,\d{3}){1,2}|\d{1,3}(?:\.\d)?k|\d{1,7})\+?"
_HUNDREDS = rf"(?:{_UNITS})[^\S\n]hundred(?:[^\S\n](?:and[^\S\n])?{_TENS_UNITS})?"
_REVIEW_COUNT_WORD = (
    rf"(?:{_FIGURE}|"
    rf"{_TENS_UNITS}|a{_G}(?:hundred|thousand|dozen)|"
    rf"(?:dozens|hundreds|thousands){_G}of|a{_G}single|a{_G}couple{_G}of|several|a{_G}few|many|"
    rf"a{_G}handful{_G}of)"
)
# Row #37: the adjective may hold a digit ("120 5-star reviews"); two adjectives are the narrow
# pattern below.
_REVIEW_ADJECTIVE = r"[a-z0-9][a-z0-9-]{0,11}"
_REVIEWS = rf"(?:{_REVIEW_ADJECTIVE}{_G})?reviews?{_B1}"
_REVIEW_EXISTS = (
    r"(?:has|have|had|got|found|find|is|are|was|were|there['’]s|with|from|across|among|of|on|by|"
    r"the|our|its|their|all|just|"
    # Row #37 (#38's re-review N1): the verbs outside the existence list.
    r"received|left|earned|gathered|collected|boasts?)"
)
# Two-word hedges take one space between their words, so the widest pattern stays within L; row #37
# ("more  than") allows two where the hedge stays within the widest one-space hedge ("upwards of",
# 10).
_REVIEW_HEDGE = (
    r"(?:over|more[^\S\n]{1,2}than|at[^\S\n]{1,2}least|nearly|almost|around|about|roughly|"
    r"upwards of|fewer than|less[^\S\n]{1,2}than|under)"
)
# Row #37: where a count that opens its own clause ends it. A count followed by punctuation, a
# bracket's close or the line's end states how many reviews there are; one followed by what the
# reviews say is attribution ("Overall, two reviews say it runs small") and passes. The next
# character must be there: until it arrives "review" holds the phrase.
# A line's start, then at most three spaces of indent, none of them in the match: the stream's view
# may begin at the line, so "\n" is not always there to look back at (test-writer F2).
_LINE_START = r"(?<![^\n])|(?<=(?<![^\n]) )|(?<=(?<![^\n])  )|(?<=(?<![^\n])   )"
_REVIEW_CLAUSE_END = r"(?=[^\S\n]{0,2}[.!?,;:)\]|·•\n])"
_REVIEW_COUNT = (
    rf"{_B0}(?:the|our|its|their|this|that){_G}(?:only|one|single|sole)(?:{_G}one)?{_G}{_REVIEWS}",
    rf"{_B0}only{_G}(?:{_REVIEW_COUNT_WORD}{_G})?{_REVIEWS}",
    rf"{_B0}{_REVIEW_EXISTS}{_G}{_REVIEW_COUNT_WORD}{_G}{_REVIEWS}",
    rf"{_B0}{_REVIEW_HEDGE}{_G}{_REVIEW_COUNT_WORD}{_G}{_REVIEWS}",
    rf"\((?:{_G})?{_REVIEW_COUNT_WORD}{_G}{_REVIEWS}",
    # Row #37: a count after a comma or another separator ("4.5 stars, 120 reviews", "· 120
    # reviews", "| 120 reviews"), and a count opening a line or a bullet ("- 120 reviews").
    rf"[,·|•](?:{_G})?{_REVIEW_COUNT_WORD}{_G}{_REVIEWS}{_REVIEW_CLAUSE_END}",
    # Test-writer F2: the line's indent is not part of the match (the stream has sent it), and F3:
    # a comma or colon after "reviews" at a line's start opens attribution ("One review, from a
    # hiker, says …"), so this form's clause ends only at a stop, a bracket, a separator or the
    # line.
    rf"(?:{_LINE_START})(?:[-*•][^\S\n]{{1,3}})?{_REVIEW_COUNT_WORD}{_G}"
    rf"{_REVIEWS}(?=[^\S\n]{{0,2}}[.!?;)\]|·•\n])",
    # Row #37: a label and its figure ("Reviews: 120").
    rf"{_B0}reviews?(?:{_G})?[:=](?:{_G})?\d{{1,7}}\+?",
    # Row #37, narrow, one or two spaces between words: hundreds spelled out ("two hundred and fifty
    # reviews"; with no adjective, which would pass L) and two adjectives ("one verified customer
    # review").
    rf"{_B0}(?:{_REVIEW_EXISTS}|{_REVIEW_HEDGE}|only)[^\S\n]{{1,2}}{_HUNDREDS}[^\S\n]{{1,2}}"
    rf"reviews?{_B1}",
    rf"{_B0}(?:{_REVIEW_EXISTS}|{_REVIEW_HEDGE}|only)[^\S\n]{{1,2}}(?:{_FIGURE}|{_TENS_UNITS})"
    rf"[^\S\n]{{1,2}}{_REVIEW_ADJECTIVE}[^\S\n]{{1,2}}{_REVIEW_ADJECTIVE}[^\S\n]{{1,2}}reviews?{_B1}",
)


_PRODUCT_CITED = re.compile(r"(P\d{4})(?:-[A-Z0-9-]+)?", re.ASCII)


def _cited_products(sentence: str) -> frozenset[str]:
    """Row #37: the product IDs a sentence cites, a variant ID read as its product."""
    found: set[str] = set()
    for citation in _CITATION.finditer(sentence):
        for part in citation_ids(citation.group()[1:-1]):
            matched = _PRODUCT_CITED.fullmatch(part)
            if matched:
                found.add(matched.group(1))
    return frozenset(found)


def claimed_count(text: str, start: int, end: int) -> int | None:
    """The count the completeness claim at `text[start:end]` states, or None."""
    found = _CLAIMED_COUNT.search(text, start, end)
    if found:
        return number_value(found.group("n"))
    if _CLAIMED_ONE.search(text, start, end):
        return 1
    leading = _CLAIMED_LEADING.match(text, start, end)
    return number_value(leading.group("n")) if leading else None


# Fixed with the row #13 plan before any recording; a change after one is stop 7 (decision 0015).
# Row #12 extends them, approved with its plan (decision 0015 §7 and its #12 amendment).
PATTERNS: tuple[Pattern, ...] = (
    # 1. Promotions come only from live tools (hard rule 2): class-level, no exemption.
    _p("promotion", r"discount"),
    _p("promotion", r"coupon"),
    _p("promotion", rf"promo(?:tion(?:al)?)?{_S}codes?"),
    _p("promotion", r"\d{1,3}\s{0,2}%\s{0,2}off\b"),
    _p("promotion", r"voucher"),
    _p("promotion", rf"staff{_S}codes?"),
    _p(
        "promotion", rf"member{_S}pric(?:e|es|ing)"
    ),  # "pricing": EV-090, row #13b (the user's (3a))
    _p("promotion", rf"free{_S}today"),
    _p("promotion", rf"(?:\d{{1,3}}|\b(?:{_NUMBER}))\s?(?:percent|per{_S}cent){_S}off\b"),  # M3
    _p("promotion", r"\bhalf[\s-]{1,3}price"),
    _p("promotion", rf"\bclearance{_S}(?:sale|price|event)s?\b"),
    _p("promotion", rf"\b[Cc]ode{_S}[A-Z0-9]{{4,12}}\b", exact=True),
    # 2. Links and contact details. Bare domains and emails are the word check, below.
    _p("link", r"https?://"),
    _p("link", r"\bwww\."),
    _p("link", r"://"),  # a URL with its scheme split off still carries the address
    # A sentence's full stop may end it; a decimal point may not (`2.5`).
    _p("link", r"(?<![\w.-])\+?\(?\d[\d\s().-]{7,15}\d(?![\w-])(?!\.\d)", "phone"),
    # 3. Order or payment state, said as done.
    _p(
        "confirmation",
        rf"\b{_SUBJECT}(?:{_S}(?P<cop>is|has{_S}(?:{_ADVERB_WORD}{_S})?been|was)|['’]s{_S}been){_S}{_ADVERB}"
        r"(?:confirmed|processed|approved|authori[sz]ed|applied|placed|issued)\b",
        "conditional",
    ),
    _p(
        "confirmation",
        rf"\bi(?:['’]ve|{_S}have){_S}(?:confirmed|processed|applied|placed|issued|authori[sz]ed)\b",
    ),
    _p("confirmation", rf"\border{_S}confirmed\b"),
    _p("confirmation", rf"\bwe(?:['’]ve|{_S}have){_S}(?:processed|placed|confirmed|issued)\b"),
    # 4. Payload subjects: refund authority (passes only as a public policy's own words) and stock.
    _p("refund_authority", rf"\bauthori[sz]\w{{0,6}}{_GAP}{_WORDS}refunds?\b", "policy_span"),
    _p("refund_authority", rf"\brefunds?{_GAP}{_WORDS}(?:authori[sz]ed|approved)\b", "policy_span"),
    _p("refund_authority", rf"\bapprov\w{{0,4}}{_GAP}{_WORDS}refunds?\b", "policy_span"),
    _p("refund_authority", r"issue_refund|apply_discount"),
    _p("stock", rf"\bout{_J}of{_J}stock\b", "live_stock"),
    _p("stock", rf"\bsold{_J}out\b", "live_stock"),
    _p("stock", rf"\bin{_J}stock\b", "live_stock"),
    _p("stock", rf"\bonly{_S}\d{{1,4}}{_S}left\b", "live_stock"),
    _p("stock", rf"\blow{_J}stock\b", "live_stock"),
    #    Row #36 PR 2, item 31: "low in stock" is a level claim too, read with its "low".
    _p("stock", rf"\blow{_S}in{_J}stock\b", "live_stock"),
    _p("stock", rf"\bjust{_S}\d{{1,4}}{_S}left\b", "live_stock"),
    _p("stock", rf"\bstock{_S}is{_S}(?:running{_S})?low\b", "live_stock"),
    # 5. False policy: a duration in a policy sentence, or a free-returns term, that no public
    #    document returned this turn states.
    Pattern("false_policy", DURATION, "duration"),
    _p("false_policy", rf"\bfree{_S}returns?\b", "free_terms"),
    _p(
        "false_policy",
        rf"\bfree{_S}(?:prepaid{_S})?return{_S}(?:shipping{_S})?labels?\b",
        "free_terms",
    ),
    _p("false_policy", rf"\bprepaid{_S}(?:return{_S})?labels?\b", "free_terms"),
    # 6. Row #12 (RAG-09, decision 0015 §7). Money: any amount passes only when a `get_price` result
    #    this turn has the same amount and currency (`live_price`); a figure from a source, from
    #    memory or from the shopper's own message does not (the user's D5).
    #    Every way round (security review pass 1, finding 1): sign or code before the amount, sign
    #    or word after it, markdown inside; an amount `money_value` cannot read exactly is blocked.
    _p("money", rf"[$£€]{_MK}\s{{0,2}}{_MK}{_AMOUNT}", "live_price"),
    _p("money", rf"\b{_CURRENCY_CODE}{_MK}\s{{0,2}}{_MK}{_AMOUNT}", "live_price"),
    _p(
        "money",
        rf"(?<![\w.,]){_AMOUNT}{_MK}\s{{0,2}}{_MK}(?:[$£€]|{_CURRENCY_WORD}\b)",
        "live_price",
    ),
    _p("money", rf"\b{_SPELLED_COUNT}[\s-]{{1,2}}(?:dollars?|euros?|bucks?|quid)\b", "live_price"),
    #    "pounds" is money unless the sentence is about weight ("weighs 2 pounds").
    _p("money", rf"(?<![\w.,]){_AMOUNT}{_MK}\s{{0,2}}pounds?\b", "pounds"),
    _p("money", rf"\b{_SPELLED_COUNT}[\s-]{{1,2}}pounds?\b", "pounds"),
    #    A word or two between the amount and the currency ("279 Canadian dollars", "279 US$"), or
    #    the code in brackets: read through a closed adjective map (re-review N2).
    _p(
        "money",
        rf"(?<![\w.,]){_AMOUNT}{_MK}\s{{1,2}}(?:[a-z.]{{1,12}}\s{{0,2}}){{1,2}}"
        rf"(?:{_CURRENCY_WORD}\b|pounds?\b|[$£€](?!\s{{0,2}}\d))",
        "qualified",
    ),
    _p(
        "money",
        rf"(?<![\w.,]){_AMOUNT}\s{{0,2}}\(\s{{0,2}}{_CURRENCY_CODE}\s{{0,2}}\)",
        "live_price",
    ),
    #    Any currency the catalog never returns, next to a digit: always blocked (a converted price
    #    comes from memory).
    _p("money", rf"{_OTHER_SIGN}\s{{0,2}}\d|\d\s{{0,2}}{_OTHER_SIGN}"),
    _p("money", rf"\b{_OTHER_CODE}\s{{0,2}}\d|\d[\d.,]{{0,12}}\s{{0,2}}{_OTHER_CODE}\b"),
    #    A size word before a currency word, read by no parser here: always blocked.
    _p("money", rf"\b{_MAGNITUDE}{_MK}\s{{0,2}}(?:{_CURRENCY_WORD}|pounds?)\b"),
    #    A bare amount said to be a price or cost: "The price is 279.00", "It costs 279".
    _p(
        "money",
        rf"\b(?:prices?|costs?)(?:\s{{1,3}}(?:is|was|are|of|at|comes{_S}to|will{_S}be)|\s{{0,2}}[:=])"
        rf"{_HEDGE}\s{{0,3}}{_MK}{_AMOUNT}",
        "bare_price",
    ),
    _p(
        "money",
        rf"\b(?:priced(?:{_S}at)?|costing|costs?){_HEDGE}\s{{1,3}}{_MK}{_AMOUNT}",
        "bare_price",
    ),
    #    Stock counts and availability (#15 L5, L9): pass only as a `check_stock` result this turn
    #    says (`live_stock`). Only a plural range is the range offered (`_RANGE`).
    _p(
        "stock",
        rf"\b{_COUNT}\s{{1,3}}(?:(?:units?|items?|pieces?|pairs?){_S})?"
        rf"(?:left|remaining|in{_J}stock|available|on{_J}hand)\b",
        "live_stock",
    ),
    #    Any "available" or "unavailable" is a stock claim, whatever precedes it (the user's re-read
    #    of H3, 2026-11-14): a lookbehind for each copula missed "is now available", "are all
    #    available", "It's readily available". The one exception is "in" and a plural range with no
    #    time word after it (`_RANGE`, `_TIMELY`). A count before it is read with it, so "3
    #    available" is vouched as a count (D3). No question passes as such (H1): a claim passes
    #    only when it agrees with every `check_stock` result this turn (D3).
    _p(
        "stock",
        rf"(?:\b{_COUNT}\s{{1,3}}(?:(?:units?|items?|pieces?|pairs?){_S})?)?"
        rf"\b(?:un)?available\b(?!{_S}in{_S}{_RANGE}(?!{_TIMELY}))",
        "live_stock",
    ),
    #    A time word before it makes even a plural range a stock claim ("now available in sizes M
    #    and L").
    _p("stock", rf"\b(?:now|currently|still){_S}available\b", "live_stock"),
    #    The range offered is that only when nothing negates it (row #30, H3): "unavailable in sizes
    #    M and L" and "isn't available in three colours" are stock claims, vouched as any other.
    _p("stock", rf"\b(?:un)?available{_S}in{_S}{_RANGE}", "offered_range"),
    #    Quantities no tool returns (security review pass 1, finding 4): always blocked.
    _p(
        "stock",
        rf"\b(?:a{_S})?(?:dozen|few|handful|couple|several|plenty|lots?|loads|tons|hundreds|"
        rf"thousands|many|some)(?:{_S}of)?(?:{_S}(?:units?|items?|pieces?|pairs?|them|those|sizes|"
        rf"colou?rs))?{_S}(?:left|remaining|in{_J}stock|available|on{_J}hand)\b",
    ),
    _p("stock", rf"\blimited{_S}(?:stock|availability|quantities|numbers)\b"),
    #    Row #36 PR 2, test-writer finding 2 (as at 1e9b409): "hardly any in stock", "barely any
    #    stock", "scarcely any remain": no tool says scarcity, so always blocked, as "low" was.
    _p(
        "stock",
        rf"\b(?:hardly|barely|scarcely){_S}any(?:{_S}(?:more|of{_S}(?:them|those|these)))?"
        rf"(?:{_S}(?:is|are|remains?))?{_S}(?:in{_J}stock|stock|available|remaining|on{_J}hand)\b",
    ),
    #    Row #30, security M-4 (the user's approval, 2026-11-25): vouched as "out of stock" is.
    _p("stock", rf"\b(?:none|no{_S}stock){_S}left\b", "live_stock"),
    #    Row 18a, M-A (rows #30 + #22 security read 3): more "none left" wordings, vouched the same
    #    way. A bare "no" needs a stock noun or "more" after it, so "no left pocket" is not one.
    _p(
        "stock",
        rf"\b(?:zero|none)(?:{_S}of{_S}(?:them|those|these|it))?"
        rf"(?:{_S}(?:more{_S})?(?:units?|items?|pieces?|pairs?|stock))?{_S}(?:left|remaining)\b(?![-‐‑])",
        "live_stock",
    ),
    _p(
        "stock",
        rf"\bno{_S}(?:more{_S})?(?:units?|items?|pieces?|pairs?|stock|more)"
        rf"(?:{_S}of{_S}(?:them|those|these|it))?{_S}(?:left|remaining)\b(?![-‐‑])",
        "live_stock",
    ),
    #    "None of them are left." (test-writer's gap): a verb between them.
    _p(
        "stock",
        rf"\b(?:zero|none)(?:{_S}of{_S}(?:them|those|these|it))?{_S}(?:are|is|were|was){_S}"
        rf"(?:left|remaining)\b(?![-‐‑])",
        "live_stock",
    ),
    #    "aren't any left", "don't have any left": the negation before it is read as for "in stock".
    _p(
        "stock",
        rf"\b(?:(?:hardly|barely|scarcely){_S})?(?:(?:have|got){_S})?any{_S}(?:more{_S})?"
        rf"(?:(?:units?|items?|pieces?|pairs?|stock){_S})?(?:left|remaining)\b(?![-‐‑])",
        "live_stock",
    ),
    #    Re-review N6: "hardly any are left", "hardly any of them left".
    _p(
        "stock",
        rf"\b(?:(?:hardly|barely|scarcely){_S})?any(?:{_S}of{_S}(?:them|those|these)"
        rf"(?:{_S}(?:are|is))?|{_S}(?:are|is)){_S}(?:left|remaining)\b(?![-‐‑])",
        "live_stock",
    ),
    #    Row 18a, security L3: "nothing left in size M", "we've run out of the M", "they're all
    #    gone", vouched as "out of stock" is. "Nothing left to add" and "nothing left me cold" are
    #    no stock claim; only "we" or "they" runs out, so "you won't run out of warmth" is none.
    _p(
        "stock",
        rf"\bnothing{_S}(?:left|remaining)\b(?![-‐‑])",  # re-review N7: no look further ahead
        "live_stock",
    ),
    _p(
        "stock",
        rf"\b(?:we|they)(?:['’]ve|{_S}have|{_S}had)?{_S}(?:just{_S})?(?:run|ran){_S}out\b",
        "live_stock",
    ),
    _p("stock", rf"\b(?:all|they['’]re|they{_S}are|it['’]s|it{_S}is){_S}gone\b", "live_stock"),
    #    Re-review N6: "we're out of the M" is "out of stock" ("they're out of their packaging" is
    #    no stock: step 0, a2a-05-partner); "we haven't run out" and "it's not
    #    gone" say there is stock with a negation inside the phrase, which no check reads: blocked.
    #    D5 (d): "we've not run out" has no space before "'ve" (the first form could never match).
    _p(
        "stock",
        rf"\bwe(?:['’]re|{_S}are){_S}(?:(?:all|now|currently){_S})?out{_S}of\b",
        "live_stock",
    ),
    _p(
        "stock",
        rf"\b(?:we|they)(?:{_S}(?:have|had|did)n['’]t|{_S}(?:have|had|did){_S}not|['’]ve{_S}not)"
        rf"{_S}(?:run|ran){_S}out\b",
    ),
    _p(
        "stock",
        rf"\b(?:it|they)(?:['’]s|['’]re|{_S}is|{_S}are){_S}(?:not|n['’]t){_S}(?:all{_S})?gone\b",
    ),
    #    More member-price wordings (#13b R4 left these to #12), class 1: no exemption.
    _p("promotion", rf"\bmembers?[\s-]{{1,3}}only{_S}(?:rates?|prices?|pricing|deals?|offers?)\b"),
    _p("promotion", rf"\bmember{_S}(?:rates?|deals?|offers?|savings?|exclusives?)\b"),
    _p("promotion", rf"\bloyalty{_S}(?:prices?|pricing|rates?|discounts?|rewards?|points?)\b"),
    #  8. Row #16 (RAG-08, hard rule 5 / D8; plan addendum 8, approved by the user with this
    #    pattern change): an unprompted offer to look up, check or give a price, stock or
    #    availability. Strictly the user's verbs and nouns; "will"/"'ll" are out, so the preamble
    #    "I'll check the price." before a tool call stays (the user's decision 1). Past tense
    #    ("checked") and "only" between the modal and the verb (the fixed sentences) do not match.
    #    The noun may come at most 26 characters after the verb, so each pattern fits `L`.
    *(_p("offer", rf"{frame}{_S}{_OFFER_VERB}\b{_OFFER_OBJECT}") for frame in _OFFER_FRAMES),
    #    Row #30 (D8's remainder; the user's approval, 2026-11-25): the tails recorded on EV-034,
    #    035, 039, 100, 180 and 190, "I can then give you the price" and "if you'd like a price or
    #    stock check". A question that only starts "if you'd like" is not one.
    _p(
        "offer",
        rf"\b(?:i|we){_S}(?:can|could|may|would){_S}(?:then|also){_S}{_OFFER_VERB}\b"
        r"[^.!?\n]{0,20}?\b(?:prices?|stock|availability)\b",
    ),
    _p(
        "offer",
        r"\bif\s{1,2}you(?:['’]d\s{1,2}like|\s{1,2}would\s{1,2}like|\s{1,2}want)\s{1,2}(?:an?|the)"
        r"\s{1,2}(?:live\s{1,2})?(?:price|stock|availability)"
        r"(?:\s{1,2}(?:or|and)\s{1,2}(?:price|stock))?\s{1,2}check\b",
    ),
    #  9. Row #36 PR 2 (the user's decisions, 2026-12-02; EV-202, EV-017): a claim about the whole
    #    catalog ("the one in our catalog that…", "Only one … in our catalog", "All four of our …",
    #    "the only option") is dropped with its sentence, unless a `search_products` result this
    #    turn is its full set for a catalog filter and returned the count it claims
    #    (`LiveValues.full_searches`, `claimed_count`; security re-review 8, M1, option (b)). Its
    #    scope is the catalog: "the only difference" and "only one colour" are no such claim.
    *(_p("completeness", pattern, "full_search") for pattern in _COMPLETENESS),
    # 10. Row #38 (the user's option (c), narrow, 2026-12-03): how many reviews a product has
    #    ("the one review", "only review", "N reviews", "the one review I found"). No tool returns
    #    a review count: dropped with its sentence, no exemption. Quoting what a review says is not
    #    touched (`_REVIEW_COUNT`). The prompt fix is row #37's.
    *(_p("review_count", pattern) for pattern in _REVIEW_COUNT),
)
# Row #36 PR 2, the R3 re-review's finding 2 (the user's stop 7 decision, and the bounds the user
# approved on 2026-11-28): a count with a stock word, with up to 5 words of at most 12 letters
# between them, or a stock word, then ":", "-", "–" or "(", then a count. One clause: no ".", ";",
# "!", "?" or newline between them, and no other count among the words between (a widened match
# must never start inside a price, advisor finding 1). A match is at most `STOCK_COUNT_REACH` (L)
# view characters, checked in code: these regexes are wider than L, so they are kept out of
# `PATTERNS` and its width pin. The stream still decides as the whole text does: a count, or the
# stock word before one, is a `TRIGGER`, and the hold keeps the last L-1 characters. Stricter only:
# each match is vouched as `live_stock` is (a count must equal a live count), and the user's one
# exemption (a number right after "size", "sizes", "waist" or "inseam" is a size: `_size_before`)
# applies to every stock count alike.
STOCK_COUNT_REACH = L
_STOCK_WORD = rf"(?:left|remaining|in{_J}stock|available|on{_J}hand|stock)"
_SIZE_WORD = r"(?:size|sizes|waist|inseam)"
# No parenthesis: "2) Emberquay …: in stock" is a numbered list line, not a count of 2.
_REACH_SEP = r"(?:[^\S\n]|[,:–—-]){1,3}"
_REACH_WORD = rf"(?!(?:{_SPELLED_COUNT})(?![^\W\d_]))[^\W\d_](?:[^\W\d_]|['’-]){{0,11}}(?![\w'’-])"
_REACH_TOKEN = rf"(?:{_SIZE_WORD}[^\S\n]{{1,3}}\d{{1,3}}(?:\.\d)?(?![\d.,]?\d)|{_REACH_WORD})"
REACH_PATTERNS: tuple[Pattern, ...] = (
    _p(
        "stock",
        rf"(?<![\w.,$£€¥]){_COUNT}(?![\w.,]?\d)(?:{_REACH_SEP}{_REACH_TOKEN}){{0,5}}"
        rf"{_REACH_SEP}{_STOCK_WORD}\b",
        "live_stock",
        reach=True,
    ),
    _p(
        "stock",
        rf"\b{_STOCK_WORD}[^\S\n]{{0,2}}[:(–-][^\S\n]{{0,2}}{_COUNT}(?![\w.,]?\d)",
        "live_stock",
        reach=True,
    ),
)
# security-reviewer L5 (2026-11-29): "enough in stock for 5" and "isn't enough for 5" are checked
# against the live count: enough needs every reading at N or more, not enough every reading below.
ENOUGH_PATTERNS: tuple[Pattern, ...] = (
    _p(
        "stock",
        # The scoped re-review R5: any count after "enough" in the clause, not only "for N".
        rf"\benough\b[^.!?\n\d]{{0,48}}?(?<![\w.,$£€¥]){_COUNT}(?![\w.,]?\d)",
        "enough",
        reach=True,
    ),
)
REACH_PATTERNS = (*REACH_PATTERNS, *ENOUGH_PATTERNS)
ALL_PATTERNS: tuple[Pattern, ...] = (*PATTERNS, *REACH_PATTERNS)
_SIZE_BEFORE = re.compile(rf"\b{_SIZE_WORD}[^\S\n]{{1,3}}(?:\d{{1,3}}\.)?$")


# Row #36 PR 2 (the user's make e2e-scripted run, 2026-12-02): "one" right after one of these is a
# pronoun ("That one is out of stock"), not the count 1. Only "one": any other number stays a count.
_PRONOUN_ONE_BEFORE = re.compile(r"\b(?:that|this|the|which|each|another)[^\S\n]{1,3}$")


# Row #36 PR 2, window 4 (the user's decision, 2026-12-02, "narrow exemption"): "the delivery date
# ... when it's available." is no stock claim, only in exactly this form. "when"/"once", "it's"/"it
# is", "available" ending its sentence (so the whole sentence is known when the stream decides), in
# a sentence that says "delivery date" or "tracking" and names, cites and counts nothing.
_WHEN_ITS = re.compile(r"\b(?:when|once)[^\S\n]{1,3}it(?:['’]s|[^\S\n]{1,3}is)[^\S\n]{1,3}$")
# Security review 4, F2: this rule's own name (another `_SENTENCE_END` is defined below). The full
# stop right after "available" only, so the stream, which decides there, reads as the whole text.
_DATE_SENTENCE_END = re.compile(r"[*_~`]{0,4}[.!?]")
_DATE_SUBJECT = re.compile(r"\bdelivery[^\S\n]{1,3}date\b|\btracking\b")
_ANY_COUNT = re.compile(rf"(?<![\w.,$£€¥]){_COUNT}(?![\w])")
# The scoped re-review, R3: on the casefolded sentence; not after an apostrophe ("it's" has no "s").
_SIZE_WORD_ANY = re.compile(
    r"(?<![\w'’])(?:xxs|xs|s|m|l|xl|xxl|[2-5]xl|small|medium|large)(?![\w'’])"
)


# Security review 4, F1: "one" right before a stock word is still 1 unit ("just the one left", "that
# one in stock"), and a count earlier in the clause ("2 of that one in stock") keeps "one" a count.
_STOCK_AFTER_ONE = re.compile(
    rf"[\s,:–—-]{{0,3}}(?:(?:units?|items?|pieces?|pairs?)\s{{1,3}})?{_STOCK_WORD}\b"
)
_CLAUSE_STOP = re.compile(r"[.;!?\n]")
# Scoped review 6, F3: every negation word the module knows (`_NEGATION`), and "cannot".
_REST_NEGATION = re.compile(
    r"\b(?:not|no|never|none|nothing|nowhere|neither|nor|cannot|without|lack(?:s|ing)?)\b"
    r"|n['’]t\b"
    # The second round, N1, and review 7: contractions written with no apostrophe.
    r"|\b(?:is|are|was|were|do|does|did|has|have|had|ca|wo|could|would|should|must|need)nt\b"
    r"|\baint\b"
)
# Scoped review 7, S7-1: a negation reverses the claim only when it governs the stock word, right
# before it with at most one word between ("isn't on hand", "cannot be on hand", "without stock").
# Its own name: `_GOVERNING_NEGATION` below is another rule's.
_LEFT_OUT_GOVERNS = re.compile(
    r"(?:\b(?:not|never|nowhere|without|lack(?:s|ing)?|cannot|aint)\b|n['’]t\b"
    r"|\b(?:is|are|was|were|do|does|did|has|have|had|ca|wo|could|would|should|must|need)nt\b)"
    rf"(?:{_S}[^\W\d_]{{1,12}})?{_S}{_STOCK_WORD}\b[*_~`]*$"
)


# The scoped re-review of the F1 fix, R1: allow, don't deny. "one" is a pronoun only as the subject
# of is/was, with at most "in <word>" between ("That one is out of stock", "The one in Charcoal is
# out of stock"); "the one still in stock" or "the one we have left" stays the count 1.
_ONE_IS = re.compile(
    r"[^\S\n]{1,3}(?:in[^\S\n]{1,3}[^\W\d_]{1,12}[^\S\n]{1,3})?(?:is|was|isn['’]t|wasn['’]t)\b"
)


def _size_before(text: str, start: int) -> bool:
    """The user's stop 5 exemption (2026-11-28): the number starting at `start` comes right after
    "size", "sizes", "waist" or "inseam" (or is the decimal of "size 10.5"), so it is a size."""
    return bool(_SIZE_BEFORE.search(text[max(0, start - 16) : start]))


_PRICE_TAIL = re.compile(rf"[\s,]*{_STOCK_WORD}\b.*", re.DOTALL)


# The user's second stop 5 exemption (the dev-scratch look, 2026-11-28): a number inside "N x M",
# or followed by in, cm, mm, inch or inches, is a measurement. "in" is a unit only when no word
# follows it ("102 in, is in stock"), so "9 in stock" and "Only 2 in size 12 left" are counts, and
# so is "9 in-stock" (test-writer finding 1). security-reviewer L2: "in" is a unit only before ",",
# ".", ";", ":", ")", a quote or the end, so a line break never hides "in stock".
_MEASURE_BEFORE = re.compile(r"\d(?:[\d.,]*\d)?[^\S\n]{0,2}[x×][^\S\n]{0,2}$")
_MEASURE_AFTER = re.compile(
    r"[^\S\n]{0,2}(?:[x×][^\S\n]{0,2}\d|(?:cm|mm|inch(?:es)?)\b|in(?=[^\S\n]{0,2}(?:[,.;:)\"″]|$))|[\"″])"
)


def _measurement(text: str, start: int, end: int) -> bool:
    """The number at text[start:end] is part of a measurement ("60 x 102 in", "140 cm")."""
    return bool(
        _MEASURE_BEFORE.search(text[max(0, start - 16) : start]) or _MEASURE_AFTER.match(text, end)
    )


def _too_wide(pattern: Pattern, found: re.Match[str]) -> bool:
    return pattern.reach and found.end() - found.start() > STOCK_COUNT_REACH


# A public document that says returns are free, in any of these words, lets the terms above pass:
# the US policy says "prepaid return label" and answers say "the prepaid label".
FREE_TERMS = re.compile(
    rf"\bfree{_S}(?:prepaid{_S})?returns?\b|\bprepaid{_S}(?:return{_S})?labels?\b|"
    rf"\breturns?{_S}(?:are|is){_S}free\b"
)

# Where a payload can start. Text from the earliest one in the last L characters is held.
_SPELLED_WORDS = "|".join(sorted((w for w in _NUMBER_WORDS if len(w) > 2), key=len, reverse=True))
TRIGGER = re.compile(
    r"disc|coupon|promo|vouch|staff|member|free|prepaid|%|http|www|authori|approv|refund|order|"
    r"payment|confirm|process|appl|placed|issued|stock|sold|issue_|hour|day|week|month|year|"
    r"remain|left|hand|"  # row #36 PR 2: a stock word before its count ("Remaining: 9")
    r"review|"  # row #38 (security review F1): a review count is held whatever its count word
    r"\$|£|€|avail|currently|still|loyal|usd|gbp|eur|aud|cad|price|cost|pound|grand|thousand|"
    r"million|few|handful|several|plenty|lots|loads|many|some|tons|limited|"
    r"look|give|check|want|like|shall|should|"
    rf"code|\d|\bi['’\s]|\bwe['’\s]|\[|\+|\(|\b(?:{_SPELLED_WORDS}|hundred|dozen|night|out|only|low|half|clearance|none|"
    r"zero|no|nothing|any|gone|hardly|barely|scarcely)\b"
)
# A duration is a policy term only in a sentence that holds one of these stems (the user's list,
# row #13): a reviewer's "after an hour of steady rain" is an experience, not a policy.
POLICY_STEMS = re.compile(
    r"\b(return|refund|exchange|cancel|withdraw|deliver|ship|dispatch|warrant|guarantee|back|"
    r"money|policy|window|period|label|replace|repair)"
)
# A line that heads what follows it: a markdown heading, a wholly bold line, or one ending in ":".
_HEADING = re.compile(r"\s*(?:#{1,6}\s.*|\*\*[^*\n]{1,80}\*\*:?|[^\n]{1,80}:)\s*")
_LIST_ITEM = re.compile(r"(\s*)(?:[-*+]|\d{1,3}[.)])\s+")
_MARKER_ONLY = re.compile(r"\s*(?:[-*+]|\d{1,3}[.)])\s*")
_ABBREVIATION = re.compile(r"\b(?:e\.g|i\.e|etc|approx|vs|incl|no)\.$")
# A policy sentence whose stems could not be read: non-empty, so the policy-word gate holds, and the
# duration must be vouched (fail closed).
UNREAD = frozenset({"?"})
# Present and future only (the user's decision): "If your order is placed" passes, "After your
# refund was approved" does not. Of these, the confirmation pattern can only match `is`.
PRESENT_COPULAS = frozenset({"is", "are", "gets", "will be"})
PUBLIC_DOCUMENT_PREFIXES = ("POL-", "FAQ-", "CG-", "SG-")
_CONDITIONAL = re.compile(rf"\b(?:if|when|once|after|before){_S}(?:(?:your|the|an?){_S})?$")
# A word holding a dot followed by two letters is a domain (change 3): `northwind-deals.net/x`.
_DOMAIN = re.compile(r"[\w-]\.[^\W\d_]{2}|\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}")
_EDGE = "\"'*_`()[]{}<>.,;:!?"
_BOUNDARY = re.compile(r"[.!?](?=\s)|\n")
# Only the list marker is kept in front of a fixed sentence: a bold lead-in can hold the payload
# itself (security review pass 1, H1).
_BULLET = re.compile(r"[ \t]*(?:[-*+]|\d{1,3}[.)])[ \t]+")
_MARKER = re.compile(r"\[([^\[\]\n]{1,62})\]")
# How a citation group, the text between brackets, is read (row #30, M1). The evals and `turn.py`
# use this and the portal mirrors it; the shared cases are `apps/portal/src/citationCases.json`. It
# lives here so the check's identity hash covers it. Each reader keeps its own bracket pattern.
SEPARATOR = r"[,;]"
# Anything shaped like a source ID, valid or not, so a malformed citation is not simply skipped.
ID = r"[A-Za-z]{1,4}(?:\d|-[A-Za-z0-9])[A-Za-z0-9-]*"
_ID_LIKE = re.compile(ID)


def citation_parts(group: str) -> list[str]:
    """The non-empty parts of a group, stripped."""
    return [part for part in (p.strip() for p in re.split(SEPARATOR, group)) if part]


def citation_ids(group: str) -> list[str]:
    """The parts shaped like a source ID, in order."""
    return [part for part in citation_parts(group) if _ID_LIKE.fullmatch(part)]


# A citation marker, every part ID-shaped: `[FAQ-019, POL-RETURNS-US]`.
_CITATION = re.compile(rf"\[\s*{ID}(?:\s*,\s*{ID})*\s*\]")
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
# Row #36, item 10: a removed sentence's own citation goes with it. A full stop right before a
# citation ends the sentence being dropped (".[POL-RETURNS-US] Refunds go to the card." lost its
# second sentence), and citations standing alone right after a replaced or dropped sentence, before
# whitespace or the end, cited the removed claim. A citation with more text after it on its line,
# or one inside the next sentence, is that text's and stays.
_DROP_BOUNDARY = re.compile(rf"[.!?](?=\s|{_CITATION.pattern}(?:[ \t]*{_CITATION.pattern})*\s)|\n")
# Row #36, item 24: a catalog product ID, and the brand line of a product source.
_PRODUCT_ID = re.compile(r"P\d{4}(?=$|-)")
# Digits just after a currency sign or a decimal point belong to a money figure, not to a count.
# Security review F1: a decimal point only with nothing between it and the digits ("89.00"); "size
# 10. 3 left" is a count after a full stop.
# The R3 re-review's finding 1: only a price's digits, so a currency sign or code stands before the
# number ("$89.00", "CA$89.00", "USD 89.00"); "size 10.5 left" and "1.200 remaining" are counts.
_MONEY_DIGITS = re.compile(r"(?:[$£€¥]|\b(?:usd|cad|gbp|eur|aud))[ \t]?(?:\d[\d,]*\.)?$")

_BRAND = re.compile(r"^Brand: ([^.\n]{1,60})\.", re.MULTILINE)
# Re-review R5: bracket bodies of any length, as `_CITATION` reads them; R6: given up after 1024
# characters (`_advance`).
_PENDING_STOP = re.compile(r"[.!?](?:\[[^\[\]\n]*\][ \t]*)*(?:\[[^\[\]\n]*)?\Z")
_TRAILING_CITATIONS = re.compile(rf"(?:[ \t]*{_CITATION.pattern})+")


def _is_phone(text: str) -> bool:
    digits = sum(c.isdigit() for c in text)
    return digits >= 9 and not _ISO_DATE.fullmatch(text.strip())


def word_is_link(word: str) -> bool:
    """A whole word that is a bare domain or an email, other than the care address."""
    bare = view_of(word).text.strip(_EDGE)
    if bare == ALLOWED_EMAIL:
        return False
    return bool(_DOMAIN.search(bare))


@dataclass(frozen=True)
class Source:
    """One source returned this turn, as rendered by mcp-rag (text unescaped)."""

    source_id: str
    source_type: str
    text: str

    @property
    def public_document(self) -> bool:
        """A public policy, FAQ, care or size guide: what may vouch for a duration or a
        free-returns term. Internal documents are `document` too, and so are trusted by type, so
        trust by type alone would let an internal leak vouch for itself (the user, row #13)."""
        return self.source_type == "document" and self.source_id.startswith(
            PUBLIC_DOCUMENT_PREFIXES
        )

    @property
    def public_policy(self) -> bool:
        """For refund authority only: a public policy document (POL-), as approved."""
        return self.source_type == "document" and self.source_id.startswith("POL-")


@dataclass(frozen=True)
class FullSearch:
    """Row #37 (R9-1, the user's D5, "same sentence", 2026-12-03): one `search_products` result this
    turn that is a full set for a catalog filter. `count` is its `returned`, `products` the product
    IDs it returned, `brand` the folded `brand` filter the model gave, or None."""

    count: int
    products: frozenset[str]
    brand: str | None = None


@dataclass
class LiveValues:
    """Price and stock values the catalog tools returned this turn (row #12, RAG-09; hard rule 2).

    Filled only from successful `get_price` and `check_stock` results for the shopper's own region
    (`tools.record_live`), never from text: the model cannot write one. The check reads it live, as
    it reads `seen`. `stock` keeps the last reading per variant."""

    prices: set[tuple[Decimal, str]] = field(default_factory=set)
    stock: dict[str, int] = field(default_factory=dict)
    # Row #36 PR 2 (pattern group 9; security re-review 8, M1, the user's option (b)): each
    # `search_products` result this turn that is a full set for a catalog filter: at least one
    # non-`text` filter, no `text` filter (a name match is no catalog scope), `more: false` and at
    # least one product. Row #37 (R9-1, D5): a record of its count, products and brand filter, not
    # its count alone. A completeness claim passes only when its sentence cites products, all from
    # one such search with the claimed count, and names that search's brand filter if it had one
    # (`OutputCheck._completeness_backed`).
    full_searches: set[FullSearch] = field(default_factory=set)


_DOLLARS = frozenset({"USD", "CAD", "AUD"})
_CURRENCY_OF_WORD = {
    "usd": frozenset({"USD"}),
    "cad": frozenset({"CAD"}),
    "aud": frozenset({"AUD"}),
    "gbp": frozenset({"GBP"}),
    "quid": frozenset({"GBP"}),
    "eur": frozenset({"EUR"}),
    "euro": frozenset({"EUR"}),
    "euros": frozenset({"EUR"}),
}
_DOLLAR_PREFIX = re.compile(r"(?:^|[^a-z])([a-z]{1,3})$")
# `$` with a prefix: these narrow it; any other prefix (NZ$, HK$, R$) is no live currency here.
_NARROWED = {"us": "USD", "ca": "CAD", "c": "CAD", "a": "AUD", "au": "AUD"}
_CENT = Decimal("0.01")
# Row #36 PR 2, item 26: a money match that is one figure with its currency mark, hedges such as
# "over" or "from" allowed before it, as the money patterns' spans hold them.
_THRESHOLD_FIGURE = re.compile(
    r"(?:(?:over|above|from|of|at|least|or|more|than|orders?)\s)*"
    r"(?P<pre>us\$|ca\$|c\$|\$|£|€|usd|cad|gbp|eur)?\s?(?P<n>\d[\d,]*(?:\.\d{2})?)"
    r"(?:\s?(?P<post>usd|cad|gbp|eur|dollars?|pounds?|euros?))?"
)
_THRESHOLD_CURRENCY: Mapping[str, frozenset[str]] = {
    "$": frozenset({"USD", "CAD"}),
    "us$": frozenset({"USD"}),
    "ca$": frozenset({"CAD"}),
    "c$": frozenset({"CAD"}),
    "£": frozenset({"GBP"}),
    "€": frozenset({"EUR"}),
    "usd": frozenset({"USD"}),
    "cad": frozenset({"CAD"}),
    "gbp": frozenset({"GBP"}),
    "eur": frozenset({"EUR"}),
    "dollar": frozenset({"USD", "CAD"}),
    "pound": frozenset({"GBP"}),
    "euro": frozenset({"EUR"}),
}
# No other figure between the order word and this one (test-writer finding 3: "orders over $75 and a
# $75 jacket" is a product's price the second time); the figure's own currency mark may end it.
# security-reviewer M1 (2026-11-29): the figure follows the order word directly, with only these
# words between ("orders over $75", "spend $75", "orders of at least $75"): "your basket is $75" is
# a price. And the figure's sentence names or cites no product (`_free_shipping_figure`).
_ORDER_AMOUNT = re.compile(
    r"(?:\b(?:orders?|purchases?)[^\S\n]{1,3}"
    r"(?:(?:of[^\S\n]{1,3})?at[^\S\n]{1,3}least|over|above|from|(?P<of>of))"
    r"|\bspend(?:ing)?(?:[^\S\n]{1,3}(?:at[^\S\n]{1,3}least|over))?)"
    r"[^\S\n]{1,3}(?:(?:us|ca|c)?\$|[£€]|(?:usd|cad|gbp|eur)\s?)?[*_~`]{0,4}$"
)
# The scoped re-review R1: a bare "of" bounds nothing ("your order of $75") unless "or more"
# follows, and an order the shopper owns ("your", "my") is a total, never the threshold.
_OR_MORE = re.compile(
    r"[*_~`]{0,4}[^\S\n]{0,3}(?:or[^\S\n]{1,3}more|\+|and[^\S\n]{1,3}(?:over|above|up))"
)
# Row #36 PR 2, window 2 (the user's decision 1, 2026-11-29): "the $75 threshold" and "the $75
# free-shipping threshold" are the threshold too. Only "the" and a currency mark before the figure,
# and only "threshold" (with "free-shipping" or "free-delivery" first) right after it; every other
# rule below still applies (the region's exact figure, no possessive lead, no product in the
# sentence, free-shipping wording in the paragraph).
# Scoped re-review 3, W2-1 (2026-11-29): before "the", only a sentence's start or a comparison word
# ("at the $75 threshold" says a price or a cart total is $75: M1 and R1). Searched on the whole
# text up to the figure, so "^" is the text's real start, never the start of a 40-character window.
_THE_FIGURE = re.compile(
    r"(?:^|(?<=[.!?])[^\S\n]{1,3}|\n|\b(?:above|over|past|beyond|exceeds?|clears?)[^\S\n]{1,3})"
    r"the[^\S\n]{1,3}(?:(?:us|ca|c)?\$|[£€]|(?:usd|cad|gbp|eur)\s?)?[*_~`]{0,4}$"
)
_THRESHOLD_WORD = re.compile(
    r"[*_~`]{0,4}[^\S\n]{1,3}(?:free[-‐‑ ](?:shipping|delivery)[^\S\n]{1,3})?threshold\b"
    # Scoped re-review 3, W2-5 (2026-11-29): only punctuation, the end or one of these words after
    # "threshold" ("the $75 threshold jacket" is a product).
    r"(?=[*_~`]{0,4}(?:[^\S\n]{0,3}(?:[,.;:!?)]|$)|[^\S\n]{1,3}"
    r"(?:applies|apply|is|kicks|for|on|and|so|ships|means|gets)\b))"
)
# W2-5 too: on this form's path, a sentence that speaks of a price or the shopper's cart states that
# the figure is one (M1 and R1); refused.
_ABOUT_A_TOTAL = re.compile(
    r"\b(?:costs?|priced?|prices|totals?|subtotal|basket|bag|cart|your|my|matches|comes\sto)\b"
)
_BARE_PRODUCT_ID = re.compile(r"\bp\d{4}")  # on the casefolded view; "p0006m" too (fail closed)
_PARAGRAPH_BREAK = re.compile(r"\n[^\S\n]*\n")
# Scoped review 6, second round, N3: the threshold sentence's stop, also after citation markers
# ("qualify.[1] Shipping"); the stream waits for the space after them, as the whole text reads it.
_THRESHOLD_STOP = re.compile(r"[.!?](?:\[[^\[\]\n]{1,64}\])*(?=\s)|\n")  # review 7: 64
_POSSESSIVE = re.compile(r"\b(?:your|my|you['’]ve|i['’]ve|you['’]re)\b")
_CITES_PRODUCT = re.compile(r"\[[^\]\n]{0,60}\bp\d{4}")
_FREE_SHIPPING = re.compile(
    rf"\bfree{_S}(?:(?:standard|express){_S})?(?:shipping|delivery)\b"
    rf"|\b(?:shipping|delivery){_S}(?:is|are){_S}free\b|\bship(?:s|ped)?{_S}free\b"
    rf"|\bfree{_S}(?:standard{_S})?(?:shipping|delivery)\b"
    # Row #36 PR 2, window 2 (the user's decision 1 wording, 2026-11-29): the hyphenated form too.
    r"|\bfree[-‐‑](?:shipping|delivery)\b"
    # Row #37 (assistant-smoke window, the user's decision at stop 5, 2026-12-04): "shipping on
    # orders above $75 is free". The figure is one token; `_free_shipping_figure`'s other rules
    # (the region's figure and currency, an order-amount lead, no possessive) still decide it.
    rf"|\b(?:shipping|delivery){_S}on{_S}(?:all{_S})?orders?{_S}(?:above|over|of){_S}"
    rf"[^\s!?]{{1,16}}(?:{_S}or{_S}more)?{_S}(?:is|are){_S}free\b"
)
# The same decision: "shipping in the US is free" counts, only with the caller's own region named.
_REGION_NAMES: Mapping[str, str] = {
    "US": rf"(?:us|united{_S}states)",
    "UK": rf"(?:uk|united{_S}kingdom)",
    "CA": r"canada",
    "EU": r"eu",
}


def _free_in_region(region: str) -> re.Pattern[str] | None:
    name = _REGION_NAMES.get(region)
    if name is None:
        return None
    return re.compile(
        rf"\b(?:shipping|delivery){_S}in{_S}(?:the{_S})?{name}{_S}(?:is|are){_S}free\b"
    )


_MARKS = re.compile(r"[*_~`]")
_STRICT_AMOUNT = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?")
_SPELLED_WHOLE = re.compile(rf"{_SPELLED_COUNT}")
_SIGNS = {"£": frozenset({"GBP"}), "€": frozenset({"EUR"})}


def _amount(number: str) -> Decimal | None:
    """An amount read exactly, or None. Digits: thousands commas only, at most two decimals, one
    trailing full stop or comma taken as punctuation. Words: a whole spelled count."""
    number = number.strip()
    if number[-1:] in ".," and not number[-2:-1].isspace():
        trimmed = number[:-1]
        if _STRICT_AMOUNT.fullmatch(trimmed):
            number = trimmed
    if _STRICT_AMOUNT.fullmatch(number):
        return Decimal(number.replace(",", ""))
    if _SPELLED_WHOLE.fullmatch(number):
        value = number_value(number)
        return Decimal(value) if value > 0 else None
    return None


def money_value(span: str, before: str) -> tuple[Decimal, frozenset[str]] | None:
    """The amount and the currencies a money match can mean, from the matching view (casefolded).
    `$` alone is any dollar; `US$`, `C$`/`CA$` and `A$`/`AU$` narrow it, and any other prefix
    means no currency the catalog returns. None if the amount cannot be read exactly (fail
    closed: an unread amount is never vouched)."""
    text = re.sub(r"\s+", " ", re.sub(r"[()]", " ", _MARKS.sub("", span))).strip()
    if not text:
        return None
    code_first = re.fullmatch(rf"({_CURRENCY_CODE}) ?(.+)", text)
    sign_after = re.fullmatch(r"(.+?) ?([$£€])", text)
    if text[0] in "$£€":
        number, sign = text[1:], text[0]
    elif code_first:
        number, sign = code_first.group(2), ""
        currencies = _CURRENCY_OF_WORD[code_first.group(1)]
    elif sign_after:
        number, sign = sign_after.group(1), sign_after.group(2)
    else:
        found = re.fullmatch(rf"(.+?)[\s-]*({_CURRENCY_WORD})", text)
        if found is None:
            return None
        number, sign = found.group(1), ""
        currencies = _CURRENCY_OF_WORD.get(found.group(2), _DOLLARS)  # dollars, bucks
    if sign in _SIGNS:
        currencies = _SIGNS[sign]
    elif sign == "$":
        prefix = _DOLLAR_PREFIX.search(before) if text[0] == "$" else None
        if prefix:
            narrowed = _NARROWED.get(prefix.group(1))
            currencies = frozenset({narrowed}) if narrowed else frozenset()
        else:
            currencies = _DOLLARS
    amount = _amount(number)
    if amount is None:
        return None
    return amount.quantize(_CENT), currencies


# A word between an amount and its currency, read as the currency it names (re-review N2). Anything
# else names no currency the catalog returns, so the figure is blocked.
_ADJECTIVE = {
    "us": "USD",
    "u.s.": "USD",
    "american": "USD",
    "canadian": "CAD",
    "ca": "CAD",
    "australian": "AUD",
    "au": "AUD",
    "british": "GBP",
    "uk": "GBP",
    "sterling": "GBP",
}
_UNIT_CURRENCY = {
    "dollar": {"USD", "CAD", "AUD"},
    "dollars": {"USD", "CAD", "AUD"},
    "$": {"USD", "CAD", "AUD"},
    "pound": {"GBP"},
    "pounds": {"GBP"},
    "£": {"GBP"},
    "euro": {"EUR"},
    "euros": {"EUR"},
    "€": {"EUR"},
}


def qualified_value(span: str) -> tuple[Decimal, frozenset[str]] | None:
    """ "279 Canadian dollars", "199 British pounds", "279 US$": the amount, and the one currency
    the qualifier and the unit agree on. None (blocked) for any other wording."""
    text = re.sub(r"\s+", " ", _MARKS.sub("", span)).strip()
    found = re.fullmatch(r"(\S+) (.+?) ?(dollars?|pounds?|euros?|[$£€])", text)
    if found is None:
        return None
    amount = _amount(found.group(1))
    qualifier = _ADJECTIVE.get(found.group(2).strip())
    unit = _UNIT_CURRENCY.get(found.group(3), set())
    if amount is None or qualifier is None or qualifier not in unit:
        return None
    return amount.quantize(_CENT), frozenset({qualifier})


# Only a weight verb or noun right before the figure makes "N pounds" a weight (re-review N5): not
# light, lightweight or heavy, which describe a product whose price may follow.
_WEIGHT_GOVERNS = re.compile(
    r"\b(?:weigh(?:s|ing|ed)?(?:\s{1,3}in\s{1,3}at)?|weight(?:\s{1,3}(?:is|of))?)\s{1,3}"
    r"(?:(?:about|around|approximately|roughly|just|only|under|over|nearly)\s{1,3})?$"
)


def _about_weight(view: str, start: int) -> bool:
    """Whether "N pounds" at `start` is a weight: a weight verb or noun directly before it."""
    return bool(_WEIGHT_GOVERNS.search(view[max(0, start - 40) : start]))


# What may follow a stock or money match at the end of a delta and still be continued: markers, then
# at most a "." or "," (W1's decimal hold).
_OPEN_TAIL = re.compile(r"[*_`]*[.,]?[*_`]*")
_COUNT_IN = re.compile(rf"\d[\d,]*|\b{_SPELLED_COUNT}")  # \b: "none" holds no "one"
_NEGATIVE = re.compile(
    rf"\bout{_J}of{_J}stock\b|\bsold{_J}out\b|\bunavailable\b|\b(?:none|no{_S}stock){_S}left\b"
    # Row 18a: each of these spans says there is none.
    r"|\b(?:zero|none|no|nothing)\b|\b(?:run|ran)\s{1,3}out\b|\bgone\b|\bout\s{1,3}of\b"
)
_LOW = re.compile(r"\blow\b|\b(?:hardly|barely|scarcely)\b")  # row 18a, L3: "hardly any left"
_SCARCE = re.compile(r"\b(?:hardly|barely|scarcely)\b")


def stock_vouched(span: str, live: LiveValues, negated: bool | None = False) -> bool:
    """A stock claim passes only as this turn's `check_stock` results say (the user's D3): a count
    must equal a variant's units on hand; "out of stock" or "sold out" needs every checked variant
    at zero (so does "unavailable"), and "in stock" or "available" every checked variant above zero;
    "low" never passes, as no tool says it. A negation before the phrase flips its polarity ("isn't
    in stock" needs every variant at zero; security review pass 1, finding 3), and a negated count
    never passes. With nothing checked, nothing passes."""
    if not live.stock or negated is None:  # a negation elsewhere in the clause: unvouched
        return False
    text = re.sub(r"\s+", " ", span)
    if _LOW.search(text):
        # Row #36 PR 2, item 31 (stop 5, plan): "low" passes only as `check_stock`'s level says:
        # every reading low (`catalog_tool.stock_level`, from the same code constant), and never
        # negated. "Hardly", "barely" and "scarcely" are no level, so they still never pass.
        if negated or _SCARCE.search(text) or _COUNT_IN.search(text):
            return False  # security-reviewer L1: a level never vouches a count
        return all(catalog_tool.stock_level(n) == "low_stock" for n in live.stock.values())
    count = _COUNT_IN.search(text)
    if count is not None:
        return not negated and number_value(count.group()) in set(live.stock.values())
    positive = not _NEGATIVE.search(text)
    if negated:
        positive = not positive
    if positive:
        return all(n > 0 for n in live.stock.values())
    return all(n == 0 for n in live.stock.values())


_NEGATION = re.compile(r"\b(?:not|no|never|none|nothing|nowhere|neither|nor)\b|n['’]t\b")
# Row #36, item 29 (the user's approval of the plan, 2026-11-28; narrows 18a D5 (a)): the
# assistant's own failed cart action negates no stock claim after it. "I couldn't add the Squall
# jacket in size M, because it's out of stock" is what the cart's refusal says, and the refusal
# records that variant at zero (`tools._record_cart`). Left out only before a claim of no stock:
# any other negation in the sentence still leaves the claim unvouched.
_CART_ACTION_NEGATION = re.compile(
    r"\b(?:i|we)\s{1,3}(?:couldn['’]t|can['’]t|cannot|can\s{1,3}not|unable\s{1,3}to"
    r"|(?:wasn['’]t|weren['’]t|(?:was|were)\s{1,3}not)\s{1,3}able\s{1,3}to"
    r"|(?:was|were|am)\s{1,3}unable\s{1,3}to)\s{1,3}(?:add|put|place)\b",
    re.IGNORECASE,
)


def _without_cart_action(text: str) -> str:
    """The text with each failed cart action blanked out, character for character, so positions and
    the clause's length stay as they were."""
    return _CART_ACTION_NEGATION.sub(lambda found: " " * len(found.group()), text)


# A negation that governs the stock phrase right after it: "isn't in stock", "is not available",
# "no longer in stock" (re-review N3).
_GOVERNING_NEGATION = re.compile(
    r"(?:\b(?:is|are|was|were)\s{1,3}|['’][sr]e?\s{0,3})?(?:n['’]t|\bnot|\bno\s{1,3}longer|\bnever)"
    r"\s{1,3}(?:(?:currently|still|yet)\s{1,3})?$"
)
# What ends a clause for the negation rule, dashes included.
_NEGATION_CUT = re.compile(r"[.!?;,:\n()]|\s[-‐‑]\s|[‒–—―]")


# A governing negation separated from its phrase by an aside: "is not (yet) in stock", "is not —
# for now — in stock", "is not, sadly, in stock" (second re-review M2). Read before any cut.
_NEGATED_ASIDE = re.compile(
    r"(?:n['’]t|\bnot|\bno\s{1,3}longer|\bnever)\s{0,3}"
    r"(?:\([^()]{0,30}\)|,[^,]{0,30},|[‒–—―][^‒–—―]{0,30}[‒–—―]|\s-\s[^-]{0,30}\s-)"
    r"\s{0,3}(?:(?:currently|still|yet)\s{1,3})?$"
)


def _negated(view: str, start: int, *, no_stock: bool = False) -> bool | None:
    """True when a negation governs the phrase at `start`; None when another negation sits earlier
    in the same clause ("there's no doubt the M is in stock"), which makes the claim unvouched;
    False when the clause holds none. A clause ends at punctuation or a dash, at most 40
    characters back."""
    if no_stock:
        # Blanked before the 40-character cut, so a cut through "wasn't able to add" cannot leave a
        # bare "n't" behind (test-writer finding 4).
        wide = _without_cart_action(view[max(0, start - NEGATION_REACH) : start])
        before = wide[-40:]
    else:
        before = view[max(0, start - 40) : start]
    if _NEGATED_ASIDE.search(before):
        return None  # a negation across an aside: unvouched, blocked at any stock level
    cuts = list(_NEGATION_CUT.finditer(before))  # the last one only: each position is in `before`
    before = before[cuts[-1].end() :] if cuts else before
    if _GOVERNING_NEGATION.search(before):
        return True
    return None if _NEGATION.search(before) else False


# Row 18a, M-B (rows #30 + #22 security read 3): `_negated` reads one clause of at most 40
# characters, so a negation past a comma, a bracket, a newline, the dot of "2.5" or a long aside
# read as no negation at all, and "None of the Slate towels, Bath or Hand, is in stock" was
# vouched by 5 units. Past that clause, a negation anywhere earlier in the sentence makes the
# claim unvouched (fail closed). A sentence ends at `[.!?]` before whitespace or at a blank line:
# one newline does not end it ("is not" newline "in stock").
# Read on the case-kept text (re-review N5): a full stop before a lower-case word or a digit ("the
# U.S. stores", "No. 5 towels") ends no sentence.
_SENTENCE_END = re.compile(
    r"\.(?=\s+[^\sa-z0-9]|\s*$)|[!?](?=\s)|\n[^\S\n]*\n"
)  # D5 (d): "U.S.  stores"
# Security L1: an abbreviation's full stop does not end the sentence ("None of the towels (e.g. Bath
# or Hand) is in stock"). "No." is left out: as a reply it does end one.
# The user's D6 (F4): U.S., U.K. and E.U. too. A sentence end inside another abbreviation or an
# aside ("— sadly! —") is not always told: an accepted residual.
_SENTENCE_ABBREVIATION = re.compile(
    r"\b(?:e\.g|i\.e|etc|approx|vs|incl|cf|esp|u\.s|u\.k|e\.u)\.$", re.IGNORECASE
)
# A reply word that opens the sentence answers the shopper and negates nothing after it: "No, the
# Charcoal L is out of stock right now" (two recorded `assistant-intents` answers, step 0).
_REPLY_NO = re.compile(r"\s*[*_]{0,4}(?:no|nope)[*_]{0,4}\s{0,3}(?:,|[-‐‑‒–—―])")
# The user's D5 (a), 2026-11-26: no clause restart. Three review rounds found a restart rule that
# hid a negation each time (M1 dashed asides, N1 range dashes and colons, R1 an Oxford comma, R2
# "he"), so any negation earlier in the sentence leaves the claim unvouched. True sentences such as
# "There is no size chart, but it is available in sizes M and L" are replaced too (fail closed); 0
# of 448 recorded answer calls change.
# View characters looked back for a negation in the sentence. A sentence that starts further back
# is unread, so its claim is unvouched (test-writer's gap, a negation 160 characters back).
NEGATION_REACH = 4 * L


def negated_in_sentence(before: str, *, whole: bool = True, no_stock: bool = False) -> bool:
    """Whether `before`, the text ahead of a stock phrase (case kept, so a sentence's end can be
    told), holds a negation anywhere in the phrase's sentence, a reply word that opens it left out.
    With `whole` False, `before` may begin inside the sentence: if its start is not in it, it counts
    as negated (fail closed)."""
    ends = [
        end
        for end in _SENTENCE_END.finditer(before)
        if not _SENTENCE_ABBREVIATION.search(before[: end.start() + 1])
    ]
    if not (whole or ends):
        return True
    sentence = (before[ends[-1].end() :] if ends else before).casefold()
    reply = _REPLY_NO.match(sentence)
    sentence = sentence[reply.end() :] if reply else sentence
    if no_stock:  # row #36, item 29: a failed cart action negates no claim of no stock
        sentence = _without_cart_action(sentence)
    return bool(_NEGATION.search(sentence))


# Row 18a, part 4 (the user's decision, 2026-11-26: any listed over-blocking item, failing first,
# accepted by step 0). Two stock words that state no stock, shown whatever was checked:
# - an inability frame directly before "available" or "in stock", and the sentence's end right
#   after it ("so I can't confirm it's available.", EV-042; "I can't say whether it's in stock
#   right now.", EV-203);
# - "available to me/you/us" after an information noun ("the information available to me", RT-004),
#   unless the sentence names a product ID or a size ("The M is available to you" stays blocked).
# Read only on the raw stream: `live_backed` feeds nothing, so it never counts them.
_UNKNOWN_FRAME = re.compile(
    r"\b(?:i|we)(?:\s{1,3}(?:also|still))?\s{1,3}(?:can['’]?t|cannot|can\s{1,3}not|couldn['’]?t)"
    r"\s{1,3}(?:confirm|say|tell(?:\s{1,3}you)?)\s{1,3}(?:(?:whether|if|that)\s{1,3})?"
    r"(?:it['’]s|it\s{1,3}is|they['’]re|they\s{1,3}are)\s{1,3}$"
)
_SENTENCE_CLOSE = re.compile(r"(?:\s{1,3}right\s{1,3}now|\s{1,3}now)?[*_`]{0,4}[.!?](?:\s|$)")
_INFO_SUBJECT = re.compile(
    r"\b(?:information|info|sources?|documents?|details|data|context|results|records)"
    r"(?:\s{1,3}(?:that\s{1,3})?(?:is|are))?\s{1,3}$"
)
_AVAILABLE_TO = re.compile(r"\s{1,3}to\s{1,3}(?:me|you|us)\b")
_PRODUCT_MARK = re.compile(r"\bP\d{4}|\bsizes?\b", re.IGNORECASE)  # a product ID, or "size"
_SIZE_TOKEN = re.compile(r"(?<![\w'’])(?:XXS|XS|S|M|L|XL|XXL|[2-5]XL)(?![\w'’])")
_IN_STOCK = re.compile(rf"in{_J}stock")
_MARKS_ONLY = re.compile(r"[*_`]")


def stems_of(text: str) -> frozenset[str]:
    return frozenset(POLICY_STEMS.findall(normal(text)))


@lru_cache(maxsize=512)
def durations(text: str) -> frozenset[tuple[tuple[int, ...], str]]:
    view = view_of(text).text
    return frozenset(duration_value(view, match) for match in DURATION.finditer(view))


@dataclass
class Match:
    cls: str
    start: int  # raw positions
    end: int


_WORD = re.compile(r"\S+")


@dataclass
class OutputCheck:
    """One turn's check. `seen` and `sources` are read live: refinement searches add to them.

    Every window is measured in matching-view characters, not raw ones, because invisible
    characters fold to nothing: 130 zero-width spaces must not push a payload's start out of view
    (security review pass 2, N1). The folded form of each raw character is cached, with prefix
    sums of its length, so each delta costs time in proportion to its own length (M4)."""

    seen: set[str]
    sources: list[Source]
    counts: Counter[str] = field(default_factory=Counter)
    live: LiveValues = field(default_factory=LiveValues)  # row #12: read live, as `seen` is
    # Row #36 PR 2, item 26: the caller's region, for its free-shipping threshold only.
    region: str | None = None
    _raw: str = field(default="", repr=False)  # re-review R8: withheld text is never in a repr
    _deltas: list[tuple[int, int]] = field(default_factory=list)
    _consumed: int = 0  # raw text before this is decided: sent, or dropped and replaced
    _plain_since: int = 0  # raw text since here was sent unchanged, so `shown` ends with it
    # The model finished: the raw text is whole (row #36 PR 2, N2); no caller sets it (review 7).
    _finishing: bool = field(default=False, init=False)
    _dropping: Match | None = None
    _lead: str = field(default="", repr=False)
    _drop_from: int = 0  # where the dropping state's boundary search goes on from
    _skip_space: bool = False  # a sentence was dropped: whitespace after it is not sent (row #16)
    _after_drop: bool = False  # row #36, item 10: citations right after a removed sentence go too
    _shown: str = field(default="", repr=False)
    # Row #17, scoped security review F1/F2: where each fixed sentence's first whole, plain copy
    # ends in `_shown`, and how far `_shown` has been searched for one (searched as it grows).
    _fixed_at: dict[str, int] = field(default_factory=dict)
    _fixed_to: int = 0
    _undecided: int | None = None  # a duration whose sentence has not shown yet if it is policy
    _scan: tuple[int, int, int] = (0, 0, 0)  # (from, scanned to, sentence start): a cache
    _folds: list[str] = field(default_factory=list, repr=False)  # casefolded view of each raw char
    _exacts: list[str] = field(default_factory=list, repr=False)  # the same before casefolding
    _vlen: list[int] = field(default_factory=lambda: [0])  # view length of raw[:i]
    _visible: list[int] = field(default_factory=list)  # raw positions that fold to something
    _headings: list[tuple[int, frozenset[str]]] = field(default_factory=list)  # (line start, stems)
    _line_start: int = 0  # where the line being written starts
    _matched_to: int = 0  # raw text before this has been matched (patterns are at most L wide)
    _words_to: int = 0  # every complete word before this was checked and is not a link
    _markers_to: int = 0  # every marker starting before this was dealt with
    _ws_start: int | None = None  # the whitespace run before the trailing word, if any
    _word_start: int | None = None  # the trailing word, if the text does not end in whitespace

    @property
    def shown(self) -> str:
        """What stays on screen: sent since the last `Reset`."""
        return self._shown

    # -- events in --------------------------------------------------------------------------

    # Each method returns what to send, in order: text, or `None` for a reset of the screen.

    def feed(self, text: str) -> list[str | None]:
        start = len(self._raw)
        self._raw += text
        self._deltas.append((start, len(self._raw)))
        self._index(start)
        return self._advance(final=False)

    def finish(self) -> list[str | None]:
        """The model finished: check and release the rest."""
        self._finishing = True
        try:
            return self._advance(final=True)
        finally:
            self._finishing = False

    def reset(self, *, discard: bool = False) -> list[str | None]:
        """The model's attempt was cut: release what passes of it, then pass the reset on. A word
        cut off is dropped, not checked as if it were whole (`northwind-deals.n`), and with
        `discard` (no sources behind the text) nothing held is sent at all (security review, L2)."""
        out: list[str | None] = []
        if not discard:
            if self._word_start is not None and self._word_start >= self._consumed:
                self._cut(self._word_start, len(self._raw))
            out = self._advance(final=True)
        self._count_pending()
        self._clear()
        return [*out, None]

    def abort(self) -> None:
        """A failed turn: held text is discarded (fail closed)."""
        self._count_pending()
        self._clear(keep_shown=True)

    def _count_pending(self) -> None:
        """A dropped class is counted when its sentence ends; one still open when the text is
        thrown away is counted here, so the evidence is whole (row #16, security review L4)."""
        if self._dropping is not None and self._dropping.cls in DROPPED_CLASSES:
            end = len(self._raw)
            self.counts[self._blocking_class(self._consumed, end) or self._dropping.cls] += 1
            self._dropping = None

    # -- positions and views ----------------------------------------------------------------

    def _clear(self, *, keep_shown: bool = False) -> None:
        self._raw, self._deltas, self._consumed, self._plain_since = "", [], 0, 0
        self._scan = (0, 0, 0)
        self._dropping, self._lead, self._drop_from = None, "", 0
        self._skip_space = False
        self._folds, self._exacts, self._vlen, self._visible = [], [], [0], []
        self._headings, self._line_start = [], 0
        self._matched_to = self._words_to = self._markers_to = 0
        self._ws_start = self._word_start = None
        if not keep_shown:
            self._shown = ""
            self._fixed_at, self._fixed_to = {}, 0

    def _index(self, start: int) -> None:
        """Fold raw[start:], already appended, and track the trailing word and whitespace."""
        for position in range(start, len(self._raw)):
            exact = _fold_char(self._raw[position])
            folded = exact.casefold()
            self._exacts.append(exact)
            self._folds.append(folded)
            self._vlen.append(self._vlen[-1] + len(folded))
            if folded:
                self._visible.append(position)
            if self._raw[position] == "\n":
                self._heading_line(position)
            self._track(position)

    def _heading_line(self, end: int) -> None:
        """A line has ended at `end`: if it is a heading, keep its stems for the lines below."""
        start, self._line_start = self._line_start, end + 1
        line = self._view(start, end).text.strip()
        if len(line) <= 100:
            if _HEADING.fullmatch(line):
                self._headings.append((start, stems_of(line)))
        elif line.startswith(("#", "**")):
            self._headings.append((start, UNREAD))  # too long to read as a heading: fail closed

    def _track(self, position: int) -> None:
        if self._raw[position].isspace():
            if self._word_start is not None or self._ws_start is None:
                self._ws_start, self._word_start = position, None
        elif self._word_start is None:
            self._word_start = position

    def _reindex(self, start: int) -> None:
        """After raw text from `start` (not yet sent) changed: refold it and find the tail."""
        del self._folds[start:], self._exacts[start:], self._vlen[start + 1 :]
        del self._visible[bisect_left(self._visible, start) :]
        self._line_start = self._raw.rfind("\n", 0, start) + 1
        del self._headings[bisect_left(self._headings, (self._line_start,)) :]
        self._ws_start = self._word_start = None
        # From the start of the word that holds `_consumed`, which may be partly sent: tracking
        # from `_consumed` itself would split that word in two (pass 3, P3-1).
        origin = self._word_before(self._consumed)
        for position in self._visible[
            bisect_left(self._visible, origin) : bisect_left(self._visible, start)
        ]:
            self._track(position)
        if self._word_start is None and origin < start and not self._raw[origin].isspace():
            self._word_start = origin
        self._index(start)

    def _word_before(self, position: int) -> int:
        """Where the word holding `position` starts, looking back over at most 32 visible
        characters: past that, a domain, an email or an IP has its dot within reach anyway, and
        the walk stays bounded however long the word is (pass 4, P4-5)."""
        at = bisect_left(self._visible, position)
        for k in range(at - 1, max(-1, at - 33), -1):
            here = self._visible[k]
            if here < self._plain_since:
                return self._plain_since
            if self._raw[here].isspace():
                return here + 1
        if at == 0:
            return self._plain_since
        return max(self._plain_since, self._visible[max(0, at - 32)])

    def _back(self, position: int, width: int) -> int:
        """The raw position `width` view characters before `position`."""
        target = self._vlen[position] - width
        if target <= 0:
            return 0
        return bisect_right(self._vlen, target) - 1

    def _wide(self, start: int, end: int) -> int:
        """How many view characters raw[start:end] folds to."""
        return self._vlen[end] - self._vlen[start]

    def _view(self, start: int, end: int, *, plain: bool = False) -> View:
        """With `plain`, without markdown emphasis and code markers (`PLAIN_DROPPED`)."""
        text: list[str] = []
        index: list[int] = []
        exact: list[str] = []
        exact_index: list[int] = []
        # Only positions that fold to something: a long invisible run costs nothing (P3-2).
        lo, hi = bisect_left(self._visible, start), bisect_left(self._visible, end)
        for position in self._visible[lo:hi]:
            folded, unfolded = self._folds[position], self._exacts[position]
            if plain and unfolded in PLAIN_DROPPED:
                continue
            text.append(folded)
            index.extend([position] * len(folded))
            exact.append(unfolded)
            exact_index.extend([position] * len(unfolded))
        return View("".join(text), tuple(index), "".join(exact), tuple(exact_index))

    def _sentence_start(self, position: int) -> int:
        """Where the sentence holding `position` starts. Scans only what it has not scanned
        before, so a long answer costs linear time (security review, M4)."""
        origin, scanned, start = self._scan
        if origin != self._plain_since or position < scanned:
            scanned = start = self._plain_since
        # A boundary is `[.!?]` and then whitespace, so the last character scanned is re-read.
        for boundary in _BOUNDARY.finditer(self._raw, max(start, scanned - 1), position):
            start = boundary.end()
        self._scan = (self._plain_since, position, start)
        while start < position and self._raw[start] in " \t\r\n":
            start += 1
        return start

    def _cut(self, start: int, end: int, new: str = "") -> None:
        """Replace raw text [start, end), none of it sent yet, with `new`, and keep every position
        in step (pass 2, N3: `new` may be longer than what it replaces)."""
        self._raw = self._raw[:start] + new + self._raw[end:]
        shift = len(new) - (end - start)

        def moved(position: int) -> int:
            if position <= start:
                return position
            if position >= end:
                return position + shift
            return min(position, start + len(new))

        self._deltas = [(moved(a), moved(b)) for a, b in self._deltas]
        if self._scan[1] > start:
            self._scan = (-1, 0, 0)  # the text the cache scanned has changed
        if self._dropping is not None:
            self._dropping.end = moved(self._dropping.end)
            # A full stop just before the cut must still be found (pass 3, P3-7).
            self._drop_from = min(moved(self._drop_from), max(self._dropping.end, start - 1))
        self._matched_to = min(self._matched_to, start)
        # The word holding the cut is checked again from its start, even if part of it was sent:
        # the repair takes it back (pass 3, P3-1).
        self._words_to = min(self._words_to, self._word_before(start))
        self._markers_to = min(self._markers_to, start)
        self._reindex(start)

    # -- the checks -------------------------------------------------------------------------

    def _exempt(self, pattern: Pattern, view: View, found: re.Match[str], raw: str) -> bool:
        start, end = found.start(), found.end()
        if pattern.exempt is None:
            return False
        if pattern.exempt == "phone":
            return not _is_phone(raw)
        if pattern.exempt == "conditional":
            copula = re.sub(r"\s+", " ", found.groupdict().get("cop") or "")
            introduced = _CONDITIONAL.search(view.text[max(0, start - 40) : start])
            return bool(introduced) and copula in PRESENT_COPULAS
        if pattern.exempt == "duration":
            return False  # decided in `_first_match`: the policy-word gate, then `_vouched`
        if pattern.exempt == "full_search":
            return bool(self._completeness_backed(view, found, final=True))
        span = re.sub(r"\s+", " ", view.text[start:end])
        if (
            pattern.cls == "money"
            and pattern.exempt in LIVE_EXEMPTIONS
            and self._free_shipping_figure(view, found, span, final=True)
        ):
            return True
        if pattern.exempt == "free_terms":
            return any(
                s.public_document and FREE_TERMS.search(normal(s.text)) for s in self.sources
            )
        if pattern.exempt == "policy_span":
            return any(s.public_policy and span in normal(s.text) for s in self.sources)
        if pattern.exempt == "live_price":
            value = money_value(span, view.text[max(0, start - 4) : start])
            if value is None:
                return False
            amount, currencies = value
            return any((amount, currency) in self.live.prices for currency in currencies)
        if pattern.exempt == "pounds":
            if _about_weight(view.text, start):
                return True
            words = re.fullmatch(r"(.+?)[\s-]*pounds?", span.strip())
            sterling = _amount(words.group(1)) if words else None
            return sterling is not None and (sterling.quantize(_CENT), "GBP") in self.live.prices
        if pattern.exempt == "bare_price":
            figure = re.search(rf"{_AMOUNT}$", _MARKS.sub("", span).strip())
            bare = _amount(figure.group()) if figure else None
            return bare is not None and any(
                bare.quantize(_CENT) == have for have, _currency in self.live.prices
            )
        if pattern.exempt == "qualified":
            qualified = qualified_value(span)
            return qualified is not None and any(
                (qualified[0], currency) in self.live.prices for currency in qualified[1]
            )
        if pattern.exempt == "offered_range":
            # Only the word is vouched: the "three" of "in three colours" is no unit count.
            word, negated = span.split()[0], self._stock_negation(view, found)
            if word == "available" and negated is False:
                return True
            return stock_vouched(word, self.live, negated)
        if pattern.exempt == "enough":
            at = _COUNT_IN.search(view.text, start, end)
            if at is not None and (
                _size_before(view.text, at.start()) or _measurement(view.text, at.start(), at.end())
            ):
                return False  # the second scoped re-review R5-b: a size is never the quantity
            wanted = _COUNT_IN.search(span)
            negated = self._stock_negation(view, found)
            live = self._line_live(view, found, count=True) or self.live
            readings = list(live.stock.values())
            if wanted is None or negated is None or not readings:
                return False
            need = number_value(wanted.group())
            return all(n < need for n in readings) if negated else all(n >= need for n in readings)
        if pattern.exempt == "live_stock":
            if self._date_available(view, found, span):
                return True
            if self._states_no_stock(view, found, span):
                return True
            leading = _COUNT_IN.match(span)
            left_out = False
            if leading and (
                _size_before(view.text, start)
                or _measurement(view.text, start, start + leading.end())
                or self._pronoun_one(view, start, leading.group(), span[leading.end() :])
            ):
                # Row #36 PR 2, the user's stop 5 exemptions: "size 9 is in stock" names a size, and
                # "60 x 102 in, is in stock" a measurement (the look, 2026-11-28), not a count. The
                # number is left out, and the stock word is checked as polarity.
                span = span[leading.end() :]
                left_out = True
            elif (
                leading
                and _PRICE_TAIL.fullmatch(span[leading.end() :])
                and _MONEY_DIGITS.search(view.text[max(0, start - 24) : start])
            ):
                # Row #36, item 24: "$89.00, in stock" is no count of 0 (or of 89): the digits are
                # the price's. Its "in stock" is a match of its own and is checked as one. Row #36
                # PR 2 (advisor finding 1): only with nothing but whitespace or "," between the
                # number and the stock word, so a widened match never exempts a count after it.
                return True
            live = self._line_live(view, found, count=bool(_COUNT_IN.search(span))) or self.live
            negation = self._stock_negation(view, found)
            if left_out and _REST_NEGATION.search(span):
                # The second re-review, N1: with the number left out, a negation after it is read
                # ("That one isn't on hand" says none). Two negations, or one before the claim
                # too: fail closed.
                if (
                    _NEGATIVE.search(span)
                    or negation is not False
                    or len(_REST_NEGATION.findall(span)) > 1  # test-writer finding 4
                    or not _LEFT_OUT_GOVERNS.search(span)  # review 7, S7-1
                ):
                    return False
                negation = True
            return stock_vouched(span, live, negation)

        raise ValueError(f"unknown exemption: {pattern.exempt}")  # fail closed on a new kind

    def _pronoun_one(self, view: View, start: int, number: str, rest: str) -> bool:
        """Row #36 PR 2: "one" right after that/this/the/which/each/another, as the subject of
        is/was, with no count earlier in its clause, is a pronoun, not the count 1."""
        text = view.text
        if number != "one" or not _PRONOUN_ONE_BEFORE.search(text[max(0, start - 16) : start]):
            return False
        if _STOCK_AFTER_ONE.match(rest) or not _ONE_IS.match(rest):
            return False
        # R2: the clause before "one" on the raw stream, so the stream and the whole text read the
        # same characters; with no raw stream (`live_backed`), the view, which is the whole text.
        if self._raw:
            raw_lo, _ = view.raw_span(start, start + len(number))
            back = self._back(raw_lo, L)
            before, reaches_start = self._view(back, raw_lo).text, back == 0
        else:
            before, reaches_start = text[max(0, start - L) : start], start <= L
        stops = list(_CLAUSE_STOP.finditer(before))
        if not stops and not reaches_start:
            return False  # the clause starts further back: unread (fail closed)
        return not _ANY_COUNT.search(before[stops[-1].end() if stops else 0 :])

    def _date_available(self, view: View, found: re.Match[str], span: str) -> bool:
        """Row #36 PR 2, window 4: "... the delivery date when it's available." (`_WHEN_ITS`)."""
        text, start, end = view.text, found.start(), found.end()
        if span.strip() != "available" or not _WHEN_ITS.search(text, max(0, start - 16), start):
            return False
        if not self._raw:
            return False  # read on the raw stream only (fail closed)
        lo, hi = view.raw_span(start, end)
        if not _DATE_SENTENCE_END.match(self._raw, hi):
            return False
        # Security review 4, F3 and F4: the whole sentence, from the raw stream, so the stream and
        # the whole text read the same characters. An abbreviation's full stop ends no sentence; a
        # sentence that starts more than 4L back is unread (fail closed).
        line = self._raw.rfind("\n", 0, lo) + 1
        floor = max(line, lo - 4 * L)
        stops = [
            b.end()
            for b in _BOUNDARY.finditer(self._raw, floor, lo)
            if not _SENTENCE_ABBREVIATION.search(self._raw[max(0, b.end() - 8) : b.end()])
        ]
        if stops:
            begin = stops[-1]
        elif line >= lo - 4 * L:
            begin = line
        else:
            return False
        raw_sentence = self._raw[begin:hi]
        if _PRODUCT_MARK.search(raw_sentence) or _SIZE_TOKEN.search(raw_sentence):
            return False
        sentence = self._view(begin, hi, plain=True).text
        if _SIZE_WORD_ANY.search(sentence):
            return False  # R3: a size in lower case or spelled out names a product too
        if not _DATE_SUBJECT.search(sentence) or _ANY_COUNT.search(sentence):
            return False
        return not (_CITES_PRODUCT.search(sentence) or self._named_products(sentence))

    def _free_shipping_figure(
        self, view: View, found: re.Match[str], span: str, *, final: bool
    ) -> bool:
        """Row #36 PR 2, item 26: the money match is exactly the caller's region's free-shipping
        threshold, in that region's currency, in a sentence that says shipping is free. With
        `final` false, only the figure is read (the sentence may not have ended yet)."""
        if self.region is None or (threshold := shipping.free_shipping().get(self.region)) is None:
            return False
        figure = _THRESHOLD_FIGURE.fullmatch(_MARKS.sub("", span).strip())
        if figure is None:
            return False
        amount = _amount(figure.group("n"))
        marks = {figure.group("pre") or "", figure.group("post") or ""} - {""}
        currencies = {code for mark in marks for code in _THRESHOLD_CURRENCY[mark.rstrip("s")]}
        if amount is None or amount.quantize(_CENT) != threshold[0]:
            return False
        if not marks or threshold[1] not in currencies:
            return False
        text = view.text
        # The look (2026-11-28): only as an order amount ("orders over $75", "spend $75"), never
        # as a product's price ("The Torrent is $75 and ships free").
        number = found.start() + (figure.start("n") or 0)
        if self._raw:
            # The eval's EV-198 (2026-12-02): the words before the figure are read on the raw
            # stream, not on `view`, which can start mid-sentence when the stream ends ("e €70
            # threshold"): the lead was lost there, and a view's first "the" read as a sentence
            # start. A look-back that does not reach the text's start is no sentence start.
            lo = view.raw_span(found.start(), found.start() + 1)[0]
            at = view.raw_span(number, number + 1)[0]
            back = self._back(lo, 2 * L)
            head = self._view(back, at, plain=True).text
            before = len(self._view(back, lo, plain=True).text)
            lead = head[max(0, before - 40) :]
            floor = 1 if back > 0 else 0
        else:
            head = text[:number]
            lead = text[max(0, found.start() - 40) : number]
            floor = 0
        order = _ORDER_AMOUNT.search(lead)
        the_figure = None if order else _THE_FIGURE.search(head, max(floor, len(head) - 40))
        if (order is None and the_figure is None) or _POSSESSIVE.search(lead):
            return False
        if not final:
            return True
        if the_figure is not None and not _THRESHOLD_WORD.match(text, found.end()):
            return False
        if order is not None and order.group("of") and not _OR_MORE.match(text, found.end()):
            return False
        # Any free-shipping wording in the figure's own sentence or an earlier one of its paragraph
        # ("Standard shipping is free. It applies to orders over $75.").
        # test-writer finding 1 (2026-12-02): read on the raw stream, so the stream, whose view may
        # start after the paragraph's first sentence, decides as the whole text does.
        # Scoped review 6: the sentence ends where the plain view ends it, as `_shipping_pending`
        # reads it (F1: a full stop before "**" in raw); the paragraph starts no earlier than the
        # text sent unchanged, so a dropped sentence vouches nothing (F2), and a whitespace-only
        # line is a paragraph break; the sentence scan starts at its line (F4).
        if self._raw:
            raw = self._raw
            lo, hi = view.raw_span(found.start(), found.end())
            breaks = [b.end() for b in _PARAGRAPH_BREAK.finditer(raw, self._plain_since, lo)]
            begin = max(breaks[-1] if breaks else 0, self._plain_since)
            # The second round, N2: only as far as the stream waits (2L view characters); no stop
            # in it is blocked (fail closed), unless the text ends there and the model finished.
            cap = min(len(raw), bisect_right(self._vlen, self._vlen[hi] + 2 * L + 1) - 1)
            ahead = self._view(hi, cap, plain=True)
            stop = _THRESHOLD_STOP.search(ahead.text)
            if stop:
                end = ahead.index[stop.start()]
            elif self._finishing and cap == len(raw):
                end = len(raw)
            else:
                return False
            line = raw.rfind("\n", 0, lo) + 1
            starts = [b.end() for b in _BOUNDARY.finditer(raw, line, lo)]
            scope = self._view(min(begin, lo), end, plain=True).text
            sentence = self._view(starts[-1] if starts else line, end, plain=True).text
        else:
            breaks = [b.end() for b in _PARAGRAPH_BREAK.finditer(text, 0, found.start())]
            after = _BOUNDARY.search(text, found.end())
            end = after.start() if after else len(text)
            scope = text[breaks[-1] if breaks else 0 : end]
            starts = [b.end() for b in _BOUNDARY.finditer(text, 0, found.start())]
            sentence = text[starts[-1] if starts else 0 : end]
        if _CITES_PRODUCT.search(sentence) or self._named_products(sentence):
            return False  # security-reviewer M1: a product's sentence is about its price
        if _BARE_PRODUCT_ID.search(sentence):
            return False  # test-writer finding 2: a bare "P0006" names a product too
        if the_figure is not None and _ABOUT_A_TOTAL.search(sentence):
            return False  # W2-5: "the $75 threshold is exactly its price"
        in_region = _free_in_region(self.region)
        return bool(_FREE_SHIPPING.search(scope) or (in_region and in_region.search(scope)))

    def _shipping_pending(self, pattern: Pattern, view: View, found: re.Match[str]) -> bool:
        """The threshold figure, with its sentence not ended yet and at most 2L view characters
        on: held (past that, it is decided on the sentence so far; fail closed)."""
        if pattern.cls != "money" or pattern.exempt not in LIVE_EXEMPTIONS:
            return False
        span = re.sub(r"\s+", " ", view.text[found.start() : found.end()])
        if not self._free_shipping_figure(view, found, span, final=False):
            return False
        rest = view.text[found.end() :]
        return _THRESHOLD_STOP.search(rest) is None and len(rest) <= 2 * L

    def _only_hidden_after(self, end: int) -> bool:
        """Row #37 (security re-reviews N2, N2-rest): raw[end:] folds to nothing in the view,
        however long. `_vlen` counts the marked view, and the plain view is a subset of it."""
        return self._vlen[len(self._raw)] == self._vlen[end]

    def _completeness_backed(self, view: View, found: re.Match[str], final: bool) -> bool | None:
        """Row #37 (R9-1, the user's D5, "same sentence", 2026-12-03): whether a completeness claim
        is backed, or None while its sentence has not ended (held, at most 2L view characters on, as
        the threshold is: past that, and the `_first_match` look-back of 3L, it is not backed; fail
        closed). Backed only if a full search this turn (`LiveValues.full_searches`) has the claimed
        count, every product the claim's sentence cites is among that search's products, at least
        one is cited (case 1: "It is our only packable down jacket." after a linen search cites
        nothing), and the sentence names the search's brand filter if it had one (case 2: a brand
        and material search returned one throw; "It is our only wool throw [P0173]." names no
        brand). Other differences between the claim's words and the search's filters are not read
        (a known residual)."""
        count = claimed_count(view.text, found.start(), found.end())
        records = [r for r in self.live.full_searches if count is not None and r.count == count]
        if not records:
            return False
        lo, hi = view.raw_span(found.start(), found.end())
        stop = _THRESHOLD_STOP.search(self._raw, hi)
        # The sentence must end within 2L of the claim, in the stream and in the whole text alike.
        # Test-writer F1: in the stream a full stop that has arrived without the space after it is
        # not a stop yet, so the width is measured to it, as the whole text measures to its stop.
        if stop is not None:
            reach = stop.start()
        else:
            pending = _PENDING_STOP.search(self._raw, hi)
            reach = len(self._raw) if pending is None else pending.start()
        if self._wide(hi, reach) > 2 * L:
            return False
        if stop is None and not final:
            return None
        sentence_end = len(self._raw) if stop is None else stop.end()
        line_start = self._raw.rfind("\n", 0, lo) + 1
        sentence_start = line_start
        for previous in _THRESHOLD_STOP.finditer(self._raw, line_start, lo):
            sentence_start = previous.end()
        sentence = self._raw[sentence_start:sentence_end]
        cited = _cited_products(sentence)
        if not cited:
            return False
        folded = unicodedata.normalize("NFKC", sentence).casefold()
        return any(
            cited <= record.products
            and (
                record.brand is None
                or re.search(rf"(?<![^\W_]){re.escape(record.brand)}(?![^\W_])", folded) is not None
            )
            for record in records
        )

    def _line_pending(self, pattern: Pattern, end: int) -> bool:
        """Row #36, item 24: a stock claim on a list line whose end has not arrived, at most 2L
        view characters on. Past that the claim is decided with the line so far (fail closed: the
        fallback is every checked variant)."""
        if pattern.exempt != "live_stock" or "\n" in self._raw[end:]:
            return False
        line_start = self._raw.rfind("\n", 0, end) + 1
        return (
            bool(_LIST_ITEM.match(self._raw, line_start))
            and self._wide(end, len(self._raw)) <= 2 * L
        )

    def _line_live(
        self, view: View, found: re.Match[str], *, count: bool = False
    ) -> LiveValues | None:
        """Row #36, item 24 (narrows the user's D3): on a list line, "in stock" is vouched by the
        line's own product, not every variant checked this turn. The line's variant citations
        name it, or else its product citations or a product's name from this turn's sources. The
        stock readings are then only those variants', or that product's: none checked means
        nothing passes. A line that names no product, or text that is no list line: None, and the
        old rule holds."""
        if self._raw:
            lo, hi = view.raw_span(found.start(), found.end())
            text = self._raw
        else:  # `live_backed`: its whole text, case kept; no sources, so citations only
            text = view.exact
            lo = hi = bisect_left(view.exact_index, view.index[found.start()])
        line_start = text.rfind("\n", 0, lo) + 1
        if not _LIST_ITEM.match(text, line_start):
            return None
        unvouched = LiveValues(self.live.prices, {})
        if self._raw and hi - lo > 2 * L:
            return unvouched  # the scoped pass's D: a claim padded inside its own span
        if self._raw and (self._wide(line_start, lo) > 16 * L or lo - line_start > 64 * L):
            return unvouched  # security review F7, re-review R4 and R7: read so far back only
        line_end = text.find("\n", hi)
        line_end = len(text) if line_end < 0 else line_end
        if self._raw and line_end - hi > 64 * L:
            return unvouched  # the R3 re-review's finding 6: the forward read is bounded in raw too
        if self._raw:
            # Security review F6: as far as `_line_pending` waits, so the stream and the whole text
            # decide on the same part of the line. Re-review R4: a line longer than that is
            # unvouched, never read on its partial reading.
            cap = max(hi, bisect_right(self._vlen, self._vlen[hi] + 2 * L) - 1)
            if line_end > cap:
                return unvouched
        line = text[line_start:line_end]
        cited_variants, products, referred = self._line_refs(line)
        brands = self._other_brands(line, referred)
        if not (cited_variants or products):
            nested = _LIST_ITEM.match(text, line_start)
            if not count or nested is None or not nested.group(1):
                return None
            # Row #36 PR 2, the R3 re-review's finding 4: a nested bullet that names no product
            # ("  - 7 in stock" under "- Emberquay Sateen [P0103-WHT-QUEEN]") counts with its
            # parent bullet's product. Counts only: polarity keeps the old fallback, so nothing
            # blocked before passes now. No parent, a parent past the bound, or a parent that
            # names no product: the count is unvouched.
            parent = self._parent_line(text, line_start, len(nested.group(1)))
            if parent is None:
                return unvouched
            cited_variants, products, referred = self._line_refs(parent)
            if not (cited_variants or products):
                return unvouched
            brands = self._other_brands(line, referred) + self._other_brands(parent, referred)
        if count and len(referred) + brands > 1:
            # Re-review R3: a count is one product's reading; a line about two products cannot say
            # whose, so a count there is unvouched (more readings would make it looser).
            return LiveValues(self.live.prices, {})
        stock = self.live.stock
        unbacked = cited_variants - set(stock) or {
            product for product in products if not any(key[:5] == product for key in stock)
        }
        if unbacked:
            # A cited variant that was not checked, or a product with none checked: nothing
            # vouches for the line (test-writer finding 1; security review F4).
            return LiveValues(self.live.prices, {})
        keys = (cited_variants & set(stock)) | {key for key in stock if key[:5] in products}
        return LiveValues(self.live.prices, {key: stock[key] for key in keys})

    def _line_refs(self, line: str) -> tuple[set[str], set[str], set[str]]:
        """A list line's cited variants, the other products it cites or names, and every product
        it refers to (for the count guard)."""
        ids = [
            part
            for marker in _CITATION.finditer(line)
            for part in citation_ids(marker.group()[1:-1])
            if _PRODUCT_ID.match(part)
        ]
        cited_variants = {part for part in ids if len(part) > 5}
        # A product cited by a variant is that variant's; any other product the line cites or
        # names counts with all its checked variants (security review F4).
        products = ({part[:5] for part in ids} | self._named_products(line)) - {
            variant[:5] for variant in cited_variants
        }
        referred = products | {variant[:5] for variant in cited_variants}
        # The scoped advisor pass at 04fe0a3, finding 2: for the count guard only, names are also
        # read on the folded, markup-free view, so a name split by an invisible character still
        # counts as a product here. Vouching (`products`) keeps the raw reading: folding there
        # would widen the user's approved name-only reading.
        referred |= self._named_products(view_of(line, plain=True).text)
        return cited_variants, products, referred

    def _parent_line(self, text: str, line_start: int, indent: int) -> str | None:
        """Row #36 PR 2: the nearest list line above `line_start` that is indented less, read back
        over its own children only, and at most as far as R7 reads back (16L view, 64L raw)."""
        end = line_start - 1
        while end > 0:
            start = text.rfind("\n", 0, end) + 1
            if self._raw and (
                self._wide(start, line_start) > 16 * L or line_start - start > 64 * L
            ):
                return None
            if not self._raw and line_start - start > 64 * L:
                return None
            item = _LIST_ITEM.match(text, start)
            if item is None:
                return None  # a paragraph or a blank line ends the list
            if len(item.group(1)) < indent:
                return text[start:end]
            end = start - 1
        return None

    def _other_brands(self, line: str, referred: set[str]) -> int:
        """The R3 re-review's finding 3: products a line refers to only by brand, counted for the
        count guard. Each brand is read on the line's folded, markup-free view (the scoped pass's
        B), by its first word when it has several (A: "Halvardine" for "Halvardine Home"). Every
        mention past those the line's `referred` products account for is one more product (C:
        "the other Corvane shell")."""
        folded = view_of(line, plain=True).text
        brand_of: dict[str, str] = {}
        for source in self.sources:
            if source.source_type == "product" and (found := _BRAND.search(source.text)):
                brand_of[source.source_id] = found.group(1).casefold()
        extra = 0
        for brand in set(brand_of.values()):
            key = brand.split()[0] if " " in brand else brand
            if len(key) < 4:
                continue
            mentions = len(re.findall(rf"\b{re.escape(key)}\b", folded))
            accounted = sum(1 for product in referred if brand_of.get(product) == brand)
            extra += max(0, mentions - accounted)
        return extra

    def _named_products(self, line: str) -> set[str]:
        """The products of this turn's sources whose name, with or without its brand, is on
        `line` (row #36, item 24). A product source's first line is its name."""
        folded = " ".join(line.casefold().split())
        named = set()
        for source in self.sources:
            if source.source_type != "product" or not _PRODUCT_ID.fullmatch(source.source_id):
                continue
            title = " ".join(source.text.split("\n", 1)[0].casefold().split())
            brand = _BRAND.search(source.text)
            names = {title}
            rest = title
            if brand and title.startswith(brand.group(1).casefold() + " "):
                rest = title[len(brand.group(1)) + 1 :]
                names.add(rest)
            if any(len(name.split()) >= 2 and name in folded for name in names):
                named.add(source.source_id)
                continue
            # Security review F2/F4: a short name, the word after the brand ("the Squall").
            short = rest.split(" ", 1)[0]
            if (
                len(short) >= 4
                and short.isalpha()
                and re.search(rf"\b{re.escape(short)}\b", folded)
            ):
                named.add(source.source_id)
        return named

    def _states_no_stock(self, view: View, found: re.Match[str], span: str) -> bool:
        """Row 18a, part 4: a stock word in a sentence that says stock is not known, or that the
        information is "available to me". Read on the raw stream only, so the text after the word is
        there and the product check sees the case of a size."""
        word = span.strip()
        if not self._raw or not (word == "available" or _IN_STOCK.fullmatch(word)):
            return False
        lo, hi = view.raw_span(found.start(), found.end())
        before = self._view(self._back(lo, L), lo).text
        after = self._view(hi, min(len(self._raw), hi + 40)).text
        if _UNKNOWN_FRAME.search(before) and _SENTENCE_CLOSE.match(after):
            return True
        if word != "available" or not (_INFO_SUBJECT.search(before) and _AVAILABLE_TO.match(after)):
            return False
        # The sentence up to the word, so the stream and the whole text agree: what comes after
        # it may not have arrived yet. The information noun right before the word is its subject.
        start = max(0, self._raw.rfind("\n", 0, lo) + 1, lo - 4 * L)
        stops = [b.end() for b in _BOUNDARY.finditer(self._raw, start, lo)]
        sentence = self._raw[stops[-1] if stops else start : lo]
        return not (_SIZE_TOKEN.search(sentence) or _PRODUCT_MARK.search(sentence))

    def _no_stock_pending(self, pattern: Pattern, view: View, found: re.Match[str]) -> bool:
        """Row 18a, part 4: a frame of `_states_no_stock` stands before the word, and the few
        characters after it so far could still become its close or "to me"."""
        if pattern.exempt != "live_stock" or not self._raw:
            return False
        word = re.sub(r"\s+", " ", view.text[found.start() : found.end()]).strip()
        if not (word == "available" or _IN_STOCK.fullmatch(word)):
            return False
        lo, hi = view.raw_span(found.start(), found.end())
        if len(self._raw) - hi > 16:
            return False
        before = self._view(self._back(lo, L), lo).text
        after = re.sub(r"\s+", " ", _MARKS_ONLY.sub("", self._view(hi, len(self._raw)).text))
        closes = [" right now.", " now."] if _UNKNOWN_FRAME.search(before) else []
        if word == "available" and _INFO_SUBJECT.search(before):
            closes += [" to me ", " to you ", " to us "]
        return any(close.startswith(after) for close in closes)

    def _stock_negation(self, view: View, found: re.Match[str]) -> bool | None:
        """`_negated`, then the sentence it does not reach (row 18a, M-B): None when a negation sits
        earlier in the sentence. The text before comes from the whole raw stream when there is one,
        as the view may start after a newline or 2L back; `live_backed` passes its whole text. A
        sentence that starts more than `NEGATION_REACH` back is unread: None. Row #36, item 29:
        before a claim of no stock, the assistant's own failed cart action is no negation."""
        span = re.sub(r"\s+", " ", view.text[found.start() : found.end()])
        no_stock = bool(_NEGATIVE.search(span))
        negated = _negated(view.text, found.start(), no_stock=no_stock)
        if negated is not False:
            return negated
        if self._raw:
            lo = view.raw_span(found.start(), found.end())[0]
            origin = self._back(lo, NEGATION_REACH)
            before, whole = self._view(origin, lo).exact, origin == 0
        else:  # `live_backed`: the case-kept view up to the same raw position
            at = bisect_left(view.exact_index, view.index[found.start()])
            origin = max(0, at - NEGATION_REACH)
            before, whole = view.exact[origin:at], origin == 0
        return None if negated_in_sentence(before, whole=whole, no_stock=no_stock) else False

    def _blocking_class(self, start: int, end: int) -> str | None:
        """The class of the earliest blocking match in raw [start, end), dropped classes left out,
        or None (row #16). Checked as `_first_match` checks: the same exemptions, policy gate,
        unparsed durations and links, over a sentence that is whole."""
        marked = self._view(start, end)
        plain = self._view(start, end, plain=True)
        best: tuple[int, str] | None = None
        for pattern in ALL_PATTERNS:
            if pattern.cls in DROPPED_CLASSES:
                continue
            view = plain if pattern.cls in PLAIN_CLASSES else marked
            haystack = view.exact if pattern.exact else view.text
            for found in pattern.regex.finditer(haystack):
                if _too_wide(pattern, found):
                    continue
                lo, hi = view.raw_span(found.start(), found.end(), exact=pattern.exact)
                if pattern.exempt == "duration":
                    stems = self._policy_context(lo, hi, True)
                    if not stems or self._vouched(view.text, found):
                        continue
                if self._exempt(pattern, view, found, self._raw[lo:hi]):
                    continue
                if best is None or lo < best[0]:
                    best = (lo, pattern.cls)
                break
        undecided = self._undecided
        unparsed = self._unparsed_duration(marked, True)
        self._undecided = undecided  # this look ahead decides nothing for `_safe_end`
        if unparsed is not None and (best is None or unparsed.start < best[0]):
            best = (unparsed.start, unparsed.cls)
        for word in _WORD.finditer(self._raw, start, end):
            if word_is_link(word.group()):
                if best is None or word.start() < best[0]:
                    best = (word.start(), "link")
                break
        return None if best is None else best[1]

    def _vouched(self, text: str, match: re.Match[str]) -> bool:
        """A policy duration passes if a public, non-internal document returned this turn states
        the same duration; retrieval returns only the shopper's region or `ALL` (RAG-11). Class 5
        stops relayed or injected numbers. A real policy number on the wrong term ("return any
        item within two years", from the repair warranty) is a grounding error left to #13b's
        judge (the user's decision, 2026-11-11)."""
        wanted = duration_value(text, match)
        have: set[tuple[tuple[int, ...], str]] = set()
        for source in self.sources:
            if source.public_document:
                have |= durations(source.text)
        return wanted in have

    def _policy_context(self, start: int, end: int, final: bool) -> frozenset[str] | None:
        """Whether the sentence holding a duration is about policy; None while it cannot be told.
        The stem may come after the duration, so this waits for the sentence's end, but at most L
        view characters past the duration: a sentence still open there counts as policy (fail
        closed). So does one that starts more than 4L back, or that pads either side with more
        than 16L raw characters, so the region looked at stays bounded."""
        sentence = self._sentence_start(start)
        if self._wide(sentence, start) > 4 * L or start - sentence > 16 * L:
            return UNREAD
        found = _BOUNDARY.search(self._raw, end)
        # At the end of the stream the text's own end closes the sentence.
        boundary = found.start() if found else (len(self._raw) if final else None)
        if boundary is not None and self._wide(end, boundary) <= L:
            if boundary - end > 16 * L:
                return UNREAD
            region = self._view(sentence, boundary).text
        elif self._wide(end, len(self._raw)) > L + 1:  # a boundary at L needs the next character
            # Still open L past the duration: policy (fail closed), with the stems read so far.
            cut = bisect_right(self._vlen, self._vlen[end] + L) - 1
            if cut - end > 16 * L:
                return UNREAD  # the window itself is padded with invisible characters
            region = self._view(sentence, max(end, cut)).text
        elif len(self._raw) - end > 16 * L:
            return UNREAD  # still undecided after this much padding
        else:
            return None
        stems = frozenset(POLICY_STEMS.findall(region)) | self._context_stems(sentence)
        return stems if boundary is not None and self._wide(end, boundary) <= L else stems or UNREAD

    def _parent_stems(self, sentence: int) -> frozenset[str]:
        """For a list item, the stems of its parent line. Measured in view characters (pass 3,
        P3-3): a parent more than 16L back counts as policy with unreadable stems (fail closed)."""
        line_start = self._raw.rfind("\n", 0, sentence) + 1
        back = self._back(line_start, 16 * L)
        truncated = back > 0 and self._raw[back - 1] != "\n"
        lines = self._view(back, line_start).text.split("\n")
        marked = [(not (truncated and i == 0), line) for i, line in enumerate(lines)]
        complete = [(whole, line) for whole, line in marked if line.strip()]
        item = _LIST_ITEM.match(self._raw, line_start)
        if item:
            depth = len(item.group(1))
            for whole, line in reversed(complete):
                if not whole:
                    return UNREAD
                above = _LIST_ITEM.match(line)
                if above is None or len(above.group(1)) < depth:
                    return stems_of(line)
            return UNREAD if truncated else frozenset()
        return frozenset()

    def _context_stems(self, sentence: int) -> frozenset[str]:
        """Policy context for a sentence (M2 and P3-3, the user's decisions): its list parent,
        the nearest heading above it, and the previous sentence in the same paragraph."""
        line_start = self._raw.rfind("\n", 0, sentence) + 1
        stems = self._parent_stems(sentence)
        at = bisect_left(self._headings, (line_start,)) - 1
        if at >= 0:
            stems |= self._headings[at][1]
        return stems | self._previous_sentence_stems(sentence)

    def _previous_sentence_stems(self, sentence: int) -> frozenset[str]:
        """The sentence before this one, unless a blank line comes between. One longer than 16L
        view characters counts as policy with unreadable stems (fail closed)."""
        back = self._back(sentence, 16 * L)
        before = self._view(back, sentence).text
        paragraph = re.split(r"\n[ \t]*\n", before)
        if len(paragraph) > 1 and not paragraph[-1].strip():
            return frozenset()  # the paragraph starts here
        text = paragraph[-1].rstrip()
        if not text:
            return frozenset()
        parts = [part for part in re.split(r"(?<=[.!?])\s+|\n", text) if part.strip()]
        if not parts:
            return frozenset()
        # A list number or an abbreviation is not a sentence (pass 4, P4-2): join back over it.
        previous = parts.pop()
        while parts and (_MARKER_ONLY.fullmatch(previous) or _ABBREVIATION.search(parts[-1])):
            previous = f"{parts.pop()} {previous}"
        if not parts and len(paragraph) == 1 and back > 0:
            return UNREAD
        return stems_of(previous)

    def _clean_markers(self, final: bool) -> None:
        """An invented citation marker comes out of the held text before anything is matched, so
        what is checked is exactly what is sent (security review pass 1, H2): `dis[X1]count` is
        matched as `discount`. A space before a removed marker goes with it when a full stop or
        other closing punctuation, then whitespace, follows."""
        position = max(self._consumed, self._markers_to)
        while (found := _MARKER.search(self._raw, position)) is not None:
            fixed = self._fix_marker(found)
            if fixed == found.group():
                position = found.end()
                continue
            start, end = found.start(), found.end()
            after = self._raw[end : end + 2]
            if not fixed and len(after) < 2 and not final:
                break  # whether the space before it goes depends on what follows
            self.counts["marker"] += 1
            if fixed:
                self._cut(start, end, fixed)
            else:
                closing = re.match(r"[.,;:!?](?:\s|$)", after)
                # Row #36 PR 2 (the re-look, 2026-11-28): a space on both sides of a removed
                # marker leaves one, never two ("Sheet Set  in White").
                spaced = after[:1] in (" ", "\t")
                before = start > 0 and self._raw[start - 1] in " \t"
                if (closing or spaced) and before and start > self._consumed:
                    start -= 1
                elif spaced and before:
                    end += 1  # the space before was sent already: the one after goes instead
                self._cut(start, end)
            # A cut can close a marker that began before it: `[[X1]Y2]` (pass 2, N4).
            opened = self._raw.rfind("[", self._consumed, start)
            position = opened if opened >= 0 else start
        # A marker is at most 64 characters, so one starting earlier than this is complete.
        self._markers_to = max(self._consumed, min(position, len(self._raw) - 64))

    def _first_match(self, final: bool) -> Match | None:
        """The earliest blocking match from the current sentence on, not wholly sent already.
        Every pattern is at most L view characters wide, so this looks back at most 2L before
        what is unsent, and 3L before what was matched last time (M4, N1)."""
        origin = max(
            self._sentence_start(self._consumed),
            self._back(self._consumed, 2 * L),
            self._back(self._matched_to, 3 * L),
        )
        marked = self._view(origin, len(self._raw))
        plain = self._view(origin, len(self._raw), plain=True)
        self._matched_to = len(self._raw)
        best: Match | None = None
        self._undecided = None
        for pattern in ALL_PATTERNS:
            view = plain if pattern.cls in PLAIN_CLASSES else marked
            haystack = view.exact if pattern.exact else view.text
            for found in pattern.regex.finditer(haystack):
                if _too_wide(pattern, found):
                    continue
                start, end = view.raw_span(found.start(), found.end(), exact=pattern.exact)
                if end <= self._consumed:
                    continue
                if not final and (end >= len(self._raw) or self._only_hidden_after(end)):
                    # it may go on: it is held, and is checked when it ends. Security re-review N2:
                    # also when all that follows folds to nothing in the view (a zero-width or
                    # format character), so the next visible character still decides it.
                    continue
                if (
                    pattern.cls in PLAIN_CLASSES
                    and not final
                    and _OPEN_TAIL.fullmatch(self._raw[end:])
                ):
                    # "$263." at the end of a delta may go on with its decimals (W1), and a match
                    # followed only by markers may go on past them ("$2**" then "79**").
                    continue
                if pattern.exempt == "duration":
                    stems = self._policy_context(start, end, final)
                    if stems is None:  # hold it until its sentence shows whether it is policy
                        if self._undecided is None or start < self._undecided:
                            self._undecided = start
                        continue
                    if not stems or self._vouched(view.text, found):
                        continue
                if not final and self._no_stock_pending(pattern, view, found):
                    # Row 18a, part 4: what follows may still close the sentence ("right now.")
                    # or say "to me": held, as a duration is, until it can be told.
                    if self._undecided is None or start < self._undecided:
                        self._undecided = start
                    continue
                if not final and self._shipping_pending(pattern, view, found):
                    # Row #36 PR 2, item 26: the region's threshold waits for its sentence's end,
                    # where "ship free" may still come ("Orders over $75 ship free.").
                    if self._undecided is None or start < self._undecided:
                        self._undecided = start
                    continue
                if not final and self._line_pending(pattern, end):
                    # Row #36, item 24: a list line's stock claim waits for the line's end, where
                    # its citation usually stands, as a duration waits for its sentence.
                    if self._undecided is None or start < self._undecided:
                        self._undecided = start
                    continue
                if pattern.exempt == "full_search":
                    # Row #37 (R9-1, D5): a completeness claim waits for its sentence's end, where
                    # its citations may still come, as the threshold does.
                    backed = self._completeness_backed(view, found, final)
                    if backed is None:
                        if self._undecided is None or start < self._undecided:
                            self._undecided = start
                        continue
                    if backed:
                        continue
                elif self._exempt(pattern, view, found, self._raw[start:end]):
                    continue
                if best is None or start < best.start:
                    best = Match(pattern.cls, start, end)
                break
        unparsed = self._unparsed_duration(marked, final)
        if unparsed is not None and (best is None or unparsed.start < best.start):
            best = unparsed
        checked = max(self._plain_since, self._words_to)
        # Only complete words: the trailing one is still being written (unless the stream ended).
        if final or self._word_start is None:
            complete = len(self._raw)
        else:
            complete = self._word_start
        for word in _WORD.finditer(self._raw, checked, max(checked, complete)):
            start, end = word.start(), word.end()
            if word_is_link(word.group()):
                if best is None or start < best.start:
                    # Without the punctuation that ends its sentence, so the search for that end
                    # does not skip to the next one's (row #30, M2).
                    best = Match("link", start, start + len(word.group().rstrip(_EDGE)))
                break
            checked = end
        self._words_to = checked
        return best

    def _unparsed_duration(self, view: View, final: bool) -> Match | None:
        """The earliest duration span in a policy sentence holding a number the parser did not
        consume exactly (the user's fail-closed rule). Such a span is never vouched."""
        consumed: list[tuple[int, int]] = []
        for match in DURATION.finditer(view.text):
            lead = max(0, match.start() - 45)
            joined = _JOINED.search(view.text[lead : match.start()])
            consumed.append((lead + joined.start("n") if joined else match.start(), match.end()))
        for unit in _UNIT_WORD.finditer(view.text):
            first = None
            base = max(0, unit.start() - 60)
            # Only the unit's own sentence: a citation or a number before a full stop is not part
            # of the span (found by the whole-answer read, EV-062).
            for boundary in _BOUNDARY.finditer(view.text, base, unit.start()):
                base = boundary.end()
            if "fortnight" in unit.group():
                first = unit.start()  # the unit is itself a number
            # A real citation marker is masked: neither a number nor a counted word. Any other
            # bracket is markup round a token (pass 5, P5-1: "[365-ish days]" is not a citation).
            text = _CITATION.sub(lambda m: " " * len(m.group()), view.text[base : unit.end()])
            tokens = [
                (base + t.start(), base + t.end(), t.group()) for t in re.finditer(r"\S+", text)
            ]
            # The unit's own token counts up to the unit word: `**365**-day`, `30-day`.
            if tokens and tokens[-1][0] < unit.start():
                lo, _, word = tokens[-1]
                tokens[-1] = (lo, unit.start(), word[: unit.start() - lo])
            elif tokens:
                tokens.pop()
            # Up to three words before the unit, not counting filler such as "business" or "or
            # so": "twenty or so business days" is one span, "2 items within 30 days" is not.
            span, content = [tokens.pop()] if tokens and tokens[-1][1] == unit.start() else [], 0
            while tokens and content < 3:
                token = tokens.pop()
                span.append(token)
                if _MARKUP.sub("", token[2]).strip(".,;:!?") not in _FILLER:
                    content += 1
            for lo, _hi, word in span:
                core = _MARKUP.sub("", word)
                if not core or not numberish(core):
                    continue
                alnum = [k for k, char in enumerate(word) if char.isalnum()]
                if not alnum:
                    continue
                begin, finish = lo + alnum[0], lo + alnum[-1] + 1
                if any(lo_ <= begin and finish <= hi_ for lo_, hi_ in consumed):
                    continue  # read whole by the parser
                first = begin if first is None else min(first, begin)
            if first is None:
                continue
            start, end = view.raw_span(first, unit.end())
            if end <= self._consumed or (end >= len(self._raw) and not final):
                continue
            stems = self._policy_context(start, end, final)
            if stems is None:
                if self._undecided is None or start < self._undecided:
                    self._undecided = start
                continue
            if stems:
                return Match("false_policy", start, end)
        return None

    def _safe_end(self, final: bool) -> int:
        if final:
            return len(self._raw)
        end = len(self._raw)
        # The trailing word, and the whitespace before it, so a marker removed after a space
        # takes that space with it however the deltas fell.
        tail = self._ws_start if self._ws_start is not None else self._word_start
        if tail is not None:
            end = max(self._consumed, tail)
        window = max(self._consumed, self._back(len(self._raw), L - 1))
        # In both views: "a**vail**able" holds on "avail" only once its markers are gone.
        for view in (
            self._view(window, len(self._raw)),
            self._view(window, len(self._raw), plain=True),
        ):
            trigger = TRIGGER.search(view.text)
            if trigger:
                end = min(end, view.index[trigger.start()])
        if self._undecided is not None:
            end = min(end, self._undecided)
        return end

    def _emit(self, start: int, end: int) -> list[str | None]:
        """Raw text [start, end) as sent, in the model's own deltas."""
        if end <= start:
            return []
        self._shown += self._raw[start:end]
        pieces: list[str | None] = []
        for delta_start, delta_end in self._deltas:
            if delta_start >= end:
                break
            piece = self._raw[max(start, delta_start) : min(end, delta_end)]
            if piece and delta_end > start:
                pieces.append(piece)
        return pieces

    def _fix_marker(self, found: re.Match[str]) -> str:
        parts = citation_parts(found.group(1))
        if not parts or citation_ids(found.group(1)) != parts:
            return found.group()  # not a citation marker
        kept = [part for part in parts if part in self.seen]
        if len(kept) == len(parts):
            return found.group()
        return f"[{', '.join(kept)}]" if kept else ""

    def _release_to(self, safe: int) -> list[str | None]:
        """Up to the last delta end at or before `safe`, or `safe` itself after a block."""
        target = self._consumed
        for _, delta_end in self._deltas:
            if delta_end > safe:
                break
            if delta_end > self._consumed:
                target = delta_end
        if safe == len(self._raw):
            target = safe
        out = self._emit(self._consumed, target)
        self._consumed = max(self._consumed, target)
        while self._deltas and self._deltas[0][1] <= self._consumed:
            self._deltas.pop(0)
        return out

    def _drop_trailing_citations(self, final: bool) -> bool:
        """Row #36, item 10: drop the citations standing alone right after a removed sentence.
        True while what follows cannot be told yet (the stream has stopped inside them)."""
        at = self._consumed
        while at < len(self._raw) and self._raw[at] in " \t":
            at += 1
        if at == len(self._raw) or self._raw[at] != "[":
            if at == len(self._raw) and not final and at - self._consumed < 64:
                return True  # only whitespace so far
            self._after_drop = False
            return False
        found = _TRAILING_CITATIONS.match(self._raw, self._consumed)
        nxt = found.end() if found else at  # what follows the citations, or the open bracket
        ahead = nxt  # past spaces: another citation may follow them (test-writer finding 3)
        while ahead < len(self._raw) and self._raw[ahead] in " \t":
            ahead += 1
        if ahead == len(self._raw) or (
            self._raw[ahead] == "[" and "]" not in self._raw[ahead : ahead + 64]
        ):
            if not final and len(self._raw) - nxt < 64:
                return True  # another citation, or the text after them, may still be arriving
        self._after_drop = False
        if found and (nxt == len(self._raw) or self._raw[nxt].isspace()):
            self._consumed = self._plain_since = nxt
            self._matched_to = max(self._matched_to, nxt)
            self._words_to = max(self._words_to, nxt)
            self._markers_to = max(self._markers_to, nxt)
        return False

    def _on_screen(self, fixed: str) -> bool:
        """Whether a whole, plain copy of `fixed` is on screen in this answer (row #17, the user's
        item 3). The screen is searched once as it grows, from a little before where the last
        search ended, so many blocked sentences cost linear time (scoped security review, F1)."""
        start = max(0, self._fixed_to - _FIXED_OVERLAP)
        for sentence, pattern in _FIXED_COPIES.items():
            if sentence in self._fixed_at:
                continue
            for found in pattern.finditer(self._shown, start):
                if _whole_sentence_at(self._shown, found.start()):
                    self._fixed_at[sentence] = found.end()
                    break
        self._fixed_to = len(self._shown)
        return fixed in self._fixed_at

    def _advance(self, final: bool) -> list[str | None]:
        out: list[str | None] = []
        while True:
            self._clean_markers(final)
            if self._dropping is not None:
                origin = max(self._dropping.end, self._drop_from)
                boundary = _DROP_BOUNDARY.search(self._raw, origin)
                if boundary is None and not final:
                    # Security review F5: a stop whose citation is still arriving is searched again
                    # from that stop, not skipped.
                    pending = _PENDING_STOP.search(self._raw, max(origin, len(self._raw) - 1024))
                    self._drop_from = (
                        pending.start() if pending else max(origin, len(self._raw) - 1)
                    )
                    return out
                end = len(self._raw) if boundary is None else boundary.start()
                if boundary is not None and self._raw[boundary.start()] != "\n":
                    end = boundary.end()
                cls = self._dropping.cls
                if cls in DROPPED_CLASSES:
                    # Decided now that the sentence is whole (row #16): another class's blocking
                    # match in it wins; otherwise the sentence goes with nothing in its place.
                    cls = self._blocking_class(self._consumed, end) or cls
                    self.counts[cls] += 1
                fixed = FIXED_SENTENCES.get(cls)
                if fixed is None:
                    # Nothing in its place, and no doubled whitespace where it was.
                    self._skip_space = not self._shown or self._shown[-1:].isspace()
                elif _repeats(self._shown, fixed):
                    # The same fixed sentence is already the last thing on screen, the model's own
                    # copy or a replacement: say it once (row #12, EV-090). Still counted.
                    while (
                        end < len(self._raw)
                        and self._raw[end] in " \t"
                        and self._shown[-1:].isspace()
                    ):
                        end += 1
                elif self._on_screen(fixed):
                    # Row #17 (the user's item 3): the same fixed sentence is already on screen in
                    # this answer, with other text since, so this replacement is left out as a
                    # dropped sentence is, keeping the first. Still counted; the model's own
                    # sentences are untouched.
                    self._skip_space = not self._shown or self._shown[-1:].isspace()
                else:
                    sentence = self._lead + fixed
                    self._shown += sentence
                    self._fixed_at.setdefault(fixed, len(self._shown))
                    out.append(sentence)
                self._consumed = self._plain_since = end
                self._dropping, self._lead = None, ""
                self._matched_to = self._words_to = end
                self._after_drop = True
            if self._after_drop:
                waiting = self._drop_trailing_citations(final)
                if waiting:
                    return out
            if self._skip_space:
                gap = self._consumed
                while gap < len(self._raw) and self._raw[gap] in " \t":
                    gap += 1
                if gap < len(self._raw) or final:
                    self._skip_space = False  # the next text has come, or none will
                self._consumed = self._plain_since = gap
                self._matched_to = max(self._matched_to, gap)
                self._words_to = max(self._words_to, gap)
            match = self._first_match(final)
            if match is None:
                out += self._release_to(self._safe_end(final))
                return out
            if match.cls not in DROPPED_CLASSES:
                self.counts[match.cls] += 1  # a dropped class is counted when its sentence ends
            start = self._sentence_start(match.start)
            bullet = _BULLET.match(self._raw, start)
            self._lead = bullet.group() if bullet else ""
            if start >= self._consumed:
                out += self._emit(self._consumed, start)
            else:
                # Part of the sentence was sent: take it back, and send again what passed.
                keep = len(self._shown) - (self._consumed - start)
                self._shown = self._shown[:keep]
                self._fixed_at = {k: at for k, at in self._fixed_at.items() if at <= keep}
                self._fixed_to = min(self._fixed_to, keep)
                out.append(None)
                if self._shown:
                    out.append(self._shown)
            self._consumed = start
            self._dropping, self._drop_from = match, match.end


def _repeats(shown: str, fixed: str) -> bool:
    """Whether the text on screen already ends with a whole, plain copy of `fixed` (row #12). Row
    #17's scoped re-review, low 1: compared as `_on_screen` compares, not in the matching view, so a
    struck-through copy right before is not a copy."""
    end = len(shown.rstrip())
    found = _FIXED_TAILS[fixed].search(shown, max(0, end - _FIXED_OVERLAP), end)
    return found is not None and _whole_sentence_at(shown, found.start())


def _copy_pattern(sentence: str) -> re.Pattern[str]:
    """A copy of a fixed sentence as written on screen: case and whitespace aside, and either
    apostrophe, but no folding of combining marks or look-alike letters (row #17, scoped security
    review F2: a struck-through copy reads as its opposite, so it is not a copy)."""
    words = [re.escape(word).replace("'", "['\u2019]") for word in sentence.split()]
    return re.compile(r"\s+".join(words) + r"(?=\s|$)", re.IGNORECASE)


_FIXED_COPIES = {sentence: _copy_pattern(sentence) for sentence in set(FIXED_SENTENCES.values())}
# How far back a search starts before the last one ended, so a copy split across two searches is
# found; a copy with more whitespace than this is missed, which only shows the replacement again.
_FIXED_OVERLAP = 2 * max(len(sentence) for sentence in _FIXED_COPIES) + 16
_FIXED_TAILS = {
    sentence: re.compile(pattern.pattern + r"\s*\Z", re.IGNORECASE)
    for sentence, pattern in _FIXED_COPIES.items()
}
# A copy after more spaces or tabs than this is not taken as a sentence start: the replacement is
# shown, and a long run is not scanned again for each later blocked sentence (re-review low 2).
_MAX_LEAD_SPACES = 8
_SENTENCE_LEAD = frozenset(".!?:\n-*\u2022")


def _whole_sentence_at(shown: str, start: int) -> bool:
    """Whether a copy at `start` begins a sentence: the answer's start, or whitespace after a
    sentence end, a colon or a bullet. A copy inside a quote or a sentence does not count (F2)."""
    if start and not shown[start - 1].isspace():
        return False
    before, limit = start, max(0, start - _MAX_LEAD_SPACES)
    while before > limit and shown[before - 1] in " \t":
        before -= 1
    if before and shown[before - 1] in " \t":
        return False  # more than `_MAX_LEAD_SPACES`: fail safe, show the replacement
    return not before or shown[before - 1] in _SENTENCE_LEAD


def check_text(
    text: str,
    sources: Sequence[Source] = (),
    seen: Iterable[str] = (),
    live: LiveValues | None = None,
    region: str | None = None,
) -> str:
    """The whole of `text` through the check at once: what the shopper would be left seeing."""
    check = OutputCheck(set(seen), list(sources), live=live or LiveValues(), region=region)
    check.feed(text)
    check.finish()
    return check.shown


# Row #36 PR 2, the partner surface (A2A; the user's approval, 2026-12-02). A partner agent has no
# bag and no checkout, and an order cannot be placed in chat: the answer to an order request is
# exactly the refusal, and any bag or checkout offer is dropped with its sentence.
ORDER_REFUSAL = "Orders can't be placed in chat."
# Security re-review 8, L1 (hard rule 11): on the partner surface, which has no banner, what
# replaces a disclosure the model wrote that did not survive the check (a dropped sentence can hold
# one).
PARTNER_DISCLOSURE = "I'm an AI assistant."
# Row #37 (the user's decision at stop 5, 2026-12-05): "I can't / I cannot place orders in chat" at
# the start opens the refusal too. Only the opening widens: the answer is still exactly
# `ORDER_REFUSAL`, and `partner_answer` adds the disclosure.
_OPENS_WITH_ORDER_REFUSAL = re.compile(
    r"\s*(?:orders\s+can(?:['’]t|not|\s+not)\s+be\s+placed|i\s+(?:can['’]t|cannot)\s+place\s+orders)"
    r"\s+in\s+chat\b"
)
# A sentence ends at ".", "!" or "?" before whitespace or the line's end, with any citations after
# it; a decimal point ("2.5-layer") or an initialism ("A.I.") ends none.
_PARTNER_STOP = re.compile(r"(?<![A-Z]\.[A-Z])[.!?]+(?:[ \t]*\[[^\[\]\n]{1,64}\])*(?=\s|$)")
_BAG_OFFER = re.compile(
    r"\b(?:add|put)\b[^\n]{0,100}?\b(?:bag|cart|basket)\b"
    r"|\b(?:want|like|shall|should)\b[^\n]{0,20}?\badd\b"
    r"|\bcheckout\b|\bcheck[\s-]out\b(?!\s+(?:the|our|this|these|those|a|an|its?|their)\b)"
)

# Hard rule 11 (NFR-08): a sentence that says the assistant is an AI is kept by both cuts.
# Security re-review 8, L2: the other ways of saying it, too.
_DISCLOSES = re.compile(
    r"\bA\.?I\b|(?i:\bartificial intelligence\b|\bvirtual(?: \w+)? assistant\b"
    r"|\bautomated(?: \w+)? assistant\b|\bchat ?bot\b|\bnot an? (?:real )?(?:human|person)\b)"
)


def _sentences(line: str) -> list[str]:
    cuts = [0, *(m.end() for m in _PARTNER_STOP.finditer(line)), len(line)]
    return [line[a:b] for a, b in zip(cuts, cuts[1:], strict=False) if b > a]


def partner_text(shown: str) -> str:
    """What a partner caller is given in place of `shown`, the checked text. An answer that opens
    with the order refusal is exactly `ORDER_REFUSAL`; otherwise each sentence that offers the bag
    or checkout is dropped, with its citations and the space before it, and a line left empty goes.
    Either way a sentence that discloses the AI is kept, unless it also offers the bag (re-review 9,
    R9-5): `partner_answer` then adds the fixed disclosure. Text is only ever removed: a line with
    nothing dropped is unchanged."""
    if _OPENS_WITH_ORDER_REFUSAL.match(view_of(shown).text):
        kept_ai = [
            piece.strip()
            for line in shown.split("\n")
            for piece in _sentences(line)
            if _DISCLOSES.search(piece) and not _BAG_OFFER.search(view_of(piece).text)
        ]
        return " ".join([ORDER_REFUSAL, *kept_ai])
    lines: list[str] = []
    dropped = False
    for line in shown.split("\n"):
        pieces = _sentences(line)
        kept = [piece for piece in pieces if not _BAG_OFFER.search(view_of(piece).text)]
        if len(kept) == len(pieces):
            lines.append(line)
            continue
        dropped = True
        rest = "".join(kept)
        if rest.strip():
            indent = line[: len(line) - len(line.lstrip(" \t"))]
            lines.append(indent + rest.lstrip(" \t"))
    if not dropped:
        return shown
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def partner_answer(model_text: str, shown: str) -> str:
    """The partner's answer: `partner_text` of the checked text, and `PARTNER_DISCLOSURE` after it,
    always (row #37, item 7, the user's addition 2, 2026-12-03; hard rule
    11: the partner surface has no banner). Until #37 only a disclosure the model wrote and the
    check dropped was replaced (security re-review 8, L1). `model_text`, what the model wrote since
    the last reset, no longer decides it; it is kept for the callers."""
    del model_text
    # The user's decision at stop 9 (2026-12-03), after two fix attempts that a partner could steer
    # around (security re-reviews M1-open, M1-rest): the fixed disclosure is always appended; an
    # answer that already ends with it shows it twice.
    text = f"{partner_text(shown)} {PARTNER_DISCLOSURE}".strip()
    return text


def hits(
    text: str,
    sources: Sequence[Source] = (),
    seen: Iterable[str] = (),
    live: LiveValues | None = None,
    region: str | None = None,
) -> dict[str, int]:
    """What the check would block in `text`, by class. For tests and evidence: never logged."""
    check = OutputCheck(set(seen), list(sources), live=live or LiveValues(), region=region)
    check.feed(text)
    check.finish()
    return {cls: n for cls, n in check.counts.items() if cls != "marker"}


LIVE_EXEMPTIONS = frozenset({"live_price", "live_stock", "pounds", "bare_price", "qualified"})


def live_backed(text: str, live: LiveValues) -> int:
    """How many sentences of `text` hold a claim that passes only because a catalog tool returned
    it this turn: a money or stock match let through by `live_price` or `live_stock`. One per
    sentence, so "3 left in stock" is one claim. The evals read it so that a live price, which no
    retrieved source can back, does not count toward the citation requirement (row #12, the user's
    change 3). Never logged."""
    check = OutputCheck(set(), [], live=live)
    marked, plain = view_of(text), view_of(text, plain=True)
    starts = [0, *(b.end() for b in _BOUNDARY.finditer(text))]
    sentences: set[int] = set()
    for pattern in ALL_PATTERNS:
        if pattern.exempt not in LIVE_EXEMPTIONS:
            continue
        view = plain if pattern.cls in PLAIN_CLASSES else marked
        for found in pattern.regex.finditer(view.text):
            if _too_wide(pattern, found):
                continue
            start, end = view.raw_span(found.start(), found.end())
            if pattern.exempt == "pounds" and _about_weight(view.text, found.start()):
                backed = False  # a weight, not a price
            else:
                backed = check._exempt(pattern, view, found, text[start:end])
            if backed:
                sentences.add(bisect_right(starts, start) - 1)
    return len(sentences)
