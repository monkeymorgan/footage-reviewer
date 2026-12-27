# Footage reviewer

Go through action cam footage quickly: watch, zoom, trim, crop, save the good parts, and move the rest to the Bin.
It runs on this Mac only and uploads nothing.

## Start

```bash
~/code-me/footage-reviewer/start
```

The page opens at http://127.0.0.1:8780. Press Ctrl+C in Terminal to stop it. It needs [uv](https://docs.astral.sh/uv/).

## Use

1. **Open a folder or a card.** Folders inside it are included. MP4, MOV and M4V files are listed.
2. **Go through the videos.** `K` keeps, `X` marks for the Bin, and both go on to the next video. Marking moves nothing. `F` plays at 2×, 4× or 8×.
3. **Zoom.** Scroll or pinch on the picture, and drag to move around. "Crop to this view" turns what you see into a crop.
4. **Trim.** Drag the yellow ends, or press `I` and `O` where the clip should start and end. `N` adds another clip from the same video.
5. **Crop.** `C` shows the box. Choose a shape or Free. Each clip has its own crop.
6. **Save.** `S` saves the clip to `exports/`. You can carry on while it saves. Every save is played through and checked before it counts as saved, and earlier files are never overwritten.
7. **Move to the Bin.** One question lists every marked video, with a warning if you trimmed or cropped something and didn't save it.

## What happens to your footage

- The originals are only read. The one exception is "Move to the Bin", which asks first.
- Nothing is ever deleted for good. "Put back" undoes it until you empty the Bin. If macOS blocks that, use Put Back in Finder's Bin.
- The space comes back only when you empty the Bin. For a card, the card must be connected when you do.
- If a file changed after you were asked, it is left alone.
- The camera's own small files for a video (`.LRV`, `.LRF`, `.THM`) go to the Bin with it, and come back with it.

## Good to know

- If the camera made a small copy, the page plays that, because it is smoother. `Q` switches to the original. Saves are always cut from the original.
- 1080p saves are H.264 with a short side of up to 1080. "Full detail" keeps every pixel of the crop, as HEVC. Nothing is enlarged. Both are compressed again, so they are not exact copies of the original.
- Saved clips are standard range. HDR footage can look flatter, and the page says so.
- Raw 360 files (`.insv`, `.360`) are not supported. Recordings that a camera split into several files are listed separately.
- Marks, trims and crops are kept in `data/`. `FOOTAGE_DATA`, `FOOTAGE_EXPORTS` and `PORT` can be changed.

## Parts

`core.py` names, crops and sizes · `video.py` reading and saving video · `mac.py` the Bin · `app.py` the local server · `static/` the page.
Tests use generated videos and a pretend Bin: run `./check`.

## Licence

[MIT](LICENSE)
