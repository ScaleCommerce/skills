#!/usr/bin/env python3
"""Check if README.md, CLAUDE.md, and other docs actually match the codebase reality."""
import os, re, json, sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import iter_source_files, read_text


# --- env vars ---------------------------------------------------------------
# One pattern per way a language spells "read this from the environment". The
# first version knew three (process.env.X, os.environ['X'], os.Getenv) and read
# five file types, so a PHP or Ruby project had no used vars at all and the
# whole check was skipped without saying so — and `os.environ.get("X")` never
# matched either, because the pattern required a `[`.
ENV_SOURCE_EXTS = ('.ts', '.tsx', '.js', '.jsx', '.mjs', '.cjs', '.vue', '.svelte',
                   '.py', '.go', '.php', '.rb', '.rs', '.yaml', '.yml', '.xml', '.neon')
_VAR = r'([A-Z_][A-Z0-9_]*)'
_Q = r'["\']'
ENV_USE_PATTERNS = [re.compile(p) for p in (
    r'process\.env\.' + _VAR,                                    # Node
    r'process\.env\[\s*' + _Q + _VAR,
    r'import\.meta\.env\.' + _VAR,                               # Vite
    r'os\.environ\s*\[\s*' + _Q + _VAR,                          # Python
    r'os\.environ\.get\s*\(\s*' + _Q + _VAR,
    r'os\.getenv\s*\(\s*' + _Q + _VAR,
    r'os\.(?:Getenv|LookupEnv)\s*\(\s*"' + _VAR,                 # Go
    r'\$_(?:ENV|SERVER)\[\s*' + _Q + _VAR,                       # PHP
    r'\bgetenv\s*\(\s*' + _Q + _VAR,
    r'\benv\s*\(\s*' + _Q + _VAR,                                # Laravel
    r'%env\((?:[a-z_]+:)*' + _VAR + r'\)%',                      # Symfony config
    r'\bENV\s*\[\s*' + _Q + _VAR,                                # Ruby
    r'\bENV\.fetch\s*\(\s*' + _Q + _VAR,
    r'\benv::var(?:_os)?\s*\(\s*"' + _VAR,                       # Rust
)]
# `$_SERVER` also holds request data; only names that look like configuration
# count, which is what the underscore filter in env_drift is for.

# completo ships `env.sample`, without the dot.
ENV_TEMPLATE = re.compile(r'^\.env$|^\.?env\.(example|dist|sample|template|defaults)$')

DOC_NOISE = {'THE', 'AND', 'FOR', 'NOT', 'YOU', 'ALL', 'THIS', 'WITH', 'FROM', 'API', 'URL',
             'URI', 'GET', 'POST', 'PUT', 'DELETE', 'PATCH', 'HEAD', 'NOTE', 'TODO', 'FIXME',
             'WARNING', 'IMPORTANT', 'ERROR', 'INFO', 'DEBUG', 'MIT', 'NPM', 'CLI', 'SDK',
             'IDE', 'REST', 'CRUD', 'JSON', 'HTML', 'CSS', 'XML', 'YAML', 'YML', 'TOML',
             'SQL', 'HTTP', 'HTTPS', 'README', 'LICENSE', 'CHANGELOG', 'FAQ', 'USAGE',
             'GITHUB', 'TRUE', 'FALSE', 'NULL', 'NONE'}


def env_vars_used(content):
    found = set()
    for pattern in ENV_USE_PATTERNS:
        found.update(pattern.findall(content))
    return found


def env_vars_declared(content):
    """Names an env template assigns: `KEY=value`, `export KEY=`, `# KEY=`."""
    return set(re.findall(r'^\s*(?:#\s*)?(?:export\s+)?([A-Z][A-Z0-9_]*)=', content, re.M))


def env_vars_documented(content):
    """Names a doc presents as variables: `NAME=`, `NAME:`, `NAME -`.

    Not preceded by `-`, `=` or a word character: `-DBUILD_TESTING=OFF` is a
    cmake flag and its value, and was being reported as an env var called
    DBUILD_TESTING.
    """
    found = set(re.findall(r'(?<![\w=-])[`"\']?([A-Z][A-Z0-9_]{2,})[`"\']?\s*[-=:]', content))
    return found - DOC_NOISE


def env_vars_mentioned(names, text):
    """The subset of `names` that appears anywhere in `text` as a whole word.

    "Is this variable documented?" has to accept any mention. Requiring the
    `NAME=` shape reported IMGOPT_MAX_PIXELS as undocumented while CLAUDE.md
    explained it in a sentence.
    """
    return {n for n in names if re.search(r'(?<![A-Za-z0-9_])' + re.escape(n) + r'(?![A-Za-z0-9_])', text)}


def nuxt_var_configured(var, config_tokens):
    """True when a NUXT_* variable maps onto keys present in nuxt.config.

    Nuxt never reads these by name: NUXT_SESSION_COOKIE_SECURE overrides
    runtimeConfig.session.cookie.secure, and equally sessionCookie.secure or
    session.cookieSecure. So the variable is live when its words can be split
    into groups whose camelCase forms are all identifiers in the config.
    """
    words = [w.lower() for w in var.split('_')[1:] if w]
    if words[:1] == ['public']:
        words = words[1:]
    if not words:
        return False

    def camel(group):
        return group[0] + ''.join(w.capitalize() for w in group[1:])

    reachable = [True] + [False] * len(words)  # reachable[i]: words[:i] is covered
    for end in range(1, len(words) + 1):
        reachable[end] = any(reachable[start] and camel(words[start:end]) in config_tokens
                             for start in range(end))
    return reachable[-1]


# Set by the toolchain or the platform, not by whoever deploys the project, so
# a README has no reason to list them.
PROVIDED_PREFIXES = ('CARGO_', 'GITHUB_', 'RUNNER_', 'NPM_', 'CI_')
PROVIDED_NAMES = frozenset('NODE_ENV HOME PATH USER PWD TMPDIR OUT_DIR'.split())


def is_provided(name):
    return name in PROVIDED_NAMES or name.startswith(PROVIDED_PREFIXES)


def env_drift(documented, used, in_template=frozenset()):
    """(documented_not_used, used_not_documented), each sorted.

    Skipped entirely when either side is empty: a doc that names no variables
    is not claiming to list them, and code with no recognised reads gives
    nothing to compare against. A variable in `.env.example` counts as
    documented — that file is where a developer looks first.
    """
    if not documented or not used:
        return [], []
    # Only flag env-var-looking names (at least one underscore or common prefix)
    documented_not_used = {v for v in documented - used - in_template
                           if '_' in v or v.startswith(('NUXT_', 'NEXT_', 'VITE_', 'DATABASE_', 'AUTH_'))}
    used_not_documented = {v for v in used - documented - in_template
                           if '_' in v and not is_provided(v)}
    # Sorted, because slicing a set reported a different five on every run.
    return sorted(documented_not_used), sorted(used_not_documented)


def main(root):
    issues = []

    # Collect docs (dedupe by inode — case-insensitive filesystems would otherwise
    # report README.md and readme.md as two separate docs)
    docs = {}
    _seen_doc_files = set()
    for name in ['README.md', 'readme.md', 'CLAUDE.md', 'claude.md', 'CONTRIBUTING.md', 'docs/README.md']:
        path = os.path.join(root, name)
        if os.path.exists(path):
            try:
                st = os.stat(path)
                key = (st.st_dev, st.st_ino)
            except OSError:
                continue
            if key in _seen_doc_files:
                continue
            text = read_text(path)
            if text is not None:
                _seen_doc_files.add(key)
                docs[name] = text

    # Also scan a top-level docs/ directory (cap at 10 files)
    docs_dir = os.path.join(root, 'docs')
    if os.path.isdir(docs_dir):
        try:
            md_files = sorted(f for f in os.listdir(docs_dir) if f.endswith('.md'))
        except OSError:
            md_files = []
        for fname in md_files[:10]:
            name = f'docs/{fname}'
            if name in docs:
                continue
            path = os.path.join(docs_dir, fname)
            try:
                st = os.stat(path)
                key = (st.st_dev, st.st_ino)
            except OSError:
                continue
            if key in _seen_doc_files:
                continue
            text = read_text(path)
            if text is not None:
                _seen_doc_files.add(key)
                docs[name] = text

    if not docs:
        print("No README.md or CLAUDE.md found — nothing to cross-check.")
        return

    # Gather project facts
    # 1. Actual scripts/commands from package.json
    pkg_scripts = {}
    pkg_deps = {}
    pkg_path = os.path.join(root, 'package.json')
    if os.path.exists(pkg_path):
        try:
            with open(pkg_path) as f:
                pkg = json.load(f)
            pkg_scripts = pkg.get('scripts', {})
            pkg_deps = {**pkg.get('dependencies', {}), **pkg.get('devDependencies', {})}
        except (OSError, json.JSONDecodeError):
            pass

    # 2. Actual files and directories that exist (git-aware via common.py)
    existing_paths = set()
    for fpath in iter_source_files(root):
        rel = os.path.relpath(fpath, root)
        existing_paths.add(rel)
        parent = os.path.dirname(rel)
        while parent:
            existing_paths.add(parent)
            parent = os.path.dirname(parent)

    # 3. Actual API routes (Nuxt/Next/Express patterns)
    actual_routes = set()
    for p in existing_paths:
        # Nuxt server routes
        m = re.match(r'server/(?:api|routes)/(.+)\.(get|post|put|delete|patch)\.[tj]s', p)
        if m:
            route = m.group(1).replace('[', ':').replace(']', '')
            actual_routes.add(f"{m.group(2).upper()} /api/{route}")
        # Next.js API routes
        m = re.match(r'(?:app|pages)/api/(.+)/route\.[tj]s', p)
        if m:
            actual_routes.add(f"/api/{m.group(1)}")

    # 4. Actual env vars used in code, and the ones an env template declares
    used_env_vars = set()
    for fpath in iter_source_files(root, ENV_SOURCE_EXTS):
        content = read_text(fpath)
        if content is not None:
            used_env_vars |= env_vars_used(content)
    # NUXT_* variables are read by convention, never by name; see nuxt_var_configured.
    nuxt_tokens = set()
    for fpath in iter_source_files(root, ('.ts', '.js', '.mjs')):
        if os.path.basename(fpath).startswith('nuxt.config.'):
            nuxt_tokens |= set(re.findall(r'[A-Za-z_$][\w$]*', read_text(fpath) or ''))
    template_env_vars = set()
    for fpath in iter_source_files(root):
        if ENV_TEMPLATE.search(os.path.basename(fpath)):
            template_env_vars |= env_vars_declared(read_text(fpath) or '')

    # Now cross-check each doc
    all_doc_env_vars = set()
    for doc_name, content in docs.items():
        print(f"\n--- Checking {doc_name} ---")
        doc_issues = []

        # Check: npm/yarn/pnpm commands mentioned that don't exist in scripts
        if pkg_scripts:
            for m in re.finditer(r'(?:npm run|yarn|pnpm(?:\s+run)?)\s+([a-zA-Z0-9:_-]+)', content):
                script = m.group(1)
                if script not in pkg_scripts and script not in ('install', 'init', 'start', 'test', 'build', 'dev', 'ci', 'npx'):
                    doc_issues.append(f"References script '{script}' but package.json has no such script. Available: {', '.join(pkg_scripts.keys()) or 'none'}")

        # Check: file paths mentioned that don't exist
        # Match paths like src/foo/bar.ts, ./config/something.yml, server/api/users.ts
        # Code blocks introduced with "create"/"add"/"example" etc. describe files
        # the reader is meant to create — their paths are illustrative, not claims.
        illustrative_intro = re.compile(r'\b(create|add|generate|example|scaffold|template|new file)\w*\b', re.I)
        code_blocks = []  # (start, end, is_illustrative)
        for cb in re.finditer(r'```.*?```', content, re.S):
            intro = content[max(0, cb.start() - 300):cb.start()]
            code_blocks.append((cb.start(), cb.end(), bool(illustrative_intro.search(intro))))

        placeholder_markers = ('http', 'example', '*', '{', '}', '<', '>', 'your-', 'my-', 'foo', 'placeholder')
        seen_paths = set()
        path_pattern = r'(?:`|"|\'|\s)((?:\./)?(?:[a-zA-Z0-9_-]+/)+[a-zA-Z0-9_.-]+\.[a-zA-Z]{1,5})(?:`|"|\'|\s|$)'
        for m in re.finditer(path_pattern, content):
            mentioned_path = m.group(1).lstrip('./')
            # Skip URLs, placeholders, and glob patterns
            if any(x in mentioned_path.lower() for x in placeholder_markers):
                continue
            if mentioned_path in seen_paths:
                continue
            # Skip paths inside code blocks that were introduced as illustrative
            if any(s <= m.start(1) < e and ill for s, e, ill in code_blocks):
                continue
            if mentioned_path in existing_paths or os.path.exists(os.path.join(root, mentioned_path)):
                continue
            # Only flag when the parent directory actually exists — if the whole
            # tree is absent, the doc is almost certainly showing an example layout.
            parent = str(Path(mentioned_path).parent)
            if parent == '.' or not os.path.isdir(os.path.join(root, parent)):
                continue
            seen_paths.add(mentioned_path)
            doc_issues.append(f"References file '{mentioned_path}' — file not found (directory {parent}/ exists)")

        # Check: tech stack / dependency claims.
        # Exact package-name matching — substring matching ('pg' in name) would
        # match unrelated deps like 'pg-boss'... or worse, anything containing "pg".
        def has_dep(*names):
            wanted = set(names)
            return any(k.lower() in wanted for k in pkg_deps)

        tech_mentions = {
            'typescript': lambda: any(os.path.exists(os.path.join(root, f)) for f in ['tsconfig.json', 'tsconfig.app.json']),
            'tailwind': lambda: 'tailwindcss' in pkg_deps or os.path.exists(os.path.join(root, 'tailwind.config.js')) or os.path.exists(os.path.join(root, 'tailwind.config.ts')),
            'prisma': lambda: 'prisma' in pkg_deps or '@prisma/client' in pkg_deps,
            'drizzle': lambda: 'drizzle-orm' in pkg_deps,
            'docker': lambda: os.path.exists(os.path.join(root, 'Dockerfile')) or os.path.exists(os.path.join(root, 'docker-compose.yml')) or os.path.exists(os.path.join(root, 'docker-compose.yaml')),
            'redis': lambda: has_dep('redis', 'ioredis', '@upstash/redis', 'redis-om', 'connect-redis') or any('redis' in p for p in existing_paths),
            'postgres': lambda: has_dep('pg', 'postgres', 'postgresql', 'pg-promise', 'pg-native', 'slonik', '@vercel/postgres', '@neondatabase/serverless', 'psycopg2', 'psycopg2-binary', 'psycopg', 'asyncpg'),
            'mongodb': lambda: has_dep('mongodb', 'mongoose', '@nestjs/mongoose', 'pymongo', 'motor'),
            'sqlite': lambda: has_dep('sqlite', 'sqlite3', 'better-sqlite3', '@libsql/client', 'aiosqlite'),
        }
        content_lower = content.lower()
        for tech, check_fn in tech_mentions.items():
            # Only flag if doc says "we use X" / "built with X" / "requires X" style language
            usage_patterns = [
                rf'(?:uses?|built with|requires?|powered by|running)\s+{tech}',
                rf'{tech}\s+(?:is |for )',
            ]
            mentioned = any(re.search(p, content_lower) for p in usage_patterns)
            if not mentioned:
                # Also check if it appears in a tech stack list / badges
                mentioned = bool(re.search(rf'[-*]\s*.*{tech}', content_lower))
            if mentioned and not check_fn():
                doc_issues.append(f"Mentions {tech} but no corresponding dependency or config file found")

        # Check: env vars documented but not used (or used but not documented)
        doc_vars = env_vars_documented(content)
        all_doc_env_vars |= doc_vars
        documented_not_used, _ = env_drift(doc_vars, used_env_vars, template_env_vars)
        documented_not_used = [v for v in documented_not_used
                               if not (v.startswith('NUXT_') and nuxt_var_configured(v, nuxt_tokens))]
        for var in documented_not_used[:5]:
            doc_issues.append(f"Documents env var {var} but it's not referenced in code")

        if doc_issues:
            for issue in doc_issues:
                print(f"  [WARN] {issue}")
        else:
            print(f"  [OK] No inconsistencies found between {doc_name} and code")

        issues.extend(doc_issues)

    # A variable is undocumented when *no* doc mentions it. Asking each doc
    # separately repeated the same five names under README, CLAUDE.md and every
    # file in docs/, none of which claims to be the env reference.
    mentioned = env_vars_mentioned(used_env_vars, '\n'.join(docs.values()))
    _, undocumented = env_drift(all_doc_env_vars, used_env_vars,
                                template_env_vars | mentioned)
    if undocumented:
        print("\n--- Env vars read by code, mentioned in no doc or env template ---")
        for var in undocumented[:15]:
            print(f"  [WARN] {var}")
        if len(undocumented) > 15:
            print(f"  ... and {len(undocumented) - 15} more")
        issues.extend(undocumented)

    if not issues:
        print("\n[OK] Docs and code appear to be in sync.")
    else:
        print(f"\n{len(issues)} documentation inconsistencies found.")


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else '.')
