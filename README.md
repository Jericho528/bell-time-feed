# Bell Time event feed

Events for the Bell Time wrestling schedule app that can't be read automatically: Japanese, Mexican and independent promotions, and one-off shows. The app reads `events.json` from this repository every time it checks for changes, so a change here reaches the app without an app update.

Only add events from a source you can name. If the start time isn't announced, use `date` instead of `start`. If two sources disagree, say so in `details`.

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
- `promotion` is one of: wwe, aew, tna, roh, hog, mlp, njpw, noah, stardom, tjpw, cmll, mlw, gcw, nwa, indie.
- `card`, `watch`, `commentary`, `details`, `venue` and `premium` are optional.
- Keep `id` the same when you correct an event, so the app notices the change and moves calendar entries.
