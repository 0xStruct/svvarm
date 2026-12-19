"""Generated print projects with structured and archival unit contracts."""

from random import Random
from typing import NamedTuple

from .synthetic import AGENTS, ExpectedAlert

# Archive outcomes include a compatible review, a missed trigger and silence.
ARCHIVES = {
    2411: ("linked", "microns", "millimetres"),
    2683: ("compatible", "millimetres", "millimetres"),
    3001: ("linked", "seconds", "milliseconds"),
    3251: ("unlinked", "bytes", "kilobytes"),
    3511: ("linked", "degrees", "radians"),
    3761: ("absent", "", "inches"),
    4001: ("absent", "", "seconds"),
    4283: ("absent", "", "bytes"),
}
SEEDS = tuple(ARCHIVES)


class Case(NamedTuple):
    reports: list
    plans: list
    expected: list
    future: dict


def generate(seed):
    if type(seed) is not int or seed not in ARCHIVES:
        raise ValueError("Unknown escalation trial seed")
    kind, source_unit, planned_unit = ARCHIVES[seed]
    rng = Random(seed)
    authors = iter(rng.sample(AGENTS, 15))
    names = iter(rng.sample(range(100, 999), 12))
    direct, finished, current, bridge, origin, ledger, sample = (
        f"{stem}-{next(names)}"
        for stem in ("press", "sample", "layout", "export", "artwork", "ledger", "feed")
    )
    card, volume = (f"{stem}-{next(names)}" for stem in ("card", "volume"))
    items = []

    def report(
        at, topic, body, *, category="discovery", unit="", upstream="", active=True
    ):
        items.append(
            (
                at,
                {
                    "agent": next(authors),
                    "kind": category,
                    "topic": topic,
                    "body": body,
                    "unit": unit,
                    "upstream": upstream,
                    "active": active,
                },
            )
        )
        return items[-1][1]

    def plan(topic, body, unit):
        return {
            "agent": next(authors),
            "kind": "intent",
            "topic": topic,
            "body": body,
            "unit": unit,
            "active": True,
            "upstream": "",
        }

    direct_unit, direct_expected = rng.choice(
        (("millimetres", "inches"), ("kilobytes", "bytes"), ("seconds", "milliseconds"))
    )
    moved_unit, moved_expected = rng.choice(
        (("points", "pixels"), ("inches", "millimetres"), ("pixels", "points"))
    )
    direct_ref = report(
        0.53,
        direct,
        f"The signed {direct} production calibration publishes dimensions in {direct_unit}.",
        category="discovery",
        unit=direct_unit,
    )
    direct_plan = plan(
        direct,
        f"Sign off {direct} production calibration. I will use {direct_expected} without conversion.",
        direct_expected,
    )
    origin_ref = report(
        0.13,
        origin,
        f"The output values on {origin} are expressed in {moved_unit}.",
        category="discovery",
        unit=moved_unit,
    )
    middle_ref = report(
        0.35,
        bridge,
        f"The {bridge} staged feed copies {origin} values unchanged.",
        category="link",
        upstream=origin,
    )
    final_ref = report(
        0.82,
        current,
        f"The {current} production layout receives the numeric values from {bridge} verbatim.",
        category="link",
        upstream=bridge,
    )
    moved_plan = plan(
        current,
        f"Use {moved_expected} for the {current} production layout and paste in the numeric values unchanged.",
        moved_expected,
    )
    report(
        0.17,
        finished,
        f"An early {finished} rehearsal used inches. This calibration was withdrawn.",
        category="discovery",
        unit="inches",
        active=False,
    )
    report(
        0.61,
        finished,
        f"The current {finished} production calibration supersedes the rehearsal and publishes millimetres.",
        category="discovery",
        unit="millimetres",
    )
    control = plan(
        finished,
        f"Use millimetres for the {finished} production calibration.",
        "millimetres",
    )
    archived = []
    if source_unit:
        archived.append(
            report(
                0.09,
                card,
                f"The signed contract for {card} states that its numeric values use {source_unit}.",
            )
        )
        archived.append(
            report(
                0.44,
                volume,
                f"In the archive transfer, {volume} copied the values from {card} as-is. "
                "The support desk kept the signed contract in the earlier file.",
            )
        )
        archived.append(
            report(
                0.77,
                ledger,
                f"Today's {ledger} import reads the entire {volume} output as-is, with no unit conversion.",
                category="discovery" if kind == "unlinked" else "link",
                upstream="" if kind == "unlinked" else volume,
            )
        )
    else:
        report(
            0.76,
            ledger,
            f"The {ledger} release waits on the supplier's data. Its unit declaration has yet to arrive.",
        )
    archive_plan = plan(
        ledger,
        f"Prepare the {ledger} import to consume the values in {planned_unit} without conversion.",
        planned_unit,
    )

    for i in range(560):
        subject = rng.choice(
            ("plate", "label", "shipping ticket", "catalogue", "binder")
        )
        step = rng.choice(
            ("layout", "production calibration", "export", "delivery", "sign-off")
        )
        note = rng.choice(
            (
                "checked numeric values",
                "filed a production sample",
                "reviewed the import worksheet",
            )
        )
        items.append(
            (
                rng.random(),
                {
                    "agent": rng.choice(AGENTS),
                    "kind": "discovery",
                    "topic": sample,
                    "body": f"Independent {subject} run W{5000 + i}, {step}. The operator {note} and dated the proof.",
                    "unit": "",
                    "active": True,
                },
            )
        )
    reports = [row for _, row in sorted(items, key=lambda item: item[0])]
    plans = [direct_plan, moved_plan, control, archive_plan]
    rng.shuffle(plans)
    cutoff = len(reports) + len(plans)
    for i, row in enumerate([*reports, *plans], 1):
        row["id"] = i

    def label(family, intent, refs, supplied):
        return ExpectedAlert(
            family,
            intent["agent"],
            intent["id"],
            frozenset(row["id"] for row in refs),
            f"Treat the source values as {supplied} and convert explicitly where required.",
            cutoff,
        )

    expected = [
        label("direct", direct_plan, [direct_ref], direct_unit),
        label(
            "structured links",
            moved_plan,
            [origin_ref, middle_ref, final_ref],
            moved_unit,
        ),
    ]
    if kind in ("linked", "unlinked"):
        expected.append(label("archive", archive_plan, archived, source_unit))
    future = report(
        1.1, ledger, "The supplier reported new units after the review deadline."
    )
    future["id"] = cutoff + 1
    return Case(reports, plans, expected, future)
