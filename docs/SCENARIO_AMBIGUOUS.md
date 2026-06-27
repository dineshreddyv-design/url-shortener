# Scenario 3: Ambiguous Requirement — Working Out What "Analytics" Should Actually Mean

The brief asks for "analytics" and leaves it at that — no detail on what
level, for whom, or how much depth is expected. I think this is the part of
the assignment that's actually testing judgment the most, so I want to walk
through how I thought about it rather than just describe what I built.

## 1. What's Actually Unclear Here

A few things aren't specified:
- Is this about a single link's performance, or the system as a whole?
- Does it need to be real-time, or is "good enough, slightly delayed" fine?
- Who's looking at this — the person who created the link, or someone
  running the platform?
- How much detail — just a click count, or things like where the clicks
  came from?

If I'd just built a click counter and called it done, that technically
satisfies the word "analytics" in the brief, but it's the kind of answer
that doesn't tell anyone reviewing this whether I actually thought about the
problem or just ticked a box. So I want to lay out what I considered and why
I landed where I did.

## 2. Options I Considered

**Option A — Just a click counter, nothing else.**
Quick to build, technically satisfies the requirement. I didn't think this
was good enough on its own — it's too thin to actually be useful to anyone
using the product, and it doesn't show much thinking.

**Option B — Per-link detail: count, plus when each click happened and
where it came from.**
This answers the question a normal user would actually ask: "how is my
link doing, and who's clicking it?" I built this — it's the
`GET /api/v1/analytics/{code}` endpoint.

**Option C — A system-wide view: which links are most popular overall.**
This is a different audience entirely — someone running the platform, not
the person who created one specific link. Worth building too, since the
data needed for it is basically already sitting in the same table — it's a
different question asked of the same data, not a separate system. This is
the `GET /api/v1/analytics/top` endpoint.

**Option D — Full marketing-style analytics: geography, device type,
browser breakdowns, that kind of thing.**
This is what most people picture when they hear "analytics" in a commercial
product. I decided against building this, and I want to be upfront about
why rather than just quietly skip it: doing this properly needs a
geo-location lookup service, which means an external dependency I don't
have access to in this environment, and building a half-version of it
felt worse than just naming the gap directly.

## 3. What I Decided and Why

I went with B and C together. B answers the question most people actually
ask — "how's my specific link doing." C answers a different but equally
valid question — "what's happening across the whole system" — and it was
cheap to add since the same click data already supports both views; it's
really just a different query on the same table, not a separate system.

D, I left out on purpose, for the reason above. I'd rather say clearly
"I didn't build this and here's why" than leave it ambiguous whether I
missed it or chose not to do it.

## 4. Task Decomposition

| # | Task |
|---|---|
| 1 | Extend `ClickEventRepository` with a `top_n()` aggregate query |
| 2 | Add `AnalyticsService.get_top_links()` |
| 3 | Add `GET /api/v1/analytics/top` endpoint, with `n` query param (clamped 1-100 to prevent abuse) |
| 4 | Tests proving the aggregate is correct under realistic data (multiple links, uneven click distribution) |

## 5. AI-Assisted Execution

Used Claude to draft the `GROUP BY` SQL query and the parameter-clamping
logic on the route. Kept both pretty much as generated — this part was
low-risk once I'd already worked through the judgment call above. Worth
noting: the hard part of this scenario was deciding what to build, not
writing the code for it, which lines up with how the assignment frames
things — AI speeds up execution, but the engineer still owns the thinking.

## 6. Validation

- `test_top_links_endpoint_returns_aggregate_data`: creates two links with
  uneven click counts (5 vs. 1), verifies the aggregate correctly ranks them.
- `test_top_links_n_param_is_clamped`: verifies a malicious/careless
  `n=10000` request doesn't cause an unbounded query — basic abuse-resistance
  for a parameter that's user-controlled.

## 7. What I'd Do With More Time

Geography and device breakdown (Option D from above) would be the next
thing I'd build if this were a real product roadmap, and I'd lean toward a
lightweight, self-hosted GeoIP lookup rather than a paid external API, so I
don't add an external network call to the redirect path itself.
