#!/usr/bin/env python3
"""
Google Photos Takeout helper for building a chronological video.

Sorts an album's media into true capture order (using the photoTakenTime in
each Takeout .json sidecar, not filenames) and converts HEIC -> JPEG so the
files drop straight into iMovie / DaVinci Resolve.

SETUP:
    pip3 install -r requirements.txt
        (or: pip3 install pillow pillow-heif)
    (On macOS use python3/pip3; on Windows "python"/"pip" usually work.)

USAGE:
    python3 sort_and_convert_photos.py <takeout_folder> <output_folder> [options]

    Options:
      --keep-live-video   Also export the .mov/.mp4 half of Live Photos
                          (as "0001_..._live.mov" next to the still)
      --no-convert-heic   Skip HEIC->JPEG conversion, just rename/copy
                          (useful on Mac, since iMovie reads HEIC fine)
      --jpeg-quality N    JPEG quality for converted HEIC (default 95)
      --dry-run           Print the plan without copying/converting anything

WHAT IT DOES:
    - Walks the extracted Takeout folder for photos/videos.
    - Reads each file's matching .json sidecar for its real capture time,
      handling the several sidecar-naming schemes Takeout has used over the
      years (including the "counter moves into the .json name" duplicate case).
    - Groups Live Photo pairs (same base filename, image + video) so they
      count as one timeline item.
    - Writes everything into <output_folder> renamed by capture timestamp:
          2023-06-14_091502.jpg
          2023-06-14_091530.jpg
      so importing that folder into your NLE in name order == chronological
      order, regardless of the original filenames. (If two items share the
      same second, a _2/_3 suffix is added so nothing overwrites.)
    - For converted HEIC, bakes EXIF rotation into the pixels so editors that
      ignore the EXIF orientation flag still show the photo upright.
"""

import argparse
import json
import shutil
import sys
from pathlib import Path
from datetime import datetime

try:
    from PIL import Image, ImageOps
    import pillow_heif
    pillow_heif.register_heif_opener()
    HEIF_OK = True
except ImportError:
    HEIF_OK = False

VIDEO_EXTS = {'.mov', '.mp4', '.m4v'}
IMAGE_EXTS = {'.heic', '.heif', '.jpg', '.jpeg', '.png', '.gif', '.webp'}

# Takeout truncates the "...supplemental-metadata.json" suffix at various
# lengths depending on the total filename length, so we match on a prefix.
SUPPLEMENTAL_PREFIX = '.supplemental-met'


def _counter_variants(name: str):
    """Yield the media name and its 'moved counter' twin.

    Takeout names a duplicate's sidecar by moving the "(1)" counter to the end
    of the *original* name: media 'IMG_1234(1).HEIC' -> json base
    'IMG_1234.HEIC(1)'. We yield both spellings so either matches.
    """
    yield name
    stem, dot, ext = name.rpartition('.')
    if dot and stem.endswith(')') and '(' in stem:
        head, _, counter = stem.rpartition('(')
        if counter[:-1].isdigit():
            yield f"{head}.{ext}({counter}"


def find_json_for(media_path: Path):
    """Locate the Takeout .json sidecar for a media file, across naming schemes."""
    parent = media_path.parent
    for base in _counter_variants(media_path.name):
        # Exact, well-known spellings first.
        exact = [
            parent / (base + '.json'),
            parent / (base + '.supplemental-metadata.json'),
        ]
        for c in exact:
            if c.exists():
                return c
        # Truncated supplemental-metadata suffix (a Takeout quirk).
        for c in parent.glob(base + SUPPLEMENTAL_PREFIX + '*.json'):
            return c

    # Last resort: a sidecar named after the stem, but only if it's an
    # unambiguous match (guards against IMG_1 matching IMG_12).
    stem_json = parent / (media_path.stem + '.json')
    if stem_json.exists():
        return stem_json
    return None


def get_timestamp(media_path: Path):
    """Return the capture time as a Unix timestamp, with source for reporting."""
    j = find_json_for(media_path)
    if j:
        try:
            data = json.loads(j.read_text(encoding='utf-8'))
            for key in ('photoTakenTime', 'creationTime'):
                ts = data.get(key, {}).get('timestamp')
                if ts:
                    return int(ts), 'json'
        except Exception:
            pass
    # Fallback if no usable sidecar was found: the file's own modified time.
    return int(media_path.stat().st_mtime), 'mtime'


def group_live_photos(files):
    """Group same-basename image+video pairs (iPhone Live Photos) together.

    Keyed on (folder, lowercased stem) so identically named files in different
    Takeout subfolders don't collapse into one item.
    """
    groups = {}
    for f in files:
        key = (str(f.parent), f.stem.lower())
        groups.setdefault(key, []).append(f)
    return groups


def convert_heic(src: Path, dest: Path, quality: int):
    """Convert HEIC/HEIF to JPEG, baking EXIF rotation into the pixels."""
    with Image.open(src) as img:
        img = ImageOps.exif_transpose(img)  # rotate pixels upright, drop the flag
        img.convert('RGB').save(dest, 'JPEG', quality=quality)


def main():
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("input_folder", help="Folder with your extracted Takeout files")
    ap.add_argument("output_folder", help="Where to write the sorted/converted files")
    ap.add_argument("--keep-live-video", action="store_true",
                    help="Also keep the video half of Live Photos as a separate file")
    ap.add_argument("--no-convert-heic", action="store_true",
                    help="Skip HEIC->JPEG conversion, just rename/copy as-is")
    ap.add_argument("--jpeg-quality", type=int, default=95, metavar="N",
                    help="JPEG quality for converted HEIC (default 95)")
    ap.add_argument("--dry-run", action="store_true",
                    help="Show the plan without writing any files")
    args = ap.parse_args()

    in_dir = Path(args.input_folder)
    out_dir = Path(args.output_folder)
    if not in_dir.exists():
        print(f"Input folder not found: {in_dir}")
        sys.exit(1)

    convert = not args.no_convert_heic
    if convert and not HEIF_OK:
        print("NOTE: pillow-heif isn't installed, so HEIC files will be copied as-is.")
        print("      Run: pip install -r requirements.txt\n")
        convert = False

    all_media = sorted(
        f for f in in_dir.rglob('*')
        if f.is_file() and f.suffix.lower() in IMAGE_EXTS | VIDEO_EXTS
    )
    if not all_media:
        print("No media files found in", in_dir)
        sys.exit(1)

    groups = group_live_photos(all_media)

    items = []  # (timestamp, ts_source, primary_file, [extra_files])
    for group in groups.values():
        images = [f for f in group if f.suffix.lower() in IMAGE_EXTS]
        videos = [f for f in group if f.suffix.lower() in VIDEO_EXTS]
        primary = images[0] if images else videos[0]
        ts, source = get_timestamp(primary)
        extras = videos if (images and args.keep_live_video) else []
        items.append((ts, source, primary, extras))

    items.sort(key=lambda x: x[0])

    fallbacks = sum(1 for it in items if it[1] == 'mtime')
    print(f"Found {len(items)} chronological items.")
    if fallbacks:
        print(f"  ({fallbacks} had no JSON sidecar -> fell back to file modified time)")
    print(f"{'Writing to' if not args.dry_run else 'Would write to'} {out_dir} ...\n")

    if not args.dry_run:
        out_dir.mkdir(parents=True, exist_ok=True)

    used_names = set()
    for ts, source, primary, extras in items:
        base_name = datetime.fromtimestamp(ts).strftime('%Y-%m-%d_%H%M%S')
        # No index anymore, so guarantee uniqueness if two items share a second.
        if base_name in used_names:
            n = 2
            while f"{base_name}_{n}" in used_names:
                n += 1
            base_name = f"{base_name}_{n}"
        used_names.add(base_name)
        flag = '' if source == 'json' else '  [no sidecar: used mtime]'

        is_heic = primary.suffix.lower() in {'.heic', '.heif'}
        if is_heic and convert:
            dest = out_dir / f"{base_name}.jpg"
            print(f"  {dest.name}  <- {primary.name} (converted){flag}")
            if not args.dry_run:
                try:
                    convert_heic(primary, dest, args.jpeg_quality)
                except Exception as e:
                    fallback = out_dir / f"{base_name}{primary.suffix}"
                    print(f"    ! convert failed ({e}); copied original as {fallback.name}")
                    shutil.copy2(primary, fallback)
        else:
            dest = out_dir / f"{base_name}{primary.suffix.lower()}"
            print(f"  {dest.name}  <- {primary.name}{flag}")
            if not args.dry_run:
                shutil.copy2(primary, dest)

        for extra in extras:
            edest = out_dir / f"{base_name}_live{extra.suffix.lower()}"
            print(f"  {edest.name}  <- {extra.name} (live video)")
            if not args.dry_run:
                shutil.copy2(extra, edest)

    print()
    if args.dry_run:
        print("Dry run complete. Re-run without --dry-run to write the files.")
    else:
        print("Done. Import the output folder into iMovie / Resolve sorted by name.")


if __name__ == "__main__":
    main()
