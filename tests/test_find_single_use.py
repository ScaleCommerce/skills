#!/usr/bin/env python3
"""Fixtures for code-review/scripts/find_single_use.py.

Run: python3 tests/test_find_single_use.py

Each of the three counts is easy to get plausibly wrong, and a wrong "nothing
uses this" is worse than no answer: the reviewer deletes working code. The
noise cases are ones a trial run on real repos produced before they were fixed.
"""
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "skills", "code-review", "scripts"))
import find_single_use as su  # noqa: E402

FAILURES = []


def check(label, got, want):
    if got == want:
        print(f"  ok   {label}: {got}")
    else:
        print(f"  FAIL {label}: got {got}, want {want}")
        FAILURES.append(label)


def single(files):
    return [(r[0], r[3], r[5]) for r in su.single_implementations(files)]


def unref(files):
    return [(r[0], r[1]) for r in su.unreferenced_exports(files)]


def passes(files):
    return [(r[0], r[3]) for r in su.pass_throughs(files)]


# --- abstractions with one implementation -----------------------------------

print("One implementation")
PHP_IFACE = "<?php\ninterface MailerInterface\n{\n    public function send(Mail $m): void;\n}\n"
SMTP = "<?php\nfinal class SmtpMailer implements MailerInterface\n{\n}\n"
check("php interface", single({"src/MailerInterface.php": PHP_IFACE,
                               "src/SmtpMailer.php": SMTP}),
      [("MailerInterface", "SmtpMailer", 0)])
# A test double is the usual reason a one-implementation interface exists, so
# it is counted and shown rather than treated as a second implementation.
check("test double is counted apart",
      single({"src/MailerInterface.php": PHP_IFACE, "src/SmtpMailer.php": SMTP,
              "tests/FakeMailer.php": "<?php\nclass FakeMailer implements MailerInterface\n{\n}\n"}),
      [("MailerInterface", "SmtpMailer", 1)])
check("two implementations is a real abstraction",
      single({"src/MailerInterface.php": PHP_IFACE, "src/SmtpMailer.php": SMTP,
              "src/SesMailer.php": "<?php\nclass SesMailer implements MailerInterface\n{\n}\n"}),
      [])
# The header wraps before the brace; a line-at-a-time match never saw B.
check("wrapped implements list",
      single({"src/A.php": "<?php\ninterface Clock\n{\n}\n",
              "src/B.php": "<?php\nfinal class SystemClock extends Base implements\n"
                           "    Countable,\n    Clock\n{\n}\n"}),
      [("Clock", "SystemClock", 0)])
check("typescript",
      single({"storage.ts": "export interface StorageAdapter {\n  put(k: string): void\n}\n"
                            "export class LocalStorageAdapter implements StorageAdapter {\n}\n"}),
      [("StorageAdapter", "LocalStorageAdapter", 0)])
check("python ABC",
      single({"base.py": "from abc import ABC\n\nclass Exporter(ABC):\n    pass\n",
              "csv.py": "class CsvExporter(Exporter):\n    pass\n"}),
      [("Exporter", "CsvExporter", 0)])
check("kotlin, constructor arguments in the header",
      single({"Repo.kt": "interface Repo {\n}\n",
              "SqlRepo.kt": "class SqlRepo(private val db: Db, val n: Int) : Base(db), Repo {\n}\n"}),
      [("Repo", "SqlRepo", 0)])

print("\nShapes that are not single-implementation abstractions")
# A TS interface nobody implements is a data shape, which is what most are.
check("ts data shape", single({"types.ts": "export interface User {\n  id: string\n}\n"
                                           "const u: User = { id: '1' }\n"}), [])
# One abstract child: the concrete classes hang below it, out of this count.
check("abstract intermediate",
      single({"a.php": "<?php\ninterface Handler\n{\n}\n",
              "b.php": "<?php\nabstract class BaseHandler implements Handler\n{\n}\n",
              "c.php": "<?php\nclass A extends BaseHandler\n{\n}\n",
              "d.php": "<?php\nclass B extends BaseHandler\n{\n}\n"}), [])
# Same short name in two namespaces cannot be told apart without resolving them.
check("ambiguous name",
      single({"a/Repo.php": "<?php\ninterface Repo\n{\n}\n",
              "b/Repo.php": "<?php\ninterface Repo\n{\n}\n",
              "c.php": "<?php\nclass SqlRepo implements Repo\n{\n}\n"}), [])

# --- unreferenced exports ---------------------------------------------------

print("\nExports nothing else uses")
UTIL = '''export function used(a) { return a }
export function dead(a) { return a }
export function onlyTested(a) { return a }
export function local(a) { return a }
const x = local(1)
'''
check("js labels",
      unref({"src/util.ts": UTIL,
             "src/app.ts": "import { used } from './util'\nused(1)\n",
             "src/util.test.ts": "import { onlyTested, used } from './util'\nonlyTested(1)\n"}),
      [("dead", "dead"), ("tests-only", "onlyTested"), ("own-file", "local")])
check("vue template counts as a reference",
      unref({"src/labels.ts": "export const STATUS_LABELS = {}\n",
             "src/Card.vue": "<template><span>{{ STATUS_LABELS[s] }}</span></template>\n"}),
      [])
check("python",
      unref({"lib/calc.py": "def used():\n    pass\n\ndef dead():\n    pass\n\n"
                            "def helper():\n    pass\n\nhelper()\n",
             "lib/run.py": "from calc import used\nused()\n"}),
      [("dead", "dead")])
# This repo's own scripts were listed as "referenced only by tests": functions
# called in their own file and also imported by a fixture. That is ordinary code.
check("used in own file and by tests is not tests-only",
      unref({"lib/calc.py": "def parse(x):\n    return x\n\nprint(parse(1))\n",
             "tests/test_calc.py": "import calc\ncalc.parse(2)\n"}),
      [])

print("\nCode a framework reaches without naming it")
check("route handlers by convention name",
      unref({"src/handlers.ts": "export async function GET() {}\nexport const loader = 1\n"}), [])
check("file-based routes",
      unref({"server/api/users.get.ts": "export const schema = 1\n",
             "app/pages/index.vue": "<script>export const meta = 1</script>\n"}), [])
check("decorated python",
      unref({"lib/views.py": "@app.route('/')\ndef index():\n    pass\n"}), [])
check("python __all__",
      unref({"lib/api.py": "__all__ = ['public_thing']\n\ndef public_thing():\n    pass\n"}), [])
# A PHP 8 attribute opens with `#`: the class is wired by the framework.
check("php attribute",
      unref({"src/Service/Sync.php": "<?php\n#[AsMessageHandler]\nfinal class Sync\n{\n}\n"}), [])
check("php class named in service config",
      unref({"src/Service/Sync.php": "<?php\nfinal class Sync\n{\n}\n",
             "config/services.yaml": "services:\n  App\\Service\\Sync:\n    public: true\n"}), [])
check("php class with a supertype is reached through it",
      unref({"src/Service/Sync.php": "<?php\nfinal class Sync extends Base\n{\n}\n"}), [])
check("plain unreferenced php class",
      unref({"src/Service/Sync.php": "<?php\nfinal class Sync\n{\n}\n"}),
      [("dead", "Sync")])

# --- pass-through wrappers --------------------------------------------------

print("\nPass-through wrappers")
check("js function",
      passes({"a.ts": "function handleInlineUpdate(id, patch) {\n  return updateCard(id, patch)\n}\n"}),
      [("handleInlineUpdate", "updateCard")])
check("js arrow",
      passes({"a.ts": "export const formatDate = (d: Date) => formatDateTime(d)\n"}),
      [("formatDate", "formatDateTime")])
check("php method",
      passes({"A.php": "<?php\nclass A {\n    public function findRefs(IpList $list): array\n"
                       "    {\n        return $this->repo->findByIpList($list);\n    }\n}\n"}),
      [("findRefs", "$this->repo->findByIpList")])
check("python",
      passes({"a.py": "def load(path, mode):\n    return read_file(path, mode)\n\nx = 1\n"}),
      [("load", "read_file")])
check("override that only calls its parent",
      passes({"E.php": "<?php\nclass E extends \\Exception {\n"
                       "    public function __construct(string $message)\n    {\n"
                       "        parent::__construct($message);\n    }\n}\n"}),
      [("__construct", "parent::__construct  (override that only calls its parent)")])

print("\nWrappers that do a job")
check("reorders arguments",
      passes({"a.ts": "function at(list, i) {\n  return pick(i, list)\n}\n"}), [])
check("adds an argument",
      passes({"a.ts": "function save(card) {\n  return write(card, { audit: true })\n}\n"}), [])
check("transforms an argument",
      passes({"a.py": "def load(path):\n    return read_file(path.strip())\n\nx = 1\n"}), [])
check("more than one statement",
      passes({"a.ts": "function save(card) {\n  log(card)\n  return write(card)\n}\n"}), [])
# Naming a builtin call is the wrapper earning its keep.
check("names a builtin",
      passes({"a.ts": "function isKnownType(t) {\n  return KNOWN_TYPES.has(t)\n}\n"}), [])
check("no parameters is a getter",
      passes({"a.ts": "function now() {\n  return clock.now()\n}\n"}), [])

# --- Rust -------------------------------------------------------------------
# The script skipped `.rs` entirely, so a Rust repo got "No single-use
# candidates found": a clean-looking answer from a check that never ran. Two
# review agents noticed and fell back to grep.

print("\nRust")
check("trait with one impl",
      single({"src/store.rs": "pub trait Store {\n    fn put(&self);\n}\n",
              "src/disk.rs": "impl Store for DiskStore {\n    fn put(&self) {}\n}\n"}),
      [("Store", "DiskStore", 0)])
check("trait with two impls",
      single({"src/store.rs": "pub trait Store {\n    fn put(&self);\n}\n",
              "src/a.rs": "impl Store for DiskStore {}\nimpl<T> Store for Cache<T> {}\n"}),
      [])
# Implementing someone else's trait says nothing about our own abstractions.
check("std trait impl is not ours",
      single({"src/a.rs": "impl Drop for Session {\n    fn drop(&mut self) {}\n}\n"}), [])
RS_LIB = """pub fn used(a: u32) -> u32 { a }

pub fn dead(a: u32) -> u32 { a }

pub fn local_only(a: u32) -> u32 { a }

fn private_helper() -> u32 { local_only(1) }

#[no_mangle]
pub extern "C" fn ffi_entry() {}

pub fn main() {}
"""
check("pub items",
      unref({"src/lib.rs": "pub use crate::util::used;\n", "src/util.rs": RS_LIB}),
      [("dead", "dead"), ("own-file", "local_only")])
check("forwarding fn",
      passes({"src/codec.rs": "pub fn decode_jpeg(bytes: &[u8]) -> Result<Image> {\n"
                              "    crate::cjpegli::decode_jpeg_rgb(bytes)\n}\n"}),
      [("decode_jpeg", "crate::cjpegli::decode_jpeg_rgb")])
check("method forwarding past self",
      passes({"src/a.rs": "impl A {\n    fn get(&self, key: &str) -> Option<u8> {\n"
                          "        self.inner.lookup(key)\n    }\n}\n"}),
      [("get", "self.inner.lookup")])
check("fn that adds an argument does a job",
      passes({"src/a.rs": "fn run(cli: &Cli) -> Result<()> {\n    run_with_target(cli, cli.target)\n}\n"}),
      [])

print()
if FAILURES:
    print(f"{len(FAILURES)} failing: {', '.join(FAILURES)}")
    sys.exit(1)
print("all single-use fixtures pass")
