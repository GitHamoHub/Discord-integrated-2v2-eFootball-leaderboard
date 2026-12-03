# PES GANG BANG — eFootball 2v2 League Bot

A Discord slash-command bot for a permanent, all-time 2v2 leaderboard. It tracks unique duos (based on the two Discord user IDs) and individual players. No website or spreadsheet is needed for normal use.

## Features

- `/match`: record four different Discord members and the final score.
- `/leaderboard`: all-time duo ranking.
- `/players`: all-time individual ranking.
- `/profile [player]`: individual W-D-L, goals, win rate and best teammates by wins together.
- `/team player_1 player_2`: stats for a duo, regardless of selection order.
- `/history [limit]`: latest matches with IDs.
- `/undo match_id`: delete a mistaken result and rebuild all statistics (Manage Server permission required).
- `/help-league`: command guide.
- SQLite database stored at `/data/league.sqlite3` on Railway's persistent volume.

## Statistics rules

- A duo is identified by the sorted pair of Discord user IDs. `A+B` and `B+A` are the same team.
- A match requires four distinct Discord members.
- Each player receives the result and team goals-for/goals-against for their duo. The bot does not attribute goals to individual scorers because scorer data is not entered.
- Draws count as draws, not wins.
- Win rate = wins / matches played × 100.
- Rankings: wins, win rate, goal difference, goals for, then duo/player name.
- Records are all-time. No season reset command exists.
- `/undo` deletes a match record; all aggregate statistics are recalculated from remaining match history.

## 1. Create the Discord bot

1. Open https://discord.com/developers/applications and create an application.
2. Open **Bot** and create the bot user if prompted. Copy/reset its token and keep it secret.
3. Under **OAuth2 → URL Generator**, select scopes `bot` and `applications.commands`.
4. Select bot permissions **Send Messages** and **Embed Links**. No Administrator permission or privileged Gateway intents are needed.
5. Open the generated invite URL and add the bot to your server.
6. In Discord, enable Developer Mode (User Settings → Advanced), then right-click your server name and choose **Copy Server ID**.

## 2. Deploy on Railway

1. Create a GitHub repository and upload the contents of this folder (including `Dockerfile`). Do not upload `.env` or the bot token.
2. Create a Railway project at https://railway.com and choose **New Project → Deploy from GitHub Repo**. Select your repository.
3. In the service's **Variables**, add:
   - `DISCORD_TOKEN` = your bot token
   - `GUILD_ID` = your Discord server ID (recommended during initial setup)
   - `DB_PATH` = `/data/league.sqlite3`
4. In the service's **Settings → Volumes**, create a persistent volume and set its mount path to `/data`.
5. Deploy. Railway detects the Dockerfile and runs `python bot.py`.
6. Open deployment logs. You should see `Logged in as ...` and `Synced commands to test guild ...`.
7. Try `/help-league` in your Discord server. Slash commands should appear shortly after the guild sync.

The bot is a persistent background service. It does not need a public domain or web port. Railway's volume is important: without it, the SQLite database could be lost when the container is replaced.

## 3. Make commands global (optional)

For the first setup, keep `GUILD_ID` set so commands sync quickly to your server. Once everything works, remove `GUILD_ID` from Railway Variables and redeploy. The bot will then sync global commands; Discord may take time to propagate them.

## 4. Permissions and safety

- Anyone who can use application commands can record a match. If you want only trusted people to record matches, restrict `/match` using Discord's **Server Settings → Integrations → this bot → Commands** permissions.
- `/undo` is restricted in the bot to members with **Manage Server**.
- Keep the bot token private. If it leaks, reset it in the Developer Portal and update Railway's `DISCORD_TOKEN` variable.
- Back up `/data/league.sqlite3` periodically. The bot does not currently provide an in-Discord backup command.

## 5. Local test (optional)

Python 3.12+ is recommended.

```bash
pip install -r requirements.txt
# Set DISCORD_TOKEN, GUILD_ID, and DB_PATH in your shell environment
python bot.py
```

## Notes / current scope

This version uses Discord account identity rather than manually typed names, so display-name changes do not create duplicate duos. It stores the names shown when a match is recorded and updates them when later matches are recorded. Individual goals are team goals credited to both duo members, not individual scorer statistics.
