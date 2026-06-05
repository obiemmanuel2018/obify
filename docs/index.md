# obify Documentation

obify turns prepared voiceovers, images, clips, music, sound effects, and a simple episode
plan into a finished MP4 video.

This documentation is organized for two audiences:

- Producers who want to prepare and render videos without thinking like a
  software engineer.
- Technical users who need exact file formats, commands, and system behavior.

## Start Here

1. [Getting started](getting-started.md)
2. [What obify does](01-what-obify-does.md)
3. [Install obify](02-installation.md)
4. [Organize your content](03-content-structure.md)
5. [Prepare good assets](04-prepare-assets.md)
6. [Create channel defaults](05-channel-defaults.md)
7. [Write an episode manifest](06-manifest-guide.md)
8. [Check, render, and review](07-check-render-review.md)
9. [YouTube-ready quality checklist](08-youtube-ready-quality.md)
10. [Troubleshooting](09-troubleshooting.md)
11. [Command reference](10-command-reference.md)
12. [Production readiness roadmap](11-production-readiness-roadmap.md)
13. [Script format](12-script-format.md)
14. [Production plan](13-production-plan.md)
15. [Manifest compiler](14-manifest-compiler.md)
16. [Generation readiness](15-generation-readiness.md)
17. [Render readiness](16-render-readiness.md)
18. [QA layer](17-qa-layer.md)
19. [Smoke test](18-smoke-test.md)
20. [Production workflow](19-production-workflow.md)
21. [Provider setup](20-provider-setup.md)
22. [Production operations](21-production-operations.md)
23. [MCP server](24-mcp-server.md)
24. [MCP client setup](25-mcp-client-setup.md)
25. [Configuration setup](26-configuration-setup.md)
26. [Presentation architecture](27-presentation-architecture.md)
27. [Remotion renderer](28-remotion-renderer.md)
28. [Dynamic video workflow](29-dynamic-video-workflow.md)
29. [Flexible content architecture](30-flexible-content-architecture.md)
30. [Presentation operating system plan](31-presentation-operating-system-plan.md)
31. [Remotion kit handoff](32-remotion-kit-handoff.md)

## The Big Picture

```text
Script
  -> production plan
  -> manifest.yaml
  -> generated voiceover, images, clips, music, and sound effects
  -> obify render
  -> finished MP4
  -> YouTube upload
```

obify is the assembly and rendering step, and can also prepare generated source
assets when a manifest declares them. It supports provider-backed voiceover,
still image, music, sound effect, and still-to-motion generation before the
final MP4 render.

## Recommended Production Flow

1. Write `script.md` and split it into scenes.
2. Run `obify script validate`.
3. Run `obify plan` to create `cache/planning/plan.json`.
4. Review the plan.
5. Run `obify manifest compile --force` to create `manifest.yaml`.
6. Run `obify generate readiness`.
7. Run `obify generate cost` and `obify generate all` if assets are generated.
8. Run `obify render readiness`.
9. Run `obify inspect`.
10. Run `obify validate`.
11. Run `obify build --force`.
12. Run `obify qa`.
13. Run `obify production status`.
14. Run `obify production report`.
15. Watch the MP4 from start to finish.
16. Fix issues, then render again.

For a small end-to-end provider check, run `obify smoke run` first, then
`obify smoke run --live --force --max-cost 2` when you are ready to spend on a
real provider smoke.

For a copy-paste release checklist, see [Release checklist](22-release-checklist.md).
