"""Prompt template generation for adversarial design review sessions."""

from __future__ import annotations


def build_reviewer_prompt(
    round_num: int,
    focus_items: list[str],
    handover_path: str | None,
    convergence_override_ids: list[str] | None = None,
    source_dirs: list[str] | None = None,
    workspace_root: str = "",
    spec_path: str = "",
    mode: str = "spec-review",
    depth: str | None = None,
    degree: str | None = None,
    maturity_stage: str = "pre-release",
) -> str:
    resolved_degree = degree or depth
    if mode == "pre-review":
        return _build_pre_review_reviewer_prompt(
            round_num, focus_items, handover_path, convergence_override_ids,
            source_dirs, workspace_root, spec_path,
        )
    if mode == "coherence":
        return _build_typed_reviewer_prompt(
            "coherence", round_num, focus_items, handover_path,
            convergence_override_ids, source_dirs, workspace_root,
            spec_path, resolved_degree, maturity_stage,
        )
    if mode == "structure":
        return _build_typed_reviewer_prompt(
            "structure", round_num, focus_items, handover_path,
            convergence_override_ids, source_dirs, workspace_root,
            spec_path, resolved_degree, maturity_stage,
        )
    if mode == "robustness":
        return _build_typed_reviewer_prompt(
            "robustness", round_num, focus_items, handover_path,
            convergence_override_ids, source_dirs, workspace_root,
            spec_path, resolved_degree, maturity_stage,
        )
    if mode == "crosscutting":
        return _build_typed_reviewer_prompt(
            "crosscutting", round_num, focus_items, handover_path,
            convergence_override_ids, source_dirs, workspace_root,
            spec_path, resolved_degree, maturity_stage,
        )
    if mode == "decision":
        return _build_decision_review_reviewer_prompt(
            round_num, focus_items, handover_path, convergence_override_ids,
            source_dirs, workspace_root, spec_path, maturity_stage,
        )
    if mode == "code-review":
        return _build_code_review_reviewer_prompt(
            round_num, focus_items, handover_path, convergence_override_ids,
            source_dirs, workspace_root, spec_path,
            maturity_stage=maturity_stage,
        )
    if mode == "final-review":
        return _build_final_review_reviewer_prompt(
            round_num, focus_items, handover_path,
            convergence_override_ids, source_dirs,
            workspace_root, spec_path, depth,
            maturity_stage=maturity_stage)
    ws = workspace_root
    parts: list[str] = []

    parts.append("ultrathink")
    parts.append("")
    parts.append(f"This is round {round_num} of an adversarial design review.")
    parts.append("")
    parts.append(f"Read the current spec at {spec_path or ws + '/spec.md'}.")
    if round_num > 1:
        parts.append(f"Read the tracker at {ws}/tracker.md for issue status and focus items.")
    parts.append("")
    if source_dirs:
        parts.append("Project directories (full read access):")
        for sd in source_dirs:
            parts.append(f"  - {sd}")
        parts.append("")
    parts.append(
        f"Write your review to {ws}/responses/reviewer-{round_num}.md following the structured "
        "output format described in the review context appended to your system prompt."
    )
    parts.append("")
    parts.append("Do NOT update the spec. Do NOT implement anything. Review only.")

    if handover_path:
        parts.append("")
        parts.append(
            f"Read the prior reviewer's handover at {ws}/{handover_path} for accumulated "
            f"insights from previous rounds."
        )

    if round_num >= 2:
        parts.append("")
        parts.append(
            "CALIBRATION: Apply the same severity threshold you would if seeing this "
            "spec for the first time. Do not assume remaining issues are marginal. "
            "Look for issues you may have missed in earlier rounds — different angles, "
            "interactions between components, failure modes under edge conditions."
        )
        parts.append("")
        parts.append(
            "Do NOT approve prematurely. A thorough review typically takes 3-5 rounds. "
            "If you have not found new issues or deeply contested existing resolutions, "
            "consider whether you have looked hard enough."
        )

    if focus_items:
        parts.append("")
        parts.append(
            f"The tracker shows {len(focus_items)} open/contested items. Focus on these: "
            + ", ".join(focus_items)
        )

    if round_num >= 2:
        parts.append("")
        parts.append(
            "EVIDENCE REQUIRED for confirmations — bare assertions are not accepted:\n"
            "- For each ADDRESSED item you confirm as resolved: cite the specific "
            "section (§N.N) that addresses it and state what the section now says "
            "that resolves the concern.\n"
            "- For each REJECTED item you accept: state why the implementor's "
            "reasoning is correct, with specific evidence.\n"
            "- SIGNAL: APPROVED will only be accepted when ALL items are in terminal "
            "state (VERIFIED or ACCEPTED). If any item is still OPEN, ADDRESSED, or "
            "REJECTED, the tracker will override your APPROVED and send you back."
        )

    if convergence_override_ids:
        parts.append("")
        parts.append(
            "The following items are NOT in terminal state. You MUST provide evidence "
            "for each — cite the section that addresses it and explain how it resolves "
            "the concern — before APPROVED can be accepted: "
            + ", ".join(convergence_override_ids)
        )

    if maturity_stage == "released":
        parts.append("")
        parts.append(
            "**This project is RELEASED — it has external consumers.** "
            "When reviewing the spec, flag any proposed change that would break "
            "public APIs, config keys, serialization formats, database schemas, "
            "or CLI flags without a documented migration path."
        )

    return "\n".join(parts)


def build_implementor_prompt(
    round_num: int,
    focus_items: list[str],
    source_dirs: list[str] | None = None,
    workspace_root: str = "",
    spec_path: str = "",
    mode: str = "spec-review",
    depth: str | None = None,
) -> str:
    if mode == "pre-review":
        return _build_pre_review_implementor_prompt(
            round_num, focus_items, source_dirs, workspace_root, spec_path,
        )
    if mode == "decision":
        return _build_decision_review_implementor_prompt(
            round_num, focus_items, source_dirs, workspace_root, spec_path,
        )
    if mode == "code-review":
        return _build_code_review_implementor_prompt(
            round_num, focus_items, source_dirs, workspace_root, spec_path,
        )
    if mode == "final-review":
        return _build_final_review_implementor_prompt(
            round_num, focus_items, source_dirs,
            workspace_root, spec_path, depth)
    ws = workspace_root
    parts: list[str] = []

    parts.append(f"This is round {round_num} of an adversarial design review.")
    parts.append("")
    parts.append(f"Read the reviewer's critique at {ws}/responses/reviewer-{round_num}.md.")
    parts.append(f"Read the tracker at {ws}/tracker.md for focus items and issue statuses.")
    if source_dirs:
        parts.append("")
        parts.append("Project directories (full read access):")
        for sd in source_dirs:
            parts.append(f"  - {sd}")
    parts.append("")
    sp = spec_path or f"{ws}/spec.md"
    parts.append(
        f"Address each open item from the tracker. Where the reviewer has a point, "
        f"improve the design — update {sp}. Where they don't, push back with "
        "specific reasoning. Do not capitulate on sound design choices just because "
        "they are contested."
    )
    parts.append("")
    parts.append(f"Update {sp} where you make changes.")
    parts.append(
        f"Write your response to {ws}/responses/implementor-{round_num}.md following the "
        "structured output format described in the review context appended to your system prompt."
    )

    if focus_items:
        parts.append("")
        parts.append(f"Focus items: {', '.join(focus_items)}")

    return "\n".join(parts)


def build_sweep_prompt(role: str, round_num: int, workspace_root: str = "") -> str:
    ws = workspace_root
    if role == "reviewer":
        return (
            f"This session is about to reset. Before it does, capture your cumulative "
            f"understanding in {ws}/handovers/reviewer-handover-{round_num}.md:\n"
            f"\n"
            f"1. Overall assessment — is the design improving, stalling, or degrading?\n"
            f"2. Patterns across issues not captured in individual tracker entries\n"
            f"3. Concerns below threshold individually but potentially accumulating\n"
            f"4. Areas of the spec you haven't examined deeply yet\n"
            f"5. Your confidence level in each major spec section (high/medium/low)\n"
            f"\n"
            f"This handover will be the ONLY context your successor has about your "
            f"analysis beyond the tracker. Be specific about what matters."
        )

    return (
        f"This session is about to reset. Before it does, capture your design "
        f"rationale in {ws}/handovers/implementor-handover-{round_num}.md:\n"
        f"\n"
        f"1. Key design decisions made during this window and WHY\n"
        f"2. Tradeoffs you considered but didn't document in the spec\n"
        f"3. Constraints you discovered that aren't in the architectural docs\n"
        f"4. Areas where you accepted reviewer critiques reluctantly — and why "
        f"you're not fully convinced\n"
        f"\n"
        f"This handover will inform your successor's approach. Be candid about "
        f"uncertainty."
    )


# ---------------------------------------------------------------------------
# Typed review briefs — coherence, structure, robustness
# ---------------------------------------------------------------------------

_TYPE_BRIEFS: dict[str, str] = {
    "coherence": (
        "You are reviewing this spec for COHERENCE. Focus on:\n"
        "- Completeness: are any requirements missing or underspecified?\n"
        "- Internal consistency: do sections contradict each other?\n"
        "- Gaps: are there scenarios the spec doesn't address?\n"
        "- Ambiguity: could any requirement be interpreted two different ways?\n"
        "\n"
        "Do NOT deep-dive architecture, decomposition, or failure modes. "
        "Stay focused on whether the spec is complete and self-consistent."
    ),
    "structure": (
        "You are reviewing this spec for STRUCTURE. Focus on:\n"
        "- Decomposition: are boundaries clean and responsibilities clear?\n"
        "- Dependencies: are they well-ordered? Any circular dependencies?\n"
        "- Simplicity: could this be simpler without losing capability?\n"
        "- Coupling: are modules too tightly coupled?\n"
        "- Ownership: is it clear which component owns each responsibility?\n"
        "\n"
        "Composition-aware checks (use codebase model from --arch-files if provided):\n"
        "- Dependency reachability: can the consuming module import the consumed type?\n"
        "- Circular dependencies: do proposed compositions create cycles?\n"
        "- Tier compliance: do new dependencies respect tier ordering?\n"
        "- Ownership coherence: does each new type live in the right repo?\n"
        "\n"
        "Evaluate the architectural decisions, not the completeness of requirements."
    ),
    "robustness": (
        "You are reviewing this spec for ROBUSTNESS. Your job is to try to break "
        "this design. Focus on:\n"
        "- Failure scenarios: what happens when component X fails?\n"
        "- Concurrency: are there race conditions or ordering assumptions?\n"
        "- Edge cases: what inputs or states are not handled?\n"
        "- Data integrity: where could data be lost, corrupted, or duplicated?\n"
        "- Error propagation: do errors surface clearly or get swallowed?\n"
        "\n"
        "Construct specific failure scenarios. Name the component, the trigger, "
        "and the consequence."
    ),
    "crosscutting": (
        "You are performing a CROSS-CUTTING review. Your input is the findings "
        "from independent dimension reviews (coherence, structure, robustness). "
        "Read each dimension's tracker.md — they are listed as Architectural Files "
        "in your context. Focus on:\n"
        "- Contradictions: does one dimension's resolution conflict with another's?\n"
        "- Intersection failures: does a boundary (structure) create a failure "
        "mode (robustness) that neither reviewer connected?\n"
        "- Coverage gaps: did all reviewers assume someone else would check X?\n"
        "- Conformance drift: does the spec's intent (coherence) match the "
        "structure reviewer's assumptions?\n"
        "\n"
        "Do NOT re-review the spec from scratch. Review the reviews against "
        "each other, with the spec as reference."
    ),
}

_ESCALATION_INSTRUCTION = (
    "\n\n## Escalation Assessment\n\n"
    "After your review, assess whether this spec warrants a deeper review. "
    "Consider: did you encounter complexity you could not fully evaluate at this "
    "depth? Are there interaction effects between components that need adversarial "
    "pressure? Include this structured block at the end of your response:\n\n"
    "```\n"
    "## Escalation Assessment\n\n"
    "ESCALATE: yes|no\n"
    "RECOMMENDED_TYPE: <coherence|structure|robustness>\n"
    "RECOMMENDED_DEGREE: <light|standard|adversarial|deep>\n"
    "REASON: <one sentence>\n"
    "```"
)


def _build_typed_reviewer_prompt(
    review_type: str,
    round_num: int,
    focus_items: list[str],
    handover_path: str | None,
    convergence_override_ids: list[str] | None = None,
    source_dirs: list[str] | None = None,
    workspace_root: str = "",
    spec_path: str = "",
    degree: str | None = None,
    maturity_stage: str = "pre-release",
) -> str:
    ws = workspace_root
    parts: list[str] = []

    if degree == "deep":
        parts.append("ultrathink")
        parts.append("")

    parts.append(f"This is round {round_num} of a {review_type} review.")
    parts.append("")
    parts.append(_TYPE_BRIEFS[review_type])
    parts.append("")
    parts.append(f"Read the current spec at {spec_path or ws + '/spec.md'}.")
    if round_num > 1:
        parts.append(f"Read the tracker at {ws}/tracker.md for issue status and focus items.")
    parts.append("")
    if source_dirs:
        parts.append("Project directories (full read access):")
        for sd in source_dirs:
            parts.append(f"  - {sd}")
        parts.append("")
    parts.append(
        f"Write your review to {ws}/responses/reviewer-{round_num}.md following the structured "
        "output format described in the review context appended to your system prompt."
    )
    parts.append("")
    parts.append("Do NOT update the spec. Do NOT implement anything. Review only.")

    if handover_path:
        parts.append("")
        parts.append(
            f"Read the prior reviewer's handover at {ws}/{handover_path} for accumulated "
            f"insights from previous rounds."
        )

    if focus_items:
        parts.append("")
        parts.append(
            f"The tracker shows {len(focus_items)} open/contested items. Focus on these: "
            + ", ".join(focus_items)
        )

    if round_num >= 2:
        parts.append("")
        parts.append(
            "EVIDENCE REQUIRED for confirmations — bare assertions are not accepted:\n"
            "- For each ADDRESSED item you confirm as resolved: cite the specific "
            "section (§N.N) that addresses it and state what the section now says "
            "that resolves the concern.\n"
            "- For each REJECTED item you accept: state why the implementor's "
            "reasoning is correct, with specific evidence.\n"
            "- SIGNAL: APPROVED will only be accepted when ALL items are in terminal "
            "state (VERIFIED or ACCEPTED). If any item is still OPEN, ADDRESSED, or "
            "REJECTED, the tracker will override your APPROVED and send you back."
        )

    if convergence_override_ids:
        parts.append("")
        parts.append(
            "The following items are NOT in terminal state. You MUST provide evidence "
            "for each: " + ", ".join(convergence_override_ids)
        )

    if maturity_stage == "released":
        parts.append("")
        parts.append(
            "**This project is RELEASED — it has external consumers.** "
            "Flag any proposed change that would break public APIs, config keys, "
            "serialization formats, database schemas, or CLI flags without a "
            "documented migration path."
        )

    if degree in ("light", "standard"):
        parts.append(_ESCALATION_INSTRUCTION)

    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Pre-review prompts — approach-level, not section-level
# ---------------------------------------------------------------------------

def _build_pre_review_reviewer_prompt(
    round_num: int,
    focus_items: list[str],
    handover_path: str | None,
    convergence_override_ids: list[str] | None = None,
    source_dirs: list[str] | None = None,
    workspace_root: str = "",
    spec_path: str = "",
) -> str:
    ws = workspace_root
    parts: list[str] = []

    parts.append("ultrathink")
    parts.append("")
    parts.append(f"This is round {round_num} of a pre-review — validating the proposed approach.")
    parts.append("")
    parts.append(f"Read the proposal at {spec_path or ws + '/spec.md'}.")
    if round_num > 1:
        parts.append(f"Read the tracker at {ws}/tracker.md for issue status and focus items.")
    parts.append("")
    if source_dirs:
        parts.append("Project directories (full read access — explore the existing codebase to understand what this approach builds on):")
        for sd in source_dirs:
            parts.append(f"  - {sd}")
        parts.append("")
    parts.append(
        f"Write your review to {ws}/responses/reviewer-{round_num}.md following the structured "
        "output format described in the review context appended to your system prompt."
    )
    parts.append("")
    parts.append(
        "Focus on the APPROACH, not the details. Is this the right way to solve "
        "the problem? Are there better alternatives the author hasn't considered? "
        "Will this age well? Is the scope right?"
    )
    parts.append("")
    parts.append("Do NOT update the spec. Do NOT implement anything. Review only.")

    if handover_path:
        parts.append("")
        parts.append(
            f"Read the prior reviewer's handover at {ws}/{handover_path} for accumulated "
            f"insights from previous rounds."
        )

    if round_num >= 2:
        parts.append("")
        parts.append(
            "Check whether the author has addressed your concerns from the "
            "previous round. If the approach has shifted, evaluate the new "
            "direction on its own merits."
        )

    if focus_items:
        parts.append("")
        parts.append(
            f"The tracker shows {len(focus_items)} open/contested items. Focus on these: "
            + ", ".join(focus_items)
        )

    if round_num >= 2:
        parts.append("")
        parts.append(
            "EVIDENCE REQUIRED for confirmations — bare assertions are not accepted:\n"
            "- For each ADDRESSED item you confirm as resolved: cite what changed "
            "in the proposal that addresses it.\n"
            "- For each REJECTED item you accept: state why the author's "
            "reasoning is correct.\n"
            "- SIGNAL: APPROVED will only be accepted when ALL items are in terminal "
            "state (VERIFIED or ACCEPTED)."
        )

    if convergence_override_ids:
        parts.append("")
        parts.append(
            "The following items are NOT in terminal state. You MUST provide evidence "
            "for each before APPROVED can be accepted: "
            + ", ".join(convergence_override_ids)
        )

    return "\n".join(parts)


def _build_pre_review_implementor_prompt(
    round_num: int,
    focus_items: list[str],
    source_dirs: list[str] | None = None,
    workspace_root: str = "",
    spec_path: str = "",
) -> str:
    ws = workspace_root
    parts: list[str] = []

    parts.append(f"This is round {round_num} of a pre-review — validating the proposed approach.")
    parts.append("")
    parts.append(f"Read the reviewer's challenges at {ws}/responses/reviewer-{round_num}.md.")
    parts.append(f"Read the tracker at {ws}/tracker.md for focus items and issue statuses.")
    if source_dirs:
        parts.append("")
        parts.append("Project directories (full read access):")
        for sd in source_dirs:
            parts.append(f"  - {sd}")
    parts.append("")
    sp = spec_path or f"{ws}/spec.md"
    parts.append(
        f"Address each challenge. Where the reviewer has found a genuine weakness "
        f"in the approach, revise the proposal at {sp}. Where they haven't, defend "
        "your choice with specific reasoning. If the reviewer proposes a better "
        "approach, evaluate it honestly — pivot if it's genuinely better."
    )
    parts.append("")
    parts.append(
        f"Write your response to {ws}/responses/implementor-{round_num}.md following the "
        "structured output format described in the review context appended to your system prompt."
    )

    if focus_items:
        parts.append("")
        parts.append(f"Focus items: {', '.join(focus_items)}")

    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Decision review prompts — adversarial validation of design decisions
# ---------------------------------------------------------------------------

def _build_decision_review_reviewer_prompt(
    round_num: int,
    focus_items: list[str],
    handover_path: str | None,
    convergence_override_ids: list[str] | None = None,
    source_dirs: list[str] | None = None,
    workspace_root: str = "",
    spec_path: str = "",
    maturity_stage: str = "pre-release",
) -> str:
    ws = workspace_root
    parts: list[str] = []

    parts.append("ultrathink")
    parts.append("")
    parts.append(f"This is round {round_num} of a decision review — adversarial validation of design decisions.")
    parts.append("")
    parts.append(f"Read the decisions file at {spec_path or ws + '/spec.md'}.")
    parts.append("Also read SOURCES.md (if inlined in CLAUDE.md or at the project root) for platform coherence context.")
    if round_num > 1:
        parts.append(f"Read the tracker at {ws}/tracker.md for issue status and focus items.")
    parts.append("")
    if source_dirs:
        parts.append("Project directories (full read access — explore to verify platform coherence):")
        for sd in source_dirs:
            parts.append(f"  - {sd}")
        parts.append("")
    parts.append(
        f"Write your review to {ws}/responses/reviewer-{round_num}.md following the structured "
        "output format described in the review context appended to your system prompt."
    )
    parts.append("")
    parts.append(
        "For each decision in the file, evaluate:\n"
        "1. Challenge the rationale — is the reasoning sound? Logical gaps? Unstated assumptions?\n"
        "2. Propose unconsidered alternatives — search the codebase, architecture docs, and "
        "internet for approaches the brainstorm didn't surface\n"
        "3. Check platform coherence — does this decision duplicate existing capability? "
        "Violate boundary rules? Create dependency issues? Check SOURCES.md documentation\n"
        "4. Surface implicit decisions — read the overall design direction and identify "
        "choices made without explicit debate that have architectural consequences\n"
        "5. Assess trade-off weighting — are the acknowledged trade-offs correctly prioritised?\n"
        "6. Check decision dependencies — if D5 depends on D2, does D2's rationale actually "
        "support D5's assumption?"
    )
    parts.append("")
    parts.append(
        "CALIBRATION by exploration depth:\n"
        "- Decisions marked `Exploration: quick` received minimal scrutiny during brainstorming. "
        "Apply maximum adversarial pressure.\n"
        "- Decisions marked `Exploration: deep-analysis` were steelmanned and devil's-advocated. "
        "Focus on what the analysis might have missed.\n"
        "- Decisions marked `Exploration: multi-agent-debate` were stress-tested by independent "
        "advocates. Only challenge with NEW evidence or alternatives not raised in the debate."
    )
    parts.append("")
    parts.append("Do NOT update the decisions file. Do NOT implement anything. Review only.")

    if handover_path:
        parts.append("")
        parts.append(
            f"Read the prior reviewer's handover at {ws}/{handover_path} for accumulated "
            f"insights from previous rounds."
        )

    if focus_items:
        parts.append("")
        parts.append(
            f"The tracker shows {len(focus_items)} open/contested items. Focus on these: "
            + ", ".join(focus_items)
        )

    if round_num >= 2:
        parts.append("")
        parts.append(
            "EVIDENCE REQUIRED for confirmations — bare assertions are not accepted:\n"
            "- For each ADDRESSED item you confirm as resolved: cite what changed "
            "in the decisions file that addresses it.\n"
            "- For each REJECTED item you accept: state why the implementor's "
            "reasoning is correct, with specific evidence.\n"
            "- SIGNAL: APPROVED will only be accepted when ALL items are in terminal "
            "state (VERIFIED or ACCEPTED)."
        )

    if convergence_override_ids:
        parts.append("")
        parts.append(
            "The following items are NOT in terminal state. You MUST provide evidence "
            "for each before APPROVED can be accepted: "
            + ", ".join(convergence_override_ids)
        )

    if maturity_stage == "released":
        parts.append("")
        parts.append(
            "**This project is RELEASED — it has external consumers.** "
            "Flag any decision that would break public APIs, config keys, "
            "serialization formats, or CLI flags without a documented migration path."
        )

    return "\n".join(parts)


def _build_decision_review_implementor_prompt(
    round_num: int,
    focus_items: list[str],
    source_dirs: list[str] | None = None,
    workspace_root: str = "",
    spec_path: str = "",
) -> str:
    ws = workspace_root
    parts: list[str] = []

    parts.append(f"This is round {round_num} of a decision review — adversarial validation of design decisions.")
    parts.append("")
    parts.append(f"Read the reviewer's challenges at {ws}/responses/reviewer-{round_num}.md.")
    parts.append(f"Read the tracker at {ws}/tracker.md for focus items and issue statuses.")
    if source_dirs:
        parts.append("")
        parts.append("Project directories (full read access):")
        for sd in source_dirs:
            parts.append(f"  - {sd}")
    parts.append("")
    sp = spec_path or f"{ws}/spec.md"
    parts.append(
        f"Address each challenge. For each decision the reviewer contests:\n"
        f"- Where the challenge is unfounded: defend with evidence — cite SOURCES.md, "
        f"platform docs, or prior exploration artifacts\n"
        f"- Where the reviewer surfaces a genuinely better alternative: update the "
        f"decision in {sp}, mark its Status as `revised`, and note what changed\n"
        f"- Where the reviewer surfaces an implicit decision: add a new entry to "
        f"{sp} with the alternatives now that the choice is visible"
    )
    parts.append("")
    parts.append(
        "Stand ground on well-explored decisions. A decision that survived "
        "steelman/devil's advocate or multi-agent debate has already been "
        "pressure-tested — the reviewer must present NEW evidence or a NEW "
        "alternative to justify revision.\n\n"
        "For quick-pick decisions, be more open to revision — these received "
        "minimal scrutiny and the reviewer's fresh perspective is valuable."
    )
    parts.append("")
    parts.append(
        f"Write your response to {ws}/responses/implementor-{round_num}.md following the "
        "structured output format described in the review context appended to your system prompt."
    )

    if focus_items:
        parts.append("")
        parts.append(f"Focus items: {', '.join(focus_items)}")

    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Code review prompts — code vs spec alignment
# ---------------------------------------------------------------------------

def _build_code_review_reviewer_prompt(
    round_num: int,
    focus_items: list[str],
    handover_path: str | None,
    convergence_override_ids: list[str] | None = None,
    source_dirs: list[str] | None = None,
    workspace_root: str = "",
    spec_path: str = "",
    maturity_stage: str = "pre-release",
) -> str:
    ws = workspace_root
    parts: list[str] = []

    parts.append("ultrathink")
    parts.append("")
    parts.append(f"This is round {round_num} of a code review against the reviewed spec.")
    parts.append("")
    parts.append(f"Read the reviewed spec at {spec_path or ws + '/spec.md'}.")
    parts.append("Then read the implementation code in the source directories below.")
    if round_num > 1:
        parts.append(f"Read the tracker at {ws}/tracker.md for issue status and focus items.")
    parts.append("")
    if source_dirs:
        parts.append("Implementation directories (full read access — this is the code to review against the spec):")
        for sd in source_dirs:
            parts.append(f"  - {sd}")
        parts.append("")
    parts.append(
        f"Write your review to {ws}/responses/reviewer-{round_num}.md following the structured "
        "output format described in the review context appended to your system prompt."
    )
    parts.append("")
    parts.append(
        "Check whether the code delivers what the spec promised. For each "
        "divergence, cite the specific spec section and the specific code "
        "location. Do NOT re-review the spec — it has been through adversarial "
        "review already. Focus on spec-to-code alignment."
    )
    parts.append("")
    parts.append("Do NOT modify the code. Review only.")

    if handover_path:
        parts.append("")
        parts.append(
            f"Read the prior reviewer's handover at {ws}/{handover_path} for accumulated "
            f"insights from previous rounds."
        )

    if round_num >= 2:
        parts.append("")
        parts.append(
            "Check whether the implementor has fixed the divergences you identified. "
            "Verify each fix against the spec — not just that the code changed, but "
            "that it now matches what the spec requires."
        )

    if focus_items:
        parts.append("")
        parts.append(
            f"The tracker shows {len(focus_items)} open/contested items. Focus on these: "
            + ", ".join(focus_items)
        )

    if round_num >= 2:
        parts.append("")
        parts.append(
            "EVIDENCE REQUIRED for confirmations — bare assertions are not accepted:\n"
            "- For each ADDRESSED item you confirm as resolved: cite the specific "
            "code change that now aligns with the spec.\n"
            "- For each REJECTED item you accept: state why the implementor's "
            "reasoning is correct and the spec should be updated.\n"
            "- SIGNAL: APPROVED will only be accepted when ALL items are in terminal "
            "state (VERIFIED or ACCEPTED)."
        )

    if convergence_override_ids:
        parts.append("")
        parts.append(
            "The following items are NOT in terminal state. You MUST provide evidence "
            "for each before APPROVED can be accepted: "
            + ", ".join(convergence_override_ids)
        )

    if maturity_stage == "released":
        parts.append("")
        parts.append(
            "**This project is RELEASED — it has external consumers.** "
            "Flag any breaking change to public APIs, config keys, "
            "serialization formats, database schemas, or CLI flags "
            "without a documented migration path as WARNING. "
            "Public API removal without prior deprecation is CRITICAL."
        )

    return "\n".join(parts)


def _build_code_review_implementor_prompt(
    round_num: int,
    focus_items: list[str],
    source_dirs: list[str] | None = None,
    workspace_root: str = "",
    spec_path: str = "",
) -> str:
    ws = workspace_root
    parts: list[str] = []

    parts.append(f"This is round {round_num} of a code review against the reviewed spec.")
    parts.append("")
    parts.append(f"Read the reviewer's findings at {ws}/responses/reviewer-{round_num}.md.")
    parts.append(f"Read the tracker at {ws}/tracker.md for focus items and issue statuses.")
    parts.append(f"Read the spec at {spec_path or ws + '/spec.md'} to verify the reviewer's claims.")
    if source_dirs:
        parts.append("")
        parts.append("Implementation directories (full read and write access):")
        for sd in source_dirs:
            parts.append(f"  - {sd}")
    parts.append("")
    parts.append(
        "Address each divergence the reviewer identified. Where the code genuinely "
        "deviates from the spec, fix the code. Where you deliberately deviated, "
        "explain why and propose a spec update. Where the reviewer misreads the "
        "spec, cite the specific section that supports your implementation."
    )
    parts.append("")
    parts.append(
        f"Write your response to {ws}/responses/implementor-{round_num}.md following the "
        "structured output format described in the review context appended to your system prompt."
    )

    if focus_items:
        parts.append("")
        parts.append(f"Focus items: {', '.join(focus_items)}")

    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Final review prompts — production readiness of branch diff
# ---------------------------------------------------------------------------

def _build_final_review_reviewer_prompt(
    round_num: int,
    focus_items: list[str],
    handover_path: str | None,
    convergence_override_ids: list[str] | None = None,
    source_dirs: list[str] | None = None,
    workspace_root: str = "",
    spec_path: str = "",
    depth: str | None = None,
    maturity_stage: str = "pre-release",
) -> str:
    depth = depth or "standard"
    parts: list[str] = []

    if round_num == 1:
        if depth == "light":
            parts.append(
                "Quick review of the branch diff. Focus on correctness risks "
                "and security issues only. Flag items that would cause bugs or "
                "vulnerabilities in production. This is a single-pass sanity check."
            )
        else:
            parts.append(
                "Review the branch diff for production readiness. "
                "Compute `git diff <base>..HEAD` in each source directory. "
                "Read every changed file and apply production readiness criteria."
            )
            parts.append(
                "\n**Main code:** architecture, correctness, edge cases, error "
                "handling, performance, concurrency, security, naming, structure, "
                "layer compliance."
            )
            parts.append(
                "\n**Test code:** coverage completeness, assertion quality, "
                "missing scenarios, test isolation."
            )
            if depth == "deep":
                parts.append(
                    "\n**Cross-module impact:** shared interface changes, "
                    "behavioral changes visible to other modules, transaction "
                    "boundary changes, configuration changes, test isolation "
                    "across modules."
                )
        if source_dirs:
            parts.append(f"\nSource directories: {', '.join(source_dirs)}")
    else:
        parts.append(f"Round {round_num} review.")
        if focus_items:
            parts.append("\nOpen items from previous rounds:\n")
            for item in focus_items:
                parts.append(f"- {item}")
            parts.append(
                "\nFor each open item: verify the implementor's fix by reading "
                "the actual code. Mark as RESOLVED (fix confirmed), "
                "ACCEPTED (rejection is valid), or STILL OPEN (not fixed)."
            )
        parts.append(
            "\nAlso look for new issues not previously raised."
        )

    if convergence_override_ids:
        ids = ", ".join(convergence_override_ids)
        parts.append(
            f"\n**CONVERGENCE OVERRIDE:** Items {ids} were marked resolved "
            "without sufficient evidence. You MUST provide concrete evidence "
            "for each — quote the code or explain why the concern no longer applies."
        )

    if maturity_stage == "released":
        parts.append(
            "\n**This project is RELEASED — it has external consumers.** "
            "Flag any breaking change to public APIs, config keys, "
            "serialization formats, database schemas, or CLI flags "
            "without a documented migration path as WARNING. "
            "Public API removal without prior deprecation is CRITICAL."
        )

    if handover_path:
        parts.append(f"\nPrevious session handover: {handover_path}")

    parts.append(
        f"\nWrite your review to {workspace_root}/responses/reviewer-{round_num}.md"
    )

    return "\n".join(parts)


def _build_final_review_implementor_prompt(
    round_num: int,
    focus_items: list[str],
    source_dirs: list[str] | None = None,
    workspace_root: str = "",
    spec_path: str = "",
    depth: str | None = None,
) -> str:
    parts: list[str] = []

    parts.append(
        "The reviewer has raised issues with the branch code. For each item:"
    )
    parts.append(
        "\n- **FIXED:** Fix the code in the source directories. Show what you "
        "changed. Do NOT update a spec — fix the actual source code."
    )
    parts.append(
        "- **REJECTED:** Defend the implementation with evidence. Quote the "
        "code, reference tests, explain the design rationale."
    )

    if focus_items:
        parts.append("\n## Items to address\n")
        for item in focus_items:
            parts.append(f"- {item}")

    if source_dirs:
        parts.append(f"\nSource directories: {', '.join(source_dirs)}")

    parts.append(
        f"\nWrite your response to {workspace_root}/responses/implementor-{round_num}.md"
    )

    return "\n".join(parts)
