# Obify Codex Plugin

This plugin teaches Codex how to operate Obify through the `obify` MCP server.

It follows the Codex plugin structure:

```text
plugins/codex/obify/
  .codex-plugin/
    plugin.json
  .mcp.json
  skills/
    obify-production/
      SKILL.md
```

The plugin root is `plugins/codex/obify` so the folder name matches the plugin manifest name, while still keeping Codex-specific packaging under `plugins/codex/`.

## Prerequisites

Install Obify with the MCP extra in the Python environment Codex will use:

```powershell
pip install -e .[mcp]
```

The `obify-mcp` command must be available on `PATH` when Codex starts.

## Local Install

Use this plugin from a local marketplace or install it directly through Codex plugin tooling once local plugin installation is enabled in your Codex environment.

The repo-local marketplace entry is in:

```text
.agents/plugins/marketplace.json
```

The plugin bundles:

- `skills/obify-production/SKILL.md` for agent behavior.
- `.mcp.json` for the local Obify MCP server.

## Maintenance

When Obify adds or changes MCP tools, update:

- `skills/obify-production/SKILL.md`
- `docs/26-mcp-agent-workflow.md`
- MCP service/tool tests
