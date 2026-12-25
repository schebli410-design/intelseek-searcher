import os
import re
import io
import json
import asyncio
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
IPGEO_API_KEY = os.getenv("IPGEO_API_KEY", "")
BASE_URL = "https://breachscan.bio/api/public/v1"
IPGEO_BASE = "https://api.ipgeolocation.io/v3/ipgeo"
REVIEW_CHANNEL_ID = int(os.getenv("REVIEW_CHANNEL_ID", "1584429091455770774"))

# --- Arees API ---
AREES_BASE = "https://arees.top/api/external/v1"
AREES_API_KEYS = [
    k.strip() for k in (os.getenv("AREES_API_KEYS", "") or "").split(",") if k.strip()
] or [
    "ares_ext_ICI34sMyzvyiyxVdMEa5DzMUZZ8flSNj6aVgmulz-YQ",
    "ares_ext_k5PmUkQJn0jTW8N7rrBu8dluLClvX-bPQX35B_lZ5Do",
    "ares_ext_VXzzB53NaWD6FtoSi2tCpeXYAZH9N8WBYHnsH6UxtUA",
]

UNLIMITED_IDS = {
    int(os.getenv("UNLIMITED_ID_1", "365865004429213697")),
    int(os.getenv("UNLIMITED_ID_2", "1570597577827549195")),
}

CREDIT_MANAGER_ROLE_ID = 1584999722442031134

BLACK = discord.Color.from_rgb(0, 0, 0)
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
BANNER_PATH = os.path.join(BASE_DIR, "banner.png")
DB_FILE = os.path.join(BASE_DIR, "credits_db.json")
IP_FILE = os.path.join(BASE_DIR, "ip_accounts.json")
CONFIG_FILE = os.path.join(BASE_DIR, "config.json")

DAILY_CREDITS = 4

# --- Emojis personnalisés DataFix ---
EMOJI_LOUPE = "<:loupe:1585351746912395284>"
EMOJI_FICHIER = "<a:fichier:1585349923765882964>"
EMOJI_DC = "<:dc:1585347783244775524>"
EMOJI_SNAP = "<:snap:1585348786429894666>"
EMOJI_TIKTOK = "<:tiktok:1585350739230859414>"
EMOJI_YOUTUBE = "<:youtube:1585350853718581399>"
EMOJI_TWITCH = "<:twitch:1585350710659383296>"
EMOJI_REDIT = "<:reedit:1585350939219591299>"
EMOJI_GITHUB = "<:github:1585350781874213076>"
EMOJI_FIVEM = "<:fivem:1585351000749768744>"
EMOJI_ROBLOX = "<:roblox:1585350881333747742>"
EMOJI_MINE = "<:mine:1585350968701358191>"
EMOJI_XBOX = "<:xbox:1585350682024743112>"
EMOJI_WEWE = "<a:wewe:1585360690611355658>"

EMOJI_AVIS = "<:avis:1585351782345875507>"
EMOJI_SEARCH = "<:loupe:1585351746912395284>"
EMOJI_CREDIT = "<a:atls:1585361559717150981>"
EMOJI_ONLINE = "<a:online:1585349333266595900>"

# --- Stockage ---
def load_json(path):
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r") as f:
            return json.load(f)
    except Exception:
        return {}

def save_json(path, data):
    with open(path, "w") as f:
        json.dump(data, f, indent=4)

def load_db(): return load_json(DB_FILE)
def save_db(data): save_json(DB_FILE, data)
def load_ip_map(): return load_json(IP_FILE)
def save_ip_map(data): save_json(IP_FILE, data)
def load_config(): return load_json(CONFIG_FILE)
def save_config(data): save_json(CONFIG_FILE, data)

def has_review_reminded_today(user_id):
    return load_config().get(f"reminded_{user_id}") == datetime.date.today().isoformat()

def mark_review_reminded(user_id):
    cfg = load_config()
    cfg[f"reminded_{user_id}"] = datetime.date.today().isoformat()
    save_config(cfg)

def is_unlimited(user_id):
    return user_id in UNLIMITED_IDS

def get_cluster_id(user_id, ip=None):
    if not ip or ip in ("", "unknown", "None"):
        return str(user_id)
    ip_map = load_ip_map()
    for cluster, ips in ip_map.items():
        if ip in ips:
            return cluster
    return str(user_id)

def register_ip(user_id, ip):
    if not ip or ip in ("", "unknown", "None"):
        return
    ip_map = load_ip_map()
    cluster = get_cluster_id(user_id, ip)
    ips = set(ip_map.get(cluster, []))
    ips.add(ip)
    ip_map[cluster] = list(ips)
    save_ip_map(ip_map)

def get_credits(identifier, user_id):
    if is_unlimited(user_id):
        return 999999
    db = load_db()
    today = datetime.date.today().isoformat()
    key = str(identifier)
    if key not in db or db[key].get("date") != today:
        db[key] = {"date": today, "credits": DAILY_CREDITS}
        save_db(db)
    return db[key]["credits"]

def use_credit(identifier, user_id):
    if is_unlimited(user_id):
        return True
    db = load_db()
    today = datetime.date.today().isoformat()
    key = str(identifier)
    if key not in db or db[key].get("date") != today:
        db[key] = {"date": today, "credits": DAILY_CREDITS}
    if db[key]["credits"] > 0:
        db[key]["credits"] -= 1
        save_db(db)
        return True
    return False

def refund_credit(identifier, user_id):
    if is_unlimited(user_id):
        return
    db = load_db()
    today = datetime.date.today().isoformat()
    key = str(identifier)
    if key in db and db[key].get("date") == today:
        db[key]["credits"] = db[key].get("credits", 0) + 1
        save_db(db)

def add_credits_to_user(user_id, amount):
    db = load_db()
    today = datetime.date.today().isoformat()
    key = str(user_id)
    if key not in db or db[key].get("date") != today:
        db[key] = {"date": today, "credits": DAILY_CREDITS}
    db[key]["credits"] += amount
    save_db(db)

LINK_REGEX = re.compile(r"(discord\.gg/\S+|\.gg/\S+|/exemple|https?://\S+|www\.\S+)", re.IGNORECASE)
URL_REGEX = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
def contains_forbidden_link(text: str):
    return bool(LINK_REGEX.search(text))

# --- Validation Nom/Prénom ---
NAME_CLEAN_RE = re.compile(r"[^a-zA-ZÀ-ÿ\s\-']")
NAME_VALID_RE = re.compile(r"^[a-zA-ZÀ-ÿ][a-zA-ZÀ-ÿ\s\-']*$")

def clean_name(value: str) -> str:
    value = (value or "").strip()
    value = NAME_CLEAN_RE.sub(" ", value)
    return re.sub(r"\s+", " ", value).strip()

def is_valid_name(value: str) -> bool:
    value = clean_name(value)
    if len(value) < 2 or any(ch.isdigit() for ch in value):
        return False
    return bool(NAME_VALID_RE.match(value))

def detect_nom_prenom(text: str):
    text = clean_name(text)
    if not text: return None, None
    parts = text.split()
    if len(parts) == 1: return parts[0], None
    if len(parts) == 2: return parts[0], parts[1]
    return parts[0], " ".join(parts[1:])

# --- Modules ---
MODULES = {
    "advanced": {"label": "Recherche Avancée", "emoji": EMOJI_LOUPE, "desc": "Recherche multi-critères.", "example": "Formulaire"},
    "ip": {"label": "IP Lookup", "emoji": EMOJI_LOUPE, "desc": "Géolocalisation, FAI, sécurité d'une IP.", "example": "91.128.103.196"},
    "all": {"label": "Tout (All)", "emoji": EMOJI_FICHIER, "desc": "Toutes les bases en même temps.", "example": "nom, email, IP, pseudo"},
    "discord": {"label": "Discord", "emoji": EMOJI_DC, "desc": "Historique des pseudos (previous names) d'un ID Discord.", "example": "123456789012345678"},
    "snapchat": {"label": "Snapchat", "emoji": EMOJI_SNAP, "desc": "Username et anciens usernames.", "example": "username"},
    "tiktok": {"label": "TikTok", "emoji": EMOJI_TIKTOK, "desc": "Email ou téléphone.", "example": "email ou téléphone"},
    "youtube": {"label": "YouTube", "emoji": EMOJI_YOUTUBE, "desc": "Chaîne YouTube.", "example": "nom de chaîne"},
    "twitch": {"label": "Twitch", "emoji": EMOJI_TWITCH, "desc": "Pseudo Twitch.", "example": "twitchdev"},
    "reddit": {"label": "Reddit", "emoji": EMOJI_REDIT, "desc": "Pseudo Reddit.", "example": "spez"},
    "github": {"label": "GitHub", "emoji": EMOJI_GITHUB, "desc": "Profil et emails GitHub.", "example": "torvalds"},
    "fivem": {"label": "FiveM", "emoji": EMOJI_FIVEM, "desc": "ID, License, Username & IP.", "example": "username, license ou ID"},
    "roblox": {"label": "Roblox", "emoji": EMOJI_ROBLOX, "desc": "Profil Roblox et Discord lié.", "example": "builderman"},
    "minecraft": {"label": "Minecraft", "emoji": EMOJI_MINE, "desc": "Pseudo Minecraft.", "example": "Notch"},
    "xbox": {"label": "Xbox", "emoji": EMOJI_XBOX, "desc": "Gamertag Xbox.", "example": "Gamertag"},
    "medal": {"label": "Medal.tv", "emoji": EMOJI_WEWE, "desc": "Profil Medal.tv.", "example": "pseudo Medal"},
    "vin": {"label": "VIN (Châssis)", "emoji": EMOJI_FICHIER, "desc": "Numéro de châssis (17 car.).", "example": "WVWZZZ1JZXW000001"},
    "siren": {"label": "SIREN", "emoji": EMOJI_FICHIER, "desc": "Nom ou numéro SIREN.", "example": "Danone ou 552032534"},
    "iban": {"label": "IBAN", "emoji": EMOJI_FICHIER, "desc": "Banque et pays d'un IBAN.", "example": "FR76..."},
    "bic": {"label": "BIC / SWIFT", "emoji": EMOJI_FICHIER, "desc": "Code banque SWIFT.", "example": "BNPAFRPPXXX"},
    "nir": {"label": "NIR", "emoji": EMOJI_FICHIER, "desc": "Décodage numéro sécu.", "example": "1 85 05 78 006 084"},
}

async def api_request(endpoint, params=None):
    headers = {"Authorization": f"Bearer {API_KEY}"}
    timeout = aiohttp.ClientTimeout(total=25)
    for attempt in range(3):
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(f"{BASE_URL}{endpoint}", headers=headers, params=params) as resp:
                    text = await resp.text()
                    if resp.status in (502, 503, 504) and attempt < 2:
                        await asyncio.sleep(2 * (attempt + 1))
                        continue
                    try:
                        data = json.loads(text)
                    except Exception:
                        return resp.status, {"success": False, "code": "NO_RESULT", "error": "Aucun résultat trouvé."}
                    return resp.status, data
        except asyncio.TimeoutError:
            if attempt < 2:
                await asyncio.sleep(2 * (attempt + 1))
                continue
            return 408, {"success": False, "code": "TIMEOUT", "error": "L'API n'a pas répondu à temps."}
        except Exception:
            if attempt < 2:
                await asyncio.sleep(2 * (attempt + 1))
                continue
            return 500, {"success": False, "code": "CLIENT_ERROR", "error": "Erreur réseau."}
    return 502, {"success": False, "code": "NO_RESULT", "error": "Aucun résultat trouvé."}

# --- Rotation des clés Arees ---
_AREES_KEY_INDEX = 0
_AREES_KEY_LOCK = asyncio.Lock()

async def _next_arees_key():
    global _AREES_KEY_INDEX
    if not AREES_API_KEYS:
        return None
    async with _AREES_KEY_LOCK:
        idx = _AREES_KEY_INDEX % len(AREES_API_KEYS)
        _AREES_KEY_INDEX = (idx + 1) % len(AREES_API_KEYS)
        return AREES_API_KEYS[idx]

async def arees_request(endpoint, params=None):
    if not AREES_API_KEYS:
        return 500, {"success": False, "code": "NO_KEY", "error": "Aucune clé API Arees configurée."}

    timeout = aiohttp.ClientTimeout(total=25)
    last_status = 500
    last_data = {"success": False, "code": "CLIENT_ERROR", "error": "Erreur réseau."}

    for _key_attempt in range(len(AREES_API_KEYS)):
        key = await _next_arees_key()
        if not key:
            break
        headers = {"Authorization": f"Bearer {key}"}

        for attempt in range(3):
            try:
                async with aiohttp.ClientSession(timeout=timeout) as session:
                    async with session.get(f"{AREES_BASE}{endpoint}", headers=headers, params=params) as resp:
                        text = await resp.text()
                        status = resp.status

                        if status == 429:
                            retry_after = resp.headers.get("Retry-After", "5")
                            try:
                                wait = min(int(retry_after), 10)
                            except Exception:
                                wait = 5
                            if attempt < 2:
                                await asyncio.sleep(wait)
                                continue
                            last_status = status
                            last_data = {"success": False, "code": "RATE_LIMITED", "error": "Limite de requêtes atteinte."}
                            break

                        if status in (502, 503, 504) and attempt < 2:
                            await asyncio.sleep(2 * (attempt + 1))
                            continue

                        try:
                            data = json.loads(text)
                        except Exception:
                            data = {"success": False, "code": "NO_RESULT", "error": "Aucun résultat trouvé."}

                        code = str(data.get("code", ""))
                        if status in (401, 403) or code in (
                            "QUOTA_EXCEEDED", "RATE_LIMITED", "UNAUTHORIZED",
                            "FORBIDDEN", "IP_NOT_ALLOWED"
                        ):
                            last_status, last_data = status, data
                            break

                        return status, data

            except asyncio.TimeoutError:
                if attempt < 2:
                    await asyncio.sleep(2 * (attempt + 1))
                    continue
                last_status, last_data = 408, {"success": False, "code": "TIMEOUT", "error": "L'API n'a pas répondu à temps."}
                break
            except Exception:
                if attempt < 2:
                    await asyncio.sleep(2 * (attempt + 1))
                    continue
                last_status, last_data = 500, {"success": False, "code": "CLIENT_ERROR", "error": "Erreur réseau."}
                break

    return last_status, last_data

async def ipgeo_request(ip: str):
    if not IPGEO_API_KEY:
        return 500, {"error": "Clé API IPGeolocation manquante."}
    params = {"apiKey": IPGEO_API_KEY, "ip": ip, "include": "*"}
    timeout = aiohttp.ClientTimeout(total=25)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(IPGEO_BASE, params=params) as resp:
                text = await resp.text()
                try:
                    return resp.status, json.loads(text)
                except Exception:
                    return resp.status, {"error": "Réponse IPGeolocation invalide."}
    except Exception as e:
        return 500, {"error": f"Erreur IPGeolocation : {e}"}

def flatten_dict(d, parent_key="", sep="_"):
    items = {}
    if isinstance(d, dict):
        for k, v in d.items():
            new_key = f"{parent_key}{sep}{k}" if parent_key else k
            if isinstance(v, dict):
                items.update(flatten_dict(v, new_key, sep))
            else:
                items[new_key] = v
    return items

def is_empty(v):
    if v is None: return True
    if isinstance(v, str) and v.strip().upper() in ("", "N/A", "NONE", "NULL"): return True
    if isinstance(v, (list, dict)) and not v: return True
    return False

def record_has_data(rec):
    flat = flatten_dict(rec.get("data", {}))
    return any(not is_empty(v) for v in flat.values())

def extract_records(results):
    records = []
    for item in results:
        ds = item.get("dataset", "Inconnu")
        d = item.get("data", {})
        if not isinstance(d, dict):
            records.append({"dataset": ds, "data": d})
            continue
        sub_list = None
        if isinstance(d.get("results"), list):
            sub_list = d["results"]
        elif isinstance(d.get("result"), dict) and isinstance(d["result"].get("results"), list):
            sub_list = d["result"]["results"]
        if sub_list:
            for sub in sub_list:
                if not isinstance(sub, dict): continue
                sub_source = sub.get("source") or sub.get("dataset") or ds
                sub_data = sub.get("data", sub)
                records.append({"dataset": str(sub_source), "data": sub_data})
        else:
            records.append({"dataset": str(ds), "data": d})
    return [r for r in records if record_has_data(r)]

async def export_results(interaction: discord.Interaction, records, query, current_index=0):
    await interaction.response.defer(ephemeral=True)
    rec = records[current_index]
    raw = rec.get("data", {})
    flat = flatten_dict(raw)

    lines = [
        f"--- Résultat {current_index+1}/{len(records)} ---",
        f"Requête envoyée : {query}",
        f"Source : DataFix",
        ""
    ]

    lines.append(f"Requête :{query}")

    main_keys = [
        "civilite", "prenom", "nom", "date_naissance", "naissance",
        "situation", "genre", "sexe", "email", "mail", "telephone",
        "tel", "phone", "adresse", "code_postal", "cp", "ville",
        "matricule", "id"
    ]

    used = set()
    for k in main_keys:
        if k in flat and not is_empty(flat[k]):
            val = flat[k]
            label = k.replace("_", " ").capitalize()
            if k in ("date_naissance", "naissance") and val:
                age_str = ""
                m = re.search(r"(\d{2})/(\d{2})/(\d{4})", str(val))
                if m:
                    day, month, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
                else:
                    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", str(val))
                    if m:
                        year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
                    else:
                        year = month = day = None
                if year:
                    today = datetime.date.today()
                    age = today.year - year - ((today.month, today.day) < (month, day))
                    age_str = f" ({age} ans)"
                lines.append(f"• Date naissance : {val}{age_str}")
            else:
                lines.append(f"• {label} : {val}")
            used.add(k)

    parent_keys = [k for k in flat if k.startswith("parent_") and not is_empty(flat[k])]
    other_keys = [k for k in flat if k not in used and not k.startswith("parent_") and not is_empty(flat[k])]

    for k in other_keys:
        label = k.replace("_", " ").capitalize()
        lines.append(f"• {label} : {flat[k]}")

    if parent_keys:
        lines.append("─────────────────────────────")
        lines.append("PARENTS")
        lines.append("─────────────────────────────")
        for k in parent_keys:
            label = k.replace("parent_", "").replace("_", " ").lower()
            lines.append(f"• Parent {label} : {flat[k]}")

    content = "\n".join(lines)
    buffer = io.BytesIO(content.encode("utf-8"))
    file = discord.File(buffer, filename=f"DataFix_{int(datetime.datetime.now().timestamp())}.txt")

    await interaction.followup.send(
        content=f"📄 **Export DataFix** — Requête : `{query}` — Fiche {current_index+1}/{len(records)}",
        file=file, ephemeral=True
    )

# --- Bouton Google Maps (IP) ---
class IPMapView(discord.ui.View):
    def __init__(self, lat, lon, ip):
        super().__init__(timeout=None)
        self.lat, self.lon, self.ip = lat, lon, ip
        url = f"https://www.google.com/maps/search/?api=1&query={lat},{lon}"
        self.add_item(discord.ui.Button(
            label="📍 Voir sur Google Maps",
            style=discord.ButtonStyle.link,
            url=url
        ))

# --- Bouton Recherche Famille ---
class FamilySearchView(discord.ui.View):
    def __init__(self, query, cluster_id, user_id, parent_names):
        super().__init__(timeout=600)
        self.query = query
        self.cluster_id = cluster_id
        self.user_id = user_id
        self.parent_names = {n.lower() for n in parent_names if n}

    @discord.ui.button(label="🔎 Recherche famille", style=discord.ButtonStyle.primary)
    async def family_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.user_id:
            await interaction.response.send_message("❌ Ce bouton ne t'appartient pas.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        await execute_family_search(interaction, self.query, self.cluster_id, self.user_id, self.parent_names)

# --- Recherche famille (IA + filtre strict) ---
async def execute_family_search(interaction: discord.Interaction, query_str: str, cluster_id: str, user_id: int, parent_names: set):
    # On extrait le nom de famille de la requête (dernier mot) et on cherche par nom
    tokens = query_str.split()
    nom_famille = tokens[-1] if tokens else query_str
    if len(nom_famille) < 2:
        await interaction.followup.send("❌ Nom de famille trop court pour une recherche famille.", ephemeral=True)
        return

    # On récupère les infos de la cible (adresse, ville, tel, nom) depuis une recherche de base
    status, data = await api_request("/search", params={"type": "all", "query": query_str, "limit": 100})
    if not data.get("success"):
        await interaction.followup.send("❌ Impossible de récupérer les infos de la cible.", ephemeral=True)
        return
    base_records = extract_records(data.get("results", []))
    if not base_records:
        await interaction.followup.send("❌ Aucune fiche de base pour la recherche famille.", ephemeral=True)
        return

    # On agrège les critères de la cible (nom, adresse, ville, tel)
    target = base_records[0]["data"]
    flat_target = flatten_dict(target)
    target_nom = (flat_target.get("nom") or nom_famille).lower()
    target_ville = (flat_target.get("ville") or "").lower()
    target_cp = (flat_target.get("code_postal") or flat_target.get("cp") or "").lower()
    target_adresse = (flat_target.get("adresse") or "").lower()
    target_tel = (flat_target.get("telephone") or flat_target.get("tel") or flat_target.get("phone") or "").lower()

    # Recherche par nom de famille
    status2, data2 = await api_request("/search", params={"type": "all", "query": nom_famille, "limit": 100})
    if not data2.get("success"):
        await interaction.followup.send("❌ Aucun résultat pour la recherche famille.", ephemeral=True)
        return
    candidates = extract_records(data2.get("results", []))

    matches = []
    seen = set()
    for rec in candidates:
        d = rec.get("data", {})
        flat = flatten_dict(d)
        nom = (flat.get("nom") or "").lower()
        prenom = (flat.get("prenom") or "").lower()
        full_name = f"{prenom} {nom}".strip()

        # Exclure les parents déjà connus
        if any(p and (p in full_name or full_name in p) for p in parent_names):
            continue

        # Critères factuels
        crit = 0
        if nom and (nom == target_nom or nom in nom_famille.lower()):
            crit += 1
        ville = (flat.get("ville") or "").lower()
        if target_ville and ville and ville == target_ville:
            crit += 1
        cp = (flat.get("code_postal") or flat.get("cp") or "").lower()
        if target_cp and cp and cp == target_cp:
            crit += 1
        adr = (flat.get("adresse") or "").lower()
        if target_adresse and adr and adr == target_adresse:
            crit += 1
        tel = (flat.get("telephone") or flat.get("tel") or flat.get("phone") or "").lower()
        if target_tel and tel and tel == target_tel:
            crit += 1

        # Filtre strict : au moins 2 critères factuels
        if crit >= 2:
            key = (full_name, adr, tel)
            if key in seen:
                continue
            seen.add(key)
            matches.append({"rec": rec, "crit": crit, "full_name": full_name})

    if not matches:
        embed = discord.Embed(
            title="❌ Aucun membre de la famille trouvé",
            description="Aucun résultat ne partage au moins 2 critères factuels avec la cible (nom + adresse/ville/téléphone).",
            color=BLACK
        )
        await interaction.followup.send(embed=embed, ephemeral=True)
        return

    lines = ["```"]
    lines.append(f"Recherche famille — {query_str}")
    lines.append("")
    lines.append(f"Panel • 1/{len(matches)}")
    lines.append("")
    lines.append("Source : DataFix")
    lines.append(f"Requête :{nom_famille}")
    lines.append("─────────────────────────────")
    lines.append("MEMBRES POTENTIELS (≥2 critères)")
    lines.append("─────────────────────────────")

    for i, m in enumerate(matches[:20]):
        flat = flatten_dict(m["rec"].get("data", {}))
        lines.append("")
        lines.append(f"{i+1}. {m['full_name']}  ({m['crit']} critères)")
        for k in ("date_naissance", "adresse", "code_postal", "cp", "ville", "telephone", "tel", "email"):
            if k in flat and not is_empty(flat[k]):
                label = k.replace("_", " ").capitalize()
                lines.append(f"   • {label} : {flat[k]}")

    lines.append("")
    lines.append("─────────────────────────────")
    lines.append("```")

    desc = re.sub(r"<a?:\w+:\d+>", "", "\n".join(lines))
    if len(desc) > 3950:
        desc = desc[:3900] + "\n... [tronqué] ...\n```"
    await interaction.followup.send(embed=discord.Embed(description=desc, color=BLACK), ephemeral=True)

class EditSearchModal(discord.ui.Modal, title="Modifier la recherche"):
    def __init__(self, module_key, query_str, cluster_id, user_id):
        super().__init__()
        self.module_key = module_key
        self.cluster_id = cluster_id
        self.user_id = user_id
        self.new_query = discord.ui.TextInput(label="Nouvelle cible", placeholder=query_str, default=query_str, required=True)
        self.add_item(self.new_query)

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        await execute_search(interaction, self.module_key, self.new_query.value.strip(), self.cluster_id, self.user_id, cost_credit=False)

class UniversalPaginator(discord.ui.View):
    def __init__(self, records, query, credits, total, module_key, cluster_id, user_id):
        super().__init__(timeout=None)
        self.records, self.query, self.credits, self.total, self.module_key = records, query, credits, total, module_key
        self.cluster_id, self.user_id = cluster_id, user_id
        self.index = 0
        self._cache = {}
        self.edit_used = False
        self.prev_btn = discord.ui.Button(label="◀ Précédent", style=discord.ButtonStyle.secondary)
        self.export_btn = discord.ui.Button(label="Exporter", style=discord.ButtonStyle.primary)
        self.next_btn = discord.ui.Button(label="Suivant ▶", style=discord.ButtonStyle.secondary)
        self.edit_btn = discord.ui.Button(label="Modifier la recherche", style=discord.ButtonStyle.secondary)
        self.prev_btn.callback = self.prev
        self.export_btn.callback = self.export
        self.next_btn.callback = self.next
        self.edit_btn.callback = self.edit
        self.add_item(self.prev_btn); self.add_item(self.export_btn); self.add_item(self.next_btn); self.add_item(self.edit_btn)
        self.update_buttons()

    def update_buttons(self):
        self.prev_btn.disabled = self.index <= 0
        self.next_btn.disabled = self.index >= len(self.records) - 1

    def build_embed(self, idx=None):
        if idx is None: idx = self.index
        if idx in self._cache: return self._cache[idx]
        rec = self.records[idx]
        raw = rec.get("data", {})
        platform = MODULES[self.module_key]["label"]

        lines = ["```"]
        lines.append(f"{platform} — {self.query}")
        lines.append("")
        lines.append(f"Panel • {idx+1}/{len(self.records)}")
        lines.append("")
        lines.append("Source : DataFix")
        lines.append(f"Requête :{self.query}")

        if self.module_key == "discord":
            lines.append("─────────────────────────────")
            lines.append("Module hors ligne.")
            lines.append("─────────────────────────────")
        elif self.module_key == "advanced":
            flat = flatten_dict(raw)

            def add_line(label, value):
                if is_empty(value): return
                lines.append(f"• {label} : {value}")

            main_keys = [
                "civilite", "prenom", "nom", "date_naissance", "naissance",
                "situation", "genre", "sexe", "email", "mail", "telephone",
                "tel", "phone", "adresse", "code_postal", "cp", "ville",
                "matricule", "id"
            ]

            used = set()
            for k in main_keys:
                if k in flat and not is_empty(flat[k]):
                    val = flat[k]
                    label = k.replace("_", " ").capitalize()
                    if k in ("date_naissance", "naissance") and val:
                        age_str = ""
                        m = re.search(r"(\d{2})/(\d{2})/(\d{4})", str(val))
                        if m:
                            day, month, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
                        else:
                            m = re.search(r"(\d{4})-(\d{2})-(\d{2})", str(val))
                            if m:
                                year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
                            else:
                                year = month = day = None
                        if year:
                            today = datetime.date.today()
                            age = today.year - year - ((today.month, today.day) < (month, day))
                            age_str = f" ({age} ans)"
                        add_line("Date naissance", f"{val}{age_str}")
                    else:
                        add_line(label, val)
                    used.add(k)

            parent_keys = [k for k in flat if k.startswith("parent_") and not is_empty(flat[k])]
            other_keys = [k for k in flat if k not in used and not k.startswith("parent_") and not is_empty(flat[k])]

            if parent_keys:
                lines.append("─────────────────────────────")
                lines.append("PARENTS")
                lines.append("─────────────────────────────")
                for k in parent_keys:
                    label = k.replace("parent_", "").replace("_", " ").lower()
                    add_line(f"Parent {label}", flat[k])

            if other_keys:
                for k in other_keys:
                    label = k.replace("_", " ").capitalize()
                    add_line(label, flat[k])
        else:
            flat = flatten_dict(raw)

            parent_keys = [k for k in flat if k.startswith("parent_") and not is_empty(flat[k])]
            other_keys = [k for k in flat if not k.startswith("parent_") and not is_empty(flat[k])]

            for k in other_keys:
                v = flat[k]
                label = k.replace("_", " ").capitalize()
                if isinstance(v, list):
                    if len(v) == 1:
                        lines.append(f"• {label} : {v[0]}")
                    else:
                        lines.append(f"• {label} :")
                        for item in v:
                            lines.append(f"  • {item}")
                else:
                    lines.append(f"• {label} : {v}")

            if parent_keys:
                lines.append("─────────────────────────────")
                lines.append("PARENTS")
                lines.append("─────────────────────────────")
                for k in parent_keys:
                    label = k.replace("parent_", "").replace("_", " ").lower()
                    lines.append(f"• Parent {label} : {flat[k]}")

        lines.append("")
        lines.append("```")

        desc = re.sub(r"<a?:\w+:\d+>", "", "\n".join(lines))
        if len(desc) > 3950: desc = desc[:3900] + "\n... [tronqué] ...\n```"
        embed = discord.Embed(description=desc, color=BLACK)
        self._cache[idx] = embed
        return embed

    async def prev(self, interaction):
        if self.index > 0:
            self.index -= 1; self.update_buttons()
            await interaction.response.edit_message(embed=self.build_embed(), view=self)

    async def next(self, interaction):
        if self.index < len(self.records) - 1:
            self.index += 1; self.update_buttons()
            await interaction.response.edit_message(embed=self.build_embed(), view=self)

    async def export(self, interaction):
        await export_results(interaction, self.records, self.query, self.index)

    async def edit(self, interaction):
        if self.edit_used:
            await interaction.response.send_message("❌ Tu as déjà utilisé la modification gratuite pour cette recherche.", ephemeral=True)
            return
        self.edit_used = True
        await interaction.response.send_modal(EditSearchModal(self.module_key, self.query, self.cluster_id, self.user_id))

REMINDER_LOCK = asyncio.Lock()

async def schedule_review_reminder(user_id: int):
    if not bot.is_ready(): return
    if has_review_reminded_today(user_id): return
    async with REMINDER_LOCK:
        if has_review_reminded_today(user_id): return
        mark_review_reminded(user_id)
    async def _send():
        await asyncio.sleep(60)
        try:
            user = await bot.fetch_user(user_id)
            embed = discord.Embed(
                title="⭐ Votre avis sur DataFix",
                description="Vous avez utilisé DataFix aujourd'hui !\nSouhaitez-vous laisser un avis sur votre expérience ?",
                color=BLACK
            )
            await user.send(embed=embed, view=ReviewReminderView())
        except Exception: pass
    asyncio.create_task(_send())

async def execute_search(interaction: discord.Interaction, module_key: str, query_str: str, cluster_id: str, user_id: int, cost_credit=True):
    try:
        if MODULES.get(module_key, {}).get("offline"):
            await interaction.followup.send("🔴 Ce module est hors ligne.", ephemeral=True)
            return

        if cost_credit:
            if not is_unlimited(user_id) and not use_credit(cluster_id, user_id):
                await interaction.followup.send("❌ Crédits épuisés.", ephemeral=True); return

        status, data = await api_request("/search", params={"type": module_key, "query": query_str, "limit": 100})
        code = str(data.get("code", ""))
        if not data.get("success"):
            if code in ("NO_RESULT", "TIMEOUT", "CLIENT_ERROR") or code.startswith("HTTP_50"):
                if cost_credit: refund_credit(cluster_id, user_id)
                embed = discord.Embed(title="❌ Aucun résultat", description=f"Aucune fiche trouvée pour : `{query_str}`", color=BLACK)
                await interaction.followup.send(embed=embed, ephemeral=True); return
            err = str(data.get("error", "Erreur inconnue"))[:300]
            embed = discord.Embed(title="❌ Erreur API", description=f"Code : `{data.get('code')}`\nMessage : {err}", color=BLACK)
            await interaction.followup.send(embed=embed, ephemeral=True); return

        results = data.get("results", [])
        total = data.get("total", 0)
        credits = data.get("credits_left", "N/A")
        if not results or total == 0:
            if cost_credit: refund_credit(cluster_id, user_id)
            embed = discord.Embed(title="❌ Aucun résultat", description=f"Aucune fiche trouvée pour : `{query_str}`", color=BLACK)
            await interaction.followup.send(embed=embed, ephemeral=True); return

        flat_records = extract_records(results)
        if not flat_records:
            if cost_credit: refund_credit(cluster_id, user_id)
            embed = discord.Embed(title="❌ Aucun résultat exploitable", description="Les fiches renvoyées sont vides.", color=BLACK)
            await interaction.followup.send(embed=embed, ephemeral=True); return

        await schedule_review_reminder(user_id)
        view = UniversalPaginator(flat_records, query_str, credits, len(flat_records), module_key, cluster_id, user_id)
        await interaction.followup.send(embed=view.build_embed(), view=view, ephemeral=True)

    except Exception as e:
        if cost_credit: refund_credit(cluster_id, user_id)
        try:
            embed = discord.Embed(title="❌ Erreur interne", description=f"`{type(e).__name__}: {str(e)[:300]}`", color=BLACK)
            if interaction.response.is_done(): await interaction.followup.send(embed=embed, ephemeral=True)
            else: await interaction.response.send_message(embed=embed, ephemeral=True)
        except Exception: pass

async def execute_ip_lookup(interaction: discord.Interaction, ip_str: str, cluster_id: str, user_id: int):
    status, data = await ipgeo_request(ip_str)
    if status != 200 or "error" in data:
        refund_credit(cluster_id, user_id)
        embed = discord.Embed(title="❌ Erreur IP Lookup", description=str(data.get("error", "IP invalide ou API indisponible."))[:300], color=BLACK)
        await interaction.followup.send(embed=embed, ephemeral=True); return
    def g(d, *keys, default="N/A"):
        for k in keys:
            v = d.get(k)
            if v not in (None, "", [], {}): return v
        return default
    def yesno(v): return "✅ Oui" if v else "❌ Non" if isinstance(v, bool) else str(v)
    loc, asn, sec, abuse, tz, net, comp, ua = (data.get(x, {}) or {} for x in ("location","asn","security","abuse","time_zone","network","company","user_agent"))
    lines = ["```", f"IP Lookup — {ip_str}", "", "Panel • 1/1", "", "Source : DataFix", "", f"IP : {g(data, 'ip')}"]
    lines += ["", "Localisation :", f"  • Pays : {g(loc,'country_name')} ({g(loc,'country_code2')})", f"  • Ville : {g(loc,'city')}", f"  • Région : {g(loc,'state_prov')}", f"  • Code postal : {g(loc,'zipcode')}", f"  • Latitude : {g(loc,'latitude')}", f"  • Longitude : {g(loc,'longitude')}"]
    lines += ["", "Réseau & FAI :", f"  • ASN : {g(asn,'as_number')} — {g(asn,'organization')}", f"  • Route : {g(net,'route')}", f"  • Entreprise : {g(comp,'name')}"]
    lines += ["", "Fuseau :", f"  • Nom : {g(tz,'name')}", f"  • Heure locale : {g(tz,'current_time')}"]
    if sec: lines += ["", "Sécurité :", f"  • Threat Score : {g(sec,'threat_score')}", f"  • VPN : {yesno(sec.get('is_vpn'))}", f"  • Tor : {yesno(sec.get('is_tor'))}", f"  • Proxy : {yesno(sec.get('is_proxy'))}"]
    if abuse: lines += ["", "Abuse :", f"  • Nom : {g(abuse,'name')}", f"  • Emails : {abuse.get('emails')}"]
    if ua: lines += ["", "User-Agent :", f"  • Chaîne : {g(ua,'user_agent_string')}", f"  • OS : {g(ua.get('operating_system',{}),'name')}"]
    lines += ["", "─────────────────────────────", "```"]
    desc = re.sub(r"<a?:\w+:\d+>", "", "\n".join(lines))
    if len(desc) > 3950: desc = desc[:3900] + "\n... [tronqué] ...\n```"
    lat = g(loc, "latitude", default=None)
    lon = g(loc, "longitude", default=None)
    view = IPMapView(lat, lon, ip_str) if lat and lon else None
    await interaction.followup.send(embed=discord.Embed(description=desc, color=BLACK), view=view, ephemeral=True)

async def execute_discord_names(interaction: discord.Interaction, user_id_str: str, cluster_id: str, requester_id: int):
    status, data = await arees_request(f"/users/{user_id_str}/names")
    if status != 200 or not data.get("success"):
        refund_credit(cluster_id, requester_id)
        code = data.get("code", "ERROR")
        err = str(data.get("error", "Erreur inconnue"))[:300]
        embed = discord.Embed(
            title="❌ Erreur Discord History",
            description=f"Code : `{code}`\nMessage : {err}",
            color=BLACK
        )
        await interaction.followup.send(embed=embed, ephemeral=True)
        return

    usernames = data.get("usernames", []) or []
    display_names = data.get("displayNames", []) or []
    guild_tags = data.get("guildTags", []) or []

    if not (usernames or display_names or guild_tags):
        refund_credit(cluster_id, requester_id)
        embed = discord.Embed(
            title="❌ Aucun résultat",
            description=f"Aucun pseudo observé pour l'ID `{user_id_str}`.",
            color=BLACK
        )
        await interaction.followup.send(embed=embed, ephemeral=True)
        return

    def fmt_date(d):
        if not d: return "N/A"
        try:
            return datetime.datetime.fromisoformat(d.replace("Z", "+00:00")).strftime("%d/%m/%Y %H:%M")
        except Exception:
            return str(d)

    lines = ["```"]
    lines.append(f"Discord History — {user_id_str}")
    lines.append("")
    lines.append("Panel • 1/1")
    lines.append("")
    lines.append("Source : DataFix")
    lines.append(f"Requête :{user_id_str}")
    lines.append("─────────────────────────────")
    lines.append("PREVIOUS NAMES")
    lines.append("─────────────────────────────")

    if usernames:
        lines.append("")
        lines.append("Usernames :")
        for u in sorted(usernames, key=lambda x: x.get("observedAt") or "", reverse=True):
            val = u.get("value") or "N/A"
            lines.append(f"  • {val}  ({fmt_date(u.get('observedAt'))})")

    if display_names:
        lines.append("")
        lines.append("Display names :")
        for d in sorted(display_names, key=lambda x: x.get("observedAt") or "", reverse=True):
            val = d.get("value") or "N/A"
            lines.append(f"  • {val}  ({fmt_date(d.get('observedAt'))})")

    if guild_tags:
        lines.append("")
        lines.append("Guild tags :")
        for g in sorted(guild_tags, key=lambda x: x.get("observedAt") or "", reverse=True):
            val = g.get("value") or "N/A"
            lines.append(f"  • {val}  ({fmt_date(g.get('observedAt'))})")

    lines.append("")
    lines.append("─────────────────────────────")
    lines.append("```")

    desc = re.sub(r"<a?:\w+:\d+>", "", "\n".join(lines))
    if len(desc) > 3950:
        desc = desc[:3900] + "\n... [tronqué] ...\n```"
    await interaction.followup.send(embed=discord.Embed(description=desc, color=BLACK), ephemeral=True)

class AdvancedModal(discord.ui.Modal, title="Recherche Avancée"):
    def __init__(self):
        super().__init__()
        self.nom_prenom = discord.ui.TextInput(label="Nom & Prénom", placeholder="Dupont Jean", required=False)
        self.cp_ville = discord.ui.TextInput(label="Code postal / Ville", placeholder="75012 PARIS", required=False)
        self.age = discord.ui.TextInput(label="Âge", placeholder="35", required=False)
        self.tel = discord.ui.TextInput(label="Téléphone", placeholder="0612345678", required=False)
        self.adresse = discord.ui.TextInput(label="Adresse", placeholder="12 rue de la Paix", required=False)
        for f in (self.nom_prenom, self.cp_ville, self.age, self.tel, self.adresse): self.add_item(f)

    async def on_submit(self, interaction: discord.Interaction):
        member = interaction.user; cluster = get_cluster_id(member.id)
        if not is_unlimited(member.id) and not use_credit(cluster, member.id):
            await interaction.response.send_message("❌ Crédits épuisés.", ephemeral=True); return
        raw_name = self.nom_prenom.value.strip()
        if raw_name and not is_valid_name(raw_name):
            refund_credit(cluster, member.id)
            embed = discord.Embed(title="❌ Nom / Prénom invalide", description="Uniquement des lettres, tirets ou apostrophes (min. 2 lettres, pas de chiffres).", color=BLACK)
            await interaction.response.send_message(embed=embed, ephemeral=True); return
        age_raw = self.age.value.strip()
        age_param = ""
        if age_raw:
            m = re.search(r"\d+", age_raw)
            if m:
                age_val = int(m.group())
                if 0 < age_val < 120:
                    age_param = str(datetime.date.today().year - age_val)
                else:
                    refund_credit(cluster, member.id)
                    await interaction.response.send_message("❌ Âge invalide (entre 1 et 120).", ephemeral=True); return
        nom, prenom = detect_nom_prenom(raw_name)
        nom_prenom_clean = " ".join(p for p in [nom, prenom] if p)
        parts = []
        if nom_prenom_clean: parts.append(nom_prenom_clean)
        if self.cp_ville.value.strip(): parts.append(self.cp_ville.value.strip())
        if age_param: parts.append(age_param)
        if self.tel.value.strip(): parts.append(self.tel.value.strip())
        if self.adresse.value.strip(): parts.append(self.adresse.value.strip())
        if not parts:
            refund_credit(cluster, member.id)
            await interaction.response.send_message("❌ Remplis au moins un champ.", ephemeral=True); return
        await interaction.response.defer(ephemeral=True)
        await execute_search(interaction, "advanced", " ".join(parts), cluster, member.id, cost_credit=False)

class IPModal(discord.ui.Modal, title="IP Lookup"):
    def __init__(self):
        super().__init__()
        self.ip = discord.ui.TextInput(label="Adresse IP", placeholder="91.128.103.196", required=True)
        self.add_item(self.ip)

    async def on_submit(self, interaction: discord.Interaction):
        member = interaction.user; cluster = get_cluster_id(member.id)
        if not is_unlimited(member.id) and not use_credit(cluster, member.id):
            await interaction.response.send_message("❌ Crédits épuisés.", ephemeral=True); return
        await interaction.response.defer(ephemeral=True)
        await execute_ip_lookup(interaction, self.ip.value.strip(), cluster, member.id)

class DiscordNamesModal(discord.ui.Modal, title="Discord History — Previous Names"):
    def __init__(self):
        super().__init__()
        self.user_id = discord.ui.TextInput(
            label="ID Discord (snowflake)",
            placeholder="123456789012345678",
            min_length=15,
            max_length=25,
            required=True
        )
        self.add_item(self.user_id)

    async def on_submit(self, interaction: discord.Interaction):
        member = interaction.user
        cluster = get_cluster_id(member.id)
        uid = self.user_id.value.strip()
        if not uid.isdigit() or not (15 <= len(uid) <= 25):
            await interaction.response.send_message(
                "❌ ID Discord invalide (15 à 25 chiffres).", ephemeral=True
            )
            return
        if not is_unlimited(member.id) and not use_credit(cluster, member.id):
            await interaction.response.send_message("❌ Crédits épuisés.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        await execute_discord_names(interaction, uid, cluster, member.id)

class RequestModal(discord.ui.Modal):
    def __init__(self, module_key):
        module = MODULES[module_key]
        super().__init__(title=f"Requête : {module['label']}")
        self.module_key = module_key
        self.query = discord.ui.TextInput(label="Cible", placeholder=module["example"], required=True)
        self.add_item(self.query)

    async def on_submit(self, interaction: discord.Interaction):
        member = interaction.user; cluster = get_cluster_id(member.id)
        if not is_unlimited(member.id) and not use_credit(cluster, member.id):
            await interaction.response.send_message("❌ Crédits épuisés.", ephemeral=True); return
        await interaction.response.defer(ephemeral=True)
        await execute_search(interaction, self.module_key, self.query.value.strip(), cluster, member.id, cost_credit=False)

class ModuleSelect(discord.ui.Select):
    def __init__(self):
        options = []
        for key, m in list(MODULES.items())[:25]:
            kw = {"label": m["label"], "value": key, "description": m["desc"][:100]}
            if m.get("emoji"): kw["emoji"] = m["emoji"]
            options.append(discord.SelectOption(**kw))
        super().__init__(placeholder="Choisir un module...", min_values=1, max_values=1, options=options, row=0)

    async def callback(self, interaction: discord.Interaction):
        key = self.values[0]
        mod = MODULES[key]
        if mod.get("offline"):
            embed = discord.Embed(
                title="🔴 Module hors ligne",
                description=f"Le module **{mod['label']}** est actuellement inutilisable.\nRessaie plus tard.",
                color=BLACK
            )
            await interaction.response.send_message(embed=embed, ephemeral=True)
            return
        if key == "advanced": await interaction.response.send_modal(AdvancedModal())
        elif key == "ip": await interaction.response.send_modal(IPModal())
        elif key == "discord": await interaction.response.send_modal(DiscordNamesModal())
        else: await interaction.response.send_modal(RequestModal(key))

class LaunchSearchView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=180)
        self.add_item(ModuleSelect())

    @discord.ui.button(label="Réinitialiser", emoji="🔄", style=discord.ButtonStyle.secondary, row=1)
    async def reset_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        # Réinitialise la sélection et renvoie une nouvelle vue vierge
        new_view = LaunchSearchView()
        await interaction.response.edit_message(content="Choisis un module :", view=new_view)

class ReviewModal(discord.ui.Modal, title="Donner ton avis"):
    def __init__(self):
        super().__init__()
        self.note = discord.ui.TextInput(label="Note sur 10", placeholder="Ex: 9", min_length=1, max_length=2, required=True)
        self.commentaire = discord.ui.TextInput(label="Commentaire", placeholder="Ton avis (sans liens)", style=discord.TextStyle.paragraph, max_length=500, required=True)
        self.add_item(self.note); self.add_item(self.commentaire)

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

class ReviewReminderView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="⭐ Donner mon avis", style=discord.ButtonStyle.primary, custom_id="reminder_review")
    async def review_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ReviewModal())

class PanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Lancer une recherche", emoji=EMOJI_SEARCH, style=discord.ButtonStyle.secondary, custom_id="panel_search", row=0)
    async def search_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message("Choisis un module :", view=LaunchSearchView(), ephemeral=True)

    @discord.ui.button(label="Credits", emoji=EMOJI_CREDIT, style=discord.ButtonStyle.secondary, custom_id="panel_credits", row=0)
    async def credits_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        member = interaction.user
        if is_unlimited(member.id):
            embed = discord.Embed(title="💳 Tes crédits", description="♾️ Recherches illimitées.", color=BLACK)
        else:
            cluster = get_cluster_id(member.id)
            embed = discord.Embed(title="💳 Tes crédits", description=f"Il te reste {get_credits(cluster, member.id)} recherche(s) aujourd'hui.", color=BLACK)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @discord.ui.button(label="Avis", emoji=EMOJI_AVIS, style=discord.ButtonStyle.secondary, custom_id="panel_review", row=0)
    async def review_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ReviewModal())

class DataFixBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        super().__init__(command_prefix="+", intents=intents)

    async def setup_hook(self):
        await self.tree.sync()
        print("✅ Slash commands synchronisées.")

bot = DataFixBot()

@bot.command(name="addcredit")
async def addcredit(ctx, member: discord.Member, amount: int):
    has_admin = ctx.author.guild_permissions.administrator
    has_role = any(role.id == CREDIT_MANAGER_ROLE_ID for role in ctx.author.roles)
    if not (has_admin or has_role):
        await ctx.send("❌ Tu n'as pas la permission d'utiliser cette commande.")
        return
    if amount <= 0:
        await ctx.send("❌ Le nombre de crédits doit être positif.")
        return
    add_credits_to_user(member.id, amount)
    embed = discord.Embed(
        title="✅ Crédits ajoutés",
        description=f"{amount} crédit(s) ajouté(s) à {member.mention}.\nNouveau solde : **{get_credits(str(member.id), member.id)}**.",
        color=BLACK
    )
    await ctx.send(embed=embed)

def build_panel_embed():
    embed = discord.Embed(
        title="DataFix — Panel",
        description=(
            "Explorez les bases de données, réseaux sociaux, IP et documents publics depuis un seul panel.\n\n"
            f"{EMOJI_ONLINE} **Services**\n"
            "```diff\n+ En ligne\n```"
        ),
        color=BLACK
    )
    if os.path.exists(BANNER_PATH): embed.set_image(url="attachment://banner.png")
    embed.set_footer(text="DataFix • Panel")
    return embed

@bot.command(name="panel")
async def panel(ctx):
    if os.path.exists(BANNER_PATH):
        file = discord.File(BANNER_PATH, filename="banner.png")
        await ctx.send(embed=build_panel_embed(), view=PanelView(), file=file)
    else:
        await ctx.send(embed=build_panel_embed(), view=PanelView())

@bot.tree.command(name="panel", description="Ouvrir le panel DataFix")
async def slash_panel(interaction: discord.Interaction):
    if os.path.exists(BANNER_PATH):
        file = discord.File(BANNER_PATH, filename="banner.png")
        await interaction.response.send_message(embed=build_panel_embed(), view=PanelView(), file=file)
    else:
        await interaction.response.send_message(embed=build_panel_embed(), view=PanelView())

@bot.event
async def on_ready():
    print(f"✅ Connecté en tant que {bot.user}")
    await bot.change_presence(status=discord.Status.dnd, activity=discord.Activity(type=discord.ActivityType.watching, name="DataFix"))

class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b"DataFix bot is alive")
    def log_message(self, *args): pass

def run_health_server():
    HTTPServer(("0.0.0.0", int(os.getenv("PORT", 10000))), HealthHandler).serve_forever()

if __name__ == "__main__":
    threading.Thread(target=run_health_server, daemon=True).start()
    bot.run(TOKEN)
