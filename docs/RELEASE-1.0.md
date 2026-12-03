# BlendReceipt 1.0.0

Prepare a portable Blender delivery on the sender's machine, then verify it independently on the recipient's. The offline CLI accepts folders and ZIPs, reads declared assets without extracting arbitrary entries, and writes evidence as JSON, CSV or a standalone HTML report.

- Compare revisions through JSON receipts and follow each linked file back to the owning blend.
- Declare HDRIs, explicitly enumerated UDIM/sequence members, packed claims, optional dependencies and inventory coverage with the versioned interchange. Existing v0.1 manifests and the original CLI invocation remain supported.
- Use the bilingual report viewer or the optional local Tk chooser. The default verification flow uses the Python standard library.
- For a trusted synthetic scene, explicitly select a local Blender executable to observe the active scene, camera and saved file version. The report records the runtime independently.

Download `blendreceipt-workshop-1.0.0.zip` for an openable, synthetic Blender delivery. Run `blendreceipt verify blendreceipt-workshop-1.0.0.zip` to inspect it offline. Download the universal wheel for an offline installation. The source distribution includes the tests, example generators and documentation. Verify the downloaded bytes against `SHA256SUMS`. See the README for launch commands and supported limits.
