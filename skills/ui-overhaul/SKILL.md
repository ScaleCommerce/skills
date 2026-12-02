---
name: ui-overhaul
description: "Audit and consolidate a web app's UI: measure visual drift (hardcoded colors, ad-hoc font sizes, duplicated spacing literals, hand-maintained dark-mode twins, N spellings of one component, hand-rolled copies of the UI library's own button/input re-typed inline, reaching past your own wrapper to the library's raw component, one composite rebuilt from library calls in N files, the same kind of object presented as a modal on one screen and a panel on another, inconsistent action-row order, alignment and commit contract, inconsistent or doubled focus rings and hover states, controls styled for the mouse but not the keyboard), establish a semantic design-token layer, migrate the markup to it, unify duplicated UI into shared primitives, and run hierarchy and polish passes per surface. Also audits the project's own design rules (CLAUDE.md / AGENTS.md) and guard tests, and prunes them: rules an agent invented mid-work that are arbitrary, over-engineered or block good design get deleted, as do rules that are too strict (they veto design ideas) or too loose (they sound binding but catch nothing) — use it for 'too many design rules', 'the agent keeps inventing UI rules', 'the rules make the design worse'. Use this skill whenever the user wants to clean up, unify, or systematize an app's UI, design, or styling — phrases like 'make the design consistent', 'the UI is a mess', 'every screen looks different', 'clean up the frontend', 'extract a design system', 'design tokens', 'dark mode is painful to maintain', 'UI audit', 'consolidate components', 'make it look professional', 'polish pass', 'the focus ring looks wrong', 'hover behaves differently on every screen', or 'should this be a modal or a panel' — and when they ask whether their design rules or guard tests have gone too far or aren't pulling their weight. Also trigger when a restyle or redesign request reveals organic growth (many one-off styles) rather than one bad screen. Works best on Tailwind projects; includes guidance for plain CSS."
---

# UI Overhaul Skill

Take a UI that grew organically and consolidate it into one that reads as designed — the way a senior design engineer would: audit first, decide from measurements, build the vocabulary before migrating to it, and record every decision where the next person will read it. The goal is a genuinely beautiful, coherent app, not compliance: every rule below exists to *free* design effort from maintenance drag, and any rule that starts blocking good design ideas is being misapplied (see "Consolidation must not freeze the design").

## Philosophy

**Measure, then move.** Every claim in the audit and every decision in the execution carries a number, a file reference, or a screenshot. "The type scale is inconsistent" persuades nobody; "726 inline font sizes spanning 19 distinct values, 9 of them half-pixel nudges" makes the case, defines done, and lets you rerun the scan after each phase to prove progress. The bundled scanner produces these numbers; your job is to read the flagged sites and turn counts into findings.

**The second file is the defect.** A one-off literal (`min-h-[26px]` on one component) is a measurement of that component and is fine. The same literal spelled in two files is shared vocabulary kept in two places — the next retune will find one of them. This single test separates "leave it" from "name it": don't force every value into a token, and don't leave any duplicated value out.

**Hand-maintained dark mode is the loudest smell.** Every `bg-white dark:bg-zinc-900` pair is two numbers someone keeps in sync forever, and the dark half silently rots. The fix is never per-call-site discipline — it's a semantic token layer where dark mode is decided once, after which the raw utility becomes unnecessary rather than forbidden.

**Contrast is computed, not eyeballed.** "Looks fine" has shipped 2.50:1 text and 1.71:1 status dots. Check real foreground/background pairs with `contrast.py` — especially small grey text, user-chosen/stored colors, and everything in dark mode. Text owes 4.5:1; graphical objects that carry meaning (dots, borders you must see, icons) owe 3:1.

**Saturation is a budget.** Chrome — navigation, borders, headers, buttons at rest — stays neutral; the saturated pixels carry data (status, identity, priority, warnings). When everything is colored, color says nothing. This is what makes a dense tool read as an instrument panel instead of a circus.

**Record mechanisms, not verdicts.** When you decide something (and especially when you *reject* something), write down the checkable reason where the next reader will look — in the component, next to the token, in the commit. "A full-width rule crosses the avatar gutter" is a mechanism a future redesign can test its idea against; "no lines between comments" is a verdict that bans things nobody evaluated. Scope every rejection to its premise. And keep the record local: a decision noted beside the code it concerns is documentation, while the same sentence promoted into CLAUDE.md is legislation for every future screen.

**Rules are drift too.** Design rules pile up the way one-off styles do — each added in the middle of some task, each locally reasonable, nobody ever deciding the set. Past a certain count they stop producing consistency and start producing its opposite, because no session can hold them all and each obeys a different subset. A rule has to earn its place; one that is arbitrary, over-engineered, or standing in front of a better design gets deleted, not worked around (see "Auditing the rule system").

## Process

### Phase 0 — Audit and report (always first; stop for approval before executing)

1. **Scan for drift:**
   ```bash
   python3 <skill-path>/scripts/scan_ui_drift.py <src-dir>          # human-readable
   python3 <skill-path>/scripts/scan_ui_drift.py <src-dir> --json   # full site lists
   ```
   This measures: raw palette utilities bypassing tokens, hand-maintained dark twins, arbitrary values duplicated across files, the inline font-size ladder, tracking values, raw shadows, hex colors in CSS; then interactive state — the spellings of each hover/focus property, sites that opt out of the focus system, and transitions that name only colors while a state also moves a shadow or transform; then what the markup *is* rather than how it looks: control geometry spelled inline (grouped by signature, so two files sharing one surface as a component spelled twice), controls styled for the mouse only, and shared primitives with almost no call sites; and finally the same question one rung higher, where a component library hides it — **wrappers reached past** (a primitive that re-presents a library component, against the count of files using that component raw) and **repeated library composites** (the same run of library calls with the same salient props, in 2+ files). Read the flagged sites before reporting — counts are signal, not verdicts.

   **A quiet scan is a finding, not a pass.** The value checks can all read zero on a codebase that is still substantially hand-built — every color a token, every size on the ladder — because a hand-rolled copy of your button library is made *entirely of correct utilities*, and a footer that rebuilds your own save bar is made of entirely correct components. Duplication hides one layer above wherever you last looked: values → controls → **library calls** → composites. The last five sections chase it up that ladder, and steps 3–5 below carry it further than any regex can.

   **Read adoption and "reached past" as one number.** A primitive with 2 call sites is a lead; 2 adopted against 6 files hand-rolling the thing it wraps is a finding with a size, a migration list, and a sentence for the report. The scan pairs them for exactly this reason — it was added after a codebase where the adoption list correctly flagged `ui/Modal.vue` at 2 call sites while 6 other files overrode the library modal's content slot, each re-declaring the panel's radius, background and overflow and rebuilding the icon+title header the wrapper existed to end (measured: that header was 40px and round in three of them, 32px on an 8px radius in a fourth). The lead was on the report; the number that makes someone act on it was not.

2. **Read the foundation:** the main stylesheet, Tailwind/theme config, and the component library's theme config (e.g. `app.config.ts` for Nuxt UI). Is there a token layer at all? Is it used? Does the component library's dark theme collapse distinct tokens onto identical values? (Nuxt UI's dark defaults map `bg-muted`, `bg-elevated`, and `border` to one color — borders drawn in the surface's own color are invisible, and `hover:bg-elevated` on `bg-muted` is a 0-delta hover. Check with `getComputedStyle`, not by reading the docs.)

3. **Inventory the idioms.** Start from the scan's control-geometry clusters and its two library-level checks — those are the ones a grep would have to be lucky to find — then count spellings for the idioms it cannot see: section labels (how many combinations of size/weight/uppercase/tracking say "this is a section"?), page headers, empty states, avatars, field rows, menus. Five spellings of one idiom is one component waiting to exist.

   **Inventory the overlay forms too, and this one is not about how things look.** Every app of size has several containers an object can appear in — a centered dialog, a side panel, a full page, an inline expansion — and drifts by presenting *the same kind of object* in two of them. That is invisible to every check above, because each container is internally consistent; the defect is the mapping. List every overlay in the app, what object each presents, and which form it uses, then ask two questions:
   - **Is the form chosen per object, or per interaction?** "Cards open in a panel; everything else is a dialog" is a rule a user learns once. "Viewing is a panel, editing is a dialog" makes them learn the same object twice, and it is how one object ends up with two implementations that then drift apart. Per-object is also the version you can check.
   - **What does each form actually buy here?** A side panel's usual argument is that the surface behind it stays *usable* — but most overlay panels are modal, which freezes that surface and leaves only the visual half of the benefit. Check with the real thing (is the background inert? does it carry `aria-hidden`?) rather than from the pattern's reputation. Both Atlassian and Shopify deprecated their modal drawer; the panels that thrived are part of the layout, not overlays. A modal panel can still be right — seeing where a record sits while you read it is worth something — but write down which half you are buying, because the next person will otherwise re-derive it as a gap.

   Whichever way it lands, the answer belongs in the rules document as a lookup ("this object gets this form"), not as a judgment call at each new surface.

   **Take the action row seriously — it is the most-repeated composite in most apps and the one nobody names.** Every modal footer, every inline editor commit, every delete confirmation is the same object: a primary, a way out, sometimes a destructive escape and a status line. It drifts on four axes that no value scan can see, so check each one explicitly across *every* such row before concluding anything:
   - **Order of the pair** — is the primary first or last? Expect to find both, and expect the split to be principled rather than random: a right-aligned dialog footer and a left-aligned row under a text field can honestly disagree, because the primary belongs at the row's *terminal end* and that end mirrors with the alignment. Establish which rule the codebase is already following before imposing one; most have converged further than they look.
   - **Alignment** — a row that commits a *field* aligns to that field's edge; a row that commits a *surface* aligns to the surface's closing corner. Two alignments is not automatically drift.
   - **Where the keyboard hint lives** — on the button it fires, or floating at the far end of the row? Inconsistency here is almost always the age of each call site rather than a decision, including whether the hint hides on small screens.
   - **Whether the primary carries an icon** — and whether that icon says anything the label does not. "Create + plus" adds the fact that a new thing appears; "Save + check" is a picture of the word next to it.
   - **Whether there is a primary at all — the commit contract.** Does this surface commit per field as you set it, or stage everything behind a Save? Both are defensible, and the axis is which one *this* surface claims. Check it per surface and then check it *within* each one, because the worst version is internal: a settings dialog where adding a column applies instantly (it needs an id back from the server) while renaming and filtering wait for Save is two contracts in one panel, and its "discard unsaved changes?" prompt is then a lie about half of what the user just did — the columns are already gone. Where the object being edited already exists, per-field commit usually wins and takes the whole footer with it; a transaction is what creating and destroying need. That split makes the chrome derivable instead of argued: no Save on an editor, one commit on a wizard, a confirmation on a delete.

   **Then connect what you found to what the project ships.** A geometry cluster plus the theme config you read in step 2 answers two questions at once that neither answers alone: *which* component the cluster should have been (compare the cluster's padding and text step against the library's size ramp — an exact match means it was re-typed by hand), and what a guard against the recurrence should read. Have the guard derive that ramp from the installed library at test time rather than restating the numbers, so a version bump moves the guard with it. Watch for the theme having already been tuned to match the hand-rolls: that means the consolidation was done once and only the originals were left behind, and the migration is mechanical.

4. **Inventory the states, the same way.** Hover, focus, active and disabled drift exactly like colors do — N spellings of one thing, maintained per call site — and nothing in a static reading of the markup shows it. Three questions, in this order:
   - **Where is each state declared, and which layer wins?** This is the one that hides. A global rule that is unlayered or `!important` overrides every component's own decision *and every opt-out written against it without the same weight* — so those opt-outs are dead code that still reads as deliberate, and the component's considered choice never renders. Check with `getComputedStyle` on a real focused element, not by reading the rules. Symptoms: two concentric focus rings (the library's own plus the global one), a component that sets `focus:outline-none` on purpose and gets a ring anyway, a `border-radius` in a global focus rule *mutating the element* so round controls square off.
   - **How many spellings does one state have on one kind of object?** Two different hovers for two kinds of card is drift; a card and a menu item legitimately differ. Group by object, not by file.
   - **Which interactive things have no state at all?** The scan now counts two buckets — controls declaring a hover and no focus, and controls declaring neither — but a count is where this starts, not where it ends: a global stylesheet rule or an ancestor `focus-within` shell may cover any of them, and that is invisible to a per-element check. Read the global focus rule first, then tab through a real form rather than one field. **A zero in the opt-out count means nobody fought the focus system, not that everything reached it** — those two numbers answer different questions and an app can score 0 on the first while most of its controls have no marker at all.
   - **Does each overlay and icon-only control say what it is?** A separate axis from focus and easy to miss beside it, because it is not a *style* — nothing renders differently and no scan sees it. Two specific holes worth checking directly: a dialog that hides its own header (or overrides the content slot wholesale) usually loses its accessible name with it and is announced as nothing at all; and a two-step confirmation that swaps a labelled button for a tick and a cross replaces one named control with two unnamed ones, exactly where the stakes went up. Check the overlays with the accessibility inspector, not by reading the markup — the library supplies the name from a `title` prop the hand-rolled sites skipped.
   - **Absence is not automatically a defect, and this is where a keyboard-first reading pays.** A control reached only by pointer or by a shortcut — a board driven by arrow keys, a palette opened with ⌘K — may be entirely right to carry no focus marker, and painting all of them is busywork that also dilutes the marker where it matters. The question is not "is there a ring" but "does anything in this app invite a keyboard to land here": a tab-order flow, a component deliberately converted from a `<div>` so it could be reached, a documented shortcut. Where a rule bans per-element focus styling to keep focus stated once, check that the rule's own markup-side guard covers *controls* and not only text fields — otherwise it forbids the local fix without ever checking that the global one arrived.

5. **Look at it.** Open the running app (browser tools) in both color modes at realistic data density. Screenshot the main surfaces. Note: invisible borders, 0-delta hovers, hierarchy failures (can you tell a title from its metadata at arm's length?), and any element that lights up on hover but does nothing when clicked.

6. **Spot-check contrast** with `contrast.py` on the real pairs found in steps 2–5.

7. **Audit the rule system itself** — CLAUDE.md / AGENTS.md design sections, guard tests, custom lint rules (see "Auditing the rule system" below). Count the rules and find out who wrote each one before judging any of them; the pile is a finding in its own right. The drift scan is the cross-check in both directions: a loud scan under strict-sounding rules means the rules aren't actually enforced; a quiet scan plus a history of design work stalling against green tests means they're a cage.

8. **Write the report** (format below) and stop for approval of the phased plan. On explicit "just fix it" instructions, present the summary numbers and proceed.

### Phase 1 — The token layer

Build the vocabulary *before* migrating anything to it. Never the reverse: migrating to tokens that don't exist yet produces a second generation of literals.

- **Semantic surfaces and text**, not palette names: `bg-default/muted/elevated/accented`, `text-default/muted/dimmed/highlighted`, `border-default/accented` (or your library's equivalents). Each name is a *role*; dark mode is decided once per role, here.
- **Repair the dark ramp first** if the audit found collapsed steps — every migrated call site inherits the fix for free, and per-call-site workarounds ("use the emphasis border so it's visible") spend emphasis on being merely visible.
- **Type scale: count, then close.** Take the audit's distinct-sizes list and collapse it to ~5–7 named steps, each with a job written beside it ("13px — the workhorse; 12px — labels and metadata"). Tune line-height per step: large type on inherited 1.5 leading is what makes headlines read as scaled-up body text. If the app has genuine display moments (a stat readout, a wordmark), declare a separate display tier with its own tracking rather than letting sites reach past the ladder onto untuned defaults.
- **Elevation as a ramp**: 2–4 shadow tokens defined once per color mode (black-alpha shadows vanish on dark surfaces). Radius as containment depth: small inside a surface, medium for a surface, large for a container of surfaces.
- **Shared geometry**: every duplicated arbitrary value from the audit becomes a named token (`--spacing-column`, `--spacing-row`); one-offs stay literals.
- Every scale is a closed set **with its reasoning written next to the declarations** — the stylesheet is where the measurements live.

### Phase 2 — Migration

Mechanical, batched by family, and free of design changes:

- Raw palette → semantic tokens. Inline font sizes → named steps. Raw shadows → the ramp. Duplicated literals → their new tokens.
- **Migration is not a retune.** If a value should *change* while migrating, that's a design decision — record it separately with its reason. Mixing the two makes both unreviewable.
- Verify each batch with the project's cheapest sufficient check (lint / build); rerun the drift scan after the sweep and quote the delta.
- **Legitimate exceptions are named, with reasons, not silently skipped.** A brand moment (auth page, error page, logo) may keep expressive one-off color — as a written-down exception, so the next person knows it's deliberate.

### Phase 3 — Consolidate primitives

- **One component per idiom — but a different shape is not another spelling.** For each multi-spelling idiom from the audit: build (or adopt) one primitive, migrate every call site, and let the consolidation *reveal* the drift — five section-label spellings at four letter-spacings only become "these are the same thing" once they're one component. Consolidate first, retune second. The counterpart to "the second file is the defect" applies here: before collapsing a set, separate the members that differ by *history* from the ones that differ by *shape*. A field that reads as text until you click it, or that sits chrome-less inside a row because its container draws the boundary, is not a boxed input spelled differently — forcing it into the library component means stripping that component's ring, padding and radius back off, and the plain element was the simpler thing all along. Consolidate the historical half; document where the line falls and why.
- **Prefer the component library's own primitives** before hand-rolling — check what it actually ships (empty states, user rows, keyboard hints, dashboard shells) before building a private version.
- **Finish the migration, or the primitive is worse than nothing.** The scan's adoption list is the check: a shared primitive with one or two call sites, in a codebase where ten files rebuild its shape inline, is a consolidation that was designed and then abandoned. It costs more than never building it — the codebase now carries both the component and every hand-rolled copy, and the component's existence makes the copies *look* like deliberate exceptions. Migrate every call site in the same pass, and where one genuinely cannot adopt it, that reason goes in the primitive's own docstring.
- **"It changes nothing the user sees" is not a reason to skip a migration — it is what a correct one looks like.** Phases 1–3 are defined by producing no visual change; that is the property that makes them safe to run standalone, and quoting it as a cost is how a consolidation pass talks itself out of its own job. If you *do* defer, the honest reasons are risk (a large diff across surfaces you cannot verify), sequencing (it belongs after another change), or scope (the user approved something narrower) — name whichever it is, in those words, in the place the next reader will look. A deferral recorded as "no user-visible outcome" reads to that reader as a decision that the work was pointless, and they will not revisit it.
- **User-chosen / stored colors** (tags, statuses, avatars) need a correction recipe, not raw application: set the *lightness* in CSS and keep the user's hue (`oklch(from var(--swatch) L c h)`). Mixing toward black/white cannot fix a dark stored hex — the output lightness depends on the input's. One recipe, verified with `contrast.py` across the actual offered palette, in both modes.
- Derived identity color (avatar tints from names) beats N identical grey discs on any surface where several people appear.

### Phase 4 — Surface passes

With the vocabulary in place, polish each key surface (main view, detail view/panel, lists, navigation) one at a time:

- **One focal point per surface**; type size/weight express the hierarchy; everything aligns to a shared inset.
- **Honest affordances**: only interactive things light up on hover. Compute the hover delta — a sub-1% lightness change is a rendering fault, not a hover state.
- **One treatment per kind of object, states included.** Correctness is not enough: two hovers that are both honest, both visible and different is still drift, and it is the kind a static scan cannot see. Settle it by asking what the treatment *spends* rather than which looks nicer — a hover that tints the border and title with the brand color spends saturation on a pointer position, which the saturation budget reserves for data; one that lifts and steps the border a neutral notch spends motion instead, and can also answer the click with an `:active` press. Whichever wins, apply it to every member of the class in the same pass and grep for the stragglers — a create-tile or an empty slot may legitimately keep its own highlight, as a written-down exception.
- **Empty states are invitations**: the affordance to add the first item, not a sentence reporting absence. A heading over a void is worse than no heading.
- **Metadata is quieter than content**: a byline smaller than the text it introduces; timestamps behind tooltips carrying the exact moment; action buttons quiet at rest, reachable by keyboard (`focus-within`).
- Density is a feature in a work tool — tighten toward the data, not toward whitespace for its own sake.
- **Record each surface's decisions in the component** as mechanisms with measurements, including the alternatives tried and *why* they failed.
- **When a rule stands in front of the better design, the design is the evidence.** Build the better version, look at it in both modes, and if it holds up, propose deleting the rule — say which rule, show the screenshot. Neither of the quiet options is acceptable: silently obeying ships the worse screen and leaves the rule to block the next person, and silently breaking it leaves a rules document that lies.

### Phase 5 — Verify like a user

Automated checks generally cannot see the client. Load the app: both color modes, realistic data, keyboard navigation, the browser console. Rerun the drift scan and the contrast checks; quote before/after numbers in the summary.

## Report format (Phase 0 output)

```markdown
# UI Audit: [project]

## Summary
[2–3 sentences: overall coherence, the biggest maintenance drag, one thing done well]

## The numbers
[Drift table: raw palette count, dark twins, duplicated literals, distinct font
sizes, raw shadows — each with the worst offenders]

## Contrast failures
[Measured pairs under threshold, with ratios and where they appear]

## Idiom inventory
[N spellings of X → one component; the concrete spellings found. Include the
control-geometry clusters, each with the library component it duplicates (or
"none — this is genuinely bespoke"); every wrapper reached past, as the pair
"N adopted against M hand-rolled"; the repeated library composites; and the
action row on its five axes: order, alignment, hint placement, icon on the
primary, commit contract]

## Overlay forms
[Every overlay, the object it presents, and its form (dialog / panel / page /
inline). Whether the mapping is per object or per interaction, and for any
panel: modal or part of the layout — measured, not assumed]

## State drift
[Per state: where it is declared and which layer wins; spellings per kind of
object; focus opt-outs and how many of them the cascade makes dead; controls
with a hover and no focus, separated into "no keyboard path reaches this" and
"reachable and unmarked" — only the second is a defect. Plus overlays and
icon-only controls with no accessible name]

## Dark mode debt
[Collapsed token steps, hand-maintained twins, invisible borders/hovers]

## Rule system health
[Rule count per source (CLAUDE.md/AGENTS.md sections, guard tests, lint rules)
and how many were invented mid-work rather than decided by the user. Then every
rule in one of four lists, each entry with its signal: delete / move into a
token, component or guard / keep / ask the user (rules they set that fail a
test). Close with the count before and the count proposed]

## Proposed token layer
[Sketch: surface/text roles, the collapsed type scale with jobs, elevation ramp,
geometry tokens — with the audit numbers that justify each]

## Phased plan
[Phases 1–4 scoped to this codebase, each with rough size and what "done" measures]
```

## Auditing the rule system

A project's design rules (CLAUDE.md / AGENTS.md), guard tests, and custom lint rules are part of the UI: they decide what the next design session is allowed to try. Both failure directions are real, both have shipped, and each has checkable signals — judge rules by these, not by tone.

### Start with the pile: how many rules, and who wrote them

The two lists further down judge one rule at a time, and a rule system can fail while every rule in it looks reasonable. The usual way it happens: an agent solves one problem on one screen and writes the solution down as a law — "cards use 12px padding", "never an icon on a primary button", "section labels are uppercase except inside panels". Nobody decided these. They are session residue, a note-to-self promoted to legislation. The next session reads them as the user's wishes, bends its design around them, and adds its own. Fifty rules later nobody, human or model, holds them all at once; each session obeys a different subset, so the rules now *produce* the inconsistency they were written to prevent, and every new screen pays for cross-checking against them.

So measure before judging. Count the rules per source. Then run `git log` / `git blame` on the rules files: a rule that arrived in the same commit as the feature it describes was invented during that work; a rule the user or team stated is a decision. Where history can't tell you, ask the user — "did you decide these, or did they accumulate?" is a cheap question, and the answer usually condemns most of the list at once.

**The burden of proof is on the rule.** A rule the user set stays unless they agree to drop it — challenge it in the report, as a question. A rule invented mid-work has no such standing. It is deleted unless it survives all of these:

- **What breaks if it is gone?** Name the concrete defect that would come back, with a site. "Consistency" is not an answer; if a token or a shared component already makes the wrong thing hard to write, the rule adds nothing.
- **Is it one incident generalized?** A rule derived from a single screen is a measurement of that screen — the second-file test, applied to rules. It belongs in a comment in that component, if anywhere.
- **Does it restate the code?** Prose saying what the token or component already does is a second copy, and it will drift from the first. The primitive is the rule.
- **Is it more machinery than the problem?** Conditions, exceptions to exceptions, a lookup table for choosing a padding, a three-step procedure before adding a button. If applying the rule takes longer than making the decision fresh, someone with taste does better without it.
- **Does it collide with another rule?** Then each session picks a winner, and picks differently. At most one of the pair survives; often neither.
- **Does it block a design that is plainly better?** Then the rule is the defect. Don't carve an exemption — that keeps the rule in place to block the next idea and adds a list to maintain.

**Survivors move down, not into better prose.** A token or component that makes the right thing the default beats a guard that catches the wrong thing, which beats a sentence asking people to remember. What stays in prose is the handful of decisions about *this product* that cannot be read off the code, short enough to read in one sitting and keep in your head. A rules section a fraction of its former size is the expected result, and the before/after count goes in the report next to the other drift numbers.

**Deleting means deleting.** No commenting out, no "legacy rules" appendix — git keeps the history. Remove the guard tests and lint rules that enforced a deleted rule in the same change, or CI goes on enforcing a rule nobody can read. Like everything else in Phase 0, the deletions are proposed in the report and carried out once approved.

The signals below are for the rules still standing after that.

**Too strict — the rules veto design ideas.** Signals:

- **Verdict language without a mechanism**: "no gradients", "never use X", "rejected then and still rejected". A conclusion generalizes past its evidence and bans devices nobody evaluated; the mechanism form ("a full-width rule crosses the avatar gutter") bans exactly one thing and tells a future design how to check whether its idea escapes.
- **Guards that pin tuning, not decisions**: a test asserting `text-dimmed` exactly (which grey is tuning) instead of "low priority renders neutral" (the decision). Every retune becomes a test edit, and test edits feel forbidden.
- **Guards that fail on subtraction**: assertions that some decoration, token usage, or literal *must exist*. A design pass that legitimately removes the thing fails CI for making the app cleaner.
- **No amendment path**: exemption lists exist but nothing says extending them is legitimate — so a failing guard reads as a veto and the idea gets abandoned. This can kill a whole design session while every individual rule looks reasonable.
- **Rules broader than the codebase's own practice**: a ban the app already violates in shipped, deliberate code (e.g. "no gradients" while gradient masks fade every scroll edge). Ambiguity taxes every future decision.

**Too loose — the rules sound binding but catch nothing.** Signals:

- **Prose without enforcement**: strict-sounding rules while the drift scan is loud. A rule nothing checks is a wish; per-call-site discipline ("remember to use the visible border on recessed surfaces") is a tax that always eventually goes unpaid.
- **Allowlists narrower than the defect**: a guard matching four grey families while the codebase paints in twelve, or four variant prefixes while `focus-visible:` walks past. Verify by testing a known offender against the guard's actual pattern — a green test over live violations is worse than no test.
- **Guards that restate the value they police**: asserting the stylesheet contains the number someone just set recomputes nothing and can't fail when it matters. The guard must re-derive the property (contrast from the declared lightness, the token from the declaration) so retuning is checked, not mirrored.
- **Confident claims with nothing behind them**: comments or docs asserting "verified", "computed", "guaranteed" where no test exists — check two or three by hand; one false claim means none can be trusted.
- **One rule, several records, updated in one**: the same rule in CLAUDE.md, a comment, and a test, saying different things.

**The four-condition test** for any single rule: it (1) names a mechanism, not a conclusion; (2) is enforced by something that *recomputes* the property rather than restating the value; (3) carries a measurement, a file reference, or a test; (4) is applied everywhere it is recorded. Failing all four → delete it, don't soften it. Failing some → rewrite to pass.

**Remedies.** Deletion comes first in both directions; rewriting is for a rule that has already shown it prevents a real defect. Too strict: rewrite verdicts as mechanisms scoped to their premises, give every guard a named exemption list, and state the amendment workflow *in the rules document itself* ("a failing guard asks for a reason, not a retreat"). Too loose: don't write more prose — encode the two or three highest-value invariants as recomputing guards (contrast, raw palette, cross-file duplication) and leave taste to the surface passes.

## Consolidation must not freeze the design

The audit section above describes how to *detect* an over- or under-constrained rule system; this is how to avoid writing one. Lessons paid for the hard way — a consolidation pass that overshoots turns into a cage that blocks the next good idea:

- **Build the amendment path in from the start.** Every convention you introduce gets its exemption list and a sentence in the rules document saying a failing guard asks for a written reason, not a retreat. Every rejection you record gets its mechanism and its premise, so the next redesign knows when it's re-opened.
- **Leave fewer rules than you found.** This skill's own work is the most likely source of the next pile: every phase produces decisions, and writing each into CLAUDE.md feels like diligence. A decision goes beside the code it concerns. It becomes a project rule only when the user asks for one, or when the same decision has come up a second time and no token, component or guard can carry it. Before adding a rule, run it through the same tests an inherited one has to pass.
- **Don't gold-plate the rulebook.** Meta-work (rules, guards, docs about the system) serves the pixels. If successive commits produce no visible change, return to a surface.
- **Closed scales need a pressure valve.** A display moment, a brand gradient, an expressive empty state — deliberate exceptions, written down, are what keep the system from flattening the app into beige. An instrument panel still has one signature interaction where it's allowed to be theatrical.

## Plain-CSS codebases (no Tailwind)

Same phases, different mechanics: the scanner's CSS checks (hex colors, font sizes, letter-spacing, shadows) still apply; grep additionally for `rgb(`/`rgba(`/`hsl(` literals. The token layer is custom properties on `:root` with a `.dark`/`prefers-color-scheme` override block; migration replaces literals with `var(--…)`. The second-file test, the contrast thresholds, and the surface passes are unchanged.

## Edge cases

- **Small project (< ~30 components):** skip the scanner, read everything; the phases still apply but may compress into two passes (tokens+migration, consolidation+polish).
- **A design system already exists but is drifting:** the audit becomes "where does the markup reach around it, and why" — often the system is missing a token people needed (that's a finding), not just discipline.
- **Component library with themable tokens (Nuxt UI, shadcn, etc.):** override at the library's theme layer so its internals inherit the fix; never fork components to restyle them.
- **Mid-feature-freeze / hotfix culture:** phases 1–2 are safe to run standalone (zero visual change when done right — that's verifiable: screenshot before/after); phases 3–4 change pixels and need product buy-in.
- **User asks for a redesign of one screen, but the audit shows systemic drift:** do the screen — using tokens if they exist — and report the systemic findings separately rather than holding the screen hostage to the overhaul.
