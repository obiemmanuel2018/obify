# Character Continuity

Obify separates identity from casting:

- **Visual language** applies to every shot, including charts, maps, objects, environments, archive, and people.
- **Character registry** lists identities that are available for reuse.
- **Shot casting** decides which registered identities are actually visible in each clip.

A channel character is available, not mandatory. Obify may use it for a hook or human moment and leave it out of a diagram, map, interface, object, or environment shot. There is no usage quota. When the character is cast, its references enforce identity continuity.

- Channel characters are recurring identities available across episodes.
- Episode characters are manually supplied for one video.
- Generated characters are detected during planning and get references before visual generation.
- Generic characters are one-off background people and do not receive reference images.

References do not need a separate approval flag. A reference is usable when the file exists and the character is not `rejected`. If you dislike a generated reference, delete the cached file to regenerate it, or set the character status to `rejected` to stop regeneration until you reset it.

## Channel Character

Put a recurring character at channel scope. Reference paths are resolved from the channel root. The normal configuration is intentionally small:

```yaml
characters:
  channel:
    viewer:
      description: Recurring audience avatar for cross-border finance stories.
      reference_images:
        - assets/characters/viewer/character.png
```

Nesting under `characters.channel` implies channel scope and strong identity continuity. Obify derives readiness, status, and a stable reference-set identity. Advanced fields such as `lock`, `status`, `version`, aliases, traits, wardrobe, age, setting, reference counts, and reference styles remain supported when needed.

To create a channel with no recurring identity yet:

```yaml
# Characters listed here are available across episodes.
# Obify decides when they should appear.
characters:
  channel: {}
```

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

Story and scene metadata provide `candidate_character_ids`; they do not confirm that a character is visible. The Visual Director returns `visible_character_ids` for each clip. An empty list explicitly means the shot has no continuity-managed character.

When Visual Director output exists, Character Planning builds appearances and references exclusively from this final per-clip cast. Script and clip metadata may enrich descriptions but cannot add a candidate back into a shot.

- Repeated or multi-scene characters become `generated` with `lock: soft`.
- One-off characters become `generic` with `lock: none`.
- Channel characters are never auto-cast from generic narration words such as "viewer" or "you."
- Without a Visual Director, explicitly supplied clip casts remain authoritative; named episode candidates may be inferred only from that clip's narration and visual brief.
- A clip with an empty cast needs no references and passes continuity as ready.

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
    model: openai/gpt-image-2
    reference_model: openai/gpt-image-2/edit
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
