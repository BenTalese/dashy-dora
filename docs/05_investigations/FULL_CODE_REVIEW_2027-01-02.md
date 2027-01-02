# Full code review, 2027-01-02

The whole codebase as it stands on `main` at `8ad48a26`, not a diff. No app code was changed.

**Update, same day:** the findings were fixed in a follow-up (not committed when this was written), except the Piper
checksum in L16 (FU-1038). The text below describes the code before the fixes. State notes are in
`DORA_FOLLOWUPS_RESOLVED.md`, FU-1018 to FU-1037.

**Overall:** the code is in good health. Access control, CSRF, transactions, deletes, query counts and async cleanup are
careful and mostly consistent, and every gate is green. The serious problems sit in a few places the tests don't look:
backup and restore, matching outside text to the pantry, and the recipe page's save flow.

**Fix first:** H1 (backup and restore), H2 (recipe import links the wrong item), H3 (nutrition re-download drops links),
then H4 to H6, which are small. H7 matters only to a new Postgres install.

**Until H1 is fixed, don't rely on Dora's backup file.** Altair's pantry was linked to nutrition foods on 2027-01-02, and
any one of those links makes a restore onto a fresh install fail. Copy the SQLite database file instead.

## How it was checked

| Check | Result |
|---|---|
| Backend suite, SQLite | 2,894 passed, 1 failed, 1 skipped, 1 expected failure. The failure is flaky (L1) and passed on a rerun. |
| Backend suite, Postgres 16 | 2,895 passed, 1 failed. The failure came from how I ran it: that database had been built without migrations. |
| Migrations on an empty Postgres | **Fails** (H7). With that one revision patched in a scratch copy, all 172 run. |
| Web unit tests, type check, lint | 969 passed, clean, clean |
| `npm audit --omit=dev` | 8 advisories (L2) |

Nine reviewers each took one area and read it against the R and D rules. I then checked every HIGH and about two thirds of the
MED findings against the code myself, and re-ran the restore, import matching and migration failures.

Status words: **Reproduced** = a script or test showed it. **Read** = the full path was traced but not run.
**Plausible** = something is still unverified, and it says what.

The local venv is behind `requirements.txt` (Flask 3.0.2 against 3.1.3, Requests 2.32.4 against 2.33.0, Flask-Cors 4.0.0
against 6.0.0), so the suites ran on older libraries than the Docker image ships.

**Incident.** One reviewer's first script imported the app before choosing a test database. The app fell back to the local
Postgres `dora` database, and the test start-up called `drop_all()` on it. The drop failed part way, and Postgres undoes a
failed drop as a whole. I looked afterwards, read-only: 52 tables, 56 foreign keys and the sample rows are there. There is
no earlier snapshot to compare with. M2 covers the hazard. Altair, port 5170 and the `data/` databases weren't touched.

---

## HIGH

### H1. Backups can't be relied on
`dora_api/features/data/restore_shared.py:87-192`, `restore_backup.py:353-368`, `:423-432`. **Reproduced**, and checked again
separately by comparing the section list with the schema.

1. **Restore fails outright on common data.** Four backed-up columns point at tables that are never backed up:
   `StockItem.nutrition_food_id`, `RecipeIngredient.section_id`, `RecipeStep.section_id`, `MealPlanEntry.cook_batch_id`.
   One pantry item linked to a food, one recipe with ingredient sections, or one cook batch is enough. On an install
   without that parent row, the whole restore rolls back with a 500.
2. **32 of 63 tables are left out**, while Help says "Everything Dora knows". The user data among them: recipe sections
   and step photos, cook events and batches, meal slots, meal plan templates and sets, current prices, logged prices,
   preferred buys, price watches, waste, expiry, level and consumption history, nutrition foods, receipt attachments,
   alert preferences and ingestion store mappings.
3. **Unnamed rows count as duplicates of each other.** Planner weeks never have a name and most lists don't. If the target
   has one unnamed plan or list, every unnamed one in the backup is skipped, and the result still says 200.
4. **Two smaller conflicts also abort the whole restore:** a barcode registered again since the backup, and a substitute
   pair whose ids change order.
5. The USDA API key is written in plain text (`table_mappings.py:114`), though Help says secrets are never included.

Fix: add the missing user-data tables; null an optional link whose target isn't in the file, with a warning; treat a blank
name as no key and match plans on `start_date`; exclude the USDA key. Add one test that every mapped table is either a
section or on a written exclusion list. This gap has been patched one table at a time before (FU-955, `UserLlmProvider`).

### H2. Recipe import links ingredients to the wrong pantry item
`dora_api/features/recipes/import_recipe_from_content.py:113-121`, saved without review by
`web_app/src/pages/RecipesOverview.vue:826-869`. **Reproduced.**

The matcher is case-sensitive and rewards partial matches, so a longer name beats the exact one. With both in the pantry:
"butter" links to Peanut butter, "cream" to Ice cream, "rice" to Jasmine Rice, "milk" to Coconut milk, "flour" to Plain
flour, and "water" to Caster sugar. Cookability, cost, nutrition and shopping lists all follow the wrong link. This also
breaks R-043: an inferred match is offered, never applied.

Fix: lower-case both sides, take an exact or singular match first, score on whole words, and leave weak matches unlinked.
Recipes already imported on Altair are worth checking.

### H3. Downloading a nutrition dataset again unlinks every pantry item from it
`dora_api/features/nutrition/dataset_import.py:494-538`; button at
`web_app/src/pages/settings/AdminSystemNutritionSettings.vue:93-98`, `:464-473`. **Reproduced.**

The import deletes the old foods, which clears every stock item's link, and nothing puts them back. There is no warning,
and the page itself tells older installs to "Import again". It also commits in three steps, so a failure after the first
leaves neither foods nor links.

Fix: one transaction; remember each item's `source_ref` and re-link by it.

### H4. Stocktake: agreeing with Dora saves the opposite
`web_app/src/pages/StocktakeRunner.vue:734`, `web_app/src/components/stocktake/StocktakeReviewPhase.vue:60-100`,
`dora_api/features/stocktake/stocktake.py:569-590`. **Reproduced.**

A review row can read "Dora thinks Low · but is currently Stocked", already ticked. "That's right" only stamps the check
date, so the item stays Stocked, Dora's correct guess is thrown away, and the item leaves the queue. Inference is on by
default, so this grows with use.

Fix: where the two differ, a ticked row sets the level Dora believes, through the normal level change.

### H5. Small taps on the recipe page wipe unsaved edits
`web_app/src/composables/useRecipeDetail.ts:236-265`, called from `pages/RecipeDetailPage.vue:528-532`,
`components/recipes/RecipeStatusStrip.vue:264-268`, `components/recipes/RecipeDetailsDrawers.vue:73`. **Reproduced** for
Favourite; the other two read.

Tapping the heart, adjusting cooked meals, or linking a food reloads the form from the server. Unsaved notes, ingredients
and steps vanish, and the page still says "Unsaved changes".

Fix: call the existing `refreshPantryFacts()` from those three places.

### H6. Reordering ingredient sections never saves
`web_app/src/components/recipes/RecipeIngredientRail.vue:597-607`, `web_app/src/composables/useRecipeEditor.ts:211-215`.
**Reproduced.**

Moving a section changes its `sequence`; saving sends its array position instead. The order reverts and the page says
"Saved". Fix: sort by `sequence` before building the command.

### H7. Dora can't be installed on an empty Postgres
`dora_api/persistence/migrations/versions/8d3f1e5a9c40_20260519_hierarchical_locations.py:40`. **Reproduced.**

The revision drops `StockLocation` while `StockItem` still has a foreign key to it. SQLite allows that, Postgres refuses, so
the first boot fails. The 2026-10-30 portability audit checked emitted SQL against a stand-in, which couldn't show this.
SQLite installs, Altair included, aren't affected.

Fix: drop that foreign key first and re-create it with the same name after the new table. `d3f8b1a6c4e2` needs the name.
Make the Postgres migration test start from an empty database; today it accepts one already at head.

---

## MED

### Databases and start-up
- **M1. An older database file can be moved, then wiped.** `dora_api/infrastructure/path_migration.py:18-46`, called from
  `startup.py:87`. **Reproduced.** Boot moves `./data/dora.data.db` to whatever new SQLite path is configured. The first
  `pytest` run in a checkout that uses that file moves the real data onto the test path, then drops all tables. Source
  installs only. Fix: remove the migration, or skip it whenever a path is set explicitly and in tests.
- **M2. Test start-up wipes whatever database is configured.** `startup.py:168-169`, `tests/db_backend.py`,
  `configuration_manager.py:117-131`. **Read**, and see the incident above. With nothing set the target is the local `dora`
  Postgres. With `DORA_DB_URL` set, the ordinary suite uses it, because the SQLite branch doesn't clear it. Fix: clear it
  there, and refuse any database that isn't a test one.
- **M3. `DORA_DEBUG=true` in production skips migrations.** `startup.py:221-227`. **Reproduced.** An upgraded install never
  gets its new columns. A fresh one won't boot once the flag is off. Fix: choose by profile, not by the debug flag.
- **M4. An interrupted migration on SQLite can stop Dora booting.** `migrations/env.py:111`. **Reproduced**: 9 of 24 kills
  during a full run from empty could not resume. No data loss seen, and a normal update's window is much smaller. Fix: one
  transaction per revision, and copy the file before migrating.
- **M5. A username starting with an accented capital can't sign in (SQLite).** `persistence/field.py:45`,
  `bool_operation.py:19`. **Reproduced** with "Émile". SQLite lower-cases only ASCII, Python all of Unicode. The same gap
  lets "Éclairs" be added twice. Fix: register Python's `lower` in the connect hook (`app.py:139`).

### Recipes and import
- **M6. "Free from X" can return recipes containing X.** `recipes/get_recipes.py:931-962`, `assistant/tools.py:1266-1277`.
  **Reproduced** with "100g peanuts". Only linked ingredients are checked, and imports often leave rows unlinked. People
  will use this for allergies. Fix: also check the ingredient's text and label, in one shared helper.
- **M7. Two people editing one recipe overwrite each other (R-103).** `recipes/update_recipe.py:55-108`. **Reproduced.**
  Meal plans already have the fix. Fix: the same revision check and 409.
- **M8. Typing during a save is lost and the page says "Saved".** `useRecipeDetail.ts:192-234`. **Reproduced.** Fix: if
  the form changed since the save began, keep it and stay unsaved.
- **M9. Changing method mode strips step links.** `update_recipe.py`, `useRecipeEditor.ts`. **Reproduced** at the API.
  Save in freeform or photo mode, switch back, and the steps have lost their ingredients and sections.
- **M10. Import misreads common times and amounts.** `recipes/_parse_recipe_from_text.py:60-87`, `:185-186`, `:254-352`.
  **Reproduced.** "1.5 hours" is 300 minutes; "1½ hours" gives none; "1,000 g flour" is quantity 1; "1 x 400g tin" keeps
  "x 400g tin" in the name; "Serves: a crowd" followed by "500g flour" is 500 servings.
- **M11. Step timers misread "1 hour 30 minutes" as 30 minutes.** `web_app/src/composables/useCookSteps.ts:166-173`.
  **Reproduced.** The alarm goes off an hour early.
- **M12. An import whose name already exists shows no reason.** `RecipesOverview.vue:895-902`. **Read.** The toast says
  "See errors property for more details."
- **M13. The food picker can miss the best match.** `nutrition/lookup.py:241`. **Reproduced** with made-up rows. It takes
  the first 25 database rows, then ranks them.
- **M14. Photo-method cook mode: keys and voice move hidden steps.** `pages/RecipeCookMode.vue:736-744`, `:828-837`.
  **Read.** With no written steps, the first "next" opens Finish.
- **M15. Ingredient order isn't stored.** `table_mappings.py:926-963`, `:1716`. **Plausible** on Postgres: there is no order
  column and no ordering, but the reorder itself wasn't run.

### Prices and products
- **M16. A linked product with no price makes an ingredient cost $0, counted as priced.** `recipes/recipe_cost.py:174-184`.
  **Reproduced.** New ingested products carry a 0.00 placeholder and the cost takes the minimum. Fix: ignore zero.
- **M17. Adding a second size of a custom product overwrites the first one's price.** `products/create_product.py:107-128`.
  **Reproduced.** The 1L becomes $3.60, the 2L is never created, and the toast says it was added.
- **M18. Deleting a product also removes other things.** `shopping_lists/_line_retention.py:64-78`,
  `products/delete_product.py:62`. **Reproduced.** The pantry item's own line leaves live lists, and a barcode attached to
  both the product and the pantry item goes too.
- **M19. Correcting a harvested price leaves it on the wrong basis.** `stock_items/price_observations.py:124-132`.
  **Reproduced.** `is_sizeless` isn't cleared, so the item shows as far below usual.
- **M20. A finished receipt's total can change after a later shop.** `shopping_lists/get_shopping_list_detail.py:525-574`.
  **Reproduced.** Unpriced lines are estimated from purchases made since.
- **M21. "6 leaves" of basil is priced as six bunches.** `domain/units.py:736`. **Reproduced** in the cost function; which
  screens can produce the plural wasn't checked.

### Planner and shopping
- **M22. Plan ingredients still ask for food already cooked.** `meal_plans/get_meal_plan_ingredients.py:317`.
  **Reproduced.** Later days of a cooked batch count in full, and so do past meals marked "Didn't cook".
- **M23. Failed planner actions replace the page with the error screen.** `components/MealPlanBuilderDialog.vue:923-937`,
  `MealPlanLighterDialog.vue:143-163`, `composables/useMealPlanner.ts:1022-1036`, `:1113-1120`, `:1261-1289`. **Reproduced**
  for the first two. A failed "Save plan" also loses the reviewed week.
- **M24. Emptying a planned meal's servings box removes the meal.** `components/NumberStepper.vue:117-127`. **Reproduced**
  for the stepper; the removal was read. Fix: treat blank as "no change".
- **M25. Two devices can create two plans for one week, and one is hidden.** `meal_plans/create_meal_plan.py:47-66`.
  **Reproduced** on the server.
- **M26. Two devices adding the same item make two lines.** `shopping_lists/manage_shopping_list_lines.py:131-170`.
  **Reproduced** by interleaving requests.
- **M27. "Didn't cook" can create portions that never existed.** `meal_plans/reconcile.py:467-497`, `:599-614`.
  **Reproduced.**
- **M28. Budget swaps suggest one recipe for several meals.** `meal_plans/swap_suggestions.py:175-245`. **Reproduced.**
- **M29. Deleting an active list leaves its ticked items Stocked.** `shopping_lists/manage_shopping_list.py:146-156`.
  **Reproduced.** Deleting a line, or clearing the list, undoes the restock. *Owner's decision, same day: levels should stay
  put in both cases, so clearing was changed to match deleting.*
- **M30. Dates are a day out away from UTC (R-021).** `reports/range_window.py:41`,
  `domain/entities/shopping_list.py:188-202`, `shopping_lists/get_shopping_lists.py:138`, `suggestions/generators.py:200`,
  `reports/memory.py:168-208`, `stocktake/stocktake.py:174`, `alerts/get_alerts.py:331`, `:531`. **Reproduced** for the
  report range, list names and the meals-cooked chart. A list made at 8am in Sydney is named for yesterday.

### Alerts and email
- **M31. A failed push is marked as sent and never retried.** `alerts/send_alerts_push.py:142-165`. **Reproduced.**
- **M32. The hourly push job clears the deals email's "sent" mark.** `send_alerts_push.py:94-100`. **Reproduced.** Moving
  your deals day later in the same week sends a second copy.
- **M33. Deactivated users still get pushes.** `alerts/_ledger.py`, `send_alerts_push.py:62`. **Reproduced.**
- **M34. Dismissing a price watch silences later, bigger drops.** `alerts/get_alerts.py:496-535`. **Reproduced.**
- **M35. The deals email and daily brief get one attempt.** `jobs.py:59-62`. **Read.** Their comments promise retries.
- **M36. No timeout on email or push sending.** `infrastructure/email_sender.py:169`, `push_sender.py:110`. **Reproduced**
  for email. The server has 4 threads, and the public "forgot password" route sends from one.
- **M37. Scheduled jobs never run in the desktop app.** `desktop_app.py:385-386`. **Read.** No pushes, brief or deals email,
  and the clean-up jobs never run.

### Web app
- **M38. Settings pages wipe the field you're typing in when the last one saves.** `composables/useAppSettingDrafts.ts:66-75`.
  **Reproduced.** Setting up email is the usual way to hit it.
- **M39. Older responses overwrite newer ones (R-101, R-062).** `stores/stockItemStore.ts`, `stores/recipeStore.ts:42-84`,
  `composables/createOverlayCache.ts:25-57`, `composables/useShoppingListDetail.ts:256-267`. **Reproduced.** A tick or level
  change can appear to undo itself on slow wifi. The server is right; the screen isn't.
- **M40. A saved change is reported as failed when the follow-up read fails.** `stores/stockItemStore.ts:179-252`,
  `composables/useLogWaste.ts:32-95`. **Reproduced** for stock levels. Retrying a waste log records it twice.
- **M41. One failed lookup leaves the shopping list on its skeleton, with no Retry.** `pages/ShoppingListDetail.vue:1189-1201`.
  **Read.** `useStockItemDetail.ts:394-412` and `StockOverview.vue:1157-1174` have the same shape.
- **M42. A failed first check leaves settings at their defaults until reload.** `composables/useDemoMode.ts:25-50` and eleven
  copies of the pattern. **Reproduced** for that one. Currency, units and flags are among the others.
- **M43. Quick add can add to the previous list.** `components/QuickAddSheet.vue:210-222`, `:272-325`. **Read.**
- **M44. Stock says "Your pantry is empty" while loading or after an error.** `pages/StockOverview.vue:533-555`. **Read.**
- **M45. Hands-free cook voice stops after the first silence.** `composables/useVoiceInput.ts:224-249`. **Reproduced** with
  a stand-in recogniser, not on a phone.
- **M46. App shortcuts and "Share to Dora" open the Dashboard.** `web_app/quasar.config.ts:328-365`. **Reproduced** for the
  routing. The links lack the `#` the router needs. New information for FU-1008.
- **M47. Admins never see why a new user's password or email was refused.** `pages/settings/UsersAdminSettings.vue:639-651`.
  **Reproduced.**
- **M48. My Products shows blank names for unnamed lists.** `pages/MyProductsPage.vue:842-846`. **Read.**
- **M49. Running the welcome tour again can restore deleted defaults (single-user installs).**
  `onboarding/onboarding.py:96`, `pages/onboarding/WelcomeWizard.vue:1020-1036`. **Read.** It also resets language and format
  to the device's.

### Assistant
- **M50. "What's in the fridge?" always fails.** `assistant/tools.py:1961` uses a field that doesn't exist. **Reproduced.**
- **M51. Wrong counts.** `tools.py:66`, `:1048`, `:1735-1739`. **Reproduced.** Stock counts stop at 25, and finished lists
  count as open.
- **M52. A meal can go into another week's plan.** `assistant/confirm_actions.py:472-488`. **Reproduced.** Dora says "Done"
  and the meal isn't in the week you asked for.
- **M53. Questions read `on "None"?` and "Which one?" can't be answered.** `confirm_actions.py:330`, `:378`, `:532`,
  `components/dora/DoraChat.vue:176`. **Reproduced** for the wording.
- **M54. A bad AI address gives a 500.** `infrastructure/llm/*_client.py`. **Reproduced** for Ollama.

### Server and shipping
- **M55. In Docker, a dead API looks healthy.** `startup.sh:80-93`, healthcheck in `compose.yml:211`. **Read**; no container
  was run. nginx keeps serving, so the container never restarts, and `docker stop` cuts the API off mid-request.
- **M56. A pre-release is pushed as `:latest`.** `.github/workflows/release.yml:322-324`. **Read.**
- **M57. Large anonymous requests are read before the sign-in check.** `infrastructure/middleware.py:147`. **Reproduced**: a
  28 MB body took 2.2 seconds and 383 MB of memory before the 401. Deeply nested JSON gives a 500.
- **M58. Ordinary bad input gives a 500.** **Reproduced**: bad `filter=` values and huge page numbers on every list
  (`persistence/sqlalchemy_repository.py:258`, `:341-364`); finishing a cook after the recipe was deleted
  (`stock_items/update_stock_item.py:362-370`), which also loses the level change; unknown product or store on a new list
  line; far-away dates on budget and planner routes; unknown section ids on a recipe.
- **M59. CSV import garbles accented names saved by Excel.** `data/import_spreadsheet.py:136`. **Reproduced.**

---

## LOW

- **L1. A test depends on the internet.** `tests/e2e/dora_api/test_api_fuzz.py` calls the live nutrition lookup, so it fails
  when that service is slow (17.8 seconds here against a limit of 10). Stub the fetch.
- **L2. Package advisories.** Quasar 2.18.1 is flagged critical. Most of its four advisories concern server rendering, which
  Dora doesn't use. The others are `axios`, `follow-redirects`, `nanoid`, `postcss`, `source-map-js` and
  `@vue/server-renderer`. All have fixes through `npm audit fix`. `pip-audit` isn't installed, so Python wasn't checked.
- **L3. Sign-in details.** A reset link still works after the password is changed (`auth/change_password.py:79`,
  `users/reset_user_password.py:67`, reproduced). The per-user limit doesn't cap guessing as its comment claims
  (`auth/login.py:35`, reproduced). Client addresses can be forged on a source install behind a proxy on the same machine
  (`proxy_hops.py:21`, reproduced). An unknown `DORA_ENV` silently means development (`profile.py:61`).
- **L4. Numbers and names aren't bounded.** `1e999` is accepted as a price or quantity and then breaks the JSON response.
  Blank names are accepted for groups, stores, locations, meal slots and list templates.
- **L5. Import slows badly on thousands of blank lines** (`_parse_recipe_from_text.py:208`): 10,000 took 8.7 seconds.
- **L6. Buy advice wording.** "You've wasted this 167% of the time" and "Cheapest you've paid in 3 months" with no purchase
  in 3 months (`stock_items/get_buy_verdict.py:313`, `:440`, reproduced).
- **L7. Plurals.** "Strawberry", "Cherry" and "Peach" don't match USDA's plural names (`nutrition/text_matching.py:23-33`,
  reproduced). Worth doing with FU-1016.
- **L8. Dora chat (rule-based).** Anything containing "hi" can become a greeting, such as "do we have chicken".
  "1 g to kg" answers 0 (`services/doraIntents.ts:479`, `:618`, reproduced). Chat says "Done. Added N" even when the add
  failed (`DoraChat.vue:1220-1229`).
- **L9. Cook mode.** "boil" highlights Oil and "eggplant" highlights Egg; ½ onion at half servings shows 1; cancelling
  Finish leaves the timer paused.
- **L10. Waste.** Bulk waste commits item by item, and a repeated id logs twice (`waste/waste.py:393-413`, `:491-511`).
- **L11. Secrets can be cleared with one click** on the Email, Push and Assistant settings (R-100).
- **L12. Sign-out leaves some stores filled.** The next person on a shared device may briefly see the last user's alerts
  (`stores/authStore.ts:204-228`).
- **L13. Transparent store logos get a black background** (`services/files/imageService.ts`, reproduced).
- **L14. Raw error text in toasts** in about a dozen places, such as `useShoppingListActions.ts:60-126`,
  `useStockItemActions.ts:136-149` and `PriceHistoryPage.vue:414-458`.
- **L15. Em dashes in copy (D-025):** `ask_assistant.py:577`, `useShoppingListActions.ts:70`, `AboutSettings.vue:467`.
- **L16. Image build.** `.dockerignore` skips `.local` but not `data/` or `.venv`, so a source checkout's uploads, backups
  and secret key can end up in the image. `npm install` is used instead of `npm ci`. Piper is downloaded without a checksum.
- **L17. Missing indexes:** `StockItem.nutrition_food_id` and `ShoppingListLine.planned_store_id`.

**Dead code** (no importers, checked by search): `InlineEditTarget.vue`, `IndexPage.vue`, `ScaleTransition.vue`,
`SlideUpTransition.vue`, `useLoadState.ts`, `utilityTypes.ts`, `searchApiService.ts` and the three unused `exceptions/`
files. In Python: `dimension_of`, `is_gas_mark_alias`, `dataset_import.is_running`, `_ingredient_table`,
`gather_belief_inputs`, `log_context.get_user_id`, `get_classes_ending_with`, `reattach_and_save`, and about ten unused
imports. `vtsc-errors.txt` and `test-results/.last-run.json` are committed by accident.

**Duplicated logic worth merging:** twelve copies of "load a setting once", list loads with no request counter, two CSV
exporters, and the dietary tag endpoints, which repeat the shared vocabulary code.

## New information on items already open
- **FU-996** suggests `mode="out-in"`. R-037 forbids exactly that because it blanked pages. Only its other option is open.
- **FU-1008**: the share link is also wrong on HTTPS (M46).
- **FU-1015**: dropped connections escape the same way, not only 429 and 503.

## Are the risky paths tested?
Mostly yes: auth, CSRF, deletes, spend, budgets, migrations on SQLite and query counts are well covered. These paths are
risky and uncovered, and each is cheap to pin:
1. Backup to restore across every table (H1).
2. Import matching when the exact item exists (H2).
3. Migrations on an empty Postgres (H7).
4. The recipe editor's save command, for section order and edits made during a save (H6, M8).

## Suggested rule
Three backup gaps have the same cause: a new table ships and nobody adds it to the backup. If H1 is fixed, a standing rule
fits: **every mapped table is a backup section or is on the written exclusion list, enforced by a test.** Left for the fix,
since this review changed no rules.

## Coverage
- **Read in full:** all feature folders in `dora_api/features/`, `infrastructure/`, `persistence/` (bar seeds), the
  top-level domain modules, upgrade steps of nearly all migrations, `Dockerfile`, compose, nginx, start-up, desktop,
  packaging and both workflows; in the web app all stores, composables, helpers and boot files, and nearly every page and
  component.
- **Skimmed:** component styles, most seed files, domain entities, several thin API services, `RecipesOverview.vue`'s
  template, migration downgrades.
- **Not opened:** `web_app/src/models/` and `generated/`, menu and filter components, the vocabulary settings wrappers,
  `scripts/dump_*`, `seed_builders.py`.
- **Not run:** Docker, the installers, the Android app, real phones, a real microphone, and the app in a browser. Visual
  rules were checked from code only, so contrast, spacing and layout weren't measured.
- **Checked and dropped:** roughly 100 candidates, mostly because a guard, test or owner decision already covers them. Notable
  ones: no route is missing its sign-in check (302 listed), no `v-html` in the web app, no N+1 on the main lists, and a
  failed restore leaves nothing half-written.

This review covers the whole app rather than one surface from the feedback document, so it has no feedback coverage table.
Findings are logged as FU-1018 to FU-1037.
