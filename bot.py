"""Discord Bot — основной файл бота с поддержкой веб-дашборда и автороли."""

import os
import discord
from discord import app_commands
from discord.ext import commands, tasks
from datetime import datetime, timezone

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
    act_text = conf.get("activity_text", "!помощь")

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


# ─── Prefix-команды ───

@bot.command(name="привет", aliases=["hello", "hi"])
async def hello(ctx: commands.Context):
    """Поздоровается с пользователем."""
    await ctx.reply(f"Привет, {ctx.author.mention}! 👋")


@bot.command(name="ping")
async def ping(ctx: commands.Context):
    """Задержка бота."""
    await ctx.reply(f"🏓 Pong!  Задержка: **{round(bot.latency * 1000)} мс**")


@bot.command(name="очистить", aliases=["clear", "purge"])
@commands.has_permissions(manage_messages=True)
async def clear(ctx: commands.Context, n: int = 5):
    """Удаляет последние N сообщений."""
    await ctx.channel.purge(limit=n + 1)
    msg = await ctx.send(f"🗑️ Удалено **{n}** сообщений.")
    await msg.delete(delay=4)


@bot.command(name="инфо", aliases=["info", "serverinfo"])
async def server_info(ctx: commands.Context):
    """Информация о сервере."""
    g = ctx.guild
    embed = discord.Embed(title=f"ℹ️ {g.name}", color=discord.Color.blurple())
    if g.icon:
        embed.set_thumbnail(url=g.icon.url)
    embed.add_field(name="👑 Владелец",   value=g.owner.mention, inline=True)
    embed.add_field(name="👥 Участников", value=g.member_count,  inline=True)
    embed.add_field(name="💬 Каналов",    value=len(g.channels),  inline=True)
    embed.add_field(name="🎭 Ролей",      value=len(g.roles),     inline=True)
    embed.add_field(name="📅 Создан",     value=g.created_at.strftime("%d.%m.%Y"), inline=True)
    await ctx.send(embed=embed)


@bot.command(name="профиль", aliases=["profile", "user"])
async def profile(ctx: commands.Context, member: discord.Member = None):
    """Профиль участника."""
    member = member or ctx.author
    embed = discord.Embed(title=f"👤 {member.display_name}", color=member.color)
    embed.set_thumbnail(url=member.display_avatar.url)
    embed.add_field(name="🏷️ Тег",  value=str(member), inline=True)
    embed.add_field(name="🆔 ID",   value=member.id,    inline=True)
    embed.add_field(name="📅 На сервере с",   value=member.joined_at.strftime("%d.%m.%Y"), inline=False)
    embed.add_field(name="🎂 Аккаунт создан", value=member.created_at.strftime("%d.%m.%Y"), inline=False)
    if member.top_role.name != "@everyone":
        embed.add_field(name="🎭 Роль", value=member.top_role.mention, inline=True)
    await ctx.send(embed=embed)


# ─── Slash-команды ───

@bot.tree.command(name="ping", description="Показывает задержку бота")
async def slash_ping(interaction: discord.Interaction):
    await interaction.response.send_message(
        f"🏓 Pong!  Задержка: **{round(bot.latency * 1000)} мс**"
    )


@bot.tree.command(name="say", description="Бот повторяет ваше сообщение")
async def slash_say(interaction: discord.Interaction, текст: str):
    await interaction.response.send_message(текст)


@bot.event
async def on_command_error(ctx: commands.Context, error):
    if isinstance(error, commands.MissingPermissions):
        await ctx.reply("❌ У тебя нет прав для этой команды.")
    elif isinstance(error, commands.CommandNotFound):
        pass
    elif isinstance(error, commands.MissingRequiredArgument):
        await ctx.reply(f"❌ Не хватает аргумента: `{error.param.name}`")
    elif isinstance(error, commands.BadArgument):
        await ctx.reply("❌ Неверный аргумент.")
    else:
        raise error


if __name__ == "__main__":
    from dotenv import load_dotenv
    load_dotenv()
    _token = os.getenv("DISCORD_TOKEN")
    if not _token:
        raise ValueError("DISCORD_TOKEN не найден в .env!")
    bot.run(_token)
