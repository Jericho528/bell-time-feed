#!/usr/bin/env python3
"""Builds events.json for the Bell Time app from promotions' own public pages.

Each source below is read on its own. If one can't be read, the shows it listed last time are kept, so a site
being down never empties the schedule. Entries in manual.json are checked by hand and win over the rest.
A site whose rules forbid automated reading is not read: AEW, MyAEW, Wrestle Universe and Eventbrite.
Only announced line-ups are read, never results.

Uses nothing outside Python's standard library. Run: python3 update.py
"""
import datetime as dt
import html
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import zlib
from concurrent.futures import ThreadPoolExecutor
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
AGENT = "BellTime/1.0 (wrestling schedule app)"
NOW = dt.datetime.now(dt.timezone.utc)
ET, CT, MT, PT = "America/New_York", "America/Chicago", "America/Denver", "America/Los_Angeles"
UK = "Europe/London"
HORIZON = dt.timedelta(days=240)
PREVIOUS = []  # The list as it was before this run.
MONTHS = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}



# --- Reading pages -----------------------------------------------------------------------------------------------

def get(url, tries=2):
    for attempt in range(tries):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept-Encoding": "identity"})
            with urllib.request.urlopen(request, timeout=30) as reply:
                data = reply.read()
            if data[:2] == b"\x1f\x8b":
                import gzip
                data = gzip.decompress(data)
            return data.decode("utf-8", "replace")
        except Exception:
            if attempt == tries - 1:
                raise
            time.sleep(3)


def lines(markup):
    """The page's visible text, one piece per line."""
    text = re.sub(r"(?s)<(script|style|svg)\b.*?</\1>|<!--.*?-->", "", markup)
    text = html.unescape(re.sub(r"<[^>]+>", "\n", text)).replace("\u00a0", " ")
    return [" ".join(part.split()) for part in text.split("\n") if part.strip()]


def plain(markup):
    return " ".join(lines(markup))


def moment(zone, year, month, day, hour, minute=0):
    return dt.datetime(year, month, day, hour, minute, tzinfo=ZoneInfo(zone))


def clock(text):
    """'4.30pm', '7:30pm', '19:00' or '8 PM' as (hour, minute)."""
    found = re.search(r"(\d{1,2})(?:[:.](\d\d))?\s*([ap])\.?m", text, re.I)
    if found:
        hour = int(found[1]) % 12 + (12 if found[3].lower() == "p" else 0)
        return hour, int(found[2] or 0)
    found = re.search(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", text)
    return (int(found[1]), int(found[2])) if found else None


def calm(title):
    """'CULTURE CLASH' becomes 'Culture Clash', so VoiceOver doesn't spell out capitals."""
    keep = {"GCW", "HOG", "MLW", "CZW", "BST", "ETU", "NHB", "NSPW", "ICW", "UK", "USA", "NYC", "TV", "MPX", "EVE", "RVD", "JCW", "EM", "NCL", "OTT", "NOAH", "DEFY"}
    small = {"in", "of", "the", "to", "at", "and", "on", "a", "for", "vs"}
    words = []
    for index, word in enumerate(title.split()):
        letters = re.sub(r"[^A-Za-z]", "", word)
        numeral = letters and set(letters) <= set("IVX")
        if len(letters) > 1 and letters.isupper() and letters not in keep and not numeral:
            word = word.lower() if index and letters.lower() in small else word[0] + word[1:].lower() if word[0].isalpha() else word[:2] + word[2:].lower()
        words.append(word)
    return re.sub(r"(: )([a-z])", lambda m: m[1] + m[2].upper(), " ".join(words))


def tidy_match(text):
    text = re.sub(r"\s*\(c\)", " (champion)", " ".join(text.split()), flags=re.I)
    return re.sub(r"\s+vs\.?\s+", " vs. ", text, flags=re.I)


def event(id, promotion, show, title, zone, start=None, date=None, **more):
    item = {"id": id, "promotion": promotion, "show": show, "title": title, "zone": zone}
    if start is not None:
        item["start"] = start.isoformat()
    else:
        item["date"] = date.isoformat()
    item.update({key: value for key, value in more.items() if value not in (None, "", [], False)})
    return item


def when(item):
    """The moment an item starts. A date-only item counts from midday."""
    if "start" in item:
        return dt.datetime.fromisoformat(item["start"])
    return dt.datetime.combine(dt.date.fromisoformat(item["date"]), dt.time(12), ZoneInfo(item.get("zone", ET)))


def day(item):
    return when(item).astimezone(ZoneInfo(item.get("zone", ET))).date()


def in_range(date):
    return NOW.date() - dt.timedelta(days=2) <= date <= NOW.date() + HORIZON


def remembered(url, dates=None):
    """What was read last time from a page about one show, so that each such page is only read again about every four hours.
    Nothing is returned when the page is due, is new, or lists other dates than before."""
    if zlib.crc32(url.encode()) % 8 == int(NOW.timestamp()) // 1800 % 8:
        return []
    known = [dict(item) for item in PREVIOUS if item.get("info") == url]
    return known if dates is None or {day(item) for item in known} == set(dates) else []


def coming(month, number, weekday=None):
    """The date meant by a day and month without a year. The weekday settles it when there is one."""
    today = NOW.date()
    options = []
    for year in (today.year - 1, today.year, today.year + 1):
        try:
            options.append(dt.date(year, month, number))
        except ValueError:  # 29 February
            pass
    if weekday is not None:
        options = [d for d in options if d.weekday() == weekday]
    return min((d for d in options if d >= today - dt.timedelta(days=30)), default=None)


# --- Sources -----------------------------------------------------------------------------------------------------

def hog(page=None):
    """House of Glory's ticket page."""
    page = page or get("https://www.tickettailor.com/events/houseofglorywrestling")
    zones = {"E": ET, "C": CT, "M": MT, "P": PT}
    found = []
    for block in re.split(r'<li class="events-listing__item', html.unescape(page))[1:]:
        link = re.search(r'href="(/events/houseofglorywrestling/(\d+))"[^>]*>([^<]+)</a>', block)
        text = plain(block)
        date = re.search(r"\b([A-Z][a-z]{2}) (\d{1,2}) ?, (20\d\d) (\d{1,2}:\d\d [AP]M)(?: - \d{1,2}:\d\d [AP]M)? ([ECMP])[SD]T\s+(.*?)\s*(?:Event details|Buy tickets|Sold out|$)", text)
        if not link or not date:
            continue
        name = " ".join(link[3].split())
        title, _, city = name.partition(" - ")
        venue = re.sub(r",?\s*\d{5}$", "", date[6])
        zone = zones[date[5]]
        start = moment(zone, int(date[3]), MONTHS[date[1].lower()], int(date[2]), *clock(date[4]))
        found.append(event("hog-" + link[2], "hog", "House of Glory", calm(title), zone, start=start, src="hog",
                           venue=calm(venue) + (f" in {calm(city)}" if city else ""), info="https://www.tickettailor.com" + link[1],
                           watch=[{"name": "House of Glory on YouTube", "url": "https://www.youtube.com/@hogwrestling/streams",
                                   "note": "Its big shows have streamed here live and free since August 2026"}],
                           details="The start time is from the ticket page."))
    return found


IWTV_SHOWS = {"Beyond Wrestling", "Wrestling Open", "Combat Zone Wrestling", "Freelance Wrestling", "ETU Wrestling", "Blitzkrieg Pro", "Limitless Wrestling",
              "Black Label Pro", "H2O Wrestling", "Prestige Wrestling", "West Coast Pro Wrestling", "Deadlock Pro-Wrestling", "ACTION Wrestling",
              "Chicago Style Wrestling", "North Shore Pro Wrestling", "C*4 Wrestling", "Smash Wrestling", "1 Fall Wrestling", "St. Louis Anarchy", "AAW Pro Wrestling"}


def iwtv(page=None):
    """IWTV's live schedule, for the better-known independent promotions on it."""
    page = page or get("https://independentwrestling.tv/schedule")
    found = []
    for row in re.findall(r"(?s)<tr\b.*?</tr>", page):
        link = re.search(r'href="(https://independentwrestling\.tv/streams/([^"]+))"[^>]*>\s*(LIVE:[^<]+)</a>', row)
        start = re.search(r"startdt=(20\d\d-\d\d-\d\dT\d\d:\d\d:\d\d(?:\+|%2B)00:00)", row)
        promotion = re.search(r'(?s)</a>\s*</td>\s*<td[^>]*>\s*<div[^>]*>([^<]+)</div>', row)
        if not (link and start and promotion):
            continue
        name = html.unescape(promotion[1]).strip()
        if name not in IWTV_SHOWS:
            continue
        title = html.unescape(link[3])[5:].strip()
        quoted = re.search(r'["“](.+?)["”]', title)
        title = quoted[1] if quoted else re.sub(r"\bEp\.? (\d+)", r"Episode \1", title)
        begin = dt.datetime.fromisoformat(start[1].replace("%2B", "+")).astimezone(ZoneInfo(ET))
        code = re.search(r"live(?:%2F|/)(\d+)", row)
        found.append(event("iwtv-" + (code[1] if code else link[2]), "indie", name, calm(title), ET, start=begin, src="iwtv",
                           watch=[{"name": "IWTV", "url": link[1], "note": "Live with an IWTV subscription"}], info="https://independentwrestling.tv/schedule"))
    return found


def revpro(page=None):
    """Revolution Pro's own event list. The bell time is in each event's description."""
    page = page or get("https://www.revolutionprowrestling.com/")
    decoder, found = json.JSONDecoder(), []
    at = page.find('"events":[{"id"')
    if at < 0:
        raise ValueError("no event list")
    for item in decoder.raw_decode(page[at + len('"events":'):])[0]:
        title = item["title"].strip()
        if re.search(r"season ticket|training|seminar|school|package", title, re.I):
            continue
        place, _, name = title.partition(": ")
        name = name or place
        config = item["scheduling"]["config"]
        doors = dt.datetime.fromisoformat(config["startDate"][:19] + "+00:00").astimezone(ZoneInfo(UK))
        bell = re.search(r"bell(?: time)?\s*:?\s*([\d.:]+ ?[ap]m)", item.get("description") or "", re.I)
        start = doors
        if bell:
            hour, minute = clock(bell[1])
            start = doors.replace(hour=hour, minute=minute)
        where = item.get("location") or {}
        # The town in the title is right. The one in the address sometimes isn't.
        city = place if name != place else (where.get("fullAddress") or {}).get("city") or "London"
        found.append(event("revpro-" + item["slug"], "indie", "Revolution Pro Wrestling", calm(name), UK, start=start, timeEstimated=not bell, src="revpro",
                           venue=f"{where.get('name')} in {city}, England" if city != "Cardiff" else f"{where.get('name')} in Cardiff, Wales",
                           premium=bool(re.search(r"high stakes|epic encounter|anniversary|fantastica|wembley|uprising", name, re.I)),
                           watch=[{"name": "RevPro On Demand", "url": "https://www.revproondemand.com", "note": "RevPro's streaming service. A live stream isn't confirmed."}],
                           info="https://www.revolutionprowrestling.com/events/" + item["slug"],
                           details=None if bell else "The ticket page gives one time, which may be when doors open."))
    return found


def progress(page=None, fetch=None):
    """PROGRESS's event pages, which give the time the show starts."""
    fetch = fetch or get
    page = page or fetch("https://www.progresswrestling.com/events/")
    urls = dict.fromkeys(re.findall(r"https://www\.progresswrestling\.com/event/[a-z0-9-]+/", page))
    found = []
    for url in urls:
        if "weekend-ticket" in url:
            continue
        if fetch is get and (known := remembered(url)):
            found += known
            continue
        text = plain(fetch(url))
        head = re.search(r"([A-Z][a-z]+) (\d{1,2}), (20\d\d)", text)
        name = re.search(r"^(.*?) - PROGRESS Wrestling", text)
        if not head or not name:
            continue
        date = dt.date(int(head[3]), MONTHS[head[1][:3].lower()], int(head[2]))
        show = re.search(r"\b(?:Show|First bell):?\s*(\d{1,2}:\d\d)", text)
        doors = re.search(r"\bDoors(?: open)?:?\s*(\d{1,2}:\d\d)", text)
        venue = re.search(r"Venue:\s*(.*?)\s*Address:\s*(.*?)\s*About the event", text)
        city = next((c for c in ("London", "Manchester", "Glasgow", "Birmingham", "Edinburgh", "Sheffield") if venue and c in venue[2]), None)
        title = calm(re.sub(r"\s+[–-]\s+", ": ", re.sub(r"(Chapter \d+)\s*[–-]\s*", r"\1: ", name[1])))
        title = re.sub(r": (?:London|Glasgow|Birmingham|Edinburgh|Sheffield|Manchester)$", "", title).replace("’", "'")
        start = moment(UK, date.year, date.month, date.day, *clock(show[1])) if show else None
        found.append(event("progress-" + url.rstrip("/").rsplit("/", 1)[1], "indie", "PROGRESS Wrestling", title, UK, start=start, date=date, src="progress",
                           venue=(venue[1] + (f" in {city}" if city and city not in venue[1] else "")) if venue else None, info=url,
                           premium="super strong style" in title.lower(),
                           watch=[{"name": "Hooked On Wrestling", "url": "https://hookedonwrestling.tv/", "note": "PROGRESS's streaming service"}],
                           details=None if show or not doors else f"Doors open at {doors[1]}. The bell time isn't announced."))
        if fetch is get:
            time.sleep(0.5)
    return found


def mlw(page=None, posts=None):
    """MLW Fusion on Tubi, its announced line-up, and the live tapings."""
    page = page or get("https://mlw.com/upcoming-events/")
    posts = posts if posts is not None else json.loads(get("https://mlw.com/wp-json/wp/v2/posts?per_page=20&_fields=date,link,title,content"))
    tubi = [{"name": "Tubi", "url": "https://tubitv.com/series/300022585/mlw-fusion", "note": "Free"},
            {"name": "MLW on YouTube", "url": "https://www.youtube.com/@MLW", "note": "Replay on Saturdays at 6:05 PM Eastern"}]
    cards = {}
    for post in posts:
        title = html.unescape(post["title"]["rendered"])
        if not re.search(r"preview|line-?up", title, re.I) or "fusion" not in title.lower():
            continue
        posted = dt.date.fromisoformat(post["date"][:10])
        air = posted + dt.timedelta(days=(3 - posted.weekday()) % 7)
        text = lines(re.sub(r"</?(?:a|b|strong|em|i|span|u)\b[^>]*>", "", post["content"]["rendered"]))
        begin = next((i for i, line in enumerate(text) if re.search(r"line-?up", line, re.I) and len(line) < 60), None)
        card = []
        for line in text[begin + 1:] if begin is not None else []:
            if not re.search(r"\bvs\b", line) or len(line) > 220:
                break
            card.append(tidy_match(line))
        if card and air not in cards:
            cards[air] = (card, post["link"])
    found = []
    today = NOW.astimezone(ZoneInfo(ET)).date()
    thursday = today + dt.timedelta(days=(3 - today.weekday()) % 7)
    for week in range(3):
        air = thursday + dt.timedelta(days=7 * week)
        card, link = cards.get(air, ([], None))
        found.append(event(f"mlw-fusion-{air}", "mlw", "MLW Fusion", "MLW Fusion", ET, start=moment(ET, air.year, air.month, air.day, 20), src="mlw",
                           timeEstimated=not card, card=card, cardSource="Major League Wrestling" if card else None, watch=tubi, info=link or "https://mlw.com/", runtimeMinutes=60,
                           details=None if card else "Fusion's usual slot. MLW hasn't announced this episode yet, and holiday weeks can be skipped."))
    text = lines(page)
    zones = {"SC": ET, "GA": ET, "FL": ET, "NY": ET, "PA": ET, "IL": CT, "TX": CT}
    for index, line in enumerate(text[:-1]):
        date = re.fullmatch(r"([A-Z][a-z]+) (\d{1,2})", line)
        if not date or date[1][:3].lower() not in MONTHS:
            continue
        month, number = MONTHS[date[1][:3].lower()], int(date[2])
        year = today.year if (month, number) >= (today.month, today.day) else today.year + 1
        city = text[index + 1]
        zone = zones.get(city[-2:], CT if "Chicago" in city else ET)
        found.append(event(f"mlw-live-{year}-{month:02}-{number:02}", "mlw", "Major League Wrestling", f"MLW Fusion TV taping in {city}", zone,
                           date=dt.date(year, month, number), src="mlw", info="https://mlw.com/upcoming-events/",
                           watch=[{"name": "MLW", "url": "https://mlw.com/", "note": "Taping. Episodes air later on Tubi."}],
                           details="A live-audience taping for MLW Fusion. It is not broadcast live."))
    return found


def mlp(page=None):
    """Maple Leaf Pro's own event page."""
    page = page or get("https://mlpwrestling.com/events/")
    data = json.loads(re.search(r'id="mlpeData"[^>]*>(.*?)</script>', page, re.S)[1])
    found = []
    for item in data["events"]:
        date = re.search(r"([A-Z][a-z]+) (\d{1,2})(?:st|nd|rd|th)?,? (20\d\d)", item.get("date") or "")
        if item.get("category") == "past" or not date or date[1][:3].lower() not in MONTHS:
            continue
        held = dt.date(int(date[3]), MONTHS[date[1][:3].lower()], int(date[2]))
        if held < NOW.date():
            continue
        zone, hour = "America/Toronto", clock(item.get("time") or "")
        # "5:15" with no AM or PM is an evening show.
        if hour and hour[0] < 11 and not re.search(r"[ap]\.?m", item["time"], re.I):
            hour = (hour[0] + 12, hour[1])
        place = item.get("location") or ""
        title = re.sub(r"^(MLP|MAPLE LEAF PRO( Wrestling)?)\s+", "", html.unescape(item["title"]), flags=re.I)
        found.append(event("mlp-" + re.sub(r"[^a-z0-9]+", "-", f"{title} {held}".lower()).strip("-"), "mlp", "Maple Leaf Pro Wrestling", calm(title), zone,
                           start=moment(zone, held.year, held.month, held.day, *hour) if hour else None, date=held, src="mlp",
                           venue=None if "announced" in place.lower() else html.unescape(place), info=item.get("ticketUrl") or "https://mlpwrestling.com/events/",
                           details="The start time is from Maple Leaf Pro's event page." if hour else None))
    return found


# Weekly shows: how the preview's headline names them, the app's name for them, and the usual day (Monday is 0).
WEEKLY = [(r"^WWE Raw\b", "wwe", "WWE Raw", 0), (r"^WWE SmackDown\b", "wwe", "WWE SmackDown", 4), (r"^(WWE )?NXT( TV)?\b", "wwe", "WWE NXT", 1),
          (r"^AEW Dynamite\b", "aew", "AEW Dynamite", 2), (r"^AEW Collision\b", "aew", "AEW Collision", 5), (r"^TNA i?Impact\b", "tna", "TNA iMPACT!", 3),
          (r"^ROH\b", "roh", "Ring of Honor Wrestling", 3), (r"^AAA\b", "cmll", "Lucha Libre AAA", 5)]


def preview_date(sentence, posted, usual):
    """The day an episode airs, from words such as "tonight's", "Tuesday's", "Tuesday, January 5" or "next week's"."""
    exact = re.search(r"\b(January|February|March|April|May|June|July|August|September|October|November|December) (\d{1,2})\b", sentence)
    if exact:
        month, number = MONTHS[exact[1][:3].lower()], int(exact[2])
        return dt.date(posted.year + (month < posted.month), month, number)
    if re.search(r"\btonight|\btoday", sentence, re.I):
        return posted
    if re.search(r"\bnext week", sentence, re.I):
        return posted + dt.timedelta(days=7 - posted.weekday() + usual)
    named = re.search(r"\b(Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day", sentence)
    if named:
        wanted = "Mon Tues Wednes Thurs Fri Satur Sun".split().index(named[1])
        return posted + dt.timedelta(days=(wanted - posted.weekday()) % 7)
    return None


def previews(posts=None):
    """Matches advertised for the weekly television shows, from Pro Wrestling Dot Net's previews.
    Only the match lines and the start time are used. Previews come out before the show, so they hold no results."""
    if posts is None:
        since = (NOW - dt.timedelta(days=9)).strftime("%Y-%m-%dT00:00:00")
        posts = json.loads(get("https://prowrestling.net/site/wp-json/wp/v2/posts?search=preview&per_page=50&_fields=date,link,title,content&after=" + since))
    found, today = {}, NOW.astimezone(ZoneInfo(ET)).date()
    for post in sorted(posts, key=lambda p: p["date"], reverse=True):
        title = html.unescape(post["title"]["rendered"])
        show = next((w for w in WEEKLY if re.search(w[0], title, re.I)), None)
        if not show or not re.search(r"\bpreview\b", title, re.I) or re.search(r"\bresults?\b", title, re.I):
            continue
        text = lines(re.sub(r"</?(?:a|b|strong|em|i|span|u)\b[^>]*>", "", post["content"]["rendered"]))
        begin = next((i for i, line in enumerate(text) if "advertis" in line.lower()), None)
        date = preview_date(text[begin], dt.date.fromisoformat(post["date"][:10]), show[3]) if begin is not None else None
        key = f"{show[2]} {date}"
        # The newest preview of an episode is the one to go by.
        if not date or not today <= date <= today + dt.timedelta(days=30) or key in found:
            continue
        card, rest = [], ""
        for index, line in enumerate(text[begin + 1:], begin + 1):
            if not re.match(r"[-–—•]", line):
                rest = " ".join(text[index:])
                break
            match = line.lstrip("-–—• ").rstrip(".")
            if re.search(r"\svs\.?\s", match) and len(match) < 220 and not match.endswith("?"):
                card.append(tidy_match(match))
        # "at 6CT/7ET". Morning shows are left alone, because the text doesn't say AM or PM the same way each time.
        slot = re.search(r"\bat (\d{1,2})(?::(\d\d))?\s?CT/(\d{1,2})(?::(\d\d))?\s?ET", rest)
        start = None
        if slot and "morning" not in (title + rest).lower() and (int(slot[3]) - int(slot[1])) % 12 == 1 and 4 <= int(slot[3]) <= 11:
            start = moment(ET, date.year, date.month, date.day, int(slot[3]) + 12, int(slot[4] or 0))
        if card or start:
            found[key] = event("preview-" + re.sub(r"[^a-z0-9]+", "-", key.lower()), show[1], show[2], show[2], ET, start=start, date=date, correctionOnly=True,
                               card=card, cardSource="Pro Wrestling Dot Net" if card else None, info=post["link"], src="previews")
    return list(found.values())


YOUTUBE = {"HOGwrestling": ("hog", "House of Glory", ET), "MapleLeafProWrestling": ("mlp", "Maple Leaf Pro Wrestling", "America/Toronto"),
           "MLW": ("mlw", "Major League Wrestling", ET), "ProgressWrestling": ("indie", "PROGRESS Wrestling", UK)}


def youtube(call=None):
    """Live streams scheduled on promotions' YouTube channels, from YouTube's official interface.
    Needs a free key in YOUTUBE_API_KEY. Without one this source is skipped."""
    key = os.environ.get("YOUTUBE_API_KEY", "").strip()
    if not key and call is None:
        return []

    def ask(what, **query):
        # The key goes in a header, so it can never show up in an address in an error message.
        address = f"https://www.googleapis.com/youtube/v3/{what}?" + urllib.parse.urlencode(query)
        request = urllib.request.Request(address, headers={"User-Agent": AGENT, "X-Goog-Api-Key": key})
        with urllib.request.urlopen(request, timeout=30) as reply:
            return json.load(reply)

    call = call or ask
    found = []
    for handle, (promotion, show, zone) in YOUTUBE.items():
        channel = call("channels", part="contentDetails", forHandle=handle).get("items") or []
        if not channel:
            continue
        uploads = channel[0]["contentDetails"]["relatedPlaylists"]["uploads"]
        videos = [v["contentDetails"]["videoId"] for v in call("playlistItems", part="contentDetails", playlistId=uploads, maxResults=25).get("items", [])]
        for video in call("videos", part="snippet,liveStreamingDetails", id=",".join(videos)).get("items", []) if videos else []:
            begins = (video.get("liveStreamingDetails") or {}).get("scheduledStartTime")
            title = video["snippet"]["title"]
            if video["snippet"].get("liveBroadcastContent") != "upcoming" or not begins:
                continue
            if re.search(r"press conference|media event|podcast|interview|reaction|q ?& ?a|watch ?along", title, re.I):
                continue
            title = re.sub(r"^\s*(HOG|MLP|NWA|MLW|GCW|PROGRESS)\b:?\s*|\s*[\[(|].*$|\s*\blive\b.*$", "", title, flags=re.I).strip() or show
            start = dt.datetime.fromisoformat(begins.replace("Z", "+00:00")).astimezone(ZoneInfo(zone))
            found.append(event("youtube-" + video["id"], promotion, show, calm(title), zone, start=start, src="youtube",
                               watch=[{"name": f"{show} on YouTube", "url": "https://www.youtube.com/watch?v=" + video["id"], "note": "Live and free"}]))
    return found


MAY_START = "The time is the one on {}, which may be when the doors open."
GERMAN_DAYS = "montag dienstag mittwoch donnerstag freitag samstag sonntag".split()
MYAEW_MAYBE = "Some {} shows stream live here. This one isn't confirmed."


def wxw(page=None, fetch=None):
    """wXw's list of coming events, and each event's own page for the time and the hall."""
    fetch = fetch or get
    page = page or fetch("https://www.wxw-wrestling.com/pages/events/naechste-events.php")
    rows = re.findall(r'(?s)<tr class="post-top">(.*?)</tr>', page)
    if not rows:
        raise ValueError("no event list")
    found = []
    for row in rows:
        cells = [plain(cell) for cell in re.findall(r"(?s)<td[^>]*>(.*?)</td>", row)]
        link = re.search(r'href="([^"]*/posts/[^"]*?(\d+)\.php)"', row)
        date = re.match(r"(\d{1,2})\.(?:-(\d{1,2})\.)?(\d{1,2})\.(20\d\d)\s+(.+)", cells[0]) if cells else None
        if not link or not date or len(cells) < 2 or "academy" in cells[1].lower():
            continue
        first = dt.date(int(date[4]), int(date[3]), int(date[1]))
        days = [first + dt.timedelta(days=n) for n in range(int(date[2]) - int(date[1]) + 1)] if date[2] else [first]
        if not days or not all(in_range(d) for d in days):
            continue
        url, city = link[1].replace("www.wXw-", "www.wxw-"), date[5]
        if fetch is get:
            if known := remembered(url, days):
                found += known
                continue
            time.sleep(0.5)
        found += wxw_event(fetch(url), url, link[2], cells[1], city, days)
    return found


def wxw_event(page, url, number, name, city, days):
    text = lines(page)

    def field(label):
        at = next((i for i, line in enumerate(text) if line.rstrip(": ") == label), None)
        values = []
        for line in text[at + 1:] if at is not None else []:
            if line.endswith(":") or len(values) == 4:
                break
            values.append(line)
        return " | ".join(values)

    title = calm(re.sub(r"^wXw\s+", "", name))
    if re.fullmatch(r"We Love Wrestling Live", title, re.I):
        title = f"We Love Wrestling Live: {city}"
    hall = re.split(r"\s*[(,|]", field("Location"))[0].strip()
    # "Samstag 19 Uhr, Einlass 18 Uhr | Sonntagnachmittag 15 Uhr". Einlass is when the doors open.
    begins = re.sub(r"(?i)\b(?:VIP-)?Einlass:?\s*\d{1,2}(?:[.:]\d\d)?(?:\s*Uhr)?", "", field("Beginn"))
    times = re.findall(r"(?i)(?:\b(" + "|".join(GERMAN_DAYS) + r")(\w*)\s+)?(\d{1,2})(?:[.:](\d\d))?\s*Uhr", begins)
    shows = []
    for d in days:
        at = [t for t in times if (GERMAN_DAYS.index(t[0].lower()) == d.weekday() if t[0] else len(days) == 1)]
        shows += [(d, (int(t[2]), int(t[3] or 0)), t[1].lower()) for t in at] or [(d, None, "")]
    parts = {"nachmittag": " Afternoon", "abend": " Evening", "mittag": " Midday"}
    twice = len(shows) > len(days)
    found = []
    for index, (d, at, part) in enumerate(shows, 1):
        label = "" if len(shows) == 1 else f": {d:%A}{parts.get(part, '')}" if twice else f": Night {index}"
        found.append(event(f"wxw-{number}" + (f"-{index}" if len(shows) > 1 else ""), "wxw", "wXw", title + label, "Europe/Berlin",
                           start=moment("Europe/Berlin", d.year, d.month, d.day, *at) if at else None, date=d, src="wxw",
                           venue=f"{hall} in {city}, Germany" if hall else f"{city}, Germany", info=url,
                           premium=bool(re.match(r"16 Carat Gold 20", title)),
                           watch=[{"name": "MyAEW", "url": "https://myaew.com/", "note": MYAEW_MAYBE.format("wXw")}]))
    return found


def ott(page=None):
    """Over The Top Wrestling's own event list."""
    page = page or get("https://www.ottwrestling.com/")
    at = page.find('"events":[{"id"')
    if at < 0:
        raise ValueError("no event list")
    found = []
    for item in json.JSONDecoder().raw_decode(page[at + len('"events":'):])[0]:
        title, config = item["title"].strip(), item["scheduling"]["config"]
        # 2 is over and 3 is cancelled.
        if item.get("status") in (2, 3) or not config.get("startDate") or re.search(r"seminar|training|camp\b|course|season ticket|cancel|postpone", title, re.I):
            continue
        city, _, hall = (item.get("location") or {}).get("name", "").partition(" \u00b7 ")
        north = city.strip().title() in {"Belfast", "Derry", "Lisburn", "Newry", "Bangor"}
        zone = UK if north else "Europe/Dublin"
        start = dt.datetime.fromisoformat(config["startDate"][:19] + "+00:00").astimezone(ZoneInfo(zone))
        found.append(event("ott-" + item["id"][:8], "ott", "Over The Top Wrestling", calm(re.sub(r"^OTT:?\s+", "", title)), zone, start=start, timeEstimated=True, src="ott",
                           venue=f"{hall} in {calm(city)}, {'Northern Ireland' if north else 'Ireland'}" if hall else None,
                           info="https://www.ottwrestling.com/", details=MAY_START.format("OTT's ticket page")))
    return found


TOWNS = ("London Manchester Birmingham Sheffield Newcastle Gateshead Sunderland Durham Middlesbrough Leeds Liverpool Bristol Nottingham Leicester Coventry Norwich "
         "Brighton Southampton Portsmouth York Hull Cardiff Swansea Glasgow Edinburgh Belfast").split()


def squarespace(page):
    """The coming events on a Squarespace event page: (address, title, start, end, place, all the text)."""
    if "eventlist" not in page:
        raise ValueError("no event list")
    for block in re.findall(r'(?s)<article\b[^>]*eventlist-event--upcoming.*?</article>', page):
        link = re.search(r'(?s)<a href="([^"]+)" class="eventlist-title-link">(.*?)</a>', block)
        date = re.search(r'class="event-date" datetime="(20\d\d)-(\d\d)-(\d\d)"', block)
        times = [clock(t) for t in re.findall(r'class="event-time-(?:localized|24hr|12hr)-(?:start|end)"[^>]*>([^<]+)<', block)]
        place = re.search(r'(?s)eventlist-meta-address event-meta-item">(.*?)<a href="([^"]*)"', block)
        # Something without a place isn't a show. "Bring NORTH to... YOUR CITY" is one.
        if not link or not date or not place or not times or not times[0] or re.search(r"cancel|postpone|season ticket|training", link[2], re.I):
            continue
        start = moment(UK, int(date[1]), int(date[2]), int(date[3]), *times[0])
        end = start.replace(hour=times[1][0], minute=times[1][1]) if len(times) > 1 and times[1] else None
        address = html.unescape(place[2])
        town = next((t for t in TOWNS if re.search(rf"\b{t}\b(?: upon Tyne)?,", address)), None)
        country = next((c for c in ("England", "Scotland", "Wales", "Northern Ireland") if f", {c}" in address), None)
        yield link[1], html.unescape(link[2]).strip(), start, end, plain(place[1]) + (f" in {town}" if town else "") + (f", {country}" if town and country else ""), plain(block)


def eve(page=None):
    """Pro-Wrestling: EVE's ticket page. It says when the show starts, apart from the doors."""
    found = []
    for path, title, start, end, where, text in squarespace(page or get("https://www.evewrestling.com/tickets")):
        said = re.search(r"\bSTART(?:S)?:?\s*(\d{1,2}(?:[.:]\d\d)?\s*[AP]\.?M)", text, re.I)
        if said:
            start = start.replace(hour=clock(said[1])[0], minute=clock(said[1])[1])
        length = int((end - start).total_seconds() // 60) if end else 0
        found.append(event("eve-" + path.rsplit("/", 1)[1], "eve", "Pro-Wrestling: EVE", re.sub(r"\bX\b", "x", calm(title)), UK, start=start, timeEstimated=not said, src="eve",
                           venue=where, runtimeMinutes=length if 60 <= length <= 360 else None, info="https://www.evewrestling.com" + path,
                           watch=[{"name": "MyAEW", "url": "https://myaew.com/", "note": MYAEW_MAYBE.format("EVE")}],
                           details=None if said else MAY_START.format("EVE's ticket page")))
    return found


def north(page=None):
    """NORTH Wrestling's event page."""
    return [event("north-" + path.rsplit("/", 1)[1], "north", "NORTH Wrestling", re.sub(r"\s+-\s+", ": ", calm(title)), UK, start=start, timeEstimated=True, src="north",
                  venue=where, info="https://www.northwrestling.co.uk" + path, details=MAY_START.format("NORTH's event page"),
                  watch=[{"name": "NORTH on Patreon", "url": "https://www.patreon.com/northwrestlingncl", "note": "Shows are posted here afterwards. No live stream is announced."}])
            for path, title, start, end, where, text in squarespace(page or get("https://www.northwrestling.co.uk/events"))]


def squarespace_cards(page):
    """The cards on a Squarespace front page: (title, lines of text, address of the button)."""
    lists = [json.loads(html.unescape(text)) for text in re.findall(r'data-current-context="([^"]*userItems[^"]*)"', page)]
    if not lists:
        raise ValueError("no event list")
    return [((item.get("title") or "").strip(), lines(item.get("description") or ""), (item.get("button") or {}).get("buttonLink") or "") for group in lists for item in group.get("userItems") or []]


def defy(page=None):
    """DEFY Wrestling's front page: "JAN 21, 2027 | 8 PM (EST) | Detroit, MI | Lincoln Factory". The show's name is in its ticket link."""
    zones = {"E": ET, "C": CT, "M": MT, "P": PT}
    found = []
    for title, text, link in squarespace_cards(page or get("https://www.defywrestling.com/")):
        parts = [part.strip() for part in (text[0] if text else "").split("|")]
        date = re.match(r"([A-Z]{3})[A-Z]*\.? (\d{1,2}),? (20\d\d)$", parts[0], re.I)
        if not date or date[1].lower() not in MONTHS:
            continue  # Shows that are over start with "PAST EVENT".
        slug = re.search(r"/events/(?:defy-)?([a-z0-9-]+?)-\d+/?$", link)
        if not title or title.lower() == "new list item":
            title = slug[1].replace("-", " ").title() if slug else "DEFY Wrestling"
        said = next((p for p in parts[1:] if re.search(r"\d\s*[AP]\.?M", p, re.I)), "")
        places = [p for p in parts[1:] if p and p != said]
        city = next((p for p in places if re.search(r", [A-Z]{2}$", p)), None)
        hall = next((p for p in places if p != city), None)
        named = re.search(r"\(?\b([ECMP])[SD]?T\b", said)
        zone = zones[named[1]] if named else PT
        held, at = dt.date(int(date[3]), MONTHS[date[1].lower()], int(date[2])), clock(said) if named or (city or "").endswith("WA") else None
        found.append(event(f"defy-{held}", "defy", "DEFY Wrestling", calm(re.sub(r"^DEFY:?\s+(?=.)", "", title) if title != "DEFY Wrestling" else title), zone, date=held, src="defy",
                           start=moment(zone, held.year, held.month, held.day, *at) if at else None, timeEstimated=bool(at),
                           venue=" in ".join(p for p in (hall, city) if p), info="https://www.defywrestling.com/",
                           watch=[{"name": "Hooked On Wrestling", "url": "https://hookedonwrestling.tv/", "note": "DEFY's own Watch link goes here. A live stream of this show isn't confirmed."},
                                  {"name": "DEFY on YouTube", "url": "https://www.youtube.com/c/DEFYWrestling", "note": "Recent shows were posted here free afterwards"}],
                           details=MAY_START.format("DEFY's own page") if at else None))
    return found


def attack(page=None):
    """The coming shows on ATTACK! Pro Wrestling's front page, which gives the day and month but no time."""
    days = "mon tue wed thu fri sat sun".split()
    found = []
    for title, text, link in squarespace_cards(page or get("https://www.attackprowrestling.com/")):
        date = re.search(r"\b(?:(Mon|Tue|Wed|Thu|Fri|Sat|Sun)[a-z]*\s*,?\s*)?(\d{1,2})(?:st|nd|rd|th)?[,\s]+([A-Z][a-z]{2,8})\b(?:\s+(20\d\d))?", text[0]) if text else None
        if not date or date[3][:3].lower() not in MONTHS or not title:
            continue
        month, number = MONTHS[date[3][:3].lower()], int(date[2])
        held = dt.date(int(date[4]), month, number) if date[4] else coming(month, number, days.index(date[1].lower()) if date[1] else None)
        if not held:
            continue
        hall, _, city = text[1].rpartition(", ") if len(text) > 1 else ("", "", "")
        title = re.sub(r"^ATTACK!?(?:\s+PRO)?(?:\s+WRESTLING)?\s*[:-]\s*", "", title, flags=re.I)
        title = re.sub(rf"\s*-\s*{re.escape(city)}\s*$", "", title, flags=re.I) if city else title
        time_said = clock(" ".join(text[1:]))
        country = "Wales" if city in {"Cardiff", "Newport", "Swansea", "Barry"} else "England"
        found.append(event(f"attack-{held}-" + re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-"), "attack", "ATTACK! Pro Wrestling", calm(title), UK, date=held, src="attack",
                           start=moment(UK, held.year, held.month, held.day, *time_said) if time_said else None, timeEstimated=bool(time_said),
                           venue=f"{hall} in {city}, {country}" if hall else None, info=link or "https://www.attackprowrestling.com/",
                           details="No live stream is announced."))
    return found


DANISH = {m: i + 1 for i, m in enumerate("jan feb mar apr maj jun jul aug sep okt nov dec".split())}


def bodyslam(page=None):
    """BODYSLAM's ticket list, from Denmark."""
    page = page or get("https://bodyslam.dk/wrestling-billetter/")
    if "sep-event" not in page:
        raise ValueError("no event list")
    found = []
    for row in re.split(r'<div class="sep-event-row">', page)[1:]:
        title = re.search(r"(?s)<h3[^>]*>(.*?)</h3>", row)
        when_ = re.search(r'(?s)class="sep-event-date"[^>]*>(.*?)</p>', row)
        place = re.search(r'(?s)class="sep-event-location"[^>]*>(.*?)</p>', row)
        date = re.search(r"(\d{1,2})\.\s*([a-zæøå]{3,9})(?:\s+(20\d\d))?", plain(when_[1]).lower()) if when_ else None
        if not title or not date or date[2][:3] not in DANISH:
            continue
        month, number = DANISH[date[2][:3]], int(date[1])
        held = dt.date(int(date[3]), month, number) if date[3] else coming(month, number)
        at = clock(plain(when_[1]))
        hall, _, city = plain(place[1]).rpartition(", ") if place else ("", "", "")
        city = {"København": "Copenhagen"}.get(city, city)
        zone = "Europe/Copenhagen"
        name = re.sub(r"^BODYSLAM(?: Wrestling)?\s*[:–-]\s*", "", plain(title[1]), flags=re.I)
        found.append(event(f"bodyslam-{held}", "bodyslam", "BODYSLAM Wrestling", calm(name), zone, date=held, src="bodyslam",
                           start=moment(zone, held.year, held.month, held.day, *at) if at else None, timeEstimated=bool(at),
                           venue=f"{hall} in {city}, Denmark" if hall else None, info="https://bodyslam.dk/wrestling-billetter/",
                           watch=[{"name": "IWTV", "url": "https://independentwrestling.tv/promotions/bodyslam", "note": "BODYSLAM shows are on IWTV. A live stream of this one isn't confirmed."}],
                           details=MAY_START.format("the ticket page") if at else None))
    return found


# Halls by the words in the Japanese name, and otherwise the prefecture, which comes first: "東京・後楽園ホール".
HALLS = {"後楽園": "Korakuen Hall in Tokyo", "横浜BUNTAI": "Yokohama Buntai in Yokohama", "横浜武道館": "Yokohama Budokan in Yokohama", "大田区総合体育館": "Ota City General Gymnasium in Tokyo",
         "日本武道館": "Nippon Budokan in Tokyo", "両国国技館": "Ryogoku Kokugikan in Tokyo", "有明アリーナ": "Ariake Arena in Tokyo", "仙台PIT": "Sendai PIT in Sendai",
         "カルッツかわさき": "Culttz Kawasaki in Kawasaki", "東京ドーム": "Tokyo Dome in Tokyo", "エディオンアリーナ大阪": "Edion Arena in Osaka"}
PREFECTURES = {"北海道": "Hokkaido", "宮城": "Miyagi", "福島": "Fukushima", "群馬": "Gunma", "埼玉": "Saitama", "千葉": "Chiba", "東京": "Tokyo", "神奈川": "Kanagawa", "新潟": "Niigata",
               "静岡": "Shizuoka", "愛知": "Aichi", "京都": "Kyoto", "大阪": "Osaka", "兵庫": "Hyogo", "広島": "Hiroshima", "福岡": "Fukuoka", "熊本": "Kumamoto", "大分": "Oita", "鹿児島": "Kagoshima"}


def noah(page=None):
    """NOAH's own schedule: the shows it streams, those at Korakuen Hall, and those with a name of their own.
    The other stops of a tour are left out until a stream is listed for them."""
    page = page or get("https://www.noah.co.jp/schedule/")
    found = {}
    for block in re.split(r'c-schedule-item">', page)[1:]:
        block = block.split("</article>")[0]
        name = re.search(r'(?s)c-schedule-heading">(.*?)</h5>', block)
        facts = dict(zip([plain(x) for x in re.findall(r"(?s)<dt class=\"term\">(.*?)</dt>", block)], [plain(x) for x in re.findall(r"(?s)<dd class=\"desc\">(.*?)</dd>", block)]))
        date = re.search(r"(20\d\d)年(\d{1,2})月(\d{1,2})日", facts.get("日程", ""))
        if not name or not date:
            continue
        # Only the English part of a name is kept. A sponsor comes before "presents".
        title = re.sub(r"^.*?\bpresents\s*", "", re.sub(r"(?i)presents", " presents ", plain(name[1])), flags=re.I)
        title = " ".join(re.sub(r"[^\x20-\x7e]+", " ", re.sub(r"[〜～].*?[〜～]", " ", title.replace("’", "'"))).split())
        place, stream = facts.get("会場", ""), re.search(r'href="(https://www\.wrestle-universe\.com/[^"]+)"', block)
        if not re.search(r"[A-Za-z]{3}", title) or not (stream or "後楽園" in place or not re.search(r"\b(TOUR|LEAGUE)\b", title)):
            continue
        title = "NOAH " + calm(re.sub(r"^NOAH\s+|[\"“”]", "", title)).replace("EVE", "Eve")
        if "決定戦" in name[1]:
            title += ": Final"
        held, at = dt.date(int(date[1]), int(date[2]), int(date[3])), clock(facts.get("開始", ""))
        hall = next((v for k, v in HALLS.items() if k in place), None) or next((v for k, v in PREFECTURES.items() if place.startswith(k)), None)
        number = re.search(r'href="/schedule/(\d+)/"', block)
        found.setdefault((held, at), event(f"noah-{number[1] if number else held}", "noah", "Pro Wrestling NOAH", title, "Asia/Tokyo", date=held, src="noah",
                                           start=moment("Asia/Tokyo", held.year, held.month, held.day, *at) if at else None, venue=hall and hall + ", Japan",
                                           info=f"https://www.noah.co.jp/schedule/{number[1]}/" if number else "https://www.noah.co.jp/schedule/",
                                           watch=[{"name": "Wrestle Universe", "url": stream[1].replace("/ja/", "/en/") if stream else "https://www.wrestle-universe.com/en",
                                                   "note": None if stream else "A stream of this show isn't listed yet."}]))
    if not found:
        raise ValueError("no schedule")
    return list(found.values())


SOURCES = {"hog": hog, "iwtv": iwtv, "revpro": revpro, "progress": progress, "mlw": mlw, "mlp": mlp, "previews": previews, "youtube": youtube,
           "wxw": wxw, "ott": ott, "eve": eve, "north": north, "defy": defy, "attack": attack, "bodyslam": bodyslam, "noah": noah}
# These can have nothing coming up. They still report a problem when the page no longer looks as expected.
MAY_BE_EMPTY = {"previews", "mlp", "youtube", "ott", "eve", "north", "defy", "attack", "bodyslam"}


# --- Putting it together -----------------------------------------------------------------------------------------

SMALL = set("the a an in at of and on to presents live night episode wrestling pro gcw hog mlw aew roh revpro progress wxw ott eve north attack bodyslam noah defy tv taping fusion".split())


def words(title):
    return {w for w in re.findall(r"[a-z]+", title.lower().replace("'", "").replace("’", "")) if w not in SMALL}


def same_show(a, b):
    if a["promotion"] != b["promotion"] or day(a) != day(b) or bool(a.get("correctionOnly")) != bool(b.get("correctionOnly")):
        return False
    if a["promotion"] == "indie" and a.get("show") != b.get("show"):
        return False
    if "start" in a and "start" in b and not a.get("timeEstimated") and not b.get("timeEstimated") and abs(when(a) - when(b)) > dt.timedelta(hours=3):
        return False
    x, y = words(a["title"]), words(b["title"])
    return x <= y or y <= x


def join(kept, other):
    """Fills gaps in an item already on the list, and takes an exact time over none or an estimate."""
    exact = "start" in other and not other.get("timeEstimated")
    if exact and ("start" not in kept or kept.get("timeEstimated")):
        kept.pop("date", None)
        kept.pop("timeEstimated", None)
        kept["start"], kept["zone"] = other["start"], other["zone"]
    # Cards grow as shows are announced, so the longer one is the newer one.
    if len(other.get("card", [])) > len(kept.get("card", [])):
        kept["card"] = other["card"]
        kept.pop("cardSource", None)
        if other.get("cardSource"):
            kept["cardSource"] = other["cardSource"]
    for key in ("venue", "watch", "commentary", "info", "details"):
        if not kept.get(key) and other.get(key):
            kept[key] = other[key]
    # A direct link to a scheduled stream beats a link to the channel.
    if other.get("src") == "youtube":
        kept["watch"] = other["watch"] + [w for w in kept.get("watch", []) if "YouTube" not in w["name"]]


def build(manual, previous, results):
    """Puts everything on one list. A hand-checked entry with "with": "noah" only adds details to a show on NOAH's own schedule:
    the date and time are always the schedule's, and it is left out when the schedule no longer has the show."""
    items = [dict(item) for item in manual]
    for name, found in results.items():
        if found is None:
            found = [item for item in previous if item.get("src") == name]
        for item in found:
            twin = next((kept for kept in items if same_show(kept, item)), None)
            if twin and twin.get("with") == name:
                for key in ("start", "date", "timeEstimated"):
                    twin.pop(key, None)
                twin.update({key: item[key] for key in ("start", "date", "timeEstimated", "zone", "src") if key in item})
                del twin["with"]
                join(twin, item)
            elif twin:
                join(twin, item)
            else:
                items.append(dict(item))
    items = [item for item in items if "with" not in item]
    items = [item for item in items if NOW - dt.timedelta(days=2) < when(item) < NOW + HORIZON]
    ids = [item["id"] for item in items]
    if len(set(ids)) != len(ids):
        raise ValueError("two events share an id: " + ", ".join(sorted({i for i in ids if ids.count(i) > 1})))
    return sorted(items, key=lambda item: (when(item).astimezone(dt.timezone.utc), item["id"]))


def attempt(name):
    try:
        found = SOURCES[name]()
        if not found and name not in MAY_BE_EMPTY:
            raise ValueError("nothing found, so the page may have changed")
        return name, found, None
    except Exception as error:
        return name, None, f"{type(error).__name__}: {error}"


def finish(manual, before, outcomes):
    """The new list, or None when nothing changed or nothing could be read. `outcomes` is what attempt() gave for each source."""
    for name, found, error in outcomes:
        print(f"{name}: {error + '. Keeping what it listed last time.' if error else str(len(found)) + ' found'}")
    if all(error for _, _, error in outcomes):
        print("No source could be read. Nothing was changed.")
        return None
    events = build(manual, before.get("events", []), {name: found for name, found, _ in outcomes})
    if events == before.get("events"):
        print(f"No changes. {len(events)} events.")
        return None
    print(f"Updated. {len(events)} events.")
    return {"version": 3, "updated": NOW.strftime("%Y-%m-%dT%H:%M:%SZ"), "events": events}


def main():
    target = os.path.join(HERE, "events.json")
    manual = json.load(open(os.path.join(HERE, "manual.json"), encoding="utf-8"))["events"]
    before = json.load(open(target, encoding="utf-8")) if os.path.exists(target) else {}
    PREVIOUS[:] = before.get("events", [])
    with ThreadPoolExecutor(8) as pool:
        outcomes = list(pool.map(attempt, SOURCES))
    made = finish(manual, before, outcomes)
    if made:
        with open(target, "w", encoding="utf-8") as out:
            json.dump(made, out, indent=2, ensure_ascii=False)
            out.write("\n")
    if all(error for _, _, error in outcomes):
        sys.exit(1)


if __name__ == "__main__":
    main()
