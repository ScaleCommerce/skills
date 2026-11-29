#!/usr/bin/env python3
"""Fixtures for code-review/scripts/find_inconsistencies.py.

Run: python3 tests/test_find_inconsistencies.py

Two halves. Empty handlers: the check was gated to JS/TS while `.php` sat in the
list of scanned extensions, so a PHP codebase was reported clean for a pattern
nothing had looked for. Comment candidates: each noise case is a comment the
first version flagged on a real repo and should not have.
"""
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "skills", "code-review", "scripts"))
import find_inconsistencies as fi  # noqa: E402

FAILURES = []


def check(label, got, want):
    if got == want:
        print(f"  ok   {label}: {got}")
    else:
        print(f"  FAIL {label}: got {got}, want {want}")
        FAILURES.append(label)


def high_lines(path, source):
    """Line numbers of swallowed-error findings."""
    return [int(m.rsplit(":", 1)[1]) for m in fi.analyze(path, source)["high"]]


def comments(path, source):
    """[(kind, line)] for a source string."""
    return [(kind, line) for kind, line, _ in fi.analyze(path, source)["comments"]]


# --- empty handlers ---------------------------------------------------------

print("Empty handlers, per language")
check("php", high_lines("src/Mailer.php", '''<?php
try {
    $mailer->send($message);
} catch (\\Exception $e) {
}
'''), [4])
check("java", high_lines("Mailer.java", "try { send(); } catch (IOException e) {}\n"), [1])
check("ts optional binding", high_lines("a.ts", "try {\n  send()\n} catch {\n}\n"), [3])
check("go", high_lines("main.go", '''func run() {
	err := send()
	if err != nil {
	}
}
'''), [3])
check("ruby", high_lines("mailer.rb", '''def deliver
  send_mail
rescue StandardError
end
'''), [3])
check("python", high_lines("mailer.py", "try:\n    send()\nexcept Exception:\n    pass\n"), [3])

print("\nHandlers that do something are not findings")
check("php logs", high_lines("src/Mailer.php",
      "<?php\ntry { send(); } catch (\\Exception $e) { $log->error($e); }\n"), [])
check("go returns", high_lines("main.go", "if err != nil {\n\treturn err\n}\n"), [])
check("ruby retries", high_lines("m.rb", "begin\n  go\nrescue IOError\n  retry\nend\n"), [])

# --- commented-out code -----------------------------------------------------

print("\nCommented-out code")
check("ts block", comments("a.ts", '''const a = 1
// const legacy = await fetchLegacy(id)
// if (legacy) {
//   return legacy.items
// }
const b = 2
'''), [("dead", 2)])
check("python block", comments("a.py", '''x = 1
# result = compute(x)
# if result:
#     save(result)
y = 2
'''), [("dead", 2)])
check("single line", comments("a.ts", "const a = 1\n// console.log(a)\nconst b = 2\n"),
      [("dead-single", 2)])

print("\nProse that mentions code is not commented-out code")
check("explanation", comments("a.ts", '''// The retry wraps fetch() because the upstream drops idle connections,
// and a second attempt always succeeds; see the incident notes.
const res = await retry(() => fetch(url))
'''), [])
check("tool directives", comments("a.ts", '''// eslint-disable-next-line no-console
// @ts-expect-error upstream types are wrong
// prettier-ignore
const x = legacy()
'''), [])
check("python directives", comments("a.py",
      "#!/usr/bin/env python3\n# type: ignore[arg-type]\n# noqa: E402\nimport x\n"), [])
check("url", comments("a.ts", "// https://example.com/docs/thing(v2)\nconst x = 1\n"), [])
# A doc-block example is supposed to look like code.
check("jsdoc example", comments("a.ts", '''/**
 * @example
 * const user = await getUser(id);
 * render(user);
 */
export function getUser(id) {}
'''), [])
# A PHP 8 attribute opens with `#`, which is a comment marker elsewhere.
check("php attribute", comments("A.php", '''<?php
#[Route('/a', name: 'a')]
#[IsGranted('ROLE_ADMIN')]
public function a() {}
'''), [])

# --- change narration -------------------------------------------------------

print("\nChange narration — history that belongs in the commit message")
for label, text in [
    ("ticket", "Fixed for HUB-123"),
    ("issue number", "Added in #482 after the outage"),
    ("previously", "Previously keyed off the cookie name."),
    ("now lives", "Deleting a card now lives on the full-page view"),
    ("opening verb", "Extracted from KanbanCard when the panel needed it"),
    ("active moved", "The labels moved out of NAV_CONTROLS into a computed"),
]:
    check(label, comments("a.ts", f"// {text}\nconst x = 1\n"), [("narration", 1)])
check("doc block", comments("a.ts", "/**\n * Previously this was a linear scan.\n */\nfn()\n"),
      [("narration", 2)])

print("\nRuntime behaviour that only sounds like history")
for label, text in [
    ("passive moved", "When a hostname is moved to another zone we resync"),
    ("conditional moved", "If moved to a different status, also renumber the source"),
    ("was moved", "And nothing was moved into the other project on the way."),
    ("migrated later", "flags every remaining filter so it can be migrated to SortFilter"),
    ("extracted at runtime", "the contained .mmdb is extracted to the target dir"),
    # `inset-0` once passed for a ticket id, because the pattern ignored case.
    ("css class", 'cover the surface: class="fixed inset-0" on a wrapper'),
    ("removed upstream", "In Doctrine ORM 3.x, merge() was removed, so we use persist()"),
]:
    check(label, comments("a.ts", f"// {text}\nconst x = 1\n"), [])

# --- restating comments -----------------------------------------------------

print("\nComments that repeat the line below")
check("get user", comments("a.ts", "// Get the user\nconst user = getUser(id)\n"),
      [("restates", 1)])
check("send email", comments("A.php", "<?php\n// Send verification email\n"
      "$this->mailer->sendVerificationEmail($user);\n"), [("restates", 2)])

print("\nComments that add something are left alone")
check("says why", comments("a.ts",
      "// Users from the legacy import have no email\nconst user = getUser(id)\n"), [])
check("signpost", comments("a.ts", "// Step 2: PARSE_CERTIFICATE\n"
      "const step = Step.PARSE_CERTIFICATE\n"), [])
check("one word", comments("a.ts", "// user\nconst user = getUser(id)\n"), [])

print()
if FAILURES:
    print(f"{len(FAILURES)} failing: {', '.join(FAILURES)}")
    sys.exit(1)
print("all inconsistency fixtures pass")
