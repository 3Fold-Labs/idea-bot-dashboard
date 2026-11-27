# Ideas Dashboard

A local dashboard for browsing and sharing your idea cards.

Each idea is a markdown file in a folder you choose. The dashboard reads that folder and shows your ideas as tiles you can search, filter, open and share. It runs on your computer and listens on `127.0.0.1` only.

## Requirements

- Python 3.10 or later
- Optional: Pillow (automatic cover images) and ffmpeg (covers from videos, and converting some videos when sharing)

## Install

The latest release is always at:

    https://github.com/3Fold-Labs/idea-bot-dashboard/releases/latest/download/ideas-dashboard.tar.gz

It unpacks to a folder named `ideas-dashboard`. The steps below put it in your home folder as `Ideas Dashboard` and point it at an ideas folder you already have. Replace `Your Name` and the ideas folder path with your own.

macOS or Linux (Terminal):

    cd ~
    curl -fL -o ideas-dashboard.tar.gz https://github.com/3Fold-Labs/idea-bot-dashboard/releases/latest/download/ideas-dashboard.tar.gz
    tar -xzf ideas-dashboard.tar.gz
    mv ideas-dashboard "Ideas Dashboard"
    cd "Ideas Dashboard"
    python3 launch.py setup --display-name "Your Name" --ideas-root "$HOME/Ideas" --migrate-existing --desktop
    python3 launch.py start --no-open

Windows (PowerShell):

    cd $HOME
    curl.exe -fL -o ideas-dashboard.tar.gz https://github.com/3Fold-Labs/idea-bot-dashboard/releases/latest/download/ideas-dashboard.tar.gz
    tar -xzf ideas-dashboard.tar.gz
    Rename-Item ideas-dashboard "Ideas Dashboard"
    cd "Ideas Dashboard"
    py -3 launch.py setup --display-name "Your Name" --ideas-root "$HOME\Ideas" --migrate-existing --desktop
    py -3 launch.py start --no-open

To start with a new, empty ideas folder instead, leave out `--ideas-root` and `--migrate-existing`. If your cards are in a subfolder of the ideas folder, add `--current-dirname` with that subfolder's name.

## Open it

    python3 launch.py status

prints the address, for example `http://127.0.0.1:8767/`. Open it in your browser, or use the desktop shortcut that `--desktop` added. On Windows, use `py -3` in place of `python3`.

Other commands:

    python3 launch.py start                       start the dashboard (or reuse the running one)
    python3 launch.py open                        open it in your browser
    python3 launch.py stop                        stop it
    python3 launch.py check                       check the setup and optional tools
    python3 launch.py new-card --title "My idea"  create a new idea card

On a Mac, `python3 install_launcher.py --desktop` adds an Ideas Dashboard app to your Desktop. It opens the dashboard without a Terminal window and brings back the tab you already have open in Google Chrome. On Windows, double-click `Ideas Dashboard.bat`. You can also run `start.sh` / `start.bat`.

## Idea cards

A card is a markdown file. See `examples/card-template.md`:

    # Idea title

    - **Date:** 1/1/2026
    - **Status:** new
    - **Category:** inbox
    - **Tags:**

    ## Summary

    A short description.

Put images and videos for a card in a folder next to it named after the card with `-files` at the end (for example `my-idea-files/`). Click **Refresh from files** after adding or editing cards; the page also picks up changes on its own.

## Using the dashboard

- **Browse and search.** Filter by category, status, tag, score, media and date, and sort by newest, oldest, score or title. Switch between grid and list views.
- **New ideas.** A card whose status is `new` shows a 🎉 New badge and comes first. Opening it clears the badge and leaves the card with no status, and the dashboard updates that card's Status line in its file to match.
- **Status.** On an idea page, pick Active, Exploring, Parked, Maybe later or Dropped. Your choice is saved in `card-status.json` and doesn't change the card file.
- **Pictures.** Click any picture on an idea page to view it larger without leaving the dashboard. Use the arrows, the Left and Right keys, or swipe to go through them, and press Escape or click outside the picture to close. Click a picture to see it at full size. Videos have a Play larger button.
- **Covers.** Every idea gets a picture cover: an image saved with the idea, a frame of a saved video, the source's preview image, or an image generated from the idea and saved as `covers/generated/<card file name without .md>.jpg` (PNG or WebP also work). `covers/overrides.json` can pick a specific saved image (`{"image": "photo.jpg"}`), a video frame (`{"video": "clip.mp4", "time": 1.0}`), or the generated image (`{"generated": true}`). Until a cover exists the tile shows a plain dark placeholder, and `covers/manifest.json` lists the idea under `missing` with `generate_to`, the path to save its image.
- **Share.** The Share button builds one self-contained `.html` file with only what you tick and opens your device's share menu. Location, camera and time details are removed from shared photos and videos. **Save card file** saves the same file so you can attach it yourself.

Your settings stay in this folder: `owner.json` (your name and ideas folder), `card-status.json` and `card-arrivals.json`. Your idea cards stay in your ideas folder.
