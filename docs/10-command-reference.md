# Command Reference

Run commands from the obify software folder after activating the virtual
environment:

```powershell
cd "C:\Users\YourName\Desktop\Automation\obify"
.venv\Scripts\Activate.ps1
```

## Health Check

```powershell
obify doctor
```

Checks whether FFmpeg and FFprobe are available.

## Inspect

```powershell
obify inspect episode-folder-name
```

Fast preparation check. No render, no transcription, no agent call.

## Validate

```powershell
obify validate episode-folder-name
```

Checks the manifest and assets more deeply.

## Build

```powershell
obify build episode-folder-name
```

Renders the MP4.

Force a fresh render:

```powershell
obify build episode-folder-name --force
```

## QA

```powershell
obify qa episode-folder-name
```

Checks the rendered MP4.

## Batch Render

```powershell
obify batch channel-name
```

Renders all videos in a channel.

Stop on the first failure:

```powershell
obify batch channel-name --fail-fast
```

## List Channel State

```powershell
obify list channel-name
```

Shows which videos are rendered, skipped, or failed.

## Top-Level Options

Top-level options must appear before the command name.

Correct:

```powershell
obify --content-root C:/videos build my-video
```

Wrong:

```powershell
obify build my-video --content-root C:/videos
```

## Useful Daily Commands

```powershell
obify inspect episode-01-shiphrah-puah
obify validate episode-01-shiphrah-puah
obify build episode-01-shiphrah-puah --force
obify qa episode-01-shiphrah-puah
```
