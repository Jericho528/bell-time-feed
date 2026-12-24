# Bell Time event feed

Events for the Bell Time wrestling schedule app that its other sources don't cover: independent and Japanese promotions, one-off shows, match cards and corrections. From version 1.1 the app reads the list from a Cloudflare service, so new shows reach the app without an app update. Version 1.0 reads `events.json` from this repository.

## How it is kept up to date

Every half hour a Cloudflare service runs `update.py`, which reads promotions' own public pages and saves the list when something changed. The `events.json` here is a copy of that list, updated by hand.

- Read automatically: House of Glory's ticket page, NOAH, Revolution Pro, PROGRESS, wXw, Over The Top Wrestling, EVE, NORTH, ATTACK!, BODYSLAM, DEFY, MLW, Maple Leaf Pro, IWTV's live schedule, and the matches and start times in Pro Wrestling Dot Net's previews of weekly shows.
- Optional: live streams scheduled on YouTube. Add a YouTube Data API key as the repository secret `YOUTUBE_API_KEY`.
- If a site can't be read, its shows from last time are kept.
- Not read, because their terms forbid it: AEW, MyAEW, Wrestle Universe and Eventbrite. A test keeps their addresses out of the updater.
- `manual.json` holds entries checked by hand. They win over the automatic ones. **Edit that file, not `events.json`**, which is written over. An entry with `"with": "noah"` only adds details to a show on NOAH's own schedule, which always sets the date and time.

Only add events from a source you can name. If the start time isn't announced, use `date` instead of `start`. If two sources disagree, say so in `details`.

Tests: `python3 -m unittest test_update`

## Format

```json
{
  "events": [
    {
      "id": "unique-id-for-this-event",
      "promotion": "njpw",
      "show": "NJPW",
      "title": "Wrestle Kingdom 21",
      "start": "2027-01-04T16:30:00+09:00",
      "timeEstimated": true,
      "zone": "Asia/Tokyo",
      "venue": "Tokyo Dome in Tokyo, Japan",
      "details": "Anything useful, such as where reports disagree.",
      "card": ["Wrestler A vs. Wrestler B"],
      "watch": [{ "name": "NJPW World", "url": "https://njpwworld.com/", "note": "English commentary expected" }],
      "commentary": "English commentary expected",
      "premium": true
    }
  ]
}
```

- `start` is an exact moment with its offset. `timeEstimated: true` marks it as an estimate. Use `"date": "2027-01-01"` instead when no time is announced.
- `promotion` is one of: wwe, aew, tna, roh, hog, mlp, njpw, noah, stardom, tjpw, cmll, mlw, revpro, progress, wxw, ott, eve, north, attack, bodyslam, beyond, czw, defy, or indie for any other, with its name as `show`.
- `correctionOnly: true` marks an entry that only fixes a show the app gets from another source. It never appears on its own.
- `src` names the reader an automatic entry came from.
- `card`, `watch`, `commentary`, `details`, `venue` and `premium` are optional.
- Keep `id` the same when you correct an event, so the app notices the change and moves calendar entries.
