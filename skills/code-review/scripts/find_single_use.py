#!/usr/bin/env python3
"""Find machinery that may be more than its job needs.

Three questions that reading one file at a time cannot answer, because each
answer is a count across the whole repo:

  1. Which interfaces and abstract classes have exactly one implementation?
  2. Which exported names does nothing else reference — or only tests?
  3. Which functions only hand their own parameters to another function?

Everything printed is a candidate, never a finding. An interface with one
implementation may be a plugin boundary; an unreferenced export may be called
by a framework that finds it by convention; a pass-through may be a deliberate
seam. The script counts. Deciding is the reviewer's job.

Names are matched as whole words anywhere in the repo, with no import
resolution. That errs toward silence: a name that also appears in an unrelated
file counts as referenced. Go is left out of the export check on purpose — its
exports are per package, and `staticcheck`/`unused` already answer this.
Rust is included even though rustc warns about dead private code: it says
nothing about `pub` items, which is where an unused API surface collects.
Env vars read but never documented are `check_docs.py`'s job, not this one's.
"""
import os
import re
import sys
from collections import Counter, defaultdict

from common import is_test_path, iter_source_files, read_text

SOURCE_EXTS = ('.ts', '.tsx', '.js', '.jsx', '.mjs', '.vue', '.svelte', '.py',
               '.php', '.java', '.kt', '.cs', '.rs')
# Files that can reference a name without declaring any: templates and the
# config a framework wires services from.
REFERENCE_EXTS = SOURCE_EXTS + ('.html', '.twig', '.yaml', '.yml', '.json', '.xml',
                                '.toml', '.neon', '.go', '.rb', '.c', '.cc', '.cpp', '.h')
JS_EXTS = ('.ts', '.tsx', '.js', '.jsx', '.mjs', '.vue', '.svelte')

MAX_PER_SECTION = 25

MODIFIERS = (r'(?:(?:public|private|protected|internal|final|abstract|readonly|'
             r'sealed|open|data|static|export|default|declare)\s+)*')
# Header runs to the opening brace so a wrapped `implements A,\n    B` is seen.
CLASS_RE = re.compile(
    r'^[ \t]*(' + MODIFIERS + r')(class|interface|enum|trait|record)\s+(\w+)([^{;]*)\{',
    re.MULTILINE)
PY_CLASS_RE = re.compile(r'^class\s+(\w+)\s*(?:\(([^)]*)\))?\s*:', re.MULTILINE)
ANON_IMPL_RE = re.compile(r'new\s+class\b[^{]*?\bimplements\s+([\w\\,\s]+)')
PY_ABSTRACT = re.compile(r'\b(ABC|ABCMeta|Protocol)\b')

JS_EXPORT_RE = re.compile(
    r'^export\s+(?:declare\s+)?(?:async\s+)?'
    r'(?:function\*?|class|const|let|var|type|interface|enum)\s+([A-Za-z_$][\w$]*)',
    re.MULTILINE)
# Rust: a trait, the types that implement it, and every `pub` item. The first
# version skipped `.rs` entirely, so on a Rust repo it printed "No single-use
# candidates found" — which read as a clean result for a check that never ran.
RS_TRAIT_RE = re.compile(r'^[ \t]*(?:pub(?:\([^)]*\))?\s+)?(?:unsafe\s+)?trait\s+(\w+)',
                         re.MULTILINE)
RS_IMPL_RE = re.compile(
    r'^[ \t]*(?:unsafe\s+)?impl(?:\s*<[^>]*>)?\s+(?:[\w:]+::)?(\w+)(?:<[^>{]*>)?\s+for\s+'
    r'(?:[\w:]+::)?(\w+)', re.MULTILINE)
RS_PUB_RE = re.compile(
    r'^[ \t]*pub(?:\([^)]*\))?\s+(?:(?:async|unsafe|const|extern\s+"[^"]*")\s+)*'
    r'(?:fn|struct|enum|trait|type|const|static)\s+([A-Za-z_]\w*)', re.MULTILINE)
# Attributes that hand the item to something other than Rust callers: FFI
# exports, test and bench harnesses, macro-registered commands and routes.
RS_WIRED_ATTR = re.compile(r'#\[(no_mangle|export_name|test|bench|tokio::|wasm_bindgen|'
                           r'tauri::|get|post|put|delete|patch|route|proc_macro|pyfunction|'
                           r'pymethods|pyclass|napi|uniffi)')

PY_DEF_RE = re.compile(r'^(?:async\s+)?(?:def|class)\s+([A-Za-z]\w*)', re.MULTILINE)

# Names a framework calls by convention. Nothing imports them and they are
# anything but dead.
CONVENTION_NAMES = frozenset('''
    GET POST PUT PATCH DELETE HEAD OPTIONS default metadata generateMetadata
    generateStaticParams generateViewport viewport loader action meta links
    headers config handler getServerSideProps getStaticProps getStaticPaths
    revalidate dynamic runtime middleware up down setup teardown main handle
    ErrorBoundary clientLoader clientAction shouldRevalidate
'''.split())
# Paths a framework loads by location: file-based routes, plugins, migrations,
# and the classes Symfony/Laravel discover by directory.
CONVENTION_PATH = re.compile(
    r'(^|/)(pages|routes?|api|middleware|plugins|migrations?|seeders?|stories|'
    r'Controllers?|Commands?|EventListeners?|EventSubscribers?|Listeners?|'
    r'MessageHandlers?|DataFixtures|Twig|Providers?|Jobs|Console|Factories)(/|$)'
    r'|\.(config|stories|d)\.[a-z]+$|(^|/)(page|layout|route|loading|error|'
    r'not-found|template|index|conftest|settings|manage|wsgi|asgi|setup|__init__)\.[a-z]+$')

TOKEN_RE = re.compile(r'[A-Za-z_$][\w$]*')


def short(name):
    """`\\App\\Mail\\Sender<T>` -> `Sender`."""
    name = re.sub(r'<.*', '', name.strip())
    return re.split(r'[\\.]', name)[-1].strip()


def _names(text):
    return [short(n) for n in re.split(r',', text) if short(n).isidentifier()]


def _strip_groups(text):
    """Remove (...) and <...> groups, innermost first: constructor arguments
    and generics contain the commas and colons we are about to split on."""
    prev = None
    while prev != text:
        prev = text
        text = re.sub(r'\([^()]*\)|<[^<>]*>', '', text)
    return text


def parents_of(kind, header, ext):
    """Supertype names from a class header, by the language's own spelling."""
    header = ' '.join(header.split())
    if ext in ('.kt', '.cs'):
        flat = _strip_groups(header)
        if ':' not in flat:
            return []
        return _names(flat.split(':', 1)[1].split(' where ')[0])
    found = []
    for keyword in ('extends', 'implements'):
        m = re.search(r'\b' + keyword + r'\s+(.+?)(?=\bextends\b|\bimplements\b|$)', header)
        if m:
            found += _names(_strip_groups(m.group(1)))
    return found


def collect_types(files):
    """abstract: {name: (path, line)} for interfaces/abstract classes.
    children: {parent: [(child, path, child_is_abstract)]}."""
    abstract, children = {}, defaultdict(list)
    declared = Counter()
    for path, text in files.items():
        ext = os.path.splitext(path)[1]
        if ext not in SOURCE_EXTS:
            continue
        if ext == '.py':
            for m in PY_CLASS_RE.finditer(text):
                name, bases = m.group(1), m.group(2) or ''
                line = text[:m.start()].count('\n') + 1
                is_abs = bool(PY_ABSTRACT.search(bases))
                declared[name] += 1
                if is_abs:
                    abstract[name] = (path, line)
                for base in _names(_strip_groups(bases.split('metaclass')[0])):
                    if not PY_ABSTRACT.fullmatch(base):
                        children[base].append((name, path, is_abs))
            continue
        if ext == '.rs':
            for m in RS_TRAIT_RE.finditer(text):
                declared[m.group(1)] += 1
                abstract[m.group(1)] = (path, text[:m.start()].count('\n') + 1)
            for m in RS_IMPL_RE.finditer(text):
                children[m.group(1)].append((m.group(2), path, False))
            continue
        for m in CLASS_RE.finditer(text):
            mods, kind, name, header = m.groups()
            line = text[:m.start()].count('\n') + 1
            is_abs = kind == 'interface' or 'abstract' in mods
            declared[name] += 1
            if is_abs:
                abstract[name] = (path, line)
            for parent in parents_of(kind, header, ext):
                children[parent].append((name, path, is_abs))
        for m in ANON_IMPL_RE.finditer(text):
            for parent in _names(m.group(1)):
                children[parent].append(('(anonymous class)', path, False))
    # Two types sharing a short name cannot be told apart without resolving
    # namespaces, so neither is reported.
    abstract = {n: loc for n, loc in abstract.items() if declared[n] == 1}
    return abstract, children


def single_implementations(files):
    """[(name, path, line, implementer, implementer_path, test_doubles)]"""
    abstract, children = collect_types(files)
    out = []
    for name, (path, line) in abstract.items():
        if is_test_path(path):
            continue
        kids = children.get(name, [])
        # An abstract child means the real implementations hang one level
        # down, and counting only this level would under-report them.
        if any(is_abs for _, _, is_abs in kids):
            continue
        real = [(k, p) for k, p, _ in kids if not is_test_path(p)]
        doubles = len(kids) - len(real)
        if len(real) == 1:
            out.append((name, path, line, real[0][0], real[0][1], doubles))
    return sorted(out, key=lambda r: (r[1], r[2]))


def collect_exports(files):
    """[(name, path, line, kind)] — names another file could reference."""
    out = []
    for path, text in files.items():
        ext = os.path.splitext(path)[1]
        norm = path.replace(os.sep, '/')
        if ext not in SOURCE_EXTS or is_test_path(path) or CONVENTION_PATH.search(norm):
            continue
        if ext in JS_EXTS:
            for m in JS_EXPORT_RE.finditer(text):
                out.append((m.group(1), path, text[:m.start()].count('\n') + 1, 'export'))
        elif ext == '.py':
            lines = text.split('\n')
            for m in PY_DEF_RE.finditer(text):
                line = text[:m.start()].count('\n') + 1
                name = m.group(1)
                # A decorator registers the function somewhere (a route, a
                # fixture, a CLI command); nothing needs to name it after that.
                if line >= 2 and lines[line - 2].lstrip().startswith('@'):
                    continue
                if name.startswith('test') or re.search(
                        r'__all__\s*=[^\]]*["\']' + name + r'["\']', text):
                    continue
                out.append((name, path, line, 'def'))
        elif ext == '.rs':
            lines = text.split('\n')
            for m in RS_PUB_RE.finditer(text):
                line = text[:m.start()].count('\n') + 1
                before = lines[line - 2].strip() if line >= 2 else ''
                if RS_WIRED_ATTR.match(before) or m.group(1) == 'main':
                    continue
                out.append((m.group(1), path, line, 'export'))
        elif ext == '.php':
            for m in CLASS_RE.finditer(text):
                mods, kind, name, header = m.groups()
                if kind == 'interface' or parents_of(kind, header, ext):
                    continue  # reached through its supertype, not its name
                line = text[:m.start()].count('\n') + 1
                before = text[:m.start()].rstrip().split('\n')[-1].strip()
                if before.startswith('#[') or before.endswith('*/') and '@' in \
                        text[max(0, m.start() - 600):m.start()]:
                    continue  # attribute or annotation: wired by the framework
                out.append((name, path, line, 'class'))
    return [e for e in out if e[0] not in CONVENTION_NAMES and not e[0].startswith('_')]


def unreferenced_exports(files):
    """[(label, name, path, line)] with label in dead / own-file / tests-only."""
    exports = collect_exports(files)
    wanted = {e[0] for e in exports}
    uses = defaultdict(Counter)  # name -> {path: occurrences}
    for path, text in files.items():
        for tok in TOKEN_RE.findall(text):
            if tok in wanted:
                uses[tok][path] += 1
    out = []
    for name, path, line, kind in exports:
        elsewhere = [p for p in uses[name] if p != path]
        if any(not is_test_path(p) for p in elsewhere):
            continue
        used_here = uses[name][path] > 1
        if elsewhere and not used_here:
            out.append(('tests-only', name, path, line))
        elif elsewhere:
            # Used where it is defined and exercised by tests: ordinary
            # production code. This repo's own scripts were listed as
            # "referenced only by tests" until this branch existed.
            continue
        elif used_here:
            # Used where it is defined. For JS that is an export nobody needs;
            # for Python and PHP there is no export keyword to drop, so it is
            # simply a private helper and not worth a line.
            if kind == 'export':
                out.append(('own-file', name, path, line))
        else:
            out.append(('dead', name, path, line))
    order = {'dead': 0, 'tests-only': 1, 'own-file': 2}
    return sorted(out, key=lambda r: (order[r[0]], r[2], r[3]))


# --- pass-through wrappers --------------------------------------------------

_CALLEE = r'(?:await\s+)?((?:new\s+)?[\w$.>:\\-]+)\s*\(([^()]*)\)'
PASS_BLOCK = re.compile(
    r'^[ \t]*(?:export\s+)?(?:(?:public|private|protected|static|async|final)\s+)*'
    r'function\s+(\w+)\s*\(([^()]*)\)[^{;]*\{\s*'
    r'(?:return\s+)?' + _CALLEE + r'\s*;?\s*\}', re.MULTILINE)
PASS_ARROW = re.compile(
    r'^[ \t]*(?:export\s+)?const\s+(\w+)\s*=\s*(?:async\s+)?\(([^()]*)\)\s*(?::[^=]+)?=>\s*'
    + _CALLEE + r'\s*;?[ \t]*$', re.MULTILINE)
# Rust: the body is one expression, usually without `return` or a semicolon.
PASS_RS = re.compile(
    r'^[ \t]*(?:pub(?:\([^)]*\))?\s+)?(?:(?:async|unsafe|const)\s+)*fn\s+(\w+)\s*'
    r'(?:<[^>{]*>)?\s*\(([^()]*)\)[^{;]*\{\s*(?:return\s+)?' + _CALLEE + r'\s*;?\s*\}',
    re.MULTILINE)
PASS_PY = re.compile(
    r'^[ \t]*(?:async\s+)?def\s+(\w+)\s*\(([^()]*)\)[^:\n]*:\s*\n'
    r'[ \t]+return\s+' + _CALLEE + r'[ \t]*\n(?![ \t]+\S)', re.MULTILINE)


BUILTIN_CALLS = frozenset('''
    has includes add delete get set push pop test match isArray indexOf
    startsWith endsWith contains getElementById querySelector querySelectorAll
    parse stringify keys values entries from of isinstance len str int float
    bool list dict in_array isset count array_key_exists is_array strlen
    append remove current value call apply bind
'''.split())


def _split_args(text):
    parts, depth, cur = [], 0, ''
    for ch in text:
        if ch in '([{<':
            depth += 1
        elif ch in ')]}>':
            depth -= 1
        if ch == ',' and depth == 0:
            parts.append(cur)
            cur = ''
        else:
            cur += ch
    if cur.strip():
        parts.append(cur)
    return [p.strip() for p in parts]


def _param_name(param):
    """Bare name from `Type $a = null`, `a: T = 1`, `readonly a?: T`, `*a`."""
    param = param.split('=')[0].strip()
    php = re.findall(r'\$(\w+)', param)
    if php:
        return php[-1]
    param = param.split(':')[0].strip().rstrip('?')
    return param.split()[-1].lstrip('*.&') if param else ''


def pass_throughs(files):
    """[(name, path, line, callee)] — body forwards the parameters unchanged."""
    out = []
    for path, text in files.items():
        ext = os.path.splitext(path)[1]
        if ext not in SOURCE_EXTS or is_test_path(path):
            continue
        patterns = ((PASS_PY,) if ext == '.py' else (PASS_RS,) if ext == '.rs'
                    else (PASS_BLOCK, PASS_ARROW))
        for pattern in patterns:
            for m in pattern.finditer(text):
                name, params, callee, args = m.groups()
                names = [_param_name(p) for p in _split_args(params)]
                names = [n for n in names if n not in ('self', 'cls')]
                passed = [a.lstrip('$*.&') for a in _split_args(args)]
                # No parameters means a getter or a factory, which is a
                # different thing; reordered or computed arguments mean the
                # wrapper adapts something and is doing a job.
                if not names or names != passed:
                    continue
                # `isKnown(x) => KNOWN.has(x)` gives a builtin call a name that
                # says what it means. That is the wrapper earning its keep.
                if re.split(r'[.>:\\-]+', callee)[-1] in BUILTIN_CALLS:
                    continue
                if short(callee.replace('->', '.').replace('::', '.')) == name \
                        and re.match(r'(super|parent)\b', callee):
                    callee += '  (override that only calls its parent)'
                out.append((name, path, text[:m.start()].count('\n') + 1, callee))
    return sorted(out, key=lambda r: (r[1], r[2]))


def read_repo(root):
    files = {}
    for path in iter_source_files(root, REFERENCE_EXTS):
        text = read_text(path)
        if text is not None:
            files[path] = text
    return files


def _section(title, why, rows, fmt):
    if not rows:
        return
    print(f"\n=== {title}: {len(rows)} ===")
    print(why)
    for row in rows[:MAX_PER_SECTION]:
        print(f"  {fmt(row)}")
    if len(rows) > MAX_PER_SECTION:
        print(f"  ... and {len(rows) - MAX_PER_SECTION} more")


def main():
    root = sys.argv[1] if len(sys.argv) > 1 else '.'
    files = read_repo(root)
    rel = lambda p: os.path.relpath(p, root)

    single = single_implementations(files)
    unref = unreferenced_exports(files)
    passes = pass_throughs(files)

    if not (single or unref or passes):
        print("No single-use candidates found.")
        return

    print("Candidates, not findings. Read each one, and its history, before reporting.")
    _section(
        "Abstractions with one implementation",
        "Worth it for a plugin boundary or a test double; otherwise the indirection buys nothing yet.",
        single,
        lambda r: f"{rel(r[1])}:{r[2]}  {r[0]}  <-  {r[3]} ({rel(r[4])})"
                  + (f"  [+{r[5]} in tests]" if r[5] else ""))
    labels = {'dead': 'no references at all', 'tests-only': 'referenced only by tests',
              'own-file': 'exported, used only in its own file'}
    _section(
        "Exports nothing else uses",
        "Matched by name across the repo; code reached by reflection, routing or DI config can look unused.",
        unref,
        lambda r: f"{rel(r[2])}:{r[3]}  {r[1]}  ({labels[r[0]]})")
    if len(unref) > MAX_PER_SECTION:
        counts = Counter(r[0] for r in unref)
        print("  by kind: " + ", ".join(f"{counts[k]} {labels[k]}" for k in labels if counts[k]))
    _section(
        "Pass-through wrappers",
        "The body forwards its own parameters and nothing else. A seam is fine; a second name for the same call is not.",
        passes,
        lambda r: f"{rel(r[1])}:{r[2]}  {r[0]}()  ->  {r[3]}")


if __name__ == '__main__':
    main()
