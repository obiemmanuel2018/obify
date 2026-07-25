# Obify

Obify helps you turn an idea into a finished YouTube-style video.

You give Obify the idea. Obify helps plan the story, write the script, prepare upload copy and thumbnail prompts, create or reuse media, generate thumbnail candidates, make voiceover timing, add motion, render the video, and review it.

The normal user flow is:

```text
idea -> plan -> prepare -> render -> review
```

You do not need to understand Python, virtual environments, or FFmpeg to start. Run the setup script and follow the messages.

## Install Obify

Open PowerShell in the Obify folder and run:

```powershell
.\setup.ps1
```

If PowerShell says scripts are blocked, run this once from the Obify folder:

```powershell
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```

If you want your channel files on another drive, tell setup where to put them:

```powershell
.\setup.ps1 -ContentRoot "D:\content"
```

That command does the boring setup work:

- checks that Python is installed
- creates Obify's private app environment
- installs Obify
- creates your private settings file
- checks FFmpeg
- shows the first command to run next

Your private settings file is created here:

```text
C:\Users\<you>\.config\obify\settings.yaml
```

That file is where your API keys go. It is not saved into git.

Setup installs the direct OpenAI and Anthropic model clients. For a manual editable
install, use:

```powershell
python -m pip install -e ".[models]"
```

## Use Obify

After setup, list the available CLI commands:

```powershell
.\obify.ps1 --help
```

When `obify` is installed on your PATH, you can also run:

```powershell
obify --help
```

The sections below show the normal channel and video workflow.

## Add Your Keys

After setup, open:

```text
C:\Users\<you>\.config\obify\settings.yaml
```

Paste your keys where the value is `null`.

For example:

```yaml
providers:
  openai:
    api_key: null
  fal:
    api_key: null
  elevenlabs:
    api_key: null
  tavily:
    api_key: null
```

Change only the `null` values. Keep the rest of the file structure.

## Discover And Create A Channel

For a guided, evidence-informed channel recommendation:

```powershell
.\obify.ps1 new-channel
```

Obify asks what you want to create and who it should serve, checks public YouTube
evidence, ranks up to eight channel directions, and shows three at a time. Type `more`
to continue or select several with commas. Matching fresh discoveries are reused unless
you pass `--refresh`.

To create a blank channel directly instead:

```powershell
.\obify.ps1 init channel hidden-cost
```

A channel is a folder for one YouTube channel or one content brand. Obify creates it with a `README.md` that explains the normal channel workflow.

## Create A Video

Inside a channel, a video is called an episode.

Example:

```powershell
.\obify.ps1 init episode hidden-cost why-you-cant-stop-checking-your-phone
```

Obify will create a video folder with:

- `input.md`
- `obify.yaml`
- `README.md`
- asset folders

Put your idea, notes, story, research, or long prompt into:

```text
input.md
```

If your idea is one sentence, that is fine.

If your idea is many pages, that is also fine.

## Make The Video

Run the four main commands in this order:

```powershell
.\obify.ps1 plan "D:\content\channels\hidden-cost\videos\why-you-cant-stop-checking-your-phone"
.\obify.ps1 prepare "D:\content\channels\hidden-cost\videos\why-you-cant-stop-checking-your-phone"
.\obify.ps1 render "D:\content\channels\hidden-cost\videos\why-you-cant-stop-checking-your-phone"
.\obify.ps1 review "D:\content\channels\hidden-cost\videos\why-you-cant-stop-checking-your-phone"
```

Use the path that Obify prints when it creates your episode. It may be different from the example above.

What each command means:

```text
plan     Obify thinks through the idea, writes the script plan, and prepares upload copy plus thumbnail prompts.
prepare  Obify creates voice timing, visuals, sound plans, thumbnail candidates, and assets.
render   Obify builds the video file.
review   Obify checks what was made and tells you what to inspect.
```

The final video is usually written under:

```text
videos/<your-video>/dist/final.audio.mp4
```

Upload-ready copy and thumbnail files are split like this:

```text
cache/plans/publish-package.json      structured title, description, tags, chapters, pinned comment, and thumbnail concepts
cache/assets/image/thumbnail-01.png   generated thumbnail candidates
cache/assets/image/thumbnail-02.png
cache/assets/image/thumbnail-03.png
dist/upload/publish.md                copy-and-paste upload notes
dist/upload/upload-handoff.json       machine-readable upload handoff
dist/upload/thumbnail.png             selected thumbnail copied from the cache
```

## Optional Motion Setup

Obify can add local cinematic motion to still images with DepthFlow.

To install the motion tools:

```powershell
.\setup.ps1 -Motion
```

To try GPU motion support:

```powershell
.\setup.ps1 -Motion -Gpu
```

GPU setup downloads a very large PyTorch package. It can take a long time. If it fails because the download is slow, run the same command again later.

## Updating Obify

When the code changes, run:

```powershell
.\setup.ps1
```

It will reuse the existing environment and update the install.

## What Goes Into Git

Git should contain:

- Obify source code
- setup scripts
- example settings
- documentation

Git should not contain:

- `.venv`
- `.da3-venv`
- API keys
- private settings
- downloaded/generated videos
- user channel content

## If Something Breaks

Run setup again:

```powershell
.\setup.ps1
```

If motion is the problem:

```powershell
.\setup.ps1 -Motion
```

If GPU motion is the problem:

```powershell
.\setup.ps1 -Motion -Gpu
```

If a provider key is the problem, open:

```text
C:\Users\<you>\.config\obify\settings.yaml
```

and check the key value.

## Developer Notes

For normal users, use `setup.ps1`.

For development:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
python -m pytest
```
