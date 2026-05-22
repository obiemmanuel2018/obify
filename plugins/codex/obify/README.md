# Obify Codex Plugin

This plugin turns Codex into an Obify production operator: a story-to-video assistant that can develop raw stories into cinematic scripts, plan scenes, prepare character locks, control generation spend, render MP4s, and report final delivery readiness through the `obify` MCP server.

It follows the Codex plugin structure:

```text
plugins/codex/obify/
  .codex-plugin/
    plugin.json
  .mcp.json
  skills/
    obify/
      SKILL.md
```

The plugin root is `plugins/codex/obify` so the folder name matches the plugin manifest name, while still keeping Codex-specific packaging under `plugins/codex/`.

## Install From Private GitHub

Users need access to the private GitHub repo before installing the marketplace or runtime:

```powershell
gh auth login
git ls-remote https://github.com/obiemmanuel2018/obify.git
```

Add the Obify plugin marketplace to Codex:

```powershell
codex plugin marketplace add https://github.com/obiemmanuel2018/obify.git --ref main
```

Install the Obify MCP runtime into the Python environment Codex will use:

```powershell
python -m pip install "obify[mcp] @ git+https://github.com/obiemmanuel2018/obify.git@main"
```

Restart Codex, then install or enable the Obify plugin from the added marketplace.

The MCP config starts the server with:

```text
python -m obify.mcp.server
```

That means users do not need to clone the repo manually for Codex to run the MCP server.
They only need GitHub access and a Python environment where the package above is installed.

## Local Development

For development against a local checkout:

```powershell
git clone https://github.com/obiemmanuel2018/obify.git
cd obify
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[mcp]"
```

Then make sure Codex launches with that environment's `python` first on `PATH`, or install
the package into the default Python environment Codex already sees.

## Local Install

Use this plugin from a local marketplace or install it directly through Codex plugin tooling once local plugin installation is enabled in your Codex environment.

The repo-local marketplace entry is in:

```text
.agents/plugins/marketplace.json
```

The plugin bundles:

- `skills/obify/SKILL.md` for agent behavior.
- `.mcp.json` for the local Obify MCP server.

## Maintenance

When Obify adds or changes MCP tools, update:

- `skills/obify/SKILL.md`
- `docs/26-mcp-agent-workflow.md`
- MCP service/tool tests
