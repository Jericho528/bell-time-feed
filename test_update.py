"""Tests for the updater. They use short made-up pages in each site's layout, so they run without the internet."""
import datetime as dt
import json
import unittest

import update as u


def soon(days):
    return (u.NOW + dt.timedelta(days=days)).date()


def item(id="a", promotion="gcw", title="Big Show", src="gcw", days=5, **more):
    base = {"id": id, "promotion": promotion, "show": "S", "title": title, "zone": u.ET, "src": src}
    if "date" not in more:
        base["start"] = u.moment(u.ET, soon(days).year, soon(days).month, soon(days).day, 20).isoformat()
    base.update(more)
    return base


class Reading(unittest.TestCase):
    def test_clock(self):
        self.assertEqual(u.clock("4.30pm"), (16, 30))
        self.assertEqual(u.clock("12:15 AM"), (0, 15))
        self.assertEqual(u.clock("8 PM"), (20, 0))
        self.assertEqual(u.clock("19:00"), (19, 0))
        self.assertIsNone(u.clock("To be announced"))

    def test_capitals_are_calmed(self):
        self.assertEqual(u.calm("CULTURE CLASH"), "Culture Clash")
        self.assertEqual(u.calm("Chapter 203: FOR THE LOVE OF PROGRESS V"), "Chapter 203: For the Love of Progress V")
        self.assertEqual(u.calm("GCW Dream On 2027"), "GCW Dream On 2027")

    def test_hog(self):
        page = '''<li class="events-listing__item x"><a href="/events/houseofglorywrestling/77" class="event__link">CULTURE CLASH - LOS ANGELES</a>
          <span>Fri</span> <span>Apr</span> <var>9</var>, <var>2027</var> <var>8:00 PM</var> - <var>11:00 PM</var> PDT <span>THE GLOBE THEATRE, 90014</span> <a>Event details</a></li>'''
        [show] = u.hog(page)
        self.assertEqual((show["title"], show["start"], show["venue"]), ("Culture Clash", "2027-04-09T20:00:00-07:00", "The Globe Theatre in Los Angeles"))
        self.assertIn("YouTube", show["watch"][0]["name"])

    def test_iwtv_keeps_known_promotions(self):
        row = '''<tr><td>Jan 1</td><td><a href="https://independentwrestling.tv/streams/s{0}" class="x">LIVE: {1} &quot;Cannonball Run&quot;</a> </td> <td class="y"> <div class="z">{1}</div></td>
          <td><a href="https://outlook.live.com/x?startdt=2027-01-02T20:00:00+00:00&amp;body=https%3A%2F%2Findependentwrestling.tv%2Flive%2F{0}">Outlook</a></td></tr>'''
        found = u.iwtv(row.format(5, "Beyond Wrestling") + row.format(6, "Somebody's Backyard"))
        self.assertEqual([(e["id"], e["title"], e["start"]) for e in found], [("iwtv-5", "Cannonball Run", "2027-01-02T15:00:00-05:00")])

    def test_revpro_uses_the_bell_time_not_the_doors(self):
        def show(title, text, start="2027-01-24T15:30:00.000Z"):
            return {"id": "1", "title": title, "slug": title[:5], "description": text, "scheduling": {"config": {"startDate": start}},
                    "location": {"name": "HMV Empire", "fullAddress": {"city": "Sheffield City Centre"}}}
        rows = [show("Coventry: Live In Coventry 16", "Doors 3.30pm l Bell Time 4pm l End 7.00pm (approx)"), show("SOUTHAMPTON 2027 SEASON TICKET", ""),
                show("Liverpool: High Stakes 2027", "", "2027-07-06T16:00:00.000Z")]
        found = u.revpro('x"events":' + json.dumps(rows) + ',"more":1')
        self.assertEqual([e["start"] for e in found], ["2027-01-24T16:00:00+00:00", "2027-07-06T17:00:00+01:00"])
        self.assertEqual(found[0]["venue"], "HMV Empire in Coventry, England")
        self.assertTrue(found[1]["timeEstimated"])
        self.assertNotIn("timeEstimated", found[0])

    def test_progress_reads_show_time_and_leaves_doors_only_shows_untimed(self):
        page = "<title>Chapter 202 – RELEASE THE HOUNDS - PROGRESS Wrestling</title><p>January 31, 2027</p><p>Venue:</p><p>Electric Ballroom</p><p>Address:</p><p>184 Camden High St, London</p><p>About the event</p><p>Doors:</p>14:00 GMT · {}"
        listing = "https://www.progresswrestling.com/event/chapter-202/ https://www.progresswrestling.com/event/mens-weekend-ticket/"
        [show] = u.progress(listing, lambda url: page.format("<b>Show:</b> 15:00 GMT"))
        self.assertEqual((show["title"], show["start"], show["venue"]), ("Chapter 202: Release the Hounds", "2027-01-31T15:00:00+00:00", "Electric Ballroom in London"))
        [show] = u.progress(listing, lambda url: page.format(""))
        self.assertEqual(show["date"], "2027-01-31")
        self.assertNotIn("start", show)
        self.assertIn("14:00", show["details"])

    def test_mlw_line_up_goes_on_the_right_thursday(self):
        today = u.NOW.astimezone(u.ZoneInfo(u.ET)).date()
        air = today + dt.timedelta(days=(3 - today.weekday()) % 7)
        posts = [{"date": f"{today}T09:00:00", "link": "https://mlw.com/p", "title": {"rendered": "Fusion Preview: title fight"},
                  "content": {"rendered": "<p>A vs. B was wild.</p><p>Lineup for MLW Fusion</p><p><strong>World Title:</strong> Shotzi (c) vs. Masha</p><p>JUMBO vs. Beastman</p><p>More words here</p><p>X vs. Y</p>"}}]
        found = u.mlw("<td>February 20</td><td>Atlanta</td>", posts)
        self.assertEqual(found[0]["start"][:10], str(air))
        self.assertEqual(found[0]["card"], ["World Title: Shotzi (champion) vs. Masha", "JUMBO vs. Beastman"])
        self.assertNotIn("timeEstimated", found[0])
        self.assertTrue(found[1]["timeEstimated"])
        self.assertEqual(found[3]["title"], "MLW Fusion TV taping in Atlanta")

    def test_mlp_lists_only_upcoming_shows(self):
        when = soon(40)
        rows = [{"category": "past", "title": "Old", "date": "August 7 and 8, 2026", "time": "7 PM"},
                {"category": "upcoming", "title": "MLP Resurrection", "date": f"{when:%B} {when.day}th, {when.year}", "time": "Belltime: 5:15", "location": "Mattamy Athletic Centre"}]
        [show] = u.mlp(f'<script id="mlpeData" type="application/json">{json.dumps({"events": rows})}</script>')
        self.assertEqual(show["title"], "Resurrection")
        self.assertIn("T17:15:00", show["start"])

    def test_previews_find_the_right_episode_its_matches_and_its_time(self):
        d = dt.date
        self.assertEqual(u.preview_date("advertised for tonight’s WWE Raw", d(2026, 12, 21), 0), d(2026, 12, 21))
        self.assertEqual(u.preview_date("advertised for Tuesday’s NXT show", d(2026, 12, 23), 1), d(2026, 12, 29))
        self.assertEqual(u.preview_date("advertised for Tuesday, January 5, NXT show", d(2026, 12, 23), 1), d(2027, 1, 5))
        self.assertEqual(u.preview_date("advertised for next week’s WWE SmackDown", d(2026, 12, 18), 4), d(2026, 12, 25))
        self.assertIsNone(u.preview_date("advertised for the show", d(2026, 12, 18), 4))
        today = u.NOW.astimezone(u.ZoneInfo(u.ET)).date()
        def post(title, body, hour):
            return {"date": f"{today}T{hour:02}:00:00", "link": "https://x", "title": {"rendered": title}, "content": {"rendered": body}}
        new = ("<p>WWE is advertising the following matches for tonight’s WWE Raw television show.</p><p>-Penta vs Cruz Montana for the <strong>World</strong> Titles</p>"
               "<p>-What do they have in store vs. The 946?</p><p>-Ethan Page appears</p><p>POV: Raw streams on Netflix at 6CT/7ET. A vs. B was good.</p>")
        old = "<p>WWE is advertising the following for tonight’s WWE Raw.</p><p>-Old vs. News</p>"
        [raw] = u.previews([post("WWE Raw preview: early", old, 8), post("WWE Raw preview: title match", new, 9), post("WWE Raw results: A vs. B", new, 10), post("WWE Main Event preview", new, 9)])
        self.assertEqual(raw["card"], ["Penta vs. Cruz Montana for the World Titles"])
        self.assertIn("T19:00:00", raw["start"])
        self.assertTrue(raw["correctionOnly"])
        [morning] = u.previews([post("WWE SmackDown preview", new.replace("WWE Raw television", "early morning SmackDown").replace("A vs. B", "This morning"), 9)])
        self.assertNotIn("start", morning)

    def test_youtube_lists_scheduled_shows_only(self):
        def call(what, **query):
            if what == "channels":
                return {"items": [{"contentDetails": {"relatedPlaylists": {"uploads": "U"}}}]} if query["forHandle"] == "HOGwrestling" else {}
            if what == "playlistItems":
                return {"items": [{"contentDetails": {"videoId": v}} for v in "abc"]}
            def video(id, title, state):
                return {"id": id, "snippet": {"title": title, "liveBroadcastContent": state}, "liveStreamingDetails": {"scheduledStartTime": "2027-01-16T02:00:00Z"}}
            return {"items": [video("a", "HOG Repentance [FULL LIVE SHOW] Chicago", "upcoming"), video("b", "HOG Press Conference", "upcoming"), video("c", "HOG Old Show", "none")]}
        [show] = u.youtube(call)
        self.assertEqual((show["title"], show["start"]), ("Repentance", "2027-01-15T21:00:00-05:00"))
        self.assertEqual(show["watch"][0]["url"], "https://www.youtube.com/watch?v=a")


    def test_wxw_reads_times_halls_and_each_night(self):
        def row(date, name, number):
            return f'<tr class="post-top"><td><a href="https://www.wXw-wrestling.com/pages/posts/x-{number}.php"> {date}<br> Hamburg</a></td><td><a><span>wXw </span>{name}</a></td><td>Tickets</td></tr>'
        first = soon(20)
        second = first + dt.timedelta(days=1)
        names = u.GERMAN_DAYS
        far = soon(400)
        listing = (row(f"{first:%d.%m.%Y}", "We Love Wrestling LIVE", 1) + row(f"{second:%d.%m.%Y}", "Wrestling im Hagenbusch by wXw Wrestling Academy", 2) + row(f"{far:%d.%m.%Y}", "Far Off", 9))
        page = "<b>Ort:</b> Hamburg <b>Beginn:</b> 19.30 Uhr, Einlass: 18 Uhr <b>Location:</b> Markthalle (Klosterwall 11) <b>Tickets:</b> x"
        [show] = u.wxw(listing, lambda url: page)
        self.assertEqual((show["title"], show["venue"]), ("We Love Wrestling Live: Hamburg", "Markthalle in Hamburg, Germany"))
        self.assertIn("T19:30:00", show["start"])
        page = (f"<b>Beginn:</b> {names[first.weekday()].title()} 19 Uhr, Einlass 18 Uhr | {names[second.weekday()].title()}nachmittag 15 Uhr, Einlass 14.30 Uhr und "
                f"{names[second.weekday()].title()}abend 19 Uhr, Einlass 18 Uhr <b>Location:</b> Hellraiser, Street 4 <b>Tickets:</b>")
        shows = u.wxw_event(page, "u", "3", "wXw Wrestling EM 2027", "Leipzig", [first, second])
        self.assertEqual([s["title"] for s in shows], [f"Wrestling EM 2027: {first:%A}", f"Wrestling EM 2027: {second:%A} Afternoon", f"Wrestling EM 2027: {second:%A} Evening"])
        self.assertEqual([s["start"][11:16] for s in shows], ["19:00", "15:00", "19:00"])
        shows = u.wxw_event("<b>Beginn:</b> siehe Programmablauf <b>Location:</b> Turbinenhalle", "u", "4", "wXw 16 Carat Gold 2027", "Oberhausen", [first, second])
        self.assertEqual([(s["title"], s["date"], s["premium"]) for s in shows], [("16 Carat Gold 2027: Night 1", str(first), True), ("16 Carat Gold 2027: Night 2", str(second), True)])
        with self.assertRaises(ValueError):
            u.wxw("<p>New site</p>")

    def test_pages_about_one_show_are_not_read_every_time(self):
        url = next(f"https://x/{n}" for n in range(99) if u.zlib.crc32(f"https://x/{n}".encode()) % 8 != int(u.NOW.timestamp()) // 1800 % 8)
        due = next(f"https://x/{n}" for n in range(99) if u.zlib.crc32(f"https://x/{n}".encode()) % 8 == int(u.NOW.timestamp()) // 1800 % 8)
        u.PREVIOUS[:] = [item(info=url), item("b", info=due)]
        self.addCleanup(u.PREVIOUS.clear)
        self.assertEqual(len(u.remembered(url, [soon(5)])), 1)
        self.assertEqual(u.remembered(url, [soon(6)]), [], "the date moved, so the page is read again")
        self.assertEqual(u.remembered(due, [soon(5)]), [])

    def test_ott_puts_belfast_in_its_own_zone_and_skips_seminars(self):
        def entry(title, place, status=0):
            return {"id": "f537ad05-1" + title[:2], "title": title, "status": status, "scheduling": {"config": {"startDate": "2027-07-03T16:00:00.000Z"}}, "location": {"name": place}}
        data = [entry("Press Start", "BELFAST \u00b7 Europa Hotel"), entry("Beginners Pro Wrestling Seminar (Jan)", "DUBLIN \u00b7 School"), entry("Off", "DUBLIN \u00b7 X", 3)]
        [show] = u.ott('{"events":' + json.dumps(data, separators=(",", ":"), ensure_ascii=False) + "}")
        self.assertEqual((show["start"], show["zone"], show["venue"], show["timeEstimated"]), ("2027-07-03T17:00:00+01:00", u.UK, "Europa Hotel in Belfast, Northern Ireland", True))
        with self.assertRaises(ValueError):
            u.ott("<p>New site</p>")

    def test_squarespace_event_pages(self):
        def entry(title, hall, address, text="", state="upcoming"):
            place = f'<li class="eventlist-meta-item eventlist-meta-address event-meta-item"> {hall} <a href="http://maps.google.com?q={address}">map</a></li>' if hall else ""
            return (f'<article class="eventlist-event eventlist-event--{state}"><h1><a href="/x/{title[:3].lower()}" class="eventlist-title-link">{title}</a></h1><time class="event-date" datetime="2027-01-09">9</time>'
                    f'<time class="event-time-localized-start" datetime="2027-01-09">18:30</time><time class="event-time-localized-end" datetime="2027-01-09">22:15</time>{place}<p>{text}</p></article>')
        [show] = u.eve(entry("EVE X Marvelous", "Big Penny Social", "1 Priestley Way London, England, E17", "DOORS: 6.30PM \u2022 START: 7.15PM") + entry("Old", "Hall", "London, England", "", "past"))
        self.assertEqual((show["title"], show["start"][11:16], show["venue"], show["runtimeMinutes"]), ("EVE x Marvelous", "19:15", "Big Penny Social in London, England", 180))
        self.assertNotIn("timeEstimated", show)
        [show] = u.north(entry("ALL ROADS LEAD NORTH 2027", "Anarchy Brew Co", "Benfield Road Newcastle upon Tyne, England, NE6") + entry("Bring NORTH to... YOUR CITY", "", ""))
        self.assertEqual((show["title"], show["start"][11:16], show["venue"], show["timeEstimated"]), ("All Roads Lead North 2027", "18:30", "Anarchy Brew Co in Newcastle, England", True))
        self.assertEqual(u.north('<div class="eventlist"></div>'), [], "nothing coming up is not a fault")
        with self.assertRaises(ValueError):
            u.north("<p>New site</p>")

    def test_defy_takes_the_name_from_the_ticket_link_and_skips_past_shows(self):
        import html
        items = [{"title": "New List Item", "description": "<p>JAN 21, 2027 | 8 PM (EST) | Detroit, MI | Lincoln Factory </p><p>TICKETS AVAILABLE NOW</p>", "button": {"buttonLink": "https://www.tixr.com/groups/defywrestling/events/defy-sub-zero-216264"}},
                 {"title": "DEFY 8X UNKNOWN", "description": "<p>PAST EVENT - DEC 4, 2026 | Seattle</p>"}, {"title": "DEFY YEAR 11", "description": "<p>FEB 5, 2027 | Seattle, WA | Washington Hall</p>"}]
        first, second = u.defy(f'<div data-current-context="{html.escape(json.dumps({"userItems": items}))}"></div>')
        self.assertEqual((first["title"], first["start"], first["venue"]), ("Sub Zero", "2027-01-21T20:00:00-05:00", "Lincoln Factory in Detroit, MI"))
        self.assertEqual((second["title"], second["date"], second["venue"]), ("Year 11", "2027-02-05", "Washington Hall in Seattle, WA"))

    def test_attack_works_out_the_year_from_the_weekday(self):
        when = soon(30)
        items = [{"title": "ATTACK! PRO: HOODIE WEATHER 3- Cardiff", "description": f"<p>{when:%A} , {when.day}rd {when:%B}<br>Cathays Community Centre, Cardiff </p>", "button": {"buttonLink": "https://t"}},
                 {"title": "ATTACK! Pro: WHOLE AGAIN", "description": f"<p>{when:%A} {when.day}th, {when:%B}<br>Mountford Hall, Liverpool</p>"},
                 {"title": "FREE ATTACK! MATCHES", "description": "<p>From our 15 year history</p>"}]
        import html
        found = u.attack(f'<div data-current-context="{html.escape(json.dumps({"userItems": items}))}"></div>')
        self.assertEqual([(s["title"], s["date"], s["venue"]) for s in found], [("Hoodie Weather 3", str(when), "Cathays Community Centre in Cardiff, Wales"), ("Whole Again", str(when), "Mountford Hall in Liverpool, England")])

    def test_bodyslam_reads_danish_dates(self):
        when = soon(40)
        month = list(u.DANISH)[when.month - 1]
        full = {"jan": "januar", "maj": "maj", "okt": "oktober"}.get(month, month + "ember")
        page = f'<div class="sep-event-list"><div class="sep-event-row"><h3><a href="x">Say When</a></h3><p class="sep-event-date"><strong>{when.day}. {full} \u2013 20:00</strong></p><p class="sep-event-location">Pumpehuset, K\u00f8benhavn</p></div>'
        [show] = u.bodyslam(page)
        self.assertEqual((show["title"], show["start"][:16], show["venue"]), ("Say When", f"{when}T20:00", "Pumpehuset in Copenhagen, Denmark"))

    def test_noah_keeps_the_english_name_and_leaves_out_tour_stops(self):
        def entry(name, place, number, stream=""):
            facts = {"日程": "2027年01月10日（日）" if number == 1 else f"2027年01月{10 + number}日", "開始": "18:30", "会場": place}
            return ('c-schedule-item"><h5 class="c-schedule-heading">' + name + "</h5>" + "".join(f'<dt class="term">{k}</dt><dd class="desc">{v}</dd>' for k, v in facts.items())
                    + stream + f'<a href="/schedule/{number}/"></a></article>')
        page = (entry("ザ・リーヴ Presents谷口周平引退 LAST WYVERN FINAL", "東京・後楽園ホール", 1, '<a href="https://www.wrestle-universe.com/ja/lives/abc">x</a>')
                + entry("LETHAL ODYSSEY TOUR 2027", "群馬・Gメッセ群馬", 2) + entry("LINEヤフー presents NOAH “THE NEW YEAR” EVE 2026", "神奈川・横浜BUNTAI", 3) + entry("", "東京・後楽園ホール", 4))
        final, eve = u.noah(page)
        self.assertEqual((final["title"], final["start"], final["venue"], final["watch"][0]["url"]),
                         ("NOAH Last Wyvern Final", "2027-01-10T18:30:00+09:00", "Korakuen Hall in Tokyo, Japan", "https://www.wrestle-universe.com/en/lives/abc"))
        self.assertEqual((eve["title"], eve["venue"]), ("NOAH The New Year Eve 2026", "Yokohama Buntai in Yokohama, Japan"))


class Combining(unittest.TestCase):
    def test_added_details_never_hold_a_show_to_an_old_date(self):
        extra = item("m", promotion="noah", src=None, card=["A vs. B"]) | {"with": "noah"}
        moved = item("n", promotion="noah", src="noah")
        moved["start"] = moved["start"].replace("T20:", "T18:")
        [show] = u.build([extra], [], {"noah": [moved]})
        self.assertEqual((show["start"], show["card"], show["src"]), (moved["start"], ["A vs. B"], "noah"))
        self.assertNotIn("with", show)
        [kept] = u.build([extra], [show], {"noah": None})
        self.assertEqual(kept["start"], moved["start"], "kept while the schedule can't be read")
        self.assertEqual(u.build([extra], [show], {"noah": []}), [], "gone when the schedule drops it")

    def test_sites_that_forbid_it_are_not_read(self):
        with open(u.__file__, encoding="utf-8") as file:
            code = file.read()
        for address in ("myaew.com/event", "allelitewrestling.com/events", "eventbrite.com/", "api.wrestle-universe", "format=json"):
            self.assertNotIn(address, code)

    def test_a_site_that_is_down_keeps_its_shows(self):
        old = [item("g1"), item("h1", promotion="hog", src="hog")]
        kept = u.build([], old, {"gcw": None, "hog": []})
        self.assertEqual([e["id"] for e in kept], ["g1"])

    def test_hand_checked_entries_win_and_gaps_are_filled(self):
        manual = [item("m", title="Big Show 2027", src=None, venue="Checked Hall", date=str(soon(5)))]
        [show] = u.build(manual, [], {"gcw": [item("g", venue="Other Hall", card=["A vs. B"])]})
        self.assertEqual((show["id"], show["venue"], show["card"]), ("m", "Checked Hall", ["A vs. B"]))
        self.assertIn("start", show)
        self.assertNotIn("date", show)

    def test_the_longer_card_wins(self):
        [show] = u.build([item("m", card=["A vs. B"])], [], {"gcw": [item("g", card=["A vs. B", "C vs. D"], cardSource="GCW")]})
        self.assertEqual((show["id"], len(show["card"]), show["cardSource"]), ("m", 2, "GCW"))

    def test_different_shows_on_one_day_stay_separate(self):
        self.assertEqual(len(u.build([], [], {"gcw": [item("a", title="Night Moves"), item("b", title="Dream On")]})), 2)
        self.assertEqual(len(u.build([], [], {"iwtv": [item("a", promotion="indie", show="Beyond"), item("b", promotion="indie", show="CZW")]})), 2)

    def test_past_and_far_off_shows_are_dropped(self):
        self.assertEqual(u.build([], [], {"gcw": [item(days=-4), item("b", days=400)]}), [])

    def test_shared_ids_are_refused(self):
        with self.assertRaises(ValueError):
            u.build([], [], {"gcw": [item("a", title="One"), item("a", title="Two")]})


    def test_the_cloudflare_copy_is_up_to_date(self):
        import pathlib
        import sys
        folder = pathlib.Path(__file__).resolve().parent / "worker"
        if not folder.is_dir():
            self.skipTest("the worker folder isn't here")
        sys.path.insert(0, str(folder))
        import pack
        for name, text in pack.packed().items():
            self.assertEqual((folder / "src" / name).read_text("utf-8"), text, f"run python3 pack.py: {name} is old")


if __name__ == "__main__":
    unittest.main()
