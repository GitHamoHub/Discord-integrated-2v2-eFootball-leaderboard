import os
import sqlite3
from datetime import datetime, timezone
from itertools import combinations

import discord
from discord import app_commands
from discord.ext import commands

TOKEN = os.getenv("DISCORD_TOKEN")
GUILD_ID = os.getenv("GUILD_ID")
DB_PATH = os.getenv("DB_PATH", "/data/league.sqlite3")

if not TOKEN:
    raise RuntimeError("DISCORD_TOKEN is missing. Add it as an environment variable.")

os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)


def connect():
    db = sqlite3.connect(DB_PATH, timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA foreign_keys=ON")
    return db


def init_db():
    with connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS matches (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id INTEGER NOT NULL,
            a1_id INTEGER NOT NULL, a1_name TEXT NOT NULL,
            a2_id INTEGER NOT NULL, a2_name TEXT NOT NULL,
            b1_id INTEGER NOT NULL, b1_name TEXT NOT NULL,
            b2_id INTEGER NOT NULL, b2_name TEXT NOT NULL,
            score_a INTEGER NOT NULL CHECK(score_a >= 0),
            score_b INTEGER NOT NULL CHECK(score_b >= 0),
            recorded_by INTEGER NOT NULL,
            created_at TEXT NOT NULL
        )""")
        db.execute("CREATE INDEX IF NOT EXISTS idx_matches_guild ON matches(guild_id, id DESC)")


def member_label(member: discord.Member) -> str:
    return member.display_name.replace("\n", " ")[:80]


def duo_key(id1: int, id2: int):
    return tuple(sorted((int(id1), int(id2))))


def fetch_matches(guild_id: int):
    with connect() as db:
        return db.execute("SELECT * FROM matches WHERE guild_id=? ORDER BY id DESC", (guild_id,)).fetchall()


def build_stats(guild_id: int):
    rows = fetch_matches(guild_id)
    duos = {}
    players = {}
    teammate = {}

    def ensure_duo(ids, names):
        key = duo_key(*ids)
        if key not in duos:
            ordered_names = {int(ids[0]): names[0], int(ids[1]): names[1]}
            duos[key] = {
                "ids": key,
                "names": [ordered_names.get(pid, str(pid)) for pid in key],
                "played": 0, "wins": 0, "draws": 0, "losses": 0,
                "gf": 0, "ga": 0,
            }
        else:
            # Keep the latest known display names for each member.
            for pid, name in zip(ids, names):
                if int(pid) in key:
                    duos[key]["names"][key.index(int(pid))] = name
        return duos[key]

    def ensure_player(pid, name):
        if pid not in players:
            players[pid] = {"id": pid, "name": name, "played": 0, "wins": 0,
                            "draws": 0, "losses": 0, "gf": 0, "ga": 0}
        else:
            players[pid]["name"] = name
        return players[pid]

    for r in rows:
        a_ids = (r["a1_id"], r["a2_id"])
        b_ids = (r["b1_id"], r["b2_id"])
        a_names = (r["a1_name"], r["a2_name"])
        b_names = (r["b1_name"], r["b2_name"])
        a = ensure_duo(a_ids, a_names)
        b = ensure_duo(b_ids, b_names)
        sa, sb = r["score_a"], r["score_b"]
        a["played"] += 1; b["played"] += 1
        a["gf"] += sa; a["ga"] += sb
        b["gf"] += sb; b["ga"] += sa
        if sa > sb:
            a["wins"] += 1; b["losses"] += 1
            result_a, result_b = "win", "loss"
        elif sb > sa:
            b["wins"] += 1; a["losses"] += 1
            result_a, result_b = "loss", "win"
        else:
            a["draws"] += 1; b["draws"] += 1
            result_a = result_b = "draw"

        for ids, names, gf, ga, result in (
            (a_ids, a_names, sa, sb, result_a),
            (b_ids, b_names, sb, sa, result_b),
        ):
            for pid, name in zip(ids, names):
                p = ensure_player(pid, name)
                p["played"] += 1; p["gf"] += gf; p["ga"] += ga
                p["wins" if result == "win" else "draws" if result == "draw" else "losses"] += 1
                other = ids[1] if pid == ids[0] else ids[0]
                teammate.setdefault(pid, {})[other] = teammate.setdefault(pid, {}).get(other, 0) + (1 if result == "win" else 0)

    for item in list(duos.values()) + list(players.values()):
        item["gd"] = item["gf"] - item["ga"]
        item["win_rate"] = (item["wins"] / item["played"] * 100) if item["played"] else 0
    duo_list = sorted(duos.values(), key=lambda x: (-x["wins"], -x["win_rate"], -x["gd"], -x["gf"], x["names"]))
    player_list = sorted(players.values(), key=lambda x: (-x["wins"], -x["win_rate"], -x["gd"], -x["gf"], x["name"].casefold()))
    return rows, duos, players, duo_list, player_list, teammate


def duo_name(item):
    return " + ".join(item["names"])


def fmt_record(s):
    return f'{s["wins"]}-{s["draws"]}-{s["losses"]}'


def stats_embed(title: str, stats: dict, subtitle: str | None = None):
    e = discord.Embed(title=title, description=subtitle, color=discord.Color.blurple())
    e.add_field(name="Record (W-D-L)", value=fmt_record(stats), inline=True)
    e.add_field(name="Played", value=str(stats["played"]), inline=True)
    e.add_field(name="Win rate", value=f'{stats["win_rate"]:.1f}%', inline=True)
    e.add_field(name="Goals For", value=str(stats["gf"]), inline=True)
    e.add_field(name="Goals Against", value=str(stats["ga"]), inline=True)
    e.add_field(name="Goal Difference", value=f'{stats["gd"]:+d}', inline=True)
    return e


intents = discord.Intents.default()
bot = commands.Bot(command_prefix="!", intents=intents)


@bot.event
async def on_ready():
    init_db()
    if GUILD_ID:
        guild = discord.Object(id=int(GUILD_ID))
        bot.tree.copy_global_to(guild=guild)
        await bot.tree.sync(guild=guild)
        print(f"Synced commands to test guild {GUILD_ID}")
    else:
        await bot.tree.sync()
        print("Synced global commands (may take a while to appear everywhere)")
    print(f"Logged in as {bot.user} (ID: {bot.user.id})")


@bot.tree.command(name="match", description="Record a 2v2 eFootball match")
@app_commands.describe(
    team_a_player_1="First player on Team A", team_a_player_2="Second player on Team A",
    team_b_player_1="First player on Team B", team_b_player_2="Second player on Team B",
    team_a_goals="Goals scored by Team A", team_b_goals="Goals scored by Team B",
)
async def match_cmd(
    interaction: discord.Interaction,
    team_a_player_1: discord.Member,
    team_a_player_2: discord.Member,
    team_b_player_1: discord.Member,
    team_b_player_2: discord.Member,
    team_a_goals: app_commands.Range[int, 0, 99],
    team_b_goals: app_commands.Range[int, 0, 99],
):
    members = [team_a_player_1, team_a_player_2, team_b_player_1, team_b_player_2]
    ids = [m.id for m in members]
    if len(set(ids)) != 4:
        await interaction.response.send_message("Each match must have four different players. A member cannot be selected twice.", ephemeral=True)
        return
    if interaction.guild_id is None:
        await interaction.response.send_message("This command can only be used inside a server.", ephemeral=True)
        return

    names = [member_label(m) for m in members]
    created = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with connect() as db:
        cur = db.execute("""INSERT INTO matches (
            guild_id, a1_id, a1_name, a2_id, a2_name, b1_id, b1_name, b2_id, b2_name,
            score_a, score_b, recorded_by, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (interaction.guild_id, ids[0], names[0], ids[1], names[1], ids[2], names[2], ids[3], names[3],
         team_a_goals, team_b_goals, interaction.user.id, created))
        match_id = cur.lastrowid

    if team_a_goals > team_b_goals:
        result = f"🏆 **{names[0]} + {names[1]}** won!"
    elif team_b_goals > team_a_goals:
        result = f"🏆 **{names[2]} + {names[3]}** won!"
    else:
        result = "🤝 **Draw!**"
    embed = discord.Embed(title=f"⚽ Match #{match_id} recorded", description=result, color=discord.Color.green())
    embed.add_field(name=f"Team A — {team_a_goals}", value=f"{names[0]} + {names[1]}", inline=True)
    embed.add_field(name=f"Team B — {team_b_goals}", value=f"{names[2]} + {names[3]}", inline=True)
    embed.set_footer(text="Statistics updated • Use /undo if this result was entered incorrectly")
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="leaderboard", description="Show the all-time duo leaderboard")
async def leaderboard_cmd(interaction: discord.Interaction):
    if interaction.guild_id is None:
        await interaction.response.send_message("Use this command inside your server.", ephemeral=True); return
    _, _, _, duos, _, _ = build_stats(interaction.guild_id)
    if not duos:
        await interaction.response.send_message("No matches recorded yet. Use `/match` to add the first result."); return
    lines = []
    for i, s in enumerate(duos[:15], 1):
        medal = {1: "🥇", 2: "🥈", 3: "🥉"}.get(i, f"`{i}.`")
        lines.append(f"{medal} **{discord.utils.escape_markdown(duo_name(s))}** — **{s['wins']}W** {s['draws']}D {s['losses']}L · {s['win_rate']:.1f}% · GD {s['gd']:+d}")
    embed = discord.Embed(title="🏆 All-Time Duo Leaderboard", description="\n".join(lines), color=discord.Color.gold())
    embed.set_footer(text="Ranked by wins → win rate → goal difference → goals scored")
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="players", description="Show the all-time individual player leaderboard")
async def players_cmd(interaction: discord.Interaction):
    if interaction.guild_id is None:
        await interaction.response.send_message("Use this command inside your server.", ephemeral=True); return
    _, _, _, _, players, _ = build_stats(interaction.guild_id)
    if not players:
        await interaction.response.send_message("No matches recorded yet. Use `/match` to add the first result."); return
    lines = []
    for i, s in enumerate(players[:20], 1):
        medal = {1: "🥇", 2: "🥈", 3: "🥉"}.get(i, f"`{i}.`")
        lines.append(f"{medal} **{discord.utils.escape_markdown(s['name'])}** — **{s['wins']}W** {s['draws']}D {s['losses']}L · {s['win_rate']:.1f}% · GD {s['gd']:+d}")
    embed = discord.Embed(title="👤 All-Time Player Rankings", description="\n".join(lines), color=discord.Color.blurple())
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="profile", description="View an individual player's all-time statistics")
@app_commands.describe(player="Player to inspect; defaults to you")
async def profile_cmd(interaction: discord.Interaction, player: discord.Member | None = None):
    if interaction.guild_id is None:
        await interaction.response.send_message("Use this command inside your server.", ephemeral=True); return
    target = player or interaction.user
    _, _, players, _, _, teammates = build_stats(interaction.guild_id)
    s = players.get(target.id)
    if not s:
        await interaction.response.send_message(f"No recorded matches for **{member_label(target)}** yet.", ephemeral=True); return
    embed = stats_embed(f"👤 {member_label(target)} — Player Profile", s)
    partners = teammates.get(target.id, {})
    if partners:
        top = sorted(partners.items(), key=lambda x: (-x[1], x[0]))[:3]
        names = []
        for pid, wins in top:
            partner_name = players.get(pid, {}).get("name", f"User {pid}")
            names.append(f"{partner_name} — {wins} wins together")
        embed.add_field(name="Best teammates (wins together)", value="\n".join(names), inline=False)
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="team", description="View statistics for a duo")
@app_commands.describe(player_1="First teammate", player_2="Second teammate")
async def team_cmd(interaction: discord.Interaction, player_1: discord.Member, player_2: discord.Member):
    if interaction.guild_id is None:
        await interaction.response.send_message("Use this command inside your server.", ephemeral=True); return
    if player_1.id == player_2.id:
        await interaction.response.send_message("Choose two different players.", ephemeral=True); return
    _, duos, _, _, _, _ = build_stats(interaction.guild_id)
    s = duos.get(duo_key(player_1.id, player_2.id))
    if not s:
        await interaction.response.send_message("This duo has no recorded matches yet.", ephemeral=True); return
    await interaction.response.send_message(embed=stats_embed(f"🤝 {member_label(player_1)} + {member_label(player_2)}", s))


@bot.tree.command(name="history", description="Show the latest recorded matches")
@app_commands.describe(limit="Number of matches to show (1–15)")
async def history_cmd(interaction: discord.Interaction, limit: app_commands.Range[int, 1, 15] = 10):
    if interaction.guild_id is None:
        await interaction.response.send_message("Use this command inside your server.", ephemeral=True); return
    rows = fetch_matches(interaction.guild_id)[:limit]
    if not rows:
        await interaction.response.send_message("No matches recorded yet."); return
    lines = []
    for r in rows:
        a = f"{r['a1_name']} + {r['a2_name']}"
        b = f"{r['b1_name']} + {r['b2_name']}"
        lines.append(f"`#{r['id']}` **{discord.utils.escape_markdown(a)}** {r['score_a']}–{r['score_b']} **{discord.utils.escape_markdown(b)}**")
    embed = discord.Embed(title="📜 Recent Match History", description="\n".join(lines), color=discord.Color.dark_teal())
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="undo", description="Delete an incorrect match result and recalculate statistics")
@app_commands.default_permissions(manage_guild=True)
@app_commands.describe(match_id="The match number shown in /history")
async def undo_cmd(interaction: discord.Interaction, match_id: app_commands.Range[int, 1, 2_147_483_647]):
    if interaction.guild_id is None:
        await interaction.response.send_message("Use this command inside your server.", ephemeral=True); return
    if not isinstance(interaction.user, discord.Member) or not interaction.user.guild_permissions.manage_guild:
        await interaction.response.send_message("You need the **Manage Server** permission to undo matches.", ephemeral=True); return
    with connect() as db:
        cur = db.execute("DELETE FROM matches WHERE id=? AND guild_id=?", (match_id, interaction.guild_id))
        deleted = cur.rowcount
    if not deleted:
        await interaction.response.send_message(f"Match #{match_id} was not found.", ephemeral=True); return
    await interaction.response.send_message(f"🗑️ Match **#{match_id}** removed. Duo and player statistics have been recalculated.")


@bot.tree.command(name="help-league", description="Show the eFootball league bot commands")
async def help_cmd(interaction: discord.Interaction):
    embed = discord.Embed(title="⚽ eFootball League — Commands", color=discord.Color.blurple())
    embed.description = (
        "`/match` — Record a 2v2 result with all four players and the final score.\n"
        "`/leaderboard` — All-time duo rankings.\n"
        "`/players` — All-time individual rankings.\n"
        "`/profile [player]` — Individual statistics and best teammates.\n"
        "`/team player_1 player_2` — Duo statistics.\n"
        "`/history [limit]` — Recent match results and match IDs.\n"
        "`/undo match_id` — Remove an incorrect result (Manage Server required)."
    )
    embed.set_footer(text="All statistics are permanent and all-time. No seasons.")
    await interaction.response.send_message(embed=embed, ephemeral=True)


init_db()
bot.run(TOKEN)
