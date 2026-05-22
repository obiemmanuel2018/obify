# MCP Client Setup

Use these examples after installing Obify with the MCP extra:

```powershell
python -m pip install "obify[mcp] @ git+https://github.com/obiemmanuel2018/obify.git@main"
```

For local development from a checkout, use:

```powershell
python -m pip install -e ".[mcp]"
```

The examples run the MCP server as a Python module. The `python` command must resolve to
the environment where Obify is installed.

## Codex

Codex configures MCP servers in `~/.codex/config.toml`.

```toml
[mcp_servers.obify]
command = "python"
args = ["-m", "obify.mcp.server"]
enabled = true
env_vars = [
  "FAL_KEY",
  "ELEVENLABS_API_KEY",
]
```

Then restart Codex and inspect MCP tools from the client. Keep paid provider API keys in your shell environment, not in the config file.

## Claude Code

Add Obify as a local stdio MCP server:

```powershell
claude mcp add --transport stdio obify -- python -m obify.mcp.server
```

For a project-scoped JSON setup, use `.mcp.json`:

```json
{
  "mcpServers": {
    "obify": {
      "type": "stdio",
      "command": "python",
      "args": [
        "-m",
        "obify.mcp.server"
      ],
      "env": {}
    }
  }
}
```

Then restart Claude Code or run `/mcp` inside Claude Code to confirm the server is connected.

## Agent Instructions

After connecting the MCP server, install the Claude Code plugin in `plugins/claude-code`, install the Codex plugin in `plugins/codex/obify`, or give the client the operating guide from the matching plugin skill. This tells the agent which tools to call, when to ask for paid-generation approval, and when a production is actually complete.

## Tool Flow

Once connected, agents should follow the MCP workflow documented in [Obify MCP Server](24-mcp-server.md):

```text
resolve_project
read_story
develop_script
validate_script
plan_production
plan_characters
character_status
generate_character_references
approve_character_reference
compile_project_manifest
generation_readiness
estimate_generation_cost
plan_generation_assets
generate_assets
render_readiness
build_video
quality_check
production_status
production_report
```

Live generation remains guarded. Agents must inspect readiness and cost first, then pass `confirm_paid_generation=True` only after the user approves the spend.
