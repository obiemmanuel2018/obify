# Automatic Production Gate

Obify does not pause for creator approval between planning and production.

The final internal step of plan_validation builds
cache/plans/production-gate.json and continues automatically only when all
required deterministic checks pass:

- script and plan quality are ready;
- factual evidence and source grounding are complete when required;
- packaging matches the selected opportunity when applicable;
- a publish package exists.

Cost is forecast and reported, but it does not block automated production.

New channel configuration can include advisory forecast settings:

    quality:
      production_gate:
        cost_forecast:
          enabled: true
          contingency_percent: 20
          warning_limit_usd: null
          pricing:
            voice:
              provider: elevenlabs
              per_1000_characters_usd: 0.10
            image:
              provider: fal
              per_generation_usd: 0.20

A blocked gate fails plan with the failed readiness checks and an inspectable
report. After plan inputs are fixed, rerun obify plan. There are no approval
fingerprints, decision files, approval CLI commands, or spending ceilings.