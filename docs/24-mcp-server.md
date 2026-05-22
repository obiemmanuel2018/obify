# Obify MCP Server

Obify exposes an optional MCP server so AI agents can operate production workflows through structured tools instead of parsing CLI output.

For Codex client configuration examples, see [MCP client setup](25-mcp-client-setup.md).

For users installing from the private GitHub repo, first authenticate with GitHub and then
install the optional MCP runtime into the Python environment the MCP client will use:

```powershell
python -m pip install "obify[mcp] @ git+https://github.com/obiemmanuel2018/obify.git@main"
```

For local development from a checkout, use an editable install instead:

```powershell
python -m pip install -e ".[mcp]"
```

Run the server:

```powershell
python -m obify.mcp.server
```

The MCP server uses the same settings discovery as the CLI. Tools also accept optional `settings_path` and `content_root` arguments when an agent needs to pin a specific workspace.

## Tool Surface

These tools prepare, inspect, lock, and generate a production through the same service layer used by the CLI.

- `initialize_config`: create user-level `settings.yaml`, `.env` template, and content root for first-run setup.
- `resolve_project`: resolve an episode slug or path to a video directory.
- `project_status`: report whether `story.md`, `script.md`, `plan.json`, and `manifest.yaml` exist.
- `list_channels`: list channels under the configured `content_root`.
- `channel_status`: inspect one channel and its episode count.
- `create_channel`: create a channel skeleton under `content_root/channels`.
- `rename_channel`: rename a channel folder slug; requires `force=true` when production artifacts exist.
- `update_channel_metadata`: update channel display metadata such as `channel.yaml` name.
- `list_episodes`: list episodes in a channel and their production file state.
- `create_episode`: create a new episode skeleton with `story.md` and `obify.yaml`.
- `rename_episode`: rename an episode folder slug and update `obify.yaml` slug; requires `force=true` when production artifacts exist.
- `update_episode_metadata`: update episode display metadata such as `obify.yaml` title.
- `write_story`: create or replace an episode `story.md`; replacing requires `force=true`.
- `read_story`: read the resolved `story.md`.
- `read_script`: read the resolved `script.md`.
- `develop_script`: develop `story.md` into `script.md`; supports `mode`, `dry_run`, and optional output path.
- `validate_script`: validate `script.md` before planning.
- `plan_production`: build `cache/planning/plan.json` from `script.md`.
- `compile_project_manifest`: compile `manifest.yaml` from the current plan.
- `plan_characters`: create or update `inputs/references/characters.yaml` from script character usage.
- `character_status`: inspect character-lock readiness.
- `list_character_references`: list candidate and approved reference files per character.
- `generate_character_references`: generate candidate character portraits.
- `approve_character_reference`: approve one candidate as the locked character reference.
- `generation_readiness`: inspect generated asset readiness.
- `estimate_generation_cost`: estimate pending generation cost from `manifest.yaml`.
- `plan_generation_assets`: list generated jobs that Obify would create.
- `generate_assets`: run one generation stage or the full generation pipeline.
- `render_readiness`: inspect whether generated/local assets can be assembled into the final video.
- `build_video`: render the final MP4 through the configured renderer.
- `quality_check`: inspect the rendered MP4 and write `cache/qa/report.json`.
- `production_status`: inspect final delivery readiness across plan, generation, characters, render, QA, and output.
- `production_report`: write the consolidated production report to `cache/production/report.json`.

## Agent Workflow

The expected story-to-manifest workflow is:

```text
list_channels
create_channel
update_channel_metadata
rename_channel
list_episodes
create_episode
update_episode_metadata
rename_episode
write_story
resolve_project
project_status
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

## Guardrails

`generate_character_references` can call paid providers, so non-dry runs require `confirm_paid_generation=True`. Use `provider_override="fake"` for local smoke tests.

`write_story` refuses to replace an existing `story.md` unless `force=true` is passed. Agents should ask before replacing a user's story.

`rename_channel` and `rename_episode` refuse to rename folders with production artifacts unless `force=true` is passed. Agents should use metadata update tools for display-name/title changes, and ask before physical renames that may affect generated cache, render output, or reports.

`approve_character_reference` refuses to replace an already approved lock unless `force=True` is passed. This keeps an AI agent from silently changing character continuity after stills or motion have been generated.

`generate_assets` can call paid providers, so non-dry runs require `confirm_paid_generation=True`. Agents should call `generation_readiness`, `estimate_generation_cost`, and `plan_generation_assets` first, show the result to the user, then pass confirmation only when the user approves the spend.

`generate_assets` supports `stage="all"`, `voiceover`, `stills`, `motion`, `music`, and `sfx`. Use `dry_run=True` for local planning, `provider_override="fake"` for smoke tests, and `max_cost_usd` to enforce a hard spend ceiling. By default, live generation also requires the manifest to come from the current plan; pass `allow_unapproved_plan=True` only for legacy or hand-authored manifests.

`build_video` defaults to the renderer configured in settings and supports `renderer="fake"` for smoke tests. By default it requires `manifest.yaml` to match the current production plan; pass `allow_unapproved_plan=True` only for legacy or hand-authored manifests.

`quality_check` requires a current render summary by default, so agents do not accidentally QA an old MP4. Use `allow_stale_render=True` only when intentionally inspecting a legacy render.

`production_status` is the final gate an agent should call before telling the user a video is delivery-ready. `production_report` persists the same status payload for handoff, audit, or release review.
