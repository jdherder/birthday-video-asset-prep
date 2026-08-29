# Birthday Video Asset Prep

Turn a Google Photos album into a flat folder of files that drop straight into
**iMovie** or **DaVinci Resolve** — already in true chronological order, with
iPhone **Live Photos** and **HEIC** handled automatically.

## The problem this solves

Downloading an album one photo at a time from the Google Photos web UI is the
slow path, and it creates two headaches:

- **Live Photos** come down as a zip containing the still + the motion clip,
  which is fiddly to import.
- **HEIC** stills have to be converted by hand before Windows/Resolve will read
  them.

And sorting by filename is unreliable — photos from different devices or imports
often have overlapping or out-of-order filenames even when Google Photos shows
them in the right order.

## The better approach: Google Takeout + this script

**Google Takeout** exports the whole album at once with a `.json` sidecar per
file that carries the real capture time (`photoTakenTime`). This script reads
those timestamps, sorts everything, renames each file by its capture timestamp,
and converts HEIC → JPEG in one pass. Because editors import a folder in
filename order, name order then *is* chronological order.

### 1. Export the album from Takeout

1. Go to [takeout.google.com](https://takeout.google.com) signed into the
   account that owns the album. Click **Deselect all**.
2. Scroll to **Google Photos**, check it, then click **All photo albums
   included**, uncheck everything, and check just your album.
3. Choose **.zip** as the file type and a max archive size (e.g. 2 GB — Takeout
   splits into multiple parts if the album is bigger).
4. Click **Create export**. For ~100 items this finishes in minutes to about an
   hour; you'll get an email with the download link.
5. **Extract all** the zip parts into a single folder. You'll see your media
   plus a matching `.json` file for each item.

### 2. Sort + convert with the script

Install the dependencies (Python 3.8+):

```bash
pip3 install -r requirements.txt
```

> On macOS the commands are `python3` / `pip3` (plain `python` usually isn't
> installed). On Windows you'll typically use `python` / `pip` instead.

Run it, pointing at the extracted Takeout folder and an output folder:

```bash
python3 sort_and_convert_photos.py "path/to/extracted/takeout" "path/to/output"
```

You'll get a flat folder like:

```
2023-06-14_091502.jpg
2023-06-14_091530.jpg
2023-06-15_143310.mp4
...
```

Each file is named by its capture timestamp (`YYYY-MM-DD_HHMMSS`), so sorting
the folder by name is chronological order. If two items were captured in the
same second, a `_2` / `_3` suffix is added so nothing overwrites.

Drag the whole output folder into iMovie or Resolve, sort by name, and it's in
order.

## Options

| Flag | What it does |
| --- | --- |
| `--no-convert-heic` | Skip HEIC → JPEG. Handy on Mac, where iMovie reads HEIC natively (no quality loss). |
| `--keep-live-video` | Also export the motion half of each Live Photo as `..._live.mov` next to the still. |
| `--jpeg-quality N` | JPEG quality for converted HEIC (default `95`). |
| `--dry-run` | Print the planned renames without writing anything. |

```bash
# Mac / iMovie: keep HEIC as-is, but also pull in the Live Photo clips
python3 sort_and_convert_photos.py takeout/ output/ --no-convert-heic --keep-live-video

# Preview the ordering first, write nothing
python3 sort_and_convert_photos.py takeout/ output/ --dry-run
```

## Notes & gotchas

- **HEIC orientation:** converted JPEGs have the EXIF rotation baked into the
  pixels, so editors that ignore the orientation flag still show them upright.
- **Sidecar naming:** Takeout has changed its `.json` naming several times. The
  script handles the common schemes, including the truncated
  `.supplemental-metadata.json` suffix and the duplicate case where the `(1)`
  counter moves into the sidecar name (`IMG_1234(1).HEIC` →
  `IMG_1234.HEIC(1).json`).
- **Fallback:** if an item genuinely has no readable sidecar, the script falls
  back to the file's modified time and prints how many items that affected, so
  you can spot-check the ordering.
- **Live Photos** are grouped by shared base filename so the still + motion clip
  count as one timeline item (the still's timestamp orders the pair).

## Repo layout

```
sort_and_convert_photos.py   # the tool
requirements.txt             # pillow, pillow-heif
.gitignore                   # keeps your actual media out of git
```

Your photos, videos, Takeout zips, and output folders are gitignored — this repo
is just the tooling.
