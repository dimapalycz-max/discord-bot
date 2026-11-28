"""Discord Bot — основной файл бота с поддержкой веб-дашборда и автороли."""

import os
import discord
from discord import app_commands
from discord.ext import commands, tasks
from datetime import datetime, timezone

import gemini_ai

try:
    import shared_state
    import config as cfg
    _DASHBOARD = True
except ImportError:
    _DASHBOARD = False


def get_prefix(bot, message):
    if _DASHBOARD:
        return cfg.load().get("prefix", "!")
    return "!"


intents = discord.Intents.default()
intents.message_content = True
intents.members = True

bot = commands.Bot(command_prefix=get_prefix, intents=intents)
_start_time: datetime | None = None
_owner_id: str | None = None


def _collect_guilds_data() -> list[dict]:
    """Собирает данные о серверах, ролях и правах бота."""
    guilds_data = []
    for guild in bot.guilds:
        me = guild.me
        perms = me.guild_permissions if me else discord.Permissions.none()

        roles = []
        for r in sorted(guild.roles, key=lambda x: x.position, reverse=True):
            if r.is_default() or r.managed:
                continue
            roles.append({
                "id": str(r.id),
                "name": r.name,
                "color": str(r.color) if r.color.value else "#99aab5",
                "position": r.position,
                "assignable": r.is_assignable(),
            })

        guilds_data.append({
            "id": str(guild.id),
            "name": guild.name,
            "icon_url": str(guild.icon.url) if guild.icon else None,
            "member_count": guild.member_count or 0,
            "owner_id": str(guild.owner_id) if guild.owner_id else None,
            "bot_top_role": me.top_role.name if me and me.top_role else None,
            "roles": roles,
            "permissions": {
                "administrator": perms.administrator,
                "manage_guild": perms.manage_guild,
                "manage_roles": perms.manage_roles,
                "manage_messages": perms.manage_messages,
                "send_messages": perms.send_messages,
                "view_channel": perms.view_channel,
                "embed_links": perms.embed_links,
                "read_message_history": perms.read_message_history,
                "kick_members": perms.kick_members,
                "ban_members": perms.ban_members,
            },
        })
    return guilds_data


def _sync_shared_state():
    if not _DASHBOARD:
        return
    shared_state.update(
        ready=not bot.is_closed(),
        user_name=bot.user.name if bot.user else "Bot",
        user_id=bot.user.id if bot.user else None,
        owner_id=_owner_id,
        avatar_url=str(bot.user.display_avatar.url) if bot.user else None,
        guild_count=len(bot.guilds),
        latency=round(bot.latency * 1000) if bot.latency else 0,
        start_time=_start_time.isoformat() if _start_time else None,
        guilds=_collect_guilds_data(),
    )


async def apply_config():
    """Применяет настройки из config.json к боту."""
    if not _DASHBOARD:
        return
    conf = cfg.load()

    status_map = {
        "online":    discord.Status.online,
        "idle":      discord.Status.idle,
        "dnd":       discord.Status.dnd,
        "invisible": discord.Status.invisible,
    }
    act_map = {
        "playing":   discord.ActivityType.playing,
        "watching":  discord.ActivityType.watching,
        "listening": discord.ActivityType.listening,
        "competing": discord.ActivityType.competing,
    }

    status   = status_map.get(conf.get("status", "online"), discord.Status.online)
    act_type = act_map.get(conf.get("activity_type", "playing"), discord.ActivityType.playing)
    act_text = conf.get("activity_text", "/help")

    await bot.change_presence(
        status=status,
        activity=discord.Activity(type=act_type, name=act_text),
    )


@bot.event
async def on_ready():
    global _start_time, _owner_id
    _start_time = datetime.now(timezone.utc)

    try:
        app_info = await bot.application_info()
        if app_info.team and app_info.team.owner_id:
            _owner_id = str(app_info.team.owner_id)
        elif app_info.owner:
            _owner_id = str(app_info.owner.id)
    except Exception as exc:
        print(f"⚠️  Не удалось получить владельца бота: {exc}")

    await apply_config()

    try:
        synced = await bot.tree.sync()
        print(f"🔧  Синхронизировано slash-команд: {len(synced)}")
    except Exception as exc:
        print(f"⚠️  Ошибка синхронизации: {exc}")

    _sync_shared_state()

    if not config_watcher.is_running():
        config_watcher.start()
    if not stats_updater.is_running():
        stats_updater.start()

    print(f"✅  Бот запущен: {bot.user}  (ID: {bot.user.id})")
    print("─" * 40)


@bot.event
async def on_guild_join(guild: discord.Guild):
    _sync_shared_state()


@bot.event
async def on_guild_remove(guild: discord.Guild):
    _sync_shared_state()


@bot.event
async def on_member_join(member: discord.Member):
    if not _DASHBOARD:
        return

    srv = cfg.get_server_config(str(member.guild.id))

    # 1. Приветствие
    if srv.get("welcome_enabled", True):
        channel = member.guild.system_channel
        if channel:
            msg = srv.get("welcome_message", "👋 Добро пожаловать, {user}!")
            msg = msg.replace("{user}", member.mention).replace("{server}", member.guild.name)
            try:
                await channel.send(msg)
            except discord.HTTPException as exc:
                print(f"⚠️  Не удалось отправить приветствие на {member.guild.name}: {exc}")

    # 2. Автороль
    if srv.get("autorole_enabled") and srv.get("autorole_id"):
        try:
            role_id = int(srv["autorole_id"])
            role = member.guild.get_role(role_id)
            if role:
                await member.add_roles(role, reason="Автороль при заходе на сервер")
            else:
                print(f"⚠️  Автороль ID {role_id} не найдена на сервере {member.guild.name}")
        except (ValueError, discord.Forbidden, discord.HTTPException) as exc:
            print(f"⚠️  Ошибка выдачи автороли на {member.guild.name}: {exc}")


@tasks.loop(seconds=15)
async def config_watcher():
    await apply_config()


@tasks.loop(seconds=10)
async def stats_updater():
    _sync_shared_state()


@config_watcher.before_loop
@stats_updater.before_loop
async def before_loops():
    await bot.wait_until_ready()


# ─── Slash commands (all in English) ───

@bot.tree.command(name="help", description="Show the list of commands")
async def slash_help(interaction: discord.Interaction):
    embed = discord.Embed(title="📋 Commands", color=discord.Color.blurple())
    embed.add_field(name="/help", value="Show this list", inline=False)
    embed.add_field(name="/ask <question>", value="Ask Google Gemini AI", inline=False)
    embed.add_field(name="/ping", value="Bot latency", inline=False)
    embed.add_field(name="/hello", value="Say hello to the bot", inline=False)
    embed.add_field(name="/say <text>", value="Bot repeats your message", inline=False)
    embed.add_field(name="/info", value="Server information", inline=False)
    embed.add_field(name="/profile [member]", value="Member profile", inline=False)
    embed.add_field(name="/clear <amount>", value="Delete messages (needs Manage Messages)", inline=False)
    await interaction.response.send_message(embed=embed, ephemeral=True)


@bot.tree.command(name="ask", description="Ask Google Gemini AI a question")
@app_commands.describe(question="Your question or message for the AI")
@app_commands.checks.cooldown(1, 10.0, key=lambda i: i.user.id)
async def slash_ask(
    interaction: discord.Interaction,
    question: app_commands.Range[str, 1, 1500],
):
    if not gemini_ai.has_key():
        await interaction.response.send_message(
            "❌ Gemini is not configured yet (GEMINI_API_KEY is missing).", ephemeral=True
        )
        return

    await interaction.response.defer(thinking=True)
    try:
        answer = await gemini_ai.ask(question)
    except gemini_ai.GeminiError as exc:
        await interaction.followup.send(f"❌ {exc}")
        return
    except Exception as exc:  # любая неожиданная ошибка — не оставляем "думает..."
        print(f"⚠️  /ask error: {exc!r}")
        await interaction.followup.send("❌ Something went wrong while asking Gemini.")
        return

    header = f"**{interaction.user.display_name}:** {question}\n\n"
    chunks = []
    text = header + answer
    while text:
        chunks.append(text[:1900])
        text = text[1900:]
    none = discord.AllowedMentions.none()
    for chunk in chunks[:3]:
        await interaction.followup.send(chunk, allowed_mentions=none)


@bot.tree.command(name="ping", description="Show the bot latency")
async def slash_ping(interaction: discord.Interaction):
    await interaction.response.send_message(
        f"🏓 Pong!  Latency: **{round(bot.latency * 1000)} ms**"
    )


@bot.tree.command(name="hello", description="Say hello to the bot")
async def slash_hello(interaction: discord.Interaction):
    await interaction.response.send_message(f"Hello, {interaction.user.mention}! 👋")


@bot.tree.command(name="say", description="Make the bot repeat your message")
@app_commands.describe(text="The text the bot should send")
async def slash_say(interaction: discord.Interaction, text: str):
    await interaction.response.send_message(
        text, allowed_mentions=discord.AllowedMentions.none()
    )


@bot.tree.command(name="clear", description="Delete the last N messages in this channel")
@app_commands.describe(amount="How many messages to delete (1-100)")
@app_commands.guild_only()
@app_commands.checks.has_permissions(manage_messages=True)
@app_commands.checks.bot_has_permissions(manage_messages=True)
async def slash_clear(
    interaction: discord.Interaction,
    amount: app_commands.Range[int, 1, 100] = 5,
):
    await interaction.response.defer(ephemeral=True)
    deleted = await interaction.channel.purge(limit=amount)
    await interaction.followup.send(f"🗑️ Deleted **{len(deleted)}** messages.", ephemeral=True)


@bot.tree.command(name="info", description="Show information about this server")
@app_commands.guild_only()
async def slash_info(interaction: discord.Interaction):
    g = interaction.guild
    embed = discord.Embed(title=f"ℹ️ {g.name}", color=discord.Color.blurple())
    if g.icon:
        embed.set_thumbnail(url=g.icon.url)
    owner = g.owner.mention if g.owner else f"<@{g.owner_id}>"
    embed.add_field(name="👑 Owner",    value=owner,            inline=True)
    embed.add_field(name="👥 Members",  value=g.member_count,   inline=True)
    embed.add_field(name="💬 Channels", value=len(g.channels),  inline=True)
    embed.add_field(name="🎭 Roles",    value=len(g.roles),     inline=True)
    embed.add_field(name="📅 Created",  value=g.created_at.strftime("%d.%m.%Y"), inline=True)
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="profile", description="Show a member's profile")
@app_commands.describe(member="The member to look up (default: you)")
@app_commands.guild_only()
async def slash_profile(interaction: discord.Interaction, member: discord.Member | None = None):
    member = member or interaction.user
    embed = discord.Embed(title=f"👤 {member.display_name}", color=member.color)
    embed.set_thumbnail(url=member.display_avatar.url)
    embed.add_field(name="🏷️ Tag", value=str(member), inline=True)
    embed.add_field(name="🆔 ID",  value=member.id,    inline=True)
    if member.joined_at:
        embed.add_field(name="📅 Joined server", value=member.joined_at.strftime("%d.%m.%Y"), inline=False)
    embed.add_field(name="🎂 Account created", value=member.created_at.strftime("%d.%m.%Y"), inline=False)
    if member.top_role.name != "@everyone":
        embed.add_field(name="🎭 Top role", value=member.top_role.mention, inline=True)
    await interaction.response.send_message(embed=embed)


@bot.tree.error
async def on_app_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    if isinstance(error, app_commands.MissingPermissions):
        msg = "❌ You don't have permission to use this command."
    elif isinstance(error, app_commands.BotMissingPermissions):
        msg = "❌ I don't have the required permissions for this command."
    elif isinstance(error, app_commands.CommandOnCooldown):
        msg = f"⏳ Please wait {error.retry_after:.0f}s before using this command again."
    elif isinstance(error, app_commands.NoPrivateMessage):
        msg = "❌ This command only works in a server."
    else:
        print(f"⚠️  Command error: {error}")
        msg = "❌ Something went wrong."
    if interaction.response.is_done():
        await interaction.followup.send(msg, ephemeral=True)
    else:
        await interaction.response.send_message(msg, ephemeral=True)


if __name__ == "__main__":
    from dotenv import load_dotenv
    load_dotenv()
    _token = os.getenv("DISCORD_TOKEN")
    if not _token:
        raise ValueError("DISCORD_TOKEN не найден в .env!")
    bot.run(_token)
