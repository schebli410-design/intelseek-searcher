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
def get_valid_field(d, keys):
    for k in keys:
        if k in d and d[k] not in (None, "", "N/A", "None", "none", [], {}):
            val = str(d[k]).strip()
            if val and val.upper() not in ("N/A", "NONE", "NULL"):
                return val
    return None

def calc_age(naissance_str):
    if not naissance_str:
        return None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            d = datetime.datetime.strptime(naissance_str[:10], fmt).date()
            today = datetime.date.today()
            age = today.year - d.year - ((today.month, today.day) < (d.month, d.day))
            return f"{age} ans"
        except Exception:
            continue
    return None

def extract_clean_record(item):
    data = item.get("data", item)
    if isinstance(data, dict) and "data" in data and isinstance(data["data"], dict):
        data = data["data"]
    if not isinstance(data, dict):
        return {"info": str(data)}
    clean = {}
    for k, v in data.items():
        if v in (None, "", "N/A", "None", [], {}):
            continue
        if isinstance(v, (dict, list)):
            s = json.dumps(v, ensure_ascii=False)
            if len(s) > 120:
                s = s[:117] + "..."
            clean[k] = s
        else:
            clean[k] = str(v)
    return clean

EMOJI_MAP = {
    "civilité": "👤", "civilite": "👤", "prenom": "📛", "nom": "📛",
    "nom_prenom": "📛", "telephone": "📞", "email": "📧",
    "adresse": "🏠", "ville": "🏙️", "code_postal": "📮", "pays": "🌍",
    "date_naissance": "🎂", "naissance": "🎂", "age": "🎂",
    "id": "🆔", "user_id": "🆔", "discord_id": "🆔",
    "username": "🏷️", "pseudo": "🏷️", "display_name": "🏷️",
    "created_at": "📅", "latest_post_date": "📅", "occupation": "💼",
    "metro": "📍", "criteria": "🔎", "fallback": "♻️", "genre": "⚧", "sexe": "⚧",
    "situation": "📌", "statut": "📌", "qualite": "👤", "matricule": "🆔",
}

# --- Panel unique paginé (format exact demandé, copiable, fluide) ---
class UniversalPaginator(discord.ui.View):
    def __init__(self, records, query, credits, total, module_key):
        super().__init__(timeout=None)
        self.records = records
        self.query = query
        self.credits = credits
        self.total = total
        self.module_key = module_key
        self.index = 0
        self._cache = {}

        self.prev_btn = discord.ui.Button(label="◀ Précédent", style=discord.ButtonStyle.secondary)
        self.next_btn = discord.ui.Button(label="Suivant ▶", style=discord.ButtonStyle.secondary)
        self.prev_btn.callback = self.prev
        self.next_btn.callback = self.next
        self.add_item(self.prev_btn)
        self.add_item(self.next_btn)
        self.update_buttons()

    def update_buttons(self):
        self.prev_btn.disabled = self.index <= 0
        self.next_btn.disabled = self.index >= len(self.records) - 1

    def build_embed(self, idx=None):
        if idx is None:
            idx = self.index
        if idx in self._cache:
            return self._cache[idx]

        rec = self.records[idx]
        ds = rec.get("dataset", "Inconnu")
        data = rec.get("data", {})
        clean = extract_clean_record({"data": data})

        # Construction exacte :
        # 2 backticks au début, ligne vide entre chaque critère, 2 backticks à la fin
        lines = []
        lines.append("``")
        lines.append(f"🕵️ {MODULES[self.module_key]['label']} — {self.query}")
        lines.append("")
        lines.append(f"📄 Panel • {idx+1}/{len(self.records)}")
        lines.append("")
        lines.append(f"📁 Source : {ds}")

        if self.module_key == "identite":
            nom = get_valid_field(clean, ["nom", "nom_famille", "lastname"])
            prenom = get_valid_field(clean, ["prenom", "firstname"])
            naissance = get_valid_field(clean, ["naissance", "date_naissance", "birth"])
            age = calc_age(naissance)
            genre = get_valid_field(clean, ["genre", "sexe", "gender"])
            situation = get_valid_field(clean, ["situation", "statut"])
            email = get_valid_field(clean, ["email", "mail"])
            tel = get_valid_field(clean, ["telephone", "telephones", "tel", "phone"])
            adresse = get_valid_field(clean, ["adresse", "address"])
            cp = get_valid_field(clean, ["code_postal", "cp", "zip"])
            ville = get_valid_field(clean, ["ville", "city"])
            matricule = get_valid_field(clean, ["matricule", "matricule_db", "id"])
            qualite = get_valid_field(clean, ["qualite", "civilité", "title"])

            if nom or prenom:
                lines.append("")
                lines.append(f"📛 Nom & Prénom : {(nom or '')} {(prenom or '')}".strip())
            if qualite:
                lines.append("")
                lines.append(f"👤 Qualité : {qualite}")
            if naissance:
                lines.append("")
                l = f"🎂 Naissance : {naissance}"
                if age:
                    l += f" ({age})"
                lines.append(l)
            elif age:
                lines.append("")
                lines.append(f"🎂 Âge : {age}")
            if genre:
                lines.append("")
                lines.append(f"⚧ Genre : {genre}")
            if situation:
                lines.append("")
                lines.append(f"📌 Situation : {situation}")
            if email:
                lines.append("")
                lines.append(f"📧 Email : {email}")
            if tel:
                lines.append("")
                lines.append(f"📞 Téléphone : {tel}")
            if adresse:
                lines.append("")
                lines.append(f"🏠 Adresse : {adresse}")
            if cp:
                lines.append("")
                lines.append(f"📮 Code postal : {cp}")
            if ville:
                lines.append("")
                lines.append(f"🏙️ Ville : {ville}")
            if matricule:
                lines.append("")
                lines.append(f"🆔 Matricule DB : {matricule}")
        else:
            for k, v in clean.items():
                label = k.replace("_", " ").capitalize()
                emoji = EMOJI_MAP.get(k.lower(), "▫️")
                lines.append("")
                lines.append(f"{emoji} {label} : {v}")

        lines.append("")
        lines.append(f"IntelSeek • Total : {self.total} • Crédits API : {self.credits}")
        lines.append("``")

        desc = "\n".join(lines)
        embed = discord.Embed(description=desc, color=BLACK)
        self._cache[idx] = embed
        return embed

    async def prev(self, interaction: discord.Interaction):
        if self.index > 0:
            self.index -= 1
            self.update_buttons()
            await interaction.response.edit_message(embed=self.build_embed(), view=self)

    async def next(self, interaction: discord.Interaction):
        if self.index < len(self.records) - 1:
            self.index += 1
            self.update_buttons()
            await interaction.response.edit_message(embed=self.build_embed(), view=self)

# --- Modal ---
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
            embed = discord.Embed(title="❌ Erreur API", description=f"Code : {data.get('code')}\nMessage : {data.get('error')}", color=BLACK)
            await interaction.followup.send(embed=embed, ephemeral=True)
            return

        results = data.get("results", [])
        total = data.get("total", 0)
        credits = data.get("credits_left", "N/A")

        if not results or total == 0:
            embed = discord.Embed(title="❌ Aucun résultat", description=f"Aucune fiche trouvée pour {self.query.value}.", color=BLACK)
            embed.set_footer(text=f"IntelSeek • Crédits API : {credits}")
            await interaction.followup.send(embed=embed, ephemeral=True)
            return

        flat_records = []
        for item in results:
            ds = item.get("dataset", "Inconnu")
            d = item.get("data", {})
            if isinstance(d, dict) and "results" in d and isinstance(d["results"], list):
                for sub in d["results"]:
                    sub_ds = sub.get("source", sub.get("dataset", ds))
                    flat_records.append({"dataset": sub_ds, "data": sub.get("data", sub)})
            else:
                flat_records.append({"dataset": ds, "data": d})

        view = UniversalPaginator(flat_records, self.query.value, credits, total, self.module_key)
        await interaction.followup.send(embed=view.build_embed(), view=view, ephemeral=True)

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
        embed.add_field(name="Format attendu", value=m["example"], inline=False)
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
            embed = discord.Embed(title="💳 Tes crédits", description="♾️ Recherches illimitées.", color=BLACK)
        else:
            embed = discord.Embed(title="💳 Tes crédits", description=f"Il te reste {get_user_credits(member.id)} recherche(s) aujourd'hui.", color=BLACK)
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
        description="Bienvenue sur le panel IntelSeek.\n\n"
                    "🔎 Sélectionne un module ci-dessous.\n"
                    "💳 Crédits : voir ton solde.\n"
                    "⭐ Avis : donner ton avis.",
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
