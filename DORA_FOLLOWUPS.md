# Dora Follow-ups Ledger — Open

Stateful backlog of **open follow-ups, deferred jobs, leftovers, and findings**
surfaced while running prompts — the stuff that's easy for the user to miss in a
long session summary. Distinct from the other logs:

- `CHANGELOG.md` = product/code changes that shipped.
- `DORA_WORKLOG.md` = per-session handoff narrative.
- `DORA_FOLLOWUPS.md` (this file) = **open loops** that outlive a single session.
- `DORA_FOLLOWUPS_RESOLVED.md` = the archive of items that have been resolved
  (kept for the trail — never delete).

## How to use this file

- **On session start:** scan for items here. Surface the ones whose *recommended
  resolution point* is "now" or matches the work about to start, and **ask the
  user** whether they want to review/resolve them now or defer.
- **On ending a work unit:** add any new follow-ups/leftovers/findings you
  generated. If you actually resolved an item, **move its entry from this file
  to `DORA_FOLLOWUPS_RESOLVED.md`**, flip the heading from `[OPEN]` to
  `[RESOLVED]`, and add a one-line state note on how. Do not leave resolved
  items in this file, and do not delete them either — the trail matters.
- **Reported defect that "doesn't reproduce" → still log it here** as `[OPEN]`
  type `finding`, resolution "confirm in browser". A static code read is not
  proof a user-reported bug is fixed. Track each reported item individually;
  never bury several as one "all fine" note.
- Keep the newest items at the top.

## Entry template

```
## [OPEN] FU-NNN — short title
- **Raised:** YYYY-MM-DD (prompt id / task)
- **Type:** follow-up | deferred job | leftover | finding
- **What:** one or two lines.
- **Why deferred:** the reason it wasn't done in-line.
- **Recommended resolution:** now | later during <Phase/Prompt X> | when <trigger> | opportunistic
```

---

## [RESOLVED] FU-NNN — short title
- **Raised:** YYYY-MM-DD (prompt id / task)
- **Type:** follow-up | deferred job | leftover | finding
- **What:** one or two lines.
- **Why deferred:** the reason it wasn't done in-line.
- **Recommended resolution:** now | later during <Phase/Prompt X> | when <trigger> | opportunistic
- **State note:** (filled in when resolved — date + how)
```

---

# Open

## [OPEN] FU-1042 - Small assistant gaps
- **Raised:** 2027-01-02 (code review fixes)
- **Type:** finding
- **What:** "What's in the pantry?" lists only items directly there, not on its shelves. A recipe's unlinked ingredient shows as "(unlinked)" instead of its text. In Basic mode "something is broken" gets a fun fact. One reply still says "primary list".
- **Why deferred:** seen while fixing the review's assistant findings, not part of them.
- **Recommended resolution:** next assistant pass

## [OPEN] FU-1041 - Planner: two counting gaps
- **Raised:** 2027-01-02 (code review fixes)
- **Type:** finding
- **What:** The week's ingredients don't subtract portions already in the cooked pool. Undoing a swap on an eaten meal and then tapping "Didn't cook" credits the wrong recipe (found by reading, not reproduced).
- **Why deferred:** seen while fixing the review's planner findings, not part of them.
- **Recommended resolution:** next planner pass

## [OPEN] FU-1040 - Restoring a backup doesn't bring back system settings
- **Raised:** 2027-01-02 (code review fixes)
- **Type:** decision
- **What:** Every install already has a settings row, so restore skips the backup's. Accounts are in a backup only when ticked, and API keys have to be made again.
- **Why deferred:** it needs the owner's call: should a restore replace the settings of the install it runs on?
- **Recommended resolution:** when the owner next looks at backups

## [OPEN] FU-1039 - Check what Altair's older imports linked to
- **Raised:** 2027-01-02 (code review fixes)
- **Type:** data check
- **What:** Recipes imported before the matcher was fixed keep their old links, such as butter to Peanut butter. Once this is deployed, also take a new backup: older files miss half the tables and may hold the USDA key.
- **Why deferred:** it is the owner's real data.
- **Recommended resolution:** after the next Altair deploy

## [OPEN] FU-1038 - Piper is downloaded without a checksum
- **Raised:** 2027-01-02 (code review fixes)
- **Type:** deferred job
- **What:** `packaging/fetch_piper.py` and the image build fetch Piper 2023.11.14-2 from GitHub unchecked. Pinning it means downloading the three archives once (about 75 MB) to hash them.
- **Why deferred:** downloads need the owner's OK.
- **Recommended resolution:** on that OK

## [OPEN] FU-1017 - Cup and spoon weights can come from the wrong form of a food
- **Raised:** 2027-01-02 (checking a recipe's nutrition on Altair)
- **Type:** finding
- **What:** `household_measures.match_portion` takes the shortest measure that mentions the unit. For some foods that is the wrong one: a cup of cream uses "cup, whipped" (120 g) not "cup, fluid" (238 g), a cup of almond meal uses "cup, whole" (143 g) not "cup, ground" (95 g), and a teaspoon of pepper uses whole peppercorns. On Altair this touches 3 cream, 2 almond meal and 31 pepper lines. Three eggs with no size also count as medium (44 g each), not large (50 g). Recipe cost uses the same function.
- **Why deferred:** the owner asked about one recipe, which weighs in grams and millilitres and isn't affected beyond the eggs.
- **Recommended resolution:** opportunistic, with FU-1016: prefer a measure whose qualifier matches the item or food name ("meal", "ground"), and prefer "fluid" over "whipped".

## [OPEN] FU-1016 - "Confident" nutrition matches are often the wrong food
- **Raised:** 2027-01-02 (linking Altair's stock items to foods)
- **Type:** finding
- **What:** "Accept all" on Settings > Nutrition matching offered 102 confident matches on Altair, many wrong: Milk to "Crackers, milk", Almonds to "Oil, almond", Eggs to "Bread, egg", Potatoes to "Potato flour", Cinnamon to "Bread, cinnamon", Tomatoes to "Tomato powder". `suggestions._score` ignores which word is the head of the USDA name, and ties go to the shorter name, so a one-word item matches any short name containing it. The button's promise (near-certain only) doesn't hold.
- **Why deferred:** the task was linking data, not changing the matcher.
- **Recommended resolution:** now, before anyone uses "Accept all": weigh the USDA head noun (the part before the first comma, after generic prefixes like "Nuts," and "Spices,") and prefer "raw"/"whole" rows. The hand-checked links on Altair are a ready calibration set.

## [OPEN] FU-1014 - onnxruntime in the Docker image tries to use Microsoft telemetry
- **Raised:** 2027-01-01 (voice preview fix)
- **Type:** finding
- **What:** onnxruntime 1.32 (pulled in by Piper, Whisper and RapidOCR) logs "Failed to persist telemetry device ID" when Piper runs on Altair, and its library names `mobile.events.data.microsoft.com` and `ORT_DISABLE_TELEMETRY`. Whether anything is sent wasn't checked. Dora is meant to run offline.
- **Why deferred:** outside the preview fix.
- **Recommended resolution:** now: set `ORT_DISABLE_TELEMETRY=1` in the Dockerfile and the desktop launcher, and confirm the warning goes away.

## [OPEN] FU-1010 - Android app may be refused by a dev backend
- **Raised:** 2026-12-29 (removing the iOS origins)
- **Type:** finding
- **What:** the dev CORS defaults in `configuration_manager.py` list `http://localhost` for the Android app, but `capacitor.config.json` sets `androidScheme: https`, so its origin should be `https://localhost`. Read from the config, not tried on a device. Installs that set `DORA_CORS_ORIGINS` are unaffected by the default.
- **Recommended resolution:** next time the Android app is run against a dev backend

## [OPEN] FU-1008 - "Share to Dora" from a phone app doesn't reach this install
- **Raised:** 2026-12-29 (social import)
- **Type:** follow-up
- **What:** the share sheet entry is the PWA's `share_target`, which needs HTTPS, and the Android app's manifest has no `SEND` intent filter. On a plain HTTP install (Altair) neither exists, so a post has to be copied or screenshotted by hand. An intent filter for text and images in the Android app, handed to the import dialog, would cover it.
- **Why deferred:** native Android work that needs an APK build and a real phone to check.
- **Recommended resolution:** when the owner wants it

## [OPEN] FU-1003 — Desktop installers aren't code-signed
- **Raised:** 2026-11-13 (desktop installers); Mac half dropped 2026-12-29 (owner: never releasing on Apple)
- **Type:** deferred job
- **What:** the Windows installer isn't signed, so SmartScreen warns (README documents the step). Signing needs a code-signing certificate as a repo secret.
- **Why deferred:** costs money; owner decision (Distribution Spec open questions).
- **Recommended resolution:** when the owner decides to pay for signing

## [OPEN] FU-1002 — Workflow actions target Node 20
- **Raised:** 2026-11-12 (1.0.0 Release run)
- **Type:** follow-up
- **What:** the Release run warns that `actions/checkout@v4`, `docker/build-push-action@v6`, `docker/login-action@v3`, `docker/setup-buildx-action@v3` and `softprops/action-gh-release@v2` target Node 20 and are forced onto Node 24. It still passes. Bump to the Node 24 majors in `ci.yml` and `release.yml`.
- **Recommended resolution:** before the next release

## [OPEN] FU-996 — Route changes briefly stack the old page above the new one
- **Raised:** 2026-11-09 (found during FU-995)
- **Type:** finding
- **What:** `MainLayout.vue`'s route `<FadeTransition>` has no `mode="out-in"` (its own comment recommends it), so for the length of the fade both pages are in the document, the leaving one above the entering one. Measured on cookbook back navigation: document height 9740 during the overlap vs 8139 after. FU-995 works around it in `scrollBehavior`; it may also show as a brief flash of the new page lower down.
- **Why deferred:** changes the feel of every page transition; not reported.
- **Note (2027-01-02):** R-037 rules out `out-in`, because it blanked pages. Only the absolute-positioned leave is open.
- **Recommended resolution:** opportunistic; decide `out-in` (or absolute-positioned leave) with the owner

## [OPEN] FU-992 — Cookbook loads and renders every recipe at once; no list should
- **Raised:** 2026-11-09 (owner feedback)
- **Type:** follow-up
- **What:** The cookbook is slow to open. `RecipesOverview.vue` waits on `recipeStore.ensureLoadedAsync()` (every page of `/recipes` via `getAllPagesAsync`) plus all stock items, shopping lists, collections, vocab and meal slots, then renders every card (`v-for="recipe in sortedRecipes"`, no windowing). Owner: nowhere should load a whole list in one go; use pagination or virtualised / infinite scroll.
- **Notes for the build:** two separate costs. (1) Rendering: window the grid (`q-infinite-scroll` in chunks, or `q-virtual-scroll`) so only what's on screen mounts; cheap and likely most of the felt slowness. (2) Fetching: true paging needs the cookbook's filters, sort and search to run server-side, since today they filter the full client-side list. Other whole-list loaders to audit: `getAllPagesAsync` in `stockItemStore`, `productStore`, `mealPlanStore`, `recipeStore` (collections), `stockLevelStore` (tiny, fine). Stock overview already virtualises above 50 rows. Candidate new R-rule: list surfaces window their rendering and page their fetch.
- **Why deferred:** feedback logged; (2) is a design decision (server-side filtering) worth scoping before building.
- **Recommended resolution:** next performance pass; do (1) first, measure, then decide (2)
- **Progress (2026-11-09):** step 1 done: the grid and compact list render 24 at a time via `useIncrementalRender` (R-106), resetting only on search/filter/sort. At 72 recipes first-card time was unchanged (~1.3s), so fetching dominates: `/recipes` is 366KB for 72 recipes (about 5KB each, ingredients 170KB of it, used by the client-side filters) and `/stock-items` 421KB for 500 items. Step 2 is slimming the list payload / moving those filters server-side.
- **Progress (2026-11-09, step 2):** the API served JSON uncompressed (gunicorn direct; only the SPA went through nginx's gzip). New `GzipMiddleware` (`infrastructure/compression.py`, wrapped in `app.py`): `/recipes` 365KB to 30KB, `/stock-items` 398KB to 24KB on the wire, server time unchanged (~70-80ms). Pinned by `tests/test_gzip_middleware.py`. Server-side paging of the cookbook was not built: every filter and sort (cookable, kcal, cost, rating, expiring, planned) runs on the client over the shared recipe list, which 23 files read; at ~30KB gzipped the whole-list fetch is no longer the cost.
- **Recommended resolution (updated):** when a household's cookbook or pantry is slow again with gzip on (measure first); then design server-side paging + filters for the cookbook
