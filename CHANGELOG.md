# Changelog

All notable changes to Dashy Dora live here. Versions follow semver: a major
bump means a schema or configuration change you need to act on when upgrading.

## [Unreleased]

### Added

- **Cookbook "Has photo" filter.** A quick filter chip that shows only recipes with a photo.
- **Scan a recipe with the camera.** Cookbook → Import takes photos of a page, or screenshots, and reads the text on
  your own server (English and Chinese). Two-column pages come out in order. Check the text, then import. The photo
  isn't kept. Works in Docker and in the desktop apps, whose downloads grow by about 100 MB for it.
- **Import from Facebook, Instagram, RedNote (小红书) and other posts.** The importer reads captions: emoji bullets,
  hashtags, missing headings, and Chinese ingredient lists and amounts. Paste the caption or add screenshots; Dora
  doesn't open links, and says so when a link is all it got.
- **Set stock levels from a recipe.** A button beside the ingredient list's pencil opens every linked ingredient with
  its level. Unsaved edits to the recipe are left alone.
- **Scale a recipe by one ingredient.** In cook mode, tap an ingredient's amount and type what you're using: 600ml of
  cream down to 500ml takes 250g of flour to 208g and 3 eggs to 2½. It lasts for that cook; the recipe isn't changed.
- **Leave an ingredient out of a recipe's nutrition.** For orange rind, a bay leaf or oil that gets poured off: tap Leave
  out on the recipe's Nutrition card, or use the switch in the ingredient's editor. It stays on the recipe and in its
  cost and shopping. Count it puts it back. Upgrading adds a database column by itself.
- **Three more British voices.** Cori, Alan and Southern English join Jenny, Alba and Northern English in Settings →
  Voice. Each is a download of about 60 MB.

### Removed

- **Building Dora for Mac and iOS.** The Mac build script and the unbuilt iOS project are gone; neither was ever
  released. Dora still works in any browser, iPhones included.

### Changed

- **Find a food starts searching straight away.** The food picker opens with the pantry item's name already
  typed in and its results loading, on the stock item page, the recipe nutrition card and the nutrition
  matching settings.
- **Scaled amounts in cook mode are easier to measure.** Grams and millilitres are whole numbers from 10 up ("208g", not
  "208⅓g"), and kilos and litres keep two decimals ("1.65kg", not "1⅔kg").
- **Imported ingredients match the pantry on their name**, not on the whole line with its amount. Only a plain match is
  linked; anything less certain is left for you.
- **Clearing a shopping list leaves stock levels alone**, the same as deleting one. Unticking or removing a single item
  still puts its old level back.
- **Dora asks when two people edit one recipe.** The second to save chooses between the latest version and their own.
- **Each week has one meal plan.** Starting a second one adds its meals to the first.
- **Repeated wrong passwords make you wait**, a little longer each time.
- **With voice on, AI mode replies are read aloud too**, as Basic replies already were.
- **Clearing a stored password or key asks first.**
- **Running the welcome tour again** on a household that's set up shows only the personal steps.

### Fixed

- **Calories on a recipe with no servings** were the whole batch but read "Per serving" at the top of the recipe. They now
  read "Whole recipe".
- **Imported amounts.** "2 large eggs" came in as 2 litres of "arge eggs", and "½ cup" lost its amount.
- **Free text ingredients show their amount once.** "1.6kg 1.6kg whole chicken" now reads "1.6kg whole chicken" on the
  recipe, in cook mode, on the print view and in the meal planner. Recipes you already have are fixed too.
- **Cook mode with no servings on the recipe** shows the amounts as written. It multiplied them by your household's
  headcount. "Cooking for" is hidden there, since there is nothing to rescale from.
- **The meal planner counts a recipe with no servings once per cook.** Planning one for four asked for four times its
  ingredients. A linked batch is one cook. Build my week no longer prices these meals, same as a saved week.
- **Dora's voice reads more than one sentence.** On Docker, the voice preview failed, and longer replies and cooking
  steps fell back to the browser's voice.
- **Voice downloads work again.** Six of Dora's eight voices, Amy included, had been replaced at the source and failed
  their check. Dora now asks for the exact versions it was tested with.
- **An import with nothing to structure keeps its text** in Instructions, as the message always said it did.
- **Backups hold everything.** Recipe sections, meal plan templates, price history and about 20 other tables were missing,
  and restoring often failed. Anything that can't be linked on restore is listed. The USDA key is no longer in the file.
- **Downloading a nutrition dataset again keeps your pantry's links.** It used to remove them all.
- **Agreeing with Dora in a stocktake sets the level.** "That's right" kept the old one.
- **The recipe page keeps your edits.** Favourite, cooked meals and linking a food no longer wipe them, text typed during a
  save stays, section order saves, steps keep their ingredients, and ingredients keep their order.
- **"Free from" checks every ingredient**, including those not linked to your pantry.
- **Importing** reads "1.5 hours" and "1,000 g" correctly, says when a name is taken, and is quick on long pastes.
- **Cook mode:** "1 hour 30 minutes" sets a 90 minute timer, "boil" no longer highlights Oil, half of ½ an onion is ¼, and
  going back from Finish restarts the timer.
- **Meal planner:** the week's ingredients skip meals already cooked, an empty servings box no longer removes the meal, a
  failed save keeps your place, "Didn't cook" gives back only what was taken, and swaps don't suggest one recipe twice.
- **Shopping lists:** two phones adding the same item make one line, Quick add uses the right list, finished totals stay
  put, and one failed lookup no longer leaves the page loading.
- **Prices:** products without a price no longer count as $0, another size is saved as its own product, deleting a product
  keeps the pantry item's line and barcode, and "6 leaves" isn't priced as six bunches.
- **Notifications and emails** are retried when sending fails and aren't sent twice. Deactivated users get none. A
  dismissed price watch comes back at a new price. The desktop app now runs its scheduled jobs.
- **Settings keep what you're typing** while an earlier change saves, and a saved change is no longer reported as failed.
- **Slow or failed loading:** Stock shows that it's loading or offers Try again, and older answers can't undo newer changes.
- **Asking Dora:** "what's in the fridge?" works in AI mode, counts are right past 25, meals land in the week you asked
  for, "Which one?" can be answered, and she only says something was added when it was.
- **The installed app's shortcuts and sharing to Dora** open the right page.
- **Hands-free voice stays on through silence.**
- **Dates follow your household's day** in reports, list names, stocktakes, alerts and backup names.
- **Food search finds plain foods first**, and "strawberry" finds strawberries.
- **Dialogs fit on a phone.** Some ran past the edge of the screen.
- **Names that start with an accented capital can sign in**, and accents in a CSV saved by Excel import correctly.
- **Bad filters, dates, numbers and blank names** get a clear message instead of a server error.
- **A new install works on an empty Postgres**, and a failed SQLite upgrade leaves your data as it was, with a copy kept.
- **Docker restarts Dora when the server stops responding**, and lets requests finish when you stop it. Pre-releases no
  longer move `latest`.

### Security

- Changing your password cancels any reset link already sent.
- Large requests are refused before sign-in is checked.
- Updated Quasar, Vue, axios and others that had published advisories.

## [1.0.3] - 2026-11-16

### Added

- **Ingredient amounts can be a range.** In an ingredient's editor, **Make it a range** adds a second number
  ("1–2 carrots", "250–300g"). The range shows on the recipe, in cook mode (both ends scale with the
  headcount), on the print view and in the add-to-list dialog. Cost, nutrition and the planner count a range
  as its lower amount. The recipe importer reads "2-3 cloves" and "1 to 2 carrots" as ranges.
- **Settings → Kitchen setup → Collections.** Create, rename and delete recipe collections, with how many
  recipes each one holds. Deleting a collection leaves its recipes in the cookbook, unfiled.

### Changed

- **Unit pickers list the most-used units first** (tsp, tbsp, cup, g, kg, ml, L, and oz, lb, fl oz where
  your measurement system has them), then the rest A to Z.

### Fixed

- On a phone, the ingredient picker no longer starts with the keyboard up and nothing to filter: tap the
  field and the list opens with the search box ready.
- The ingredient picker offers **Use "…"** for what you typed even when it also matches existing items.

### Upgrading

- One migration (`a4d9c2e7f1b3`) adds a nullable column; it runs on boot.

## [1.0.2] - 2026-11-14

### Added

- **Desktop apps for Windows and Linux on every release.** Each GitHub Release carries a Windows installer
  (`Dora-vX.Y.Z-windows-x64-setup.exe`) and a Linux AppImage (`…-linux-x86_64.AppImage`). The README's new
  **Install on desktop** section covers installing them.
- **Quit the desktop app.** It has a tray icon with Open Dora and Quit, and **Settings → About → Quit Dora**
  works where the desktop shows no tray icons.
- The desktop app always opens at `http://127.0.0.1:5180`, so your sign-in and settings carry over between
  launches, and opening it while it's running brings it back up instead of starting a second copy.
- The Windows build script takes `-Installer` (Inno Setup); the macOS one takes `--dmg` for building yourself.

### Fixed

- The desktop app no longer fails on first start: its bundle now carries all of Dora, not just part of it.

## [1.0.1] - 2026-11-12

### Changed

- **One port for the Docker install.** The container's port 5174 now serves the API under `/api/` as well
  as the app, so a reverse proxy only needs to forward to 5174, and the app works on whatever address you
  open it on. Port 5170 still answers directly. Behind a proxy, client addresses (login limits, the audit log)
  come through correctly.

### Fixed

- Copying `.env.example` for a server install no longer starts the container in development mode: the
  Docker stack always runs in production.
- Running from source with the copied `.env.example` no longer fails creating `/app/data`.
- The README's Settings paths, plain-HTTP note and reverse-proxy steps match the app.

## [1.0.0] - 2026-11-12

The first official release. Dora keeps track of everything edible in the house
without making you count tea bags, and builds shopping, cooking, meal planning
and price tracking on top of that. It is free, open source and self-hosted.

Earlier version numbers (0.1.0 to 0.7.0, and 2.0.0) were development builds and never
released. Their history is in the git log.

### Stock

- Track what you have by level (Well-Stocked, Low, Out) rather than exact counts,
  with expiry dates, essentials, groups, and locations as a simple tree.
- Stock overview with search, filters, sorting, bulk actions and one-tap
  add-to-list from any row.
- A detail page per item with its history, the recipes, lists and meal plans
  that use it, its substitutes, and how much your upcoming meals will need. Its
  Products tab holds the products linked to it, your preferred buys and the
  prices you've paid.
- Stocktake mode with Review, Walk and Sweep phases. It asks about the items
  Dora is least sure of first.
- Optional inference (off by default): Dora estimates what you've probably run
  out of from your history and flags it on stock, recipes, lists and the
  planner. It never changes a level for you.
- Optional scanning (off by default): register real barcodes against products,
  look up new items on Open Food Facts, and print QR labels for your own items.

### Shopping lists

- One list from first item to receipt: add, price and tick items on the same
  list. Ticking an item restocks it straight away, and unticking puts its old
  level back. A finished list reads as a receipt you can still amend.
- Lists can be built from what's running low, a recipe or a meal plan. Items
  can be added automatically when they drop to Low, and a name nothing matches
  can be added as a new stock item straight onto the list.
- Group a list by store, location, group or A to Z. Plan which store each item
  comes from, set a shop day, and see the total, then what's left to spend once
  you start ticking.
- Prices you enter while shopping become your own price history, and receipt
  photos can be attached.
- List templates for the shops you repeat.

### Recipes and cook mode

- A cookbook with filters for what you can cook now, what uses expiring food,
  time of day, ingredients you have or don't, health rating and calories.
- Import recipes from a URL or pasted text. Recipes support sections, optional
  ingredients, tools, photos, structured steps with their own timers, and
  versions.
- Each recipe shows its cost per serving, with a breakdown that explains any
  ingredient it couldn't price. Packs, cloves and "to taste" are priced
  sensibly.
- Nutrition from a USDA dataset you import, with Health Star Rating or
  Nutri-Score. Gaps are named and can be fixed from the recipe.
- A hands-free cook mode: voice commands, read-aloud steps, timers that
  survive a reload, scaling to how many you're cooking for, highlights for
  the tools each step needs, and one-off ingredient swaps. When you finish,
  it takes what you used out of stock.

### Meal planning

- Plan by week or on a month calendar, with meal slots your household chooses.
- "Build my week" fills a week from your recipes, within a budget and serving
  count you set, and lets you swap or reshuffle what it picks.
- Cook once for several days, reuse templates, see what's missing and what the
  week costs, and send the shortfall to a list.
- Look back over past meals and confirm what you actually cooked.
- Two devices can edit the same week at once.

### Prices, products and deals

- "Your prices": every price you log builds a history per item, with charts,
  per-100g/100ml comparisons, and loose and boxed buys kept apart.
- "Should I buy this?" judges a price against what you usually pay.
- My Products links real store products to your stock items, including
  products you add yourself for shops Dora can't check. A product can be linked
  as you save it from Product Search.
- Price alerts, price drops and a weekly deals email.
- Store prices come from the separate, self-hosted Dora companion, which pushes
  products in through an ingestion API with its own access keys. Dora never
  scrapes stores itself.

### Dashboard, reports and alerts

- A dashboard of nine cards you can hide and reorder: what to cook next, what's
  missing this week, your stock, kitchen health, your budget and more.
- Reports on spending, savings against your usual prices, cooking and waste.
  Cards can be hidden, widened and reordered.
- An alerts hub for expiry, low stock, price watches and an upcoming-fortnight
  timeline. Alerts can be snoozed or dismissed, and you choose which ones
  notify you.
- Alerts by email, web push and an optional evening brief.

### Ask Dora

- An assistant that answers questions, adds things to lists and points you to
  the right page. It works with no language model at all by default.
- Bring your own model per user: Ollama, OpenAI, Anthropic or Google Gemini.
  With one connected, Dora also answers how-to questions from the Help guides.
- Spoken replies with downloadable neural voices, and speech input in every
  browser, including Firefox.

### Setup, accounts and settings

- A one-time setup page creates the first admin. It can also open a demo filled
  with sample data, and leaving the demo returns you to a clean install.
- A welcome tour sets your household size, language, regional formats and the
  features you want.
- Multiple users. Sign-ups are closed by default: the admin adds people, and
  can open self-registration if they want to.
- Optional features have their own switches: money and budgets, nutrition,
  meal planning, scanning, inference and the assistant. Turn off what you don't
  use and it disappears.
- Light and dark themes in several palettes, a System option that follows your
  device, and a choice of fonts and text sizes.
- Dates, numbers, currency, units and printed or emailed documents follow your
  household's region.
- Built-in Help guides, with (?) links beside the parts of the app they explain.

### Install and operations

- Runs as one Docker container (API and web app). SQLite by default; Postgres
  is supported.
- Configuration lives in environment variables. Database migrations run on
  start.
- Backups: download a full backup or keep a library of them, inspect one before
  restoring, and choose which sections to restore. A backup changed on disk
  can't be restored.
- Import stock from a spreadsheet, using a blank template you download.
- Installable as a PWA, with a read-only offline mode. Also available as a
  native Android app and desktop bundles for Windows, macOS and Linux.
- Settings → About shows the exact build you're running, and admins are told
  when a new release is out.
- Built for a home network or behind your own reverse proxy: Secure cookies by
  default, the first admin can be locked to one email address, the API runs as
  a non-root user, and reset links are built only from your configured public
  URL. See the README's security section.
