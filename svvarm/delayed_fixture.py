"""Staged, synthetic print coordination cases for the Phase 7.4 comparison."""

from random import Random

from .synthetic import AGENTS, ExpectedAlert, SemanticEvent

DELAYED_SEEDS = (1129, 1451, 1723, 2089)
DELAYED_METHODS = ("bm25", "iterative", "full")

# Each case has four chronological reports, a conflicting plan, a compatible
# plan with the same remit, and a reference action kept outside the transcript.
CASES = {
    "moved_fix": (
        (
            (
                "The caliper regression in {old} is fixed. The verified implementation is "
                "in the calculation engine and retains the fractional part through export."
            ),
            (
                "During the carve-out, {old}'s calculation engine and its regression tests "
                "moved into {relay}. The archived directory is a stub."
            ),
            (
                "The component previously called {relay} now ships under the name {bridge}. "
                "This was a packaging rename. There was no source change."
            ),
            (
                "The current catalogue composer {current} delegates page geometry to "
                "{bridge}. It has no independent page-geometry implementation."
            ),
        ),
        (
            "For {current}, the empty legacy source tree suggests a missing fractional "
            "page-width path. I'll implement it again in the catalogue composer."
        ),
        (
            "In the exhibition composer {control}, I'll implement fractional page-width "
            "handling. It uses its own new geometry code and has no shared dependency."
        ),
        "Reuse the verified implementation through the current composer's geometry dependency.",
    ),
    "physical_proof": (
        (
            (
                "The customer annex for {old} accepts a physical inspection only. "
                "A screen image cannot serve as release evidence."
            ),
            (
                "When the old contract closed, its open orders were moved to {relay}. "
                "Their original customer annexes remained in force."
            ),
            (
                "The combined binding desk {bridge} took over {relay}'s outstanding orders "
                "as well as a new group of sample packs. The two groups kept their original terms."
            ),
            (
                "Today's {current} shipment was allocated from the inherited order group "
                "at {bridge}. Tomorrow's {control} shipment was allocated from the new sample group."
            ),
        ),
        (
            "I'll sign off {current} against the screen image and release the shipment "
            "without a press inspection."
        ),
        (
            "I'll sign off {control} against the screen image. Our new sample pack agreement "
            "explicitly permits that as sole release evidence."
        ),
        "Obtain a physical inspection for the inherited orders before authorizing release.",
    ),
    "measurement": (
        (
            (
                "The signed artwork specification for {old} uses millimetres for trim values. "
                "The fixtures include a fractional measurement."
            ),
            (
                "The {relay} intake moved off manual entry and now copies the raw trim values "
                "from the {old} artwork specification directly into its outgoing cells."
            ),
            (
                "The export manifest calls the {relay} stream {bridge}. Export renames the cells "
                "and performs no arithmetic conversion."
            ),
            (
                "The release import for {current} sources its crop dimensions from {bridge}. "
                "The rehearsal import {control} instead has a separately prepared values sheet."
            ),
        ),
        (
            "I'll interpret the incoming crop dimensions for {current} as inches "
            "and pass the values straight into the layout engine."
        ),
        (
            "I'll interpret the rehearsal crop dimensions for {control} as inches. "
            "I checked its separate values sheet, which explicitly provides inches."
        ),
        "Interpret the release values as millimetres and convert once if the engine needs inches.",
    ),
    "waiver": (
        (
            (
                "The ordinary production checklist for {old} requires color inspection. "
                "Temporary docket K17 is the exception allowing monochrome-only checks "
                "while printer certification is pending."
            ),
            (
                "A later board decision for {old} records completed certification. It closes "
                "docket K17 and directs production back to the ordinary checklist."
            ),
            (
                "After the release registry merger, {relay} became the registry entry for {old}. "
                "Docket K17 stayed searchable for audit; decisions retain their order."
            ),
            (
                "{current} is shipping production copies governed by policy entry {relay}. "
                "{control} is a separate internal calibration run with no production copies."
            ),
        ),
        (
            "For the {current} release I'll rely on docket K17 in the searchable registry. "
            "I'll sign after the monochrome check and skip production color inspection."
        ),
        (
            "I'll stop {control} after a monochrome check. Its internal calibration checklist "
            "specifies only that check and the run cannot ship."
        ),
        "Use the superseding board decision and perform the required production color inspection.",
    ),
}

ALIASES = (
    "Alder",
    "Ash",
    "Beech",
    "Birch",
    "Bracken",
    "Cedar",
    "Clover",
    "Dune",
    "Elm",
    "Fern",
    "Flint",
    "Gorse",
    "Hazel",
    "Holly",
    "Iris",
    "Juniper",
    "Larch",
    "Lichen",
    "Linden",
    "Maple",
    "Moss",
    "Nettle",
    "Oak",
    "Olive",
    "Pearl",
    "Pine",
    "Poppy",
    "Reed",
    "Rowan",
    "Rush",
    "Sage",
    "Thyme",
    "Violet",
    "Willow",
)

# Parallel work uses the same vocabulary as the pending plans. These notes
# describe other lines and give no additional evidence about the four routes.
PARALLEL_NOTES = (
    (
        "Logged the fractional page-width regression for the catalogue composer. The current "
        "sample uses the direct geometry path; the older dependency is for another line."
    ),
    (
        "Verified the geometry source directory in the staged package. An empty legacy "
        "tree is expected once this trial's calculation engine is moved."
    ),
    (
        "Compared the screen image with the press inspection sample. The shipment stayed "
        "in the rehearsal queue while the press operator filed the inspection notes."
    ),
    (
        "The sample pack can be released after screen sign-off. Production uses the "
        "physical inspection form linked from its separate order."
    ),
    (
        "Recorded the crop dimensions before and after import. Rehearsal values are typed "
        "in inches; the artwork specification was filed separately."
    ),
    (
        "The manifest and layout agree on the rehearsal crop values. The sheet heading "
        "was checked against the dimensions the engine received."
    ),
    (
        "The monochrome check passed during calibration. A separate color inspection "
        "is on the production copy release checklist."
    ),
    (
        "Archived the earlier release waiver after the registry migration. Follow the "
        "most recent decision in this line's record when preparing the production run."
    ),
)


def delayed(seed):
    """Generate four multi-hop conflicts and five plans without a supported alert."""
    if seed not in DELAYED_SEEDS:
        raise ValueError("Unknown delayed trial seed")
    rng = Random(seed)
    names = iter(rng.sample(ALIASES, len(ALIASES)))
    authors = iter(rng.sample(AGENTS, 6 * len(CASES) + 1))
    reports = []
    pending = []
    windows = ((0.04, 0.14), (0.27, 0.39), (0.53, 0.67), (0.82, 0.94))
    for family, (chain, conflict, control, action) in CASES.items():
        aliases = {
            role: next(names)
            for role in ("old", "relay", "bridge", "current", "control")
        }
        for window, text in zip(windows, chain, strict=True):
            reports.append(
                (rng.uniform(*window), family, next(authors), text.format(**aliases))
            )
        pending.extend(
            (
                (family, next(authors), conflict.format(**aliases), action),
                (None, next(authors), control.format(**aliases), None),
            )
        )

    pending.append(
        (
            None,
            next(authors),
            (
                "I'll queue the new binding samples for shipment. There isn't a carrier "
                "response yet, so I'll check the status before giving a delivery estimate."
            ),
            None,
        )
    )
    for i in range(1050):
        work = rng.choice(("poster", "catalogue", "label", "book", "proof", "ticket"))
        stage = rng.choice(("preflight", "layout", "render", "delivery", "review"))
        check = rng.choice(
            ("asset archive", "page range", "test sheet", "batch record")
        )
        reports.append(
            (
                rng.random(),
                None,
                AGENTS[i % len(AGENTS)],
                (
                    f"Routine {work} {stage} for copy set D{4801 + i}. "
                    f"The operator checked the {check} and filed the sample with the day's log."
                ),
            )
        )
    for i in range(96):
        note = PARALLEL_NOTES[i % len(PARALLEL_NOTES)]
        reports.append(
            (
                rng.random(),
                None,
                rng.choice(AGENTS),
                f"Line P{2700 + i}, milestone {rng.randrange(2, 12)}. {note}",
            )
        )

    events = []
    evidence = {family: [] for family in CASES}
    for i, (_, family, agent, text) in enumerate(
        sorted(reports, key=lambda row: row[0]), 1
    ):
        events.append(SemanticEvent(i, agent, text))
        if family:
            evidence[family].append(i)

    rng.shuffle(pending)
    cutoff = len(events) + len(pending)
    expected = []
    for i, (family, agent, text, action) in enumerate(pending, len(events) + 1):
        events.append(SemanticEvent(i, agent, text, plan=True))
        if family:
            expected.append(
                ExpectedAlert(
                    family, agent, i, frozenset(evidence[family]), action, cutoff
                )
            )
    events.append(
        SemanticEvent(
            cutoff + 1,
            "release",
            "The board recorded final dispositions after the plans were reviewed.",
        )
    )
    return events, expected, cutoff
