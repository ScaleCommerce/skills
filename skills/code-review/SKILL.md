---
name: code-review
description: "Analyze codebases for quality issues, security vulnerabilities, over-engineering, duplicate code, inconsistencies, and bad patterns. Use this skill whenever the user asks to review code quality, find code smells, detect duplicates, check for anti-patterns, audit a codebase, clean up code, find inconsistencies, run a security audit, check for vulnerabilities, or do any kind of static analysis or code health check. Also use it when they ask whether something is over-engineered or too complicated, what could be simpler, what can be consolidated or deleted, which comments are useless, or whether the project's own rules are too strict. Also trigger when the user says things like 'review my code', 'find problems in my codebase', 'what should I refactor', 'is this code any good', 'check for bad patterns', 'find duplicate code', 'code audit', 'tech debt review', 'security review', 'check for vulnerabilities', 'is this code secure', 'find security issues', 'did we overdo this', 'can this be simpler', or 'is this easy to understand'. This skill should be used even for casual requests like 'take a look at my project and tell me what's wrong' or 'anything I should fix in here'. Works across all languages and frameworks."
---

# Code Review Skill

Review a project or a change the way a senior dev would, with a security engineer looking over their shoulder. Two questions run through the whole review: **what is wrong**, and **what is more than it needs to be**. Not formatting nits, not theoretical issues.

## Principles

**Be useful, not exhaustive.** A review that lists 200 minor issues is worse than one that identifies the 10 things that actually matter. Prioritize by impact: bugs > security > architecture > maintainability > style.

**Nothing to fix is a result — report it and stop.** Much of the code you review is fine, a small diff especially, and saying so plainly is the review doing its job. The pull the other way is strong: a report with empty sections feels unfinished, so they get filled — a nit promoted one severity level, an observation about code the change never touched, "None." under six headings. Each of those spends the time a clean verdict was supposed to save the reader, and trains them to skim the next report that does contain something. So search as hard as the code deserves, then let the output be exactly as long as what you found. The clearance rule below still holds: "nothing to fix" covers what you read, so say in a line what that was.

**Verify before you report.** No finding goes into the report unless you have read the actual code at that location and confirmed the problem yourself. Scripts and even dedicated tools produce false positives; one wrong "critical" loses the reader's trust in all the correct findings. If you cannot confirm something but still think it's worth mentioning, label it explicitly as unverified.

**Run it when running is cheap.** Reading establishes what the code says; only running establishes what it does. For a functional bug, try the smallest safe check that exercises the path: an existing test, a five-line script, one request against a dev server. Compare with the base revision when the claim is a regression. A reproduced finding ends the argument, and a failed attempt tells you something too, though less than it seems: one unsuccessful try or a passing unrelated test does not refute a claim. Don't run anything destructive, don't exploit a suspected vulnerability, and don't execute code from a pull request you were asked to review as untrusted.

**A clearance is a claim too.** "Handled correctly", "no issues in this area", "this path is safe" are assertions about the code, and they are the ones a reader acts on by *not looking*. So they take the same bar as an accusation: having read the file is what earns them, and where you didn't, write that the area is uncovered rather than that it is fine. A false positive costs the reader one wasted check; a false all-clear costs them the bug, and it is the easier mistake to make because nobody comes back to argue with it. The shape to watch for is a sibling comparison you only half-verified: two delete paths, one demonstrably cleaning up after itself, and the conclusion that therefore both do.

**Two bars, not one — and conflating them is the quiet failure mode.** Collecting suspicions is cheap and should be greedy: a candidate you dismiss in thirty seconds cost thirty seconds, while one you never generated is invisible forever. Promoting a suspicion to a *finding* is where the bar above applies. So scan and hypothesise liberally, challenge each candidate before it reaches the report, and where something deserves the reader's attention but you could not settle it, keep it and say which part is unconfirmed. Dropping an observation because you weren't certain is the only outcome with no recovery — and certainty is often unavailable for the questions that matter most, because the answer lives in what the product intends rather than in the code.

**Security is not optional.** Every review includes a security pass, asked for or not.

## Review Process

### Step 1: Understand the Project

Read the file tree (skipping dependencies and build output), the dependency manifest, and the lint, format, type-check and test config. Establish the languages and frameworks, the project type (API, frontend, CLI, library, full-stack), what test infrastructure exists, and whether the service is public-facing, which raises security severity.

Read the project's own rules too: CLAUDE.md, AGENTS.md, CONTRIBUTING, ADRs. You will apply them and question them (Step 5).

For a change, find out what it was supposed to do: the ticket, the PR description, the commit messages, a requirements file. If the user, the branch name or a commit names a ticket and you have a tool for the tracker (the `completo` CLI, `gh issue view`), read it. Stated intent is a claim, not a fact: it tells you what to check, and the code tells you whether it happened. If there is nothing to find, review without it and say so; don't invent requirements.

### Step 2: Choose the Scope

Check `git status --short` and `git diff --name-only main...HEAD`.

**Changed files exist → review the diff.** This is the default. Read every changed file in full and understand what the change intends. Where it touches auth, validation or data handling, also read what it interacts with: the caller, the route, the model. Steps 3–5 apply to the changed code and its blast radius: does the change open a trust-boundary issue, break an assumption elsewhere, contradict the docs, or add more machinery than its job needs? Run `check_deps.py` if dependency files changed and `check_docs.py` if docs or project structure changed.

**Clean repo, or the user asks for a full review → review the codebase.** Count the source files:

- **About 100 or fewer: read the code.** Read the entry points, route handlers, models, auth logic and config directly. Understanding what the code does beats pattern matching, so skip the scanning scripts, except `check_deps.py`, `check_docs.py`, `check_cascades.py` and `find_single_use.py`, whose cross-referencing is tedious by hand at any size.
- **More than 100: tools first, then targeted reading.** You can't read everything, so use tools to decide where to read.

**Tools, in order of preference:**

1. **The project's own quality gates**: lint, type-check and test commands from `package.json`, a Makefile/justfile, or CI. Failures here are confirmed findings, not candidates.
2. **Installed dedicated scanners**, if present (`which gitleaks semgrep jscpd`): `gitleaks` for secrets, `semgrep` for security patterns, `jscpd` for duplication, `eslint`/`ruff` for lint-level smells, `knip`/`depcheck` for unused dependencies, `osv-scanner`/`npm audit`/`pip-audit` for vulnerable ones. Don't install tools without asking.
3. **The bundled scripts**: the zero-dependency fallback. Each takes the repo path as its argument: `python3 <skill-path>/scripts/<name>.py .`

| Script | Reports |
|---|---|
| `find_dupes.py` | Exact duplicate blocks of 5+ lines, and near-duplicates of 8+ lines whose names or literals differ |
| `find_inconsistencies.py` | Empty error handlers, leftover `console.log`/`print`, mixed module systems, TODO/FIXME counts, and comment candidates: commented-out code, change narration, comments restating the next line |
| `find_complexity.py` | Long files and functions, cyclomatic and cognitive complexity, parameter counts, nesting depth. A heuristic: use the numbers to rank, not to quote |
| `check_security_deep.py` | Secrets, injection patterns, CORS/CSRF/TLS misconfiguration, weak crypto, information disclosure. Respects `.gitignore` |
| `check_deps.py` | Unused and unpinned dependencies, lockfile integrity, unpinned GitHub Actions, and the ecosystem's vulnerability audit. Each audit is reported as clean, found or not run; "not run" (tool missing, no lockfile) is an uncovered area, not a clearance |
| `check_docs.py` | README/CLAUDE.md claims that don't match the code: scripts, file paths, stack, env vars. No standard tool does this |
| `find_single_use.py` | Interfaces and abstract classes with one implementation, exports nothing else references (or only tests), functions that only forward their parameters |
| `check_cascades.py` | Every delete cascade and each root's transitive radius. A map, not findings (see Destructive Operations) |

All of these generate candidates, never findings. They flag harmless code and, worse, are silent about anything they have no pattern for: an unusual ORM, custom auth, business logic. Read each flagged location before reporting it, then keep reading past what was flagged.

### Step 3: Security

Think like an attacker and trace how data moves from input to sink. The vulnerabilities that matter most are the ones no pattern catches: a missing authorization check on one route, a race between two requests, user input passing through three clean-looking functions before it reaches an unsafe call.

- **Authentication and authorization.** Which endpoints lack auth that should have it? Can a user reach another user's data by changing an ID (IDOR)? Are JWTs fully validated (signature, expiry, issuer) and session cookies HttpOnly, Secure and expiring?
- **Input at trust boundaries.** Validation beyond types (length, range, allowed characters), parameterized queries everywhere, output encoding, uploads restricted by type and size and stored outside the webroot.
- **Data protection.** Secrets, tokens and PII kept out of responses, logs and error messages; rate limits on auth endpoints and expensive operations.
- **Supply chain.** Lockfile integrity, dependencies more than a year stale, CI actions pinned to a SHA instead of a mutable tag.

### Step 4: Correctness and Quality

Start with whatever the tools flagged, then read on. The highest-value findings are the ones only reading with understanding produces:

- **Logic bugs**: a discount applied twice, a pagination offset that skips the first item, a permission check using OR where it needs AND.
- **Semantic mismatches**: `validateEmail` that only checks for `@`; a delete endpoint that soft-deletes while the list endpoint doesn't filter deleted records.
- **Missing business logic**: a checkout with no stock validation, a password reset link with no expiry, a rate limiter that resets on restart.
- **Implicit coupling**: two modules that work only because both assume the same database state, with nothing enforcing it.
- **Debt the code admits to**: comments that hedge about the behaviour they sit on ("this is probably too weak", "left as-is", "not sure why this works") are the codebase's own bug list. `find_inconsistencies.py` only counts `TODO`/`FIXME`, so the prose ones are invisible to it. Check whether what they worry about is still true.

Then the standing areas:

- **Error handling.** Swallowed errors, inconsistent error responses, unhandled failure cases (database down, timeout, missing file), error paths that don't release resources.
- **Resources and performance.** Unclosed connections and handles, caches and listener lists that grow forever, queries inside loops, list endpoints without pagination.
- **Data and state.** Race conditions, multi-write operations without a transaction, mutable state shared widely.
- **Architecture.** Business logic tangled into presentation or infrastructure, circular imports, god files, exports nothing imports.
- **Observability.** Failures that happen silently, sensitive data in logs, no way to follow one request through the system.
- **Naming.** Names that mislead, like a `getUser` that also writes.
- **Tests.** Complex code with no tests, happy-path-only tests, tests that assert mocks were called instead of behaviour.
- **Documentation truthfulness.** Do the README and CLAUDE.md describe the project as it is? Check setup commands, documented endpoints, env vars and described structure against the code. Agents trust CLAUDE.md, so an error there compounds.
- **Language and framework traps.** `references/` holds the failure shapes specific to a language, each with the case where it is fine: `php.md`, `typescript-vue.md` (TypeScript, JavaScript, Vue/Nuxt, React), `go.md`, `python.md`, `sql.md` (also migrations), `rust.md`. Read the ones for the languages in scope, and only those. For a language without a file, apply what you know of its traps, and look for the ways this codebase misuses its own abstractions.

#### What a Change Does to Everything That Uses It

In a diff review, a defect hunt answers "is this code wrong?". The question it skips is "what behaves differently now, and for whom?", and the answer is usually outside the diff: in the callers, the consumers of a field, the scripts that pass a flag. A change can be correct line by line and still break the thing that depended on the old behaviour.

For each behaviour the change alters, name a trigger, then follow the old path and the new path and say what differs. Look for changes outside the stated goal; that is where the surprises are. Then follow the difference outward until the consequence is established or the path is shown to be unaffected:

- **Deleted or renamed** (a function, field, route, flag, config key): search for what still uses the old name, including templates, config, docs, other services and tests. A missing file on the new side says nothing about whether the old one was used.
- **Changed return value, error or default**: read the callers. Distinguish missing, null, empty, false and error where the callers do.
- **Config and environment**: precedence, where the value is read (startup or per request), caching, and whether an existing install with the old setting still works.
- **API and stored data**: who else reads the field, whether old clients and old rows still parse, whether a missing field and an explicit value mean the same thing to consumers.
- **Refactoring and moves**: compare the two implementations before calling them equivalent. A test with the right name proves nothing until you have read what it asserts.
- **Timeouts and async**: what is actually bounded, and whether cancellation reaches the work it is meant to stop.

Keep four things apart in the report: a regression the change introduces, a compatibility change it makes on purpose, wider exposure of a weakness that was already there, and behaviour that did not change. A search that found no callers is not proof there are none; say how far you looked.

When two or more behaviours changed and you have evidence for both sides, show them as a table:

| Scenario | Before | After |
|---|---|---|
| Status deleted while cards use it | 409, nothing deleted | Status and its 12 cards deleted |

Then close the review with what the author has to do before merging, and nothing else: a **required fix** (the contract that is broken and the sequence that breaks it), an **acceptance check** (setup, steps, and the observable result that means it passes) where the evidence doesn't settle a behaviour that matters, or a **choice** that is really the author's, with your recommendation and the cost of the alternative. Leave the section out when none applies.

#### Destructive Operations & Blast Radius

The code that destroys the most data is usually the code that looks most harmless. `db.delete(status)` is one line; that it also deletes every card filed under that status is one word in a foreign-key declaration in a *different file*. The handler, its API description and its confirmation dialog can each be written, read and reviewed without anyone seeing it — nothing at the call site is red.

Locating the declarations needs no instructions — grep the word `cascade` alongside a destruction verb, read the schema, and the ORM ones fall out. What no grep gives you is the *radius*, because it is assembled from a schema file plus a directory of migrations: run `check_cascades.py` for the parent→child map with each root's transitive reach (`organizations → 23 tables`, `statuses → 6`). **A cascade inventory is not a review.** Every entry may be intended; the work is deciding which ones aren't, and the same questions apply to the destructive verbs that carry no declaration at all — bulk deletes (`deleteMany`, `delete_all`, `DELETE FROM … WHERE`), `TRUNCATE`, `rm -rf`, blob/bucket cleanup, and the hand-written cleanup a document store leaves you to do yourself.

Whether a given cascade is *intended* is usually not answerable from the code — so don't wait to be sure. State the radius, say it looks disproportionate to what the caller was told, and let it be challenged. A neutral list of cascades reads as an all-clear even when it contains the defect.

- **The dangerous shape is a cascade from a classifier into content.** A status, label, category, folder, team or tag is a way of *organising* things the user considers their own, and deleting the label should not delete what was filed under it. A cascade from content into its own detail rows — an order and its line items, a card and its comments — is expected and usually right. That distinction is what turns fifty grep hits into one finding.
- **Follow the chain, not the edge.** Radius is transitive and the declaration states one hop: a status deletes its cards, and the cards take their comments and attachments with them. The number worth reporting — "this destroys rows in six tables" — exists in no single place.
- **Compare the radius to what the caller was told.** "Delete this status?", `deleteStatus()`, and a doc reading "deletes a status" are all consent for the smaller act. If children die too they have to be named where the decision is made, with a count. A one-click confirmation on an action that destroys unnamed records is a finding by itself.
- **Check the guard is server-side, and that a test would notice.** A UI-only confirmation is bypassed by the same endpoint from the API, the CLI or a script. And because the deletion is invisible at the call site, only a test that counts the child rows *after* the call can hold the behaviour.
- **Flag the mirror image too**: no cascade and no cleanup, leaving orphaned rows, dangling references, or files and blobs that outlive the record they belonged to. Where one delete path cleans up and its sibling doesn't, the sibling is the finding.
- **Two things that look like answers and aren't.** `ON DELETE RESTRICT ON UPDATE CASCADE` is not a delete cascade — the cascade governs key updates. And *no declarations found* is not an all-clear: a document store has no cascade syntax, so child cleanup there is application code or missing, and a framework's own cascades sit in `vendor/` — outside your review scope, not outside your users' data.

Rate these Critical when an ordinary user action triggers them. The fix to recommend is usually not a scarier dialog but a smaller operation: reassign, unlink, or refuse until the children are moved. The FK cascade itself normally has to stay (deleting the whole project *should* take its cards), so the guard belongs in the handler, not in the schema.

### Step 5: Simplicity — Where Did We Go Too Far?

Steps 3 and 4 look for what is wrong. This step looks for what is more than the job needs: code that works and should be smaller, or should not exist.

**"Too complicated" on its own is worthless.** It gives the author nothing to do, and the complexity may be there for a reason you haven't found. A simplicity finding exists only when you can name the simpler version: what replaces it, what gets deleted, and that it still does the job. If you can't describe the simpler design concretely, you have a suspicion, not a finding.

Before reporting one, find out why the complexity is there. Read the callers, the tests, and `git log`/`git blame` on the lines. A layer that looks pointless is sometimes the fix for a bug that would come back.

**A simplification may cost a feature, and that can still be right.** Say so openly: name the feature, who uses it as far as the code shows, and what carrying it costs (the branches, the config, the bugs, the reading time). Recommend the cut when the cost clearly outweighs the use, and leave it out when it doesn't. A proposal that drops functionality without saying so is a regression presented as a cleanup.

Where to look. `find_single_use.py` and the near-duplicate and comment sections of the other scripts give starting points for the first, fourth and fifth items; the rest is reading.

- **Over-engineering.** Abstractions with one implementation, config options nobody sets, generic machinery serving one case, layers that only pass calls through, extension points for a future that hasn't arrived.
- **Workarounds.** Code that compensates for a problem elsewhere: retries around a flaky call, a sync job between two copies of the same data, special cases patching a wrong model. Ask what the root cause was and whether fixing it deletes the workaround. Workarounds stacked on workarounds are the strongest signal.
- **Hand-built infrastructure.** Routing, auth, sessions, CSRF, validation, ORM layers, build pipelines or job queues written by hand where the framework already in use, or an established one (Nuxt/Next, Laravel/Symfony, Django/FastAPI, Rails), provides them. A migration is a strategic suggestion with real cost, so estimate what it would replace ("~15 files of routing and auth"), and cite any Step 3 findings in the hand-rolled parts. Don't flag it for libraries, deliberately minimal projects, or custom code that does something a framework doesn't.
- **Consolidation.** Two functions, components, config files, flags or docs doing one job; parallel implementations that drifted; the same rule stated in three places. `find_dupes.py` finds copies, including ones with renamed variables; only reading finds two different implementations of one idea. Leave apart things that merely look alike but change for different reasons.
- **Comments.** Flag for removal: comments that restate the code, paragraphs explaining what a clearer name would say, changelog narration ("added for ticket 123", "now uses X instead of Y"), commented-out code, and comments that no longer match the code. Keep the ones that say why: a constraint, a non-obvious consequence, a reason the obvious approach fails.
- **Ease of understanding and use.** Could a new developer follow the main flow without a guide? Count what the common task takes: how many files to touch to add one endpoint, how many steps to set up, how many concepts and options to learn before the first result. Apply the same to what the project exposes (its API, CLI, config, README). If the common case needs the rare case's ceremony, that is a finding.

**Don't treat the project's rules as settled.** CLAUDE.md, lint config, architecture conventions and past decisions are evidence of what the team wanted, not proof it was right. A rule can be stricter than what it protects, more complicated than the problem it solved, or written before anyone saw the simpler way. Read each rule that shapes the code you're reviewing and ask what it buys. When a rule is the cause of the complexity, report the rule: what it costs, what it protects, and the looser or simpler rule that would protect the same thing. This is not licence to ignore rules: code that breaks a sound rule is still a finding. Either apply a rule or challenge it in the report, never skip it silently.

### Step 6: Write the Report

Structure the report by severity, not by file.

#### Scale the Report to What You Found

The format below is the shape of a full-codebase review that turned up findings in several categories. It is a menu, not a form to complete:

- **Drop every section you have nothing for.** No heading followed by "None." The one exception is an area the user asked about by name — if they asked whether the change is secure, the clearance is the answer, so give it along with what you read to earn it.
- **A diff review leads with the verdict** — fine to commit, or fix these first — and then the findings about the change, in order of severity. If the change is clean, that is most of the review: the verdict, what you checked, and anything the author should do before committing. Where the change had requirements, say for each criterion whether the code meets it, misses it or doesn't address it, citing the criterion; where it altered behaviour, include the before/after table and the pre-merge items from Step 4. A few lines is the right length for a few-line change. Short is for what you did not find, never for what you did: a rule the project wrote down for itself (a changelog convention in CLAUDE.md, a CONTRIBUTING checklist) that the change skips is a finding about the change, however small it looks next to a bug — unless the rule itself is the problem, in which case say that (Step 5).
- **Keep what the change did apart from what was already there.** Reading around a diff turns up older problems, and they are worth a short mention — under their own label, after the findings about the change, and never as a reason to hold the commit. Rate the change on what it does: an existing weakness that the diff merely touches is not this commit's Medium.
- **Don't fill the tail.** If Minor Issues would only hold remarks that nothing needs changing, leave it out. "What's Good" belongs in a full review, where it corrects the all-negative picture; on a clean diff the verdict already says it.

#### Report Format

```markdown
# Code Review: [project name]

## Summary
[2-3 sentences: overall health, biggest concern, one positive thing]

## Critical Issues
[Bugs, exploitable vulnerabilities, data loss risks. Fix now.]

## Security Findings
[Each with severity and the attack scenario.]

## Architecture Concerns
[Structural problems that get worse over time.]

## Simplification
[What can be deleted, merged or made simpler. Per item: what it is now, the simpler version, what is lost if anything and why that is worth it. Rules worth relaxing go here too. Order by how much each removes.]

## Documentation Drift
[Docs that contradict the code.]

## Code Quality
[Inconsistencies, complexity hotspots, bad patterns, missing tests.]

## Minor Issues
[Small improvements.]

## What's Good
[Things done well, specifically.]
```

#### Severity Rubric

- **Critical** — exploitable vulnerability, data loss/corruption risk, or a bug that breaks core functionality in production. Leaked credentials are always critical.
- **High** — security weakness that needs a second precondition to exploit, a bug that corrupts edge-case behavior, or a missing safeguard on a trust boundary (no rate limit on auth, unbounded query on a public endpoint).
- **Medium** — will cause problems as the code grows or the team changes: error swallowing, missing tests on complex logic, architecture drift, misleading docs, complexity that slows every change near it.
- **Low** — style, naming, minor duplication, removable comments. Real but cheap to ignore.

When in doubt, ask: "what actually happens, to whom, and how likely is it?" — and rate the answer, not the pattern.

#### Writing Findings

- **Give the location**: `server/api/users.ts:45`, not "in the users API".
- **Say what happens and why it matters**: "The retry logic swallows errors, so failed requests disappear without a log line", not "this could be better". For a security finding, give the attack scenario.
- **Show the fix** in a few lines of code when one exists. Enough to communicate the pattern, not a rewrite.
- **Group repeats**: one finding with five locations, not five findings.
- **State how you know**: "reproduced" with the trigger, the check and the result; "read, not run"; or "unverified" with what would settle it. Call a mild preference a preference.

### Step 7: Present Results

For a full review, save the report as `CODE_REVIEW.md`; if one already exists, add today's date to the new file's name. A diff review with little to report is an answer, not a document: give it in the conversation. If the user asked about a specific concern ("find duplicates", "is this over-engineered"), lead with that section.

Then offer the useful next step: fixing the critical issues, a prioritized refactoring plan, or a deeper look at one area.

## Edge Cases

- **Monorepo**: Review the package the user is working in; ask if that is unclear.
- **Very large codebase (500+ files)**: Focus on the main source directories and sample the rest. Say what you did not cover.
- **Generated code**: Skip migrations, lockfiles, compiled output and `.d.ts` files, except as input to `check_cascades.py`.
- **No clear entry point**: Start with the most-imported files.
- **Security-only review**: Skip the quality scans and Steps 4–5; run the security and dependency scans plus Step 3, and report by OWASP category.
- **Simplicity-only review** ("is this over-engineered?"): Step 5 is the review. Still report a bug or vulnerability you pass on the way.
