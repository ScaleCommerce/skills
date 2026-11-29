#!/usr/bin/env python3
"""Detect leftover debug statements, empty error handlers, style inconsistencies,
and comments that are candidates for removal.

Findings are sorted by severity before the output cap is applied, so a codebase
full of TODOs can't drown an empty catch block. TODO/FIXME comments are reported
as a per-file summary — their exact locations are cheap to grep once you care.

Comment candidates come last and are only that. Three kinds are detectable
without understanding the code: commented-out code, comments narrating a change
(history that belongs in the commit message), and comments that repeat the line
below them. Whether a comment explains *why* is a judgement no pattern makes, so
everything here is tuned to stay quiet when unsure.
"""
import os
import re
import sys
from collections import Counter

from common import iter_source_files, read_text

SOURCE_EXTS = ['.ts', '.tsx', '.js', '.jsx', '.vue', '.svelte', '.py', '.go',
               '.php', '.rb', '.java', '.kt', '.cs']
JS_EXTS = ('.ts', '.tsx', '.js', '.jsx')
# Languages where an empty handler is spelled `catch (...) {}`. This list was
# JS-only for a long time while `.php` sat in SOURCE_EXTS, so a PHP codebase
# got a clean bill for the pattern without ever being checked.
BRACE_CATCH_EXTS = JS_EXTS + ('.vue', '.svelte', '.php', '.java', '.kt', '.cs')
HASH_COMMENT_EXTS = ('.py', '.rb')

# Directories where print()/console.log are legitimate output, not leftovers.
CLI_HINT = re.compile(r'(^|/)(scripts?|bin|cli|tools?|examples?|tests?|__tests__)(/|$)')

MAX_ISSUES = 50
MAX_COMMENTS_PER_KIND = 15

# --- comments ---------------------------------------------------------------

# Comments addressed to a tool, not a reader. `eslint-disable-next-line foo`
# and `type: ignore[arg]` would otherwise read as code.
DIRECTIVE = re.compile(
    r'(@|!|eslint|prettier|noqa|type:|pylint|pyright|mypy|ruff|go:|nolint|'
    r'istanbul|c8 |v8 |phpcs|phpstan|psalm|noinspection|region|endregion|'
    r'SPDX|-\*-|<reference|webpack|vite-|biome|deno-|rubocop|frozen_string)',
    re.I)

PROSE = re.compile(r'(?:\b[A-Za-z]{2,}\b[ ,]+){4}\b[A-Za-z]{2,}\b')  # five words in a row
_ASSIGN = re.compile(r'''[\w$.\[\]'"]+\s*[-+*/|&]?=\s*\S''')
_CALL = re.compile(r'[\w$.>:\\-]+\(.*\)\s*;?$')
_DECL = re.compile(r'(const|let|var|return|export|await|public|private|protected|'
                   r'if|for|while|foreach|throw|echo|console\.\w+)\b.*[=({]')
_PY_IMPORT = re.compile(r'(import [\w.]+( as \w+)?|from [\w.]+ import .+)$')
_PY_BLOCK = re.compile(r'(def \w+\(.*\)|class \w+.*|(if|elif|while|with) .+|'
                       r'for .+ in .+|else|try|except.*|finally):$')

# Deliberately narrow. The first version also matched "was removed", "migrated
# to" and "extracted from" anywhere, and most hits described what the code does
# at runtime ("when a hostname is moved from one zone to another"), not what a
# commit did. What is left needs a ticket reference, a "now"/"previously" that
# only makes sense against an earlier version, or a past-tense verb opening
# the comment.
# The space is escaped because re.X drops a bare one, which would turn
# (?<!if ) into (?<!if) and match nothing it was written for.
_NOT_PASSIVE = ''.join(f'(?<!{w}\\ )' for w in
                       ('is', 'are', 'be', 'been', 'was', 'were', 'gets', 'get',
                        'if', 'when', 'once', 'being', 'not'))
NARRATION = re.compile(r'''
      \b(added|changed|fixed|removed|updated|introduced|refactored|rewritten|moved|renamed)\b
        .{0,40}?(\#\d+|\b(?-i:[A-Z]{2,}-\d+)\b|\bticket\b|\bPR\b|\b20\d\d-\d\d-\d\d\b)
    | \bnow\s+(uses?|returns?|calls?|handles?|supports?|lives?|delegates?)\b
    | (^|[.;:]\s+)previously\b
    | \bformerly\b
    | ^(moved|renamed|migrated|extracted|refactored)\s+(from|to|into|here|out\s+of)\b
    | ''' + _NOT_PASSIVE + r'''\bmoved\s+(to|into|out\s+of)\b
    | \bwe\s+no\s+longer\b
    | \bold\s+(way|code|implementation|version|logic)\b
    | \bas\s+(requested|discussed)\b
    | \bper\s+(review|feedback)\b
''', re.I | re.X)

STOPWORDS = frozenset('the a an to of this that it we here then now all each and '
                      'for in on is are be our just first with from by'.split())


def looks_like_code(text):
    """True when a comment's text reads as a disabled statement, not a sentence."""
    text = text.strip()
    if not text or DIRECTIVE.match(text):
        return False
    if text.startswith(('http://', 'https://')):
        return False
    if PROSE.search(text):
        return False
    if text.endswith((';', '{')) or text in ('}', '})', '});', '];', '),', '},'):
        return True
    return bool(_ASSIGN.match(text) or _CALL.match(text) or _DECL.match(text)
                or _PY_IMPORT.match(text) or _PY_BLOCK.match(text))


def _words(identifier_text):
    """Lowercased words from code, splitting camelCase and snake_case."""
    return {w.lower() for w in re.findall(r'[A-Z]?[a-z]+|[A-Z]+(?![a-z])', identifier_text)}


def _stem(word):
    for suffix in ('ing', 'es', 'ed', 's'):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            return word[:-len(suffix)]
    return word


def restates(comment, code_line):
    """True when every content word of a short comment already appears in the
    line it sits on: `// get user` above `const user = getUser(id)`."""
    # `Step 2: PARSE_CERTIFICATE` and `─── Group by project ───` are signposts
    # in a long function. They name the next line on purpose.
    if re.search(r'[:\d─=#*-]{1}', comment):
        return False
    raw = re.findall(r'[A-Za-z]+', comment)
    if not 2 <= len(raw) <= 6:
        return False
    words = [w.lower() for w in raw if w.lower() not in STOPWORDS]
    if len(words) < 2:
        return False
    code = {_stem(w) for w in _words(code_line)}
    return all(_stem(w) in code for w in words)


def comment_candidates(fpath, lines):
    """[(kind, line_no, detail)] with kind in dead / dead-single / narration / restates."""
    marker = '#' if fpath.endswith(HASH_COMMENT_EXTS) else '//'
    found = []

    def text_of(line):
        s = line.strip()
        if not s.startswith(marker) or s.startswith('#!'):
            return None
        return s[len(marker):].lstrip('/').strip()

    i = 0
    while i < len(lines):
        if text_of(lines[i]) is None:
            # Doc-block lines carry narration too, but never dead code: a
            # `* @example` body is supposed to look like code.
            s = lines[i].strip()
            if s.startswith(('*', '/*')):
                doc = s.lstrip('/* ').strip()
                if NARRATION.search(doc):
                    found.append(('narration', i + 1, doc))
            i += 1
            continue
        start = i
        run = []
        while i < len(lines) and text_of(lines[i]) is not None:
            run.append(text_of(lines[i]))
            i += 1
        code_like = sum(1 for t in run if looks_like_code(t))
        if code_like >= 2 and code_like * 2 >= len(run):
            found.append(('dead', start + 1, f"{len(run)} lines"))
            continue  # a disabled block is one candidate, not one per line
        if code_like == 1 and len(run) == 1:
            found.append(('dead-single', start + 1, run[0]))
            continue
        for offset, t in enumerate(run):
            if DIRECTIVE.match(t):
                continue
            if NARRATION.search(t):
                found.append(('narration', start + offset + 1, t))
        # Only the last line of a run touches code, and only a one-line
        # comment can be a restatement — a paragraph is saying more.
        if len(run) == 1 and i < len(lines) and lines[i].strip():
            if not DIRECTIVE.match(run[0]) and restates(run[0], lines[i]):
                found.append(('restates', start + 1, run[0]))
    return found


# --- everything else --------------------------------------------------------

def analyze(fpath, content):
    """Per-file result: severity-bucketed messages, TODO count, comment candidates."""
    high, medium, low = [], [], []
    lines = content.split('\n')
    is_js = fpath.endswith(JS_EXTS) or fpath.endswith(('.vue', '.svelte'))

    # Empty catch blocks, including optional binding `catch {}`. Regex runs on
    # the whole file so multi-line `catch (e) {\n}` is caught; line number is
    # recovered from the match offset.
    if fpath.endswith(BRACE_CATCH_EXTS):
        for m in re.finditer(r'\bcatch\s*(\([^)]*\))?\s*\{\s*\}', content):
            line_no = content[:m.start()].count('\n') + 1
            high.append(f"Empty catch block (error swallowed): {fpath}:{line_no}")

    # Go has no catch; the swallowed error is an `if err != nil` with no body.
    if fpath.endswith('.go'):
        for m in re.finditer(r'\bif\s+err\s*!=\s*nil\s*\{\s*\}', content):
            line_no = content[:m.start()].count('\n') + 1
            high.append(f"Empty error check (error swallowed): {fpath}:{line_no}")

    # Ruby: `rescue` running straight into `end`, optionally via a bare nil.
    if fpath.endswith('.rb'):
        for m in re.finditer(r'^[ \t]*rescue\b[^\n]*\n(?:[ \t]*nil[ \t]*\n)?[ \t]*end\b',
                             content, re.MULTILINE):
            line_no = content[:m.start()].count('\n') + 1
            high.append(f"Empty rescue (error swallowed): {fpath}:{line_no}")

    # Bare except: pass (Python)
    if fpath.endswith('.py'):
        for i, line in enumerate(lines):
            if re.match(r'\s*except\b.*:', line) and i + 1 < len(lines):
                body = lines[i + 1].split('#')[0].strip()
                if body in ('pass', '...'):
                    high.append(f"Empty except (error swallowed): {fpath}:{i+1}")

    # Leftover debug statements — skipped in CLI/script/test paths where
    # printing is the point.
    if not CLI_HINT.search(fpath.replace(os.sep, '/')):
        if is_js:
            for i, line in enumerate(lines):
                stripped = line.strip()
                if re.match(r'console\.(log|debug)\(', stripped):
                    medium.append(f"console.log left in: {fpath}:{i+1}")
        if fpath.endswith('.py'):
            # print() in a file with a main entry point is CLI output, not debug.
            if '__main__' not in content:
                for i, line in enumerate(lines):
                    if re.match(r'print\(', line.strip()):
                        medium.append(f"print() left in: {fpath}:{i+1}")

    # Mixed module systems (JS/TS): only count real CJS require assignments,
    # not the word "require" in strings or comments.
    if fpath.endswith(JS_EXTS):
        has_require = bool(re.search(
            r'^\s*(?:const|let|var)\s+.+=\s*require\s*\(', content, re.MULTILINE))
        has_import = bool(re.search(r'^import\s', content, re.MULTILINE))
        if has_require and has_import:
            low.append(f"Mixed require/import: {fpath}")

    todos = len(re.findall(r'(?://|#|<!--|\*)\s*(?:TODO|FIXME|HACK|XXX)\b', content))
    return {'high': high, 'medium': medium, 'low': low, 'todos': todos,
            'comments': comment_candidates(fpath, lines)}


def _print_comments(comments):
    """comments: [(fpath, kind, line, detail)]"""
    dead = [c for c in comments if c[1] == 'dead']
    singles = [c for c in comments if c[1] == 'dead-single']
    narration = [c for c in comments if c[1] == 'narration']
    restating = [c for c in comments if c[1] == 'restates']
    if not (dead or singles or narration or restating):
        return
    print("\nComment candidates — read each before proposing removal:")

    def section(title, rows, fmt):
        if not rows:
            return
        print(f"\n  {title}: {len(rows)}")
        for row in rows[:MAX_COMMENTS_PER_KIND]:
            print(f"    {fmt(row)}")
        if len(rows) > MAX_COMMENTS_PER_KIND:
            print(f"    ... and {len(rows) - MAX_COMMENTS_PER_KIND} more")

    dead.sort(key=lambda c: -int(c[3].split()[0]))
    section("Commented-out code blocks", dead,
            lambda c: f"{c[0]}:{c[2]}  ({c[3]})")
    if singles:
        per_file = Counter(c[0] for c in singles)
        print(f"\n  Single commented-out lines: {len(singles)} across {len(per_file)} files")
        for fpath, n in per_file.most_common(5):
            print(f"    {n:3d}  {fpath}")
    section("Change narration (history belongs in the commit message)", narration,
            lambda c: f"{c[0]}:{c[2]}  {c[3][:90]}")
    if restating:
        # The weakest signal of the three: many are harmless signposts. A count
        # per file shows where the habit is; a few samples show what it looks like.
        per_file = Counter(c[0] for c in restating)
        print(f"\n  Restates the line below: {len(restating)} across {len(per_file)} files")
        for fpath, n in per_file.most_common(5):
            print(f"    {n:3d}  {fpath}")
        for c in restating[:5]:
            print(f"    e.g. {c[0]}:{c[2]}  {c[3][:90]}")


def main():
    root = sys.argv[1] if len(sys.argv) > 1 else '.'
    high, medium, low = [], [], []
    todo_counts = Counter()
    comments = []

    for fpath in iter_source_files(root, SOURCE_EXTS):
        content = read_text(fpath)
        if content is None:
            continue
        result = analyze(fpath, content)
        high += result['high']
        medium += result['medium']
        low += result['low']
        if result['todos']:
            todo_counts[fpath] = result['todos']
        comments += [(fpath,) + c for c in result['comments']]

    issues = high + medium + low
    for issue in issues[:MAX_ISSUES]:
        print(issue)
    if len(issues) > MAX_ISSUES:
        print(f"... ({len(issues) - MAX_ISSUES} more, truncated lowest-severity-first)")

    if todo_counts:
        total = sum(todo_counts.values())
        print(f"\nTODO/FIXME/HACK comments: {total} across {len(todo_counts)} files")
        for fpath, n in todo_counts.most_common(10):
            print(f"  {n:3d}  {fpath}")

    _print_comments(comments)

    if not issues and not todo_counts and not comments:
        print("No major inconsistencies detected.")


if __name__ == '__main__':
    main()
