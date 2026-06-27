# After Effects Template Import Plan

Goal: make downloaded After Effects templates usable through a simple creator command:

```powershell
obify templates import-ae "C:\Downloads\template.zip" --channel the-footnoted
```

The command should turn a downloaded AE template into an Obify template package, explain what was found, create a safe draft mapping, and register the template so episodes can use it in `hybrid` or `after_effects` mode.

## Product Promise

The user should not manually edit `template.library.yaml` for normal use.

The user should not need to know Obify's internal renderer names.

The user should see clear status:

```text
Template imported.
AE project found.
Render composition selected.
23 text layers found.
12 media placeholders found.
Draft mapping created.
Needs review before production trust.
Next: obify templates ae review ...
```

## Current Obify State

Already exists:

- `obify templates ae validate <package>`
- `obify templates ae trust <package> --confirm-license`
- `obify templates list <episode-or-channel>`
- `obify templates validate <episode-or-channel>`
- `template.obify.yaml` package contract
- `template.mapping.yaml` mapping contract
- `template.library.yaml` registry
- Nexrender job export from mapped AE packages
- `hybrid` and `after_effects` production modes

Missing:

- one command to import downloaded `.zip` templates
- safe extraction into channel template storage
- AE project discovery inside extracted folders
- composition/layer inspection
- automatic draft `template.obify.yaml`
- automatic draft `template.mapping.yaml`
- mapping report for humans
- registration into the channel template library
- clear README guidance

## Recommended User Flow

1. User downloads a template zip.

2. User imports it:

```powershell
obify templates import-ae "C:\Downloads\history-template.zip" --channel the-footnoted
```

3. Obify writes:

```text
content/channels/the-footnoted/templates/vendor/history-template/
  original/
  template.obify.yaml
  template.mapping.yaml
  import-report.json
  README.md
```

4. User reviews:

```powershell
obify templates ae validate content/channels/the-footnoted/templates/vendor/history-template
obify templates ae trust content/channels/the-footnoted/templates/vendor/history-template --confirm-license
```

5. User produces:

```powershell
obify produce content/channels/the-footnoted/videos/the-hidden-cost --production-mode hybrid
```

## Phase 1: Import Command Shell

Add:

```powershell
obify templates import-ae <zip-or-folder> --channel <channel-id>
```

Options:

```text
--channel <id>          Import into content/channels/<id>/templates/vendor/
--episode <path>        Optional later: import only for one episode
--id <template-id>      Override inferred template id
--name <name>           Override inferred display name
--tag <tag>             Add routing tags such as documentary, opener, lower-third
--force                 Replace an existing imported package
--dry-run               Inspect only; write no package
```

Behavior:

- resolve channel through `settings.content_root`
- reject missing channel with a helpful message
- create `templates/vendor/<template-id>/`
- accept `.zip` or already-extracted folder
- copy/extract into `original/`
- block path traversal during zip extraction
- write `import-report.json`

Acceptance:

- import command appears under `obify templates --help`
- zip extraction cannot write outside the destination
- missing channel returns `Run: obify init channel <channel>`

## Phase 2: AE File Discovery

Find candidate project files:

```text
*.aep
*.aepx
```

Rules:

- prefer `.aepx` if available because it can be inspected as text/XML
- otherwise use `.aep`
- reject if no AE project exists
- if multiple AE projects exist, pick the best candidate and report alternatives

Best-candidate scoring:

- path includes `main`, `render`, `project`, or template name
- file is near root of extracted template
- file is not inside preview/sample folders

Acceptance:

- import report lists selected AE project
- import report lists ignored alternatives
- missing AE project gives a clear error

## Phase 3: Inspection Provider Boundary

Create a provider boundary:

```text
src/obify/templates/ae_import.py
```

Contracts:

```text
AEImportRequest
AEImportResult
AEProjectCandidate
AEInspectionResult
AECompCandidate
AELayerCandidate
AESlotCandidate
```

Use two inspection paths:

1. Static `.aepx` inspector
   - parse XML/text when possible
   - extract comp and layer names
   - no After Effects launch required

2. After Effects script inspector
   - later or optional
   - run JSX inside installed After Effects
   - export comps, layers, types, durations, dimensions

Acceptance:

- `.aepx` fixture can produce comp/layer candidates
- binary `.aep` imports still create a package shell but mark mapping as `inspection_required`

## Phase 4: Draft Manifest Generation

Generate `template.obify.yaml`:

```yaml
version: 1
id: history-template
name: History Template
ae_project: original/path/to/template.aep
entry_comp: Main
render_mode: after_effects
nexrender:
  output_ext: mp4
slots: []
trust:
  reviewed: false
  license_confirmed: false
  source: C:\Downloads\history-template.zip
  user_supplied: true
```

Entry comp selection:

- prefer comp names containing `render`, `main`, `final`, `output`, `comp`
- prefer longest duration
- prefer 1920x1080 or 3840x2160

Acceptance:

- manifest validates with existing `load_package`
- trust defaults to false
- source path is recorded

## Phase 5: Draft Mapping Generation

Generate `template.mapping.yaml`:

```yaml
version: 1
template_id: history-template
render_comp: Main
render_modes:
  - after_effects
  - hybrid
slots:
  - slot_id: title
    kind: text
    comp: Main
    layer: Title
    required: true
  - slot_id: image_01
    kind: image
    comp: Main
    layer: Image Placeholder 01
    required: true
```

Layer classification:

- text layers -> `text`
- names containing `image`, `photo`, `media`, `placeholder`, `replace`, `drop` -> `image`
- names containing `video`, `footage`, `clip` -> `video`
- names containing `logo` -> `image`
- names containing `audio`, `music`, `sfx` -> `audio`
- unknown layers stay out of mapping but appear in report

Acceptance:

- mapping validates when enough layer data exists
- mapping report flags low-confidence slots
- mapping report tells user what must be reviewed

## Phase 6: Register Imported Template

Write/update channel library:

```text
content/channels/the-footnoted/templates/template.library.yaml
```

Register:

```yaml
templates:
  - id: history-template
    name: History Template
    renderer: after_effects
    tags:
      - after-effects
      - imported
    supports_scene: true
    supports_episode: false
    slots:
      - id: title
        kind: text
      - id: image_01
        kind: image
    metadata:
      package_path: vendor/history-template
      import_status: draft
```

Acceptance:

- `obify templates list <episode>` shows imported template
- `obify templates validate <episode>` succeeds for a valid draft package
- episode-level template routing can select the imported template in hybrid mode

## Phase 7: Human Review UX

Add:

```powershell
obify templates ae review <package>
```

Output:

```text
Template: History Template
Render comp: Main
Text slots: 23
Image slots: 12
Video slots: 4
Low-confidence slots: 3
Trust: not approved

Review these files:
- template.obify.yaml
- template.mapping.yaml
- import-report.json

Next:
obify templates ae validate <package>
obify templates ae trust <package> --confirm-license
```

Acceptance:

- creators get a readable explanation before trust
- trust command remains explicit and license-gated

## Phase 8: README And Scaffold Updates

Update generated channel README:

```text
Obify works without downloaded templates by using built-in layouts.

If you download an After Effects template:

1. Import it:
   obify templates import-ae "C:\Downloads\template.zip" --channel the-footnoted

2. Review the generated mapping:
   obify templates ae review templates/vendor/<template-id>

3. Validate it:
   obify templates ae validate templates/vendor/<template-id>

4. Trust it only after reviewing the license:
   obify templates ae trust templates/vendor/<template-id> --confirm-license

5. Produce with hybrid mode:
   obify produce videos/the-hidden-cost --production-mode hybrid
```

Do not use “normal templates” language in user docs.

Acceptance:

- README explains built-in layouts vs downloaded After Effects templates
- README does not ask normal users to edit `template.library.yaml`
- README states imported AE mappings must be reviewed before production use

## Phase 9: Real Template Smoke Test

Use one downloaded AE template as a smoke fixture.

Test:

```powershell
obify templates import-ae "<zip>" --channel provider-acceptance
obify templates ae validate <package>
obify templates ae trust <package> --confirm-license
obify templates list <episode>
obify produce <episode> --production-mode hybrid
```

Success criteria:

- package imports
- mapping exists
- template library registration exists
- Obify can route at least one scene to the imported AE template
- Nexrender handoff is written even if full execution is not enabled

## Phase 10: Future Automatic Mapping Polish

Later improvements:

- launch After Effects in inspection mode for `.aep`
- use JSX to export exact comp/layer IDs
- detect repeated modules and placeholder groups
- detect lower-thirds, openers, slideshows, timelines, logo reveals
- let Creative Director choose imported templates by scene type
- add `obify templates ae map --interactive` for manual correction

This phase should wait until the basic import flow is reliable.

## Final Definition Of Done

The implementation is complete when this works:

```powershell
obify init channel the-footnoted
obify templates import-ae "C:\Downloads\template.zip" --channel the-footnoted
obify init episode the-footnoted the-hidden-cost
obify templates list content/channels/the-footnoted/videos/the-hidden-cost
obify produce content/channels/the-footnoted/videos/the-hidden-cost --production-mode hybrid
```

And Obify can clearly explain:

- what AE file was imported
- what render comp it chose
- what slots it found
- what mapping needs review
- whether the package is trusted
- whether the template is available to episodes
- how to produce with it
