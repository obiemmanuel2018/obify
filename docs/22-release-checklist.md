# Release Checklist

Use this checklist for a real Obify episode before handing it off or publishing.

## Required Sequence

```powershell
obify script validate episode-folder-name
obify plan readiness episode-folder-name
obify plan episode-folder-name
obify plan inspect episode-folder-name
obify plan approve episode-folder-name
obify manifest compile episode-folder-name --force
obify generate readiness episode-folder-name
obify generate cost episode-folder-name
obify generate all episode-folder-name --max-cost 10
obify generate report episode-folder-name
obify render readiness episode-folder-name
obify build episode-folder-name --force
obify qa episode-folder-name
obify production status episode-folder-name
obify production report episode-folder-name
```

## Notes

- Use `--allow-unapproved-plan` only for local recovery or manual experiments.
- Use `--allow-stale-render` only when you need to inspect an older render.
- Use `--max-cost` on real provider runs.
- Re-run `plan inspect`, `plan approve`, and `manifest compile` if `plan.json`
  changes.
- Re-run `build` and `qa` if `manifest.yaml` or generated assets change.

