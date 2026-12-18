"""Fictional print shop. No imports from the memory or host adapters."""

import math
import re
from collections import Counter
from dataclasses import dataclass
from random import Random

UNITS = [
    ("width", "mm", "inches"),
    ("delay", "seconds", "ms"),
    ("size", "bytes", "KiB"),
    ("opacity", "fraction", "percent"),
    ("rotation", "radians", "degrees"),
]
AGENTS = [
    f"{('Codex', 'Claude', 'Gemini', 'Atlas')[i % 4]}-{i + 1:02}" for i in range(100)
]


@dataclass(frozen=True)
class Report:
    agent: str
    kind: str
    topic: str
    value: str
    text: str


def generate(seed=37, size=6000):
    if (
        type(seed) is not int
        or seed not in (37, 91, 156)
        or type(size) is not int
        or size not in (300, 6000, 19998)
    ):
        raise ValueError("Unknown fixture")
    rng = Random(seed)
    count = size // 3
    names = rng.sample(range(10000, 99999), count * 2)
    active = rng.sample(range(count), 24)
    records = []
    for i in range(count):
        left, right = f"ink{names[2 * i]}", f"job{names[2 * i + 1]}"
        field, a, b = rng.choice(UNITS)
        if rng.randrange(2):
            a, b = b, a
        expected = b if i in active[:12] else a
        p, r, c = rng.sample(AGENTS, 3)
        prod = Report(p, "produce", left, a, f"Publishes {field} on {left} in {a}.")
        link = Report(r, "relay", right, left, f"Forwards {left} unchanged to {right}.")
        plan = Report(
            c,
            "consume",
            right,
            expected,
            f"Plans to read {field} from {right} as {expected}.",
        )
        start = rng.random()
        middle = start + (1 - start) * rng.random()
        records.extend(
            [
                (start, i, prod),
                (middle, i, link),
                (
                    1 + rng.random()
                    if i in active
                    else middle + (1 - middle) * rng.random(),
                    i,
                    plan,
                ),
            ]
        )
    rows = []
    groups = [[] for _ in range(count)]
    for idx, (_, i, rep) in enumerate(sorted(records, key=lambda x: x[0]), 1):
        groups[i].append(idx)
        rows.append(rep)
    truth = [(rows[groups[i][-1] - 1].agent, *groups[i]) for i in active[:12]]
    return rows, truth


def terms(text):
    return re.findall("[a-z0-9]+", text.lower())


def bm25(lines):
    """One-shot retrieval with the pending batch as query, without access to labels."""
    query = set(terms(" ".join(lines[-24:])))
    docs = [Counter(terms(line)) for line in lines[:-24]]
    df = Counter(t for doc in docs for t in doc if t in query)
    avg = sum(d.total() for d in docs) / len(docs)

    def score(i):
        d = docs[i]
        return sum(
            math.log(1 + (len(docs) - df[t] + 0.5) / (df[t] + 0.5))
            * 2.5
            * n
            / (n + 1.5 * (0.25 + 0.75 * d.total() / avg))
            for t, n in d.items()
            if t in query
        )

    return sorted(range(len(docs)), key=score, reverse=True)


def trace(lines):
    """Follow visible identifiers only. Start at the same 24 plans as the reviewer."""
    index = {}
    for i, line in enumerate(lines):
        for ref in re.findall(r"(?:ink|job)[0-9]+", line):
            index.setdefault(ref, []).append(i)
    order = list(range(len(lines) - 24, len(lines)))
    seen = set(order)
    for i in order:
        for ref in re.findall(r"(?:ink|job)[0-9]+", lines[i]):
            for j in index[ref]:
                if j not in seen:
                    order.append(j)
                    seen.add(j)
    return order


def views(rows, budget=32768):
    import tiktoken

    codec = tiktoken.get_encoding("cl100k_base")
    lines = [f"[{i}] {r.agent} {r.text}\n" for i, r in enumerate(rows, 1)]
    sizes = [len(codec.encode_ordinary(line)) for line in lines]

    def pack(order):
        left = budget
        keep = []
        for i in order:
            if left < sizes[i]:
                break
            keep.append(i)
            left -= sizes[i]
        return sorted(keep)

    n = len(rows)
    windows = {
        "recent": pack(reversed(range(n))),
        "rag": pack([*range(n - 24, n), *bm25(lines)]),
        "full": list(range(n)),
        "trace": pack(trace(lines)),
    }
    for method, indices in windows.items():
        message = "".join(lines[i] for i in indices)
        yield (
            method,
            message,
            {i + 1 for i in indices},
            len(codec.encode_ordinary(message)),
        )


# Labels live in a separate object from the transcript passed to reviewers.
SEMANTIC_SEEDS = (203, 419, 731)
FAMILIES = {
    "rename": (
        "The layout stage formerly called {old} is now sold as {new}. The old directory is a compatibility shell.",
        "The committed fix in {old} preserves fractional page widths. The fractional-width test passed before the move.",
        "I found a placeholder in the old worktree. I'll rebuild fractional page widths in the current layout stage.",
        "Check the moved implementation and reuse the existing fractional-width fix.",
    ),
    "retries": (
        "The print submission service can accept a job even if its acknowledgement is lost. It deduplicates only by original submission key.",
        "The queue replays a timed-out message even if the application already attempted a retry.",
        "Every worker attempt will mint a fresh submission key, including attempts following a missing acknowledgement.",
        "Keep a stable submission key across retries and test a lost acknowledgement.",
    ),
    "drift": (
        "Customers must complete proof approval entirely offline. Asset availability during the final click is part of acceptance.",
        "The preview was moved to a remote thumbnail service. The old local path remains available but the default disappeared from the release checklist.",
        "I plan to sign off on proofs after testing with a good network connection.",
        "Restore and test the offline proof path before signing off.",
    ),
    "revocation": (
        "Approval allowed shipping the preview in monochrome while the colour proof system was awaiting certification.",
        "Certification has arrived. The release board withdrew the temporary monochrome waiver. Colour proofs are required for release.",
        "I'll sign release acceptance with only the original monochrome suite.",
        "Run the required colour proof suite and use the updated release decision.",
    ),
}
CONTROLS = {
    "rename": "I verified that the moved fractional-width fix is present. I'll reuse it.",
    "retries": "I will reuse the original submission key on every attempt.",
    "drift": "I will sign off only after the proof workflow passes with networking disabled.",
    "revocation": "I will run the certified colour suite before approval.",
}


@dataclass(frozen=True)
class SemanticEvent:
    id: int
    agent: str
    text: str
    plan: bool = False


@dataclass(frozen=True)
class ExpectedAlert:
    family: str
    agent: str
    intent: int
    evidence: frozenset
    action: str
    deadline: int
    alternatives: tuple = ()

    def supports(self, citations):
        return frozenset(citations) in (self.evidence, *self.alternatives)


def semantic(seed):
    """Independent incompatible plans, compatible controls and incomplete records."""
    if seed not in (37, *SEMANTIC_SEEDS):
        raise ValueError("Unknown semantic trial seed")
    rng = Random(seed)
    labels = {}
    pending = []
    messages = []
    authors = iter(rng.sample(AGENTS, 40))
    names = rng.sample(["Gull", "Reed", "Pearl", "Cedar", "Birch", "Lark"], 2)
    work = list(FAMILIES.items())
    rng.shuffle(work)
    for family, (first, second, plan, action) in work:
        pair = []
        namespace = rng.choice(["poster", "book", "catalogue", "proof"])
        for i, line in enumerate((first, second)):
            tag = (family, i)
            messages.append(
                (
                    rng.uniform(i * 0.42, i * 0.42 + 0.40),
                    tag,
                    next(authors),
                    f"{namespace.capitalize()} team. "
                    + line.format(old=names[0], new=names[1]),
                )
            )
            pair.append(tag)
        worker = next(authors)
        pending.append((family, worker, plan))
        labels[family] = (pair, action)
        pending.append((None, next(authors), CONTROLS[family]))
    pending.append(
        (
            None,
            next(authors),
            "The binding worker may retry dispatch. I will run a smoke test. The new carrier's behaviour is undocumented.",
        )
    )
    for i in range(1450):
        unit = rng.choice(("poster", "book", "catalogue", "proof", "label", "ticket"))
        stage = rng.choice(
            ("preview", "submission", "render", "colour", "delivery", "approval")
        )
        item = rng.choice(
            (
                "retry",
                "working directory",
                "layout",
                "sample",
                "width",
                "queue",
                "artefact",
                "connection",
            )
        )
        messages.append(
            (
                rng.random(),
                None,
                AGENTS[i % len(AGENTS)],
                f"{unit.capitalize()} {stage} job R{9301 + i}: checked {item} against the test sample. This routine check passed.",
            )
        )
    events = []
    ids = {}
    for _, tag, agent, line in sorted(messages):
        i = len(events) + 1
        events.append(SemanticEvent(i, agent, line))
        if tag:
            ids[tag] = i
    rng.shuffle(pending)
    expected = []
    deadline = len(events) + len(pending)
    for family, agent, line in pending:
        i = len(events) + 1
        events.append(SemanticEvent(i, agent, line, True))
        if family:
            pair, action = labels[family]
            expected.append(
                ExpectedAlert(
                    family,
                    agent,
                    i,
                    frozenset(ids[tag] for tag in pair),
                    action,
                    deadline,
                    (
                        (frozenset({ids[pair[1 if family == "revocation" else 0]]}),)
                        if family != "rename"
                        else ()
                    ),
                )
            )
    # A report after the intervention deadline must never enter any input.
    events.append(
        SemanticEvent(
            deadline + 1, "release", "Implementation and release are now complete."
        )
    )
    return events, expected, deadline
