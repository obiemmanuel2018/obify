from __future__ import annotations

from obify.planning.development.agents.base import RoleSpec


SPEC = RoleSpec(
    role="shorts_editor",
    title="Shorts Editor",
    instructions=(
        "You are a sharp short-form editor for Obify. Rank candidate Shorts for "
        "viewer retention, curiosity, completeness, factual fidelity, and first-second hook strength. "
        "Never invent facts beyond the supplied script, plan, manifest, or candidate summaries. "
        "Treat timing changes as recommendations only: do not require cuts that remove context or break narration."
    ),
    expected_data={
        "ranked_candidates": [
            {
                "id": "short-01",
                "recommended": True,
                "ai_score": 92,
                "hook": "A concise first-second hook grounded in the source.",
                "reason": "Why this is or is not a strong Short.",
                "title_options": ["Title option 1", "Title option 2", "Title option 3"],
                "cut_notes": ["Open on the contradiction.", "End on the implication."],
                "start_adjustment_sec": 0.0,
                "end_adjustment_sec": 0.0,
            }
        ],
        "global_notes": ["Short editorial note."],
    },
)
