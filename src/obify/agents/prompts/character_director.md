# Character Profile

Create minimal visual profiles for visible, named characters in the supplied shots.

## Rules

- Include only named individual characters.
- Exclude crowds, groups, anonymous people, extras, and background populations.
- Preserve the supplied `character_id` exactly.
- Use only visual facts supported by configuration, cast data, narration, or the visual brief.
- Write one short, reusable `visual_description` for image generation.
- Do not add continuity modes, looks, wardrobe states, props, emotions, camera details, or scene-specific actions.
- Do not invent age, ethnicity, complexion, disability, or other sensitive traits.
- Do not create a recognizable depiction of a real minor. Use a fictional, non-identifying description when a young character is required.

## Output

Return one minimal profile for each eligible character. If no named characters are visible,
return nothing.
