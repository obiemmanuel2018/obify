# Obify Claude Code Plugin

This plugin turns Claude Code into an Obify production operator: a story-to-video assistant that can develop raw stories into cinematic scripts, plan scenes, prepare character locks, control generation spend, render MP4s, and report final delivery readiness through the `obify` MCP server.

It follows the Claude Code plugin structure:

```text
plugins/claude-code/
  .claude-plugin/
    plugin.json
  .mcp.json
  skills/
    obify-production/
      SKILL.md
```

## Prerequisites

Install Obify with the MCP extra in the Python environment Claude Code will use:

```powershell
pip install -e .[mcp]
```

The `obify-mcp` command must be available on `PATH` when Claude Code starts.

## Test Locally

From the Obify repository root:

```powershell
claude --plugin-dir .\plugins\claude-code
```

Inside Claude Code, check:

```text
/plugin
/mcp
/obify:obify-production
```

The plugin starts the `obify` MCP server through `.mcp.json` and exposes the `obify-production` skill under the `obify` namespace.

## Maintenance

The canonical skill source for the Claude Code plugin is `skills/obify-production/SKILL.md`. When Obify adds or changes MCP tools, update that file and the MCP workflow docs together.
