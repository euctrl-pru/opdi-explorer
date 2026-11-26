# Offline cache: the app serves only saved answers

## Why

The hosted app needs an S3 key to read the release, and anyone who can open
the app reads the release through that key. Instead, a script run by the
owner, with the key, saves every answer the app shows into the repository.
The hosted app reads only those files: **no key, and no live query, in the
app at all.** The app is for showcasing what the published data holds, not for
looking up arbitrary flights.

## Goals

- Every chart, table and number on every step works for all 16 published days
  (whatever the catalogue lists when the script runs), with the exact numbers
  of the full release.
- The flight step offers a fixed set of showcase flights per day, with their
  events and, when the script is run with `OPDI_TRACKS` set, their tracks.
- The SQL shown under each chart stays: it is saved with the answer, as text.
- The app starts and runs with no secrets and no network access to S3.

## Non-goals

- Search by call sign or aircraft address. Removed from the flight step.
- Running any query in the app, including the "SQL under the chart", which is
  shown, not run.
- Incremental updates: the script rebuilds the whole cache each time.

## Anti-goals

- Any key, endpoint or bucket name in the committed cache.
- A page that silently shows nothing because its answer was not cached: a
  missing answer is a test failure, and in the app an explicit message.

## Constraints

- GitHub rejects files over 100 MB; keep every cache file under 50 MB and the
  whole cache well under 500 MB. Streamlit Community Cloud has about 1 GB of
  memory, so the app loads one answer at a time, never the whole cache.
- The cached data is committed to `euctrl-pru/opdi-explorer`. Whoever can
  read the repository can read the cached answers; check that publishing them
  there is allowed.

## Approaches

1. **Chosen: a script calls every `data.*` function directly.** For each day
   it calls the functions the steps use, with the steps' arguments.
   Arguments that come from the data (the airports a picker offers, the event
   types, the showcase categories) are enumerated from the answers fetched
   first, e.g. `runway_airports` and then `runway_use` per airport. A
   click-through test of every step against the cache catches anything the
   script forgot. Simple, quick and easy to debug.
2. Rejected: record answers by driving the pages headlessly (`AppTest`),
   choosing every option of every picker. Never misses a combination, but
   slow, tied to widget layout and hard to debug.

## Design

- **Script:** `scripts/build_cache.py`, run with the release settings in the
  environment (as the app takes them today). It writes to `cache/`:
  - `cache/catalogue.parquet`: the days, as `release.catalogue()` returns
    them (after `OPDI_EXPLORER_FROM_DAY`).
  - `cache/<YYYY-MM-DD>/<name>__<args>.parquet` per answer, the frame; and
    one `cache/<YYYY-MM-DD>/sql.json` mapping each answer's key to its SQL.
  - `cache/<YYYY-MM-DD>/tracks/<flight_id>.parquet`: the thinned track
    (`tracks.thin(tracks.fetch(...))`) per showcase flight, when tracks are
    configured.
  - `cache/manifest.json`: when it was built, from which release version, how
    many answers, and the parameter values used.
- **Keys:** one function, shared by the script and the app, turns
  `(name, args, kwargs)` into the file name, so the two can never disagree.
- **Showcase flights:** 25 per day in total, spread over the showcase
  categories (about 2–3 each, the highest-scoring first, as
  `data.showcase` ranks them). For each: `flight`, `flight_events` and its
  track. `MAX_SHOWCASE_FLIGHTS = 25` is a constant in the script.
- **App:** `ui.ask` and `ui.days` read from the cache only. `release`,
  `read` and the querying half of `data` stay, used only by the script.
  `streamlit_app.py` no longer needs `OPDI_EXPLORER_RELEASE`; the start page
  says the cache is missing when it is.
- **Flight step:** the Showcase/Search radio goes; only the showcase is
  offered, from the cache. The track is read from the cache; "no track" when
  there is none.
- **Test:** a test builds a small cache from the existing test fixtures
  (`tests/conftest.py`) with the script, then runs every step with
  `streamlit.testing.AppTest`, choosing every option of every picker, and
  fails on any answer the cache lacks.
- **Docs:** README's settings, hosting and keys sections say how to rebuild
  the cache and that the hosted app needs no secrets.

## Left to the builder

- Arguments with an `n=` default are cached at the value the steps pass; if a
  per-type map (`where`, `track_limits`, 20,000 rows) makes the cache too
  large, lower the `n` in both the step and the script and say so.
- Exact encoding of `<args>` in file names (must be filesystem-safe and
  stable).
