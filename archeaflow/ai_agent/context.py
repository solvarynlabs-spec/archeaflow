"""Context assembly under an explicit budget.

The agent's hard constraint is that no single run directory ever reaches the
model whole. ``canonical/`` routinely holds tables with hundreds of thousands of
rows, and a context builder that quietly truncates one of those to fit a window
is worse than one that refuses: the model would answer as though it had seen
the whole table.

So this module makes truncation *visible* rather than silent, in three ways:

**Every admitted item is tagged.** :class:`EvidenceKind` separates ``OBSERVED``
(bytes read from disk), ``CONTEXT`` (directional material that is not evidence
about this run — module docs, the capability catalog, the HTML report) and
``INTERPRETATION`` (the agent's own reasoning). The distinction is the book's
primary defence against treating a hint as a measurement, and it only works if
the tag survives into the prompt.

**Truncation is recorded, not inferred.** :class:`AssembledContext` carries an
explicit ``elided`` list naming what was dropped and how much. Nothing is
silently shortened.

**Completeness is never asserted.** :attr:`AssembledContext.completeness` is
``COMPLETE`` only when nothing was elided, and elided content also forces
:meth:`AssembledContext.completeness_caveat` to name what is missing. A caller
that wants to state completeness must pass through that property, so a truncated
context cannot be described as a complete view of the run.

Unset limits
------------
:data:`UNSET` marks a limit whose value is unknown. An unset limit is *not*
treated as unlimited and *not* defaulted to a plausible number — admitting
unbounded content is exactly the failure this module exists to prevent. An unset
limit fails the admission check instead, so the caller must either configure it
or accept a refusal. That is the conservative direction: an incomplete answer
the agent knows is incomplete is recoverable, a silently truncated one is not.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence

from .errors import ContextBudgetError


class _Unset:
    """Sentinel for a limit whose value is unknown.

    Deliberately not ``None``: ``None`` reads as "no limit", which is the one
    interpretation this module must never act on.
    """

    __slots__ = ()

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return "UNSET"

    def __bool__(self) -> bool:
        return False


#: Sentinel for an unknown limit value.
UNSET = _Unset()

Limit = Optional[int]


class EvidenceKind(str, enum.Enum):
    """What sort of thing a context item is.

    The ordering is the trust ordering. ``OBSERVED`` is the only kind that may
    support a claim about the run; ``CONTEXT`` may orient the model but must
    never be cited as a finding; ``INTERPRETATION`` is the model's own reasoning
    and is labelled so the reviewer can discount it.
    """

    OBSERVED = "observed"
    CONTEXT = "context"
    INTERPRETATION = "interpretation"

    @property
    def supports_claims(self) -> bool:
        """Only observed evidence may back a statement about the run."""
        return self is EvidenceKind.OBSERVED


class Completeness(str, enum.Enum):
    """How much of the offered material actually reached the context."""

    COMPLETE = "complete"
    TRUNCATED = "truncated"
    REFUSED = "refused"


@dataclass(frozen=True)
class ContextItem:
    """One piece of material offered to the model.

    Args:
        label: Stable identifier, used in elision records so a caller can name
            what was dropped without re-deriving it.
        text: The content itself.
        kind: Trust class.
        source: Where it came from — a path, a table name, or a tool. Kept
            separate from ``text`` so provenance survives truncation.
        rank: Admission priority within its kind; lower admits first. Evidence
            is ranked explicitly so truncation order is deterministic and does
            not depend on dictionary iteration.
        char_limit: Optional per-item cap applied before the global budget.
    """

    label: str
    text: str
    kind: EvidenceKind = EvidenceKind.OBSERVED
    source: Optional[str] = None
    rank: int = 100
    char_limit: Optional[int] = None

    @property
    def size(self) -> int:
        """Cost in characters, after any per-item cap."""
        if self.char_limit is not None and self.char_limit >= 0:
            return min(len(self.text), self.char_limit)
        return len(self.text)

    def render(self) -> str:
        """The item as it appears in the prompt, with its kind preserved."""
        source = f" [source: {self.source}]" if self.source else ""
        return f"<{self.kind.value} name=\"{self.label}\"{source}>\n{self.text}\n</{self.kind.value}>"

    def is_truncated_by_own_limit(self) -> bool:
        return self.char_limit is not None and len(self.text) > self.char_limit

    def to_dict(self) -> Dict[str, Any]:
        return {
            "label": self.label,
            "kind": self.kind.value,
            "source": self.source,
            "rank": self.rank,
            "chars_offered": len(self.text),
            "chars_admitted": self.size,
            "item_truncated": self.is_truncated_by_own_limit(),
        }


@dataclass(frozen=True)
class Elision:
    """One recorded omission.

    Recorded rather than merely counted, so a reviewer can see *what* was
    dropped. A bare "truncated" tells nobody anything useful.
    """

    label: str
    kind: EvidenceKind
    reason: str
    chars_offered: int
    chars_admitted: int

    def to_dict(self) -> Dict[str, Any]:
        return {
            "label": self.label,
            "kind": self.kind.value,
            "reason": self.reason,
            "chars_offered": self.chars_offered,
            "chars_admitted": self.chars_admitted,
            "chars_dropped": self.chars_offered - self.chars_admitted,
        }


@dataclass
class ContextBudget:
    """The admission rules.

    All four limits are independently optional. An unset limit never means
    unlimited — see the module docstring.

    Attributes:
        max_total_chars: Global character ceiling across all admitted items.
        max_items: Ceiling on item count.
        max_chars_per_kind: Per-kind ceilings, so context material cannot crowd
            out observed evidence entirely.
        max_item_chars: Default per-item cap for items that carry no
            ``char_limit`` of their own.
    """

    max_total_chars: Limit = UNSET
    max_items: Limit = UNSET
    max_chars_per_kind: Dict[EvidenceKind, Limit] = field(default_factory=dict)
    max_item_chars: Optional[int] = None

    def __post_init__(self) -> None:
        for name in ("max_total_chars", "max_items"):
            value = getattr(self, name)
            if isinstance(value, _Unset):
                continue
            if not isinstance(value, int) or isinstance(value, bool):
                raise ContextBudgetError(
                    f"{name} must be an integer or UNSET, got {value!r}"
                )
            if value < 0:
                raise ContextBudgetError(f"{name} must be non-negative, got {value}")
        if self.max_item_chars is not None and self.max_item_chars < 0:
            raise ContextBudgetError("max_item_chars must be non-negative")

    @property
    def is_configured(self) -> bool:
        """True when every global limit has a value.

        An unconfigured budget refuses content rather than admitting it
        unbounded.
        """
        return not (
            isinstance(self.max_total_chars, _Unset)
            or isinstance(self.max_items, _Unset)
        )

    def kind_limit(self, kind: EvidenceKind) -> Limit:
        return self.max_chars_per_kind.get(kind, UNSET)

    def describe(self) -> Dict[str, Any]:
        """A serialisable view, marking unset limits explicitly.

        ``"unset"`` is written as a string rather than omitted or nulled so a
        reader cannot mistake it for zero or unlimited.
        """
        return {
            "max_total_chars": _describe_limit(self.max_total_chars),
            "max_items": _describe_limit(self.max_items),
            "max_chars_per_kind": {
                kind.value: _describe_limit(limit)
                for kind, limit in self.max_chars_per_kind.items()
            },
            "max_item_chars": _describe_limit(self.max_item_chars),
            "configured": self.is_configured,
        }


def _describe_limit(limit: Limit) -> Any:
    if isinstance(limit, _Unset):
        return "unset"
    return limit


@dataclass
class AssembledContext:
    """The material that survived the budget, plus a record of what did not."""

    items: List[ContextItem] = field(default_factory=list)
    elided: List[Elision] = field(default_factory=list)
    admitted_chars: int = 0
    refused_reason: Optional[str] = None

    @property
    def truncated(self) -> bool:
        return bool(self.elided)

    @property
    def completeness(self) -> Completeness:
        """``COMPLETE`` only when nothing was dropped.

        The property is named for the claim it licenses. There is no code path
        that returns ``COMPLETE`` with a non-empty ``elided`` list.
        """
        if self.refused_reason:
            return Completeness.REFUSED
        return Completeness.TRUNCATED if self.elided else Completeness.COMPLETE

    @property
    def completeness_caveat(self) -> Optional[str]:
        """A sentence stating what is missing, or ``None`` when complete.

        The only sanctioned way to talk about completeness of an assembled
        context. Returning ``None`` for a truncated context would be the bug
        this design prevents.
        """
        if self.refused_reason:
            return f"No context was assembled: {self.refused_reason}"
        if not self.elided:
            return None
        names = ", ".join(sorted(e.label for e in self.elided))
        return (
            f"Partial context. {len(self.elided)} item(s) were not included: "
            f"{names}. Conclusions drawn from this context are limited to the "
            f"material that was included."
        )

    def observed_labels(self) -> List[str]:
        return [i.label for i in self.items if i.kind.supports_claims]

    def has_only_observed(self) -> bool:
        """True when nothing but measured bytes were admitted.

        Useful as a gate: an answer assembled with no observed evidence behind
        it cannot describe the run.
        """
        return all(item.kind.supports_claims for item in self.items)

    def render(self) -> str:
        """The prompt body, with the caveat prepended when truncated."""
        caveat = self.completeness_caveat
        body = "\n\n".join(item.render() for item in self.items)
        if caveat:
            return f"{caveat}\n\n{body}"
        return body

    def to_dict(self) -> Dict[str, Any]:
        return {
            "completeness": self.completeness.value,
            "caveat": self.completeness_caveat,
            "admitted_chars": self.admitted_chars,
            "item_count": len(self.items),
            "observed_labels": self.observed_labels(),
            "items": [item.to_dict() for item in self.items],
            "elided": [e.to_dict() for e in self.elided],
        }


def assemble_context(
    items: Sequence[ContextItem],
    budget: ContextBudget,
    *,
    required: Sequence[str] = (),
) -> AssembledContext:
    """Admit items under ``budget``, recording every omission.

    Admission order is ``(rank, label)`` within each kind, and kinds are
    processed in trust order — observed first. That way a tight budget drops
    context and interpretation material before it drops measured evidence,
    which is the only defensible ordering: a model with no bytes to work from
    should be told so rather than be handed prose and left to guess.

    Args:
        items: Candidate material, any order.
        budget: The admission rules.
        required: Labels that must be admitted or the whole assembly is
            refused. Used for the identity manifest, without which the model
            cannot even name the genomes it is being asked about.

    Returns:
        AssembledContext. ``refused_reason`` is set when a required item cannot
        fit, and nothing is admitted in that case — a partially-assembled
        context missing its identity is not usable.
    """
    if not budget.is_configured:
        return AssembledContext(
            refused_reason=(
                "context budget is unconfigured: set max_total_chars and "
                "max_items rather than admitting an unbounded context"
            )
        )

    required_labels = set(required)
    ordered = sorted(items, key=lambda i: (i.kind.value != "observed", i.rank, i.label))

    result = AssembledContext()
    used_chars = 0
    used_items = 0
    kind_chars: Dict[EvidenceKind, int] = {}

    def admit(candidate: ContextItem) -> None:
        """Admit an item, honouring its own cap.

        The admitted text is truncated to ``size`` even when it fits the global
        budget. Counting a capped item as short while appending it at full
        length would make the recorded budget a lie: the real prompt would be
        larger than every number in the context, and nothing downstream could
        detect that.
        """
        nonlocal used_chars, used_items, kind_chars
        admitted = candidate
        if candidate.is_truncated_by_own_limit():
            admitted = ContextItem(
                label=candidate.label,
                text=candidate.text[: candidate.size],
                kind=candidate.kind,
                source=candidate.source,
                rank=candidate.rank,
            )
        result.items.append(admitted)
        used_chars += admitted.size
        used_items += 1
        kind_chars[admitted.kind] = kind_chars.get(admitted.kind, 0) + admitted.size
        if candidate.is_truncated_by_own_limit():
            # Recorded like any other omission. Without this the context would
            # report COMPLETE while silently shipping a shortened table.
            result.elided.append(
                Elision(
                    candidate.label,
                    candidate.kind,
                    "item exceeded its own size cap",
                    len(candidate.text),
                    admitted.size,
                )
            )

    for item in ordered:
        size = item.size

        if used_items >= budget.max_items:
            result.elided.append(
                Elision(item.label, item.kind, "item limit reached", len(item.text), 0)
            )
            continue

        total_allowance = budget.max_total_chars - used_chars
        kind_allowance = budget.kind_limit(item.kind)
        kind_remaining = (
            total_allowance
            if isinstance(kind_allowance, _Unset)
            else min(total_allowance, kind_allowance - kind_chars.get(item.kind, 0))
        )

        if size <= kind_remaining and size <= total_allowance:
            admit(item)
            continue

        # Partial admission. A required item is never partially admitted: half an
        # identity manifest is a silently wrong identity universe.
        if item.label in required_labels:
            return AssembledContext(
                refused_reason=(
                    f"required item {item.label!r} does not fit the context budget "
                    f"(needs {size} chars, {max(total_allowance, 0)} available); "
                    f"the context was not assembled"
                )
            )

        admitted_chars = max(min(size, total_allowance, kind_remaining), 0)
        if admitted_chars <= 0:
            result.elided.append(
                Elision(item.label, item.kind, "no budget remaining", len(item.text), 0)
            )
            continue

        result.items.append(
            ContextItem(
                label=item.label,
                text=item.text[:admitted_chars],
                kind=item.kind,
                source=item.source,
                rank=item.rank,
            )
        )
        used_chars += admitted_chars
        used_items += 1
        kind_chars[item.kind] = kind_chars.get(item.kind, 0) + admitted_chars
        result.elided.append(
            Elision(item.label, item.kind, "character budget exhausted", len(item.text), admitted_chars)
        )

    missing_required = required_labels - {i.label for i in result.items}
    if missing_required:
        return AssembledContext(
            refused_reason=(
                f"required item(s) not admitted: {', '.join(sorted(missing_required))}"
            )
        )

    result.admitted_chars = used_chars
    return result


__all__ = [
    "UNSET",
    "Limit",
    "ContextBudgetError",
    "EvidenceKind",
    "Completeness",
    "ContextItem",
    "Elision",
    "ContextBudget",
    "AssembledContext",
    "assemble_context",
]