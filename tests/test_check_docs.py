#!/usr/bin/env python3
"""Fixtures for the env-var half of code-review/scripts/check_docs.py.

Run: python3 tests/test_check_docs.py

The check compares variables the code reads with variables the docs name. It
used to recognise three spellings in five file types, so on a PHP project the
"used" set was empty and the comparison was skipped — hub-api reported zero
env findings while reading a dozen undocumented variables.
"""
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "skills", "code-review", "scripts"))
import check_docs as cd  # noqa: E402

FAILURES = []


def check(label, got, want):
    if got == want:
        print(f"  ok   {label}: {got}")
    else:
        print(f"  FAIL {label}: got {got}, want {want}")
        FAILURES.append(label)


def used(source):
    return sorted(cd.env_vars_used(source))


print("Reading the environment, per language")
check("node", used("const a = process.env.API_KEY\nconst b = process.env['DB_URL']\n"),
      ["API_KEY", "DB_URL"])
check("vite", used("const u = import.meta.env.VITE_API_URL\n"), ["VITE_API_URL"])
# `.get(` never matched: the old pattern demanded a `[` after `environ`.
check("python", used('a = os.environ["A_KEY"]\nb = os.environ.get("B_KEY", "x")\n'
                     'c = os.getenv("C_KEY")\n'), ["A_KEY", "B_KEY", "C_KEY"])
check("go", used('a := os.Getenv("A_KEY")\nb, ok := os.LookupEnv("B_KEY")\n'), ["A_KEY", "B_KEY"])
check("php", used("<?php\n$a = $_ENV['A_KEY'];\n$b = getenv('B_KEY');\n"
                  "$c = $_SERVER['C_KEY'];\n$d = env('D_KEY', 'x');\n"),
      ["A_KEY", "B_KEY", "C_KEY", "D_KEY"])
check("symfony config", used("parameters:\n  dsn: '%env(DATABASE_URL)%'\n"
                             "  port: '%env(int:SMTP_PORT)%'\n"
                             "  key: '%env(default:fallback:resolve:APP_KEY)%'\n"),
      ["APP_KEY", "DATABASE_URL", "SMTP_PORT"])
check("ruby", used("a = ENV['A_KEY']\nb = ENV.fetch('B_KEY')\n"), ["A_KEY", "B_KEY"])
check("rust", used('let a = env::var("A_KEY")?;\n'), ["A_KEY"])

print("\nThings that are not reads")
check("lowercase and dynamic keys", used("process.env[name]\nos.environ.get(key)\n"), [])
check("a word ending in env", used("const x = myenv('NOT_ONE')\n"), [])

print("\nEnv templates")
check("declared", sorted(cd.env_vars_declared(
    "# comment line\nAPP_ENV=dev\nexport DB_URL=postgres://x\n# OPTIONAL_KEY=\nlower=1\n")),
    ["APP_ENV", "DB_URL", "OPTIONAL_KEY"])
check("template file names",
      [bool(cd.ENV_TEMPLATE.search(n)) for n in
       (".env", ".env.example", ".env.dist", "env.sample", ".env.local", "prod.env", "env.ts")],
      [True, True, True, True, False, False, False])

print("\nDrift")
check("both directions", cd.env_drift({"OLD_KEY", "DB_URL"}, {"DB_URL", "NEW_KEY"}),
      (["OLD_KEY"], ["NEW_KEY"]))
# `.env.example` is where a developer looks first; a variable listed there is
# documented even when the README never names it.
check("template counts as documentation",
      cd.env_drift({"DB_URL"}, {"DB_URL", "NEW_KEY"}, {"NEW_KEY"}), ([], []))
check("doc naming no variables claims nothing", cd.env_drift(set(), {"NEW_KEY"}), ([], []))
check("no recognised reads, nothing to compare", cd.env_drift({"OLD_KEY"}, set()), ([], []))
check("single words are prose, not variables", cd.env_drift({"WARNING", "DB_URL"}, {"DB_URL", "PORT"}),
      ([], []))
# The result was sliced from a set, so the five names shown changed per run.
many = {f"KEY_{c}" for c in "HGFEDCBA"}
check("stable order", cd.env_drift({"DB_URL"}, many | {"DB_URL"})[1][:3],
      ["KEY_A", "KEY_B", "KEY_C"])

# Nuxt reads NUXT_* by convention, so the name never appears in code. completo's
# README documents NUXT_SESSION_COOKIE_SECURE and was told nothing references it.
print("\nNuxt runtime config")
NUXT_TOKENS = {"runtimeConfig", "session", "cookie", "secure", "public", "apiBase", "oauth",
               "github", "clientId"}
for var, want in [
    ("NUXT_SESSION_COOKIE_SECURE", True),      # session.cookie.secure
    ("NUXT_PUBLIC_API_BASE", True),            # public.apiBase
    ("NUXT_OAUTH_GITHUB_CLIENT_ID", True),     # oauth.github.clientId
    ("NUXT_SESSION_COOKIE_DOMAIN", False),     # no `domain` key anywhere
    ("NUXT_REMOVED_FEATURE", False),
]:
    check(var, cd.nuxt_var_configured(var, NUXT_TOKENS), want)

print("\nNames a doc mentions")
check("documented", sorted(cd.env_vars_documented(
    "Set `DATABASE_URL`: the DSN.\nNOTE: read this.\n- `API_KEY` - the key\n")),
    ["API_KEY", "DATABASE_URL"])

# Both from a review of a Rust repo, where the reviewers had to discard them.
print("\nFalse positives a review had to debunk")
check("cmake -D flags are not env vars", sorted(cd.env_vars_documented(
    "cmake -DBUILD_TESTING=OFF -DCMAKE_BUILD_TYPE=Release ..\nexport LIBJXL_DIR=/opt/jxl\n")),
    ["LIBJXL_DIR"])
check("a variable explained in a sentence is documented",
      sorted(cd.env_vars_mentioned({"IMGOPT_MAX_PIXELS", "TOL_S2", "NOT_THERE"},
             "The cap is read from `IMGOPT_MAX_PIXELS` at startup. Set TOL_S2 to widen.")),
      ["IMGOPT_MAX_PIXELS", "TOL_S2"])
check("a longer name containing it is not a mention",
      sorted(cd.env_vars_mentioned({"API_KEY"}, "Set MY_API_KEY_OLD first.")), [])

check("toolchain-provided variables need no documentation",
      cd.env_drift({"DB_URL"}, {"DB_URL", "CARGO_FEATURE_AVIF", "NODE_ENV", "GITHUB_SHA", "MY_KEY"})[1],
      ["MY_KEY"])

print()
if FAILURES:
    print(f"{len(FAILURES)} failing: {', '.join(FAILURES)}")
    sys.exit(1)
print("all docs fixtures pass")
