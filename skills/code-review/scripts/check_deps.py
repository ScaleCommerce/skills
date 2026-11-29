#!/usr/bin/env python3
"""
Dependency health analysis: unused deps, lockfile integrity, unpinned versions,
audit integration, supply chain checks. Multi-ecosystem (npm, pip, go, cargo, composer).
"""
import os
import re
import glob
import json
import sys
import subprocess
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import is_test_path, iter_source_files, read_text

root = sys.argv[1] if len(sys.argv) > 1 else "."
issues = []  # (severity, message)


def add(severity, msg):
    issues.append((severity, msg))


# ---------------------------------------------------------------------------
# VULNERABILITY AUDITS
# ---------------------------------------------------------------------------
# Every audit ends in exactly one of three states, and the report prints which.
# This used to be `except: pass` in twelve places: a missing tool, a timeout,
# output that would not parse and an npm error object all fell through to
# "No dependency health issues found." — an all-clear for a check that never ran.

audits = []  # (tool, 'clean' | 'found' | 'not run', detail)
NODE_LOCKFILES = ("package-lock.json", "npm-shrinkwrap.json", "pnpm-lock.yaml",
                  "yarn.lock", "bun.lock", "bun.lockb")


class AuditUnreadable(Exception):
    """The tool ran but its output does not say whether anything is vulnerable."""


def _first_line(text):
    lines = [l.strip() for l in (text or '').splitlines() if l.strip()]
    return lines[0][:120] if lines else ''


def _json(result):
    try:
        return json.loads(result.stdout or '')
    except json.JSONDecodeError:
        why = _first_line(result.stderr) or _first_line(result.stdout) or 'no output'
        raise AuditUnreadable(f"exit {result.returncode}, unreadable output: {why}")


def node_audit_finding(tool):
    """Interpreter for `npm audit --json` and `pnpm audit --json`, which share
    a shape: counts by severity under metadata.vulnerabilities."""
    def interpret(result):
        audit = _json(result)
        # No lockfile, registry unreachable, auth failure: both tools report
        # these as a JSON error object with no vulnerability counts in it.
        if isinstance(audit, dict) and audit.get("error"):
            err = audit["error"]
            raise AuditUnreadable(
                f"{err.get('code', 'error')}: {_first_line(err.get('summary') or err.get('message'))}")
        counts = audit.get("metadata", {}).get("vulnerabilities")
        if counts is None:
            raise AuditUnreadable("no vulnerability counts in output")
        critical, high = counts.get("critical", 0), counts.get("high", 0)
        if critical or high:
            return ("critical", f"{tool}: {critical} critical, {high} high vulnerabilities — run `{tool}` for details")
        if counts.get("moderate", 0):
            return ("medium", f"{tool}: {counts['moderate']} moderate vulnerabilities")
        return None
    return interpret


npm_audit_finding = node_audit_finding("npm audit")


def node_audit_plan(lockfiles):
    """(tool, command or None, reason) for the lockfile a project actually has.

    `npm audit` reads only npm's lockfile, so running it on a pnpm project
    answers ENOLOCK. Pick the auditor by lockfile; where this script cannot
    read the tool's output, say so instead of running the wrong one.
    """
    if "package-lock.json" in lockfiles or "npm-shrinkwrap.json" in lockfiles:
        return ("npm audit", ["npm", "audit", "--json", "--omit=dev"], "")
    if "pnpm-lock.yaml" in lockfiles:
        return ("pnpm audit", ["pnpm", "audit", "--json", "--prod"], "")
    if "yarn.lock" in lockfiles:
        return ("yarn audit", None, "not integrated — run `yarn npm audit` (or `yarn audit` on v1)")
    if "bun.lock" in lockfiles or "bun.lockb" in lockfiles:
        return ("bun audit", None, "not integrated — run `bun audit`")
    return ("npm audit", None, "no lockfile to audit")


def pip_audit_finding(result):
    vulns = _json(result)
    if isinstance(vulns, dict):  # newer pip-audit wraps results
        vulns = [d for d in vulns.get("dependencies", []) if d.get("vulns")]
    if not isinstance(vulns, list):
        raise AuditUnreadable("unexpected output shape")
    if vulns:
        fixable = [v for v in vulns
                   if v.get("fix_versions") or any(x.get("fix_versions") for x in v.get("vulns", []))]
        return ("high", f"pip-audit: {len(vulns)} vulnerable packages ({len(fixable)} fixable) — run `pip-audit -r requirements.txt` for details")
    return None


def govulncheck_finding(result):
    out = result.stdout or ""
    if "Vulnerability" in out:
        return ("high", "govulncheck found vulnerabilities — run `govulncheck ./...` for details")
    if result.returncode != 0 or not out.strip():
        raise AuditUnreadable(f"exit {result.returncode}: {_first_line(result.stderr) or 'no output'}")
    return None


def cargo_audit_finding(result):
    # cargo is installed but the audit subcommand is a separate crate.
    if "no such command" in (result.stderr or ""):
        raise AuditUnreadable("cargo-audit is not installed (`cargo install cargo-audit`)")
    report = _json(result)
    if "vulnerabilities" not in report:
        raise AuditUnreadable("no vulnerability section in output")
    count = report["vulnerabilities"].get("count", 0)
    if count:
        return ("critical", f"cargo audit: {count} vulnerable crates — run `cargo audit` for details")
    return None


def composer_audit_finding(result):
    report = _json(result)
    if not isinstance(report, dict) or "advisories" not in report:
        raise AuditUnreadable("no advisories section in output")
    advisories = report["advisories"] or {}
    if advisories:
        return ("critical", f"composer audit: {len(advisories)} packages with security advisories — run `composer audit` for details")
    return None


def bundle_audit_finding(result):
    out = (result.stdout or "") + (result.stderr or "")
    if "Vulnerabilities found" in out:
        count = len(re.findall(r"^Name:", out, re.M))
        return ("critical", f"bundle audit: {count or 'multiple'} vulnerable gems — run `bundle audit` for details")
    # `bundle audit` without the bundler-audit gem exits non-zero with
    # "Could not find command", which is not the same as finding nothing.
    if result.returncode != 0:
        raise AuditUnreadable(f"exit {result.returncode}: {_first_line(out) or 'no output'}")
    return None


def record_audit(tool, interpret, result):
    try:
        finding = interpret(result)
    except AuditUnreadable as e:
        audits.append((tool, "not run", str(e)))
        return
    if finding:
        add(*finding)
        audits.append((tool, "found", ""))
    else:
        audits.append((tool, "clean", ""))


def run_audit(tool, cmd, interpret, timeout=60):
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=root)
    except FileNotFoundError:
        audits.append((tool, "not run", f"{cmd[0]} is not installed"))
        return
    except subprocess.TimeoutExpired:
        audits.append((tool, "not run", f"timed out after {timeout}s"))
        return
    record_audit(tool, interpret, result)


# ---------------------------------------------------------------------------
# 1. DETECT ECOSYSTEM
# ---------------------------------------------------------------------------

ecosystems = []
pkg_json_path = os.path.join(root, "package.json")
requirements_path = os.path.join(root, "requirements.txt")
pyproject_path = os.path.join(root, "pyproject.toml")
pipfile_path = os.path.join(root, "Pipfile")
go_mod_path = os.path.join(root, "go.mod")
cargo_toml_path = os.path.join(root, "Cargo.toml")
composer_json_path = os.path.join(root, "composer.json")
gemfile_path = os.path.join(root, "Gemfile")

if os.path.exists(pkg_json_path):
    ecosystems.append("npm")
if os.path.exists(requirements_path) or os.path.exists(pyproject_path) or os.path.exists(pipfile_path):
    ecosystems.append("python")
if os.path.exists(go_mod_path):
    ecosystems.append("go")
if os.path.exists(cargo_toml_path):
    ecosystems.append("rust")
if os.path.exists(composer_json_path):
    ecosystems.append("php")
if os.path.exists(gemfile_path):
    ecosystems.append("ruby")


# ---------------------------------------------------------------------------
# 2. NPM / NODE CHECKS
# ---------------------------------------------------------------------------

# Specs that reference git repos, local paths, workspace links or tarballs are
# intentionally pinned/local — flagging them as "unpinned" is a false positive.
LOCAL_SPEC_PREFIXES = ("git+", "git:", "github:", "file:", "link:", "portal:",
                       "workspace:", "http://", "https://")


def collect_unpinned(deps_map, label=""):
    for name, ver in deps_map.items():
        ver = (ver or "").strip()
        if ver.lower().startswith(LOCAL_SPEC_PREFIXES) or ver.endswith((".tgz", ".tar.gz")):
            continue
        if ver in ("*", "latest"):
            add("high", f"Unpinned dependency (wildcard){label}: {name}@{ver}")
        elif ver.startswith(">=") and "<" not in ver:
            add("high", f"Unpinned dependency (unbounded range){label}: {name}@{ver}")


def find_workspace_packages(pkg):
    """Return workspace package.json paths for npm/yarn/pnpm monorepos."""
    patterns = []
    ws = pkg.get("workspaces")
    if isinstance(ws, dict):
        ws = ws.get("packages", [])
    if isinstance(ws, list):
        patterns.extend(p for p in ws if isinstance(p, str))
    pnpm_ws = read_text(os.path.join(root, "pnpm-workspace.yaml"))
    if pnpm_ws:
        for m in re.finditer(r"^\s*-\s*['\"]?([^'\"\s#]+)", pnpm_ws, re.M):
            patterns.append(m.group(1))
    found = []
    seen = set()
    for pat in patterns:
        if pat.startswith("!"):
            continue
        for d in glob.glob(os.path.join(root, pat)):
            pj = os.path.join(d, "package.json")
            if os.path.isdir(d) and os.path.exists(pj) and pj not in seen and "node_modules" not in pj:
                seen.add(pj)
                found.append(pj)
    return found


def check_npm():
    try:
        with open(pkg_json_path) as f:
            pkg = json.load(f)
    except Exception:
        return

    deps = pkg.get("dependencies", {})
    dev_deps = pkg.get("devDependencies", {})
    all_deps = {**deps, **dev_deps}

    # --- Unpinned versions (root + workspace packages) ---
    collect_unpinned(all_deps)

    # --- Monorepo / workspaces: audit + unused-dep checks below only cover
    # the root package, so tell the agent coverage is partial ---
    ws_pkgs = find_workspace_packages(pkg)
    if ws_pkgs:
        add("info", f"Monorepo detected: {len(ws_pkgs)} workspace packages — npm audit and unused-dep checks cover the root package only")
        for pj in ws_pkgs[:30]:
            try:
                with open(pj) as f:
                    ws_pkg = json.load(f)
            except Exception:
                continue
            ws_deps = {**ws_pkg.get("dependencies", {}), **ws_pkg.get("devDependencies", {})}
            collect_unpinned(ws_deps, label=f" in {os.path.relpath(pj, root)}")

    # --- Missing lockfile ---
    lockfiles = [lf for lf in NODE_LOCKFILES if os.path.exists(os.path.join(root, lf))]
    has_lock = bool(lockfiles)
    if not has_lock:
        add("high", "No lockfile found — installs are non-deterministic and vulnerable to supply chain attacks")

    # --- Unused dependencies ---
    # Collect all imports/requires across source files
    imported = set()
    for fpath in iter_source_files(root, (".ts", ".tsx", ".js", ".jsx", ".vue", ".svelte", ".mjs", ".cjs")):
        content = read_text(fpath)
        if content is None:
            continue
        # ES imports: import ... from 'pkg'
        for m in re.finditer(r"""(?:import|from)\s+['"]([@a-zA-Z][^'"]*?)['"]""", content):
            pkg_name = m.group(1).split("/")[0]
            if pkg_name.startswith("@"):
                pkg_name = "/".join(m.group(1).split("/")[:2])
            imported.add(pkg_name)
        # require('pkg')
        for m in re.finditer(r"""require\s*\(\s*['"]([@a-zA-Z][^'"]*?)['"]""", content):
            pkg_name = m.group(1).split("/")[0]
            if pkg_name.startswith("@"):
                pkg_name = "/".join(m.group(1).split("/")[:2])
            imported.add(pkg_name)

    # Also check config files that reference deps (nuxt.config, vite.config, etc.)
    for config_name in ["nuxt.config.ts", "nuxt.config.js", "vite.config.ts", "vite.config.js",
                         "next.config.js", "next.config.mjs", "postcss.config.js", "tailwind.config.js",
                         "tailwind.config.ts", ".eslintrc.js", ".eslintrc.cjs", "jest.config.js",
                         "vitest.config.ts", "tsconfig.json", "babel.config.js"]:
        config_path = os.path.join(root, config_name)
        if os.path.exists(config_path):
            try:
                with open(config_path, "r", errors="ignore") as f:
                    content = f.read()
                # Extract any package references
                for m in re.finditer(r"""['"]([@a-zA-Z][\w./-]*?)['"]""", content):
                    pkg_name = m.group(1).split("/")[0]
                    if pkg_name.startswith("@"):
                        pkg_name = "/".join(m.group(1).split("/")[:2])
                    imported.add(pkg_name)
            except Exception:
                pass

    # Check package.json scripts for CLI tools
    scripts = pkg.get("scripts", {})
    scripts_text = " ".join(scripts.values())
    for dep_name in all_deps:
        base = dep_name.split("/")[-1]
        if base in scripts_text:
            imported.add(dep_name)

    # Some deps are used implicitly (types, plugins, presets)
    implicit_prefixes = ("@types/", "@babel/", "@typescript-eslint/", "eslint-plugin-", "eslint-config-",
                         "prettier-plugin-", "@nuxtjs/", "@vueuse/", "typescript", "postcss", "autoprefixer")

    unused_deps = []
    for dep_name in deps:
        if dep_name in imported:
            continue
        if any(dep_name.startswith(p) for p in implicit_prefixes):
            continue
        unused_deps.append(dep_name)

    if unused_deps:
        add("medium", f"Possibly unused production dependencies: {', '.join(unused_deps[:8])}")
        if len(unused_deps) > 8:
            add("medium", f"  ... and {len(unused_deps) - 8} more")

    # --- npm audit (if available) ---
    tool, cmd, reason = node_audit_plan(lockfiles)
    if cmd is None:
        audits.append((tool, "not run", reason))
    else:
        run_audit(tool, cmd, node_audit_finding(tool), timeout=60)

    # --- Postinstall scripts in dependencies (supply chain risk) ---
    node_modules = os.path.join(root, "node_modules")
    if os.path.isdir(node_modules):
        suspicious_scripts = []
        for dep_name in list(deps.keys())[:50]:  # Check production deps only, cap at 50
            dep_pkg = os.path.join(node_modules, dep_name, "package.json")
            if not os.path.exists(dep_pkg):
                continue
            try:
                with open(dep_pkg) as f:
                    dep_data = json.load(f)
                dep_scripts = dep_data.get("scripts", {})
                if any(s in dep_scripts for s in ("postinstall", "preinstall", "install")):
                    suspicious_scripts.append(dep_name)
            except Exception:
                continue
        if suspicious_scripts:
            add("medium", f"Dependencies with install scripts (supply chain surface): {', '.join(suspicious_scripts[:5])}")


# ---------------------------------------------------------------------------
# 3. PYTHON CHECKS
# ---------------------------------------------------------------------------

def check_python():
    # --- Lockfile ---
    has_lock = any(os.path.exists(os.path.join(root, f)) for f in [
        "poetry.lock", "Pipfile.lock", "requirements.lock", "pdm.lock", "uv.lock"
    ])
    if not has_lock and os.path.exists(requirements_path):
        # Check if requirements.txt has pinned versions
        try:
            with open(requirements_path) as f:
                lines = [l.strip() for l in f if l.strip() and not l.startswith("#") and not l.startswith("-")]
            # git+/file:/-e/URL/"pkg @ url" specs are intentionally pinned or local
            unpinned = [l for l in lines
                        if "==" not in l and " @ " not in l
                        and not l.startswith(("git+", "file:", "http://", "https://", "-e", "./", "../"))]
            if unpinned:
                add("high", f"No Python lockfile and {len(unpinned)} unpinned deps in requirements.txt: {', '.join(unpinned[:5])}")
        except Exception:
            pass
    elif not has_lock and os.path.exists(pyproject_path):
        add("medium", "No Python lockfile (poetry.lock, pdm.lock, etc.) — consider pinning dependencies")

    # --- pip audit (if available) ---
    # Only ever audit an explicit project manifest. Running bare `pip-audit`
    # would audit the agent's own Python environment, not the project.
    if not os.path.exists(requirements_path):
        if os.path.exists(pyproject_path) and "dependencies" in (read_text(pyproject_path) or ""):
            add("info", "pip-audit skipped: no requirements.txt (pyproject.toml deps present — audit manually with `pip-audit .`)")
        else:
            add("info", "pip-audit skipped: no auditable Python manifest (requirements.txt) found")
        return

    run_audit("pip-audit", ["pip-audit", "--format=json", "-r", requirements_path], pip_audit_finding)


# ---------------------------------------------------------------------------
# 4. GO CHECKS
# ---------------------------------------------------------------------------

def check_go():
    if not os.path.exists(go_mod_path):
        return
    # Check for go.sum
    if not os.path.exists(os.path.join(root, "go.sum")):
        add("high", "No go.sum file — dependency checksums not verified")

    # govulncheck (if available)
    run_audit("govulncheck", ["govulncheck", "-json", "./..."], govulncheck_finding)


# ---------------------------------------------------------------------------
# 5. RUST / PHP / RUBY CHECKS
# ---------------------------------------------------------------------------

def check_rust():
    if not os.path.exists(os.path.join(root, "Cargo.lock")):
        add("high", "No Cargo.lock — builds are non-deterministic (commit the lockfile)")
    run_audit("cargo audit", ["cargo", "audit", "--json"], cargo_audit_finding)


def check_php():
    if not os.path.exists(os.path.join(root, "composer.lock")):
        add("high", "No composer.lock — installs are non-deterministic (commit the lockfile)")
        return
    run_audit("composer audit", ["composer", "audit", "--format=json", "--no-interaction"],
              composer_audit_finding)


def check_ruby():
    if not os.path.exists(os.path.join(root, "Gemfile.lock")):
        add("high", "No Gemfile.lock — installs are non-deterministic (commit the lockfile)")
        return
    run_audit("bundle audit", ["bundle", "audit", "check"], bundle_audit_finding)


# ---------------------------------------------------------------------------
# 6. GITHUB ACTIONS / CI SUPPLY CHAIN
# ---------------------------------------------------------------------------

def check_ci_supply_chain():
    """Check for unpinned GitHub Actions (should use SHA hashes, not tags)."""
    workflows_dir = os.path.join(root, ".github", "workflows")
    if not os.path.isdir(workflows_dir):
        return

    first_party_files = set()   # workflows pinning official actions by tag (low risk)
    third_party = []            # (relpath, line, action@ref) — real supply chain surface
    for fname in os.listdir(workflows_dir):
        if not fname.endswith((".yml", ".yaml")):
            continue
        fpath = os.path.join(workflows_dir, fname)
        try:
            with open(fpath, "r", errors="ignore") as f:
                lines = f.read().splitlines()
        except Exception:
            continue
        relpath = f".github/workflows/{fname}"
        for lineno, line in enumerate(lines, 1):
            # Find uses: owner/repo@ref where ref is not a full SHA
            for m in re.finditer(r"uses:\s*([a-zA-Z0-9_-]+/[a-zA-Z0-9_.-]+)@([^\s#]+)", line):
                action, ref = m.group(1), m.group(2)
                if re.match(r"^[a-f0-9]{40}$", ref):  # full SHA — pinned
                    continue
                owner = action.split("/")[0].lower()
                if owner in ("actions", "github"):
                    first_party_files.add(relpath)
                else:
                    third_party.append((relpath, lineno, f"{action}@{ref}"))

    if third_party:
        unique = list(dict.fromkeys(third_party))
        for relpath, lineno, spec in unique[:6]:
            add("medium", f"Third-party GitHub Action pinned by tag/branch (pin to SHA): {spec} at {relpath}:{lineno}")
        if len(unique) > 6:
            add("medium", f"  ... and {len(unique) - 6} more third-party actions pinned by tag/branch")
    if first_party_files:
        add("info", f"{len(first_party_files)} workflow(s) pin official actions/* or github/* by tag rather than SHA (low risk)")


# ---------------------------------------------------------------------------
# MAIN
# ---------------------------------------------------------------------------

MANIFESTS = frozenset(("package.json", "requirements.txt", "pyproject.toml", "Pipfile",
                       "go.mod", "Cargo.toml", "composer.json", "Gemfile"))
MAX_NESTED = 10


def nested_projects(paths, max_depth=3):
    """Outermost directories below the root that hold a dependency manifest.

    `paths` are repo-relative file paths. Every check in this script looks at
    the root only, so a repo that keeps its crate in `imgopt/` or its app in
    `backend/` got "No recognized package manager found" and no audit — which
    three reviewers read as "this tool does not support Cargo".
    """
    dirs = set()
    for rel in paths:
        parts = rel.replace(os.sep, "/").split("/")
        if 2 <= len(parts) <= max_depth + 1 and parts[-1] in MANIFESTS:
            d = "/".join(parts[:-1])
            if not is_test_path(d + "/"):
                dirs.add(d)
    return sorted(d for d in dirs
                  if not any(d != o and d.startswith(o + "/") for o in dirs))


def main():
    nested = nested_projects(os.path.relpath(p, root) for p in iter_source_files(root))

    if not ecosystems:
        if not nested:
            print("No recognized package manager found (package.json, requirements.txt, go.mod, etc.)")
        else:
            print(f"No manifest at the root; checking {len(nested[:MAX_NESTED])} nested project(s).")
        # Each nested project is a full run of this script on that directory:
        # the checks read module-level paths, so a fresh process is the honest
        # way to point them somewhere else.
        for d in nested[:MAX_NESTED]:
            print(f"\n===== {d}/ =====")
            sys.stdout.flush()
            subprocess.run([sys.executable, os.path.abspath(__file__), os.path.join(root, d)])
        if len(nested) > MAX_NESTED:
            print(f"\nNot covered: {len(nested) - MAX_NESTED} more nested project(s): "
                  + ", ".join(nested[MAX_NESTED:]))
        # CI workflows live at the root whether or not a manifest does.
        check_ci_supply_chain()
        if issues:
            print("\n===== repository root =====")
            for severity, msg in issues[:40]:
                print(f"  [{severity.upper()}] {msg}")
        return

    print(f"Detected ecosystems: {', '.join(ecosystems)}")
    if nested:
        print("Not covered: manifests also exist in " + ", ".join(d + "/" for d in nested[:MAX_NESTED])
              + ". Workspace members are checked from the root; run this script on any that are separate projects.")

    if "npm" in ecosystems:
        check_npm()
    if "python" in ecosystems:
        check_python()
    if "go" in ecosystems:
        check_go()
    if "rust" in ecosystems:
        check_rust()
    if "php" in ecosystems:
        check_php()
    if "ruby" in ecosystems:
        check_ruby()

    check_ci_supply_chain()

    if not issues:
        print("No dependency health issues found.")
    else:
        severity_order = {"critical": 0, "high": 1, "medium": 2, "info": 3}
        issues.sort(key=lambda x: severity_order.get(x[0], 4))

        for severity, msg in issues[:40]:
            tag = {"critical": "CRITICAL", "high": "HIGH", "medium": "MEDIUM", "info": "INFO"}.get(severity, severity)
            print(f"  [{tag}] {msg}")

        print(f"\n{len(issues)} dependency issues found.")

    print_audits()


def print_audits():
    if not audits:
        return
    print("\nVulnerability audits:")
    for tool, status, detail in audits:
        print(f"  {tool}: {status}" + (f" — {detail}" if detail else ""))
    if any(status == "not run" for _, status, _ in audits):
        print("  'not run' is not 'clean': known vulnerabilities in those dependencies are unchecked.")


if __name__ == "__main__":
    main()
