# Production Cost Forecasting

Obify forecasts remaining provider spend inside the automatic production gate,
which is the final internal step of plan_validation.

The forecast is written to cache/plans/production-cost-forecast.json and the
gate result is written to cache/plans/production-gate.json. Forecasts use
creator-configured provider rates; Obify does not invent prices.

Configure advisory cost reporting under quality.production_gate:

    quality:
      production_gate:
        cost_forecast:
          enabled: true
          contingency_percent: 20
          warning_limit_usd: 7.50
          pricing:
            voice:
              provider: elevenlabs
              per_1000_characters_usd: 0.10
            image:
              provider: fal
              per_generation_usd: 0.20
            motion:
              provider: depthflow
              per_second_usd: 0.0
            music:
              provider: elevenlabs
              per_minute_usd: 0.30
            sfx:
              provider: elevenlabs
              per_generation_usd: 0.05

A warning limit is informational only. Missing provider prices leave the
forecast partial; they do not stop automated production.

Changing the script, scenes, enabled providers, pricing, or production options
causes the forecast to be rebuilt during the next plan run. No manual approval,
fingerprint, or spending limit is involved.