    def build_embed(self, idx=None):
        if idx is None: idx = self.index
        if idx in self._cache: return self._cache[idx]

        rec = self.records[idx]
        flat = flatten_dict(rec.get("data", {}))
        platform = MODULES[self.module_key]["label"]

        lines = ["```", f"{platform} — {self.query}", "", f"Panel • {idx+1}/{len(self.records)}", "", f"Source : {rec.get('dataset', 'Inconnu')}"]

        for k, v in flat.items():
            if is_empty(v): continue
            label = k.replace("_", " ").capitalize()
            if isinstance(v, list):
                lines.append("")
                if len(v) == 1:
                    lines.append(f"• {label} : {v[0]}")
                else:
                    lines.append(f"• {label} :")
                    for item in v:
                        lines.append(f"  • {item}")
            else:
                lines.append("")
                lines.append(f"• {label} : {v}")

        lines += ["", f"DataFix • Total : {self.total} • Crédits API : {self.credits}", "```"]
        desc = "\n".join(lines)
        desc = re.sub(r"<a?:\w+:\d+>", "", desc)
        if len(desc) > 3950:
            desc = desc[:3900] + "\n... [tronqué] ...\n```"
        embed = discord.Embed(description=desc, color=BLACK)
        self._cache[idx] = embed
        return embed
