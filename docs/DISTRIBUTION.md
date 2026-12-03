# Install and reproduce the release

## Offline installation

Download the universal wheel and `SHA256SUMS` from the tagged GitHub Release. Verify the wheel locally using `sha256sum -c SHA256SUMS --ignore-missing` on Linux or `shasum -a 256 FILE` on macOS. PowerShell users can use `Get-FileHash -Algorithm SHA256 FILE`. Compare the complete digest. The wheel contains the runtime package and the `blendreceipt` console command. No runtime dependencies need downloading.

Install into your active virtual environment with `python -m pip install --no-index blendreceipt-1.0.0-py3-none-any.whl`. For a source checkout, `python -m blendreceipt --help` works without a build step.

## Rebuild

Use an empty virtual environment in a clean checkout of the release tag. These commands work in PowerShell, macOS and Linux with the environment's Python selected.

```sh
python -m pip install --only-binary=:all: --require-hashes -r requirements/build.txt
python tools/build_dist.py dist
python -m unittest discover -s tests -v
```

The first command needs access to the pinned Flit wheel; use `--no-index --find-links WHEEL_DIRECTORY` with a previously downloaded copy for an offline build. The builder creates a source tarball and a universal wheel twice, compares their SHA-256 hashes, and then writes the distribution files and checksums to a new directory. It uses a fixed timestamp unless `SOURCE_DATE_EPOCH` is supplied explicitly. Different compression-library releases can produce different compressed bytes; reproduce the same Python and zlib versions for byte-for-byte comparison across systems.

The release workflow runs native platform tests, functional headless browser/Tk checks, a genuine synthetic Blender probe, a locked build dependency advisory/digest check and a tracked-file credential/path scan. Its release job runs only on a version-marked main commit after the gates pass. It makes an annotated tag without replacing an existing tag and attaches the two verified distributions, the real synthetic Blender workshop ZIP and their checksum file. The synthetic workshop is generated on the ephemeral Blender runner. The release job downloads the uploaded release assets again and checks their names and bytes before publishing. User documents and private receipts are excluded.
