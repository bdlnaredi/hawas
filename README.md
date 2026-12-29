# Hawas

Sorts a folder of your own video files into complete web series. Adults only.

It reads local files only. It has no downloader and no streaming-site sources, and it opens your video folder read-only.

## Install on Unraid

1. Copy this folder to `/mnt/user/appdata/hawas/source`.
2. In `docker-compose.yml`, change `/mnt/user/media/hawas` to your video folder.
3. Open the Unraid terminal and run:

   ```
   cd /mnt/user/appdata/hawas/source
   docker compose up -d --build
   ```

4. Open `http://YOUR-UNRAID-IP:2707` and choose a password straight away. The first person to open it sets the password.

`unraid-template.xml` only works after the image is published on GitHub.

## File names it understands

- `Gold Digger S01E03.mp4`
- `Kaali Raat Part 2 Ep 4.mkv`
- `Pehredaar/Season 2/Episode 6.mp4`
- `मस्तराम भाग 2 एपिसोड 4.mp4`

Close spellings (Kali Raat, Kaali Raat) go together. Anything uncertain waits on the Review page.

## Posters and details

The first 13 series come with cast, year and story. For the rest, add your own free TMDB key in **Settings**. You can also upload a poster, or use a scene from the video, under **Edit details**.

If Hawas says a TMDB address couldn't be looked up or the connection was cut, add `--dns=1.1.1.1` to the container's **Extra Parameters** in Unraid.

## Forgot the password

`docker exec hawas python -c "import sqlite3;c=sqlite3.connect('/config/hawas.db');c.execute(\"delete from meta where k='password'\");c.execute('delete from sessions');c.commit()"`

Then open the app and choose a new one.
