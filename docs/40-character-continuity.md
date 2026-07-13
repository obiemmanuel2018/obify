# Character Continuity

Obify supports a hybrid character-continuity model:

- Channel characters are recurring identities, such as the audience avatar.
- Episode characters are manually supplied for one video.
- Generated characters are detected during planning and get references before visual generation.
- Generic characters are one-off background people and do not receive reference images.

References do not need a separate approval flag. A reference is usable when the file exists and the character is not `rejected`. If you dislike a generated reference, delete the cached file to regenerate it, or set the character status to `rejected` to stop regeneration until you reset it.

## Channel Character

Put a recurring character at channel scope. Reference paths are resolved from the channel root.

```yaml
characters:
  channel:
    viewer:
      lock: high
      aliases:
        - you
        - the viewer
      description: Recurring audience avatar for cross-border finance stories.
      traits:
        - practical
        - curious
        - globally mobile
      reference_images:
        - assets/characters/viewer/v1/front.png
      reference_set_id: viewer-v1
      reference_count: 1
      reference_styles:
        - front portrait
```

Use `lock: high` when the face or identity must stay stable. High-lock characters must have ready reference images before scene generation.

## Episode Character

Put one-video documentary characters at episode scope. Reference paths are resolved from the episode root.

```yaml
characters:
  episode:
    bank_clerk:
      lock: soft
      description: Professional clerk behind a remittance counter.
      traits:
        - calm
        - procedural
      wardrobe: blue bank uniform
      reference_count: 2
```

If no reference images exist, Obify can generate them during prepare when the character appears in visual requests.

## Automatic Characters

When a script, clip, or asset request carries `character_ids`, Obify creates missing character profiles during character planning.

- Repeated or multi-scene characters become `generated` with `lock: soft`.
- One-off characters become `generic` with `lock: none`.
- Visual requests inherit character IDs from their clip appearance plan, so a request with only `clip_id` can still receive the right references.

## Lifecycle Rules

- Existing generated reference files are reused.
- Deleted generated reference files are removed from the active registry and regenerated.
- Manual reference paths must exist; missing manual files fail fast.
- `status: rejected` prevents automatic regeneration.
- Legacy `approved: true` is accepted for compatibility, but continuity uses `status` plus file existence.

Generated references are stored predictably:

```text
cache/assets/characters/<character_id>/v<version>/reference-01.png
cache/assets/characters/<character_id>/v<version>/reference-02.png
```

## Provider Routing

Fal reference routing is configured under generation settings:

```yaml
generation:
  image:
    provider: fal
    model: fal-ai/flux-2
    reference_model: fal-ai/flux-pro/kontext/multi
    reference_argument: image_urls
    reference_mode: list
    max_reference_images: 4
    arguments:
      image_size:
        width: 1536
        height: 1024
      output_format: png
      num_images: 1
      num_inference_steps: 4
```

When more references are available than the provider can use, Obify selects one reference per visible character first, then fills remaining slots with extra angles.

## Acceptance

Run the production acceptance matrix after prepare/produce:

```powershell
obify acceptance matrix <episode>
```

The matrix includes `character_continuity`. It passes when continuity proof is ready or advisory, and fails only when continuity is blocked, such as a high-lock character without a ready reference.
