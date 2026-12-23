#!/usr/bin/env python3
"""Build catalog/community.json from the awesome-daily-minigames list.

Source: https://github.com/guilyx/awesome-daily-minigames (data/games.yml),
licensed CC0-1.0 — public domain, no attribution or share-alike strings, so it
can feed a commercial app.

The result is a SEPARATE document from catalog.json: the app fetches it only
when "Community puzzles" is switched on in Settings → Experimental, and its
games are marked so they read as unvetted. Games already in the app are skipped — matched on the FULL host, so the
several games sharing daily-game.page are told apart by subdomain — and so are
Reddit-hosted ones, which don't work in an embedded web view. A skipped
duplicate says so on stderr; read the weekly run's log alongside the diff.

    python3 catalog/build_community.py --out catalog/community.json

Run it in CI weekly; review the diff before merging — the upstream list takes
community pull requests and nobody here has played most of these.
"""
import argparse
import pathlib
import datetime as dt
import json
import re
import sys
import urllib.request

SOURCE = "https://raw.githubusercontent.com/guilyx/awesome-daily-minigames/master/data/games.yml"

# awesome-daily-minigames category id -> Puzzlement category.
CATEGORY = {
    # awesome-daily-minigames category id -> Puzzlement PuzzleCategory raw value.
    "word-guessing": "Word",
    "word-connections": "Word",
    "word-grids": "Word",
    "crosswords": "Crossword",
    "numbers-math": "Numbers",
    "logic": "Logic",
    "geography": "Geography",
    "history": "Trivia",
    "music": "Music",
    "movies-tv": "Movie & TV",
    "sports": "Sports",
    "video-games": "Trivia",
    "trivia": "Trivia",
    "visual": "Visual",
    "science-nature": "Science",
    "arcade": "Logic",
    "board-card": "Logic",
    "hubs": "Word",
}

# Fallback emoji per Puzzlement category — matches PuzzleCategory.emoji in the
# app, so a community game without a usable favicon still looks like its genre
# rather than one of 175 identical puzzle pieces.
EMOJI = {
    "Word": "\U0001F524", "Spelling": "\U0001F41D", "Trivia": "\u2753",
    "Logic": "\U0001F914", "Numbers": "\U0001F522", "Sudoku": "9\uFE0F\u20E3",
    "Crossword": "\u25FB\uFE0F", "Cryptic": "\U0001F575\uFE0F",
    "Visual": "\U0001F5BC\uFE0F", "Music": "\U0001F3B5", "Sports": "\u26BD",
    "Geography": "\U0001F30D", "Science": "\U0001F52C", "Movie & TV": "\U0001F3AC",
}

FIELD_RE = {k: re.compile(rf"^\s*-?\s*{k}: (.*)$", re.M) for k in
            ("name", "url", "category", "platform", "description")}
TAGS_RE = re.compile(r"^\s*tags: \[(.*)\]", re.M)


def registrable(url: str) -> str:
    host = re.sub(r"^https?://", "", url).split("/")[0].lower()
    host = host[4:] if host.startswith("www.") else host
    return host


def parse(yaml_text: str) -> list[dict]:
    games = []
    for block in re.split(r"\n(?=- name:)", yaml_text):
        if not block.lstrip().startswith("- name:"):
            continue
        g = {}
        for key, rx in FIELD_RE.items():
            m = rx.search(block)
            if m:
                g[key] = m.group(1).strip().strip('"')
        m = TAGS_RE.search(block)
        g["tags"] = [t.strip() for t in m.group(1).split(",")] if m else []
        if g.get("name") and g.get("url"):
            games.append(g)
    return games


def slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return f"community-{s}"


# Entries that are a SITE of several games rather than one daily puzzle.
#
# Puzzlement treats each entry as a single puzzle with one edition a day, so a
# hub can never be completed, never has an edition, and never scores — it just
# sits in the list being unfinishable. "Coffee First Games" is the type: a
# studio's front page, not a game.
#
# Matched on the description, because that is where the upstream list says so.
# Deliberately NOT on a bare-domain URL: most single games live at one.
HUB_PHRASES = re.compile(
    r"(a set of|suite of|collection of|several |hub of|studio|aggregator"
    r"|home for|platform for|\bportal\b|\bdailies\b"
    # "five daily logic puzzles", "six free word puzzles" — a count of games,
    # not of rounds within one ("ten countries from their flags" stays).
    r"|\b(two|three|four|five|six|seven|eight|nine|ten|a dozen)\b"
    r"(?:\s+\S+){0,3}\s+(puzzles|games))",
    re.I,
)

# Hubs the phrasing doesn't give away. ted.com/games is a landing page.
HUB_IDS = {"community-ted-games"}


def is_hub(game: dict, gid: str) -> bool:
    if gid in HUB_IDS:
        return True
    text = f"{game.get('description', '')} {game.get('name', '')}"
    return bool(HUB_PHRASES.search(text))


def convert(games: list[dict], known_hosts: set[str]) -> list[dict]:
    out, seen = [], set()
    for g in games:
        if g.get("platform") != "web":
            continue                      # Reddit-hosted games need the Reddit app
        host = registrable(g["url"])
        if host in known_hosts:
            # Said out loud, like every other skip. Silently dropping these
            # made the weekly diff unreadable in one direction: a game missing
            # from the output could mean "we already have it" or "upstream
            # never had it", and the log could not tell you which. John's four
            # daily-game.page games arrived in the upstream list on 2026-10-13
            # and vanished here with nothing said.
            print(f"skipped {g['name']}: already in Puzzlement ({host})", file=sys.stderr)
            continue
        if host.endswith("reddit.com"):
            continue
        if g.get("category") not in CATEGORY:
            print(f"skipped {g['name']}: unknown category {g.get('category')!r}", file=sys.stderr)
            continue
        gid = slug(g["name"])
        if gid in seen:
            continue
        if is_hub(g, gid):
            print(f"skipped {g['name']}: a site of several games, not one puzzle",
                  file=sys.stderr)
            continue
        seen.add(gid)
        tags = g.get("tags", [])
        access = "Paid sub required" if "paywalled" in tags else "Free"
        category = CATEGORY[g["category"]]
        out.append({
            "id": gid,
            "name": g["name"],
            "emoji": EMOJI.get(category, "\U0001F9E9"),
            "url": g["url"],
            "source": "Community",
            "description": g.get("description", "").rstrip("."),
            "category": category,
            "access": access,
            "classification": {
                "cadence": "unlimited" if "unlimited" in tags else "daily",
                "resetTime": "Midnight local",
                "popularityScore": 1,
                "scoreShare": "none",
            },
        })
    return sorted(out, key=lambda x: x["name"].lower())


def load_skips(path) -> dict:
    """Upstream games reviewed and left out: id -> why. Without this the
    weekly rebuild brings back everything that was taken out by hand."""
    try:
        return json.load(open(path))
    except FileNotFoundError:
        return {}


def location(url: str) -> tuple:
    """Host and path segments, so games sharing one site can be told apart."""
    path = re.sub(r"^https?://[^/]+", "", url).split("?")[0].split("#")[0]
    return registrable(url), tuple(p for p in path.lower().split("/") if p)


def same_game(a: str, b: str) -> bool:
    """True when one URL is the other, or sits underneath it.

    lex.games/goseek and lex.games/goseek/39 are one game; lex.games/goseek
    and lex.games/six are not. A bare domain covers everything on it.
    """
    (host_a, path_a), (host_b, path_b) = location(a), location(b)
    n = min(len(path_a), len(path_b))
    return host_a == host_b and path_a[:n] == path_b[:n]


def load_extras(path, curated_urls):
    """Games found by hand that the upstream list does not carry.

    CoffeeFirst's nine are the first of these. They were written up properly
    — real URLs, edition numbers read off each page, icons drawn for them —
    and then put in the curated overlay, which was wrong: a curated entry
    says somebody has played the game and knows how it scores, and nobody
    had. Darren, 2026-10-19: "Oh, they are not ready for that. Remove them
    back to community."

    They cannot simply be typed into community.json, because this script
    REWRITES that file from upstream every week and would erase them. So
    they live in their own file and are appended on every run.

    A game that later earns a curated entry should be DELETED from the
    extras file rather than left in both: the curated copy wins and this one
    quietly disappears anyway — which is the same confusion One Up caused
    when it appeared twice with two different reset times.

    Matched on the game's URL, not its host: Lex.Games has a dozen games on
    one domain, and promoting one must not drop the rest.
    """
    try:
        extras = json.load(open(path))
    except FileNotFoundError:
        return []
    kept = []
    for game in extras:
        if any(same_game(game["url"], url) for url in curated_urls):
            print(f"extras: {game['id']} skipped, it has a curated entry now", file=sys.stderr)
            continue
        kept.append(game)
    return kept


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default="catalog/community.json")
    ap.add_argument("--source", default=SOURCE)
    ap.add_argument("--known-hosts", default="catalog/known_hosts.txt",
                    help="one registrable domain per line: games the app already has")
    ap.add_argument("--catalog", default="catalog/catalog.json",
                    help="the curated overlay, so games added there are never "
                         "offered again as community entries")
    ap.add_argument("--extras", default=str(pathlib.Path(__file__).with_name("community_extras.json")),
                    help="hand-written community entries the upstream list does not carry")
    ap.add_argument("--skip", default=str(pathlib.Path(__file__).with_name("community_skip.json")),
                    help="upstream ids to leave out, each with the reason")
    args = ap.parse_args()

    with urllib.request.urlopen(args.source, timeout=60) as r:
        yaml_text = r.read().decode("utf-8")

    try:
        known = {l.strip().lower() for l in open(args.known_hosts) if l.strip() and not l.startswith("#")}
    except FileNotFoundError:
        known = set()

    # The hand-written list only knows what somebody remembered to add to it,
    # and a game added to the curated overlay later is not in it. One Up was:
    # it appeared a second time as "One Up Puzzle", with a midnight-local reset
    # instead of its real midnight GMT, so the app offered the same game twice
    # and got the reset wrong on one of them. Read the overlay instead of
    # trusting the list to have been kept in step.
    overlay_hosts, overlay_urls = set(), []
    try:
        overlay = json.load(open(args.catalog))
        entries = list(overlay.get("added") or [])
        # "puzzles" patches existing games by id, and a patch may move a URL.
        entries += list((overlay.get("puzzles") or {}).values())
        for entry in entries:
            url = (entry.get("puzzle") or entry).get("url")
            if url:
                overlay_hosts.add(registrable(url))
                overlay_urls.append(url)
        known |= overlay_hosts
    except (FileNotFoundError, json.JSONDecodeError):
        pass

    games = convert(parse(yaml_text), known)
    # Checked against the CURATED overlay only, not known_hosts.txt: that
    # file carries coffeefirst.games precisely to keep the upstream list's
    # publisher-level row out, and these nine are the games behind it.
    skips = load_skips(args.skip)
    for game in games:
        if game["id"] in skips:
            print(f"skipped {game['name']}: {skips[game['id']]}", file=sys.stderr)
    games = [g for g in games if g["id"] not in skips]
    # A hand-written entry replaces an upstream one with the same id.
    extras = load_extras(args.extras, overlay_urls)
    extra_ids = {g["id"] for g in extras}
    games = [g for g in games if g["id"] not in extra_ids] + extras
    games.sort(key=lambda g: g["id"])

    # Keep the stamp from last time when nothing actually changed, so the weekly
    # job doesn't open a pull request whose only diff is today's date.
    updated = dt.date.today().isoformat()
    try:
        previous = json.load(open(args.out))
        if previous.get("added") == games:
            updated = previous.get("updated", updated)
            print("upstream unchanged", file=sys.stderr)
    except (FileNotFoundError, json.JSONDecodeError):
        pass

    doc = {
        "schemaVersion": 1,
        "warning": "Unvetted. Some of these games will not load, fit, reset or "
                   "score correctly in an embedded web view.",
        "updated": updated,
        "source": "https://github.com/guilyx/awesome-daily-minigames (CC0-1.0)",
        "note": "Community list, not vetted by Puzzlement. Shown only when "
                "Settings > Experimental > Community puzzles is on.",
        "added": games,
    }
    with open(args.out, "w") as f:
        json.dump(doc, f, indent=2, ensure_ascii=False)
        f.write("\n")
    print(f"{len(games)} games -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
