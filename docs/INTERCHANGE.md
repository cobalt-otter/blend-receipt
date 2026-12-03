# BlendReceipt interchange

A delivery has a UTF-8 JSON manifest named `blendreceipt.json` at the root of a ZIP or unpacked directory. The manifest points to a second UTF-8 JSON file containing the dependency inventory. Both documents carry a `schema_version`. A UTF-8 byte-order mark is accepted.

## Delivery manifest

The manifest fields are the same in versions 1 and 2. The example uses version 2.

```json
{
  "schema_version": 2,
  "main_blend": {"path": "scenes/shot.blend"},
  "references": [{"path": "references/layout.png"}],
  "blender_version": "4.3.1",
  "camera": "Shot Camera",
  "dependencies": "metadata/dependencies.json"
}
```

| Field | Meaning |
| --- | --- |
| `schema_version` | Integer `1` or `2`. |
| `main_blend` | Required main scene. The package-relative `path` ends in `.blend`. |
| `references` | Array of required reference files with package-relative `path` values. Use `[]` when empty. |
| `blender_version`, `camera` | Nonempty author declarations. |
| `dependencies` | Path to the separate inventory relative to the package root. |

The main scene and each reference may also specify `sha256` as 64 hexadecimal characters. A matching digest verifies the bytes read from the package. The optional trusted Blender probe supplies evidence for the saved Blender version and active scene camera.

## Dependency inventory v2

```json
{
  "schema_version": 2,
  "completeness": "partial",
  "dependencies": [
    {
      "kind": "hdri",
      "owner": "scenes/shot.blend",
      "path": "//lighting/interior.exr",
      "aliases": ["//old_lighting/interior.exr"]
    },
    {
      "kind": "texture",
      "owner": "scenes/shot.blend",
      "path": "//textures/paint.<UDIM>.png",
      "role": "udim",
      "members": [
        {"path": "//textures/paint.1001.png"},
        {"path": "//textures/paint.1002.png"}
      ]
    },
    {
      "kind": "texture",
      "owner": "libraries/props.blend",
      "path": "//textures/mask.png",
      "required": false
    },
    {
      "kind": "texture",
      "owner": "scenes/shot.blend",
      "path": "//textures/decals.png",
      "storage": "packed"
    },
    {
      "kind": "library",
      "owner": "scenes/shot.blend",
      "path": "//../libraries/props.blend"
    }
  ]
}
```

`completeness` is mandatory in v2. Use `complete` when the producer asserts that the inventory covers the delivery, `partial` for known gaps, or `unknown` when coverage is uncertain. The tool reports the producer's declaration and emits a warning for partial or unknown coverage. An empty `dependencies` array is valid.

| Dependency field | Meaning |
| --- | --- |
| `kind` | `texture`, `hdri`, or `library`. |
| `owner` | Root-relative path of the owning `.blend`. This supplies the lookup base. Include a separate library dependency to check the bytes of a linked owner. |
| `path` | Exact file path or the label for an enumerated group. |
| `sha256` | Optional digest for a single file. With `members`, put digests on the individual members. |
| `required` | Boolean. Defaults to `true`. Optional missing files and checksum mismatches still appear in the report. |
| `storage` | `file` by default, or `packed` for an author-declared embedded asset. Packed checks use location `packed` and status `found_unverified`. |
| `aliases` | Optional array of original path spellings for reference. Exact lookup uses the listed path or member path. |
| `role` | Optional `udim` or `sequence` label. |
| `members` | Optional nonempty array of concrete `{"path": "...", "sha256": "..."}` objects. The group’s owner, required flag, storage, role, and aliases apply to each member. |

For v2 inventories, each owning path receives a warning if the regular `.blend` is absent from the package or the path is absent from the main and library file declarations. Owner warnings are independent of asset checksums, so a matching digest still verifies the asset bytes. The report lists up to 100 affected owning paths in sorted order and gives a count for any remaining paths.

Enumeration uses the listed paths in order. The report emits one check per member and preserves the group's `path` as `group_path`. Each check includes its own `path`. A group label without `members` is inspected as a literal path. Duplicate concrete paths within a group are rejected.

Use forward slashes in package names. Dependency paths with Blender’s `//` prefix and plain relative dependency paths resolve from the owning file's directory. The manifest, dependency inventory path, and owners are rooted at the package root. Windows drive paths, backslash-based UNC paths, Unix absolute paths, and paths that traverse outside the root are reported as sender-disk paths. Lookup uses exact spelling. Portability warnings identify names that can collide after case folding or Unicode normalization.

## v1 compatibility

A v1 inventory is `{"schema_version": 1, "dependencies": [...]}` with `texture` and `library` entries containing `owner`, `path`, and an optional `sha256`. These are required file checks and inventory coverage is `unknown`. The manifest and inventory versions can be chosen independently. The receipt’s `schema_version` follows the manifest.

## Recording a tracer inventory

A Blender Asset Tracer export or another external dependency scan can be converted to this interchange. For each observed reference, keep the original Blender path, record the package-relative owning `.blend`, and give the reference its matching kind. For UDIM tiles and image sequences, enumerate the concrete member paths exposed by the tracer. Add provided digests when the conversion process can measure the exact package bytes. Set `completeness` to match the coverage supported by the source. The CLI checks these records against the provided package without parsing `.blend` data for dependencies.

## Receipt and input bounds

The JSON receipt includes `inventory_completeness`, an ordered `warnings` array, and `checks` in declaration order. Local file checks include their canonical `resolved_path`. A supplied SHA-256 appears as `expected_sha256`. A completed measurement appears as `actual_sha256`. When either document uses version 2, asset checks include `required` and `storage`, plus group or alias fields when provided. Claim checks describe the author declaration and the Blender evidence when available.

Each inventory document is limited to 4 MiB. An interchange can list up to 4,096 references, 8,192 dependency records, 2,048 members per group, 32 aliases per dependency, and 20,000 expanded asset checks. Expanded path and alias text is limited to 16 MiB. Paths have a 2,048-byte UTF-8 limit and resolved paths can have up to 32 components. Version 2 rejects unknown fields, malformed values, and ambiguous group definitions. Duplicate object keys and integer tokens longer than 100 digits are rejected in either version.

The ZIP reader supports stored and Deflate members, including single-disk ZIP64. A package can contain up to 20,000 entries, with a 16 GiB limit per file and 64 GiB across files. ZIP central-directory metadata is limited to 32 MiB.

One inspection can hash up to 8 GiB of file contents. A path is measured once even if used by several declarations. Files too large for the remaining budget produce presence-only results with a warning. The inspection continues to report missing files and to measure smaller files within the available budget.
