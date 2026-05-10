# Troubleshooting

Start with the command that failed, then find the matching issue below.

## `obify` Is Not Recognized

Cause:

The virtual environment is probably not active.

Fix:

```powershell
cd "C:\Users\YourName\Desktop\Automation\obify"
.venv\Scripts\Activate.ps1
```

Then try:

```powershell
obify --help
```

## PowerShell Blocks `Activate.ps1`

Cause:

PowerShell script execution is restricted.

Fix:

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

Close PowerShell, open it again, then activate the environment.

## FFmpeg Not Found

Check:

```powershell
obify doctor
```

If FFmpeg is missing, make sure `C:\ffmpeg\bin` is in your Windows `Path`.

Close PowerShell and open a fresh window after changing `Path`.

## No Manifest Found

Error usually means obify found the episode folder, but there is no
`manifest.yaml` inside it.

Check:

- Is the episode folder name correct?
- Is the file named exactly `manifest.yaml`?
- Did Windows hide the extension and save it as `manifest.yaml.txt`?

## Missing Voiceover, Image, Clip, or Music

Cause:

A path in `manifest.yaml` does not match a real file.

Fix:

- Open the episode folder.
- Find the real file.
- Compare the real path to the manifest path.
- Fix spelling, folder name, or file extension.

## YAML Parse Error

Cause:

The manifest formatting is invalid.

Common causes:

- Tabs instead of spaces
- Missing colon
- Bad indentation
- List item missing `-`
- Text containing a colon that should be quoted

Fix:

Copy a working scene block and edit it carefully.

## Video Name Is Ambiguous

Cause:

Two channels have a video folder with the same name.

Fix:

Use the full path to the video folder, or rename one episode folder.

## Music Is Too Loud

Lower `volume_db`.

Try:

```yaml
volume_db: -18
```

If still too loud, try `-22`.

## Image Looks Stretched or Cropped

Use `fit`.

Fill the frame:

```yaml
fit: cover
```

Show the whole image:

```yaml
fit: contain
```

For YouTube landscape, prepare images close to `1920x1080`.

## Render Succeeds But Video Feels Weak

This is usually not a software problem.

Review:

- Script hook
- Voiceover performance
- Image quality
- Music choice
- Scene pacing
- Whether visuals match narration

Use [YouTube-ready quality checklist](08-youtube-ready-quality.md).
