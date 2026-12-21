import os
import re
import json
import datetime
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
REVIEW_CHANNEL_ID = int(os.getenv("REVIEW_CHANNEL_ID"))
UNLIMITED_ROLES = {
    int(os.getenv("UNLIMITED_ROLE_1")),
    int(os.getenv("UNLIMITED_ROLE_2")),
}

BLACK = discord.Color.from_rgb(0, 0, 0)
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
BANNER_PATH = os.path.join(BASE_DIR, "banner.png")
DB_FILE = os.path.join(BASE_DIR, "credits_db.json")

# --- Stockage local ---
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

LINK_REGEX = re.compile(r"(discord\.gg/\S+|\.gg/\S+|/exemple|https?://\S+|www\.\S+)", re.IGNORECASE)
def contains_forbidden_link(text: str):
    return bool(LINK_REGEX.search(text))

# --- Modules ACTIFS ---
MODULES = {
    "all": {"label": "Tout (All)", "desc": "Toutes les bases en même temps.", "example": "nom, email, IP, pseudo"},
    "identite": {"label": "Identité (Nom)", "desc": "Nom + prénom.", "example": "Jean Dupont"},
    "pseudo": {"label": "Pseudo / Username", "desc": "Twitter, IG, Telegram…", "example": "@target_handle"},
    "discord": {"label": "Discord", "desc": "Anciens pseudos, historique, Roblox lié.", "example": "372116843129933824"},
    "discord2": {"label": "Discord Archive", "desc": "Profil, pseudos, avatars, serveurs, vocaux, alts.", "example": "ID Discord"},
    "discord-history": {"label": "Discord Historique", "desc": "Anciens pseudos et historique.", "example": "ID Discord"},
    "snapchat": {"label": "Snapchat", "desc": "Username et anciens usernames.", "example": "username"},
    "snapchat2": {"label": "Snapchat Profil", "desc": "Profil Snapchat.", "example": "pseudo Snapchat"},
    "tiktok": {"label": "TikTok", "desc": "Email ou téléphone.", "example": "email ou téléphone"},
    "youtube": {"label": "YouTube", "desc": "Chaîne YouTube.", "example": "nom de chaîne"},
    "twitch": {"label": "Twitch", "desc": "Pseudo Twitch.", "example": "twitchdev"},
    "reddit": {"label": "Reddit", "desc": "Pseudo Reddit.", "example": "spez"},
    "github": {"label": "GitHub", "desc": "Profil et emails GitHub.", "example": "torvalds"},
    "fivem": {"label": "FiveM", "desc": "ID, License, Username & IP.", "example": "username, license ou ID"},
    "roblox": {"label": "Roblox", "desc": "Profil Roblox et Discord lié.", "example": "builderman"},
    "minecraft": {"label": "Minecraft", "desc": "Pseudo Minecraft.", "example": "Notch"},
    "minecraft2": {"label": "Minecraft Compte", "desc": "Compte Minecraft.", "example": "pseudo Minecraft"},
    "xbox": {"label": "Xbox", "desc": "Gamertag Xbox.", "example": "Gamertag"},
    "medal": {"label": "Medal.tv", "desc": "Profil Medal.tv.", "example": "pseudo Medal"},
    "vin": {"label": "VIN (Châssis)", "desc": "Numéro de châssis (17 car.).", "example": "WVWZZZ1JZXW000001"},
    "siren": {"label": "SIREN", "desc": "Nom ou numéro SIREN.", "example": "Danone ou 552032534"},
    "iban": {"label": "IBAN", "desc": "Banque et pays d'un IBAN.", "example": "FR76..."},
    "bic": {"label": "BIC / SWIFT", "desc": "Code banque SWIFT.", "example": "BNPAFRPPXXX"},
    "nir": {"label": "NIR", "desc": "Décodage numéro sécu.", "example": "1 85 05 78 006 084"},
    "advanced": {"label": "Recherche Avancée", "desc": "Multi-critères.", "example": "Dupont"},
}

async def api_request(endpoint, params=None):
    headers = {"Authorization": f"Bearer {API_KEY}"}
    async with aiohttp.ClientSession() as session:
        async with session.get(f"{BASE_URL}{endpoint}", headers=headers, params=params) as resp:
            data = await resp.json()
            return resp.status, data

# --- Outils ---
def get_field(d, keys, default="N/A"):
    for k in keys:
        if k in d and d[k]:
            return str(d[k])
    return default

def calc_age(naissance_str):
    if not naissance_str or naissance_str == "N/A":
        return "N/A"
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            d = datetime.datetime.strptime(naissance_str[:10], fmt).date()
            today = datetime.date.today()
            age = today.year - d.year - ((today.month, today.day) < (d.month, d.day))
            return f"{age} ans"
        except Exception:
            continue
    return "N/A"

def get_primary_identity(d):
    nom = get_field(d, ["nom", "nom_famille", "lastname"]).upper()
    prenom = get_field(d, ["prenom", "firstname"]).upper()
    naissance = get_field(d, ["naissance", "date_naissance", "birth"])
    age = calc_age(naissance)
    tel = get_field(d, ["telephone", "telephones", "tel", "phone"])
    adresse = get_field(d, ["adresse", "address"]).upper()
    return {"nom": nom, "prenom": prenom, "naissance": naissance, "age": age, "tel": tel, "adresse": adresse}

def classify_results(all_results):
    """
    Sépare la fiche principale et classe les autres en 'Allocataires / Parents probables'
    selon : même adresse, même téléphone, ou même nom de famille avec âge différent.
    """
    if not all_results:
        return None, []
    primary = all_results[0].get("data", {})
    p = get_primary_identity(primary)
    parents = []

    for item in all_results[1:]:
        d = item.get("data", {})
        if not isinstance(d, dict):
            continue
        c = get_primary_identity(d)
        score = 0
        if p["tel"] and p["tel"] != "None" and p["tel"] == c["tel"]:
            score += 2
        if p["adresse"] and p["adresse"] != "NONE" and p["adresse"] == c["adresse"]:
            score += 2
        if p["nom"] and p["nom"] == c["nom"] and p["prenom"] != c["prenom"]:
            score += 1
        if score >= 2:
            parents.append((score, d))
    parents.sort(key=lambda x: -x[0])
    return primary, [d for _, d in parents]

# --- Formats ---
def format_fiche(d, source_name):
    nom = get_field(d, ["nom", "nom_famille", "lastname"])
    prenom = get_field(d, ["prenom", "firstname"])
    naissance = get_field(d, ["naissance", "date_naissance", "birth"])
    age = calc_age(naissance)
    genre = get_field(d, ["genre", "sexe", "gender"])
    situation = get_field(d, ["situation", "statut"])
    email = get_field(d, ["email", "mail"])
    tel = get_field(d, ["telephone", "telephones", "tel", "phone"])
    adresse = get_field(d, ["adresse", "address"])
    cp = get_field(d, ["code_postal", "cp", "zip"])
    ville = get_field(d, ["ville", "city"])
    matricule = get_field(d, ["matricule", "matricule_db", "id"])
    qualite = get_field(d, ["qualite", "civilité", "title"])

    return "\n".join([
        f"Source            {source_name}",
        "─" * 34,
        f"[+] Nom               : {nom}",
        f"[+] Prénom            : {prenom}",
        f"[+] Naissance         : {naissance}",
        f"[+] Âge               : {age}",
        f"[+] Genre             : {genre}",
        f"[+] Situation         : {situation}",
        f"[+] Email             : {email}",
        f"[+] Téléphone         : {tel}",
        f"[+] Adresse           : {adresse}",
        f"[+] Code postal       : {cp}",
        f"[+] Ville             : {ville}",
        f"[+] Matricule DB     : {matricule}",
        f"[+] Qualité           : {qualite}",
    ])

def format_parent(p):
    nom = get_field(p, ["nom", "nom_famille"])
    prenom = get_field(p, ["prenom", "firstname"])
    naissance = get_field(p, ["naissance", "date_naissance"])
    age = calc_age(naissance)
    creation = get_field(p, ["creation", "date_creation"])
    id_orig = get_field(p, ["id_original", "id_orig", "id"])
    structure = get_field(p, ["nom_structure", "structure"])
    nom_complet = f"{prenom} {nom}".strip()

    return "\n".join([
        f"[+] Nom Alloc.        : {nom}",
        f"[+] Prénom Alloc.     : {prenom}",
        f"[+] Âge               : {age}",
        f"[+] Création          : {creation}",
        f"[+] Id Original       : {id_orig}",
        f"[+] Nom Structure     : {structure}",
        f"[+] Nom Complet       : {nom_complet}",
    ])

def format_social_result(d, module_key):
    """Format lisible et rangé pour Discord / réseaux sociaux."""
    lines = []
    priority = ["username", "pseudo", "handle", "id", "discord_id", "email", "phone", "telephone",
                "created_at", "created", "avatar", "bio", "servers", "guilds", "roblox", "linked"]
    used = set()
    for key in priority:
        if key in d and d[key]:
            lines.append(f"[+] {key.capitalize()} : {d[key]}")
            used.add(key)
    for k, v in d.items():
        if k not in used:
            lines.append(f"[+] {k.capitalize()} : {v}")
    return "\n".join(lines)

def format_dataset_block(items):
    lines = []
    for d in items[:5]:
        if isinstance(d, dict):
            parts = []
            for k, v in list(d.items())[:8]:
                if isinstance(v, (dict, list)):
                    v = str(v)
                if len(str(v)) > 80:
                    v = str(v)[:77] + "..."
                parts.append(f"{k} = {v}")
            lines.append(" | ".join(parts))
        else:
            lines.append(str(d)[:200])
    return "\n".join(lines)

class RequestModal(discord.ui.Modal):
    def __init__(self, module_key):
        module = MODULES[module_key]
        super().__init__(title=f"Requête : {module['label']}")
        self.module_key = module_key
        self.query = discord.ui.TextInput(label="Cible", placeholder=module["example"], required=True)
        self.add_item(self.query)

    async def on_submit(self, interaction: discord.Interaction):
        member = interaction.user
        if not has_unlimited_role(member) and not use_credit(member.id):
            embed = discord.Embed(title="❌ Crédits épuisés", description="Tu as utilisé ton crédit de recherche pour aujourd'hui.", color=BLACK)
            await interaction.response.send_message(embed=embed, ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)

        status, data = await api_request("/search", params={"type": self.module_key, "query": self.query.value, "limit": 100})

        if not data.get("success"):
            embed = discord.Embed(title="❌ Erreur API", description=f"Code : `{data.get('code')}`\nMessage : {data.get('error')}", color=BLACK)
            await interaction.followup.send(embed=embed, ephemeral=True)
            return

        results = data.get("results", [])
        total = data.get("total", 0)
        credits = data.get("credits_left", "N/A")

        if not results or total == 0:
            embed = discord.Embed(title="❌ Aucun résultat", description=f"Aucune fiche trouvée pour `{self.query.value}`.", color=BLACK)
            embed.set_footer(text=f"IntelSeek • Crédits API : {credits}")
            await interaction.followup.send(embed=embed, ephemeral=True)
            return

        # --- IDENTITE : format DB + allocataires/âge ---
        if self.module_key == "identite":
            primary, parents = classify_results(results)
            source_name = results[0].get("dataset", "BASE").upper()
            output = format_fiche(primary, source_name) + "\n"
            if parents:
                output += f"\n{'─'*34}\nAllocataires / Parents\n{'─'*34}\n"
                for p in parents[:5]:
                    output += format_parent(p) + "\n"

            chunks = [output[i:i+1900] for i in range(0, len(output), 1900)]
            for idx, chunk in enumerate(chunks):
                embed = discord.Embed(
                    title=f"🕵️ Identité — {self.query.value}" if idx == 0 else "🕵️ Suite",
                    description=f"```\n{chunk}\n```",
                    color=BLACK
                )
                embed.set_footer(text=f"IntelSeek • Total : {total} • Crédits API : {credits}")
                await interaction.followup.send(embed=embed, ephemeral=True)
            return

        # --- RESEAUX SOCIAUX / DISCORD : format rangé ---
        if self.module_key in ("discord", "discord2", "discord-history", "pseudo", "snapchat", "snapchat2", "tiktok", "youtube", "twitch", "reddit", "github", "fivem", "roblox", "minecraft", "minecraft2", "xbox", "medal"):
            grouped = {}
            for item in results:
                ds = item.get("dataset", "Inconnu")
                grouped.setdefault(ds, []).append(item.get("data", {}))

            embed = discord.Embed(
                title=f"🕵️ {MODULES[self.module_key]['label']} — {self.query.value}",
                description=f"Total : **{total}** • Crédits API : **{credits}**",
                color=BLACK
            )
            for ds, items in list(grouped.items())[:8]:
                block = format_social_result(items[0], self.module_key)
                if len(block) > 900:
                    block = block[:897] + "..."
                embed.add_field(
                    name=f"📄 {ds} ({len(items)})",
                    value=f"```\n{block}\n```",
                    inline=False
                )
            embed.set_footer(text=f"IntelSeek • Total : {total} • Crédits API : {credits}")
            await interaction.followup.send(embed=embed, ephemeral=True)
            return

        # --- AUTRES (DB, etc.) : classement par dataset ---
        grouped = {}
        for item in results:
            ds = item.get("dataset", "Inconnu")
            grouped.setdefault(ds, []).append(item.get("data", {}))

        embed = discord.Embed(
            title=f"🕵️ Résultats — {self.query.value}",
            description=f"Module : **{self.module_key}**\nTotal : **{total}** • Crédits API : **{credits}**",
            color=BLACK
        )
        shown = 0
        for ds, items in grouped.items():
            if shown >= 10:
                break
            block = format_dataset_block(items)
            if len(block) > 1000:
                block = block[:997] + "..."
            embed.add_field(name=f"📄 {ds} ({len(items)})", value=f"```\n{block}\n```", inline=False)
            shown += 1

        if total > 10:
            embed.set_footer(text=f"... et {total - 10} autres résultats • IntelSeek • Crédits API : {credits}")
        await interaction.followup.send(embed=embed, ephemeral=True)

class RequestModalButton(discord.ui.View):
    def __init__(self, module_key):
        super().__init__(timeout=300)
        self.module_key = module_key
    @discord.ui.button(label="📝 Entrer la requête", style=discord.ButtonStyle.secondary)
    async def open_modal(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(RequestModal(self.module_key))

class ModuleSelect(discord.ui.Select):
    def __init__(self):
        options = [discord.SelectOption(label=m["label"], value=key, description=m["desc"][:100]) for key, m in list(MODULES.items())[:25]]
        super().__init__(placeholder="🔍 Choisir un module...", min_values=1, max_values=1, options=options, row=0)
    async def callback(self, interaction: discord.Interaction):
        key = self.values[0]
        m = MODULES[key]
        embed = discord.Embed(title=f"📂 {m['label']}", description=m["desc"], color=BLACK)
        embed.add_field(name="Format attendu", value=f"`{m['example']}`", inline=False)
        await interaction.response.send_message(embed=embed, view=RequestModalButton(key), ephemeral=True)

class ReviewModal(discord.ui.Modal, title="📝 Donner ton avis"):
    def __init__(self):
        super().__init__()
        self.note = discord.ui.TextInput(label="Note sur 10", placeholder="Ex: 9", min_length=1, max_length=2, required=True)
        self.commentaire = discord.ui.TextInput(label="Commentaire", placeholder="Ton avis (sans liens)", style=discord.TextStyle.paragraph, max_length=500, required=True)
        self.add_item(self.note)
        self.add_item(self.commentaire)
    async def on_submit(self, interaction: discord.Interaction):
        if not self.note.value.isdigit() or not (0 <= int(self.note.value) <= 10):
            await interaction.response.send_message("❌ Note entre 0 et 10.", ephemeral=True); return
        if contains_forbidden_link(self.commentaire.value):
            await interaction.response.send_message("❌ Liens interdits.", ephemeral=True); return
        channel = interaction.client.get_channel(REVIEW_CHANNEL_ID)
        if not channel:
            await interaction.response.send_message("❌ Salon avis introuvable.", ephemeral=True); return
        embed = discord.Embed(title="⭐ Nouvel Avis", color=BLACK)
        embed.set_author(name=str(interaction.user), icon_url=interaction.user.display_avatar.url)
        embed.add_field(name="Note", value=f"**{self.note.value}/10**", inline=True)
        embed.add_field(name="Commentaire", value=self.commentaire.value, inline=False)
        await channel.send(embed=embed)
        await interaction.response.send_message("✅ Merci ! Avis envoyé.", ephemeral=True)

class PanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(ModuleSelect())
    @discord.ui.button(label="💳 Crédits", style=discord.ButtonStyle.secondary, custom_id="panel_credits", row=1)
    async def credits_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        member = interaction.user
        if has_unlimited_role(member):
            embed = discord.Embed(title="💳 Tes crédits", description="♾️ **Recherches illimitées**.", color=BLACK)
        else:
            embed = discord.Embed(title="💳 Tes crédits", description=f"Il te reste **{get_user_credits(member.id)}** recherche(s) aujourd'hui.", color=BLACK)
        await interaction.response.send_message(embed=embed, ephemeral=True)
    @discord.ui.button(label="⭐ Avis", style=discord.ButtonStyle.secondary, custom_id="panel_review", row=1)
    async def review_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ReviewModal())

class IntelSeekBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        super().__init__(command_prefix="+", intents=intents)
    async def setup_hook(self):
        await self.tree.sync()
        print("✅ Slash commands synchronisées.")

bot = IntelSeekBot()

def build_panel_embed():
    embed = discord.Embed(
        title="🕵️‍♂️ INTELSEEK #2k27",
        description="Bienvenue sur le panel **IntelSeek**.\n\n"
                    "🔎 Sélectionne un module ci-dessous.\n"
                    "💳 **Crédits** : voir ton solde.\n"
                    "⭐ **Avis** : donner ton avis.",
        color=BLACK
    )
    embed.set_footer(text="IntelSeek • Thème noir")
    return embed

@bot.command(name="panel")
async def panel(ctx):
    print(f"📥 +panel reçu dans {ctx.channel.name} par {ctx.author}")
    if os.path.exists(BANNER_PATH):
        file = discord.File(BANNER_PATH, filename="banner.png")
        embed = build_panel_embed()
        embed.set_image(url="attachment://banner.png")
        await ctx.send(embed=embed, view=PanelView(), file=file)
    else:
        await ctx.send(embed=build_panel_embed(), view=PanelView())

@bot.tree.command(name="panel", description="Ouvrir le panel IntelSeek")
async def slash_panel(interaction: discord.Interaction):
    if os.path.exists(BANNER_PATH):
        file = discord.File(BANNER_PATH, filename="banner.png")
        embed = build_panel_embed()
        embed.set_image(url="attachment://banner.png")
        await interaction.response.send_message(embed=embed, view=PanelView(), file=file)
    else:
        await interaction.response.send_message(embed=build_panel_embed(), view=PanelView())

@bot.event
async def on_ready():
    print(f"✅ Connecté en tant que {bot.user}")
    print(f"📡 Sur {len(bot.guilds)} serveur(s)")
    await bot.change_presence(status=discord.Status.dnd, activity=discord.Activity(type=discord.ActivityType.watching, name="IntelSeek #2k27"))
    print("🔴 Statut DND activé.")

class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b"IntelSeek bot is alive")
    def log_message(self, *args): pass

def run_health_server():
    port = int(os.getenv("PORT", 10000))
    HTTPServer(("0.0.0.0", port), HealthHandler).serve_forever()

if __name__ == "__main__":
    threading.Thread(target=run_health_server, daemon=True).start()
    bot.run(TOKEN)
