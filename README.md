# douyin-dl

Download Douyin videos in the best quality they come in, from the command line.

```
douyin-dl https://v.douyin.com/Ean-LgbPdn0
```

```
https://v.douyin.com/Ean-LgbPdn0
  Post 7693142581953405603: looking it up in a throwaway Chrome session
  害怕你的眼泪没人为你抹去。 宝贝，希望你下次流泪也是因为幸福
  by 洪世贤小号, 13.9 s
  Getting the source upload, HEVC 1920x1080, 4.45 Mbps (7.8 MB)
  Saved downloads/20261005_害怕你的眼泪…_7693142581953405603.mp4 (7.8 MB)
  HEVC 1920x1080, 30 fps, 4.32 Mbps, 13.9 s
```

- **No login, no cookies to export, no config file.** Pass a link; get the file.
- **Takes any form of link**: a share link (`v.douyin.com/…`), a `video/` or `note/`
  URL, a `?modal_id=` URL, or the share text copied straight from the app.
- **Picks the best file on facts**, not on Douyin's labels (see below).
- **No watermark**, and no "come find more creators" outro.
- **Resumable.** An interrupted download continues where it stopped.

## Get it

```
git clone https://github.com/wildanzrrr/cli-douyin-downloader.git
cd cli-douyin-downloader
./bin/douyin-dl https://v.douyin.com/Ean-LgbPdn0
```

The first run creates a private Python environment in `.venv` next to the code,
holding one dependency (`playwright`). Nothing is installed globally.

To call it from anywhere, add one line to your shell profile:

```
alias douyin-dl="/path/to/cli-douyin-downloader/bin/douyin-dl"
```

## Requirements

- macOS, Linux or Windows, with Python 3.9 or newer.
- A Chromium-based browser that is already installed: Chrome, Edge or Brave.
  If you have none, Playwright brings its own:
  `.venv/bin/python -m playwright install chromium`. On a server that alone is
  not enough; see below.
- `ffprobe`, from FFmpeg, is optional. When it is installed, the tool reports
  the codec, resolution and bitrate of each file it saves.

## On a server

Nothing needs a screen, so it runs on a machine without a desktop. Such a
machine has no browser, so Playwright's own Chromium is installed alongside the
code's environment. On Debian or Ubuntu, as a user with `sudo`:

```
sudo apt update
sudo apt install -y git ca-certificates python3 python3-venv ffmpeg libatomic1
git clone https://github.com/wildanzrrr/cli-douyin-downloader.git
cd cli-douyin-downloader
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
sudo .venv/bin/python -m playwright install-deps chromium
.venv/bin/python -m playwright install chromium
```

`libatomic1` is there because Playwright brings its own Node, which needs that
library: a minimal system lacks it, and Playwright cannot install it for
itself. `ca-certificates` is there for the clone, which `git` cannot verify over
HTTPS without it. The two `playwright` lines put the system libraries in place,
then the browser itself, in `~/.cache/ms-playwright`.

Logged in as root, drop `sudo`, and the last two lines become one:
`.venv/bin/python -m playwright install --with-deps chromium`. As a user, leave
`sudo` off the `install chromium` line: the browser would go to `/root/.cache`,
where the tool cannot find it.

After that, `./bin/douyin-dl <link>` works as anywhere else. These steps were
run through on Ubuntu 24.04 and Debian 12 on 2026-12-07, and the tool then
downloaded a video on both.

`--headed` needs a screen, so a verification cannot be finished on a server.
Use a desktop for links that ask for one.

`git pull` brings later changes, and the launcher installs any new Python
dependency on the next run.

## Running it

```
./bin/douyin-dl <link> [<link> ...]
```

Files go to `./downloads` next to wherever you run the command.

| Option | Meaning |
|---|---|
| `-o, --output DIR` | Where to save (default: `./downloads`) |
| `-q, --quality Q` | `best` (default), `h264`, `hevc`, `2160p`, `1440p`, `1080p`, `720p`, `540p`, `lowest` |
| `--info` | List what is available and download nothing |
| `--headed` | Show the browser window, to finish a verification or to log in |
| `--profile DIR` | Keep the browser session in `DIR` instead of a throwaway one |
| `--force` | Download again even if the file already exists |
| `--timeout SECONDS` | How long to wait for Douyin to answer (default: 60; 180 with `--headed`) |

Non-default qualities are saved with a suffix, for example `…_h264.mp4`.

## How it works

**1. The link becomes a post id.** Share links are followed over plain HTTP.

**2. The post is looked up through a real browser page.** Douyin's web API only
answers requests signed by the security SDK inside its own page; anything else
gets `403 Blocked by ArgusSecurityPlugin`, even with valid cookies. That is why
cookie-only tools stopped working. Rather than re-implement that signature, the
tool opens the post in a throwaway browser session and sends the API call from
inside the page, so the SDK signs it. The session is anonymous and leaves
nothing on disk.

**3. The best file is chosen by measuring.** Douyin offers two kinds of file,
and both get called "1080p":

- *Transcodes*, the ladder its own player uses (`video.bit_rate`).
- A `ratio=default` file that Douyin describes only as "the video". For some
  posts it is the uploader's own file; for others it is an ordinary 720p copy.

The tool reads that file's MP4 header with a small range request, so it knows
the resolution and codec before downloading anything, and takes the file with
the most pixels. On a tie the upload wins, because a transcode is made from it
and cannot show more than it did. DASH entries (separate audio and video) are
skipped, and so is Douyin's "download" address, which is 720p with a watermark.

**4. The file downloads over plain HTTP**, with resume, then `ffprobe` (when
installed) reports what was actually saved.

### What that meant for real posts

| Post | `ratio=default` file | What the tool took |
|---|---|---|
| 1080p, 14 s | source upload, HEVC, 4.45 Mbps | the source upload, with about 4.5× the bits of the "1080p" transcode |
| 4K, 62 s | **H.264 1280×720** | 2160p HEVC 3840×2160, 2.94 Mbps |
| 1440p, 14 min | **H.264 1048×720** | 1440p HEVC 1920×1320, 1.48 Mbps |

A tool that trusts the "original" address, or compares file sizes, gets two of
these three wrong.

## Limits

- **Image posts** (图文) are recognised but not downloaded; the tool says so.
- **The best file is often HEVC.** Current phones and browsers play it; older
  Windows setups may not. Use `--quality h264` when in doubt.
- **A lookup takes about 7–15 seconds.** Most of that is Douyin loading its page.
- **Private, deleted or login-gated posts** are reported as such. To use a
  login: `douyin-dl --headed --profile ~/.douyin-dl-profile <link>`, sign in in
  the window, then keep passing the same `--profile`.
- **It depends on the shape of Douyin's page.** When Douyin changes that, the
  tool will need a change too.
- For personal use. Mind copyright and Douyin's terms.

## Why not an existing tool

Checked on 2026-11-25. yt-dlp and jiji262 were run or probed; the other two
were judged from their code and documentation, not run.

| | Single video | From the command line with just a link |
|---|---|---|
| yt-dlp 2026.11.23 | No: `403`, it does not sign the request | Yes |
| jiji262/douyin-downloader | No: its open-source CLI does not sign either | Needs a config file and a browser login |
| JoeanAmier/TikTokDownloader | Yes, it signs | Interactive menus, manual cookie setup |
| Evil0ctal/Douyin_TikTok_Download_API | Yes, it signs | Docker stack with Postgres and Redis |

## Tests

```
.venv/bin/python -m unittest discover -s tests
```
