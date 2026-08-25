# Obify private-beta release assets

`build_runtime.py` must run on the target operating system. It accepts only a locally supplied,
audited FFmpeg directory containing `ffmpeg`, `ffprobe`, and the corresponding LGPL licence
notices. Do not download an unreviewed build during packaging.

The Windows workflow creates a signed installer candidate from this staged runtime. The Windows
signing certificate, its password, and the private-release signing key are GitHub environment
secrets; they are intentionally not represented in this repository.
