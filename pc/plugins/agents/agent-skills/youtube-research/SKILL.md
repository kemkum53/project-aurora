---
name: youtube-research
description: Researching a product or topic from YouTube videos without a browser, using yt-dlp for search, transcripts and comments. Use when the user wants video reviews, transcripts or YouTube comments analysed.
---

# YouTube research with yt-dlp

`yt-dlp` and `ffmpeg` are installed and on PATH. No browser is needed: do not open YouTube
tabs for research (they pile up on the user's screen). Work in a fresh folder under
`%TEMP%\yt-<topic>` and delete it at the end.

## Find videos

```powershell
yt-dlp "ytsearch8:Fifine A8 microphone review" --flat-playlist --print "%(id)s | %(title)s | %(view_count)s | %(duration_string)s"
```

Search with a few wordings (`review`, `mic test`), prefer recent videos with many views
and real tests over unboxings.

## Transcripts

First see what exists: `yt-dlp --list-subs <url>`. Prefer subtitles written by the uploader
over automatic ones; take automatic ones only when there are none.

```powershell
yt-dlp --skip-download --write-auto-subs --write-subs --sub-langs "en" --sub-format vtt -o "%(id)s" https://www.youtube.com/watch?v=<id>
```

Read the `.vtt` files: strip the header, timestamps and tags, and drop repeated lines
(automatic subtitles repeat every line two or three times as it scrolls). Look for what the reviewers
measured or heard: room noise, distance, keyboard and fan noise, build problems.

## Comments

```powershell
yt-dlp --skip-download --write-info-json --write-comments --extractor-args "youtube:max_comments=300,all,100" -o "%(id)s" https://www.youtube.com/watch?v=<id>
```

The comments are in `<id>.info.json` under `comments` (text, like_count). Read the most liked
ones and search the rest for complaints (noise, hiss, crackle, broke, returned).

## Report

Give the ranking with the reason in one or two sentences, and the main complaint found for
each pick. Say how many videos and comments you read.
