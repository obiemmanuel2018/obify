# Obify Codex Plugin

Obify is a local-first Codex Desktop plugin for creating reviewable video projects. It keeps
creator projects and provider credentials on the local device, guides the V2 workflow, and asks
for explicit approval before paid generation or final delivery approval.

Install the signed Obify runtime before enabling the plugin. The bundled MCP configuration starts
`obify-mcp serve`; use the Getting Started skill if the runtime is unavailable.

## Private beta distribution

This package is intended for invited testers while the GitHub repository remains private. After
the runtime installer is available and the package is released to the repository's `main` branch,
an invited tester can install the marketplace with:

```powershell
codex plugin marketplace add obiemmanuel2018/obify --ref main
codex plugin add obify@obify
```

The tester must have access to the private GitHub repository and authenticate Git/Codex with that
same GitHub account. Do not share this command as a self-service public install until the runtime
installer and release checks in `roadmap.md` have passed.
