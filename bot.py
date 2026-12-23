import os
import re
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

UNLIMITED_IDS = {
    int(os.getenv("UNLIMITED_ID_1", "365865004429213697")),
    int(os.getenv("UNLIMITED_ID_2", "1570597577827549195")),
}

BLACK = discord.Color.from_rgb(0, 0, 0)
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
BANNER_PATH = os.path.join(BASE_DIR, "banner.png")
DB_FILE = os.path.join(BASE_DIR, "credits_db.json")
IP_FILE = os.path.join(BASE_DIR, "ip_accounts.json")

DAILY_CREDITS = 5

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

LINK_REGEX = re.compile(r"(discord\.gg/\S+|\.gg/\S+|/exemple|https?://\S+|www\.\S+)", re.IGNORECASE)
def contains_forbidden_link(text: str):
    return bool(LINK_REGEX.search(text))

MODULES = {
    "advanced": {"label": "🔎 Recherche Avancée", "desc": "Recherche multi-critères (Nom, Prénom, CP, Ville, Âge, Téléphone).", "example": "Formulaire"},
    "ip": {"label": "🌐 IP Lookup", "desc": "Géolocalisation, ASN, réseau, sécurité et abus d'une adresse IP.", "example": "91.128.103.196"},
    "all": {"label": "Tout (All)", "desc": "Toutes les bases en même temps.", "example": "nom, email, IP, pseudo"},
    "pseudo": {"label": "Pseudo / Username", "desc": "Twitter, IG, Telegram…", "example": "@target_handle"},
    "discord": {"label": "Discord", "desc": "Anciens pseudos, historique, Roblox lié.", "example": "372116843129933824"},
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
}

async def api_request(endpoint, params=None):
    headers = {"Authorization": f"Bearer {API_KEY}"}
    timeout = aiohttp.ClientTimeout(total=25)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(f"{BASE_URL}{endpoint}", headers=headers, params=params) as resp:
                text = await resp.text()
                try:
                    data = json.loads(text)
                except Exception:
                    return resp.status, {
                        "success": False,
                        "code": f"HTTP_{resp.status}",
                        "error": "L'API est temporairement indisponible. Réessaie dans quelques minutes."
                    }
                return resp.status, data
    except asyncio.TimeoutError:
        return 408, {"success": False, "code": "TIMEOUT", "error": "L'API n'a pas répondu à temps. Réessaie plus tard."}
    except Exception:
        return 500, {"success": False, "code": "CLIENT_ERROR", "error": "Erreur réseau. Réessaie plus tard."}

async def ipgeo_request(ip: str):
    if not IPGEO_API_KEY:
        return 500, {"error": "Clé API IPGeolocation manquante (IPGEO_API_KEY)."}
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
        return 500, {"error": f"Erreur réseau IPGeolocation : {e}"}

def flatten_dict(d, parent_key="", sep="_"):
    items = {}
    if isinstance(d, dict):
        for k, v in d.items():
            new_key = f"{parent_key}{sep}{k}" if parent_key else k
            if isinstance(v, dict):
                items.update(flatten_dict(v, new_key, sep))
            elif isinstance(v, list):
                if v and all(isinstance(x, (str, int, float)) for x in v):
                    items[new_key] = v
                else:
                    items[new_key] = v
            else:
                items[new_key] = v
    return items

def calc_age(naissance_str):
    if not naissance_str: return None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            d = datetime.datetime.strptime(str(naissance_str)[:10], fmt).date()
            today = datetime.date.today()
            age = today.year - d.year - ((today.month, today.day) < (d.month, d.day))
            return f"{age} ans"
        except Exception:
            continue
    return None

def is_empty(v):
    if v is None: return True
    if isinstance(v, str) and v.strip().upper() in ("", "N/A", "NONE", "NULL"): return True
    if isinstance(v, (list, dict)) and not v: return True
    return False

def format_value(v):
    if isinstance(v, list):
        return [str(x).strip() for x in v if not is_empty(x)]
    return str(v).strip()

EMOJI_MAP = {
    "civilité": "🪪", "civilite": "🪪", "prenom": "👤", "nom": "🧑",
    "nom_prenom": "🧑", "telephone": "☎️", "telephones": "☎️", "tel": "☎️", "phone": "☎️",
    "email": "📩", "mail": "📩",
    "adresse": "🏠", "address": "🏠", "ville": "🌆", "city": "🌆",
    "code_postal": "📮", "cp": "📮", "zip": "📮", "pays": "🌍",
    "date_naissance": "🎂", "naissance": "🎂", "birth": "🎂", "age": "🎂",
    "id": "🆔", "user_id": "🆔", "discord_id": "🆔",
    "username": "🏷️", "pseudo": "🏷️", "display_name": "🏷️",
    "prevname": "🏷️", "prevnames": "🏷️", "previous_usernames": "🏷️", "aliases": "🏷️",
    "ancien_nom": "🏷️", "anciens_pseudos": "🏷️",
    "created_at": "📅", "latest_post_date": "📅", "occupation": "💼",
    "metro": "📍", "criteria": "🔎", "fallback": "♻️", "genre": "⚧", "sexe": "⚧",
    "situation": "📌", "statut": "📌", "qualite": "👤", "matricule": "🆔",
    "identifiant": "🆔", "categorie": "📁", "date_inscription": "📅",
    "date_actualisation": "📅", "nom_structure": "🏢", "structure": "🏢",
    "date_creation": "📅", "id_original": "🆔", "allocataire": "👨‍👩‍👧",
    "creation": "📅",
}

def record_has_data(rec):
    data = rec.get("data", {})
    flat = flatten_dict(data)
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
                if not isinstance(sub, dict):
                    continue
                sub_source = sub.get("source") or sub.get("dataset") or ds
                sub_data = sub.get("data", sub)
                if isinstance(sub_data, dict):
                    sub_data = dict(sub_data)
                    if isinstance(sub_data.get("parent"), dict):
                        for pk, pv in sub_data["parent"].items():
                            sub_data[f"parent_{pk}"] = pv
                        sub_data.pop("parent", None)
                    if sub.get("id") and "id" not in sub_data:
                        sub_data["id"] = sub.get("id")
                    if sub.get("creation"):
                        sub_data["creation"] = sub.get("creation")
                records.append({"dataset": str(sub_source), "data": sub_data})
        else:
            records.append({"dataset": str(ds), "data": d})
    return [r for r in records if record_has_data(r)]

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
        if idx is None: idx = self.index
        if idx in self._cache: return self._cache[idx]

        rec = self.records[idx]
        ds = rec.get("dataset", "Inconnu")
        data = rec.get("data", {})
        flat = flatten_dict(data)

        lines = []
        lines.append("```")
        lines.append(f"🕵️ {MODULES[self.module_key]['label']} — {self.query}")
        lines.append("")
        lines.append(f"📄 Panel • {idx+1}/{len(self.records)}")
        lines.append("")
        lines.append(f"📁 Source : {ds}")

        IGNORE_KEYS = {
            "index", "metadata_source", "metadata_logo", "fallback",
            "fallback_source", "filters_display_name",
            "result_criteria_display_name", "metadata"
        }
        priority_order = [
            "civilite", "nom", "prenom", "nom_prenom",
            "date_naissance", "naissance", "genre", "sexe", "situation",
            "email", "mail", "telephone", "telephones", "tel", "phone",
            "adresse", "address", "code_postal", "cp", "ville", "city",
            "matricule", "id",
            "username", "pseudo", "display_name",
            "parent_civilite", "parent_nom", "parent_prenom",
            "parent_telephone", "parent_email", "parent_matricule",
        ]
        shown_keys = set()
        for key in priority_order:
            if key in flat and not is_empty(flat[key]):
                v = format_value(flat[key])
                label = key.replace("_", " ").capitalize()
                emoji = EMOJI_MAP.get(key, "▫️")
                lines.append("")
                if isinstance(v, list):
                    if len(v) == 1:
                        lines.append(f"{emoji} {label} : {v[0]}")
                    else:
                        lines.append(f"{emoji} {label} :")
                        for item in v:
                            lines.append(f"  • {item}")
                else:
                    extra = ""
                    if key in ("naissance", "date_naissance"):
                        age = calc_age(v)
                        if age: extra = f" ({age})"
                    lines.append(f"{emoji} {label} : {v}{extra}")
                shown_keys.add(key)

        if self.module_key == "discord":
            prevnames_keys = [
                k for k in flat.keys()
                if "prevname" in k.lower() or "ancien" in k.lower()
                or "previous" in k.lower() or "alias" in k.lower()
            ]
            all_prevnames = []
            for pk in prevnames_keys:
                val = flat[pk]
                if isinstance(val, list):
                    all_prevnames.extend(str(x).strip() for x in val if not is_empty(x))
                elif not is_empty(val):
                    all_prevnames.append(str(val).strip())
            if all_prevnames:
                lines.append("")
                lines.append("🏷️ Prevnames :")
                for i, name in enumerate(all_prevnames, start=1):
                    lines.append(f"  • prevname {i} : {name}")
                shown_keys.update(prevnames_keys)

        for k, v in flat.items():
            if k in shown_keys or is_empty(v): continue
            if any(k.lower().startswith(ig) for ig in IGNORE_KEYS): continue
            if k.lower().startswith("parent_"): continue
            val = format_value(v)
            label = k.replace("_", " ").capitalize()
            emoji = EMOJI_MAP.get(k, "▫️")
            lines.append("")
            if isinstance(val, list):
                if len(val) == 1:
                    lines.append(f"{emoji} {label} : {val[0]}")
                else:
                    lines.append(f"{emoji} {label} :")
                    for item in val:
                        lines.append(f"  • {item}")
            else:
                lines.append(f"{emoji} {label} : {val}")

        lines.append("")
        lines.append(f"DataFix • Total : {self.total} • Crédits API : {self.credits}")
        lines.append("```")

        desc = "\n".join(lines)
        if len(desc) > 3950:
            desc = desc[:3900] + "\n... [tronqué] ...\n```"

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

async def execute_search(interaction: discord.Interaction, module_key: str, query_str: str, cluster_id: str, user_id: int):
    try:
        status, data = await api_request("/search", params={"type": module_key, "query": query_str, "limit": 100})
        if not data.get("success"):
            code = data.get("code", "")
            if code in ("TIMEOUT", "CLIENT_ERROR") or code.startswith("HTTP_50"):
                refund_credit(cluster_id, user_id)
            err = str(data.get("error", "Erreur inconnue"))[:300]
            embed = discord.Embed(title="❌ Erreur API", description=f"Code : `{data.get('code')}`\nMessage : {err}", color=BLACK)
            await interaction.followup.send(embed=embed, ephemeral=True)
            return

        results = data.get("results", [])
        total = data.get("total", 0)
        credits = data.get("credits_left", "N/A")

        if not results or total == 0:
            refund_credit(cluster_id, user_id)
            embed = discord.Embed(title="❌ Aucun résultat", description=f"Aucune fiche trouvée pour : `{query_str}`", color=BLACK)
            embed.set_footer(text=f"DataFix • Crédits API : {credits}")
            await interaction.followup.send(embed=embed, ephemeral=True)
            return

        flat_records = extract_records(results)
        if not flat_records:
            refund_credit(cluster_id, user_id)
            embed = discord.Embed(title="❌ Aucun résultat exploitable", description="Les fiches renvoyées sont vides.", color=BLACK)
            await interaction.followup.send(embed=embed, ephemeral=True)
            return

        view = UniversalPaginator(flat_records, query_str, credits, len(flat_records), module_key)
        await interaction.followup.send(embed=view.build_embed(), view=view, ephemeral=True)

    except Exception as e:
        refund_credit(cluster_id, user_id)
        try:
            embed = discord.Embed(title="❌ Erreur interne", description=f"`{type(e).__name__}: {str(e)[:300]}`", color=BLACK)
            if interaction.response.is_done():
                await interaction.followup.send(embed=embed, ephemeral=True)
            else:
                await interaction.response.send_message(embed=embed, ephemeral=True)
        except Exception:
            pass

async def execute_ip_lookup(interaction: discord.Interaction, ip_str: str, cluster_id: str, user_id: int):
    status, data = await ipgeo_request(ip_str)
    if status != 200 or "error" in data:
        refund_credit(cluster_id, user_id)
        embed = discord.Embed(title="❌ Erreur IP Lookup", description=str(data.get("error", "IP invalide ou API indisponible."))[:300], color=BLACK)
        await interaction.followup.send(embed=embed, ephemeral=True)
        return

    loc = data.get("location", {}) or {}
    asn = data.get("asn", {}) or {}
    sec = data.get("security", {}) or {}
    abuse = data.get("abuse", {}) or {}
    tz = data.get("time_zone", {}) or {}
    cur = data.get("currency", {}) or {}
    net = data.get("network", {}) or {}
    comp = data.get("company", {}) or {}
    meta = data.get("country_metadata", {}) or {}
    ua = data.get("user_agent", {}) or {}

    def g(d, *keys, default="N/A"):
        for k in keys:
            v = d.get(k)
            if v not in (None, "", [], {}):
                return v
        return default

    def yesno(v):
        if isinstance(v, bool):
            return "✅ Oui" if v else "❌ Non"
        return str(v)

    flag = loc.get("country_emoji", "🌍")
    lines = []
    lines.append("```")
    lines.append(f"🌐 IP Lookup — {ip_str}")
    lines.append("")
    lines.append("📄 Panel • 1/1")
    lines.append("")
    lines.append("📁 Source : IPGeolocation")
    lines.append("")
    lines.append(f"🆔 IP : {g(data, 'ip')}")
    if data.get("hostname"):
        lines.append("")
        lines.append(f"🖥️ Hostname : {data.get('hostname')}")

    lines += [
        "",
        "📍 Localisation :",
        f"  • Continent : {g(loc, 'continent_name')} ({g(loc, 'continent_code')})",
        f"  • Pays : {flag} {g(loc, 'country_name')} ({g(loc, 'country_code2')})",
        f"  • Pays officiel : {g(loc, 'country_name_official')}",
        f"  • Capitale : {g(loc, 'country_capital')}",
        f"  • Région : {g(loc, 'state_prov')} ({g(loc, 'state_code')})",
        f"  • District : {g(loc, 'district')}",
        f"  • Ville : {g(loc, 'city')}",
        f"  • Code postal : {g(loc, 'zipcode')}",
        f"  • Latitude : {g(loc, 'latitude')}",
        f"  • Longitude : {g(loc, 'longitude')}",
        f"  • Union Européenne : {yesno(loc.get('is_eu'))}",
        f"  • Geoname ID : {g(loc, 'geoname_id')}",
    ]

    langs = meta.get("languages")
    if isinstance(langs, list):
        langs = ", ".join(str(x) for x in langs)
    lines += [
        "",
        "🌍 Métadonnées pays :",
        f"  • Indicatif : {g(meta, 'calling_code')}",
        f"  • TLD : {g(meta, 'tld')}",
        f"  • Langues : {langs or 'N/A'}",
    ]

    lines += [
        "",
        "🛜 Réseau & FAI :",
        f"  • Type de connexion : {g(net, 'connection_type')}",
        f"  • Route : {g(net, 'route')}",
        f"  • Anycast : {yesno(net.get('is_anycast'))}",
        f"  • CDN : {yesno(net.get('is_cdn'))}",
        f"  • CDN Provider : {g(net, 'cdn_provider_name')}",
        f"  • ASN : {g(asn, 'as_number')} — {g(asn, 'organization')}",
        f"  • ASN Pays : {g(asn, 'country')}",
        f"  • ASN Type : {g(asn, 'type')}",
        f"  • ASN Domaine : {g(asn, 'domain')}",
        f"  • ASN Alloué : {g(asn, 'date_allocated')}",
        f"  • RIR : {g(asn, 'rir')}",
        f"  • Entreprise : {g(comp, 'name')} ({g(comp, 'type')})",
        f"  • Domaine entreprise : {g(comp, 'domain')}",
    ]

    lines += [
        "",
        "💱 Devise :",
        f"  • Nom : {g(cur, 'name')}",
        f"  • Code : {g(cur, 'code')}",
        f"  • Symbole : {g(cur, 'symbol')}",
    ]

    lines += [
        "",
        "🕒 Fuseau horaire :",
        f"  • Nom : {g(tz, 'name')}",
        f"  • Offset : {g(tz, 'offset')}",
        f"  • Offset DST : {g(tz, 'offset_with_dst')}",
        f"  • Heure locale : {g(tz, 'current_time')}",
        f"  • Abréviation : {g(tz, 'current_tz_abbreviation')}",
        f"  • DST actif : {yesno(tz.get('is_dst'))}",
    ]

    if sec:
        lines += [
            "",
            "🛡️ Sécurité :",
            f"  • Threat Score : {g(sec, 'threat_score')}",
            f"  • Tor : {yesno(sec.get('is_tor'))}",
            f"  • Proxy : {yesno(sec.get('is_proxy'))}",
            f"  • Proxy résidentiel : {yesno(sec.get('is_residential_proxy'))}",
            f"  • VPN : {yesno(sec.get('is_vpn'))}",
            f"  • Relay : {yesno(sec.get('is_relay'))}",
            f"  • Bot : {yesno(sec.get('is_bot'))}",
            f"  • Spam : {yesno(sec.get('is_spam'))}",
            f"  • Attaquant connu : {yesno(sec.get('is_known_attacker'))}",
            f"  • Anonyme : {yesno(sec.get('is_anonymous'))}",
            f"  • Cloud provider : {yesno(sec.get('is_cloud_provider'))}",
        ]
        if sec.get("cloud_provider_name"):
            lines.append(f"    – {sec.get('cloud_provider_name')}")
        lines += [
            f"  • Corporate gateway : {yesno(sec.get('is_corporate_gateway'))}",
            f"  • Proxy providers : {sec.get('proxy_provider_names', 'N/A')}",
            f"  • Proxy confiance : {g(sec, 'proxy_confidence_score')}",
            f"  • VPN providers : {sec.get('vpn_provider_names', 'N/A')}",
            f"  • VPN confiance : {g(sec, 'vpn_confidence_score')}",
        ]

    if abuse:
        emails = abuse.get("emails")
        if isinstance(emails, list): emails = ", ".join(emails)
        phones = abuse.get("phone_numbers")
        if isinstance(phones, list): phones = ", ".join(phones)
        lines += [
            "",
            "🚨 Abuse :",
            f"  • Route : {g(abuse, 'route')}",
            f"  • Pays : {g(abuse, 'country')}",
            f"  • Nom : {g(abuse, 'name')}",
            f"  • Organisation : {g(abuse, 'organization')}",
            f"  • Type : {g(abuse, 'kind')}",
            f"  • Adresse : {g(abuse, 'address')}",
            f"  • Emails : {emails or 'N/A'}",
            f"  • Téléphones : {phones or 'N/A'}",
        ]

    if ua:
        dev = ua.get("device", {}) or {}
        eng = ua.get("engine", {}) or {}
        os_ = ua.get("operating_system", {}) or {}
        lines += [
            "",
            "🧩 User-Agent :",
            f"  • Chaîne : {g(ua, 'user_agent_string')}",
            f"  • Nom : {g(ua, 'name')} ({g(ua, 'type')})",
            f"  • Version : {g(ua, 'version')}",
            f"  • Appareil : {g(dev, 'name')} / {g(dev, 'type')} / {g(dev, 'brand')}",
            f"  • CPU : {g(dev, 'cpu')}",
            f"  • Moteur : {g(eng, 'name')} {g(eng, 'version')}",
            f"  • OS : {g(os_, 'name')} {g(os_, 'version')} (build {g(os_, 'build')})",
        ]

    lines += ["", "DataFix • Crédits API : IPGeolocation", "```"]
    desc = "\n".join(lines)
    if len(desc) > 3950:
        desc = desc[:3900] + "\n... [tronqué] ...\n```"
    embed = discord.Embed(description=desc, color=BLACK)
    await interaction.followup.send(embed=embed, ephemeral=True)

class AdvancedModal(discord.ui.Modal, title="🔎 Recherche Avancée"):
    def __init__(self):
        super().__init__()
        self.nom = discord.ui.TextInput(label="Nom", placeholder="Dupont", required=False)
        self.prenom = discord.ui.TextInput(label="Prénom", placeholder="Jean", required=False)
        self.cp = discord.ui.TextInput(label="Code postal", placeholder="75012", required=False)
        self.ville = discord.ui.TextInput(label="Ville", placeholder="PARIS", required=False)
        self.age = discord.ui.TextInput(label="Âge", placeholder="35", required=False)
        self.tel = discord.ui.TextInput(label="Téléphone", placeholder="0612345678", required=False)
        self.add_item(self.nom); self.add_item(self.prenom); self.add_item(self.cp)
        self.add_item(self.ville); self.add_item(self.age); self.add_item(self.tel)

    async def on_submit(self, interaction: discord.Interaction):
        member = interaction.user
        ip = getattr(member, "ip", None)
        register_ip(member.id, ip)
        cluster = get_cluster_id(member.id, ip)

        if not is_unlimited(member.id) and not use_credit(cluster, member.id):
            embed = discord.Embed(title="❌ Crédits épuisés", description="Tu as utilisé tes 5 recherches pour aujourd'hui.", color=BLACK)
            await interaction.response.send_message(embed=embed, ephemeral=True)
            return

        parts = [v.strip() for v in [self.nom.value, self.prenom.value, self.cp.value, self.ville.value, self.age.value, self.tel.value] if v.strip()]
        if not parts:
            refund_credit(cluster, member.id)
            await interaction.response.send_message("❌ Remplis au moins un champ.", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)
        await execute_search(interaction, "advanced", " ".join(parts), cluster, member.id)

class IPModal(discord.ui.Modal, title="🌐 IP Lookup"):
    def __init__(self):
        super().__init__()
        self.ip = discord.ui.TextInput(label="Adresse IP", placeholder="91.128.103.196", required=True)
        self.add_item(self.ip)

    async def on_submit(self, interaction: discord.Interaction):
        member = interaction.user
        ip = getattr(member, "ip", None)
        register_ip(member.id, ip)
        cluster = get_cluster_id(member.id, ip)

        if not is_unlimited(member.id) and not use_credit(cluster, member.id):
            embed = discord.Embed(title="❌ Crédits épuisés", description="Tu as utilisé tes 5 recherches pour aujourd'hui.", color=BLACK)
            await interaction.response.send_message(embed=embed, ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)
        await execute_ip_lookup(interaction, self.ip.value.strip(), cluster, member.id)

class RequestModal(discord.ui.Modal):
    def __init__(self, module_key):
        module = MODULES[module_key]
        super().__init__(title=f"Requête : {module['label']}")
        self.module_key = module_key
        self.query = discord.ui.TextInput(label="Cible", placeholder=module["example"], required=True)
        self.add_item(self.query)

    async def on_submit(self, interaction: discord.Interaction):
        member = interaction.user
        ip = getattr(member, "ip", None)
        register_ip(member.id, ip)
        cluster = get_cluster_id(member.id, ip)

        if not is_unlimited(member.id) and not use_credit(cluster, member.id):
            embed = discord.Embed(title="❌ Crédits épuisés", description="Tu as utilisé tes 5 recherches pour aujourd'hui.", color=BLACK)
            await interaction.response.send_message(embed=embed, ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)
        await execute_search(interaction, self.module_key, self.query.value.strip(), cluster, member.id)

class OpenModalButton(discord.ui.View):
    def __init__(self, module_key):
        super().__init__(timeout=180)
        self.module_key = module_key

    @discord.ui.button(label="📝 Ouvrir le formulaire", style=discord.ButtonStyle.primary)
    async def open_modal(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.module_key == "advanced":
            await interaction.response.send_modal(AdvancedModal())
        elif self.module_key == "ip":
            await interaction.response.send_modal(IPModal())
        else:
            await interaction.response.send_modal(RequestModal(self.module_key))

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
        await interaction.response.defer(ephemeral=True)
        embed = discord.Embed(
            title=f"📂 {m['label']}",
            description=f"{m['desc']}\n\nClique sur **Ouvrir le formulaire** pour lancer la requête.",
            color=BLACK
        )
        embed.add_field(name="Format attendu", value=m["example"], inline=False)
        await interaction.followup.send(embed=embed, view=OpenModalButton(key), ephemeral=True)

class LaunchSearchView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=180)
        self.add_item(ModuleSelect())

class ReviewModal(discord.ui.Modal, title="📝 Donner ton avis"):
    def __init__(self):
        super().__init__()
        self.note = discord.ui.TextInput(label="Note sur 10", placeholder="Ex: 9", min_length=1, max_length=2, required=True)
        self.commentaire = discord.ui.TextInput(label="Commentaire", placeholder="Ton avis (sans liens)", style=discord.TextStyle.paragraph, max_length=500, required=True)
        self.add_item(self.note); self.add_item(self.commentaire)

    async def on_submit(self, interaction: discord.Interaction):
        if not self.note.value.isdigit() or not (0 <= int(self.note.value) <= 10):
            await interaction.response.send_message("❌ Note entre 0 et 10.", ephemeral=True)
            return
        if contains_forbidden_link(self.commentaire.value):
            await interaction.response.send_message("❌ Liens interdits.", ephemeral=True)
            return
        channel = interaction.client.get_channel(REVIEW_CHANNEL_ID)
        if not channel:
            await interaction.response.send_message("❌ Salon avis introuvable.", ephemeral=True)
            return
        embed = discord.Embed(title="⭐ Nouvel Avis", color=BLACK)
        embed.set_author(name=str(interaction.user), icon_url=interaction.user.display_avatar.url)
        embed.add_field(name="Note", value=f"**{self.note.value}/10**", inline=True)
        embed.add_field(name="Commentaire", value=self.commentaire.value, inline=False)
        embed.set_footer(text="DataFix • Avis client")
        await channel.send(embed=embed)
        await interaction.response.send_message("✅ Merci ! Avis envoyé.", ephemeral=True)

class PanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="🔍 Lancer une recherche", style=discord.ButtonStyle.secondary, custom_id="panel_search", row=0)
    async def search_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        embed = discord.Embed(
            title="🔍 Sélection du module",
            description="Choisis un module dans le menu ci-dessous pour ouvrir directement son formulaire.",
            color=BLACK
        )
        await interaction.response.send_message(embed=embed, view=LaunchSearchView(), ephemeral=True)

    @discord.ui.button(label="💳 Credits", style=discord.ButtonStyle.secondary, custom_id="panel_credits", row=0)
    async def credits_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        member = interaction.user
        if is_unlimited(member.id):
            embed = discord.Embed(title="💳 Tes crédits", description="♾️ Recherches illimitées.", color=BLACK)
        else:
            ip = getattr(member, "ip", None)
            cluster = get_cluster_id(member.id, ip)
            credits = get_credits(cluster, member.id)
            embed = discord.Embed(title="💳 Tes crédits", description=f"Il te reste {credits} recherche(s) aujourd'hui.", color=BLACK)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @discord.ui.button(label="⭐ Avis", style=discord.ButtonStyle.secondary, custom_id="panel_review", row=0)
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

def build_panel_embed():
    embed = discord.Embed(
        title="DataFix LOOKUP — Panel",
        description=(
            "🔐 **Utilisation Responsable**\n"
            "Vous êtes seuls responsables de vos actions sur cet outil.\n"
            "Toute utilisation à des fins de doxxing ou harcèlement entraînera un **ban définitif** sans avertissement.\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
            "📌 **Modules disponibles :**\n\n"
            "🔎 **Recherche Avancée**\n"
            "Formulaire multi-critères (Nom, Prénom, CP, Ville, Âge, Téléphone).\n\n"
            "🌐 **IP Lookup**\n"
            "Géolocalisation, FAI, réseau, sécurité et abus d'une IP.\n\n"
            "🕵️ **Modules sociaux & Discord**\n"
            "Pseudos, historiques, archives.\n\n"
            "📄 **Documents & bases publiques**\n"
            "Identité, véhicules, entreprises, etc.\n\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
        ),
        color=BLACK
    )
    embed.add_field(name="🟢 Services", value="`+ En ligne`", inline=False)
    if os.path.exists(BANNER_PATH):
        embed.set_image(url="attachment://banner.png")
    embed.set_footer(text="DataFix • Panel")
    return embed

@bot.command(name="panel")
async def panel(ctx):
    print(f"📥 +panel reçu dans {ctx.channel.name} par {ctx.author}")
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
    print(f"📡 Sur {len(bot.guilds)} serveur(s)")
    await bot.change_presence(status=discord.Status.dnd, activity=discord.Activity(type=discord.ActivityType.watching, name="DataFix"))
    print("🔴 Statut DND activé.")

class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"DataFix bot is alive")

    def log_message(self, *args):
        pass

def run_health_server():
    port = int(os.getenv("PORT", 10000))
    HTTPServer(("0.0.0.0", port), HealthHandler).serve_forever()

if __name__ == "__main__":
    threading.Thread(target=run_health_server, daemon=True).start()
    bot.run(TOKEN)
