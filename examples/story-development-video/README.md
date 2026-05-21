# Story Development Example

This example starts from a rough `story.md` instead of a finished production
script.

Free local script generation:

```powershell
obify script develop examples/story-development-video/story.md --mode deterministic
```

Free smoke check:

```powershell
obify script smoke
```

Agent script generation:

```powershell
obify script develop examples/story-development-video/story.md
```

Then validate and plan:

```powershell
obify script validate examples/story-development-video
obify plan examples/story-development-video
```

The default agent run may call the configured LangChain model provider and can
cost money. The deterministic command is safe for local testing.
