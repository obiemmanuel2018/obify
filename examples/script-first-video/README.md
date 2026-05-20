# Script-First Example

This example shows the authoring files before provider generation.

Run:

```powershell
obify script validate examples/script-first-video
obify plan examples/script-first-video
obify manifest compile examples/script-first-video --force
```

Generated files:

```text
cache/planning/plan.json
manifest.yaml
```

This example is safe to plan and compile. Do not run `generate all` unless you
have provider keys configured and want to spend on real generation.
