#!/usr/bin/env python3
"""Fixtures for the vulnerability-audit half of code-review/scripts/check_deps.py.

Run: python3 tests/test_check_deps.py

An audit ends in one of three states: clean, found, or not run. The third did
not exist. A missing tool, a timeout, unparseable output and npm's own error
object were all caught and discarded, and the report then said "No dependency
health issues found." — hub-api got that line with composer not installed, and
completo got it from an `npm audit` that had refused to run without a lockfile.
"""
import json
import os
import sys
from types import SimpleNamespace

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "skills", "code-review", "scripts"))
import check_deps as dp  # noqa: E402

FAILURES = []


def check(label, got, want):
    if got == want:
        print(f"  ok   {label}: {got}")
    else:
        print(f"  FAIL {label}: got {got}, want {want}")
        FAILURES.append(label)


def result(stdout="", returncode=0, stderr=""):
    if not isinstance(stdout, str):
        stdout = json.dumps(stdout)
    return SimpleNamespace(stdout=stdout, stderr=stderr, returncode=returncode)


def state(interpret, res):
    """The status one audit would be recorded with."""
    dp.audits.clear()
    dp.issues.clear()
    dp.record_audit("tool", interpret, res)
    status = dp.audits[0][1]
    severity = dp.issues[0][0] if dp.issues else None
    return (status, severity)


def npm(critical=0, high=0, moderate=0):
    return {"metadata": {"vulnerabilities": {"critical": critical, "high": high,
                                              "moderate": moderate}}}


print("npm audit")
check("clean", state(dp.npm_audit_finding, result(npm())), ("clean", None))
check("high", state(dp.npm_audit_finding, result(npm(high=2), 1)), ("found", "critical"))
check("moderate only", state(dp.npm_audit_finding, result(npm(moderate=3), 1)), ("found", "medium"))
# What npm prints for a pnpm or bun project. It has no counts, so the old code
# found nothing to report and moved on.
check("no lockfile", state(dp.npm_audit_finding, result(
    {"error": {"code": "ENOLOCK", "summary": "This command requires an existing lockfile."}}, 1)),
    ("not run", None))
check("not json", state(dp.npm_audit_finding, result("npm ERR! network timeout", 1)),
      ("not run", None))
check("empty output", state(dp.npm_audit_finding, result("", 1, "npm ERR! EAI_AGAIN")),
      ("not run", None))

# pnpm shares npm's shape, down to the error object — but spells the reason
# `message`, not `summary`. Both captured from pnpm 11.
print("\npnpm audit")
pnpm = dp.node_audit_finding("pnpm audit")
check("moderate only", state(pnpm, result(
    {"advisories": {"1": {}}, "metadata": {"vulnerabilities":
     {"info": 0, "low": 4, "moderate": 11, "high": 0, "critical": 0}}}, 1)), ("found", "medium"))
dp.audits.clear()
dp.record_audit("pnpm audit", pnpm, result({"error": {
    "code": "ERR_PNPM_AUDIT_NO_LOCKFILE",
    "message": "No pnpm-lock.yaml found: Cannot audit a project without a lockfile"}}, 1))
check("no lockfile, with the reason", dp.audits[0],
      ("pnpm audit", "not run",
       "ERR_PNPM_AUDIT_NO_LOCKFILE: No pnpm-lock.yaml found: Cannot audit a project without a lockfile"))

# `npm audit` on a pnpm project answers ENOLOCK, so the auditor follows the lockfile.
print("\nWhich auditor for which lockfile")
check("npm", dp.node_audit_plan(["package-lock.json"])[1][0], "npm")
check("pnpm", dp.node_audit_plan(["pnpm-lock.yaml"])[1][0], "pnpm")
check("yarn is named, not guessed at", dp.node_audit_plan(["yarn.lock"])[:2], ("yarn audit", None))
check("bun is named, not guessed at", dp.node_audit_plan(["bun.lock"])[:2], ("bun audit", None))
check("no lockfile", dp.node_audit_plan([])[1:], (None, "no lockfile to audit"))

print("\ncomposer audit")
check("clean", state(dp.composer_audit_finding, result({"advisories": []})), ("clean", None))
check("found", state(dp.composer_audit_finding,
                     result({"advisories": {"symfony/http-kernel": [{}]}}, 1)), ("found", "critical"))
check("error output", state(dp.composer_audit_finding, result({"error": "x"}, 1)), ("not run", None))

print("\npip-audit")
check("clean, old shape", state(dp.pip_audit_finding, result([])), ("clean", None))
check("clean, new shape", state(dp.pip_audit_finding,
                                result({"dependencies": [{"name": "x", "vulns": []}]})), ("clean", None))
check("found", state(dp.pip_audit_finding, result(
    {"dependencies": [{"name": "x", "vulns": [{"id": "CVE", "fix_versions": ["2"]}]}]}, 1)),
    ("found", "high"))
check("crashed", state(dp.pip_audit_finding, result("", 2, "ERROR: could not resolve")),
      ("not run", None))

print("\ncargo audit")
check("clean", state(dp.cargo_audit_finding, result({"vulnerabilities": {"count": 0}})), ("clean", None))
check("found", state(dp.cargo_audit_finding, result({"vulnerabilities": {"count": 2}}, 1)),
      ("found", "critical"))
check("no advisory db", state(dp.cargo_audit_finding, result("", 1, "error: couldn't fetch")),
      ("not run", None))

dp.audits.clear()
dp.record_audit("cargo audit", dp.cargo_audit_finding,
                result("", 101, "error: no such command: `audit`"))
check("subcommand missing, with the fix", dp.audits[0],
      ("cargo audit", "not run", "cargo-audit is not installed (`cargo install cargo-audit`)"))

print("\nbundle audit")
check("clean", state(dp.bundle_audit_finding, result("No vulnerabilities found")), ("clean", None))
check("found", state(dp.bundle_audit_finding,
                     result("Name: rack\nName: nokogiri\nVulnerabilities found!", 1)), ("found", "critical"))
# bundler without the bundler-audit gem: non-zero, and nothing was audited.
check("gem missing", state(dp.bundle_audit_finding,
                           result("", 15, "Could not find command \"audit\".")), ("not run", None))

print("\ngovulncheck")
check("found", state(dp.govulncheck_finding, result('{"finding": "Vulnerability #1"}')), ("found", "high"))
check("failed", state(dp.govulncheck_finding, result("", 1, "go: no go.mod")), ("not run", None))

print("\nTool missing or slow")
dp.audits.clear()
dp.run_audit("ghost audit", ["definitely-not-a-real-binary-xyz"], dp.npm_audit_finding)
check("not installed", dp.audits[0][:2], ("ghost audit", "not run"))
dp.audits.clear()
dp.run_audit("slow audit", [sys.executable, "-c", "import time; time.sleep(5)"],
             dp.npm_audit_finding, timeout=0.2)
check("timeout", dp.audits[0][:2], ("slow audit", "not run"))

# The checks only looked at the repo root. ssim-optimizer keeps its crate in
# imgopt/, so the script said "No recognized package manager found" and three
# reviewers reported that it has no Cargo support.
print("\nManifests below the root")
check("crate in a subfolder", dp.nested_projects(
    ["README.md", "imgopt/Cargo.toml", "imgopt/src/lib.rs", "bench/run.py"]), ["imgopt"])
check("outermost only", dp.nested_projects(
    ["app/package.json", "app/packages/ui/package.json", "api/composer.json"]), ["api", "app"])
check("root manifest is not nested", dp.nested_projects(["package.json", "src/a.ts"]), [])
check("fixtures are not projects", dp.nested_projects(
    ["tests/fixtures/demo/package.json", "svc/go.mod"]), ["svc"])
check("too deep to be the project", dp.nested_projects(["a/b/c/d/Cargo.toml"]), [])

print()
if FAILURES:
    print(f"{len(FAILURES)} failing: {', '.join(FAILURES)}")
    sys.exit(1)
print("all dependency fixtures pass")
