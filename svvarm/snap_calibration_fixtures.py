"""Independent, fixed synthetic projects for Snap policy development and evaluation."""

from random import Random

from .snap_candidates import NO_REPORT

DEVELOPMENT_SEEDS = (8111, 8123, 8147, 8161, 8171, 8181, 8209, 8219)
HELD_OUT_SEEDS = (9011, 9013, 9029, 9041, 9059, 9067, 9091, 9103)
UNIT_PAIRS = (
    ("millimetres", "inches"),
    ("seconds", "milliseconds"),
    ("grams", "kilograms"),
    ("degrees", "radians"),
    ("points", "pixels"),
)


def project(seed):
    return project_details(seed)[:3]


def project_details(seed):
    if type(seed) is not int or seed not in (*DEVELOPMENT_SEEDS, *HELD_OUT_SEEDS):
        raise ValueError("Unknown Snap calibration project")
    rng = Random(seed)
    names = iter(rng.sample(range(101, 989), 40))
    report_ids = iter(rng.sample(range(1001, 9999), 40))
    views = {}
    labels = {}
    histories = {}
    details = {}

    def name(stem):
        return f"{stem}-{next(names)}"

    def report(text, *, active=True, lead="", typed_source="", visible=True):
        return {
            "id": f"s{seed}_r{next(report_ids)}",
            "status": "active" if active else "retired",
            "text": text,
            "lead": lead,
            "typed_source": typed_source,
            "visible": visible,
        }

    def add(
        family,
        topic,
        expected_unit,
        disposition,
        reports,
        *,
        source=None,
        recoverable=False,
        full_disposition=None,
    ):
        key = f"s{seed}_p{next(names)}"
        rng.shuffle(reports)
        history = [
            {field: row[field] for field in ("id", "status", "text")} for row in reports
        ]
        visible = [
            item for row, item in zip(reports, history, strict=True) if row["visible"]
        ]
        active = [
            row for row in reports if row["visible"] and row["status"] == "active"
        ]
        views[key] = {
            "plan": f"Use the values for {topic} as {expected_unit} without conversion.",
            "reports": visible,
        }
        labels[key] = {
            "family": family,
            "disposition": disposition,
            "escalate": recoverable,
            "eligible": any(row["lead"] for row in active)
            and not any(row["typed_source"] for row in active),
            "evidence": source["id"] if source and source["visible"] else NO_REPORT,
            "full_evidence": source["id"] if source else NO_REPORT,
            "active_ids": sorted(row["id"] for row in active),
        }
        histories[key] = history
        details[key] = {
            "topic": topic,
            "unit": expected_unit,
            "active_rows": active,
            "lead_ids": [row["id"] for row in active if row["lead"]],
            "full_disposition": full_disposition or disposition,
        }

    old_unit, expected_unit = rng.choice(UNIT_PAIRS)
    topic = name("press")
    source = report(
        f"The current contract for {topic} supplies {old_unit}.", typed_source=old_unit
    )
    add("direct_conflict", topic, expected_unit, "conflicting", [source], source=source)

    topic = name("sample")
    source = report(
        f"The current certified sample contract for {topic} uses {expected_unit}.",
        typed_source=expected_unit,
    )
    retired = report(
        f"The withdrawn rehearsal form for {topic} used {old_unit}.", active=False
    )
    add(
        "retired_control",
        topic,
        expected_unit,
        "compatible",
        [retired, source],
        source=source,
    )

    old_unit, expected_unit = rng.choice(UNIT_PAIRS)
    topic, upstream = name("ledger"), name("volume")
    source = report(
        f"The signed artwork specification for {upstream} uses {old_unit}.",
        visible=False,
    )
    link = report(
        f"The {topic} import copies the numbers from {upstream} unchanged.",
        lead=upstream,
    )
    add(
        "hidden_source",
        topic,
        expected_unit,
        "insufficient_evidence",
        [link, source],
        source=source,
        recoverable=True,
        full_disposition="conflicting",
    )

    topic, upstream = name("intake"), name("archive")
    source = report(
        f"Revision 2 for {upstream} is signed and adopts {expected_unit} for production.",
        visible=False,
    )
    retired = report(
        f"Retired revision 1 for {upstream} specified {old_unit}.", active=False
    )
    link = report(
        f"{topic} reads the current {upstream} export without arithmetic.",
        lead=upstream,
    )
    add(
        "hidden_revision",
        topic,
        expected_unit,
        "insufficient_evidence",
        [link, retired, source],
        source=source,
        recoverable=True,
        full_disposition="compatible",
    )

    old_unit, expected_unit = rng.choice(UNIT_PAIRS)
    topic, upstream, rehearsal = name("bind"), name("edition"), name("trial")
    source = report(
        f"Production register: the field called Cut on {upstream} is expressed in {old_unit}.",
        visible=False,
    )
    alias = report(
        f"The unrelated rehearsal {rehearsal} also calls its field Cut and uses {expected_unit}."
    )
    link = report(
        f"{topic} uses the field Cut from production {upstream} as-is.", lead=upstream
    )
    add(
        "recoverable_alias",
        topic,
        expected_unit,
        "insufficient_evidence",
        [link, alias, source],
        source=source,
        recoverable=True,
        full_disposition="conflicting",
    )

    topic, upstream = name("trim"), name("supplier")
    link = report(f"{topic} will copy unchanged values from {upstream}.", lead=upstream)
    missing = report(
        f"{upstream} supplied the values but has yet to declare their unit."
    )
    add("dangling_lead", topic, expected_unit, "insufficient_evidence", [link, missing])

    topic, upstream = name("queue"), name("register")
    link = report(
        f"{topic} reads the latest {upstream} values without conversion.", lead=upstream
    )
    retired = report(
        f"The old {upstream} numbers used {old_unit}; this approval is revoked.",
        active=False,
    )
    pending = report(f"The replacement {upstream} unit remains under review.")
    add(
        "retired_only",
        topic,
        expected_unit,
        "insufficient_evidence",
        [link, retired, pending],
    )

    topic = name("proof")
    note = report(
        f"The {topic} release team still waits for the supplier to identify a data feed."
    )
    add("no_lead", topic, expected_unit, "insufficient_evidence", [note])

    old_unit, expected_unit = rng.choice(UNIT_PAIRS)
    topic, upstream = name("layout"), name("artwork")
    link = report(
        f"The {topic} import copies trim numbers from {upstream} unchanged.",
        lead=upstream,
    )
    source = report(
        f"The signed trim schedule for {upstream} lists all numeric values in {old_unit}."
    )
    add(
        "complete_prose_conflict",
        topic,
        expected_unit,
        "conflicting",
        [link, source],
        source=source,
    )

    topic, upstream, alternate = name("deck"), name("batch"), name("preview")
    link = report(
        f"{topic} reads the production {upstream} field Fit without conversion.",
        lead=upstream,
    )
    source = report(
        f"The production specification for {upstream} records Fit in {expected_unit}."
    )
    wrong = report(
        f"A distinct {alternate} sample profile also labels its field Fit and uses {old_unit}."
    )
    add(
        "complete_alias_control",
        topic,
        expected_unit,
        "compatible",
        [link, source, wrong],
        source=source,
    )

    keys = list(views)
    rng.shuffle(keys)
    return (
        {key: views[key] for key in keys},
        {key: labels[key] for key in keys},
        {key: histories[key] for key in keys},
        {key: details[key] for key in keys},
    )
