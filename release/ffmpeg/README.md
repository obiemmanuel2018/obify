# FFmpeg release input

Release owners place one independently audited build in each platform-specific CI input. Each input
must contain `ffmpeg`, `ffprobe`, and its corresponding licence notices. Obify accepts only an
LGPL-compatible build with its provenance, source-offer obligations, version, and SHA-256 recorded
in the generated release SBOM. The workflows intentionally do not download a binary from an
unverified third party.
