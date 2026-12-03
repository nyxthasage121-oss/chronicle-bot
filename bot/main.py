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
from dotenv import load_dotenv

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


class Character(app_commands.Group):
    def __init__(self) -> None:
        super().__init__(name="character", description="New York by Night characters")

    @app_commands.command(name="new", description="Get the link to create a character")
    async def new(self, interaction: discord.Interaction) -> None:
        url = web_url() + "/"
        await interaction.response.send_message(
            link_message(url), view=build_link_view(url), ephemeral=True)


class ChargenBot(discord.Client):
    def __init__(self) -> None:
        super().__init__(intents=discord.Intents.default())
        self.tree = app_commands.CommandTree(self)
        self.tree.add_command(Character())

    async def setup_hook(self) -> None:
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
