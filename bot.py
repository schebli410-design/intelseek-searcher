async def api_request(endpoint, params=None):
    headers = {"Authorization": f"Bearer {API_KEY}"}
    timeout = aiohttp.ClientTimeout(total=25)

    for attempt in range(3):
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(f"{BASE_URL}{endpoint}", headers=headers, params=params) as resp:
                    text = await resp.text()

                    # Erreur serveur temporaire → on retente
                    if resp.status in (502, 503, 504) and attempt < 2:
                        await asyncio.sleep(2 * (attempt + 1))
                        continue

                    try:
                        data = json.loads(text)
                    except Exception:
                        # Réponse non-JSON (souvent HTML Cloudflare) → considéré comme "aucun résultat"
                        return resp.status, {
                            "success": False,
                            "code": "NO_RESULT",
                            "error": "Aucun résultat trouvé."
                        }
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


async def execute_search(interaction: discord.Interaction, module_key: str, query_str: str, cluster_id: str, user_id: int):
    try:
        status, data = await api_request("/search", params={"type": module_key, "query": query_str, "limit": 100})

        code = str(data.get("code", ""))

        # Si c'est une erreur serveur / aucun résultat / non-JSON → on affiche "Aucun résultat"
        if not data.get("success"):
            if code in ("NO_RESULT", "TIMEOUT", "CLIENT_ERROR") or code.startswith("HTTP_50"):
                refund_credit(cluster_id, user_id)
                embed = discord.Embed(
                    title="❌ Aucun résultat",
                    description=f"Aucune fiche trouvée pour : `{query_str}`",
                    color=BLACK
                )
                await interaction.followup.send(embed=embed, ephemeral=True)
                return

            # Vraies erreurs API (MODULE_UNAVAILABLE, CREDITS_EXHAUSTED, INVALID_QUERY, etc.)
            err = str(data.get("error", "Erreur inconnue"))[:300]
            embed = discord.Embed(
                title="❌ Erreur API",
                description=f"Code : `{data.get('code')}`\nMessage : {err}",
                color=BLACK
            )
            await interaction.followup.send(embed=embed, ephemeral=True)
            return

        results = data.get("results", [])
        total = data.get("total", 0)
        credits = data.get("credits_left", "N/A")

        if not results or total == 0:
            refund_credit(cluster_id, user_id)
            embed = discord.Embed(
                title="❌ Aucun résultat",
                description=f"Aucune fiche trouvée pour : `{query_str}`",
                color=BLACK
            )
            await interaction.followup.send(embed=embed, ephemeral=True)
            return

        flat_records = extract_records(results)
        if not flat_records:
            refund_credit(cluster_id, user_id)
            embed = discord.Embed(
                title="❌ Aucun résultat exploitable",
                description="Les fiches renvoyées sont vides.",
                color=BLACK
            )
            await interaction.followup.send(embed=embed, ephemeral=True)
            return

        if module_key == "discord-history":
            view = HistoryPaginator(flat_records, query_str, credits, len(flat_records))
        else:
            view = UniversalPaginator(flat_records, query_str, credits, len(flat_records), module_key)

        await interaction.followup.send(embed=view.build_embed(), view=view, ephemeral=True)

    except Exception as e:
        refund_credit(cluster_id, user_id)
        try:
            embed = discord.Embed(
                title="❌ Erreur interne",
                description=f"`{type(e).__name__}: {str(e)[:300]}`",
                color=BLACK
            )
            if interaction.response.is_done():
                await interaction.followup.send(embed=embed, ephemeral=True)
            else:
                await interaction.response.send_message(embed=embed, ephemeral=True)
        except Exception:
            pass
