"""Turns messy episode file names into (title, season, part, episode, platform)."""
import os
import re
from difflib import SequenceMatcher

DEVA = str.maketrans("०१२३४५६७८९", "0123456789")
JUNK = re.compile(
    r"\b(2160p|1440p|1080p|720p|540p|480p|360p|240p|4k|uhd|fhd|hd|hdrip|web[ -]?dl|web[ -]?rip|webrip|"
    r"bluray|x26[45]|h ?26[45]|hevc|avc|10bit|aac(?: ?\d ?\d)?|ddp?\d? ?\d?|ac3|esubs?|msubs?|"
    r"hindi|uncut|unrated|web series|webseries|originals?|complete|official|www \S+ \S+)\b", re.I)
SEASON = r"(?:season|सीजन|सीज़न|s)"
PART = r"(?:part|pt|भाग|p)"
EPISODE = r"(?:episodes?|epi|ep|एपिसोड|एपीसोड|e)"
B, A = r"(?<![^\W\d_])", r"(?!\d)"
R_SEASON = re.compile(B + SEASON + r" ?(\d{1,2})" + A, re.I)
R_PART = re.compile(B + PART + r" ?(\d{1,2})" + A, re.I)
R_EP = re.compile(B + EPISODE + r" ?(\d{1,3})" + A, re.I)
R_X = re.compile(r"(?<!\d)(\d{1,2})x(\d{1,3})(?!\d)", re.I)


def key(text):
    """Spelling-tolerant key: Kaali/Kali, Pehredaar/Pehredar, Biwi/Bivi all agree."""
    t = re.sub(r"[^\w\u0900-\u097f]|_", "", text.lower().translate(DEVA))
    for a, b in (("ee", "i"), ("oo", "u"), ("w", "v"), ("ph", "f"), ("z", "j")):
        t = t.replace(a, b)
    return re.sub(r"([a-z])\1+", r"\1", t)


def similar(a, b):
    return SequenceMatcher(None, a, b).ratio()


def _clean(s):
    s = s.translate(DEVA)
    s = re.sub(r"[\[\](){}._\-–—|+~,]+", " ", s)
    s = JUNK.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()


# Many platform names are ordinary words (Hunt, Feel, Rangeen), so a bare one at the
# start of a file name only counts when it can't be part of a title.
DISTINCT = {"ullu", "altt", "primeplay", "atrangii", "kooku", "voovi", "cineprime", "hitprime"}


def _find_platform(text, platforms, raw=""):
    """Looks in [brackets], at the start (distinctive names only) and after the episode number."""
    tags = [key(a or b) for a, b in re.findall(r"\[([^\]]+)\]|\(([^)]+)\)", raw)]
    for name in sorted(platforms, key=len, reverse=True):
        pat = r"\s*".join(re.escape(w) for w in name.split())
        if key(name) in tags:
            return name, re.sub(r"\s+", " ", re.sub(r"\b%s\b" % pat, " ", text, count=1, flags=re.I)).strip()
        if " " in name or name.lower() in DISTINCT:
            m = re.match(r"%s\b\s*(?=\S)" % pat, text, re.I)
            if m:
                return name, text[m.end():]
        m = re.search(r"(?<=\d)\s+%s$" % pat, text, re.I)
        if m:
            return name, text[:m.start()]
    return None, text


def _numbers(s):
    out, spans = {"season": None, "part": None, "episode": None}, []
    m = R_X.search(s)
    if m:
        out["season"], out["episode"] = int(m[1]), int(m[2])
        spans.append(m.span())
    for name, rx in (("season", R_SEASON), ("part", R_PART), ("episode", R_EP)):
        if out[name] is None:
            m = rx.search(s)
            # S01E03: the E follows a digit, which the B guard allows
            if m:
                out[name] = int(m[1])
                spans.append(m.span())
    return out, spans


def parse(relpath, platforms=()):
    folders, base = os.path.split(relpath)
    folders = [f for f in folders.replace("\\", "/").split("/") if f]
    raw = _clean(os.path.splitext(base)[0])
    platform, s = _find_platform(raw, platforms, base)
    nums, spans = _numbers(s)
    first = min((a for a, _ in spans), default=len(s))
    title = s[:first].strip()

    # "03.mp4" inside a series folder
    if not spans and re.fullmatch(r"\d{1,3}", s) and folders:
        nums["episode"], title = int(s), ""

    # A bare "Episode 3.mp4" takes its title from the folders above it.
    for folder in reversed(folders):
        f = _clean(folder)
        fp, f = _find_platform(f, platforms, folder)
        if fp is None:
            fp = next((p for p in platforms if key(p) == key(f)), None)
            if fp:
                f = ""
        platform = platform or fp
        fn, fs = _numbers(f)
        for k in ("season", "part"):
            if nums[k] is None:
                nums[k] = fn[k]
        if not title:
            title = f[:min((a for a, _ in fs), default=len(f))].strip()

    # "Pehredaar 3 Ep 2": a trailing number is the season
    m = re.fullmatch(r"(.*\D) (\d{1,2})", title)
    if m and nums["season"] is None and nums["episode"] is not None:
        title, nums["season"] = m[1].strip(), int(m[2])
    return {"title": title, "platform": platform, **nums}


def gaps(episodes, expected=None):
    """episodes: iterable of (season, part, episode). Returns readable missing labels.

    Parts that carry on numbering (1-3, then 4-6) are treated as one run;
    parts that restart at 1 are checked separately. expected ({season: count})
    also reveals episodes missing from the end.
    """
    seasons = {}
    for s, p, e in episodes:
        if e:
            seasons.setdefault(s or 1, {}).setdefault(p or 0, set()).add(e)
    out = []
    for s, parts in sorted(seasons.items()):
        groups = [(p, v) for p, v in sorted(parts.items())]
        total = sum(len(v) for _, v in groups)
        merged = set().union(*(v for _, v in groups))
        if len(merged) == total:
            groups = [(0, merged)]
        for p, v in groups:
            last = max(v)
            if p == 0:
                last = max(last, int((expected or {}).get(str(s), 0)))
            for e in range(1, last + 1):
                if e not in v:
                    out.append(f"S{s:02d}" + (f" Part {p}" if p else "") + f" E{e:02d}")
    return out
