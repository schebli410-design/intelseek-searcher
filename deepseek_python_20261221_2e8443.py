import os
import re
import json
import datetime
import asyncio
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import discord
from discord.ext import commands
import aiohttp
from dotenv import load_dotenv

load_dotenv()

# --- Config ---
TOKEN = os.getenv("DISCORD_TOKEN")
API_KEY = os.getenv("BREACHSCAN_KEY")
BASE_URL = "https://breachscan.bio/api/public/v1"
IMAGE_URL = os.getenv("IMAGE_URL")
REVIEW_CHANNEL_ID = int(os.getenv("REVIEW_CHANNEL_ID"))
UNLIMITED_ROLES = {
    int(os.getenv("UNLIMITED_ROLE_1")),
    int(os.getenv("UNLIMITED_ROLE_2")),
}

# --- Stockage persistant Render ---
DATA_DIR = os.getenv("DATA_DIR", "/data")
os.makedirs(DATA_DIR, exist_ok=True)
DB_FILE = os.path.join(DATA_DIR, "credits_db.json")

def load_db():
    if not os.path.exists(DB_FILE):
        return {}
    try:
        with open(DB_FILE, "r") as f:
            return json.load(f)
    except Exception:
        return {}

def save_db(data):
    with open(DB_FILE, "w") as f:
        json.dump(data, f, indent=4)

def get_user_credits(user_id):
    db = load_db()
    uid = str(user_id)
    today = datetime.date.today().isoformat()
    if uid not in db or db[uid].get("date") != today:
        db[uid] = {"date": today, "credits": 1}
        save_db(db)
    return db[uid]["credits"]

def use_credit(user_id):
    db = load_db()
    uid = str(user_id)
    today = datetime.date.today().isoformat()
    if uid not in db or db[uid].get("date") != today:
        db[uid] = {"date": today, "credits": 1}
    if db[uid]["credits"] > 0:
        db[uid]["credits"] -= 1
        save_db(db)
        return True
    return False

def has_unlimited_role(member: discord.Member):
    return any(role.id in UNLIMITED_ROLES for role in member.roles)

# --- Filtre anti-liens ---
LINK_REGEX = re.compile(
    r"(discord\.gg/\S+|\.gg/\S+|/exemple|https?://\S+|www\.\S+)",
    re.IGNORECASE
)

def contains_forbidden_link(text: str):
    return bool(LINK_REGEX.search(text))

# --- Modules API ---
MODULES = {
    "all": {"label": "Tout (All)", "desc": "Recherche sur toutes les bases en même temps.", "example": "email, nom, IP, pseudo"},
    "email": {"label": "Email", "desc": "Recherche par adresse email (désactivé pour l'instant).", "example": "cible@exemple.com"},
    "identite": {"label": "Identité (Nom)", "desc": "Recherche par Nom + Prénom.", "example": "Jean Dupont"},
    "pseudo": {"label": "Pseudo / Username", "desc": "Twitter, IG, Telegram, etc.", "example": "@target_handle"},
    "discord": {"label": "Discord", "desc": "Anciens pseudos, historique, Roblox lié.", "example": "372116843129933824"},
    "discord2": {"label": "Discord Archive", "desc": "Archive complète : profil, pseudos, avatars, serveurs, vocaux, alts.", "example": "ID Discord"},
    "snapchat": {"label": "Snapchat", "desc": "Username et anciens usernames.", "example": "username"},
    "tiktok": {"label": "TikTok", "desc": "Email ou numéro de téléphone.", "example": "email ou téléphone"},
    "youtube": {"label": "YouTube", "desc": "Chaîne YouTube.", "example": "nom de chaîne"},
    "twitch": {"label": "Twitch", "desc": "Pseudo Twitch.", "example": "twitchdev"},
    "reddit": {"label": "Reddit", "desc": "Pseudo Reddit.", "example": "spez"},
    "github": {"label": "GitHub", "desc": "Profil et emails GitHub.", "example": "torvalds"},
    "fivem": {"label": "FiveM", "desc": "ID, License, Username & IP.", "example": "username, license ou ID"},
    "roblox": {"label": "Roblox", "desc": "Profil Roblox et Discord lié.", "example": "builderman"},
    "minecraft": {"label": "Minecraft", "desc": "Pseudo Minecraft.", "example": "Notch"},
    "xbox": {"label": "Xbox", "desc": "Gamertag Xbox.", "example": "Gamertag"},
    "medal": {"label": "Medal.tv", "desc": "Profil Medal.tv.", "example": "pseudo Medal"},
    "vin": {"label": "VIN (Châssis)", "desc": "Numéro de châssis (17 caractères).", "example": "WVWZZZ1JZXW000001"},
    "siren": {"label": "SIREN", "desc": "Nom ou numéro SIREN.", "example": "Danone ou 552032534"},
    "iban": {"label": "IBAN", "desc": "Banque et pays d'un IBAN.", "example": "FR76..."},
    "bic": {"label": "BIC / SWIFT", "desc": "Code banque SWIFT.", "example": "BNPAFRPPXXX"},
    "nir": {"label": "NIR", "desc": "Décodage du numéro de sécurité sociale.", "example": "1 85 05 78 006 084"},
    "advanced": {"label": "Recherche Avancée", "desc": "Recherche structurée multi-critères.", "example": "Dupont"},
    "advanced2": {"label": "Recherche Avancée 2", "desc": "Recherche structurée par nom.", "example": "Nom Prénom"},
    "osint": {"label": "OSINT", "desc": "Recherche multi-sources.", "example": "pseudo, email, tel"},
}

# --- API call ---
async def api_request(endpoint, params=None):
    headers = {"Authorization": f"Bearer {API_KEY}"}
    async with aiohttp.ClientSession() as session:
        async with session.get(f"{BASE_URL}{endpoint}", headers=headers, params=params) as resp:
            data = await resp.json()
            return resp.status, data

# --- Modal Recherche ---
class RequestModal(discord.ui.Modal):
    def __init__(self, module_key):
        module = MODULES[module_key]
        super().__init__(title=f"Requête : {module['label']}")
        self.module_key = module_key
        self.query = discord.ui.TextInput(
            label="Cible",
            placeholder=module["example"],
            required=True
        )
        self.add_item(self.query)

    async def on_submit(self, interaction: discord.Interaction):
        member = interaction.user

        if not has_unlimited_role(member):
            if not use_credit(member.id):
                embed = discord.Embed(
                    title="❌ Crédits épuisés",
                    description="Tu as utilisé ton crédit de recherche pour aujourd'hui.\nReviens demain ou demande un rôle illimité.",
                    color=discord.Color.black()
                )
                await interaction.response.send_message(embed=embed, ephemeral=True)
                return

        await interaction.response.defer(ephemeral=True)
        status, data = await api_request("/search", params={
            "type": self.module_key,
            "query": self.query.value,
            "limit": 100
        })

        if not data.get("success"):
            embed = discord.Embed(
                title="❌ Erreur API",
                description=f"Code : `{data.get('code')}`\nMessage : {data.get('error')}",
                color=discord.Color.black()
            )
            await interaction.followup.send(embed=embed, ephemeral=True)
            return

        results = data.get("results", [])
        total = data.get("total", 0)
        credits = data.get("credits_left", "N/A")

        embed = discord.Embed(
            title=f"🕵️ Résultats — {self.query.value}",
            description=f"Module : **{self.module_key}**\nTotal : **{total}**\nCrédits API restants : **{credits}**",
            color=discord.Color.black()
        )
        for item in results[:10]:
            dataset = item.get("dataset", "Inconnu")
            info = str(item.get("data", {}))
            if len(info) > 900:
                info = info[:897] + "..."
            embed.add_field(name=f"📄 {dataset}", value=f"```json\n{info}\n```", inline=False)

        if total > 10:
            embed.set_footer(text=f"... et {total - 10} autres résultats.")

        await interaction.followup.send(embed=embed, ephemeral=True)

class RequestModalButton(discord.ui.View):
    def __init__(self, module_key):
        super().__init__(timeout=300)
        self.module_key = module_key

    @discord.ui.button(label="📝 Entrer la requête", style=discord.ButtonStyle.secondary)
    async def open_modal(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(RequestModal(self.module_key))

# --- Select des modules ---
class ModuleSelect(discord.ui.Select):
    def __init__(self):
        options = [
            discord.SelectOption(label=m["label"], value=key, description=m["desc"][:100])
            for key, m in list(MODULES.items())[:25]
        ]
        super().__init__(placeholder="🔍 Choisir un module...", min_values=1, max_values=1, options=options, row=0)

    async def callback(self, interaction: discord.Interaction):
        key = self.values[0]
        m = MODULES[key]
        embed = discord.Embed(
            title=f"📂 {m['label']}",
            description=m["desc"],
            color=discord.Color.black()
        )
        embed.add_field(name="Format attendu", value=f"`{m['example']}`", inline=False)
        embed.add_field(name="Utilisation", value="Clique sur le bouton ci-dessous pour saisir ta requête.", inline=False)
        if IMAGE_URL:
            embed.set_thumbnail(url=IMAGE_URL)
        await interaction.response.send_message(embed=embed, view=RequestModalButton(key), ephemeral=True)

# --- Modal Avis ---
class ReviewModal(discord.ui.Modal, title="📝 Donner ton avis"):
    def __init__(self):
        super().__init__()
        self.note = discord.ui.TextInput(label="Note sur 10", placeholder="Ex: 9", min_length=1, max_length=2, required=True)
        self.commentaire = discord.ui.TextInput(
            label="Commentaire",
            placeholder="Ton avis sur le service (sans liens)",
            style=discord.TextStyle.paragraph,
            max_length=500,
            required=True
        )
        self.add_item(self.note)
        self.add_item(self.commentaire)

    async def on_submit(self, interaction: discord.Interaction):
        if not self.note.value.isdigit() or not (0 <= int(self.note.value) <= 10):
            await interaction.response.send_message("❌ La note doit être un nombre entre 0 et 10.", ephemeral=True)
            return
        if contains_forbidden_link(self.commentaire.value):
            await interaction.response.send_message(
                "❌ Les liens et invitations (discord.gg, .gg, /exemple, http...) sont interdits dans les avis.",
                ephemeral=True
            )
            return
        channel = interaction.client.get_channel(REVIEW_CHANNEL_ID)
        if channel is None:
            await interaction.response.send_message("❌ Salon des avis introuvable.", ephemeral=True)
            return
        embed = discord.Embed(title="⭐ Nouvel Avis", color=discord.Color.black())
        embed.set_author(name=str(interaction.user), icon_url=interaction.user.display_avatar.url)
        embed.add_field(name="Note", value=f"**{self.note.value}/10**", inline=True)
        embed.add_field(name="Commentaire", value=self.commentaire.value, inline=False)
        embed.set_footer(text="IntelSeek #2k27 — Avis client")
        if IMAGE_URL:
            embed.set_thumbnail(url=IMAGE_URL)
        await channel.send(embed=embed)
        await interaction.response.send_message("✅ Merci ! Ton avis a bien été envoyé.", ephemeral=True)

# --- Vue UNIQUE du panel (Select + Boutons) ---
class PanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(ModuleSelect())

    @discord.ui.button(label="💳 Crédits", style=discord.ButtonStyle.secondary, custom_id="panel_credits", row=1)
    async def credits_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        member = interaction.user
        if has_unlimited_role(member):
            embed = discord.Embed(
                title="💳 Tes crédits",
                description="♾️ **Recherches illimitées** (rôle illimité détecté).",
                color=discord.Color.black()
            )
        else:
            credits = get_user_credits(member.id)
            embed = discord.Embed(
                title="💳 Tes crédits",
                description=f"Il te reste **{credits}** recherche(s) aujourd'hui.\n🔄 Rechargement toutes les 24h.",
                color=discord.Color.black()
            )
        embed.set_footer(text="IntelSeek #2k27")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @discord.ui.button(label="⭐ Avis", style=discord.ButtonStyle.secondary, custom_id="panel_review", row=1)
    async def review_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ReviewModal())

# --- Bot ---
class IntelSeekBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        super().__init__(command_prefix="+", intents=intents)

    async def setup_hook(self):
        await self.tree.sync()
        print("✅ Commandes synchronisées.")

bot = IntelSeekBot()

@bot.command(name="panel")
async def panel(ctx):
    embed = discord.Embed(
        title="🕵️‍♂️ INTELSEEK #2k27",
        description="Bienvenue sur le panel **IntelSeek**.\n\n"
                    "🔎 Sélectionne un module ci-dessous pour lancer une recherche.\n"
                    "💳 Bouton **Crédits** : voir ton solde.\n"
                    "⭐ Bouton **Avis** : donner ton avis sur le service.",
        color=discord.Color.black()
    )
    if IMAGE_URL:
        embed.set_image(url=IMAGE_URL)
    embed.set_footer(text="BreachScan API v1 • Thème noir IntelSeek")

    # ✅ Envoi dans le salon où la commande est tapée
    await ctx.send(embed=embed, view=PanelView())

@bot.event
async def on_ready():
    print(f"✅ Connecté en tant que {bot.user}")
    print("💰 Système de crédits chargé.")
    print("🛡️ Filtre anti-liens actif.")

# --- Serveur HTTP pour Render (Health Check) ---
class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"IntelSeek bot is alive")

    def log_message(self, *args):
        pass

def run_health_server():
    port = int(os.getenv("PORT", 10000))
    server = HTTPServer(("0.0.0.0", port), HealthHandler)
    server.serve_forever()

# --- Lancement ---
if __name__ == "__main__":
    # Démarre le serveur HTTP en arrière-plan pour Render
    threading.Thread(target=run_health_server, daemon=True).start()
    bot.run(TOKEN)