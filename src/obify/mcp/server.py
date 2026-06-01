from __future__ import annotations

from obify.mcp import tools


SERVER_NAME = "obify"


def create_server():
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError as exc:
        raise RuntimeError(
            "The MCP runtime is not installed. Install Obify with the MCP extra: "
            "`pip install -e .[mcp]`."
        ) from exc

    server = FastMCP(SERVER_NAME)

    server.tool()(tools.initialize_config)
    server.tool()(tools.list_channels)
    server.tool()(tools.channel_status)
    server.tool()(tools.create_channel)
    server.tool()(tools.rename_channel)
    server.tool()(tools.update_channel_metadata)
    server.tool()(tools.list_episodes)
    server.tool()(tools.create_episode)
    server.tool()(tools.rename_episode)
    server.tool()(tools.update_episode_metadata)
    server.tool()(tools.write_story)
    server.tool()(tools.resolve_project)
    server.tool()(tools.project_status)
    server.tool()(tools.read_story)
    server.tool()(tools.read_script)
    server.tool()(tools.develop_script)
    server.tool()(tools.validate_script)
    server.tool()(tools.plan_production)
    server.tool()(tools.compile_project_manifest)
    server.tool()(tools.prepare_project_presentation)
    server.tool()(tools.preview_project_presentation)
    server.tool()(tools.approve_project_presentation)
    server.tool()(tools.presentation_status)
    server.tool()(tools.sync_characters)
    server.tool()(tools.character_status)
    server.tool()(tools.list_character_references)
    server.tool()(tools.generate_character_references)
    server.tool()(tools.approve_character_reference)
    server.tool()(tools.generation_readiness)
    server.tool()(tools.estimate_generation_cost)
    server.tool()(tools.plan_generation_assets)
    server.tool()(tools.generate_assets)
    server.tool()(tools.render_readiness)
    server.tool()(tools.build_video)
    server.tool()(tools.quality_check)
    server.tool()(tools.production_status)
    server.tool()(tools.production_report)

    return server


def main() -> None:
    create_server().run()


if __name__ == "__main__":
    main()
