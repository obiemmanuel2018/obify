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

## First-Run Configuration

After the MCP server is available, the agent can call:

```text
initialize_config
```

This creates `~/.config/obify/settings.yaml`, `~/.config/obify/.env`, and the
default content root. The user should fill provider keys into `.env` locally,
then restart Codex so the MCP server reloads configuration. See
[Configuration setup](26-configuration-setup.md) for the full workflow.

## Agent Instructions

After connecting the MCP server, install the Codex plugin in `plugins/obify` or give Codex the operating guide from `plugins/obify/skills/obify/SKILL.md`. This tells the agent which tools to call, when to ask for paid-generation approval, and when a production is actually complete.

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
