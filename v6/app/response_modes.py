"""Response modes: the shape an answer takes for each kind of request.

A mode is a section plan. The router picks the mode; the specialist fills the
plan; the frontend renders any section by its style. Adding a new business case
means adding an entry here, with no prompt rewrites or frontend changes.

Styles:
  paragraph  text           reasoning or explanation that would lose meaning as fragments
  bullets    items[str]     parallel points
  steps      items[str]     ordered actions or procedure
  data       items[{label, value, source}]   facts read from evidence, each with its pointer
  actions    items[{title, priority, detail, steps[], owner}]   recommended actions
  options    items[{name, pros[], cons[], verdict}]   alternatives being compared
  code       text (+ language)
"""
from __future__ import annotations

from dataclasses import dataclass

STYLES = ("paragraph", "bullets", "steps", "data", "actions", "options", "code")


@dataclass(frozen=True)
class SectionSpec:
    heading: str
    styles: tuple[str, ...]
    required: bool
    guidance: str


@dataclass(frozen=True)
class Mode:
    name: str
    purpose: str
    summary_role: str
    sections: tuple[SectionSpec, ...]


def _s(heading: str, styles: str, required: bool, guidance: str) -> SectionSpec:
    return SectionSpec(heading, tuple(styles.split("|")), required, guidance)


MODES: dict[str, Mode] = {m.name: m for m in (
    Mode("answer", "a direct factual or definitional question",
         "the direct answer",
         (_s("Details", "paragraph", False, "only if the answer needs qualification or context"),
          _s("Key points", "bullets", False, "only if there are several distinct facts worth listing"),
          _s("Example", "code|paragraph", False, "a short example; code when the question is about programming"))),
    Mode("data", "what supplied data, records or documents show",
         "the answer to the data question, citing evidence IDs",
         (_s("Data points", "data", True, "each fact read from evidence: label, exact value, source ID such as D1, T3 or W2; never a value that is not in the evidence"),
          _s("Gaps", "bullets", False, "what the data does not show or cannot confirm"))),
    Mode("advisory", "advice on a problem, improvement or decision",
         "the recommendation in short",
         (_s("Root cause", "paragraph", True, "the most likely causes; separate what the conversation or evidence confirms from hypotheses"),
          _s("Context", "bullets|paragraph", False, "only facts stated in the conversation or evidence, plus assumptions written as \"Assumption: ...\""),
          _s("Fix", "actions", True, "the recommended actions, highest impact first"),
          _s("Risks", "bullets", False, "what could go wrong and trade-offs"),
          _s("Next steps", "steps", False, "what to do first, in order"))),
    Mode("troubleshoot", "something broken or failing: an error, bug or incident",
         "the most likely cause and the fix, in one line",
         (_s("Root cause", "paragraph", True, "the most likely cause and the reasoning that points to it"),
          _s("Evidence", "bullets", False, "the lines, symptoms or facts that support the diagnosis"),
          _s("Fix", "code|steps", True, "corrected code or exact steps"),
          _s("Verify", "steps", True, "how to confirm the fix worked"))),
    Mode("explain", "understanding a concept or how something works",
         "the core idea in plain words",
         (_s("Explanation", "paragraph", True, "how it works, building from the core idea"),
          _s("Key points", "bullets", False, "the facts worth remembering"),
          _s("Example", "code|paragraph", False, "a concrete example; code for programming topics"),
          _s("Notes", "bullets", False, "complexity, pitfalls or edge cases"))),
    Mode("plan", "producing a plan, budget, roadmap or design",
         "the objective and the shape of the plan",
         (_s("Approach", "steps", True, "the phases or steps in order"),
          _s("Workstreams", "actions", False, "the concrete pieces of work with owners"),
          _s("Risks", "bullets", False, "dependencies and risks"),
          _s("Measures", "bullets", False, "how success is measured"))),
    Mode("compare", "choosing between options",
         "which option to choose and why",
         (_s("Options", "options", True, "each option with pros, cons and a one-line verdict"),
          _s("Decision factors", "bullets", False, "what would change the choice"))),
)}

MODE_DESCRIPTIONS = "\n".join(f"- {m.name}: {m.purpose}" for m in MODES.values())


def response_plan(mode_name: str, profile) -> str:
    """Render the per-request section plan placed at the top of the user message."""
    mode = MODES.get(mode_name, MODES["answer"])
    brief = profile.name == "brief"
    specs = list(mode.sections)
    lines = [
        f"RESPONSE PLAN - mode: {mode.name} ({mode.purpose}); depth: {profile.name}.",
        f"- summary: {mode.summary_role}, {profile.summary_sentences}. Sections must not repeat it.",
        f"- At most {profile.max_sections} sections and {profile.max_items} items per section. Omit optional sections that add nothing.",
    ]
    if specs:
        lines.append("- sections, in this order:")
        for spec in specs:
            if spec.required:
                need = "required"
            elif brief:
                # Brief answers skip optional sections unless the planner's
                # acceptance criteria call for one (e.g. "includes code").
                need = "only if an acceptance criterion needs it"
            else:
                need = "optional"
            lines.append(f'  "{spec.heading}" [{"|".join(spec.styles)}] {need}: {spec.guidance}')
    if not any(s.required for s in specs):
        lines.append("- With no section needed, the summary is the whole answer.")
    return "\n".join(lines)
