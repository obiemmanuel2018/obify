# Owner YouTube OAuth

Obify securely connects a channel owner's Google account for read-only YouTube
analytics synchronization. OAuth connection is the first phase of owner analytics.

## What This Phase Adds

- One-time browser authorization for read-only YouTube access.
- Verification that Google returned the channel configured as `own_channel_id`.
- Refresh credentials stored in the operating system keyring.
- Secret-free connection metadata stored under the channel's analytics directory.
- Creator commands to connect, inspect, replace, and disconnect the account.

Analytics synchronization is implemented separately in
[Owner YouTube analytics synchronization](79-owner-youtube-analytics-sync.md).

## Google Cloud Setup

1. Enable **YouTube Data API v3** and **YouTube Analytics API** in the Google Cloud
   project.
2. Configure the OAuth consent screen.
3. Create an OAuth client with application type **Desktop app**.
4. Download the client JSON to the same private machine-level directory as global
   `settings.yaml`. Rename it to `youtube-oauth-client.json` for deterministic
   auto-detection.

With the normal Windows setup, these files are:

```text
C:\Users\<you>\.config\obify\settings.yaml
C:\Users\<you>\.config\obify\youtube-oauth-client.json
```

Obify also auto-detects Google's downloaded filename when it is the only valid Desktop
OAuth JSON in that directory. If several valid clients are present, Obify asks you to
choose instead of guessing.

You can still configure an explicit path in global `settings.yaml`:

```yaml
youtube:
  owner:
    client_secrets_file: C:/Users/YourName/.config/obify/youtube-oauth-client.json
```

Alternatively, set `OBIFY_YOUTUBE_OAUTH_CLIENT_SECRETS` to the file path.

Do not place the OAuth client JSON in a channel folder or commit it to source control.

## Channel Setup

Set the public ID of the channel you own in `strategy/market-profile.yaml`:

```yaml
own_channel_id: UC1234567890123456789012
```

Obify treats this as a strict identity check. Authorization fails without saving
credentials if Google does not return that exact channel.

## Creator Commands

```powershell
obify youtube connect <channel>
obify youtube sync <channel>
obify youtube status <channel>
obify youtube connect <channel> --replace
obify youtube disconnect <channel>
```

`connect` opens Google's consent page in the default browser. Sign in with the Google
identity that owns or manages the configured channel. A Brand Account may require
choosing the identity that manages the Brand channel.

Press `Ctrl+C` to cancel the browser wait. Obify closes without saving partial connection
state, and an abandoned callback expires automatically after five minutes.

Use `--client-secrets <path>` to override the configured client path for one command.
Use `--replace` only when intentionally replacing an existing connection.

`status --json` is prompt-free and never returns tokens or client secrets.
`disconnect` removes the stored refresh credential and connection metadata. It does not
delete imported analytics history or channel strategy.

## Security Model

Obify requests only:

- `https://www.googleapis.com/auth/youtube.readonly`
- `https://www.googleapis.com/auth/yt-analytics.readonly`

The refresh credential is stored by the Python keyring backend, which uses Windows
Credential Manager on Windows. The channel workspace stores only the channel ID, title,
scope names, connection time, and a non-secret credential reference.

## Current Boundary

Public market discovery continues to use the YouTube Data API key. Owner OAuth is a
separate read-only connection for the creator's own channel.

`obify youtube sync` now uses this connection to download normalized video performance
and audience geography snapshots. Manual YouTube Studio CSV imports remain available.

Synchronization stores evidence but does not silently change accepted strategy or
creator selections. The next phase integrates owner performance into `next-video`
ranking and creator-facing explanations.