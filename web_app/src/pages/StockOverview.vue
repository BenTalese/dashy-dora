<template>
    <q-page class="q-pa-md stock-overview" :style-fn="appShellStyleFn">
        <!-- Header bar — FU-121: New item · Scan · Stocktake · Bulk select
             · Log price · Export.
             2026-08-15 feedback: on phones this row was eating a quarter of
             the screen, so every action drops its label there and rides its
             icon alone (`:label="compactToolbar ? undefined : '…'"`, tooltip
             carries the name). The filter toggle + search then move to their
             own second row where the search can actually fill the width,
             instead of being crushed onto the end of the action row. -->
        <div class="row items-center q-gutter-sm stock-toolbar">
            <!-- 2026-08-20 feedback: "does the top row of toolbar buttons
                 scroll on mobile? It should". It didn't — the row wrapped, so
                 an install with Scan + Log price + Stocktake all on pushed
                 Export onto a second line and the toolbar ate the viewport
                 again. Same treatment the two filter rows already have
                 (`FilterRow`): one no-wrap band that scrolls sideways, the
                 controls running off the edge being the affordance. -->
            <div class="row items-center no-wrap stock-toolbar__actions">
            <BaseButton
                variant="primary"
                :icon="ICONS.add"
                :label="compactToolbar ? undefined : 'New item'"
                aria-label="New item"
                @click="onCreateClick"
            >
                <BaseTooltip v-if="compactToolbar">New item</BaseTooltip>
            </BaseButton>
            <!-- FU-378 — action-first scan. Opens the camera in the default
                 "open item" action; the current action is shown and switched
                 from inside the overlay (see the #controls slot below), so
                 the user can keep scanning and always see what each scan
                 does. Gated on scanningEnabled. -->
            <BaseButton
                v-if="scanningEnabled"
                variant="secondary"
                :icon="ICONS.qr_code_scanner"
                :label="compactToolbar ? undefined : 'Scan'"
                aria-label="Scan"
                @click="openScan"
            >
                <BaseTooltip v-if="compactToolbar">Scan</BaseTooltip>
            </BaseButton>
            <!-- Gated on the install-wide stocktake switch (2026-08-20
                 feedback) — off ⇒ the household doesn't use stocktake and
                 this button, the row's needs-check marker and the queue
                 fetch below all go away. -->
            <BaseButton
                v-if="stocktakeEnabled"
                variant="secondary"
                :icon="ICONS.fact_check"
                :label="stocktakeLabel"
                :aria-label="stocktakeAriaLabel"
                :attention="stocktakeEssentialOverdue > 0"
                to="/stocktake"
            >
                <!-- The glow, **gated on essentials** (owner call 2026-08-20,
                     amending D-14). D-14 had removed it outright as motion
                     spent on the least urgent thing on the page. The owner's
                     amendment is better than either extreme: the problem was
                     never the glow, it was the *condition* — "something is due
                     a count" is true in any real pantry, so a glow on it is
                     wallpaper, and feedback L103 ("I almost didn't see it") is
                     what wallpaper feels like from the inside. Gated on items
                     you flagged essential it fires rarely, which is the only
                     way an interruption keeps working.
                     The count still rides the label (or this badge when the
                     label is dropped) whether or not it glows, and the aria
                     label names the essential count so the glow's reason is
                     available to a screen reader too. -->
                <!-- 2026-08-20 feedback: "instead of text '(# due)' … just
                     put a number in a chip". Inline rather than `floating`:
                     the actions row scrolls now, and a floating badge hangs
                     outside the button box where the scroller clips it. Same
                     chip at every width — the label above is what drops on a
                     phone, not the count. -->
                <q-badge v-if="stocktakeOverdue > 0" color="primary" class="q-ml-xs">
                    {{ stocktakeOverdue }}
                </q-badge>
                <BaseTooltip v-if="compactToolbar">{{ stocktakeAriaLabel }}</BaseTooltip>
            </BaseButton>
            <BaseButton
                v-if="!bulkMode"
                variant="secondary"
                :icon="ICONS.checklist"
                :label="compactToolbar ? undefined : 'Bulk select'"
                aria-label="Bulk select"
                @click="bulkMode = true"
            >
                <BaseTooltip v-if="compactToolbar">Bulk select</BaseTooltip>
            </BaseButton>
            <BaseButton
                v-else
                variant="secondary"
                :icon="ICONS.close"
                :label="compactToolbar ? undefined : 'Cancel'"
                aria-label="Cancel bulk select"
                @click="cancelBulk"
            >
                <BaseTooltip v-if="compactToolbar">Cancel bulk select</BaseTooltip>
            </BaseButton>
            <!-- 2026-08-15 feedback: "Log a price" moves off the dashboard
                 and onto the surface where the user is actually looking at
                 the item they want to price. Same `useLogPrice()` sheet the
                 dashboard opened, so there's one flow, not two (R-003) —
                 it just picks the stock item first. Money-gated to match the
                 row-level button. On phones this toolbar entry is the ONLY
                 way in: the per-row price buttons hide there to give the row
                 its horizontal space back. -->
            <BaseButton
                v-if="moneyEnabled"
                variant="secondary"
                :icon="ICONS.cash_plus"
                :label="compactToolbar ? undefined : 'Log price'"
                aria-label="Log a price"
                @click="openLogPrice()"
            >
                <BaseTooltip v-if="compactToolbar">Log a price</BaseTooltip>
            </BaseButton>
            <!-- Feedback 2026-06-18 (round 3): Export rides BaseButton
                 (secondary) so it sits flush with the other toolbar
                 buttons. The dropdown menu hangs off the BaseButton via
                 q-menu — same UX, consistent chrome. -->
            <BaseButton
                variant="secondary"
                :icon="ICONS.export_data"
                :label="compactToolbar ? undefined : 'Export'"
                aria-label="Export"
            >
                <q-menu auto-close>
                    <q-list dense style="min-width: 200px">
                        <!-- both exports respect the
                             currently filtered set. `filteredIds` is undefined
                             when no filters are active so the server-side
                             fast-path stays "export everything". -->
                        <q-item clickable @click="overviewExport.downloadCsv(filteredIds)">
                            <q-item-section avatar>
                                <q-icon :name="ICONS.file_download" />
                            </q-item-section>
                            <q-item-section>Export as CSV</q-item-section>
                        </q-item>
                        <q-item clickable @click="overviewExport.openPrintView(filteredIds)">
                            <q-item-section avatar>
                                <q-icon :name="ICONS.print" />
                            </q-item-section>
                            <q-item-section>Print / Save as PDF</q-item-section>
                        </q-item>
                    </q-list>
                </q-menu>
            </BaseButton>

            </div>

            <!-- Desktop keeps the filter toggle + search on this same row,
                 pushed right. On phones `stock-toolbar__find` wraps to its
                 own line (see the scoped media query) so the search input
                 gets the full width instead of a 280px sliver. -->
            <q-space class="gt-xs" />
            <div class="row items-center q-gutter-sm no-wrap stock-toolbar__find">
                <!-- Feedback 2026-06-18: Filter toggle moved into the main
                     toolbar so the FilterBar doesn't get its own row of chrome
                     just for the toggle button. Same v-model + count drives
                     the panel below. -->
                <FilterToggleButton
                    v-model="filtersExpanded"
                    :active-count="filters.activeFilterCount.value"
                    :compact="compactToolbar"
                    @clear="clearAllFilters"
                />
                <q-input
                    ref="searchInputRef"
                    v-model="filters.searchText.value"
                    class="col"
                    outlined
                    dense
                    debounce="150"
                    placeholder="Search"
                    clearable
                    :autofocus="!compactToolbar"
                >
                    <template #prepend>
                        <q-icon :name="ICONS.search" />
                    </template>
                </q-input>
            </div>
        </div>

        <!-- Summary counts moved to the sticky PageCountsFooter (A7). -->

        <!-- Quick filters ─ standardised via FilterBar (A4) ────────────── -->
        <!-- Feedback 2026-06-18: panel-only mode (`:toolbar="false"`); the
             toggle button lives in the page toolbar above. -->
        <FilterBar
            v-model="filtersExpanded"
            :toolbar="false"
            :active-count="filters.activeFilterCount.value"
            @clear="clearAllFilters"
        >
            <template #filters>
            <!-- ── Row 1: quick filters ────────────────────────────────────
                 2026-08-15 feedback: the toggle chips and the deep-link
                 chips now live on their own row ABOVE the input filters
                 rather than interleaved with the dropdowns. On phones the
                 row scrolls horizontally (`FilterRow`) instead of
                 wrapping to four lines — an open filter panel used to eat
                 half the screen.
                 The (?) info icons that trailed Use soon / Essential /
                 Open are gone: each chip says what it does,
                 and the tooltips were repeating the label back at the user.
                 The one genuinely non-obvious rule — what the row colours
                 mean — moved to Help → Guides ("What the colours and
                 outlines mean"), which is where a reference belongs. -->
            <FilterRow>
                <!-- FU-108: chip cluster ordered by usage frequency —
                     highest-signal alert chip leads. -->
                <FilterChip v-model="filters.hasAlertOnly.value" :icon="ICONS.warning" active-color="negative">
                    Needs attention
                </FilterChip>

                <FilterChip v-model="filters.useSoonOnly.value" :icon="ICONS.expiry" active-color="warning">
                    Use soon
                </FilterChip>

                <FilterChip v-model="filters.essentialsOnly.value" :icon="ICONS.flag" active-color="secondary">
                    Essential
                </FilterChip>

                <FilterChip v-model="filters.openOnly.value" :icon="ICONS.lock_open" active-color="secondary">
                    Opened
                </FilterChip>

                <!-- The "Needs check" chip was retired 2026-08-21 (owner call).
                     It sat in a row of *pantry-state* filters while describing
                     *data staleness*, on a different axis and a different data
                     source from its neighbours — and the surface that already
                     owns "what's due a count" is the Stocktake page the toolbar
                     button goes to. The queue ids still load: they paint the
                     row's dashed needs-check marker. Don't re-add the chip. -->

                <!-- "Used in a recipe" filter removed
                     (low signal; the recipe pages own that view). -->

                <q-chip
                    v-if="filters.cartFilter.value !== 'all'"
                    clickable
                    color="primary"
                    text-color="white"
                    removable
                    @remove="filters.cartFilter.value = 'all'"
                >
                    <q-icon :name="ICONS.shopping_cart" size="14px" class="q-mr-xs" />
                    {{ filters.cartFilter.value === 'on_list' ? 'On a list' : 'Not on any list' }}
                </q-chip>

                <!-- Recipe-ingredients filter — set via deep-link from a
                     recipe card on the stock-item detail page. The chip is
                     the only UI surface for the filter (no dropdown);
                     removing it clears the deep-link state. -->
                <q-chip
                    v-if="filters.recipeFilter.value !== null
                        && (filters.recipeFilterContext.value !== null || !recipesHydrated)"
                    clickable
                    color="primary"
                    text-color="white"
                    removable
                    @remove="clearRecipeFilter"
                >
                    <q-icon :name="ICONS.menu_book" size="14px" class="q-mr-xs" />
                    {{ recipeFilterChipLabel }}
                </q-chip>
            </FilterRow>

            <!-- ── Row 2: input filters (level / sort / location / group) ── -->
            <!-- 2026-08-16 feedback: same sideways-scroll treatment as the
                 quick-filter row above. Four 180px dropdowns wrapped to
                 two or three lines on a phone, which is the same "open
                 filter panel eats the viewport" problem the chip row was
                 fixed for — the two rows now behave identically. -->
            <FilterRow variant="fields">
            <!-- single dropdown defaults to "Any level". The field is
                 *titled* "Stock level" and *reads* "Any level" until you pick
                 one (`empty-text`) — writing the empty state as the label made
                 it float up and caption the field with "Any level" while the
                 value beneath said "Stocked" (2026-08-21 feedback).
                 Per-level chips with count badges retired; counts live in
                 the sticky footer now (PageCountsFooter).
                 Feedback (2026-06-30): the option list and trigger both
                 render the level colour-dot, matching the detail-page
                 picker so the three surfaces look identical. -->
            <BaseSelect
                v-model="filters.levelFilter.value"
                :options="stockLevels"
                :option-label="(o: StockLevel) => o.name"
                :option-value="(o: StockLevel) => o.stock_level_id"
                emit-value
                map-options
                clearable
                label="Stock level"
                empty-text="Any level"
                dialog-title="Stock level"
            >
                <!-- 2026-08-20 feedback: "icons for stock level, group and
                     location filters too? Can use same as what is used
                     elsewhere". Same glyphs Settings uses for the two
                     taxonomies, and the same D-005 rule the cookbook filter
                     strip follows — every control carries one so the row
                     scans as a set. -->
                <template #prepend><q-icon :name="ICONS.stockLevel" size="18px" /></template>
                <template #selected-item="scope">
                    <span class="row items-center no-wrap">
                        <StockLevelDot
                            :sequence="filterLevelSequence"
                            dot-class="q-mr-sm"
                        />
                        {{ scope.opt.name }}
                    </span>
                </template>
                <template #option="scope">
                    <q-item v-bind="scope.itemProps">
                        <q-item-section avatar>
                            <StockLevelDot :sequence="scope.opt.sequence" />
                        </q-item-section>
                        <q-item-section>{{ scope.opt.name }}</q-item-section>
                    </q-item>
                </template>
            </BaseSelect>

            <!-- FU-108: sort ahead of location/group refinements —
                 users pick a sort axis far more often than they narrow
                 by location or group. -->
            <SortControl
                v-model:sort-by="filters.sortBy.value"
                v-model:sort-dir="filters.sortDir.value"
                :options="STOCK_SORT_OPTIONS"
            />

            <BaseSelect
                v-model="filters.locationFilter.value"
                :options="filters.locationOptions.value"
                emit-value
                map-options
                use-input
                fill-input
                hide-selected
                input-debounce="200"
                clearable
                label="Location"
                empty-text="Any location"
                dialog-title="Location"
                @filter="filters.filterLocations"
            >
                <template #prepend><q-icon :name="ICONS.place" size="18px" /></template>
            </BaseSelect>

            <BaseSelect
                v-model="filters.groupFilter.value"
                :options="filters.groupOptions.value"
                emit-value
                map-options
                clearable
                label="Stock group"
                empty-text="Any group"
                dialog-title="Stock group"
            >
                <template #prepend><q-icon :name="ICONS.tag_multiple" size="18px" /></template>
            </BaseSelect>
            </FilterRow>
            </template>
        </FilterBar>

        <!-- Bulk action bar ─────────────────────────────────────────────
             Round-16: outer wrapper has `q-py-xs` (4px) — just enough
             buffer for q-slide-transition's height measurement to
             settle smoothly, without creating cavernous empty space
             when the bar is closed. Unlike FilterBar, this wrapper
             has no always-visible content (no toolbar row inside it),
             so q-py-md left ~32px of dead height even when collapsed. -->
        <div class="bulk-bar q-py-xs">
        <q-slide-transition>
            <div v-if="bulkMode" class="dora-subbar">
                <div class="dora-subbar__inner">
                    <div class="row items-center q-gutter-sm">
                    <q-icon :name="ICONS.checklist" />
                    <span class="text-weight-medium">{{ bulkSelection.size }} selected</span>
                    <q-space />
                    <BaseButton variant="subtle" dense label="Select visible" @click="selectVisible" />
                    <BaseButton
                        variant="subtle"
                        dense
                        label="Deselect all"
                        :disable="bulkSelection.size === 0"
                        @click="deselectAll"
                    />
                    <BaseButton
                        variant="ghost"
                        dense
                        :icon="ICONS.add_shopping_cart"
                        label="Add to list…"
                        :loading="bulkBusy"
                        :disable="bulkSelection.size === 0"
                        @click="bulkAddToListPrompt"
                    />
                    <BaseButton
                        variant="ghost"
                        dense
                        :icon="ICONS.remove_shopping_cart"
                        label="Remove from list…"
                        :loading="bulkBusy"
                        :disable="bulkSelection.size === 0"
                        @click="bulkRemoveFromListPrompt"
                    />
                    <BaseButton
                        variant="ghost"
                        dense
                        :icon="ICONS.drive_file_move"
                        label="Move location"
                        :disable="bulkSelection.size === 0"
                        @click="openMoveDialog"
                    />
                    <BaseButton
                        variant="ghost"
                        dense
                        :icon="ICONS.replay"
                        label="Restock"
                        :loading="bulkBusy"
                        :disable="bulkSelection.size === 0"
                        @click="bulkRestock"
                    />
                    <BaseButton
                        variant="ghost"
                        dense
                        :icon="ICONS.wasted"
                        label="Log waste…"
                        :loading="bulkBusy"
                        :disable="bulkSelection.size === 0"
                        @click="openBulkWasteDialog"
                    />
                    <BaseButton
                        v-if="scanningEnabled"
                        variant="ghost"
                        dense
                        icon="qr_code_2"
                        label="Print QRs"
                        :disable="bulkSelection.size === 0"
                        @click="bulkPrintQrs"
                    />
                    </div>
                </div>
            </div>
        </q-slide-transition>
        </div>

        <!-- Splitter: item list on the left, in-page detail peek on the right.
             C-1b.2 (L117, L118): peek opens at `PEEK_OPEN_PCT` (50%), and while a peek
             is open the drag-range is clamped to [40%, 65%] so neither pane
             gets squished to an unusable width. When no peek is open we let
             the list go full-width (100%), so the limits are dynamic. -->
        <q-splitter
            v-model="splitPct"
            :limits="splitterLimits"
            :disable="!peekId"
            unit="%"
            separator-class="dora-splitter__separator"
            class="stock-splitter"
            :class="{ 'stock-splitter--peeking': !!peekId }"
        >
            <!-- Feedback 2026-06-18 (round 3): the user picked a clean
                 vertical bar over the gripper dots. The separator now
                 paints a coloured vertical line that brightens to accent
                 on hover; the cursor change + colour cue carry the
                 draggability signal. No #separator template content
                 needed — the bar IS the separator. -->
            <template #before>
                <div class="q-pt-xs stock-list-pane">
                    <!-- small lists keep the glide-in
                         ListTransition (DS4 perceived-perf masking, see
                         STOCK_OVERVIEW_PERF.md); large lists swap to
                         a windowed list so a >50-item pantry actually
                         renders smoothly. Threshold matches the legacy
                         page-1 cap so behaviour stays familiar below it. -->
                    <ListTransition
                        v-if="filters.filteredStockItems.value.length > 0 && filters.filteredStockItems.value.length <= VIRTUAL_SCROLL_THRESHOLD"
                        tag="div"
                        class="q-list stock-list"
                        :style="listStyle"
                    >
                        <StockItemRow
                            v-for="(item, idx) in filters.filteredStockItems.value"
                            :key="item.stock_item_id"
                            :item="item"
                            :bulk-mode="bulkMode"
                            :selected="bulkSelection.has(item.stock_item_id)"
                            :focused="focusedIndex === idx"
                            :peeking="peekId === item.stock_item_id"
                            :needs-check="needsCheckIds.has(item.stock_item_id)"
                            @click="onRowClick"
                            @bulk-toggle="toggleBulk"
                            @filter-location="filters.locationFilter.value = $event"
                            @long-press="onRowLongPress"
                        />
                    </ListTransition>
                    <div
                        v-else-if="filters.filteredStockItems.value.length > VIRTUAL_SCROLL_THRESHOLD"
                        ref="windowedListRef"
                        class="q-list stock-list"
                        :style="listStyle"
                    >
                        <div :style="{ height: `${rowWindow.padTop.value}px` }" />
                        <div
                            v-for="(item, offset) in windowedItems"
                            :key="item.stock_item_id"
                            class="stock-list__slot"
                        >
                            <StockItemRow
                                :item="item"
                                :bulk-mode="bulkMode"
                                :selected="bulkSelection.has(item.stock_item_id)"
                                :focused="focusedIndex === rowWindow.start.value + offset"
                                :peeking="peekId === item.stock_item_id"
                                :needs-check="needsCheckIds.has(item.stock_item_id)"
                                @click="onRowClick"
                                @bulk-toggle="toggleBulk"
                                @filter-location="filters.locationFilter.value = $event"
                                @long-press="onRowLongPress"
                            />
                        </div>
                        <div :style="{ height: `${rowWindow.padBottom.value}px` }" />
                    </div>

                    <!-- Loading, failed and empty are three different states
                         (D-007). -->
                    <CardLoadError
                        v-else-if="stockLoadFailed"
                        class="q-mt-md q-mr-md"
                        line="I couldn't load your stock just now."
                        @retry="loadPage"
                    />
                    <div v-else-if="!stockItemStore.loaded" class="stock-skeleton" aria-busy="true">
                        <AppSkeleton v-for="n in 8" :key="n" type="rect" width="100%" :height="`${rowHeight - 8}px`" />
                    </div>

                    <!-- Empty state ───────────────────────────────────── -->
                    <!-- Carries its own right margin: the pane's padding moved
                         onto the scrolling list, and this branch isn't it. -->
                    <q-banner v-else class="dora-bg-sunken q-mt-md q-mr-md" rounded>
                        <template v-if="stockItems.length === 0">
                            <div class="text-subtitle1 q-mb-sm">Your pantry is empty.</div>
                            <div class="text-body2 q-mb-md dora-text-secondary">
                                Start by adding an item, or build your pantry from things you
                                already track elsewhere.
                            </div>
                            <div class="q-gutter-sm">
                                <BaseButton variant="primary" :icon="ICONS.add" label="New item" @click="onCreateClick" />
                                <BaseButton
                                    variant="secondary"
                                    :icon="ICONS.menu_book"
                                    label="Create from a recipe's ingredients"
                                    @click="goToRecipes"
                                />
                                <BaseButton
                                    variant="secondary"
                                    :icon="ICONS.shopping_cart"
                                    label="Import from a shopping list"
                                    @click="goToLists"
                                />
                            </div>
                        </template>
                        <template v-else>
                            No items match the current filters.
                            <BaseButton variant="ghost" dense label="Clear" @click="clearAllFilters" />
                        </template>
                    </q-banner>
                </div>
            </template>

            <template #after>
                <div v-if="peekId" class="stock-peek">
                    <StockItemDetailPage
                        ref="peekPage"
                        :id-override="peekId"
                        embedded
                        @close="void setPeek(null)"
                        @open-detail="void setPeek($event)"
                    />
                </div>
            </template>
        </q-splitter>

        <PageCountsFooter v-if="stockItems.length > 0" :counts="filters.footerCounts.value" />

        <CreateStockItemDialog
            v-model="createDialogOpen"
            :prefill="createDialogPrefill"
            @created="createDialogPrefill = null"
        />

        <BulkMoveLocationDialog
            v-model="moveDialogOpen"
            :count="bulkSelection.size"
            :location-options="filters.moveTargetOptions.value"
            :busy="bulkBusy"
            @confirm="bulkMove"
        />

        <!-- Bulk "Log waste" — reuses the single-item reason picker
             (R-001). One reason applies to every selected item; each
             item gets its own StockItemWasteEvent (reason-only per
             PROPOSAL_WASTE_MINIMISATION §5). -->
        <MarkAsWastedDialog
            v-model="bulkWasteOpen"
            :item-name="bulkWasteItemName"
            :subline="bulkWasteSubline"
            @submit="onBulkMarkAsWasted"
        />

        <!-- ── Scan (N5 + FU-378 action-first mode) ──────────────────
             `open` action → jump to the matched item's detail page (legacy
             N5 behaviour, closes on first decode). A `level` action stays
             open, applying the chosen level to each scanned item and
             reporting the per-item outcome via the overlay's result banner.
             The current action is shown + switched in the #controls slot, so
             the user always sees what a scan does and can change it without
             leaving the camera. -->
        <ScanOverlay
            ref="scanOverlayRef"
            v-model="overviewScanOpen"
            :close-on-decode="scanAction.kind === 'open'"
            :defer-feedback="scanAction.kind === 'level'"
            @decoded="onOverviewScanDecoded"
        >
            <template #controls>
                <BaseButton variant="primary" :icon="currentScanActionIcon">
                    <StockLevelDot
                        v-if="currentScanActionSequence !== null"
                        :sequence="currentScanActionSequence"
                        dot-class="q-mr-sm"
                    />
                    <span>Action: {{ currentScanActionLabel }}</span>
                    <q-icon :name="ICONS.expand_more" size="20px" class="q-ml-xs" />
                    <q-menu auto-close anchor="top middle" self="bottom middle">
                        <q-list dense style="min-width: 240px">
                            <q-item-label header>Scan does…</q-item-label>
                            <q-item
                                v-for="opt in scanActionOptions"
                                :key="opt.label"
                                v-close-popup
                                clickable
                                :active="isCurrentScanAction(opt.action)"
                                active-class="text-primary"
                                @click="selectScanAction(opt.action)"
                            >
                                <q-item-section avatar>
                                    <StockLevelDot
                                        v-if="opt.sequence !== undefined"
                                        :sequence="opt.sequence"
                                    />
                                    <q-icon v-else :name="ICONS.open_in_new" />
                                </q-item-section>
                                <q-item-section>{{ opt.label }}</q-item-section>
                                <q-item-section v-if="isCurrentScanAction(opt.action)" side>
                                    <q-icon :name="ICONS.check" color="primary" />
                                </q-item-section>
                            </q-item>
                        </q-list>
                    </q-menu>
                </BaseButton>
                <div class="scan-action-caption">{{ scanActionCaption }}</div>
            </template>
        </ScanOverlay>
    </q-page>
</template>

<script lang="ts" setup>
    import { appShellStyleFn } from 'src/helpers/appShell';
    import AppSkeleton from 'src/components/AppSkeleton.vue';
    import BaseTooltip from 'src/components/BaseTooltip.vue';
    import CardLoadError from 'src/components/dashboard/CardLoadError.vue';
    import { ICONS } from 'src/style/icons';
    import { storeToRefs } from 'pinia';
    import type { QInput } from 'quasar';
    import { useQuasar } from 'quasar';
    import FilterRow from 'src/components/filters/FilterRow.vue';
    import BaseSelect from 'src/components/BaseSelect.vue';
    import SortControl from 'src/components/filters/SortControl.vue';
    import BaseButton from 'src/components/BaseButton.vue';
    import FilterBar from 'src/components/FilterBar.vue';
    import FilterToggleButton from 'src/components/FilterToggleButton.vue';
    import PageCountsFooter from 'src/components/PageCountsFooter.vue';
    import FilterChip from 'src/components/chips/FilterChip.vue';
    import ScanOverlay from 'src/components/ScanOverlay.vue';
    import BulkMoveLocationDialog from 'src/components/stock/BulkMoveLocationDialog.vue';
    import CreateStockItemDialog from 'src/components/stock/CreateStockItemDialog.vue';
    import MarkAsWastedDialog from 'src/components/stock/MarkAsWastedDialog.vue';
    import type { CreateStockItemPrefill } from 'src/components/stock/createStockItemPrefill';
    import StockItemRow from 'src/components/stock/StockItemRow.vue';
    import StockLevelDot from 'src/components/stock/StockLevelDot.vue';
    import ListTransition from 'src/components/transitions/ListTransition.vue';
    import { useFilterPanelExpanded } from 'src/composables/useFilterPanelExpanded';
    import { useLogPrice } from 'src/composables/useLogPrice';
    import { useMoneyEnabled } from 'src/composables/useMoneyEnabled';
    import { useFeatureFlags } from 'src/composables/useFeatureFlags';
    import { useScanningEnabled } from 'src/composables/useScanningEnabled';
    import { useShortcut } from 'src/composables/useShortcut';
    import { useStockFilters, STOCK_SORT_OPTIONS } from 'src/composables/useStockFilters';
    import { useStockItemActions } from 'src/composables/useStockItemActions';
    import { useStockBulkActions } from 'src/composables/useStockBulkActions';
    import { useStockScan } from 'src/composables/useStockScan';
    import type { Membership } from 'src/models/shoppingList';
    import type { StockLevel } from 'src/models/stockLevel';
    import { useStockOverviewExport } from 'src/composables/useStockOverviewExport';
    import {
        STOCK_ROW_HEIGHT_DESKTOP,
        STOCK_ROW_HEIGHT_MOBILE,
    } from 'src/helpers/stockRowMetrics';
    import { useStockGroupStore } from 'src/stores/stockGroupStore';
    import StocktakeApiService from 'src/services/api/stocktakeApiService';
    import { useRecipeStore } from 'src/stores/recipeStore';
    import { useShoppingListStore } from 'src/stores/shoppingListStore';
    import { useStockItemStore } from 'src/stores/stockItemStore';
    import { useStockLevelStore } from 'src/stores/stockLevelStore';
    import { usePantryBeliefs } from 'src/composables/usePantryBeliefs';
    import { useLocationStore } from 'src/stores/locationStore';
    import StockItemDetailPage from 'src/pages/StockItemDetailPage.vue';
    import { computed, onMounted, ref, watch } from 'vue';
    import { useFixedRowWindow } from 'src/composables/useFixedRowWindow';
    import { useRoute, useRouter } from 'vue-router';

    const $q = useQuasar();

    const { scanningEnabled } = useScanningEnabled();
    // 2026-08-20 — install-wide stocktake switch. Gates the toolbar button,
    // the row's needs-check marker and the queue fetch below.
    const { stocktake: stocktakeEnabled } = useFeatureFlags();
    const { moneyEnabled } = useMoneyEnabled();
    // FU-300's sheet, reused verbatim — the dashboard's "Log a price"
    // quick-action moved here (2026-08-15 feedback) rather than being
    // rebuilt, so both entry points remain one flow.
    const { openLogPrice } = useLogPrice();
    // Phones drop every toolbar label down to its icon; the row was taking
    // a quarter of the screen. Also gates the search autofocus — landing on
    // this page with the keyboard already up is right on desktop and
    // actively annoying on a phone.
    const compactToolbar = computed(() => $q.screen.lt.sm);
    const stockGroupStore = useStockGroupStore();
    const overviewExport = useStockOverviewExport();
    const stocktakeApi = new StocktakeApiService();
    const stocktakeOverdue = ref(0);
    /**
     * How many overdue items are flagged **essential**, server-counted.
     *
     * This is the glow's whole condition (owner call 2026-08-20). D-14 had
     * removed the glow as noise, and the reason it *was* noise is that it fired
     * on "anything is due a count" — which, in a pantry of any size, is always.
     * Gated on essentials it fires on "something you said matters is due", which
     * is rare enough to be worth an interruption. The count is read, never
     * derived from `items` (R-003, and the page is capped at 500 anyway).
     */
    const stocktakeEssentialOverdue = ref(0);
    // PROPOSAL_STOCKTAKE_MODE §7 — the server-owned set of "needs check"
    // ids. Drives the level box's dashed marker (R-003 — SPA never re-derives).
    // Kept as a Set so hasId lookups are O(1) inside the row renderer.
    const needsCheckIds = ref<Set<string>>(new Set());

    async function loadStocktakeCount() {
        // Off ⇒ nothing consumes the answer (button and needs-check marker
        // are both gated) and the server resolves an empty overdue map
        // anyway — so don't spend the request.
        if (!stocktakeEnabled.value) {
            stocktakeOverdue.value = 0;
            stocktakeEssentialOverdue.value = 0;
            needsCheckIds.value = new Set();
            return;
        }
        try {
            // Bumped from limit=1 → 500 so we get the ids alongside the
            // count. 500 is the server's cap; a household with more
            // than that overdue is a pathological state.
            const result = await stocktakeApi.queueAsync(500);
            stocktakeOverdue.value = result.total;
            stocktakeEssentialOverdue.value = result.essential_total;
            needsCheckIds.value = new Set(
                result.items.map((i) => i.stock_item_id),
            );
        } catch {
            stocktakeOverdue.value = 0;
            stocktakeEssentialOverdue.value = 0;
            needsCheckIds.value = new Set();
        }
    }

    // Compact mode shows the count as a floating badge instead, so the
    // label goes bare and the full sentence lives on the tooltip/aria.
    // The essential count is named in the aria/tooltip when it's what's making
    // the button glow — a glow with no stated reason is the thing that made the
    // old one ignorable.
    const stocktakeAriaLabel = computed(() => {
        if (stocktakeOverdue.value === 0) return 'Stocktake';
        const essential = stocktakeEssentialOverdue.value;
        return essential > 0
            ? `Stocktake (${stocktakeOverdue.value} due, ${essential} essential)`
            : `Stocktake (${stocktakeOverdue.value} due)`;
    });
    // 2026-08-20 feedback — the count left the label for a chip, so the label
    // is just the button's name. The full sentence still rides the aria label
    // and the tooltip, which is where a screen reader (and the glow's reason)
    // needs it.
    const stocktakeLabel = computed(() =>
        compactToolbar.value ? undefined : 'Stocktake',
    );

    const router = useRouter();
    const route = useRoute();
    const actions = useStockItemActions();

    const stockItemStore = useStockItemStore();
    const stockLevelStore = useStockLevelStore();
    // inferred-pantry beliefs, loaded once on mount; StockItemRow
    // reads from the shared cache.
    const pantryBeliefs = usePantryBeliefs();
    const locationStore = useLocationStore();
    const shoppingListStore = useShoppingListStore();
    const recipeStore = useRecipeStore();

    const { stockItems } = storeToRefs(stockItemStore);
    const { stockLevels } = storeToRefs(stockLevelStore);
    const { recipes, recipesHydrated } = storeToRefs(recipeStore);

    // Stock groups load locally — no store yet, only needed by the filter
    // dropdown on this page.

    // Windowing (FU-991). Below the threshold the ListTransition glide-in
    // stays, so small pantries feel unchanged; above it only the rows in view
    // mount (`useFixedRowWindow`). Row geometry comes from one place
    // (`stockRowMetrics`) and is used twice: for the window's arithmetic, and
    // as the `--stock-row-height` custom property the row's CSS sizes itself
    // from. They must agree exactly or rows drift from their spacers.
    const VIRTUAL_SCROLL_THRESHOLD = 50;
    const rowHeight = computed(() =>
        $q.screen.lt.sm ? STOCK_ROW_HEIGHT_MOBILE : STOCK_ROW_HEIGHT_DESKTOP,
    );
    const listStyle = computed(() => ({
        '--stock-row-height': `${rowHeight.value}px`,
    }));


    const filters = useStockFilters({
        stockItems: () => stockItems.value,
        stockLevels: () => stockLevels.value,
        locationTree: () => locationStore.tree,
        recipes: () => recipes.value,
        stockGroups: () => stockGroupStore.stockGroups,
        membership: () => shoppingListStore.membership as Membership | null,
    }, { persistScope: 'stock-overview' });

    const windowedListRef = ref<HTMLElement | null>(null);
    const rowWindow = useFixedRowWindow({
        scroller: windowedListRef,
        count: computed(() => filters.filteredStockItems.value.length),
        rowHeight,
    });
    const windowedItems = computed(() =>
        filters.filteredStockItems.value.slice(rowWindow.start.value, rowWindow.end.value),
    );

    // Filter panel expanded state — shared between the toolbar's
    // FilterToggleButton and the FilterBar's collapsible panel. Open iff
    // something is actually filtered (2026-08-20 owner call; see
    // `useFilterPanelExpanded`) — and this page's filters persist across
    // navigation, so coming back to a filtered list comes back to an open
    // panel that says why the list is short.
    const filtersExpanded = useFilterPanelExpanded(
        'stock-overview',
        () => filters.activeFilterCount.value > 0,
    );

    // ── Recipe-ingredients deep-link filter ─────────────────────────────
    // Triggered by the "filter to this recipe's ingredients" action on
    // RecipeCard (currently surfaced on StockItemDetailPage). The query
    // param is the only entry point; the chip is the only on-page UI.
    // The label falls back to "this recipe" while the recipe list is
    // still hydrating so the chip never reads "Ingredients of: " bare.
    const recipeFilterChipLabel = computed(() => {
        const ctx = filters.recipeFilterContext.value;
        const name = ctx?.name ?? 'this recipe';
        return `Ingredients of: ${name}`;
    });
    // Wrap useStockFilters' clearFilters so the recipe deep-link param is
    // stripped from the URL alongside the in-memory state. Without this
    // wrap, "Clear filters" would zero the chip but leave ?recipe= on the
    // URL — a refresh/back would silently reinstate the filter.
    function clearAllFilters() {
        filters.clearFilters();
        if (route.query.recipe) {
            const next = { ...route.query };
            delete next.recipe;
            void router.replace({ path: route.path, query: next });
        }
    }
    function clearRecipeFilter() {
        filters.recipeFilter.value = null;
        // Strip the param so a refresh/back-nav doesn't restore the
        // filter the user just dismissed.
        if (route.query.recipe) {
            const next = { ...route.query };
            delete next.recipe;
            void router.replace({ path: route.path, query: next });
        }
    }
    function applyRecipeQuery(value: unknown) {
        const id = typeof value === 'string' && value.length > 0 ? value : null;
        if (filters.recipeFilter.value !== id) filters.recipeFilter.value = id;
        // Open the filter panel so the chip is visible on landing.
        if (id) filtersExpanded.value = true;
    }
    watch(() => route.query.recipe, applyRecipeQuery, { immediate: true });

    // Sequence of the currently-selected level filter — drives the
    // colour-dot rendered inside the q-select trigger. `null` when "Any
    // level" is active (StockLevelDot falls back to the sunken bg).
    const filterLevelSequence = computed<number | null>(() => {
        const id = filters.levelFilter.value;
        if (!id) return null;
        const seq = stockLevelStore.levelById.get(id ?? '')?.sequence;
        return typeof seq === 'number' ? seq : null;
    });

    // id list passed to the export endpoint when ANY
    // filter (text, level, location, …) is active. `undefined` keeps the
    // server-side "export everything" fast-path so unfiltered exports
    // don't push a URL with hundreds of UUIDs.
    const filteredIds = computed<string[] | undefined>(() => {
        const hasFilter =
            (filters.searchText.value ?? '').trim().length > 0
            || filters.activeFilterCount.value > 0;
        if (!hasFilter) return undefined;
        return filters.filteredStockItems.value.map((i) => i.stock_item_id);
    });

    // ── Splitter peek ────────────────────────────────────────────────────
    // Feedback 2026-06-18: open at 58% (the C-1b.2 50% felt too narrow on
    // the list side). Drag-range clamped to [40, 70] while peeking,
    // [40, 100] when closed (so the list can take the full width).
    const peekId = ref<string | null>(null);
    const peekPage = ref<{ confirmLeave: () => Promise<boolean> } | null>(null);

    /** FU-932: swapping or closing the peek replaces the page's subject
     *  without a route change, so the unsaved-draft prompt is asked here. */
    async function setPeek(stockItemId: string | null) {
        if (stockItemId === peekId.value) return;
        if (peekPage.value && !(await peekPage.value.confirmLeave())) return;
        peekId.value = stockItemId;
    }
    const splitPct = ref(100);
    const splitterLimits = computed<[number, number]>(() =>
        peekId.value ? [40, 70] : [40, 100],
    );
    // C-1b.2 L117: the owner asked for the peek to open at 50 %. The comment
    // on the splitter said 50 while this said 58 (finalisation 05-R41).
    const PEEK_OPEN_PCT = 50;
    watch(peekId, (v) => (splitPct.value = v ? PEEK_OPEN_PCT : 100));

    // two-frame detail nav:
    //   Desktop  → splitter peek (the embedded drawer).
    //   Mobile   → full page navigation (`/stock/<id>`), no drawer.
    // One shared `StockItemDetailPage` powers both (L69). Bulk mode
    // wins over either; long-press enters bulk mode on mobile (see
    // `onRowLongPress` below).
    function onRowClick(stockItemId: string) {
        if (bulkMode.value) {
            toggleBulk(stockItemId);
            return;
        }
        if ($q.screen.lt.md) {
            void router.push(`/stock/${stockItemId}`);
            return;
        }
        void setPeek(peekId.value === stockItemId ? null : stockItemId);
    }

    // L72 — long-press on a stock row (mobile) enters bulk-select with
    // the held item already ticked. v-touch-hold on the row emits this
    // event; no-op on desktop where bulk-mode lives in the top toolbar.
    function onRowLongPress(stockItemId: string) {
        if (!$q.screen.lt.md) return;
        if (!bulkMode.value) bulkMode.value = true;
        if (!bulkSelection.value.has(stockItemId)) toggleBulk(stockItemId);
    }

    // ── Buy-verdict actions ─────────────────────────────────────────────
    // Retired 2026-08-15 with the row's standalone verdict chip. The verdict
    // is now a ring + tooltip on the cart button, and that button's own click
    // already performs the add/remove the chip's one-tap action offered — so
    // there is nothing left for the page to broker. The richer surfaces
    // (stock-item detail, shopping list) still use `useBuyVerdictActions`.

    // ── Keyboard shortcuts (S5) ──────────────────────────────────────────
    const searchInputRef = ref<QInput | null>(null);
    const focusedIndex = ref(-1);

    function focusSearch() {
        searchInputRef.value?.focus();
    }
    function moveFocus(delta: number) {
        const count = filters.filteredStockItems.value.length;
        if (count === 0) return;
        focusedIndex.value = Math.max(0, Math.min(count - 1, focusedIndex.value + delta));
    }
    function openFocused() {
        const item = filters.filteredStockItems.value[focusedIndex.value];
        if (item) onRowClick(item.stock_item_id);
    }
    function addFocusedOrSelected() {
        if (bulkSelection.value.size > 0) {
            void bulkAddToPrimary();
            return;
        }
        const item = filters.filteredStockItems.value[focusedIndex.value];
        if (item) void actions.addToList(item.stock_item_id);
    }

    useShortcut([
        { keys: 'n', scope: 'Stock overview', description: 'New stock item', handler: onCreateClick },
        { keys: 'f', scope: 'Stock overview', description: 'Focus the filter/search', handler: focusSearch },
        // The global "/" stands down on /stock and leaves the key to this page.
        { keys: '/', scope: 'Stock overview', description: 'Focus the filter/search', handler: focusSearch },
        { keys: 'a', scope: 'Stock overview', description: 'Add focused / selected to primary list', handler: addFocusedOrSelected },
        { keys: 'arrowdown', scope: 'Stock overview', description: 'Focus next item', handler: () => moveFocus(1) },
        { keys: 'arrowup', scope: 'Stock overview', description: 'Focus previous item', handler: () => moveFocus(-1) },
        { keys: 'arrowright', scope: 'Stock overview', description: 'Focus next item', handler: () => moveFocus(1) },
        { keys: 'arrowleft', scope: 'Stock overview', description: 'Focus previous item', handler: () => moveFocus(-1) },
        { keys: 'enter', scope: 'Stock overview', description: 'Open the focused item', handler: openFocused },
    ]);

    // ── Bulk select mode ─────────────────────────────────────────────────
    // The selection, the seven bulk-bar actions and the list picker they
    // share live in `useStockBulkActions` (FU-934 / 05-R33); the bar and its
    // two dialogs stay in this template.
    const {
        bulkMode,
        bulkSelection,
        bulkBusy,
        toggleBulk,
        selectVisible,
        cancelBulk,
        deselectAll,
        bulkAddToPrimary,
        bulkRestock,
        bulkWasteOpen,
        bulkWasteItemName,
        bulkWasteSubline,
        openBulkWasteDialog,
        onBulkMarkAsWasted,
        bulkAddToListPrompt,
        bulkRemoveFromListPrompt,
        moveDialogOpen,
        openMoveDialog,
        bulkMove,
        bulkPrintQrs,
    } = useStockBulkActions({
        visibleItems: () => filters.filteredStockItems.value,
        openQrSheet: (ids) => overviewExport.openQrSheet(ids),
    });

    // ── Navigation ───────────────────────────────────────────────────────
    // `goToList` retired with the "On N lists" chip; the
    // cart button owns the list interaction now.
    function goToRecipes() {
        void router.push('/cookbook');
    }
    function goToLists() {
        void router.push('/shopping-lists');
    }

    // ── Create dialog ────────────────────────────────────────────────────
    const createDialogOpen = ref(false);
    // carries a scan-driven prefill (Open Food Facts hit, EAN-only
    // fallback, or product_no_link) so the dialog can seed the name/image/
    // barcode and auto-register the EAN on submit. Cleared on close so the
    // next non-scan "New item" click starts blank.
    const createDialogPrefill = ref<CreateStockItemPrefill | null>(null);
    function onCreateClick() {
        createDialogPrefill.value = null;
        createDialogOpen.value = true;
    }
    watch(createDialogOpen, (open) => {
        if (!open) createDialogPrefill.value = null;
    });

    // ── Scan overlay (N5 + FU-378 action-first mode) ─────────────────────
    // The action switcher, its display state and the decode handlers live in
    // `useStockScan` (FU-934 / 05-R33); the overlay and its action menu stay
    // in this template, bound with `ref="scanOverlayRef"`. A code Dora doesn't
    // know opens the create dialog above, seeded from the scan.
    const {
        overviewScanOpen,
        scanAction,
        scanActionOptions,
        currentScanActionLabel,
        currentScanActionSequence,
        currentScanActionIcon,
        scanActionCaption,
        isCurrentScanAction,
        selectScanAction,
        openScan,
        onOverviewScanDecoded,
    } = useStockScan({
        stockItems: () => stockItems.value,
        stockLevels: () => stockLevels.value,
        openCreateDialog: (prefill) => {
            createDialogPrefill.value = prefill;
            createDialogOpen.value = true;
        },
    });

    async function loadStockGroups() {
        // A failed load leaves the group filter empty rather than failing the page.
        await stockGroupStore.ensureLoadedAsync().catch(() => undefined);
    }

    // Deep-link filter hydration: other screens (e.g. Locations, the
    // dashboard) link here with `?location_id=…&attention=true` to pre-narrow
    // the list. A deep link replaces the session-saved filters rather than
    // stacking on them (an intersection usually lands on zero rows), and the
    // query is replaced away once applied so Back/refresh doesn't re-apply it
    // over whatever the user changed since.
    const DEEP_LINK_FILTER_KEYS = ['location_id', 'attention', 'level_id', 'expiring'] as const;
    function isTruthyFlag(value: unknown): boolean {
        return value === 'true' || value === '1';
    }
    function applyQueryFilters() {
        const q = route.query;
        if (!DEEP_LINK_FILTER_KEYS.some((key) => q[key] !== undefined)) return;
        filters.clearFilters();
        applyRecipeQuery(q.recipe);
        if (typeof q.location_id === 'string' && q.location_id) {
            filters.locationFilter.value = q.location_id;
        }
        if (isTruthyFlag(q.attention)) {
            filters.hasAlertOnly.value = true;
        }
        if (typeof q.level_id === 'string' && q.level_id) {
            filters.levelFilter.value = q.level_id;
        }
        // The Dora Score freshness action narrows to expiring-soon / expired.
        if (isTruthyFlag(q.expiring)) {
            filters.useSoonOnly.value = true;
        }
        const next = { ...q };
        DEEP_LINK_FILTER_KEYS.forEach((key) => delete next[key]);
        void router.replace({ path: route.path, query: next });
    }

    watch(
        () => DEEP_LINK_FILTER_KEYS.map((key) => route.query[key]),
        applyQueryFilters,
    );

    // Open the create dialog when ?create=1 lands — works for both initial
    // arrivals (onMounted) and re-navigations from the command palette when
    // the page is already mounted (Vue Router updates query in place without
    // unmounting). The query is replaced away straight after so a refresh
    // doesn't reopen the dialog.
    function maybeOpenCreateFromQuery(): void {
        if (route.query.create === '1') {
            onCreateClick();
            void router.replace({ path: '/stock', query: {} });
        }
    }
    watch(() => route.query.create, () => maybeOpenCreateFromQuery());

    const stockLoadFailed = ref(false);
    async function loadStock() {
        try {
            await stockItemStore.ensureLoadedAsync();
            stockLoadFailed.value = false;
        } catch {
            stockLoadFailed.value = !stockItemStore.loaded;
        }
    }

    // A lookup that fails leaves its own filter or chip out; it must not stop
    // the rest of the page (M41 in the 2027-01-02 code review).
    async function loadPage() {
        await Promise.allSettled([
            loadStock(),
            stockLevelStore.ensureLoadedAsync(),
            locationStore.ensureLoadedAsync(),
            shoppingListStore.ensureLoadedAsync(),
            recipeStore.ensureLoadedAsync(),
            loadStockGroups(),
            loadStocktakeCount(),
            // load the inferred-pantry beliefs once; rows read them
            // from the shared cache. Non-blocking-safe (fails soft).
            pantryBeliefs.loadAsync(),
        ]);
    }

    onMounted(async () => {
        await loadPage();
        // Apply *after* the supporting data is loaded so the filter chips
        // visibly snap to the linked-from state on the first render.
        applyQueryFilters();
        maybeOpenCreateFromQuery();
    });
</script>

<style scoped>
    .stock-skeleton {
        display: flex;
        flex-direction: column;
        gap: var(--space-2);
        padding-right: var(--space-4);
    }

    /* FU-012: bulk-select banner pairs with the FilterBar panel — both use
       the sunken-well treatment. `.dora-subbar` / `.dora-subbar__inner`
       moved to the shared `src/css/subbar.scss` (2026-08-26) when the
       shopping list adopted the same bar; the rationale and the
       q-slide-transition quirks live there now. */

    /* ── Toolbar (2026-08-15 feedback) ────────────────────────────────
       Desktop: one row, actions left, filter-toggle + search right.
       Phones: the action buttons go icon-only (handled in the template)
       and `__find` wraps to a full-width second line so the search box
       actually has room. `flex-basis: 100%` is what forces the wrap;
       `q-space.gt-xs` is hidden there so nothing pushes against it. */
    .stock-toolbar {
        margin-bottom: var(--space-4);
    }
    /* 2026-08-20 feedback — the action band scrolls sideways instead of
       wrapping, same rule (and same reasoning) as `FilterRow`: the buttons
       running off the edge IS the affordance, so the 2px scrollbar under them
       is noise. `gap` rather than `q-gutter-sm` because the gutter's negative
       margins fight `overflow-x`. Children can't shrink past their own width,
       or the row would compress the labels instead of scrolling. */
    .stock-toolbar__actions {
        gap: var(--space-2);
        overflow-x: auto;
        overflow-y: hidden;
        min-width: 0;
        padding-bottom: 2px;
        scrollbar-width: none;
    }
    .stock-toolbar__actions::-webkit-scrollbar {
        display: none;
    }
    .stock-toolbar__actions > * {
        flex: 0 0 auto;
    }
    .stock-toolbar__find {
        flex: 1 1 auto;
        min-width: 280px;
    }
    @media (max-width: 599px) {
        .stock-toolbar__find {
            flex-basis: 100%;
            min-width: 0;
        }
    }

    /* The filter rows' scroll behaviour and control scale live in
       `components/filters/FilterRow.vue` (2026-08-19). This page and
       RecipesOverview each held a near-identical copy of those ~40 lines,
       which is how the two rows drifted to different control heights; the
       shared component is also where the 44px touch height (B3/D-004) is
       now stated once. */
    /* ── App-shell layout (2026-08-04) ────────────────────────────────
       The page is a fixed-height flex column: chrome (toolbar, filters,
       bulk bar) and the counts footer keep their natural height, the
       splitter takes whatever is left, and all scrolling happens INSIDE
       the splitter panes. The document itself never scrolls.

       Why this replaced the previous CSS: the page was running two
       incompatible scroll models at once. The virtual list capped itself
       at `calc(100vh - 320px)` (an app-shell move, which stopped the
       document from overflowing), while PageCountsFooter used
       `position: sticky; bottom: 0` (a document-scroll move, which only
       works when the document DOES overflow). Net effect: the footer
       only pinned while the peek pane was open — the unbounded detail
       page was the sole thing making the document overflow — and
       QSplitter's flex row stretched the short left pane to match the
       tall right one, leaving a dead gap above the footer. Bounding the
       shell here removes both symptoms by construction rather than by
       counter-patching each one. */
    .stock-overview {
        display: flex;
        flex-direction: column;
        min-height: 0;
    }
    /* Only the splitter flexes; every other direct child (toolbar,
       FilterBar, bulk bar, counts footer) keeps its natural height.
       `min-height: 0` is required — a flex child refuses to shrink below
       its content height without it, which would push the footer back
       off-screen. */
    .stock-overview > .stock-splitter {
        flex: 1 1 auto;
        min-height: 0;
    }
    /* Quasar sets `overflow: auto` on BOTH splitter panels by default
       (quasar.css — `.q-splitter__before, .q-splitter__after`). The left
       panel's list child owns its scroll (see `.stock-list`), so the
       panel must not scroll too, or the same column ends up with two
       nested scrollbars. The right panel keeps the default and is the
       peek's single scroller. */
    .stock-splitter :deep(.q-splitter__before) {
        overflow: hidden;
    }
    .stock-splitter :deep(.q-splitter__after) {
        overflow: auto;
    }
    /* Feedback 2026-06-18 (round 3): the divider is a clean coloured
       vertical bar. When no peek is open it collapses to transparent so
       the full-width list reads cleanly. While peeking the bar paints in
       a muted text-tinted colour and brightens to accent on hover, with
       a wider hit area so it's easy to grab. */
    .stock-splitter :deep(.dora-splitter__separator) {
        background: transparent;
        transition: background-color var(--motion-normal) var(--motion-ease);
    }
    .stock-splitter--peeking :deep(.dora-splitter__separator) {
        width: 6px;
        background: color-mix(in srgb, var(--text-primary) 18%, transparent);
    }
    .stock-splitter--peeking :deep(.dora-splitter__separator):hover {
        background: var(--accent-mark);
    }
    /* Peek pane. Its panel owns the scroll now, so pin the embedded
       detail header. Losing that header on scroll was the 2026-06-18
       (round 2) complaint, and the workaround then was to drop the
       panel's internal overflow entirely — which is what let the peek
       grow unbounded and stretch the left pane. Sticky keeps both: an
       internally-scrolling panel AND a header that stays put. */
    .stock-peek {
        min-height: 0;
    }
    /* The sticky header has to paint an opaque background or the content
       scrolls through it — but it must paint *exactly* what the page behind
       it paints, or the band reads as a deliberate coloured header (2026-08-21
       feedback: "an odd dark green that was added"). In light themes the body
       is `--q-page` (= `--surface-page`); in dark themes Quasar's own
       `body.body--dark { background: var(--q-dark-page) }` out-specifies our
       `body { … }` rule, so the body is Quasar's dark page grey while
       `--surface-page` is the theme's authored page colour — in Pesto Dark,
       a dark green. Matching each mode's real body colour makes the header
       invisible, which is the ask: no visual separation here.
       (The deeper finding — every dark theme's authored `--surface-page` is
       currently dead — was resolved 2026-09-03: `themeService` now syncs
       `--q-dark-page` from `--surface-page`, so the dark body paints the
       theme's authored page colour and one token covers both modes. The
       `body.body--dark` fork that used to match Quasar's grey went with it.) */
    .stock-peek :deep(.stock-detail__header) {
        position: sticky;
        top: 0;
        z-index: 3;
        background: var(--q-page);
    }
    /* Left pane. Fills the splitter panel and hands the scroll to whichever
       list branch is mounted. */
    .stock-list-pane {
        height: 100%;
        display: flex;
        flex-direction: column;
        overflow: hidden;
    }
    /* C-1 Chunk 1 — the virtualised list needs a sized scroll container.
       It now inherits that size from the shell instead of guessing at the
       chrome height with a viewport formula. The two list branches
       (ListTransition below VIRTUAL_SCROLL_THRESHOLD, the windowed list
       above it) are mutually exclusive, so exactly one scroller exists at
       a time and the pane can't nest two. */
    .stock-list {
        flex: 1 1 auto;
        min-height: 0;
        overflow-y: auto;
        /* The pane's right padding lives HERE, on the scroller, not on the
           pane. A scrollbar is painted at the scroller's outer edge, so
           holding the padding here puts the bar hard against the pane edge
           with the gap between it and the rows. With the padding on the
           pane instead, the scroller stopped 16px short and the bar read as
           floating inside the rows with dead space beyond it. */
        padding-right: var(--space-4);
        /* Reserve the gutter so the row width doesn't jump when the list
           crosses from non-scrolling to scrolling (filtering, deleting). */
        scrollbar-gutter: stable;
    }
    /* The windowed path's slot is exactly `--stock-row-height`: the row gap is
       its padding rather than the row's margin, so the box the window counts
       on is the box that renders (FU-991). */
    .stock-list__slot {
        padding-bottom: var(--space-2);
    }
    .stock-list__slot > .stock-row {
        margin-bottom: 0;
    }
    /* Phones paint an overlay scrollbar that takes no layout width, so
       reserving a stable gutter AND a 16px pad just stole ~28px from every
       row for a bar that isn't there (2026-08-15 feedback). Drop both to a
       hairline; the desktop rules above are untouched. */
    @media (max-width: 599px) {
        .stock-list {
            padding-right: var(--space-1);
            scrollbar-gutter: auto;
        }
    }
    /* FU-378 — caption under the in-overlay current-action switcher. Light
       text on the dark camera surface. R-002 carve-out: the camera view is
       dark in every theme, so these literals don't follow a theme token. */
    .scan-action-caption {
        color: rgba(255, 255, 255, 0.82);
        font-size: var(--font-size-sm);
        text-shadow: 0 1px 2px rgba(0, 0, 0, 0.6);
    }
</style>
