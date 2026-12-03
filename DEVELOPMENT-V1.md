# BlendReceipt 1.0 release checklist

## Starting point

The release branch starts at v0.1 commit `1333a1c7ff0375439d412c7cfb7f25531e21d4d6`, tree `74c4f022ad5960b6bb2cb1ae64a4a31e7c4d1576`. Local main, origin/main, and the public main ref matched. The stable checkout contained its ignored synthetic v0.1 acceptance output. Build and test on the project-contained release worktree before advancing main by fast-forward.

## Gates

| Area | Evidence required |
| --- | --- |
| Sender | Read an existing declaration or bootstrap a sender manifest, hash declared files, produce repeatable ZIPs, preserve original bytes and reject an unsafe or conflicting destination. |
| Recipient | Verify old and new manifests in folders and ZIPs, distinguish observed bytes from declarations, optional findings from required failures, and portable names from case/Unicode collisions. |
| Interchange | Document the exact versioned fields, raw owner-relative path semantics, packed claims, partial inventories and enumerated UDIM/sequence members. |
| Reports | Save deterministic JSON, safe CSV and a standalone bilingual HTML viewer. Compare two receipts through the CLI, including duplicate dependency paths. |
| Operator | Test CLI help and common errors, graphical chooser, keyboard filters, progress/cancellation, browser opening and local-only operation. |
| Blender | Require opt-in and an explicitly trusted directory, disable embedded script execution, separate file version from runtime observations. Generate and inspect a real synthetic scene on a Linux runner. |
| Portability | Run the public entry points on genuine Windows, macOS and Linux runners and rerun them on the Mac's stable checkout after staging. |
| Release | Record benchmarks, check dependency and credential exposure, build and install reproducible distributions, verify archive contents, publish an annotated tag with checksums and verify the public main, tag and release assets. |

## Ownership

The verifier, package reader, sender, viewer, Blender probe and lifecycle tests have separate file owners. The release coordinator owns CLI dispatch, receipt comparison, packaging, release CI, documentation and final acceptance. Build only from synthetic inputs. Each area starts with a failing behavior check and reports any environment-specific skip.

## Verification record

The [cross-platform candidate run](https://github.com/cobalt-otter/blend-receipt/actions/runs/47023900625) exercised the CLI on Windows, macOS and Linux, the viewer with Chrome and Tk on Linux, and the metadata probe with Ubuntu Blender 4.0.2 (saved file format 4.0). The final workflow also rebuilds the sender ZIP twice, opens its actual assets from a second directory, and installs the source distribution offline. Each published release links its exact commit and annotated tag. [Release workflow history](https://github.com/cobalt-otter/blend-receipt/actions/workflows/ci.yml)
