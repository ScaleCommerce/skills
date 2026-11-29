#!/usr/bin/env python3
"""Fixtures for code-review/scripts/find_dupes.py.

Run: python3 tests/test_find_dupes.py

The near pass exists because the exact pass cannot see a copy whose variables
were renamed — and erasing names is also what makes it dangerous. Each noise
case below is output the first version actually produced on a real repo.
"""
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "skills", "code-review", "scripts"))
import find_dupes as fd  # noqa: E402

FAILURES = []


def check(label, got, want):
    if got == want:
        print(f"  ok   {label}: {got}")
    else:
        print(f"  FAIL {label}: got {got}, want {want}")
        FAILURES.append(label)


def run(**sources):
    files = {name.replace("__", "."): text.splitlines() for name, text in sources.items()}
    exact, near = fd.find_duplicates(files)
    return exact, fd.rank_near(near)


def shape(spans):
    return sorted((length, len(locs)) for locs, length, _ in spans)


# 1. The case the near pass is for: one function copied and adapted. Every
#    line differs in a name or a literal, so the exact pass reports nothing.
ORDERS = '''export async function loadOrders(event) {
  const userId = requireUser(event)
  const page = Number(getQuery(event).page ?? 1)
  const rows = await db.select().from(orders).where(eq(orders.userId, userId))
  if (rows.length === 0) {
    throw createError({ statusCode: 404, message: 'no orders' })
  }
  const total = rows.reduce((sum, row) => sum + row.amount, 0)
  return { items: rows.slice((page - 1) * 20, page * 20), total }
}
'''
INVOICES = '''export async function loadInvoices(evt) {
  const ownerId = requireUser(evt)
  const pageNo = Number(getQuery(evt).page ?? 1)
  const found = await db.select().from(invoices).where(eq(invoices.ownerId, ownerId))
  if (found.length === 0) {
    throw createError({ statusCode: 404, message: 'no invoices' })
  }
  const sum = found.reduce((acc, inv) => acc + inv.gross, 0)
  return { items: found.slice((pageNo - 1) * 50, pageNo * 50), sum }
}
'''
print("Renamed copy — invisible to the exact pass, one near span")
exact, near = run(orders__ts=ORDERS, invoices__ts=INVOICES)
check("exact spans", shape(exact), [])
check("near spans (lines, occurrences)", shape(near), [(10, 2)])

# 2. An identical copy belongs to the exact pass alone. Reporting it under both
#    headings would make one finding look like two.
print("\nIdentical copy — exact pass only")
exact, near = run(a__ts=ORDERS, b__ts=ORDERS)
check("exact spans", shape(exact), [(10, 2)])
check("near spans", shape(near), [])

# 3. A copy with one renamed variable in the middle. The exact pass sees only
#    the untouched head; the near pass sees the whole function, and the head
#    must not also be reported as a second, smaller duplicate.
print("\nCopy with one changed line — one span, not a fragment plus a whole")
ONE_CHANGE = ORDERS.replace("const total = rows.reduce", "const grand = rows.reduce") \
                   .replace("page * 20), total }", "page * 20), grand }")
exact, near = run(a__ts=ORDERS, b__ts=ONE_CHANGE)
check("exact spans", shape(exact), [])
check("near spans", shape(near), [(10, 2)])

# 4. Accessors. With names erased every getter/setter pair is the same eight
#    lines: hub-api's entities came back as one "clone" with 99 locations.
ENTITY_A = '''<?php
class Certificate
{
    public function getDomain(): Domain
    {
        return $this->domain;
    }

    public function setDomain(Domain $domain): self
    {
        $this->domain = $domain;
        return $this;
    }

    public function getStatus(): Status
    {
        return $this->status;
    }

    public function setStatus(Status $status): self
    {
        $this->status = $status;
        return $this;
    }
}
'''
ENTITY_B = ENTITY_A.replace("Certificate", "Zone").replace("Domain", "Owner") \
                   .replace("domain", "owner").replace("Status", "Plan").replace("status", "plan")
print("\nGetters and setters — same shape everywhere, nothing to consolidate")
exact, near = run(Certificate__php=ENTITY_A, Zone__php=ENTITY_B)
check("near spans", shape(near), [])

# 5. Repetitive literals. Eight `key: value,` lines normalize to one distinct
#    line, which would make every config object a clone of every other.
CONFIG_A = "export const limits = {\n" + "".join(
    f"  {k}: {v},\n" for k, v in zip("abcdefghij", range(10))) + "}\n"
CONFIG_B = "export const sizes = {\n" + "".join(
    f"  {k}: '{v}px',\n" for k, v in zip("klmnopqrst", range(10))) + "}\n"
print("\nObject literals — repetition is not duplication")
exact, near = run(limits__ts=CONFIG_A, sizes__ts=CONFIG_B)
check("near spans", shape(near), [])

# 6. Keywords survive normalization: a loop and a conditional of the same
#    length and punctuation are different code.
check("keywords kept", fd.normalize_names("if (user.id === 3) return 'x'"),
      "if ($.$ === 0) return S")
check("names erased", fd.normalize_names("total += item.price * 1.19"),
      "$ += $.$ * 0")

# 7. Ranking. Production code is listed before repeated test setup even when
#    the test clone is bigger, and a span that mostly overlaps one already
#    listed is dropped: a chain only merges while its set of locations stays
#    the same, so one physical clone came back as several spans a line apart.
print("\nRanking — production first, shifted restatements dropped")
spans = [
    ((("tests/a.test.ts", 10), ("tests/b.test.ts", 10), ("pkg/x_test.go", 4)), 20, "test"),
    ((("src/a.ts", 5), ("src/b.ts", 40)), 9, "prod"),
    ((("src/a.ts", 6), ("src/b.ts", 41), ("src/c.ts", 7)), 8, "prod shifted by a line"),
]
ranked = fd.rank_near(spans)
check("order", [p for _, _, p in ranked], ["prod shifted by a line", "test"])

print()
if FAILURES:
    print(f"{len(FAILURES)} failing: {', '.join(FAILURES)}")
    sys.exit(1)
print("all duplicate fixtures pass")
