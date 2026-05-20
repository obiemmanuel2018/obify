# Intelligent Planning Smoke Video

This fixture is for planning only. It checks the LangChain intelligent planner
path without generating provider assets or rendering.

Free dry run:

```powershell
obify plan smoke
```

Live agent run:

```powershell
obify plan smoke --live
```

The live run may call the configured LangChain model provider and can cost
money. It writes `cache/planning/plan.json` plus agent diagnostics.
