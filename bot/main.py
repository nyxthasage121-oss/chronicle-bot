"""Discord bot — hands players a link to the character-creation site.

    python -m bot.main

The bot never touches the database. `/character new` replies (privately) with a
link button to the web app's landing page; signing in there takes the player to
their dashboard and the wizard.
"""
import logging
import os

import discord
from discord import app_commands
from discord.ext import tasks
from dotenv import load_dotenv

from . import api

load_dotenv()
log = logging.getLogger("chargen.bot")


def web_url() -> str:
    return (os.getenv("WEB_BASE_URL") or "http://localhost:8000").rstrip("/")


def build_link_view(url: str) -> discord.ui.View:
    view = discord.ui.View()
    view.add_item(discord.ui.Button(label="Open Character Creation",
                                    style=discord.ButtonStyle.link, url=url))
    return view


def link_message(url: str) -> str:
    return ("🩸 **Create your character**\n"
            f"Sign in with Discord to start a character or resume a draft:\n{url}")


def build_embed(item: dict) -> discord.Embed:
    e = discord.Embed(title=item["title"], description=item.get("body") or None, color=0xC8A85B)
    if item.get("path"):
        e.url = web_url() + item["path"]
    return e


async def deliver(client: discord.Client, item: dict) -> None:
    """Post one queued notification where the player asked for it, and tell the site how it went."""
    mention = f"<@{item['discord_id']}>"
    try:
        if item.get("channel_id"):
            channel = client.get_channel(int(item["channel_id"])) or await client.fetch_channel(int(item["channel_id"]))
            await channel.send(content=mention, embed=build_embed(item),
                               allowed_mentions=discord.AllowedMentions(users=[discord.Object(id=int(item["discord_id"]))]))
        else:
            user = await client.fetch_user(int(item["discord_id"]))
            await user.send(embed=build_embed(item))
        await api.ack(item["id"], True)
    except discord.NotFound:                       # the ticket channel was closed or deleted
        await api.ack(item["id"], False, "channel gone", drop_channel=True)
    except discord.Forbidden:
        await api.ack(item["id"], False, "no permission to post there")
    except Exception as exc:                       # noqa: BLE001
        log.warning("Notification %s failed: %s", item.get("id"), exc)
        await api.ack(item["id"], False, str(exc)[:200])


class Character(app_commands.Group):
    def __init__(self) -> None:
        super().__init__(name="character", description="Chronicle characters")

    @app_commands.command(name="new", description="Get the link to create a character")
    async def new(self, interaction: discord.Interaction) -> None:
        url = web_url() + "/"
        if api.enabled() and interaction.channel_id:          # remember where to tell them how it goes
            try:
                await api.remember_channel(interaction.user.id, interaction.channel_id, interaction.guild_id)
            except Exception as exc:                          # noqa: BLE001
                log.warning("Could not save the channel: %s", exc)
        await interaction.response.send_message(
            link_message(url), view=build_link_view(url), ephemeral=True)


class ChargenBot(discord.Client):
    def __init__(self) -> None:
        super().__init__(intents=discord.Intents.default())
        self.tree = app_commands.CommandTree(self)
        self.tree.add_command(Character())

    @tasks.loop(seconds=20)
    async def notifications(self) -> None:
        try:
            for item in await api.pending():
                await deliver(self, item)
        except Exception as exc:                              # noqa: BLE001
            log.warning("Notification check failed: %s", exc)

    async def setup_hook(self) -> None:
        if api.enabled():
            self.notifications.start()
        guild_id = os.getenv("DISCORD_GUILD_ID")
        if guild_id:
            guild = discord.Object(id=int(guild_id))
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
        else:
            await self.tree.sync()


def main() -> None:
    token = os.getenv("DISCORD_BOT_TOKEN")
    if not token:
        raise SystemExit("DISCORD_BOT_TOKEN is not set")
    logging.basicConfig(level=logging.INFO)
    ChargenBot().run(token)


if __name__ == "__main__":
    main()
