#!/usr/bin/env python3
"""Find duplicate code blocks across source files.

Hashes whitespace-normalized sliding windows, then merges runs of consecutive
matching windows into maximal spans so one 50-line copy-paste is reported as a
single block instead of ~46 overlapping ones.

Two passes. The exact pass matches identical text. The near pass replaces every
identifier and literal with a placeholder first, so a copy whose variables were
renamed still matches — the copy-paste-and-adapt case, which is where the
consolidation candidates are and which the exact pass cannot see. Because
placeholders make unrelated code look alike, the near pass needs a longer and
more varied window before it reports anything.
"""
import hashlib
import re
import sys
from collections import defaultdict

from common import is_test_path, iter_source_files, read_text

SOURCE_EXTS = ['.ts', '.tsx', '.js', '.jsx', '.vue', '.svelte', '.py', '.go',
               '.rs', '.php', '.rb', '.java', '.kt', '.cs']

MIN_LINES = 5
NEAR_MIN_LINES = 8
# A near window must contain this many *different* normalized lines. Without it
# every object literal (`$: $,` eight times) and every import list is a clone
# of every other one.
NEAR_MIN_DISTINCT = 6
# ...and this many of them must say something. With names erased, every
# getter/setter pair is the same eight lines (hub-api: one "clone" with 99
# locations), and there is nothing to consolidate in `return $this->x;`.
NEAR_MIN_SUBSTANTIVE = 4
SUBSTANTIVE_TOKENS = 4
MAX_GROUPS = 15
MAX_NEAR_GROUPS = 15
MAX_LOCATIONS_PER_GROUP = 10

# Lines that duplicate legitimately: imports, license headers, comments.
BOILERPLATE = re.compile(
    r'^(import\s|from\s.+\simport\s|export\s+[{*]|const\s.+=\s*require\(|'
    r'use\s|#include|package\s|//|#|\*|/\*)'
)

# Words that carry structure. Everything else that looks like a name becomes a
# placeholder in the near pass, so `total += item.price` and `sum += row.cost`
# compare equal while `if` and `for` never do.
KEYWORDS = frozenset("""
    if else elif for foreach while do switch case default break continue return
    function def class interface struct enum type const let var new delete try
    catch except finally throw raise import from export async await yield in of
    is not and or lambda with as pass match fn func go defer range public
    private protected static abstract final extends implements namespace use
    echo print null nil None true false True False this self super void
""".split())

_TOKEN = re.compile(
    r'''"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`'''  # string literal
    r'''|\d[\w.]*'''                                               # number
    r'''|[A-Za-z_$][\w$]*'''                                       # name
)


_WORD = re.compile(r'[A-Za-z$]\w*|\b0\b')

def normalize_names(line):
    """Replace identifiers and literals with placeholders; keep keywords."""
    def sub(m):
        tok = m.group(0)
        if tok[0] in '"\'`':
            return 'S'
        if tok[0].isdigit():
            return '0'
        return tok if tok in KEYWORDS else '$'
    return _TOKEN.sub(sub, line)


def read_sources(root):
    files = {}
    for fpath in iter_source_files(root, SOURCE_EXTS):
        content = read_text(fpath)
        if content is not None:
            files[fpath] = content.splitlines()
    return files


def collect_windows(files, min_lines=MIN_LINES, near=False):
    blocks = defaultdict(list)
    for fpath, lines in files.items():
        stripped = [l.strip() for l in lines]
        keyed = [normalize_names(l) for l in stripped] if near else stripped
        for i in range(len(lines) - min_lines + 1):
            window = stripped[i:i + min_lines]
            meaningful = [l for l in window if l]
            # Blank lines are dropped in normalization, so windows that are
            # mostly blank hash equal to their own neighbours — require the
            # window to be nearly full to avoid self-matches.
            if len(meaningful) < min_lines - 1:
                continue
            # Skip windows that are mostly imports/comments/license noise —
            # those duplicate by design and drown real copy-paste.
            if sum(1 for l in meaningful if BOILERPLATE.match(l)) > len(meaningful) // 2:
                continue
            key_lines = [k for k in keyed[i:i + min_lines] if k]
            if near:
                distinct = set(key_lines)
                if len(distinct) < NEAR_MIN_DISTINCT:
                    continue
                if sum(1 for k in distinct
                       if len(_WORD.findall(k)) >= SUBSTANTIVE_TOKENS) < NEAR_MIN_SUBSTANTIVE:
                    continue
            normalized = ''.join(key_lines)
            if len(normalized) < 40:
                continue
            h = hashlib.md5(normalized.encode()).hexdigest()
            blocks[h].append((fpath, i + 1, '\n'.join(window)[:200]))
    return blocks


def merge_spans(blocks, min_lines=MIN_LINES):
    """Collapse chains of overlapping duplicate windows into maximal spans.

    Window at lines N..N+4 and window at N+1..N+5 belong to the same physical
    duplicate; we only report the head of each chain, extended to full length.
    """
    dupes = {}
    for h, v in blocks.items():
        # Drop locations overlapping an earlier one in the same file — those
        # are the same physical lines matching themselves, not a duplicate.
        kept = []
        for f, l, preview in sorted(v):
            if any(f == kf and abs(l - kl) < min_lines for kf, kl, _ in kept):
                continue
            kept.append((f, l, preview))
        if len(kept) > 1:
            dupes[h] = kept
    by_locations = {tuple(sorted((f, l) for f, l, _ in v)): h
                    for h, v in dupes.items()}

    spans = []
    for locs, h in by_locations.items():
        predecessor = tuple(sorted((f, l - 1) for f, l in locs))
        if predecessor in by_locations:
            continue  # covered by an earlier window in the same chain
        length = min_lines
        cursor = locs
        while True:
            successor = tuple(sorted((f, l + 1) for f, l in cursor))
            if successor not in by_locations:
                break
            length += 1
            cursor = successor
        spans.append((locs, length, dupes[h][0][2]))
    return spans


def _raw(files, fpath, line, length):
    return [l.strip() for l in files[fpath][line - 1:line - 1 + length] if l.strip()]


def find_duplicates(files):
    """(exact_spans, near_spans). A near span is one the exact pass could not
    have reported in full: the same shape with different names or literals."""
    exact = merge_spans(collect_windows(files))
    near_all = merge_spans(
        collect_windows(files, NEAR_MIN_LINES, near=True), NEAR_MIN_LINES)

    near = []
    for locs, length, preview in near_all:
        texts = {tuple(_raw(files, f, l, length)) for f, l in locs}
        if len(texts) > 1:  # identical text is the exact pass's job
            near.append((locs, length, preview))

    def inside_near(locs, length):
        """True when a near span already covers this exact span everywhere —
        the exact one is then a fragment of the same copy, not a second find."""
        for nlocs, nlength, _ in near:
            if all(any(f == nf and nl <= l and l + length <= nl + nlength
                       for nf, nl in nlocs) for f, l in locs):
                return True
        return False

    exact = [s for s in exact if not inside_near(s[0], s[1])]
    return exact, near


def rank_near(spans):
    """Order near spans for reporting and drop the ones that restate another.

    Production code first: repeated test setup is real but is the least
    surprising duplication in any repo. Then, because a chain only merges
    while its *set* of locations stays the same, one physical clone surfaces
    as several spans shifted by a line with slightly different members — keep
    the best and drop any span that mostly overlaps one already kept.
    """
    spans = sorted(spans, key=lambda s: (all(is_test_path(f) for f, _ in s[0]),
                                         -(len(s[0]) * s[1])))
    kept, taken = [], defaultdict(list)  # file -> [(start, end)]
    for locs, length, preview in spans:
        hits = sum(1 for f, l in locs
                   if any(l < e and a < l + length for a, e in taken[f]))
        if hits * 2 >= len(locs):
            continue
        kept.append((locs, length, preview))
        for f, l in locs:
            taken[f].append((l, l + length))
    return kept


def _print_spans(spans, label, cap):
    for locs, length, preview in spans[:cap]:
        print(f"\n--- {label}: {length} lines, {len(locs)} occurrences ---")
        for fpath, line in locs[:MAX_LOCATIONS_PER_GROUP]:
            print(f"  {fpath}:{line}")
        if len(locs) > MAX_LOCATIONS_PER_GROUP:
            print(f"  ... and {len(locs) - MAX_LOCATIONS_PER_GROUP} more locations")
        print(f"  Preview: {preview[:150]}")
    if len(spans) > cap:
        print(f"\n({len(spans) - cap} smaller {label.lower()}s not shown)")


def main():
    root = sys.argv[1] if len(sys.argv) > 1 else '.'
    exact, near = find_duplicates(read_sources(root))

    if not exact and not near:
        print("No significant duplicate blocks found.")
        return

    exact.sort(key=lambda s: -(len(s[0]) * s[1]))  # occurrences x length
    _print_spans(exact, "Duplicate block", MAX_GROUPS)
    near = rank_near(near)
    if near:
        print("\n=== Near-duplicates: same shape, different names or literals ===")
        print("Candidates for one shared function. Read both before proposing a merge:")
        print("code that looks alike but changes for different reasons should stay apart.")
        _print_spans(near, "Near-duplicate block", MAX_NEAR_GROUPS)


if __name__ == '__main__':
    main()
