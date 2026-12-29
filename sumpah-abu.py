#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SUMPAH ABU - antarmuka dark fantasy untuk game turn-based RPG.

Jalankan:
    python3 turnbasedrpg.py              # aplikasi desktop (jendela GTK + WebKit)
    python3 turnbasedrpg.py --web        # server lokal + browser
    python3 turnbasedrpg.py --no-browser # server lokal saja

Skrip ini adalah versi GUI dari turn-based-rpg.py. Aturan pertarungan,
musuh, perlengkapan, dan format save.json tetap sama seperti versi asli.
Mode desktop memakai GTK3 + WebKit2GTK (python-gobject, webkit2gtk-4.1) dan
tetap dilayani server lokal 127.0.0.1; bila sesi grafis tidak ada, skrip
otomatis memakai mode web.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
import threading
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

# ---------------------------------------------------------------------------
# ATURAN DASAR (sama seperti versi terminal)
# ---------------------------------------------------------------------------
MAX_HP = 100
BASE_DMG = 15
BASE_DEF = 5
BASE_CRIT = 20
BASE_WEAPON = "Tangan kosong"
BASE_ARMOR = "Tanpa Armor"
TOTAL_ROUNDS = 5
MAX_STAGE = 3
ROUND_HEAL_PCT = 25
POTION_HEAL = 25
POTION_PRICE = 30
MAX_POTION = 6
PERFECT_BLOCK_CHANCE = 25
CRIT_BONUS_MIN = 5
CRIT_BONUS_MAX = 10
DEFAULT_PLAYER_NAME = "Ksatria Abu"
MAX_PLAYER_NAME = 20


def clean_player_name(value):
    """Rapikan nama peziarah: tanpa karakter kendali, spasi ganda, atau kepanjangan."""
    if not isinstance(value, str):
        return DEFAULT_PLAYER_NAME
    text = "".join(ch if ch.isprintable() else " " for ch in value)
    text = " ".join(text.split())[:MAX_PLAYER_NAME].strip()
    return text or DEFAULT_PLAYER_NAME

# ---------------------------------------------------------------- MUSUH ----
ENEMIES = {
    1: [
        {"nama": "Slime", "hp": 60, "dmg": 10, "reward": 25},
        {"nama": "Goblin", "hp": 70, "dmg": 12, "reward": 30},
        {"nama": "Orc", "hp": 85, "dmg": 15, "reward": 35},
    ],
    2: [
        {"nama": "Great Slime", "hp": 85, "dmg": 14, "reward": 35},
        {"nama": "Great Goblin", "hp": 105, "dmg": 17, "reward": 40},
        {"nama": "Great Orc", "hp": 125, "dmg": 19, "reward": 45},
    ],
    3: [
        {"nama": "Apex Slime", "hp": 110, "dmg": 18, "reward": 45},
        {"nama": "Apex Goblin", "hp": 135, "dmg": 21, "reward": 50},
        {"nama": "Apex Orc", "hp": 160, "dmg": 24, "reward": 60},
    ],
}

BOSSES = {
    1: {"nama": "Queen Slime", "hp": 180, "dmg": 18, "reward": 100},
    2: {"nama": "Goblin Lord", "hp": 250, "dmg": 23, "reward": 150},
    3: {"nama": "Orc Lord", "hp": 320, "dmg": 28, "reward": 200},
}

# ----------------------------------------------------------- PERLENGKAPAN --
WEAPONS = [
    {"nama": "Dagger", "dmg": 20, "harga": 150, "stages": 1, "crit": 20},
    {"nama": "Golok", "dmg": 25, "harga": 350, "stages": 2, "crit": 25},
    {"nama": "Pedang", "dmg": 30, "harga": 700, "stages": 3, "crit": 30},
]

ARMORS = [
    {"nama": "Leather Armor", "defense": 7, "harga": 150, "stages": 1},
    {"nama": "Iron Armor", "defense": 10, "harga": 350, "stages": 2},
    {"nama": "Knight Armor", "defense": 15, "harga": 700, "stages": 3},
]

# -------------------------------------------------------- DATA TAMPILAN ----
STAGES = {
    1: {
        "name": "Rawa Terkutuk",
        "lore": "Kabut busuk menyelimuti rawa. Di antara akar-akar mati, lendir dan tulang bergerak sendiri.",
        "boss": "Queen Slime",
    },
    2: {
        "name": "Hutan Tulang",
        "lore": "Pohon-pohon di sini tak pernah melihat matahari. Tulang para peziarah bergelantungan di dahan.",
        "boss": "Goblin Lord",
    },
    3: {
        "name": "Singgasana Darah",
        "lore": "Benteng terakhir para Orc. Di singgasana berduri, sang penguasa menanti dengan kapak membara.",
        "boss": "Orc Lord",
    },
}

BOSS_ART = {1: ("queen_slime", 1), 2: ("goblin_lord", 2), 3: ("orc_lord", 3)}


def art_for(name, is_boss, stage):
    """Tentukan jenis ilustrasi dan tingkatannya untuk seekor musuh."""
    if is_boss:
        return BOSS_ART[stage]
    if "Slime" in name:
        family = "slime"
    elif "Goblin" in name:
        family = "goblin"
    else:
        family = "orc"
    tier = 3 if name.startswith("Apex") else 2 if name.startswith("Great") else 1
    return family, tier


class GameError(Exception):
    """Kesalahan yang aman ditampilkan ke pemain."""


# ===========================================================================
# LOGIKA PERMAINAN
# ===========================================================================
class Game:
    """Mesin permainan. Aturannya mengikuti turn-based-rpg.py baris per baris."""

    def __init__(self, save_path, rng=None):
        self.save_path = Path(save_path)
        self.rng = rng or random.Random()
        self._reset_fields()
        self._load()

    # ------------------------------------------------------------- state ----
    def _reset_fields(self):
        self.nama_pemain = DEFAULT_PLAYER_NAME
        self.coin = 0
        self.potions = 0
        self.stages = 1
        self.dmg_hero = BASE_DMG
        self.nama_senjata = BASE_WEAPON
        self.crit_senjata = BASE_CRIT
        self.defense = BASE_DEF
        self.nama_armor = BASE_ARMOR
        # state sementara (tidak ikut disimpan)
        self.phase = "ready"
        self.round = 1
        self.wins = 0
        self.hero_hp = MAX_HP
        self.enemy = None
        self.turn = 0
        self.double_next = False
        self.attempt_coin = 0
        self.summary = None
        self.farewell = None

    def _load(self):
        try:
            data = json.loads(self.save_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return

        def as_int(value, default, lo=None, hi=None):
            try:
                number = int(value)
            except (TypeError, ValueError):
                return default
            if lo is not None:
                number = max(lo, number)
            if hi is not None:
                number = min(hi, number)
            return number

        self.nama_pemain = clean_player_name(data.get("nama_pemain", DEFAULT_PLAYER_NAME))
        self.coin = as_int(data.get("coin", 0), 0, 0)
        self.potions = as_int(data.get("potions", 0), 0, 0, MAX_POTION)
        self.dmg_hero = as_int(data.get("dmg_hero", BASE_DMG), BASE_DMG, 1)
        self.nama_senjata = str(data.get("nama_senjata", BASE_WEAPON))
        self.stages = as_int(data.get("stages", 1), 1, 1, MAX_STAGE)
        self.crit_senjata = as_int(data.get("crit_senjata", BASE_CRIT), BASE_CRIT, 0, 100)
        self.nama_armor = str(data.get("nama_armor", BASE_ARMOR))
        if "defense" in data:
            self.defense = as_int(data.get("defense"), BASE_DEF, 0)
        else:
            # Save versi lama tidak menyimpan defense; pulihkan dari nama armor.
            self.defense = next(
                (a["defense"] for a in ARMORS if a["nama"] == self.nama_armor),
                BASE_DEF,
            )

    def _save(self):
        data = {
            "nama_pemain": self.nama_pemain,
            "coin": self.coin,
            "potions": self.potions,
            "dmg_hero": self.dmg_hero,
            "nama_senjata": self.nama_senjata,
            "stages": self.stages,
            "crit_senjata": self.crit_senjata,
            "nama_armor": self.nama_armor,
            "defense": self.defense,
        }
        try:
            self.save_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.save_path.with_name(self.save_path.name + ".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.save_path)
        except OSError as exc:
            print(f"[peringatan] gagal menyimpan save: {exc}", file=sys.stderr)

    # ------------------------------------------------------ helper musuh ----
    def _make_enemy(self, round_no):
        if round_no == TOTAL_ROUNDS:
            raw = BOSSES[self.stages]
            is_boss = True
        else:
            raw = self.rng.choice(ENEMIES[self.stages])
            is_boss = False
        art, tier = art_for(raw["nama"], is_boss, self.stages)
        return {
            "nama": raw["nama"],
            "hp": raw["hp"],
            "max_hp": raw["hp"],
            "dmg": raw["dmg"],
            "reward": raw["reward"],
            "is_boss": is_boss,
            "art": art,
            "tier": tier,
            "strong": False,
            "incoming": raw["dmg"],
        }

    def _begin_round(self):
        self.enemy = self._make_enemy(self.round)
        self.turn = 0
        self.double_next = False
        self._begin_turn()

    def _begin_turn(self):
        # giliran += 1 lalu hitung jurus kuat, persis seperti versi terminal.
        self.turn += 1
        strong = bool(self.round == TOTAL_ROUNDS and self.turn % 3 == 0)
        self.enemy["strong"] = strong
        self.enemy["incoming"] = self.enemy["dmg"] * (2 if strong else 1)

    # ------------------------------------------------------- alur utama -----
    def start(self, name=None):
        """Tombol 'Masuk Arena': namai peziarah lalu mulai pertarungan satu tahap."""
        if self.phase != "ready":
            raise GameError("Pertarungan sudah berjalan.")
        if name is not None:
            self.nama_pemain = clean_player_name(name)
        self.phase = "battle"
        self.round = 1
        self.wins = 0
        self.hero_hp = MAX_HP
        self.attempt_coin = 0
        self.summary = None
        self.farewell = None
        self._begin_round()
        self._save()
        return []

    def next_round(self):
        if self.phase != "round_won":
            raise GameError("Tidak ada ronde yang menunggu.")
        self.round += 1
        before = max(self.hero_hp, 0)
        self.hero_hp = min(before + MAX_HP * ROUND_HEAL_PCT // 100, MAX_HP)
        self._begin_round()
        self.phase = "battle"
        return [
            {
                "type": "round_start",
                "round": self.round,
                "heal": self.hero_hp - before,
                "hp": self.hero_hp,
            }
        ]

    def action(self, kind):
        if self.phase != "battle" or not self.enemy:
            raise GameError("Tidak ada pertarungan yang sedang berlangsung.")
        if kind == "attack":
            return self._attack()
        if kind == "potion":
            return self._potion()
        if kind == "block":
            return self._block()
        raise GameError("Tindakan tidak dikenal.")

    def _potion(self):
        if self.potions <= 0:
            raise GameError("Ramuanmu habis.")
        if self.hero_hp >= MAX_HP:
            raise GameError("Darahmu masih penuh.")
        before = self.hero_hp
        self.hero_hp = min(self.hero_hp + POTION_HEAL, MAX_HP)
        self.potions -= 1
        events = [
            {
                "type": "potion",
                "heal": self.hero_hp - before,
                "hp": self.hero_hp,
                "potions": self.potions,
            }
        ]
        self._begin_turn()
        self._save()
        return events

    def _attack(self):
        enemy = self.enemy
        doubled = self.double_next
        crit = self.rng.randint(1, 100) <= self.crit_senjata
        crit_bonus = self.rng.randint(CRIT_BONUS_MIN, CRIT_BONUS_MAX) if crit else 0
        damage = self.dmg_hero + crit_bonus
        if doubled:
            damage *= 2
        self.double_next = False
        enemy["hp"] = max(enemy["hp"] - damage, 0)
        events = [
            {
                "type": "player_attack",
                "damage": damage,
                "crit": crit,
                "crit_bonus": crit_bonus,
                "doubled": doubled,
                "enemy_hp": enemy["hp"],
                "killed": enemy["hp"] <= 0,
            }
        ]
        if enemy["hp"] <= 0:
            self._win_round(events)
            self._save()
            return events

        # Musuh membalas dengan pukulan yang sudah diumumkan di awal giliran.
        raw = enemy["incoming"]
        taken = max(raw - self.defense, 0)
        self.hero_hp -= taken
        events.append(
            {
                "type": "enemy_attack",
                "raw": raw,
                "taken": taken,
                "hp": self.hero_hp,
                "strong": enemy["strong"],
            }
        )
        if self.hero_hp <= 0:
            self._lose_round(events)
        else:
            self._begin_turn()
        self._save()
        return events

    def _block(self):
        enemy = self.enemy
        raw = enemy["incoming"]
        roll = self.rng.randint(1, 100)
        events = []
        if roll <= PERFECT_BLOCK_CHANCE:
            # Tahan sempurna: tanpa damage dan serangan berikutnya x2.
            self.double_next = True
            events.append(
                {
                    "type": "block",
                    "perfect": True,
                    "raw": raw,
                    "taken": 0,
                    "hp": self.hero_hp,
                    "doubled": True,
                    "defense": self.defense,
                }
            )
            self._begin_turn()
            self._save()
            return events

        taken = max(raw // 2 - self.defense, 0)
        self.hero_hp -= taken
        events.append(
            {
                "type": "block",
                "perfect": False,
                "raw": raw,
                "taken": taken,
                "hp": self.hero_hp,
                "doubled": False,
                "defense": self.defense,
            }
        )
        if self.hero_hp <= 0:
            self._lose_round(events)
        else:
            self._begin_turn()
        self._save()
        return events

    def _win_round(self, events):
        enemy = self.enemy
        reward = enemy["reward"]
        self.coin += reward
        self.attempt_coin += reward
        self.wins += 1
        events.append(
            {
                "type": "enemy_defeated",
                "reward": reward,
                "coin": self.coin,
                "name": enemy["nama"],
                "round": self.round,
            }
        )
        if self.round >= TOTAL_ROUNDS:
            stage_before = self.stages
            advanced = self.wins == TOTAL_ROUNDS and self.stages < MAX_STAGE
            if advanced:
                self.stages += 1
            self.phase = "intermission"
            self.summary = {
                "cleared": True,
                "stage_before": stage_before,
                "stage_after": self.stages,
                "advanced": advanced,
                "stage_name": STAGES[stage_before]["name"],
                "next_stage_name": STAGES[self.stages]["name"] if advanced else None,
                "coins": self.attempt_coin,
                "wins": self.wins,
                "round": self.round,
                "boss": enemy["nama"],
                "total_rounds": TOTAL_ROUNDS,
            }
            events.append(
                {
                    "type": "stage_clear",
                    "stage_before": stage_before,
                    "stage_after": self.stages,
                    "advanced": advanced,
                }
            )
        else:
            self.phase = "round_won"

    def _lose_round(self, events):
        enemy = self.enemy
        damage_dealt = max(enemy["max_hp"] - enemy["hp"], 0)
        reward = min(damage_dealt // 4, enemy["reward"] // 3)
        self.coin += reward
        self.attempt_coin += reward
        events.append(
            {
                "type": "hero_defeated",
                "reward": reward,
                "coin": self.coin,
                "round": self.round,
            }
        )
        self.phase = "intermission"
        self.summary = {
            "cleared": False,
            "stage_before": self.stages,
            "stage_after": self.stages,
            "advanced": False,
            "stage_name": STAGES[self.stages]["name"],
            "next_stage_name": None,
            "coins": self.attempt_coin,
            "wins": self.wins,
            "round": self.round,
            "boss": None,
            "total_rounds": TOTAL_ROUNDS,
        }

    # ----------------------------------------------------- toko & keluar ----
    def buy(self, kind, index=None):
        if self.phase != "intermission":
            raise GameError("Toko hanya buka di antara pertarungan.")
        if kind == "potion":
            if self.potions >= MAX_POTION:
                raise GameError("Ramuan mencapai batas.")
            if self.coin < POTION_PRICE:
                raise GameError("Koin tidak cukup!")
            self.coin -= POTION_PRICE
            self.potions += 1
            self._save()
            return [
                {
                    "type": "buy",
                    "kind": "potion",
                    "name": "Ramuan Merah",
                    "price": POTION_PRICE,
                    "coin": self.coin,
                }
            ]
        if kind not in ("weapon", "armor"):
            raise GameError("Barang tidak dikenal.")
        items = WEAPONS if kind == "weapon" else ARMORS
        try:
            idx = int(index) - 1
        except (TypeError, ValueError):
            raise GameError("Pilihan tidak dikenal.")
        if not 0 <= idx < len(items):
            raise GameError("Pilihan tidak dikenal.")
        item = items[idx]
        if kind == "weapon":
            if self.stages < item["stages"]:
                raise GameError("Senjata masih terkunci!")
            if self.nama_senjata == item["nama"]:
                raise GameError("Senjata itu sudah kau pakai.")
            if item["dmg"] <= self.dmg_hero:
                raise GameError("Senjata itu tak lebih kuat dari milikmu.")
            if self.coin < item["harga"]:
                raise GameError("Koin tidak cukup!")
            self.coin -= item["harga"]
            self.dmg_hero = item["dmg"]
            self.crit_senjata = item["crit"]
            self.nama_senjata = item["nama"]
        else:
            if self.stages < item["stages"]:
                raise GameError("Armor masih terkunci!")
            if self.nama_armor == item["nama"]:
                raise GameError("Armor itu sudah kau pakai.")
            if item["defense"] <= self.defense:
                raise GameError("Armor itu tak lebih kuat dari milikmu.")
            if self.coin < item["harga"]:
                raise GameError("Koin tidak cukup!")
            self.coin -= item["harga"]
            self.defense = item["defense"]
            self.nama_armor = item["nama"]
        self._save()
        return [
            {
                "type": "buy",
                "kind": kind,
                "name": item["nama"],
                "price": item["harga"],
                "coin": self.coin,
                "index": idx + 1,
            }
        ]

    def _prepare_ready(self):
        self.phase = "ready"
        self.round = 1
        self.wins = 0
        self.hero_hp = MAX_HP
        self.enemy = None
        self.turn = 0
        self.double_next = False
        self.attempt_coin = 0
        self.summary = None
        self.farewell = None

    def continue_game(self):
        """Menu 'Lanjut': kembali ke layar siaga untuk percobaan berikutnya."""
        if self.phase not in ("intermission", "farewell", "ready"):
            raise GameError("Selesaikan pertarungan terlebih dahulu.")
        self._prepare_ready()
        self._save()
        return []

    def quit_game(self):
        """Menu 'Keluar': simpan progres lalu tampilkan layar perpisahan."""
        if self.phase != "intermission":
            raise GameError("Belum ada yang bisa disimpan sekarang.")
        self._save()
        self.farewell = {
            "name": self.nama_pemain,
            "stage": self.stages,
            "stage_name": STAGES[self.stages]["name"],
            "coin": self.coin,
            "potions": self.potions,
            "weapon": self.nama_senjata,
            "armor": self.nama_armor,
            "damage": self.dmg_hero,
            "defense": self.defense,
            "crit": self.crit_senjata,
        }
        self.phase = "farewell"
        return []

    def reset_all(self):
        """Mulai baru: hapus save dan kembalikan semua aturan ke awal."""
        try:
            self.save_path.unlink()
        except OSError:
            pass
        self._reset_fields()
        return []

    # ----------------------------------------------------------- paparan ----
    def public_state(self):
        stage = STAGES[self.stages]
        enemy = None
        if self.enemy and self.phase in ("battle", "round_won", "intermission"):
            e = self.enemy
            enemy = {
                "nama": e["nama"],
                "art": e["art"],
                "tier": e["tier"],
                "is_boss": e["is_boss"],
                "hp": e["hp"],
                "max_hp": e["max_hp"],
                "dmg": e["dmg"],
                "reward": e["reward"],
                "strong": bool(e.get("strong", False)),
                "incoming": int(e.get("incoming", e["dmg"])),
            }

        def weapon_state(w):
            equipped = w["nama"] == self.nama_senjata
            locked = self.stages < w["stages"]
            outclassed = (not locked) and (not equipped) and w["dmg"] <= self.dmg_hero
            return {
                **w,
                "equipped": equipped,
                "locked": locked,
                "outclassed": outclassed,
                "affordable": self.coin >= w["harga"],
                "delta": w["dmg"] - self.dmg_hero,
            }

        def armor_state(a):
            equipped = a["nama"] == self.nama_armor
            locked = self.stages < a["stages"]
            outclassed = (not locked) and (not equipped) and a["defense"] <= self.defense
            return {
                **a,
                "equipped": equipped,
                "locked": locked,
                "outclassed": outclassed,
                "affordable": self.coin >= a["harga"],
                "delta": a["defense"] - self.defense,
            }

        return {
            "phase": self.phase,
            "stage": self.stages,
            "max_stage": MAX_STAGE,
            "stage_name": stage["name"],
            "stage_lore": stage["lore"],
            "stage_boss": stage["boss"],
            "stages": [
                {"id": i, "name": STAGES[i]["name"], "boss": STAGES[i]["boss"]}
                for i in range(1, MAX_STAGE + 1)
            ],
            "round": self.round,
            "total_rounds": TOTAL_ROUNDS,
            "wins": self.wins,
            "coin": self.coin,
            "hero": {
                "name": self.nama_pemain,
                "hp": self.hero_hp,
                "max_hp": MAX_HP,
                "weapon": self.nama_senjata,
                "armor": self.nama_armor,
                "damage": self.dmg_hero,
                "crit": self.crit_senjata,
                "defense": self.defense,
                "double_next": self.double_next,
                "alive": self.hero_hp > 0,
            },
            "potion": {
                "count": self.potions,
                "max": MAX_POTION,
                "price": POTION_PRICE,
                "heal": POTION_HEAL,
            },
            "enemy": enemy,
            "turn": self.turn,
            "summary": self.summary,
            "farewell": self.farewell,
            "shop": {
                "weapons": [weapon_state(w) for w in WEAPONS],
                "armors": [armor_state(a) for a in ARMORS],
                "potion": {
                    "price": POTION_PRICE,
                    "count": self.potions,
                    "max": MAX_POTION,
                    "heal": POTION_HEAL,
                    "full": self.potions >= MAX_POTION,
                    "affordable": self.coin >= POTION_PRICE,
                },
            },
        }


# ===========================================================================
# SERVER LOKAL
# ===========================================================================
def dispatch(game, path, data):
    if path == "/api/start":
        events = game.start(data.get("name"))
    elif path == "/api/action":
        events = game.action(str(data.get("action", "")))
    elif path == "/api/next_round":
        events = game.next_round()
    elif path == "/api/buy":
        events = game.buy(str(data.get("kind", "")), data.get("index"))
    elif path == "/api/continue":
        events = game.continue_game()
    elif path == "/api/quit":
        events = game.quit_game()
    elif path == "/api/reset":
        events = game.reset_all()
    else:
        raise GameError("Alamat tidak dikenal.")
    return {"ok": True, "events": events, "state": game.public_state()}


class GameHandler(BaseHTTPRequestHandler):
    server_version = "SumpahAbu/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # server buatan sendiri, cukup senyap
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            self._send(200, self.server.html_page, "text/html; charset=utf-8")
        elif path == "/api/state":
            with self.server.lock:
                state = self.server.game.public_state()
            self._send(200, json.dumps({"ok": True, "state": state}, ensure_ascii=False))
        else:
            self._send(404, json.dumps({"ok": False, "error": "Tidak ditemukan."}))

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
        except ValueError:
            length = 0
        if length > 65536:
            self._send(413, json.dumps({"ok": False, "error": "Permintaan terlalu besar."}))
            return
        raw = self.rfile.read(length) if length > 0 else b""
        try:
            data = json.loads(raw.decode("utf-8")) if raw else {}
        except (ValueError, UnicodeDecodeError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        try:
            with self.server.lock:
                result = dispatch(self.server.game, path, data)
            self._send(200, json.dumps(result, ensure_ascii=False))
        except GameError as exc:
            self._send(400, json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        except Exception:  # pragma: no cover - jaring pengaman
            traceback.print_exc()
            self._send(
                500,
                json.dumps({"ok": False, "error": "Terjadi kesalahan di dalam gua."}, ensure_ascii=False),
            )


# ------------------------------------------------------------- DESKTOP -----
APP_ID = "id.damm.SumpahAbu"
APP_PRGNAME = "sumpah-abu"
APP_NAME = "Sumpah Abu"


def _find_icon_file():
    here = Path(__file__).resolve().parent
    candidates = [
        here / "sumpah-abu.png",
        Path.home() / ".local/share/icons/hicolor/256x256/apps/sumpah-abu.png",
        here / "sumpah-abu.svg",
    ]
    for path in candidates:
        if path.is_file():
            return path
    return None


def desktop_available() -> bool:
    """True bila sesi grafis + GTK3/WebKit2GTK tersedia untuk mode jendela."""
    if not (os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY")):
        return False
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        gi.require_version("WebKit2", "4.1")
        from gi.repository import Gdk, Gtk, WebKit2  # noqa: F401
    except Exception:
        return False
    return True


def _bind_server(game, port_start):
    server = None
    last_err = None
    for port in range(port_start, port_start + 20):
        try:
            server = ThreadingHTTPServer(("127.0.0.1", port), GameHandler)
            break
        except OSError as exc:
            last_err = exc
    if server is None:
        raise OSError(f"Gagal membuka port lokal: {last_err}")
    server.game = game
    server.lock = threading.Lock()
    server.html_page = HTML_PAGE.encode("utf-8")
    server.daemon_threads = True
    return server


def run_desktop(save_path: Path, port_start: int) -> int:
    """Jalankan SUMPAH ABU sebagai aplikasi desktop native (GTK3 + WebKit2GTK).

    Server HTTP lokal tetap dipakai di 127.0.0.1, lalu UI dimuat di jendela
    WebKit milik aplikasi sendiri (satu instance; instance kedua memfokuskan
    jendela yang sudah terbuka).
    """
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        gi.require_version("WebKit2", "4.1")
        from gi.repository import Gdk, Gio, GLib, Gtk, WebKit2
    except Exception as exc:
        print(
            f"Mode desktop tidak tersedia (butuh python-gobject + webkit2gtk-4.1): {exc}",
            file=sys.stderr,
        )
        return 1

    GLib.set_prgname(APP_PRGNAME)
    GLib.set_application_name(APP_NAME)
    Gdk.set_program_class(APP_PRGNAME)
    Gtk.Window.set_default_icon_name(APP_PRGNAME)

    flags = Gio.ApplicationFlags.FLAGS_NONE
    runtime_dir = os.environ.get("XDG_RUNTIME_DIR", "")
    has_bus = bool(os.environ.get("DBUS_SESSION_BUS_ADDRESS")) or bool(
        runtime_dir and (Path(runtime_dir) / "bus").exists()
    )
    if not has_bus:
        flags = Gio.ApplicationFlags.NON_UNIQUE
    app = Gtk.Application(application_id=APP_ID, flags=flags)
    ctx = {"window": None, "server": None, "thread": None, "url": "", "fullscreen": False}

    def stop_server():
        srv = ctx.get("server")
        ctx["server"] = None
        if srv is not None:
            try:
                srv.shutdown()
            except Exception:
                pass
            try:
                srv.server_close()
            except Exception:
                pass

    def on_activate(application):
        win = ctx.get("window")
        if win is not None:
            win.present()
            return
        game = Game(save_path)
        try:
            server = _bind_server(game, port_start)
        except OSError as exc:
            print(str(exc), file=sys.stderr)
            application.quit()
            return
        ctx["server"] = server
        url = f"http://127.0.0.1:{server.server_address[1]}/"
        ctx["url"] = url
        ctx["thread"] = threading.Thread(
            target=server.serve_forever, name="sumpah-abu-http", daemon=True
        )
        ctx["thread"].start()

        print("=" * 58)
        print("  SUMPAH ABU - Kronik Pertarungan Giliran")
        print("  Mode            : Aplikasi desktop (GTK + WebKit)")
        print(f"  Server lokal    : {url}")
        print(f"  File simpan     : {save_path}")
        print("  Tutup jendela untuk keluar (F11 layar penuh, Ctrl+Q keluar).")
        print("=" * 58, flush=True)

        win = Gtk.ApplicationWindow(application=application)
        ctx["window"] = win
        win.set_title(APP_NAME)
        win.set_default_size(1200, 760)
        win.set_size_request(860, 560)
        win.set_role(APP_PRGNAME)
        icon_file = _find_icon_file()
        if icon_file is not None:
            try:
                win.set_icon_from_file(str(icon_file))
            except Exception:
                pass

        webview = WebKit2.WebView()
        try:
            webview.set_background_color(Gdk.RGBA(red=0.027, green=0.020, blue=0.047, alpha=1.0))
        except Exception:
            pass
        settings = webview.get_settings()
        for prop, value in (
            ("enable-developer-extras", False),
            ("enable-smooth-scrolling", True),
            ("enable-page-cache", False),
            ("enable-back-forward-navigation-gestures", False),
            ("javascript-can-open-windows-automatically", False),
            ("media-playback-requires-user-gesture", False),
        ):
            try:
                settings.set_property(prop, value)
            except Exception:
                pass

        def on_decide_policy(_webview, decision, decision_type):
            if decision_type == WebKit2.PolicyDecisionType.NEW_WINDOW_ACTION:
                decision.ignore()
                return True
            if decision_type == WebKit2.PolicyDecisionType.NAVIGATION_ACTION:
                uri = decision.get_navigation_action().get_request().get_uri() or ""
                if not (uri.startswith(url) or uri.startswith("about:") or uri.startswith("data:")):
                    decision.ignore()
                    return True
            return False

        def on_key(_widget, event):
            keyval = event.keyval
            mods = event.state & Gtk.accelerator_get_default_mod_mask()
            ctrl = bool(mods & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.MOD1_MASK))
            if keyval == Gdk.KEY_F11 and not ctrl:
                ctx["fullscreen"] = not ctx["fullscreen"]
                if ctx["fullscreen"]:
                    win.fullscreen()
                else:
                    win.unfullscreen()
                return True
            if ctrl and keyval in (Gdk.KEY_q, Gdk.KEY_Q, Gdk.KEY_w, Gdk.KEY_W):
                win.close()
                return True
            return False

        def on_load_changed(_webview, event):
            if event == WebKit2.LoadEvent.FINISHED:
                webview.grab_focus()

        webview.connect("context-menu", lambda *_: True)
        webview.connect("create", lambda *_: None)
        webview.connect("decide-policy", on_decide_policy)
        webview.connect("load-changed", on_load_changed)
        webview.connect("key-press-event", on_key)
        win.connect("key-press-event", on_key)
        win.connect("destroy", lambda *_: stop_server())
        win.add(webview)
        webview.load_uri(url)
        win.show_all()
        webview.grab_focus()

    app.connect("activate", on_activate)
    try:
        rc = app.run([])
    finally:
        stop_server()
    return rc


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="SUMPAH ABU - game turn-based RPG dark fantasy (aplikasi desktop / web lokal)."
    )
    parser.add_argument("--port", type=int, default=8765, help="Port awal server lokal (default: 8765).")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--desktop",
        action="store_true",
        help="Paksa mode jendela aplikasi desktop (GTK3 + WebKit2GTK).",
    )
    mode.add_argument(
        "--web",
        action="store_true",
        help="Paksa mode web: server lokal lalu buka browser.",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Hanya jalankan server lokal (tanpa jendela desktop maupun browser).",
    )
    parser.add_argument(
        "--save",
        default=None,
        help="Lokasi file simpan (default: save.json di samping skrip ini).",
    )
    args = parser.parse_args(argv)

    base_dir = Path(__file__).resolve().parent
    save_path = Path(args.save).expanduser() if args.save else base_dir / "save.json"

    use_desktop = False
    if not args.no_browser and not args.web:
        if args.desktop:
            if not desktop_available():
                print(
                    "Mode desktop tidak tersedia: butuh sesi grafis (Wayland/X11) + GTK3 + WebKit2GTK.",
                    file=sys.stderr,
                )
                return 1
            use_desktop = True
        elif desktop_available():
            use_desktop = True
    if use_desktop:
        return run_desktop(save_path, args.port)

    game = Game(save_path)
    try:
        server = _bind_server(game, args.port)
    except OSError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    port = server.server_address[1]
    url = f"http://127.0.0.1:{port}/"

    print("=" * 58)
    print("  SUMPAH ABU - Kronik Pertarungan Giliran")
    print(f"  Buka di browser : {url}")
    print(f"  File simpan     : {save_path}")
    print("  Tekan Ctrl+C untuk menghentikan server.")
    print("=" * 58, flush=True)
    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer dihentikan. Sampai jumpa, peziarah.")
    finally:
        server.server_close()
    return 0


HTML_PAGE = r"""<!DOCTYPE html>
<html lang="id">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#07050c">
<meta name="description" content="Sumpah Abu — turn-based RPG bertema dark fantasy.">
<title>Sumpah Abu — Kronik Pertarungan Giliran</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 48 48'%3E%3Cpath d='M24 2.5 42.5 9.5V24C42.5 34 34.5 41.5 24 45.5 13.5 41.5 5.5 34 5.5 24V9.5Z' fill='%230b0812' stroke='%23d4ad63' stroke-width='2'/%3E%3Cpath d='M24 11c5.5 6 9 10.5 7 17.5-1 5-4 8-7 9.5-3-1.5-6-4.5-7-9.5-2-7 1.5-11.5 7-17.5z' fill='%23ff7a3a'/%3E%3Cpath d='M24 21c3 4 4 7 2.2 10.6-1 2.2-2.2 3.3-2.2 3.3s-1.2-1.1-2.2-3.3C20 27.9 21 25 24 21z' fill='%23140a10'/%3E%3C/svg%3E">
<style>
@font-face{font-family:'Cinzel';font-style:normal;font-weight:500 900;font-display:swap;src:url(data:font/woff2;base64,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) format('woff2');}
@font-face{font-family:'Cinzel Decorative';font-style:normal;font-weight:700;font-display:swap;src:url(data:font/woff2;base64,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) format('woff2');}
@font-face{font-family:'Spectral';font-style:italic;font-weight:400;font-display:swap;src:url(data:font/woff2;base64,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) format('woff2');}
@font-face{font-family:'Spectral';font-style:italic;font-weight:500;font-display:swap;src:url(data:font/woff2;base64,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) format('woff2');}
@font-face{font-family:'Spectral';font-style:normal;font-weight:400;font-display:swap;src:url(data:font/woff2;base64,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) format('woff2');}
@font-face{font-family:'Spectral';font-style:normal;font-weight:500;font-display:swap;src:url(data:font/woff2;base64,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) format('woff2');}
@font-face{font-family:'Spectral';font-style:normal;font-weight:600;font-display:swap;src:url(data:font/woff2;base64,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) format('woff2');}
</style>
<style>
/* ==========================================================================
   SUMPAH ABU — Lembar Gaya
   Palet: obsidian, emas tua, bara, darah, violet arwah
   ========================================================================== */

:root{
  --ink:#07050c; --ink-2:#0b0812; --panel:#110c1a;
  --gold:#d4ad63; --gold-hi:#f5e0ad; --gold-lo:#7a5a2c;
  --paper:#efe4d2; --muted:#a3948c; --dim:#6f6270;
  --ember:#ff7a3a; --blood:#d2343f; --violet:#a26bff; --teal:#5fd6c8;
  --font-display:'Cinzel','Times New Roman',serif;
  --font-deco:'Cinzel Decorative','Cinzel','Times New Roman',serif;
  --font-body:'Spectral',Georgia,'Times New Roman',serif;
}

*,*::before,*::after{ box-sizing:border-box; }
html,body{ height:100%; }
body{
  margin:0; background:var(--ink); color:var(--paper);
  font-family:var(--font-body); font-size:16px; line-height:1.5;
  overflow:hidden; -webkit-font-smoothing:antialiased; text-rendering:optimizeLegibility;
}
button{ font:inherit; color:inherit; background:none; border:0; cursor:pointer; padding:0; }
svg{ display:block; }
svg use{ pointer-events:none; }
h1,h2,h3,h4,p,ol,ul{ margin:0; padding:0; }
ol,ul{ list-style:none; }
i,em{ font-style:normal; }
:focus{ outline:none; }
:focus-visible{ outline:2px solid var(--gold-hi); outline-offset:3px; }
::selection{ background:rgba(212,173,99,.35); color:#fff; }

/* ------------------------------------------------------------- BACKDROP -- */
.backdrop{ position:fixed; inset:0; z-index:0; overflow:hidden; background:#050409; pointer-events:none; }
.scene{ position:absolute; inset:0; }
.scene svg{ width:100%; height:100%; }
.backdrop::after{
  content:''; position:absolute; inset:0; z-index:6;
  background:
    radial-gradient(ellipse at 50% 40%, transparent 34%, rgba(3,2,7,.5) 82%, rgba(3,2,7,.78) 100%),
    linear-gradient(180deg, rgba(3,2,7,.6) 0%, transparent 20%, transparent 68%, rgba(3,2,7,.72) 100%);
}
.stage-tint{ position:absolute; inset:0; z-index:2; transition:background 1.2s ease, opacity 1.2s ease; mix-blend-mode:soft-light; }
body[data-stage="1"] .stage-tint{
  background:radial-gradient(ellipse at 50% 64%, rgba(84,190,130,.34), transparent 58%),
             linear-gradient(180deg, rgba(46,22,88,.2), transparent 48%);
}
body[data-stage="2"] .stage-tint{
  background:radial-gradient(ellipse at 50% 64%, rgba(92,196,226,.32), transparent 58%),
             linear-gradient(180deg, rgba(20,54,92,.24), transparent 48%);
}
body[data-stage="3"] .stage-tint{
  background:radial-gradient(ellipse at 50% 64%, rgba(255,84,44,.34), transparent 58%),
             linear-gradient(180deg, rgba(100,12,22,.28), transparent 48%);
}
.fog{
  position:absolute; z-index:4; left:-25%; width:150%; pointer-events:none;
  background:radial-gradient(ellipse at 50% 50%, rgba(158,132,186,.18), rgba(120,96,150,.06) 45%, transparent 70%);
  filter:blur(20px);
}
.fog-a{ bottom:6%; height:34%; animation:fogDriftA 34s ease-in-out infinite alternate; }
.fog-b{ bottom:16%; height:24%; opacity:.7; animation:fogDriftB 46s ease-in-out infinite alternate; }
.cloud-a{ animation:cloudDrift 52s ease-in-out infinite alternate; }
.star{ animation:twinkle 3.4s ease-in-out infinite; }

#embers{ position:fixed; inset:0; z-index:2; width:100%; height:100%; pointer-events:none; }

.grain{
  position:fixed; inset:-120px; z-index:72; pointer-events:none; opacity:.05;
  background-image:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='220' height='220'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.85' numOctaves='2' stitchTiles='stitch'/%3E%3C/filter%3E%3Crect width='220' height='220' filter='url(%23n)'/%3E%3C/svg%3E");
  animation:grain 1.3s steps(5) infinite;
}

#app{ position:relative; z-index:3; height:100vh; height:100dvh; display:flex; flex-direction:column; min-height:0; }

/* ------------------------------------------------------------------ HUD -- */
.hud{
  position:relative; z-index:20; flex:none; display:flex; align-items:center; justify-content:space-between;
  gap:16px; height:62px; padding:0 clamp(14px, 2vw, 30px);
  background:linear-gradient(180deg, rgba(5,4,10,.94) 0%, rgba(5,4,10,.62) 58%, rgba(5,4,10,0) 100%);
}
.hud::after{
  content:''; position:absolute; left:0; right:0; bottom:0; height:1px;
  background:linear-gradient(90deg, transparent, rgba(212,173,99,.38) 18%, rgba(212,173,99,.1) 50%, rgba(212,173,99,.38) 82%, transparent);
}
.brand{ display:flex; align-items:center; gap:11px; min-width:0; }
.crest{ width:38px; height:38px; flex:none; filter:drop-shadow(0 0 10px rgba(255,110,50,.35)); }
.brand-text{ min-width:0; }
.brand-title{
  font-family:var(--font-deco); font-weight:700; font-size:clamp(17px, 1.55vw, 22px); letter-spacing:.06em; line-height:1;
  text-transform:uppercase; white-space:nowrap;
  background:linear-gradient(180deg, #fdf0cf 8%, #e4bf7b 48%, #a6763a 96%);
  -webkit-background-clip:text; background-clip:text; color:transparent;
  filter:drop-shadow(0 1px 0 rgba(0,0,0,.65));
}
.brand-sub{
  display:block; margin-top:4px; font-family:var(--font-display); font-weight:500; font-size:9px;
  letter-spacing:.3em; text-transform:uppercase; color:#9a8572; white-space:nowrap;
}
.stage-hud{
  position:absolute; left:50%; top:50%; transform:translate(-50%,-50%);
  display:flex; flex-direction:column; align-items:center; gap:3px; pointer-events:none; text-align:center;
}
.stage-line{ display:flex; align-items:center; gap:9px; white-space:nowrap; }
.stage-tier{ font-family:var(--font-display); font-weight:600; font-size:10px; letter-spacing:.22em; text-transform:uppercase; color:#c2a06a; }
.stage-tier b{ color:var(--gold-hi); font-weight:700; }
.stage-tier i{ color:#8b775f; font-weight:500; }
.stage-dot{ width:4px; height:4px; transform:rotate(45deg); background:var(--gold); opacity:.65; box-shadow:0 0 6px rgba(212,173,99,.6); }
.stage-title{ font-family:var(--font-display); font-weight:700; font-size:14px; letter-spacing:.14em; text-transform:uppercase; color:#f1debf; text-shadow:0 1px 8px rgba(0,0,0,.8); }

.round-track{ display:flex; align-items:center; gap:14px; height:18px; padding:2px 16px 0 2px; }
.pip-wrap{ position:relative; display:flex; align-items:center; justify-content:center; width:11px; height:16px; }
.pip{
  width:8px; height:8px; transform:rotate(45deg); border:1px solid rgba(212,173,99,.4);
  background:rgba(10,7,16,.65); transition:all .45s ease;
}
.pip-wrap.done .pip{ background:linear-gradient(135deg, #f6e0aa, #b98a44); border-color:#f6e0aa; box-shadow:0 0 9px rgba(243,220,164,.5); }
.pip-wrap.current .pip{ border-color:var(--ember); background:rgba(255,122,58,.4); box-shadow:0 0 0 3px rgba(255,122,58,.15), 0 0 12px rgba(255,122,58,.75); animation:pipGlow 1.7s ease-in-out infinite; }
.pip-wrap.boss .pip{ width:9px; height:9px; }
.pip-crown{ position:absolute; left:13px; top:1px; width:10px; height:10px; color:#a8895c; transition:color .4s ease; }
.pip-wrap.done .pip-crown{ color:var(--gold-hi); }
.pip-wrap.current .pip-crown{ color:var(--ember); filter:drop-shadow(0 0 5px rgba(255,122,58,.8)); }

.hud-right{ display:flex; align-items:center; gap:9px; }
.hud-btn{
  display:inline-flex; align-items:center; justify-content:center; gap:7px; height:34px; padding:0 13px;
  font-family:var(--font-display); font-weight:600; font-size:10.5px; letter-spacing:.18em; text-transform:uppercase; color:#d9c7ae;
  background:linear-gradient(180deg, rgba(28,20,38,.85), rgba(12,9,19,.9));
  border:1px solid rgba(212,173,99,.28); border-radius:2px; transition:all .2s ease;
}
.hud-btn svg{ width:15px; height:15px; color:var(--gold); flex:none; }
.hud-btn:hover{ color:var(--gold-hi); border-color:rgba(212,173,99,.6); background:linear-gradient(180deg, rgba(42,30,54,.92), rgba(16,12,24,.95)); }
.hud-btn.icon-only{ width:34px; padding:0; }
.hud-btn.off{ color:#7d6f74; }
.hud-btn.off svg{ color:#7d6f74; }
.coin-pill{
  display:inline-flex; align-items:center; gap:7px; height:34px; padding:0 14px 0 10px;
  border:1px solid rgba(212,173,99,.38); border-radius:999px;
  background:linear-gradient(180deg, rgba(36,25,16,.88), rgba(12,9,8,.92));
  box-shadow:inset 0 1px 0 rgba(255,228,170,.1), 0 4px 14px -6px #000;
}
.coin-pill svg{ width:19px; height:19px; color:var(--gold-hi); filter:drop-shadow(0 0 6px rgba(243,220,164,.35)); }
.coin-pill b{ font-family:var(--font-display); font-weight:700; font-size:16px; letter-spacing:.04em; color:var(--gold-hi); font-variant-numeric:tabular-nums; min-width:1ch; text-align:right; }
.coin-pill.bump{ animation:coinBump .55s ease; }

/* --------------------------------------------------------------- OVERLAY UI */
.overlay{ position:fixed; inset:0; z-index:80; display:none; align-items:center; justify-content:center; padding:22px; }
.overlay.show{ display:flex; }
.overlay .scrim{
  position:absolute; inset:0;
  background:radial-gradient(ellipse at center, rgba(10,6,16,.6) 0%, rgba(3,2,6,.88) 100%);
  -webkit-backdrop-filter:blur(5px); backdrop-filter:blur(5px);
  animation:fadeIn .3s ease both;
}
.modal{
  position:relative; z-index:1; width:min(680px, 100%); max-height:min(88vh, 780px); max-height:min(88dvh, 780px); overflow:auto;
  padding:26px 28px 24px;
  background:linear-gradient(180deg, #191124 0%, #0e0916 52%, #08060d 100%);
  border:1px solid rgba(212,173,99,.42); border-radius:2px;
  box-shadow:0 44px 100px -24px #000, 0 0 0 1px rgba(0,0,0,.7), 0 0 80px -30px rgba(255,120,60,.35), inset 0 1px 0 rgba(255,228,180,.08);
  animation:modalIn .34s cubic-bezier(.2,.8,.2,1) both;
  scrollbar-width:thin; scrollbar-color:rgba(212,173,99,.35) transparent;
}
.modal::-webkit-scrollbar{ width:6px; }
.modal::-webkit-scrollbar-thumb{ background:rgba(212,173,99,.3); border-radius:6px; }
.modal::before, .modal::after{
  content:''; position:absolute; width:20px; height:20px; border:1px solid rgba(212,173,99,.7); pointer-events:none; z-index:3;
}
.modal::before{ left:7px; top:7px; border-right:0; border-bottom:0; }
.modal::after{ right:7px; bottom:7px; border-left:0; border-top:0; }
.modal.shop{ width:min(1000px, 100%); }
.modal.confirm{ width:min(480px, 100%); text-align:center; }
.x{
  position:absolute; top:12px; right:12px; z-index:4; width:34px; height:34px; display:grid; place-items:center;
  color:#a9968c; border:1px solid rgba(212,173,99,.2); border-radius:2px; font-size:14px; line-height:1; transition:all .2s ease;
}
.x:hover{ color:#ffe6bf; border-color:rgba(212,173,99,.55); background:rgba(255,220,170,.06); }
.m-kicker{ display:block; font-family:var(--font-display); font-weight:600; font-size:10.5px; letter-spacing:.32em; text-transform:uppercase; color:#c9a56a; margin-bottom:8px; }
.m-title{
  font-family:var(--font-deco); font-weight:700; font-size:clamp(25px, 3vw, 35px); line-height:1.08; letter-spacing:.02em; text-transform:uppercase;
  background:linear-gradient(180deg, #fff1d2 8%, #e6bf7c 55%, #a56f36 100%);
  -webkit-background-clip:text; background-clip:text; color:transparent;
  filter:drop-shadow(0 2px 0 rgba(0,0,0,.55));
}
.modal.fail .m-title{ background:linear-gradient(180deg, #ffe2d6 8%, #ff8b74 55%, #9a2830 100%); -webkit-background-clip:text; background-clip:text; }
.m-orn{ display:flex; align-items:center; gap:12px; margin:14px 0 16px; color:var(--gold); }
.m-orn::before, .m-orn::after{ content:''; height:1px; flex:1; background:linear-gradient(90deg, transparent, rgba(212,173,99,.55)); }
.m-orn::after{ background:linear-gradient(90deg, rgba(212,173,99,.55), transparent); }
.m-orn i{ width:7px; height:7px; transform:rotate(45deg); background:var(--gold); box-shadow:0 0 8px rgba(212,173,99,.6); }
.m-lead{ font-size:15.5px; line-height:1.62; color:#cbbad0; color:#c9b8aa; }
.m-lead b{ color:#f6e3c4; font-weight:600; }
.m-centered{ text-align:center; }
.m-emblem{ width:84px; height:84px; margin:2px auto 14px; position:relative; display:grid; place-items:center; color:var(--gold-hi); }
.m-emblem::before{
  content:''; position:absolute; inset:8px; transform:rotate(45deg);
  background:radial-gradient(circle at 35% 30%, rgba(64,40,32,.92), rgba(14,9,16,.96));
  border:1px solid rgba(212,173,99,.55);
  box-shadow:0 0 0 4px rgba(8,6,13,.65), 0 0 38px -4px rgba(255,120,60,.5);
}
.m-emblem svg{ position:relative; width:40px; height:40px; filter:drop-shadow(0 0 10px rgba(255,150,80,.6)); }
.modal.fail .m-emblem{ color:#ff9d8c; }
.modal.fail .m-emblem::before{ border-color:rgba(255,110,100,.55); box-shadow:0 0 0 4px rgba(8,6,13,.65), 0 0 38px -4px rgba(255,60,60,.5); }

.stats{ display:grid; grid-template-columns:repeat(3, minmax(0,1fr)); gap:10px; margin:18px 0 16px; }
.stat{ padding:12px 10px 11px; text-align:center; background:rgba(255,240,215,.035); border:1px solid rgba(212,173,99,.18); border-radius:2px; min-width:0; }
.stat span{ display:block; font-family:var(--font-display); font-size:9.5px; font-weight:600; letter-spacing:.2em; text-transform:uppercase; color:#9c8979; margin-bottom:4px; }
.stat b{ display:block; font-family:var(--font-display); font-weight:700; font-size:22px; color:var(--gold-hi); line-height:1.15; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.stat b small{ font-size:12px; color:#b7a48e; font-weight:600; margin-left:2px; }
.stat em{ display:block; font-size:11.5px; color:#93837c; margin-top:2px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }

.note{
  display:flex; gap:10px; align-items:flex-start; padding:11px 13px; margin:0 0 16px;
  background:linear-gradient(90deg, rgba(212,173,99,.1), rgba(212,173,99,.02));
  border-left:2px solid var(--gold); font-size:13.5px; line-height:1.55; color:#d6c4b0; text-align:left;
}
.note svg{ flex:none; width:17px; height:17px; color:var(--gold-hi); margin-top:2px; }
.note b{ color:#ffe4b8; }
.note.warn{ border-left-color:#ff8a5c; background:linear-gradient(90deg, rgba(255,120,70,.12), transparent); }

.btn{
  position:relative; display:inline-flex; align-items:center; justify-content:center; gap:9px; min-height:44px; padding:0 20px;
  font-family:var(--font-display); font-weight:700; font-size:12px; letter-spacing:.15em; text-transform:uppercase;
  border-radius:2px; border:1px solid transparent; white-space:nowrap; transition:transform .18s ease, box-shadow .2s ease, border-color .2s ease, background .2s ease, filter .2s ease;
}
.btn svg{ width:16px; height:16px; flex:none; }
.btn:disabled{ opacity:.45; cursor:not-allowed; filter:saturate(.4); }
.btn-primary{
  color:#27130a; background:linear-gradient(180deg, #f6d797 0%, #d9a454 46%, #a86a2e 100%);
  border-color:rgba(255,236,190,.75);
  box-shadow:0 10px 26px -10px rgba(255,140,60,.55), inset 0 1px 0 rgba(255,250,230,.6), inset 0 -2px 0 rgba(80,36,10,.35);
  text-shadow:0 1px 0 rgba(255,236,196,.4);
}
.btn-primary:hover:not(:disabled){ transform:translateY(-2px); filter:brightness(1.07); box-shadow:0 14px 32px -10px rgba(255,140,60,.7), inset 0 1px 0 rgba(255,250,230,.65), inset 0 -2px 0 rgba(80,36,10,.35); }
.btn-ghost{ color:#f0dfc6; background:linear-gradient(180deg, rgba(46,32,48,.82), rgba(18,13,24,.92)); border-color:rgba(212,173,99,.4); }
.btn-ghost:hover:not(:disabled){ border-color:rgba(246,220,165,.8); color:#fff3dc; transform:translateY(-2px); box-shadow:0 12px 26px -12px #000; }
.btn-quiet{ color:#a9968c; background:transparent; border-color:rgba(212,173,99,.18); }
.btn-quiet:hover:not(:disabled){ color:#e6d2bb; border-color:rgba(212,173,99,.42); }
.btn-danger{ color:#fff0e6; background:linear-gradient(180deg, #a02b30, #5a1218); border-color:rgba(255,140,120,.6); box-shadow:0 10px 26px -10px rgba(220,50,50,.6), inset 0 1px 0 rgba(255,200,180,.25); }
.btn-danger:hover:not(:disabled){ transform:translateY(-2px); filter:brightness(1.1); }
.btn-lg{ min-height:50px; padding:0 26px; font-size:13px; letter-spacing:.17em; }
.m-actions{ display:grid; grid-template-columns:1fr 1fr; gap:10px; margin-top:16px; }
.m-actions .btn-primary{ grid-column:1 / -1; min-height:50px; font-size:13px; letter-spacing:.17em; }
.modal.confirm .m-actions .btn{ grid-column:auto; min-height:46px; padding:0 12px; }
.m-foot{ display:flex; align-items:center; justify-content:space-between; gap:12px; flex-wrap:wrap; margin-top:18px; }

/* ---------------------------------------------------------------- TOASTS -- */
.toasts{ position:fixed; top:72px; right:clamp(14px, 2vw, 30px); z-index:100; display:flex; flex-direction:column; align-items:flex-end; gap:8px; pointer-events:none; width:min(84vw, 440px); }
.toast{
  display:flex; align-items:center; gap:9px; max-width:100%; padding:9px 16px 9px 12px;
  background:linear-gradient(180deg, rgba(30,22,40,.97), rgba(12,9,18,.98));
  border:1px solid rgba(212,173,99,.45); border-radius:2px; color:#f0dfc6; font-size:13.5px; line-height:1.35;
  box-shadow:0 14px 34px -12px #000, 0 0 26px -10px rgba(212,173,99,.5);
  animation:toastIn .35s cubic-bezier(.2,.8,.2,1) both;
}
.toast svg{ flex:none; width:17px; height:17px; color:var(--gold-hi); }
.toast.err{ border-color:rgba(255,110,90,.6); color:#ffd4c8; box-shadow:0 14px 34px -12px #000, 0 0 26px -10px rgba(255,80,60,.55); }
.toast.err svg{ color:#ff9a7c; }
.toast.out{ animation:toastOut .28s ease both; }
.noscript{ position:fixed; inset:0; z-index:200; display:grid; place-items:center; padding:24px; text-align:center; background:#07050c; color:#f0dfc6; font-family:var(--font-body); font-size:18px; }
/* ----------------------------------------------------------------- ARENA -- */
.arena{ position:relative; z-index:5; flex:1 1 auto; min-height:0; overflow:hidden; }
.arena-frame{ position:absolute; inset:0; z-index:1; pointer-events:none; }
.arena-frame .c{ position:absolute; width:20px; height:20px; border:1px solid rgba(212,173,99,.34); opacity:.85; }
.arena-frame .tl{ left:12px; top:4px; border-right:0; border-bottom:0; }
.arena-frame .tr{ right:12px; top:4px; border-left:0; border-bottom:0; }
.arena-frame .bl{ left:12px; bottom:8px; border-right:0; border-top:0; }
.arena-frame .br{ right:12px; bottom:8px; border-left:0; border-top:0; }

.round-seal{
  position:absolute; left:50%; top:14px; z-index:7; width:86px; height:86px; transform:translateX(-50%);
  display:flex; flex-direction:column; align-items:center; justify-content:center; text-align:center;
  opacity:0; visibility:hidden; transition:opacity .45s ease, visibility .45s; pointer-events:none;
}
body[data-phase="battle"] .round-seal, body[data-phase="round_won"] .round-seal{ opacity:1; visibility:visible; }
.round-seal::before{
  content:''; position:absolute; inset:8px; transform:rotate(45deg);
  background:radial-gradient(circle at 35% 30%, rgba(46,32,58,.94), rgba(10,7,16,.96));
  border:1px solid rgba(212,173,99,.5);
  box-shadow:0 0 0 4px rgba(8,6,13,.7), 0 0 0 5px rgba(212,173,99,.18), 0 10px 26px -6px #000, 0 0 30px -10px rgba(255,122,58,.5);
}
.round-seal span{ position:relative; font-family:var(--font-display); font-weight:600; font-size:7.5px; letter-spacing:.22em; text-transform:uppercase; color:#bba382; margin-top:2px; }
.round-seal b{ position:relative; font-family:var(--font-deco); font-weight:700; font-size:22px; line-height:1.08; color:var(--gold-hi); text-shadow:0 0 14px rgba(255,122,58,.5); }
.round-seal em{ position:relative; font-family:var(--font-display); font-weight:600; font-size:7px; letter-spacing:.18em; text-transform:uppercase; color:#917f75; }

/* -------------------------------------------------------------- PROCLAIM -- */
.proclaim{
  position:absolute; z-index:4; left:57%; top:46%; width:min(580px, 56%);
  transform:translate(-50%, -46%) scale(.98); text-align:center;
  opacity:0; visibility:hidden; pointer-events:none;
  transition:opacity .7s ease, transform .7s cubic-bezier(.2,.8,.2,1), visibility .7s;
}
body[data-phase="ready"] .proclaim{ opacity:1; visibility:visible; transform:translate(-50%, -50%) scale(1); transition-delay:.12s; pointer-events:auto; }
.pro-kicker{
  display:inline-flex; align-items:center; gap:10px; font-family:var(--font-display); font-weight:600; font-size:11px;
  letter-spacing:.32em; text-transform:uppercase; color:#dcb97e; text-shadow:0 1px 8px rgba(0,0,0,.8);
}
.pro-kicker::before, .pro-kicker::after{ content:''; width:26px; height:1px; background:linear-gradient(90deg, transparent, rgba(212,173,99,.8)); }
.pro-kicker::after{ background:linear-gradient(90deg, rgba(212,173,99,.8), transparent); }
.pro-title{
  margin-top: 14px; font-family:var(--font-deco); font-weight:700; font-size:clamp(34px, 4.4vw, 62px); line-height:1.02; letter-spacing:.01em; text-transform:uppercase;
  background:linear-gradient(180deg, #fff4da 0%, #f2d195 36%, #c88d46 70%, #8a5526 100%);
  -webkit-background-clip:text; background-clip:text; color:transparent;
  filter:drop-shadow(0 3px 0 rgba(0,0,0,.55)) drop-shadow(0 0 28px rgba(255,120,60,.28));
}
.orn{ display:flex; align-items:center; justify-content:center; gap:12px; margin:16px auto 14px; }
.orn i{ display:block; height:1px; width:min(110px, 22vw); background:linear-gradient(90deg, transparent, rgba(212,173,99,.8)); }
.orn i:last-child{ background:linear-gradient(90deg, rgba(212,173,99,.8), transparent); }
.orn svg{ width:18px; height:18px; color:var(--ember); filter:drop-shadow(0 0 8px rgba(255,122,58,.8)); }
.pro-lore{ font-size:clamp(15px, 1.3vw, 17.5px); line-height:1.68; color:#d0bcae; max-width:500px; margin:0 auto; text-shadow:0 1px 10px rgba(0,0,0,.9); }
.pro-boss{
  display:inline-flex; align-items:center; gap:8px; margin-top:18px; padding:7px 16px 7px 12px;
  background:linear-gradient(90deg, rgba(72,16,24,.82), rgba(24,10,16,.88)); border:1px solid rgba(220,86,72,.38); border-radius:2px;
  font-family:var(--font-display); font-weight:600; font-size:10px; letter-spacing:.22em; text-transform:uppercase;
  box-shadow:0 10px 26px -12px #000, 0 0 26px -12px rgba(255,90,60,.6);
}
.pro-boss svg{ width:16px; height:16px; color:#ff9364; filter:drop-shadow(0 0 6px rgba(255,110,60,.7)); }
.pro-boss span{ color:#cba08f; }
.pro-boss b{ color:#ffe2bd; font-weight:700; font-size:12px; letter-spacing:.12em; }
.pro-hint{ margin-top:15px; font-size:13px; color:#95847d; text-shadow:0 1px 6px rgba(0,0,0,.8); }
.pro-hint b{ color:var(--gold-hi); font-weight:600; }

/* --------------------------------------------------------------- FIGHTERS -- */
.fighter{
  position:absolute; top:0; bottom:0; width:50%; z-index:2;
  display:flex; flex-direction:column; align-items:center; padding:14px 0 0;
  opacity:0; visibility:hidden; transition:opacity .45s ease, visibility .45s ease;
}
.fighter.hero{ left:0; }
.fighter.enemy{ right:0; }
body[data-phase="battle"] .fighter, body[data-phase="round_won"] .fighter,
body[data-phase="intermission"] .fighter, body[data-phase="ready"] .fighter.hero{ opacity:1; visibility:visible; }
.fighter.absent{ opacity:0 !important; visibility:hidden !important; }
body[data-phase="ready"] .fighter.hero{ justify-content:flex-end; }
body[data-phase="ready"] .fighter.hero .plate{ opacity:0; visibility:hidden; transform:translateY(-10px); pointer-events:none; }
body[data-phase="ready"] .fighter.hero .art-stage{ flex:0 1 auto; height:74%; }

.plate{
  position:relative; z-index:4; width:min(548px, 93%); padding:12px 16px 13px;
  background:linear-gradient(180deg, rgba(21,14,29,.88), rgba(9,7,15,.93));
  border:1px solid rgba(212,173,99,.3); border-radius:2px;
  box-shadow:0 18px 40px -18px #000, inset 0 1px 0 rgba(255,225,170,.08);
  -webkit-backdrop-filter:blur(6px); backdrop-filter:blur(6px);
  transition:opacity .4s ease, transform .4s ease, visibility .4s;
}
.plate::before, .plate::after{ content:''; position:absolute; width:15px; height:15px; border:1px solid rgba(212,173,99,.75); pointer-events:none; }
.plate::before{ left:-4px; top:-4px; border-right:0; border-bottom:0; }
.plate::after{ right:-4px; bottom:-4px; border-left:0; border-top:0; }
.plate-hero{ background:linear-gradient(180deg, rgba(27,16,27,.88), rgba(11,7,14,.93)); }
.plate-enemy{ background:linear-gradient(180deg, rgba(21,15,34,.9), rgba(8,6,15,.94)); border-color:rgba(160,130,220,.3); }
.plate-enemy::before, .plate-enemy::after{ border-color:rgba(170,140,225,.7); }
.plate-head{ display:flex; align-items:center; justify-content:space-between; gap:10px; }
.plate-id{ min-width:0; }
.eyebrow{ display:block; font-family:var(--font-display); font-weight:600; font-size:9.5px; letter-spacing:.26em; text-transform:uppercase; color:#b3915e; margin-bottom:3px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.plate-enemy .eyebrow{ color:#b09ad6; }
.pname{ font-family:var(--font-display); font-weight:700; font-size:clamp(18px, 1.65vw, 23px); line-height:1.15; letter-spacing:.03em; color:#f8eedc; text-shadow:0 1px 0 #000, 0 0 18px rgba(0,0,0,.6); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.enemy-name{ color:#f4e9ff; }
.plate-enemy.boss .enemy-name{ color:#ffe6bf; text-shadow:0 1px 0 #000, 0 0 22px rgba(255,110,50,.45); }
.plate-sigil{ flex:none; width:32px; height:32px; display:grid; place-items:center; border:1px solid rgba(212,173,99,.4); border-radius:50%; background:radial-gradient(circle at 35% 30%, rgba(255,140,70,.22), rgba(0,0,0,.3)); box-shadow:0 0 16px -4px rgba(255,120,50,.6); }
.plate-sigil svg{ width:16px; height:16px; color:#ffb469; filter:drop-shadow(0 0 5px rgba(255,130,60,.8)); }
.boss-tag{
  display:none; align-items:center; gap:5px; flex:none; padding:4px 9px 4px 7px;
  font-family:var(--font-display); font-weight:700; font-size:9.5px; letter-spacing:.18em; text-transform:uppercase; color:#ffdcb0;
  background:linear-gradient(180deg, rgba(128,32,26,.8), rgba(60,14,16,.9)); border:1px solid rgba(255,140,90,.42); border-radius:2px;
  box-shadow:0 0 18px -4px rgba(255,110,50,.55);
}
.boss-tag svg{ width:12px; height:12px; color:#ffb066; }
.plate-enemy.boss .boss-tag{ display:inline-flex; }

.hpbar{ position:relative; height:16px; margin-top:10px; background:#09060e; border:1px solid rgba(212,173,99,.38); border-radius:2px; overflow:hidden; box-shadow:inset 0 2px 6px rgba(0,0,0,.8); }
.plate-enemy .hpbar{ border-color:rgba(170,140,225,.36); }
.hpbar .ghost, .hpbar .fill{ position:absolute; left:0; top:0; bottom:0; width:100%; }
.hpbar .ghost{ background:rgba(240,232,220,.4); transition:width 1s cubic-bezier(.22,.7,.2,1) .38s; }
.hpbar .fill{ transition:width .5s cubic-bezier(.2,.8,.2,1); }
.hpbar.no-anim .ghost, .hpbar.no-anim .fill{ transition:none !important; }
/* warna datar tanpa gradasi: darah peziarah hijau, darah musuh merah */
.hero-hp .fill{ background:#3fbf6a; }
.hero-hp .ghost{ background:rgba(140,235,170,.45); }
.enemy-hp .fill{ background:#e04343; }
.enemy-hp .ghost{ background:rgba(255,150,150,.45); }
.hpbar .ticks{ position:absolute; inset:0; pointer-events:none; }
.hpbar .ticks i{ position:absolute; top:0; bottom:0; width:2px; background:rgba(4,3,8,.72); }
.hpbar .ticks i:nth-child(1){ left:25%; }
.hpbar .ticks i:nth-child(2){ left:50%; }
.hpbar .ticks i:nth-child(3){ left:75%; }
.hpbar.low{ border-color:rgba(255,96,72,.8); animation:lowPulse 1.05s ease-in-out infinite; }
.hpbar.low .fill{ filter:brightness(1.18) saturate(1.15); }
.hp-meta{ display:flex; align-items:baseline; justify-content:space-between; margin-top:6px; }
.hp-label{ font-family:var(--font-display); font-weight:600; font-size:9.5px; letter-spacing:.24em; text-transform:uppercase; color:#988676; }
.hp-num{ font-family:var(--font-display); font-weight:600; font-size:13px; color:#e8d7bf; font-variant-numeric:tabular-nums; }
.hp-num b{ font-size:17px; font-weight:700; color:var(--gold-hi); }
.hp-num i{ opacity:.45; margin:0 3px; }
.plate-enemy .hp-num b{ color:#ecd9ff; }

.gear-row, .enemy-chips{ display:flex; flex-wrap:wrap; gap:6px; margin-top:10px; min-height:26px; }
.chip{
  display:inline-flex; align-items:center; gap:6px; padding:4px 9px 4px 7px; line-height:1.1;
  background:rgba(255,244,225,.035); border:1px solid rgba(212,173,99,.16); border-radius:2px; min-width:0;
}
.chip > svg{ width:14px; height:14px; color:var(--gold); opacity:.92; flex:none; }
.chip > span{ display:flex; align-items:baseline; gap:6px; min-width:0; }
.chip b{ font-family:var(--font-display); font-weight:600; font-size:11px; letter-spacing:.05em; color:#eadcc6; white-space:nowrap; }
.chip em{ font-family:var(--font-display); font-weight:700; font-size:10px; letter-spacing:.07em; color:var(--gold-hi); white-space:nowrap; }
.chip.crit em{ color:#ffb07a; }
.echip{
  display:inline-flex; align-items:center; gap:6px; padding:4px 9px; line-height:1.15;
  background:rgba(255,244,225,.04); border:1px solid rgba(212,173,99,.16); border-radius:2px;
  font-family:var(--font-display); font-weight:600; font-size:10.5px; letter-spacing:.07em; color:#cfc0b4; white-space:nowrap;
}
.echip svg{ width:13px; height:13px; color:var(--gold); flex:none; }
.echip b{ color:#f4e3c8; font-weight:700; }
.echip.reward svg{ color:var(--gold-hi); }
.echip.reward b{ color:var(--gold-hi); }
.echip.strong{
  color:#ffd2bd; border-color:rgba(255,110,70,.6);
  background:linear-gradient(180deg, rgba(120,26,22,.72), rgba(50,12,14,.82));
  box-shadow:0 0 20px -6px rgba(255,90,50,.7); animation:strongPulse 1.25s ease-in-out infinite;
}
.echip.strong svg{ color:#ff9a5c; }
.echip.strong b{ color:#fff0de; }
.echip.bosscrown{ border-color:rgba(255,140,90,.3); color:#d9b6a8; }

/* ------------------------------------------------------------- ART STAGES -- */
.art-stage{ position:relative; flex:1 1 auto; min-height:0; width:100%; display:flex; align-items:flex-end; justify-content:center; }
.art-svg{ position:absolute; inset:0; z-index:2; pointer-events:none; transition:opacity .55s ease, transform .55s ease, filter .65s ease; }
.art-svg svg{ position:absolute; left:50%; bottom:0; width:100%; height:calc(var(--size, 1) * 100%); transform:translateX(-50%); overflow:visible; filter:drop-shadow(0 22px 22px rgba(0,0,0,.55)); }
.hero-stage .art-svg svg{ animation:idleFloat 6.2s ease-in-out infinite; }
.enemy-stage .art-svg svg{ animation:idleFloat 5.4s ease-in-out infinite; }
.fighter.enemy.boss .art-svg svg{ animation-duration:7.2s; }
.art-aura{
  position:absolute; left:50%; bottom:3%; width:min(86%, 460px); aspect-ratio:1.25; transform:translateX(-50%); z-index:1;
  background:radial-gradient(closest-side, var(--glow, #ff8a3a), transparent 72%);
  opacity:.2; filter:blur(16px); animation:auraPulse 4.4s ease-in-out infinite; pointer-events:none;
}
.hero-stage .art-aura{ --glow:#ff7a3a; width:min(78%, 380px); opacity:.24; }
.aura-ring{
  position:absolute; left:50%; bottom:2.6%; width:min(72%, 400px); height:8%; transform:translateX(-50%); z-index:1;
  border-radius:50%; border:1px solid var(--glow, #ff8a3a);
  box-shadow:0 0 24px -2px var(--glow, #ff8a3a), inset 0 0 20px -4px var(--glow, #ff8a3a);
  opacity:0; transition:opacity .6s ease; pointer-events:none;
}
.fighter.enemy.boss .aura-ring{ opacity:.5; animation:auraPulse 3.4s ease-in-out infinite; }

.fighter.enemy.enter .art-svg{ animation:enemyEnter .75s cubic-bezier(.2,.8,.25,1) both; }
.fighter.dead .art-svg{ opacity:.18 !important; filter:grayscale(1) brightness(.55) blur(1px); transition:opacity 1s ease .15s, filter 1s ease .15s, transform 1.1s ease .15s; }
.fighter.enemy.dead .art-svg{ transform:translate(14px, 16px) rotate(5deg) scale(.94); }
.fighter.hero.dead .art-svg{ transform:translateY(20px) rotate(-6deg) scale(.95); }
.fighter.dead .art-aura, .fighter.dead .aura-ring{ opacity:0 !important; animation:none !important; }
.fighter.dead .art-svg svg{ animation:none !important; }

.art-stage.lunge-r{ animation:lungeRight .42s cubic-bezier(.3,.7,.3,1); }
.art-stage.lunge-l{ animation:lungeLeft .42s cubic-bezier(.3,.7,.3,1); }
.art-stage.hit{ animation:hitShake .44s cubic-bezier(.36,.07,.19,.97); }
.art-stage.hit .art-svg{ animation:hitFlash .46s linear; }
.art-stage.guard .art-svg{ animation:guardPulse .65s ease; }
.art-stage.heal .art-svg{ animation:healGlow 1s ease; }
.art-stage.cast .art-svg{ animation:castLift .6s ease; }

.buff-badge{
  position:absolute; right:5%; top:12px; z-index:5; display:flex; align-items:center; gap:8px; padding:7px 12px 7px 9px;
  background:linear-gradient(180deg, rgba(84,30,12,.94), rgba(32,12,10,.95)); border:1px solid rgba(255,150,80,.65); border-radius:2px;
  box-shadow:0 0 28px -6px rgba(255,120,50,.8), inset 0 1px 0 rgba(255,220,170,.16);
  opacity:0; transform:translateY(-8px) scale(.94); transition:opacity .3s ease, transform .3s cubic-bezier(.2,.8,.2,1); pointer-events:none;
}
.buff-badge.show{ opacity:1; transform:none; animation:buffPulse 1.6s ease-in-out infinite; }
.buff-badge svg{ width:20px; height:20px; color:#ffd28a; filter:drop-shadow(0 0 6px rgba(255,140,60,.9)); }
.buff-badge span{ display:flex; flex-direction:column; line-height:1.15; }
.buff-badge b{ font-family:var(--font-display); font-size:10.5px; font-weight:700; letter-spacing:.13em; text-transform:uppercase; color:#ffe4ba; }
.buff-badge em{ font-family:var(--font-body); font-size:11.5px; color:#f8bd90; }

/* -------------------------------------------------------------------- FX -- */
.fx{ position:absolute; inset:0; z-index:26; pointer-events:none; overflow:hidden; }
.float{
  position:absolute; transform:translate(-50%,-50%); white-space:nowrap; pointer-events:none;
  font-family:var(--font-display); font-weight:900; line-height:1; letter-spacing:.01em;
  animation:floatUp 1.15s cubic-bezier(.15,.75,.3,1) both;
}
.float .num{ display:inline-block; }
.float.dmg-enemy{ font-size:clamp(32px, 3.6vw, 50px); color:#fff1d8; text-shadow:0 2px 0 #3a1a12, 0 0 22px rgba(255,150,80,.85), 0 4px 18px rgba(0,0,0,.8); }
.float.dmg-enemy.crit{ font-size:clamp(44px, 5vw, 70px); color:#ffe09a; text-shadow:0 3px 0 #4a130c, 0 0 34px rgba(255,120,40,1), 0 0 70px rgba(255,80,30,.6); animation:floatUpCrit 1.35s cubic-bezier(.15,.75,.3,1) both; }
.float.dmg-hero{ font-size:clamp(28px, 3vw, 42px); color:#ff9a8c; text-shadow:0 2px 0 #2a060a, 0 0 20px rgba(255,50,50,.8), 0 4px 16px rgba(0,0,0,.8); }
.float.dmg-zero{ font-size:clamp(24px, 2.4vw, 34px); color:#bfe0ff; text-shadow:0 2px 0 #0c1a2e, 0 0 20px rgba(110,180,255,.85); }
.float.heal{ font-size:clamp(28px, 3vw, 42px); color:#b8f0a4; text-shadow:0 2px 0 #0c2610, 0 0 22px rgba(120,240,120,.85); }
.float.coin{ font-size:clamp(20px, 2vw, 28px); color:var(--gold-hi); text-shadow:0 2px 0 #3a260c, 0 0 18px rgba(255,200,90,.8); letter-spacing:.04em; }
.float-tag{
  position:absolute; left:50%; top:-1.05em; transform:translateX(-50%); padding:3px 9px; white-space:nowrap;
  font-family:var(--font-display); font-weight:700; font-size:11px; letter-spacing:.24em; text-transform:uppercase;
  color:#2a1006; background:linear-gradient(180deg, #ffe3a6, #dba552); border-radius:2px; box-shadow:0 4px 12px rgba(0,0,0,.5);
  text-shadow:none;
}
.float-tag.x2{ color:#2b1204; background:linear-gradient(180deg, #ffd08a, #ff8a3c); }
.fx-slash{
  position:absolute; width:220px; height:220px; transform:translate(-50%,-50%) rotate(var(--rot, 0deg));
  background:radial-gradient(ellipse at center, transparent 52%, rgba(255,240,210,.95) 60%, rgba(255,150,70,.9) 66%, transparent 72%);
  clip-path:polygon(0 0, 100% 0, 100% 16%, 0 0, 0 100%, 100% 84%, 100% 100%, 0 100%);
  -webkit-mask-image:conic-gradient(from 200deg, transparent 0deg, #000 40deg, #000 100deg, transparent 140deg);
  mask-image:conic-gradient(from 200deg, transparent 0deg, #000 40deg, #000 100deg, transparent 140deg);
  opacity:0; animation:slashSweep .42s cubic-bezier(.2,.7,.2,1) both; filter:drop-shadow(0 0 14px rgba(255,160,80,.9));
}
.fx-slash.crit{ background:radial-gradient(ellipse at center, transparent 50%, rgba(255,250,225,1) 59%, rgba(255,190,90,.95) 68%, transparent 74%); width:280px; height:280px; }
.fx-burst{ position:absolute; width:160px; height:160px; transform:translate(-50%,-50%); border-radius:50%; background:radial-gradient(circle, rgba(255,236,200,.95) 0%, rgba(255,140,70,.7) 35%, transparent 68%); animation:burstOut .5s ease-out both; }
.fx-ring{ position:absolute; width:150px; height:150px; transform:translate(-50%,-50%); border-radius:50%; border:2px solid rgba(255,214,150,.95); box-shadow:0 0 30px rgba(255,150,70,.8), inset 0 0 26px rgba(255,150,70,.5); animation:ringOut .8s cubic-bezier(.15,.7,.25,1) both; }
.fx-ring.r2{ border-color:rgba(160,200,255,.9); box-shadow:0 0 30px rgba(110,170,255,.8), inset 0 0 26px rgba(110,170,255,.5); animation-delay:.09s; width:190px; height:190px; }
.fx-ring.r3{ border-width:1px; width:230px; height:230px; animation-delay:.18s; opacity:.6; }
.fx-ring.r4{ border-color:rgba(255,200,255,.9); box-shadow:0 0 34px rgba(255,120,230,.8), inset 0 0 26px rgba(255,120,230,.5); animation-delay:.08s; width:190px; height:190px; }
.fx-shield{
  position:absolute; width:150px; height:170px; transform:translate(-50%,-50%);
  background:radial-gradient(ellipse at 50% 45%, rgba(150,200,255,.28), rgba(80,130,255,.12) 55%, transparent 72%);
  border:2px solid rgba(160,205,255,.85); border-radius:44% 44% 50% 50% / 38% 38% 62% 62%;
  box-shadow:0 0 30px rgba(100,160,255,.65), inset 0 0 30px rgba(100,160,255,.35);
  animation:shieldPop .7s cubic-bezier(.2,.8,.2,1) both;
}
.fx-pillar{
  position:absolute; width:110px; height:320px; transform:translate(-50%,-86%);
  background:linear-gradient(180deg, transparent 0%, rgba(170,255,160,.0) 8%, rgba(170,255,160,.55) 45%, rgba(255,240,170,.85) 90%, transparent 100%);
  filter:blur(6px); border-radius:50% 50% 20% 20%; opacity:.85; animation:pillarRise .95s ease-out both; pointer-events:none;
}
.fx-spark{ position:absolute; width:5px; height:5px; border-radius:50%; background:var(--c, #ffd28a); box-shadow:0 0 10px var(--c, #ffd28a); animation:sparkFly .8s ease-out both; pointer-events:none; }

.banner{
  position:absolute; left:50%; top:43%; z-index:32; width:100%; transform:translate(-50%,-50%);
  text-align:center; pointer-events:none; opacity:0; visibility:hidden;
}
.banner.show{ visibility:visible; animation:bannerIn 1.55s cubic-bezier(.2,.8,.2,1) both; }
.banner::before{
  content:''; position:absolute; left:0; right:0; top:50%; height:150px; transform:translateY(-50%); z-index:-1;
  background:radial-gradient(ellipse at 50% 50%, rgba(6,4,11,.92) 0%, rgba(6,4,11,.62) 42%, transparent 72%);
}
.banner .bn-inner{ display:flex; flex-direction:column; align-items:center; gap:6px; }
.bn-kicker{ display:inline-flex; align-items:center; gap:12px; font-family:var(--font-display); font-weight:600; font-size:11px; letter-spacing:.42em; text-transform:uppercase; color:#ffb27a; text-shadow:0 1px 10px rgba(0,0,0,.9); }
.bn-kicker::before, .bn-kicker::after{ content:''; width:44px; height:1px; background:linear-gradient(90deg, transparent, rgba(255,170,110,.8)); }
.bn-kicker::after{ background:linear-gradient(90deg, rgba(255,170,110,.8), transparent); }
.bn-title{
  font-family:var(--font-deco); font-weight:700; font-size:clamp(38px, 5.2vw, 70px); line-height:1.02; letter-spacing:.02em; text-transform:uppercase;
  background:linear-gradient(180deg, #fff6e0 0%, #f6d595 38%, #d18f47 72%, #8e5626 100%);
  -webkit-background-clip:text; background-clip:text; color:transparent;
  filter:drop-shadow(0 3px 0 rgba(0,0,0,.6)) drop-shadow(0 0 34px rgba(255,130,60,.45));
}
.bn-sub{ font-size:15px; color:#dcc8b6; font-style:italic; text-shadow:0 1px 8px rgba(0,0,0,.9); }
.banner.fail .bn-title{ background:linear-gradient(180deg, #ffe4d8 0%, #ff8f78 42%, #c22a36 78%, #6e1019 100%); -webkit-background-clip:text; background-clip:text; filter:drop-shadow(0 3px 0 rgba(0,0,0,.6)) drop-shadow(0 0 34px rgba(255,50,50,.5)); }
.banner.fail .bn-kicker{ color:#ff8f80; }
.banner.fail .bn-kicker::before{ background:linear-gradient(90deg, transparent, rgba(255,130,110,.8)); }
.banner.fail .bn-kicker::after{ background:linear-gradient(90deg, rgba(255,130,110,.8), transparent); }
.banner.stage .bn-title{ background:linear-gradient(180deg, #fff8e6 0%, #ffe1a0 35%, #f0a24c 70%, #a55a22 100%); -webkit-background-clip:text; background-clip:text; }

.callout{
  position:absolute; left:50%; top:34%; z-index:31; transform:translate(-50%,-50%); text-align:center; pointer-events:none; opacity:0; visibility:hidden; white-space:nowrap;
}
.callout.show{ visibility:visible; animation:calloutIn 1.35s cubic-bezier(.2,.8,.2,1) both; }
.callout b{
  display:block; font-family:var(--font-deco); font-weight:700; font-size:clamp(28px, 3.8vw, 50px); line-height:1; letter-spacing:.03em; text-transform:uppercase;
  background:linear-gradient(180deg, #fffbe9 0%, #ffe1a0 40%, #ff9a4a 76%, #c2541e 100%);
  -webkit-background-clip:text; background-clip:text; color:transparent;
  filter:drop-shadow(0 3px 0 rgba(0,0,0,.65)) drop-shadow(0 0 26px rgba(255,150,70,.75));
}
.callout span{ display:inline-block; margin-top:8px; padding:4px 13px; font-family:var(--font-display); font-weight:600; font-size:11px; letter-spacing:.22em; text-transform:uppercase; color:#ffe6c2; background:rgba(20,10,10,.72); border:1px solid rgba(255,160,90,.45); border-radius:2px; }
.callout.crit b{ background:linear-gradient(180deg, #fffdf2 0%, #ffe9a8 36%, #ffb047 74%, #d24e1e 100%); -webkit-background-clip:text; background-clip:text; }
.callout.crit span{ color:#fff0cf; border-color:rgba(255,200,110,.55); }

.turn-hint{
  position:absolute; left:50%; bottom:7px; z-index:6; transform:translateX(-50%);
  font-family:var(--font-display); font-weight:600; font-size:9.5px; letter-spacing:.26em; text-transform:uppercase; color:rgba(226,198,155,.6);
  white-space:nowrap; pointer-events:none; opacity:0; transition:opacity .35s ease; text-shadow:0 1px 8px rgba(0,0,0,.9);
}
.turn-hint.show{ opacity:1; }
.turn-hint b{ color:var(--gold-hi); font-weight:700; }

.hurt-vignette, .gold-vignette{ position:absolute; inset:0; z-index:25; pointer-events:none; opacity:0; }
.hurt-vignette{ background:radial-gradient(ellipse at center, transparent 40%, rgba(196,22,34,.55) 100%); }
.hurt-vignette.show{ animation:hurtFade .6s ease both; }
.gold-vignette{ background:radial-gradient(ellipse at center, transparent 46%, rgba(255,196,96,.34) 100%); }
.gold-vignette.show{ animation:goldFade 1s ease both; }
/* ------------------------------------------------------------------ DOCK -- */
.dock{
  position:relative; z-index:15; flex:none; display:grid; grid-template-columns:minmax(0, 1fr) auto; align-items:stretch; gap:22px;
  padding:12px clamp(14px, 2vw, 30px) 16px;
  background:linear-gradient(180deg, rgba(6,4,11,.45) 0%, rgba(6,4,11,.9) 36%, #050409 100%);
}
.dock::before{
  content:''; position:absolute; left:0; right:0; top:0; height:1px;
  background:linear-gradient(90deg, transparent, rgba(212,173,99,.42) 20%, rgba(212,173,99,.14) 50%, rgba(212,173,99,.42) 80%, transparent);
}
.log-panel{
  display:flex; flex-direction:column; min-width:0; height:140px; padding:9px 14px 6px;
  background:linear-gradient(180deg, rgba(15,10,22,.72), rgba(7,5,12,.78));
  border:1px solid rgba(212,173,99,.16); border-radius:2px;
  box-shadow:inset 0 1px 0 rgba(255,230,190,.04);
}
.log-head{ display:flex; align-items:center; gap:10px; margin-bottom:5px; flex:none; }
.lh-title{ font-family:var(--font-display); font-weight:700; font-size:10px; letter-spacing:.28em; text-transform:uppercase; color:var(--gold); white-space:nowrap; }
.lh-line{ flex:1; height:1px; background:linear-gradient(90deg, rgba(212,173,99,.35), transparent); }
.log-head small{ font-family:var(--font-display); font-weight:500; font-size:8.5px; letter-spacing:.22em; text-transform:uppercase; color:#7c6b72; white-space:nowrap; }
.log{
  flex:1 1 auto; min-height:0; overflow-y:auto; padding-right:8px; font-size:13.5px; line-height:1.55;
  scrollbar-width:thin; scrollbar-color:rgba(212,173,99,.35) transparent;
  -webkit-mask-image:linear-gradient(180deg, transparent 0, #000 12px, #000 100%); mask-image:linear-gradient(180deg, transparent 0, #000 12px, #000 100%);
}
.log::-webkit-scrollbar{ width:5px; }
.log::-webkit-scrollbar-thumb{ background:rgba(212,173,99,.3); border-radius:4px; }
.log::-webkit-scrollbar-track{ background:transparent; }
.log-line{ padding:1px 0; color:#cdbcae; animation:logIn .32s ease both; overflow-wrap:anywhere; }
.log-line b{ color:#fff0d6; font-weight:600; }
.log-line .gold{ color:var(--gold-hi); font-weight:600; }
.log-line .crit{ color:#ffd08a; font-weight:700; letter-spacing:.03em; }
.log-line .bad{ color:#ff9d8a; font-weight:600; }
.log-line.good{ color:#ecd3a4; }
.log-line.bad{ color:#e69c93; }
.log-line.bad b{ color:#ffc9b8; }
.log-line.crit{ color:#ffd196; }
.log-line.heal{ color:#a9d6a0; }
.log-line.heal b{ color:#c9f2bd; }
.log-line.boss{ color:#efc0d0; }
.log-line.buy{ color:#e6cf9f; }
.log-line.dim{ color:#8c7d84; font-style:italic; }
.log-round{
  display:flex; align-items:center; gap:8px; margin:7px 0 3px;
  font-family:var(--font-display); font-weight:600; font-size:9.5px; letter-spacing:.26em; text-transform:uppercase; color:#a08a6a;
  animation:logIn .32s ease both;
}
.log-round::before, .log-round::after{ content:''; height:1px; flex:1; background:linear-gradient(90deg, transparent, rgba(212,173,99,.32)); }
.log-round::after{ background:linear-gradient(90deg, rgba(212,173,99,.32), transparent); }

.actions{ display:flex; align-items:stretch; gap:10px; }
.act{
  --act-glow:rgba(255,140,70,.55);
  position:relative; display:flex; align-items:center; gap:12px; min-width:180px; padding:13px 16px 13px 13px; text-align:left; overflow:hidden;
  border:1px solid rgba(212,173,99,.32); border-radius:2px;
  background:linear-gradient(180deg, rgba(36,25,42,.92), rgba(14,10,20,.95));
  box-shadow:0 10px 26px -12px #000, inset 0 1px 0 rgba(255,230,190,.1);
  transition:transform .18s ease, border-color .2s ease, box-shadow .25s ease, filter .2s ease, opacity .2s ease;
}
.act::before{
  content:''; position:absolute; inset:0; pointer-events:none;
  background:linear-gradient(115deg, transparent 30%, rgba(255,240,210,.15) 46%, transparent 60%);
  transform:translateX(-130%); transition:transform .65s ease;
}
.act:hover:not(:disabled)::before{ transform:translateX(130%); }
.act:hover:not(:disabled){
  transform:translateY(-2px); border-color:rgba(246,220,165,.72);
  box-shadow:0 16px 32px -14px #000, 0 0 28px -8px var(--act-glow), inset 0 1px 0 rgba(255,230,190,.16);
}
.act:active:not(:disabled){ transform:translateY(0) scale(.985); }
.act:disabled{ cursor:not-allowed; filter:saturate(.35) brightness(.62); opacity:.72; }
.act-ico{
  flex:none; width:48px; height:48px; display:grid; place-items:center; border:1px solid rgba(212,173,99,.35); border-radius:2px;
  background:radial-gradient(circle at 35% 30%, rgba(255,255,255,.1), rgba(0,0,0,.38));
  color:var(--gold-hi); box-shadow:inset 0 0 18px -6px var(--act-glow);
  transition:transform .2s ease;
}
.act:hover:not(:disabled) .act-ico{ transform:scale(1.06) rotate(-3deg); }
.act-ico svg{ width:26px; height:26px; filter:drop-shadow(0 0 6px var(--act-glow)); }
.act-body{ display:flex; flex-direction:column; gap:3px; min-width:0; }
.act-label{ font-family:var(--font-deco); font-weight:700; font-size:18px; line-height:1.05; letter-spacing:.02em; color:#fff1da; text-shadow:0 1px 0 #000; white-space:nowrap; }
.act-sub{ font-family:var(--font-display); font-weight:500; font-size:10.5px; letter-spacing:.07em; color:#b7a390; white-space:nowrap; }
.act-sub b{ color:var(--gold-hi); font-weight:700; }
.act-sub .hot{ color:#ffb26e; font-weight:700; letter-spacing:.05em; }
.act-sub .off{ color:#8f7f7c; }
.act kbd{
  position:absolute; top:8px; right:9px; min-width:19px; height:19px; padding:0 5px; display:grid; place-items:center;
  font-family:var(--font-display); font-weight:700; font-size:10px; color:#d9c5a4;
  background:rgba(8,6,12,.82); border:1px solid rgba(212,173,99,.32); border-radius:2px;
}
.act-atk{
  --act-glow:rgba(255,120,60,.65);
  border-color:rgba(226,120,72,.52);
  background:linear-gradient(180deg, rgba(78,25,26,.92), rgba(24,10,14,.96));
}
.act-atk .act-ico{ color:#ffdcb0; border-color:rgba(255,150,90,.5); background:radial-gradient(circle at 35% 30%, rgba(255,160,90,.3), rgba(30,8,8,.55)); }
.act-atk:hover:not(:disabled){ border-color:rgba(255,188,130,.9); }
.act-block{
  --act-glow:rgba(120,150,255,.6);
  border-color:rgba(140,150,220,.38);
  background:linear-gradient(180deg, rgba(26,29,60,.92), rgba(10,11,24,.96));
}
.act-block .act-ico{ color:#c9d5ff; border-color:rgba(150,170,240,.45); background:radial-gradient(circle at 35% 30%, rgba(130,160,255,.26), rgba(8,10,26,.55)); }
.act-block:hover:not(:disabled){ border-color:rgba(180,200,255,.85); }
.act-potion{
  --act-glow:rgba(120,220,130,.5);
  border-color:rgba(130,200,140,.34);
  background:linear-gradient(180deg, rgba(22,46,32,.92), rgba(8,16,12,.96));
}
.act-potion .act-ico{ color:#cdf1ba; border-color:rgba(150,220,150,.42); background:radial-gradient(circle at 35% 30%, rgba(140,230,150,.24), rgba(6,14,10,.55)); }
.act-potion:hover:not(:disabled){ border-color:rgba(190,240,170,.85); }
.act-start{
  --act-glow:rgba(255,130,60,.7); min-width:280px; padding:15px 24px 15px 15px;
  border-color:rgba(242,184,112,.65); background:linear-gradient(180deg, rgba(110,34,26,.95), rgba(36,12,14,.97));
}
.act-start .act-ico{ width:54px; height:54px; color:#ffe2b4; border-color:rgba(255,180,110,.6); background:radial-gradient(circle at 35% 30%, rgba(255,150,80,.34), rgba(34,8,8,.6)); }
.act-start .act-ico svg{ width:28px; height:28px; }
.act-start .act-label{ font-size:22px; }
.act-start .act-sub{ font-size:11px; color:#e2bda2; }
.act-start .act-sub b{ color:#fff2dc; }
.act-start:not(:disabled){ animation:startPulse 2.8s ease-in-out infinite; }
.act-start:hover:not(:disabled){ animation:none; }
.act-start kbd{ top:auto; bottom:9px; right:11px; }

.dock-idle{
  display:flex; align-items:center; justify-content:center; gap:10px; min-width:340px; padding:0 22px;
  border:1px dashed rgba(212,173,99,.24); border-radius:2px; color:#a8957f;
  font-family:var(--font-display); font-weight:600; font-size:11px; letter-spacing:.2em; text-transform:uppercase; white-space:nowrap;
}
.dock-idle svg{ width:18px; height:18px; color:#c9a56a; opacity:.8; }
.dock-idle .dots::after{ content:''; display:inline-block; width:1.4em; text-align:left; animation:dots 1.3s steps(4) infinite; }
/* ------------------------------------------------------------------ TOKO -- */
.modal.shop{ padding:24px 26px 22px; }
.shop-head{ display:flex; align-items:flex-end; justify-content:space-between; gap:14px 18px; flex-wrap:wrap; }
.shop-head .m-title{ font-size:clamp(24px, 2.8vw, 32px); }
.shop-head .m-lead{ margin-top:7px; font-size:14px; }
.shop-balance{ display:flex; align-items:center; gap:10px; padding-bottom:4px; }
.shop-balance .coin-pill{ height:38px; font-size:16px; }
.shop-balance .coin-pill b{ font-size:18px; }
.modal.shop .m-orn{ margin:14px 0 10px; }
.shop-body{ display:flex; flex-direction:column; }
.shop-section h3{
  display:flex; align-items:center; gap:9px; margin:14px 0 9px;
  font-family:var(--font-display); font-weight:700; font-size:11px; letter-spacing:.26em; text-transform:uppercase; color:#c9a56a;
}
.shop-section h3 svg{ width:15px; height:15px; color:var(--gold); }
.shop-section h3 small{ font-weight:500; font-size:9px; letter-spacing:.16em; color:#86757a; text-transform:none; font-family:var(--font-body); font-style:italic; margin-left:2px; }
.shop-section h3::after{ content:''; flex:1; height:1px; background:linear-gradient(90deg, rgba(212,173,99,.35), transparent); }

.shop-grid{ display:grid; grid-template-columns:repeat(3, minmax(0, 1fr)); gap:11px; }
.shop-card{
  position:relative; display:flex; flex-direction:column; gap:6px; text-align:left; padding:12px 13px 11px; min-height:146px; overflow:hidden;
  background:linear-gradient(180deg, rgba(34,24,46,.86), rgba(12,9,19,.92));
  border:1px solid rgba(212,173,99,.24); border-radius:2px;
  transition:transform .18s ease, border-color .2s ease, box-shadow .25s ease, opacity .25s ease, filter .25s ease;
}
.shop-card:not(:disabled):hover{
  transform:translateY(-3px); border-color:rgba(246,220,165,.8);
  box-shadow:0 18px 32px -16px #000, 0 0 28px -8px rgba(255,170,90,.5);
}
.shop-card:active:not(:disabled){ transform:translateY(-1px) scale(.99); }
.shop-card:disabled{ cursor:not-allowed; }
.shop-card.locked, .shop-card.outclassed{ opacity:.52; filter:saturate(.45); }
.shop-card.poor{ opacity:.82; }
.shop-card.equipped{ opacity:1; filter:none; border-color:rgba(212,173,99,.65); background:linear-gradient(180deg, rgba(54,38,30,.82), rgba(16,11,15,.93)); }
.shop-card.equipped::after{ content:''; position:absolute; inset:0; pointer-events:none; border:1px solid rgba(246,220,165,.28); box-shadow:inset 0 0 28px -10px rgba(255,190,100,.55); }
.sc-top{ display:flex; align-items:center; gap:10px; min-width:0; }
.sc-ico{
  flex:none; width:42px; height:42px; display:grid; place-items:center; color:var(--gold-hi);
  border:1px solid rgba(212,173,99,.3); border-radius:2px;
  background:radial-gradient(circle at 35% 30%, rgba(255,235,200,.1), rgba(0,0,0,.34));
}
.sc-ico svg{ width:24px; height:24px; filter:drop-shadow(0 0 6px rgba(255,180,100,.3)); }
.sc-titles{ min-width:0; }
.sc-name{ display:block; font-family:var(--font-display); font-weight:700; font-size:14.5px; letter-spacing:.04em; line-height:1.15; color:#f6ead8; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.sc-tier{ display:block; margin-top:3px; font-family:var(--font-display); font-weight:500; font-size:8.5px; letter-spacing:.2em; text-transform:uppercase; color:#9a8778; white-space:nowrap; }
.sc-stats{ display:flex; flex-wrap:wrap; gap:4px 12px; margin-top:2px; font-family:var(--font-display); font-weight:600; font-size:11.5px; letter-spacing:.05em; color:#d8c6b1; }
.sc-stats b{ color:var(--gold-hi); font-weight:700; }
.sc-stats .up{ color:#a4e3a2; font-weight:700; }
.sc-stats .down{ color:#e08f84; }
.sc-foot{ margin-top:auto; padding-top:9px; display:flex; align-items:center; justify-content:space-between; gap:8px; border-top:1px solid rgba(212,173,99,.14); }
.sc-price{ display:inline-flex; align-items:center; gap:5px; font-family:var(--font-display); font-weight:700; font-size:14px; color:var(--gold-hi); font-variant-numeric:tabular-nums; }
.sc-price svg{ width:15px; height:15px; color:var(--gold); }
.sc-price.strike{ color:#8f7e82; text-decoration:line-through; text-decoration-color:rgba(255,120,100,.6); }
.shop-card.poor .sc-price{ color:#ffa08c; }
.shop-card.poor .sc-price svg{ color:#ff9a84; }
.sc-state{
  display:inline-flex; align-items:center; gap:4px; padding:4px 8px; white-space:nowrap;
  font-family:var(--font-display); font-weight:700; font-size:9.5px; letter-spacing:.15em; text-transform:uppercase;
  color:#e9d5b3; background:rgba(255,235,200,.04); border:1px solid rgba(212,173,99,.25); border-radius:2px;
}
.sc-state svg{ width:10px; height:10px; }
.shop-card:not(:disabled) .sc-state{ color:#2a1408; background:linear-gradient(180deg, #f3d391, #c9964d); border-color:rgba(255,236,190,.7); text-shadow:0 1px 0 rgba(255,236,196,.35); }
.shop-card.poor .sc-state{ color:#ffb5a2; background:rgba(120,30,30,.28); border-color:rgba(255,120,100,.38); text-shadow:none; }
.shop-card.equipped .sc-state{ color:#ffe9c2; background:rgba(255,200,120,.1); border-color:rgba(212,173,99,.45); }
.shop-card.equipped .sc-state svg{ color:var(--gold-hi); }
.shop-card.bought::before{
  content:''; position:absolute; inset:0; z-index:2; pointer-events:none;
  background:radial-gradient(circle at 50% 42%, rgba(255,232,176,.7), transparent 68%); animation:cardFlash .65s ease-out both;
}
.shop-card.bought{ animation:cardPop .45s ease; }

.potion-row{
  display:flex; align-items:center; gap:13px; width:100%; text-align:left; padding:11px 13px; overflow:hidden; position:relative;
  background:linear-gradient(90deg, rgba(30,46,32,.6), rgba(12,17,14,.86)); border:1px solid rgba(140,200,150,.26); border-radius:2px;
  transition:transform .18s ease, border-color .2s ease, box-shadow .25s ease, opacity .25s ease, filter .25s ease;
}
.potion-row:not(:disabled):hover{ transform:translateY(-2px); border-color:rgba(190,240,170,.75); box-shadow:0 16px 30px -16px #000, 0 0 26px -8px rgba(130,230,140,.5); }
.potion-row:disabled{ cursor:not-allowed; }
.potion-row.full{ opacity:.86; border-color:rgba(212,173,99,.5); background:linear-gradient(90deg, rgba(48,38,24,.6), rgba(14,12,10,.88)); }
.potion-row.poor{ opacity:.82; }
.potion-row .sc-ico{ color:#cdf1ba; border-color:rgba(150,220,150,.34); background:radial-gradient(circle at 35% 30%, rgba(140,230,150,.2), rgba(6,14,10,.5)); }
.potion-row.full .sc-ico{ color:var(--gold-hi); border-color:rgba(212,173,99,.4); background:radial-gradient(circle at 35% 30%, rgba(255,225,170,.16), rgba(14,10,8,.5)); }
.pr-body{ flex:1 1 auto; min-width:0; }
.pr-title{ display:flex; align-items:center; gap:10px 12px; flex-wrap:wrap; }
.pr-title .sc-name{ display:inline; }
.pr-desc{ margin-top:2px; font-size:12.5px; color:#a7b7a3; }
.potion-row.full .pr-desc{ color:#b3a48f; }
.pips-mini{ display:inline-flex; gap:5px; align-items:center; }
.pips-mini i{ width:8px; height:8px; transform:rotate(45deg); border:1px solid rgba(160,220,160,.42); background:rgba(0,0,0,.32); }
.pips-mini i.on{ background:linear-gradient(135deg, #e8f8b8, #7fc47a); border-color:#dff5c8; box-shadow:0 0 8px rgba(140,230,140,.55); }
.potion-row.full .pips-mini i.on{ background:linear-gradient(135deg, #f6e0aa, #c9964d); border-color:#f6e0aa; box-shadow:0 0 8px rgba(243,220,164,.5); }
.potion-row .sc-foot{ flex:none; margin-top:0; padding-top:0; border-top:0; flex-direction:column; align-items:flex-end; gap:5px; }
.shop-foot{ display:flex; align-items:center; justify-content:space-between; gap:12px; flex-wrap:wrap; margin-top:16px; padding-top:14px; border-top:1px solid rgba(212,173,99,.14); }
.shop-foot .hint{ font-size:12.5px; color:#8f7e82; font-style:italic; }
.shop-foot .hint b{ color:#cdb590; font-style:normal; font-weight:600; }
.shop-foot .m-actions{ margin-top:0; display:flex; gap:10px; }
.shop-foot .m-actions .btn{ min-width:150px; }

/* ---------------------------------------------------------------- ATURAN -- */
.rule-list{ display:grid; gap:9px; }
.rule-item{ display:flex; gap:13px; align-items:flex-start; padding:11px 13px; background:rgba(255,240,215,.03); border:1px solid rgba(212,173,99,.14); border-radius:2px; }
.rule-ico{
  flex:none; width:38px; height:38px; display:grid; place-items:center; color:var(--gold-hi);
  border:1px solid rgba(212,173,99,.3); border-radius:2px; background:radial-gradient(circle at 35% 30%, rgba(255,235,200,.09), rgba(0,0,0,.32));
}
.rule-ico svg{ width:20px; height:20px; }
.rule-item h4{ margin:1px 0 3px; font-family:var(--font-display); font-weight:700; font-size:12px; letter-spacing:.14em; text-transform:uppercase; color:#f3dfc0; }
.rule-item p{ font-size:13.5px; line-height:1.56; color:#c2b2a6; }
.rule-item p b{ color:#f4e2c6; font-weight:600; }
.rule-item p .gold{ color:var(--gold-hi); font-weight:600; }
.rule-item p .bad{ color:#ffa08a; font-weight:600; }
.rule-item p .good{ color:#a9e0a2; font-weight:600; }
.rule-stages{ display:grid; grid-template-columns:repeat(3, minmax(0, 1fr)); gap:8px; margin-top:4px; }
.rule-stage{ padding:9px 11px; background:rgba(255,240,215,.03); border:1px solid rgba(212,173,99,.14); border-radius:2px; text-align:center; }
.rule-stage span{ display:block; font-family:var(--font-display); font-weight:600; font-size:8.5px; letter-spacing:.22em; text-transform:uppercase; color:#a48f70; }
.rule-stage b{ display:block; margin-top:3px; font-family:var(--font-display); font-weight:700; font-size:12px; color:#f3dfc0; letter-spacing:.03em; }
.rule-stage em{ display:block; margin-top:2px; font-size:11.5px; color:#b48d8d; }

/* ----------------------------------------------------------- PERPISAHAN -- */
.kv-grid{ display:grid; grid-template-columns:repeat(2, minmax(0, 1fr)); gap:8px 10px; margin:4px 0 16px; }
.kv{ display:flex; align-items:baseline; justify-content:space-between; gap:10px; padding:8px 11px; background:rgba(255,240,215,.03); border:1px solid rgba(212,173,99,.14); border-radius:2px; font-size:13px; min-width:0; }
.kv span{ font-family:var(--font-display); font-weight:600; font-size:9px; letter-spacing:.2em; text-transform:uppercase; color:#968476; white-space:nowrap; }
.kv b{ font-family:var(--font-display); font-weight:700; font-size:12.5px; color:var(--gold-hi); text-align:right; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.kv b.green{ color:#bfe6a8; }

/* -------------------------------------------------------- NAMA PEMAIN -- */
.modal.namepick{ width:min(520px, 100%); }
.name-form{ margin-top:4px; }
.name-label{
  display:block; margin-bottom:7px;
  font-family:var(--font-display); font-weight:600; font-size:9.5px; letter-spacing:.24em; text-transform:uppercase; color:#b08d63;
}
.name-input{
  display:block; width:100%; height:54px; padding:0 16px;
  font-family:var(--font-display); font-weight:700; font-size:21px; letter-spacing:.03em; color:#f8eedc;
  background:#0a0711; border:1px solid rgba(212,173,99,.4); border-radius:2px;
  box-shadow:inset 0 2px 8px rgba(0,0,0,.75);
  outline:none; transition:border-color .2s ease, box-shadow .2s ease;
}
.name-input::placeholder{ color:#6f6172; font-weight:500; opacity:1; }
.name-input:focus{
  border-color:rgba(246,220,165,.85);
  box-shadow:inset 0 2px 8px rgba(0,0,0,.75), 0 0 22px -6px rgba(255,150,70,.65);
}
.name-hint{ margin-top:8px; font-size:12px; line-height:1.45; color:#93837c; }
.name-hint b{ color:#d9bd8e; font-weight:600; }
.modal.namepick .m-actions{ grid-template-columns:1fr; }
.modal.namepick .m-actions .btn-primary{ grid-column:auto; }
.modal.namepick .m-actions .btn{ width:100%; }
/* ------------------------------------------------------------- KEYFRAMES -- */
@keyframes fadeIn{ from{ opacity:0; } to{ opacity:1; } }
@keyframes modalIn{ from{ opacity:0; transform:translateY(20px) scale(.96); } to{ opacity:1; transform:none; } }
@keyframes toastIn{ from{ opacity:0; transform:translateY(-12px) scale(.95); } to{ opacity:1; transform:none; } }
@keyframes toastOut{ to{ opacity:0; transform:translateY(-10px) scale(.96); } }
@keyframes fogDriftA{ from{ transform:translateX(-6%); } to{ transform:translateX(6%); } }
@keyframes fogDriftB{ from{ transform:translateX(5%); } to{ transform:translateX(-6%); } }
@keyframes cloudDrift{ from{ transform:translateX(-42px); } to{ transform:translateX(48px); } }
@keyframes twinkle{ 0%,100%{ opacity:.12; } 50%{ opacity:.85; } }
@keyframes grain{
  0%{ transform:translate(0,0); } 20%{ transform:translate(-3%,2%); } 40%{ transform:translate(2%,-3%); }
  60%{ transform:translate(-2%,-2%); } 80%{ transform:translate(3%,3%); } 100%{ transform:translate(0,0); }
}
@keyframes pipGlow{
  0%,100%{ box-shadow:0 0 0 3px rgba(255,122,58,.14), 0 0 10px rgba(255,122,58,.6); }
  50%{ box-shadow:0 0 0 4px rgba(255,122,58,.22), 0 0 16px rgba(255,140,70,.95); }
}
@keyframes coinBump{
  0%{ transform:scale(1); } 32%{ transform:scale(1.14); border-color:rgba(255,228,160,.9); box-shadow:0 0 26px -4px rgba(255,200,100,.85), inset 0 1px 0 rgba(255,228,170,.2); } 100%{ transform:scale(1); }
}
@keyframes idleFloat{ 0%,100%{ transform:translateX(-50%) translateY(0); } 50%{ transform:translateX(-50%) translateY(-8px); } }
@keyframes enemyEnter{
  0%{ opacity:0; transform:translateX(70px) scale(.9); filter:blur(6px) brightness(.6); }
  60%{ opacity:1; } 100%{ opacity:1; transform:none; filter:none; }
}
@keyframes lungeRight{ 0%{ transform:translateX(0); } 32%{ transform:translateX(10%) translateY(-1.5%); } 60%{ transform:translateX(9%); } 100%{ transform:translateX(0); } }
@keyframes lungeLeft{ 0%{ transform:translateX(0); } 32%{ transform:translateX(-10%) translateY(-1.5%); } 60%{ transform:translateX(-9%); } 100%{ transform:translateX(0); } }
@keyframes hitShake{
  0%,100%{ transform:translateX(0) rotate(0); } 12%{ transform:translateX(-10px) rotate(-1.4deg); } 26%{ transform:translateX(9px) rotate(1.2deg); }
  42%{ transform:translateX(-7px) rotate(-.8deg); } 58%{ transform:translateX(6px) rotate(.6deg); } 76%{ transform:translateX(-3px); } 90%{ transform:translateX(2px); }
}
@keyframes hitFlash{
  0%,100%{ filter:none; } 12%{ filter:brightness(2.6) saturate(.35) drop-shadow(0 0 24px rgba(255,230,190,.95)); }
  42%{ filter:brightness(1.5); } 72%{ filter:brightness(1.06); }
}
@keyframes guardPulse{
  0%{ filter:none; transform:none; } 32%{ filter:brightness(1.45) drop-shadow(0 0 28px rgba(170,210,255,.95)); transform:translateX(-3%) scale(1.02); } 100%{ filter:none; transform:none; }
}
@keyframes healGlow{
  0%{ filter:none; } 36%{ filter:brightness(1.32) saturate(1.25) drop-shadow(0 0 28px rgba(160,255,160,.9)); } 100%{ filter:none; }
}
@keyframes castLift{ 0%{ transform:none; } 45%{ transform:translateY(-3%) scale(1.02); } 100%{ transform:none; } }
@keyframes auraPulse{ 0%,100%{ transform:translateX(-50%) scale(1); } 50%{ transform:translateX(-50%) scale(1.08); } }
@keyframes buffPulse{
  0%,100%{ box-shadow:0 0 24px -6px rgba(255,120,50,.75), inset 0 1px 0 rgba(255,220,170,.16); }
  50%{ box-shadow:0 0 38px -4px rgba(255,140,60,1), inset 0 1px 0 rgba(255,220,170,.28); }
}
@keyframes floatUp{
  0%{ opacity:0; transform:translate(-50%,-25%) scale(.65); } 13%{ opacity:1; transform:translate(-50%,-68%) scale(1.16); }
  28%{ transform:translate(-50%,-78%) scale(1); } 70%{ opacity:1; } 100%{ opacity:0; transform:translate(-50%,-195%) scale(.95); }
}
@keyframes floatUpCrit{
  0%{ opacity:0; transform:translate(-50%,-20%) scale(.35) rotate(-7deg); } 11%{ opacity:1; transform:translate(-50%,-74%) scale(1.4) rotate(-3deg); }
  24%{ transform:translate(-50%,-84%) scale(1) rotate(0); } 74%{ opacity:1; } 100%{ opacity:0; transform:translate(-50%,-190%) scale(1.06); }
}
@keyframes slashSweep{
  0%{ opacity:0; transform:translate(-50%,-50%) rotate(calc(var(--rot, 0deg) - 50deg)) scale(.55); }
  22%{ opacity:1; } 58%{ opacity:1; transform:translate(-50%,-50%) rotate(var(--rot, 0deg)) scale(1.12); }
  100%{ opacity:0; transform:translate(-50%,-50%) rotate(calc(var(--rot, 0deg) + 28deg)) scale(1.32); }
}
@keyframes burstOut{ 0%{ opacity:1; transform:translate(-50%,-50%) scale(.15); } 100%{ opacity:0; transform:translate(-50%,-50%) scale(1.7); } }
@keyframes ringOut{ 0%{ opacity:1; transform:translate(-50%,-50%) scale(.22); } 68%{ opacity:.85; } 100%{ opacity:0; transform:translate(-50%,-50%) scale(2.15); } }
@keyframes shieldPop{
  0%{ opacity:0; transform:translate(-50%,-50%) scale(.35); } 22%{ opacity:1; transform:translate(-50%,-50%) scale(1.12); }
  58%{ opacity:.92; transform:translate(-50%,-50%) scale(1); } 100%{ opacity:0; transform:translate(-50%,-56%) scale(1.16); }
}
@keyframes pillarRise{
  0%{ opacity:0; transform:translate(-50%,-64%) scaleY(.45); } 28%{ opacity:.95; } 100%{ opacity:0; transform:translate(-50%,-100%) scaleY(1.15); }
}
@keyframes sparkFly{ 0%{ opacity:1; transform:translate(0,0) scale(1); } 100%{ opacity:0; transform:translate(var(--dx, 0px), var(--dy, -70px)) scale(.25); } }
@keyframes bannerIn{
  0%{ opacity:0; transform:translate(-50%,-50%) scale(1.18); } 14%{ opacity:1; transform:translate(-50%,-50%) scale(1); }
  16%{ transform:translate(-50%,-50%) scale(1.02); } 24%{ transform:translate(-50%,-50%) scale(1); } 80%{ opacity:1; }
  100%{ opacity:0; transform:translate(-50%,-51%) scale(.985); }
}
@keyframes calloutIn{
  0%{ opacity:0; transform:translate(-50%,-50%) scale(.55); } 12%{ opacity:1; transform:translate(-50%,-50%) scale(1.14); }
  24%{ transform:translate(-50%,-50%) scale(1); } 78%{ opacity:1; transform:translate(-50%,-50%) scale(1); }
  100%{ opacity:0; transform:translate(-50%,-56%) scale(1.04); }
}
@keyframes hurtFade{ 0%{ opacity:0; } 16%{ opacity:1; } 100%{ opacity:0; } }
@keyframes goldFade{ 0%{ opacity:0; } 20%{ opacity:1; } 100%{ opacity:0; } }
@keyframes lowPulse{
  0%,100%{ box-shadow:0 0 0 rgba(255,80,60,0), inset 0 2px 6px rgba(0,0,0,.8); }
  50%{ box-shadow:0 0 16px rgba(255,80,60,.7), inset 0 2px 6px rgba(0,0,0,.8); }
}
@keyframes strongPulse{
  0%,100%{ box-shadow:0 0 14px -8px rgba(255,90,50,.55); } 50%{ box-shadow:0 0 26px -4px rgba(255,110,60,.95); }
}
@keyframes logIn{ from{ opacity:0; transform:translateY(5px); } to{ opacity:1; transform:none; } }
@keyframes startPulse{
  0%,100%{ box-shadow:0 10px 26px -12px #000, 0 0 26px -12px rgba(255,130,60,.55), inset 0 1px 0 rgba(255,230,190,.12); }
  50%{ box-shadow:0 12px 28px -12px #000, 0 0 44px -8px rgba(255,140,70,.9), inset 0 1px 0 rgba(255,230,190,.2); }
}
@keyframes dots{ 0%{ content:''; } 25%{ content:'.'; } 50%{ content:'..'; } 75%{ content:'...'; } }
@keyframes cardFlash{ 0%{ opacity:0; transform:scale(.4); } 30%{ opacity:1; } 100%{ opacity:0; transform:scale(1.5); } }
@keyframes cardPop{ 0%{ transform:scale(1); } 40%{ transform:scale(1.03); } 100%{ transform:scale(1); } }
@keyframes screenShake{ 0%,100%{ transform:translate(0,0); } 20%{ transform:translate(-5px,3px); } 40%{ transform:translate(4px,-3px); } 60%{ transform:translate(-3px,2px); } 80%{ transform:translate(2px,-1px); } }
#app.shake{ animation:screenShake .36s ease; }
/* ------------------------------------------------------------ RESPONSIF -- */
@media (max-width: 1300px){
  .round-seal{ display:none; }
}
@media (max-width: 1240px){
  .actions{ gap:8px; }
  .act{ min-width:162px; padding:12px 12px 12px 11px; gap:10px; }
  .act-ico{ width:44px; height:44px; }
  .act-ico svg{ width:23px; height:23px; }
  .act-label{ font-size:17px; }
  .act-sub{ font-size:9.5px; letter-spacing:.05em; }
  .act-start{ min-width:240px; }
  .dock{ gap:16px; }
}
@media (max-width: 1080px){
  .plate{ width:95%; padding:11px 13px 12px; }
  .chip{ padding:4px 7px 4px 6px; }
  .chip b{ font-size:10px; }
  .chip em{ font-size:9.5px; }
  .brand-sub{ letter-spacing:.22em; }
  .hud-btn{ padding:0 10px; }
  .act{ min-width:148px; }
  .act kbd{ top:6px; right:6px; }
  .act-ico{ width:40px; height:40px; }
  .act-ico svg{ width:21px; height:21px; }
  .log-panel{ height:132px; }
}

@media (max-width: 900px){
  .brand-sub{ display:none; }
  .stage-hud{ position:static; transform:none; margin:0 auto; }
  .proclaim{ left:50%; width:min(600px, 92%); }
  .art-svg svg{ width:132%; }
  .dock{ padding:10px 16px 12px; gap:12px; }
  .log-panel{ height:128px; }
  .act{ min-width:0; }
  .modal{ padding:22px 20px 20px; }
}

@media (max-width: 860px){
  .hud{ height:54px; padding:0 12px; gap:8px; }
  .brand{ gap:7px; }
  .crest{ width:30px; height:30px; }
  .brand-title{ font-size:15px; letter-spacing:.04em; }
  .brand-sub{ display:none; }
  .stage-hud{ gap:2px; min-width:0; }
  .stage-line{ gap:4px; }
  .stage-tier{ font-size:8px; letter-spacing:.12em; }
  .stage-tier i, .stage-dot{ display:none; }
  .stage-title{ font-size:11.5px; letter-spacing:.08em; max-width:42vw; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
  .round-track{ gap:9px; height:14px; padding:0 11px 0 0; }
  .pip-wrap{ width:8px; height:12px; }
  .pip{ width:6px; height:6px; }
  .pip-wrap.boss .pip{ width:7px; height:7px; }
  .pip-crown{ width:8px; height:8px; left:9px; top:0; }
  .hud-right{ gap:6px; }
  .hud-btn{ height:32px; padding:0 9px; }
  .hud-btn span{ display:none; }
  .hud-btn.icon-only{ width:32px; }
  .coin-pill{ height:32px; padding:0 10px 0 8px; gap:5px; }
  .coin-pill svg{ width:16px; height:16px; }
  .coin-pill b{ font-size:14px; }

  .proclaim{ top:44%; width:88%; }
  .pro-kicker{ font-size:9px; letter-spacing:.22em; gap:7px; }
  .pro-kicker::before, .pro-kicker::after{ width:16px; }
  .pro-title{ margin-top:10px; font-size:clamp(28px, 8.6vw, 46px); }
  .orn{ margin:12px auto 10px; gap:9px; }
  .orn i{ width:56px; }
  .orn svg{ width:15px; height:15px; }
  .pro-lore{ font-size:14px; line-height:1.6; }
  .pro-boss{ margin-top:13px; padding:6px 12px 6px 10px; gap:6px; font-size:9px; letter-spacing:.16em; }
  .pro-boss b{ font-size:11px; }
  .pro-boss svg{ width:14px; height:14px; }
  .pro-hint{ margin-top:12px; font-size:11.5px; padding:0 6px; }
  body[data-phase="ready"] .fighter.hero{ justify-content:flex-end; align-items:flex-start; opacity:.62; }
  body[data-phase="ready"] .fighter.hero .art-stage{ height:62%; }
  body[data-phase="ready"] .art-svg svg{ width:118%; }

  .fighter{ padding-top:8px; }
  .plate{ width:96%; padding:8px 9px 9px; }
  .plate::before, .plate::after{ width:10px; height:10px; left:-3px; top:-3px; }
  .plate::after{ left:auto; top:auto; right:-3px; bottom:-3px; }
  .eyebrow{ font-size:7.5px; letter-spacing:.13em; margin-bottom:2px; }
  .pname{ font-size:14px; letter-spacing:.02em; }
  .plate-sigil{ display:none; }
  .boss-tag{ font-size:8px; padding:3px 6px 3px 5px; gap:3px; letter-spacing:.09em; }
  .boss-tag svg{ width:10px; height:10px; }
  .hpbar{ height:12px; margin-top:6px; }
  .hpbar .ticks i{ width:1.5px; }
  .hp-meta{ margin-top:4px; }
  .hp-label{ display:none; }
  .hp-num{ font-size:10px; margin-left:auto; }
  .hp-num b{ font-size:13px; }
  .gear-row, .enemy-chips{ gap:4px; margin-top:6px; min-height:20px; }
  .chip{ padding:3px 5px 3px 4px; gap:4px; }
  .chip > svg{ width:11px; height:11px; }
  .chip > span{ flex-direction:column; align-items:flex-start; gap:1px; }
  .chip b{ font-size:8.5px; letter-spacing:.02em; max-width:76px; overflow:hidden; text-overflow:ellipsis; }
  .chip em{ font-size:8px; letter-spacing:.03em; }
  .chip.crit{ display:none; }
  .echip{ font-size:8.5px; padding:3px 5px; gap:4px; letter-spacing:.02em; }
  .echip svg{ width:10px; height:10px; }
  .echip.bosscrown{ display:none; }
  .art-svg svg{ width:185%; }
  .buff-badge{ top:4px; right:2%; padding:5px 8px 5px 6px; gap:5px; }
  .buff-badge svg{ width:15px; height:15px; }
  .buff-badge b{ font-size:8px; letter-spacing:.07em; }
  .buff-badge em{ font-size:9.5px; }
  .turn-hint{ display:none; }
  .arena-frame .c{ width:13px; height:13px; }
  .arena-frame .tl, .arena-frame .tr{ top:1px; }
  .arena-frame .tl, .arena-frame .bl{ left:6px; }
  .arena-frame .tr, .arena-frame .br{ right:6px; }
  .arena-frame .bl, .arena-frame .br{ bottom:5px; }

  .dock{ grid-template-columns:1fr; gap:7px; padding:8px 10px 10px; }
  .log-panel{ order:1; height:62px; padding:6px 10px 4px; }
  .log-head{ margin-bottom:2px; }
  .lh-title{ font-size:8.5px; letter-spacing:.22em; }
  .lh-line, .log-head small{ display:none; }
  .log{ font-size:12px; line-height:1.45; padding-right:4px; -webkit-mask-image:linear-gradient(180deg, transparent 0, #000 8px, #000 100%); mask-image:linear-gradient(180deg, transparent 0, #000 8px, #000 100%); }
  .log-round{ margin:3px 0 1px; font-size:8px; letter-spacing:.2em; }
  .actions{ order:2; gap:6px; }
  .act{ flex:1 1 0; min-width:0; flex-direction:column; align-items:center; justify-content:center; text-align:center; gap:5px; padding:8px 4px 7px; }
  .act kbd{ display:none; }
  .act-ico{ width:36px; height:36px; }
  .act-ico svg{ width:21px; height:21px; }
  .act-body{ align-items:center; gap:1px; }
  .act-label{ font-size:13.5px; }
  .act-sub{ font-size:8.5px; letter-spacing:.02em; white-space:normal; line-height:1.25; text-align:center; }
  .act-start{ flex-direction:row; justify-content:center; gap:12px; padding:11px 14px; min-height:64px; flex:1 1 100%; }
  .act-start .act-ico{ width:42px; height:42px; }
  .act-start .act-label{ font-size:19px; }
  .act-start .act-sub{ font-size:10px; white-space:nowrap; }
  .act-start kbd{ display:grid; position:static; margin-left:2px; }
  .dock-idle{ min-width:0; width:100%; min-height:64px; padding:0 12px; font-size:9.5px; letter-spacing:.12em; white-space:normal; text-align:center; }
  .dock-idle svg{ display:none; }

  .overlay{ padding:10px; }
  .modal{ padding:20px 16px 18px; width:100%; max-height:92dvh; }
  .modal.shop{ padding:18px 14px 14px; }
  .m-kicker{ font-size:9px; letter-spacing:.24em; }
  .m-title{ font-size:24px; }
  .m-lead{ font-size:14px; }
  .m-orn{ margin:12px 0 12px; }
  .m-emblem{ width:70px; height:70px; margin:0 auto 12px; }
  .m-emblem svg{ width:32px; height:32px; }
  .stats{ gap:6px; margin:14px 0 12px; }
  .stat{ padding:9px 5px 8px; }
  .stat span{ font-size:8px; letter-spacing:.1em; }
  .stat b{ font-size:17px; }
  .stat em{ font-size:10px; }
  .note{ font-size:12.5px; padding:9px 10px; margin-bottom:12px; }
  .m-actions{ grid-template-columns:1fr; gap:8px; margin-top:12px; }
  .m-actions .btn-primary{ min-height:48px; }
  .m-actions .btn{ width:100%; }
  .modal.confirm .m-actions{ grid-template-columns:1fr 1fr; }
  .modal.confirm .m-actions .btn{ padding:0 8px; font-size:11px; letter-spacing:.08em; }
  .modal.namepick .m-actions{ display:grid; grid-template-columns:1fr; gap:8px; }
  .modal.namepick .m-actions .btn{ width:100%; }
  .modal.namepick .m-actions .btn-primary{ grid-column:auto; }
  .name-input{ height:48px; font-size:18px; }

  .shop-head{ align-items:flex-start; }
  .shop-balance{ padding-bottom:0; }
  .shop-balance .coin-pill{ height:34px; }
  .shop-grid{ grid-template-columns:1fr; gap:8px; }
  .shop-card{ min-height:0; padding:10px 11px; display:grid; grid-template-columns:auto minmax(0,1fr) auto; grid-template-areas:"ico top foot" "ico stats foot"; column-gap:10px; row-gap:2px; align-items:center; }
  .shop-card .sc-top{ grid-area:top; align-self:end; }
  .shop-card .sc-ico{ grid-area:ico; width:40px; height:40px; }
  .shop-card .sc-stats{ grid-area:stats; margin-top:0; align-self:start; }
  .shop-card .sc-foot{ grid-area:foot; flex-direction:column; align-items:flex-end; border-top:0; padding-top:0; margin-top:0; gap:5px; }
  .shop-card .sc-tier{ display:none; }
  .shop-card .sc-name{ font-size:13.5px; }
  .potion-row{ display:flex; flex-wrap:wrap; gap:8px 10px; padding:10px 11px; }
  .potion-row .pr-body{ flex:1 1 200px; }
  .potion-row .sc-foot{ flex:none; width:auto; flex-direction:column; align-items:flex-end; border-top:0; padding-top:0; margin-top:0; }
  .pr-title .sc-name{ font-size:13.5px; }
  .shop-section h3{ margin:12px 0 8px; font-size:10px; }
  .shop-section h3 small{ display:none; }
  .shop-foot{ flex-direction:column-reverse; align-items:stretch; gap:10px; margin-top:12px; padding-top:12px; }
  .shop-foot .m-actions{ display:grid; grid-template-columns:1fr 1fr; gap:8px; }
  .shop-foot .m-actions .btn{ min-width:0; padding:0 8px; font-size:11px; letter-spacing:.1em; }
  .shop-foot .hint{ text-align:center; font-size:11.5px; }

  .rule-item{ gap:10px; padding:9px 10px; }
  .rule-ico{ width:32px; height:32px; }
  .rule-ico svg{ width:17px; height:17px; }
  .rule-item h4{ font-size:11px; letter-spacing:.1em; }
  .rule-item p{ font-size:12.5px; line-height:1.5; }
  .rule-stages{ gap:6px; }
  .rule-stage{ padding:7px 4px; }
  .rule-stage span{ font-size:7px; letter-spacing:.12em; }
  .rule-stage b{ font-size:10px; }
  .rule-stage em{ font-size:9.5px; }
  .m-foot{ gap:8px; }
  .m-foot .btn{ flex:1 1 auto; padding:0 12px; font-size:11px; }

  .kv-grid{ gap:6px 8px; margin-bottom:12px; }
  .kv{ flex-direction:column; align-items:flex-start; gap:2px; padding:7px 8px; }
  .kv span{ font-size:8px; letter-spacing:.14em; }
  .kv b{ text-align:left; font-size:11.5px; white-space:normal; }
  .toasts{ top:58px; left:50%; right:auto; transform:translateX(-50%); align-items:center; width:min(92vw, 440px); padding:0 6px; }
}

@media (max-width: 560px){
  .brand-text{ display:none; }
  .brand{ gap:0; }
  .art-svg svg{ width:156%; }
  body[data-phase="ready"] .fighter.hero{ opacity:.5; }
}

@media (max-width: 380px){
  .pname{ font-size:13px; }
  .coin-pill{ padding:0 8px 0 6px; }
  .act-label{ font-size:12.5px; }
  .stage-title{ font-size:10.5px; }
}

@media (max-height: 760px) and (min-width: 861px){
  .hud{ height:54px; }
  .plate{ padding:9px 13px 10px; }
  .hpbar{ height:14px; margin-top:8px; }
  .gear-row, .enemy-chips{ margin-top:7px; min-height:22px; }
  .eyebrow{ margin-bottom:2px; }
  .proclaim{ top:44%; }
  .pro-title{ font-size:clamp(30px, 3.9vw, 52px); }
  .pro-lore{ font-size:14.5px; }
  .pro-boss{ margin-top:12px; }
  .pro-hint{ margin-top:10px; }
  .log-panel{ height:118px; }
  .dock{ padding:10px 24px 12px; }
  .act{ padding:10px 12px 10px 10px; }
  .act-ico{ width:42px; height:42px; }
  .act-label{ font-size:16.5px; }
  .round-seal{ top:5px; width:76px; height:76px; }
  .round-seal b{ font-size:18px; }
  .buff-badge em{ font-size:10px; }
}
@media (max-height: 660px) and (min-width: 861px){
  .log-panel{ height:100px; }
  .log-head small{ display:none; }
  .act-ico{ width:38px; height:38px; }
  .act-label{ font-size:15.5px; }
  .plate{ padding:8px 12px 9px; }
  .hpbar{ margin-top:6px; }
  .gear-row, .enemy-chips{ margin-top:6px; }
}

@media (prefers-reduced-motion: reduce){
  .star, .cloud-a, .fog, .grain, .art-svg svg, .art-aura, .aura-ring, .buff-badge.show, .act-start, .pip-wrap.current .pip, .hpbar.low, .echip.strong, #app.shake{
    animation:none !important;
  }
  .banner.show, .callout.show{ animation:none !important; opacity:1 !important; visibility:visible !important; }
  .toast{ animation:none !important; }
}
</style>
</head>
<body data-phase="ready" data-stage="1">

<svg xmlns="http://www.w3.org/2000/svg" style="position:absolute;width:0;height:0;overflow:hidden" aria-hidden="true" focusable="false">
  <defs>
    <symbol id="i-sword" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
      <path d="M20.5 3.5c-.1 1.1-.2 2.2-.5 3.2l-8.6 8.6-2.7-2.7 8.6-8.6c1-.3 2.1-.4 3.2-.5z"/>
      <path d="M7.8 11.5l4.7 4.7"/><path d="M9.8 14.1L4.6 19.3"/><path d="M4 19l1 1"/>
    </symbol>
    <symbol id="i-shield" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
      <path d="M12 2.8l7.2 2.6v6.2c0 4.6-2.9 8.1-7.2 9.8-4.3-1.7-7.2-5.2-7.2-9.8V5.4L12 2.8z"/>
      <path d="M12 6.4v10.8"/><path d="M8.2 9.8h7.6"/>
    </symbol>
    <symbol id="i-flask" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
      <path d="M9.2 3h5.6"/><path d="M10.2 3v5.4L5.4 17.2A2.4 2.4 0 007.5 21h9a2.4 2.4 0 002.1-3.8l-4.8-8.8V3"/>
      <path d="M7.6 14.6c1.6-.9 3-1.4 4.4-1.4s2.8.5 4.4 1.4"/><circle cx="11.4" cy="17.4" r=".9" fill="currentColor" stroke="none"/>
    </symbol>
    <symbol id="i-coin" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
      <circle cx="12" cy="12" r="8.6" fill="currentColor" fill-opacity=".14"/>
      <circle cx="12" cy="12" r="6.3" stroke-dasharray="1.4 2.2"/>
      <path d="M12 7.8l2.7 4.2-2.7 4.2-2.7-4.2z" fill="currentColor" fill-opacity=".35"/>
    </symbol>
    <symbol id="i-crown" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
      <path d="M4.5 17.5l-1.7-8 5 3.3L12 5.5l4.2 7.3 5-3.3-1.7 8z" fill="currentColor" fill-opacity=".18"/>
      <path d="M4.5 20h15"/><circle cx="12" cy="12.6" r="1" fill="currentColor" stroke="none"/>
    </symbol>
    <symbol id="i-skull" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
      <path d="M12 2.8c-4.5 0-7.7 3.1-7.7 7.1 0 2.4 1.1 4.3 3 5.5v3.4h9.4v-3.4c1.9-1.2 3-3.1 3-5.5 0-4-3.2-7.1-7.7-7.1z" fill="currentColor" fill-opacity=".12"/>
      <circle cx="9" cy="11" r="1.8" fill="currentColor" stroke="none"/><circle cx="15" cy="11" r="1.8" fill="currentColor" stroke="none"/>
      <path d="M12 13.6l-1.2 2.1h2.4z" fill="currentColor" stroke="none"/><path d="M9.5 18.8v2.2M12 18.8V21M14.5 18.8v1.6"/>
    </symbol>
    <symbol id="i-lock" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
      <rect x="4.8" y="10.4" width="14.4" height="10.2" rx="2" fill="currentColor" fill-opacity=".1"/>
      <path d="M8 10.4V7.6a4 4 0 018 0v2.8"/><circle cx="12" cy="15.2" r="1.3" fill="currentColor" stroke="none"/><path d="M12 16.4v1.9"/>
    </symbol>
    <symbol id="i-bag" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
      <path d="M4.6 8.4h14.8l1.3 11.2a1.5 1.5 0 01-1.5 1.7H4.8a1.5 1.5 0 01-1.5-1.7z" fill="currentColor" fill-opacity=".1"/>
      <path d="M8.4 8.4V7a3.6 3.6 0 017.2 0v1.4"/><path d="M9.5 12v5.4M14.5 12v5.4"/>
    </symbol>
    <symbol id="i-flame" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">
      <path d="M12 2.8c.6 3.2 4.9 5.8 4.9 10.3A4.9 4.9 0 0112 18a4.9 4.9 0 01-4.9-4.9c0-1.7.8-3.2 1.8-4.2.4 1.3 1.2 2 2 2.3-.3-2.9.1-5.8 3.1-8.4z" fill="currentColor" fill-opacity=".18"/>
      <path d="M12 21.2c-1.9 0-3.3-1.4-3.3-3.2 0-1.5 1-2.5 3.3-4.8 2.3 2.3 3.3 3.3 3.3 4.8 0 1.8-1.4 3.2-3.3 3.2z" fill="currentColor" fill-opacity=".35"/>
    </symbol>
    <symbol id="i-crit" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">
      <path d="M12 2.6l2.1 6.5 6.4 2.1-6.4 2.1L12 19.8l-2.1-6.5-6.4-2.1 6.4-2.1z" fill="currentColor" fill-opacity=".18"/>
      <path d="M19 2.6l.5 1.6 1.6.5-1.6.5-.5 1.6-.5-1.6-1.6-.5 1.6-.5z" fill="currentColor" stroke="none"/>
    </symbol>
    <symbol id="i-warn" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
      <path d="M12 3.4L22 20H2z" fill="currentColor" fill-opacity=".14"/><path d="M12 9.4v5"/><circle cx="12" cy="17.1" r=".95" fill="currentColor" stroke="none"/>
    </symbol>
    <symbol id="i-dagger" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
      <path d="M20.5 4l-1.3 3.5-6.9 6.9-2.7-2.7 6.9-6.9z" fill="currentColor" fill-opacity=".14"/>
      <path d="M8.4 11.8l3.8 3.8"/><path d="M9.8 14.4l-3.2 3.2"/><path d="M6 16.6l1.5 1.5"/><circle cx="4.6" cy="19.4" r="1.3"/>
    </symbol>
    <symbol id="i-golok" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
      <path d="M21 3.2c-4.8.2-10.7 1.9-13.6 5.8-1.7 2.2-2.3 4.8-2 7.7l3.1-2.7c3.3-2.5 8.7-5.3 12.5-10.8z" fill="currentColor" fill-opacity=".14"/>
      <path d="M8.5 14.3L4.2 19.6"/><path d="M3.4 18.4l2.3 2.4"/>
    </symbol>
    <symbol id="i-pedang" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
      <path d="M12 2.2l2.2 2.9v9.3H9.8V5.1z" fill="currentColor" fill-opacity=".14"/>
      <path d="M5.4 14.4h13.2"/><path d="M12 14.4v4.4"/><circle cx="12" cy="20.4" r="1.5"/>
    </symbol>
    <symbol id="i-leather" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
      <path d="M8 3.8l4 2 4-2 3.6 3-2.1 3.1V20.2H6.5V9.9L4.4 6.8z" fill="currentColor" fill-opacity=".12"/>
      <path d="M8 8.6c2.6 1.6 5.4 1.6 8 0"/><path d="M12 5.9v10.6"/><path d="M8.8 15.8h6.4"/>
    </symbol>
    <symbol id="i-iron" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
      <path d="M7.4 5.2L12 6.8l4.6-1.6 3.2 3.3-1.9 2.7v9H6.1v-9L4.2 8.5z" fill="currentColor" fill-opacity=".14"/>
      <path d="M6.8 11.2c3.3 2 7.1 2 10.4 0"/><path d="M12 6.8v12.4"/><path d="M4 5.8l2.1 3.1M20 5.8l-2.1 3.1"/>
    </symbol>
    <symbol id="i-knight" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
      <path d="M6.2 6.4L12 4l5.8 2.4 2.2 3.5-1.9 2.3v7.9H5.9v-7.9L4 9.9z" fill="currentColor" fill-opacity=".16"/>
      <path d="M8.4 9.8c2.3 1.6 4.9 1.6 7.2 0"/><path d="M12 5.2v14.9"/><path d="M8.6 13.6l1.2 4.1M15.4 13.6l-1.2 4.1"/>
      <path d="M9.6 4.8L8 2.6M14.4 4.8L16 2.6"/>
    </symbol>
    <symbol id="i-scroll" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
      <path d="M6.2 3.6h11.4a2 2 0 012 2v12.8a2 2 0 01-2 2H6.2a2 2 0 01-2-2V5.6a2 2 0 012-2z" fill="currentColor" fill-opacity=".08"/>
      <path d="M8 8.2h8M8 12h8M8 15.8h5"/>
    </symbol>
    <symbol id="i-check" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
      <path d="M4.6 12.6l4.9 4.9L19.6 6.4"/>
    </symbol>
    <symbol id="i-arrow" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
      <path d="M4 12h15"/><path d="M13.2 6.2L19 12l-5.8 5.8"/>
    </symbol>
    <symbol id="i-door" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
      <path d="M13.4 4h4.4A1.7 1.7 0 0119.5 5.7v12.6A1.7 1.7 0 0117.8 20h-4.4"/>
      <path d="M4 12h10.4"/><path d="M10.6 8.2L14.4 12l-3.8 3.8"/>
    </symbol>
    <symbol id="i-spark" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round">
      <path d="M12 2.8v4.4M12 16.8v4.4M2.8 12h4.4M16.8 12h4.4M5.5 5.5l3.1 3.1M15.4 15.4l3.1 3.1M18.5 5.5l-3.1 3.1M8.6 15.4l-3.1 3.1"/>
    </symbol>
    <symbol id="i-drop" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
      <path d="M12 3.2c3.1 4 6.1 7.1 6.1 10.6a6.1 6.1 0 01-12.2 0c0-3.5 3-6.6 6.1-10.6z" fill="currentColor" fill-opacity=".18"/>
    </symbol>
    <symbol id="i-sound" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
      <path d="M4 9.4h3.4L12 5.2v13.6l-4.6-4.2H4z" fill="currentColor" fill-opacity=".16"/>
      <path d="M15.4 9.2a4 4 0 010 5.6"/><path d="M18 6.6a7.6 7.6 0 010 10.8"/>
    </symbol>
    <symbol id="i-mute" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
      <path d="M4 9.4h3.4L12 5.2v13.6l-4.6-4.2H4z" fill="currentColor" fill-opacity=".16"/>
      <path d="M15.6 9.4l5 5.2M20.6 9.4l-5 5.2"/>
    </symbol>
  </defs>
</svg>

<div class="backdrop" aria-hidden="true">
  <div class="scene" aria-hidden="true">
<svg viewBox="0 0 1600 900" preserveAspectRatio="xMidYMid slice" xmlns="http://www.w3.org/2000/svg">
  <defs>
    <linearGradient id="skyGrad" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#030208"/><stop offset=".3" stop-color="#0a0716"/>
      <stop offset=".55" stop-color="#1d0e26"/><stop offset=".72" stop-color="#3d1828"/>
      <stop offset=".86" stop-color="#180c15"/><stop offset="1" stop-color="#06040a"/>
    </linearGradient>
    <radialGradient id="moonHalo" cx=".5" cy=".5" r=".5">
      <stop offset="0" stop-color="#ff9470" stop-opacity=".5"/><stop offset=".32" stop-color="#cf5158" stop-opacity=".24"/>
      <stop offset=".68" stop-color="#7c2548" stop-opacity=".08"/><stop offset="1" stop-color="#7c2548" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="moonBody" cx=".38" cy=".32" r=".8">
      <stop offset="0" stop-color="#fff4e0"/><stop offset=".4" stop-color="#f2c8b0"/>
      <stop offset=".74" stop-color="#c87b76"/><stop offset="1" stop-color="#8b4453"/>
    </radialGradient>
    <radialGradient id="moonShade" cx=".72" cy=".74" r=".72">
      <stop offset="0" stop-color="#3a1124" stop-opacity=".6"/><stop offset=".55" stop-color="#3a1124" stop-opacity=".18"/>
      <stop offset="1" stop-color="#3a1124" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="mtnFar" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#2a1a3a"/><stop offset="1" stop-color="#110b1c"/>
    </linearGradient>
    <linearGradient id="mtnMid" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#170f24"/><stop offset="1" stop-color="#09060f"/>
    </linearGradient>
    <linearGradient id="groundGrad" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#1e1429"/><stop offset=".2" stop-color="#120c1b"/>
      <stop offset=".62" stop-color="#0a0711"/><stop offset="1" stop-color="#050409"/>
    </linearGradient>
    <radialGradient id="groundGlow" cx=".5" cy=".5" r=".5">
      <stop offset="0" stop-color="#ff7a3a" stop-opacity=".3"/><stop offset=".5" stop-color="#9a2433" stop-opacity=".14"/>
      <stop offset="1" stop-color="#000" stop-opacity="0"/>
    </radialGradient>
    <filter id="blurBig" x="-40%" y="-80%" width="180%" height="260%"><feGaussianBlur stdDeviation="18"/></filter>
    <filter id="blurMid" x="-40%" y="-80%" width="180%" height="260%"><feGaussianBlur stdDeviation="7"/></filter>
    <filter id="winGlow" x="-300%" y="-300%" width="700%" height="700%">
      <feGaussianBlur stdDeviation="3.2" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge>
    </filter>
    <linearGradient id="archGlow" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#ffd9a0" stop-opacity=".0"/><stop offset=".5" stop-color="#ffb066" stop-opacity=".28"/>
      <stop offset="1" stop-color="#ff7a3a" stop-opacity=".05"/>
    </linearGradient>
  </defs>

  <!-- langit -->
  <rect width="1600" height="900" fill="url(#skyGrad)"/>
  <g id="stars"></g>

  <!-- bulan darah -->
  <circle cx="800" cy="252" r="460" fill="url(#moonHalo)"/>
  <circle cx="800" cy="252" r="230" fill="#ff8a66" opacity=".07" filter="url(#blurBig)"/>
  <circle cx="800" cy="252" r="158" fill="url(#moonBody)"/>
  <circle cx="800" cy="252" r="158" fill="url(#moonShade)"/>
  <g fill="#7a3c4c" opacity=".3">
    <ellipse cx="742" cy="214" rx="33" ry="25" transform="rotate(-18 742 214)"/>
    <ellipse cx="842" cy="188" rx="19" ry="15"/>
    <ellipse cx="866" cy="264" rx="29" ry="23" transform="rotate(24 866 264)"/>
    <ellipse cx="770" cy="302" rx="22" ry="15" transform="rotate(-12 770 302)"/>
    <ellipse cx="808" cy="240" rx="10" ry="8"/>
    <ellipse cx="726" cy="270" rx="12" ry="18" transform="rotate(20 726 270)"/>
  </g>
  <g fill="#ffe9d0" opacity=".22">
    <ellipse cx="742" cy="210" rx="25" ry="18" transform="rotate(-18 742 210)"/>
    <ellipse cx="858" cy="258" rx="20" ry="15" transform="rotate(24 858 258)"/>
  </g>
  <circle cx="800" cy="252" r="158" fill="none" stroke="#ffb48c" stroke-opacity=".4" stroke-width="2"/>

  <!-- awan tipis di depan bulan -->
  <g filter="url(#blurMid)" class="cloud-band cloud-a">
    <ellipse cx="690" cy="292" rx="215" ry="13" fill="#100a1b" opacity=".9"/>
    <ellipse cx="890" cy="330" rx="250" ry="12" fill="#120b1d" opacity=".85"/>
    <ellipse cx="804" cy="206" rx="150" ry="6" fill="#2a1226" opacity=".8"/>
    <ellipse cx="760" cy="368" rx="290" ry="10" fill="#180d20" opacity=".6"/>
  </g>

  <!-- pegunungan jauh -->
  <path d="M0 660 L70 592 L140 618 L238 508 L322 590 L410 540 L505 612 L590 566 L668 626 L740 590 L820 620 L900 566 L990 616 L1086 524 L1178 594 L1270 532 L1372 604 L1460 556 L1548 612 L1600 596 L1600 760 L0 760 Z" fill="url(#mtnFar)" opacity=".82"/>
  <path d="M238 508 L268 556 L252 562 L282 602 L322 590 Z" fill="#3a2448" opacity=".35"/>
  <path d="M1086 524 L1118 570 L1100 578 L1136 612 L1178 594 Z" fill="#3a2448" opacity=".3"/>

  <!-- kastel terkutuk di atas karang -->
  <g fill="#0b0713">
    <path d="M600 706 C 626 680 656 660 692 650 L 740 654 L 936 650 L 990 662 C 1020 676 1046 692 1064 706 Z"/>
    <rect x="700" y="596" width="222" height="60"/>
    <rect x="764" y="470" width="72" height="190"/>
    <rect x="714" y="486" width="38" height="172"/>
    <rect x="858" y="498" width="34" height="160"/>
    <rect x="666" y="548" width="26" height="112"/>
    <rect x="912" y="556" width="24" height="104"/>
    <path d="M800 356 L 752 470 L 848 470 Z"/>
    <path d="M733 408 L 702 486 L 764 486 Z"/>
    <path d="M875 426 L 850 498 L 900 498 Z"/>
    <path d="M679 492 L 658 548 L 700 548 Z"/>
    <path d="M924 510 L 906 556 L 942 556 Z"/>
    <path d="M748 470 L 760 440 L 772 470 Z"/><path d="M828 470 L 840 440 L 852 470 Z"/>
    <path d="M790 654 L 800 600 L 810 654 Z" opacity=".9"/>
    <!-- gargoyle / jembatan lengkung -->
    <path d="M732 656 C 742 630 762 620 784 618 L 784 634 C 768 636 754 644 746 656 Z"/>
    <path d="M868 656 C 858 630 838 620 816 618 L 816 634 C 832 636 846 644 854 656 Z"/>
    <!-- menara tambahan -->
    <path d="M640 660 L 646 596 L 656 570 L 666 596 L 672 660 Z"/>
    <path d="M958 660 L 962 606 L 972 580 L 982 606 L 986 660 Z"/>
    <path d="M800 356 L 800 326 M792 338 L 808 338" stroke="#0b0713" stroke-width="3"/>
  </g>
  <g filter="url(#winGlow)">
    <g fill="#ff9a54" opacity=".85">
      <rect x="731" y="520" width="4" height="11" rx="2"/><rect x="731" y="548" width="4" height="9" rx="2"/>
      <rect x="788" y="500" width="4" height="13" rx="2"/><rect x="808" y="500" width="4" height="13" rx="2"/>
      <rect x="788" y="532" width="4" height="13" rx="2"/><rect x="808" y="532" width="4" height="13" rx="2"/>
      <rect x="797" y="574" width="5" height="16" rx="2.5"/>
      <rect x="868" y="528" width="4" height="11" rx="2"/><rect x="868" y="556" width="4" height="9" rx="2"/>
      <rect x="674" y="572" width="4" height="9" rx="2"/><rect x="919" y="580" width="4" height="9" rx="2"/>
    </g>
    <circle cx="800" cy="446" r="5" fill="#ffd08a" opacity=".9"/>
  </g>
  <!-- pintu gerbang bercahaya -->
  <path d="M792 656 L 792 626 Q 800 614 808 626 L 808 656 Z" fill="url(#archGlow)"/>

  <!-- kabut di kaki kastel -->
  <g filter="url(#blurBig)" opacity=".55">
    <ellipse cx="520" cy="676" rx="330" ry="22" fill="#5e3d63"/>
    <ellipse cx="1080" cy="684" rx="360" ry="20" fill="#5e3d63"/>
    <ellipse cx="812" cy="660" rx="250" ry="14" fill="#b06a70" opacity=".45"/>
  </g>

  <!-- bukit dekat -->
  <path d="M0 716 L96 664 L190 686 L288 632 L384 680 L474 660 L570 700 L660 678 L748 706 L850 676 L934 702 L1024 664 L1112 686 L1210 634 L1302 682 L1400 654 L1500 690 L1600 668 L1600 800 L0 800 Z" fill="url(#mtnMid)"/>

  <!-- pohon mati kiri -->
  <g fill="none" stroke="#06040a" stroke-linecap="round" stroke-linejoin="round">
    <path d="M92 710 C 100 626 88 552 66 488 C 54 452 44 426 34 402" stroke-width="32"/>
    <path d="M66 488 C 44 464 22 446 2 422" stroke-width="15"/>
    <path d="M80 552 C 110 522 138 506 176 494" stroke-width="13"/>
    <path d="M58 464 C 72 432 82 400 84 362" stroke-width="10"/>
    <path d="M84 362 C 74 342 66 320 62 294" stroke-width="6"/>
    <path d="M84 362 C 96 340 100 314 98 288" stroke-width="5"/>
    <path d="M118 528 C 132 506 140 482 140 454" stroke-width="6"/>
    <path d="M152 506 C 168 494 178 476 182 456" stroke-width="5"/>
    <path d="M40 444 C 32 422 30 404 32 382" stroke-width="6"/>
    <path d="M30 428 C 18 422 8 412 0 400" stroke-width="5"/>
    <path d="M176 494 C 194 490 206 480 214 464" stroke-width="5"/>
    <path d="M66 320 C 58 312 52 300 50 288" stroke-width="4"/>
    <path d="M140 482 C 150 470 152 458 150 446" stroke-width="4"/>
    <path d="M102 400 C 112 388 116 372 114 358" stroke-width="4"/>
  </g>
  <!-- pohon mati kanan -->
  <g fill="none" stroke="#06040a" stroke-linecap="round" stroke-linejoin="round">
    <path d="M1512 712 C 1504 630 1516 558 1538 492 C 1550 456 1560 428 1570 404" stroke-width="32"/>
    <path d="M1538 492 C 1560 468 1582 450 1600 426" stroke-width="15"/>
    <path d="M1522 556 C 1492 526 1464 510 1426 498" stroke-width="13"/>
    <path d="M1546 468 C 1532 436 1522 404 1520 366" stroke-width="10"/>
    <path d="M1520 366 C 1530 346 1538 324 1542 298" stroke-width="6"/>
    <path d="M1520 366 C 1508 344 1504 318 1506 292" stroke-width="5"/>
    <path d="M1484 532 C 1470 510 1462 486 1462 458" stroke-width="6"/>
    <path d="M1450 510 C 1434 498 1424 480 1420 460" stroke-width="5"/>
    <path d="M1564 448 C 1572 426 1574 408 1572 386" stroke-width="6"/>
    <path d="M1572 432 C 1584 426 1594 416 1600 404" stroke-width="5"/>
    <path d="M1426 498 C 1408 494 1396 484 1388 468" stroke-width="5"/>
    <path d="M1538 324 C 1546 316 1552 304 1554 292" stroke-width="4"/>
    <path d="M1462 486 C 1452 474 1450 462 1452 450" stroke-width="4"/>
    <path d="M1500 404 C 1490 392 1486 376 1488 362" stroke-width="4"/>
  </g>

  <!-- tanah -->
  <path d="M0 706 C 170 692 330 710 500 702 C 690 692 880 712 1080 702 C 1270 694 1430 710 1600 698 L1600 900 L0 900 Z" fill="url(#groundGrad)"/>
  <path d="M0 706 C 170 692 330 710 500 702 C 690 692 880 712 1080 702 C 1270 694 1430 710 1600 698" fill="none" stroke="#a85c5a" stroke-opacity=".3" stroke-width="2"/>
  <ellipse cx="800" cy="794" rx="560" ry="138" fill="url(#groundGlow)"/>

  <!-- lingkaran ritual di lantai -->
  <g transform="translate(800 806)" opacity=".85">
    <ellipse rx="452" ry="70" fill="none" stroke="#d4ad63" stroke-opacity=".26" stroke-width="1.6"/>
    <ellipse rx="426" ry="64" fill="none" stroke="#d4ad63" stroke-opacity=".18" stroke-width="1" stroke-dasharray="2 13"/>
    <ellipse rx="300" ry="45" fill="none" stroke="#ff8a5a" stroke-opacity=".24" stroke-width="1.3"/>
    <ellipse rx="236" ry="35" fill="none" stroke="#d4ad63" stroke-opacity=".16" stroke-width="1" stroke-dasharray="28 10 4 10"/>
    <g fill="none" stroke="#ffcf8a" stroke-opacity=".42" stroke-width="1.6">
      <path d="M-390 0 L-370 -9 L-352 0 L-370 9 Z"/><path d="M390 0 L370 -9 L352 0 L370 9 Z"/>
      <path d="M0 -58 L16 -50 L0 -42 L-16 -50 Z"/><path d="M-220 -38 L-204 -32 L-216 -24 L-232 -30 Z"/><path d="M220 -38 L204 -32 L216 -24 L232 -30 Z"/>
    </g>
    <g fill="none" stroke="#d4ad63" stroke-opacity=".22" stroke-width="1.2">
      <path d="M-300 0 L-236 0 M236 0 L300 0 M0 -45 L0 -35 M0 35 L0 45"/>
      <path d="M-160 -30 L-120 -22 M160 -30 L120 -22 M-160 30 L-120 22 M160 30 L120 22"/>
    </g>
  </g>

  <!-- kuburan & pedang tertancap di kejauhan -->
  <g fill="#0a0712">
    <path d="M548 704 L 552 668 L 560 660 L 574 664 L 578 704 Z"/>
    <path d="M1030 704 L 1034 670 L 1046 662 L 1060 668 L 1064 704 Z"/>
    <path d="M604 704 L 604 672 L 598 672 L 598 664 L 604 664 L 604 654 L 612 654 L 612 664 L 618 664 L 618 672 L 612 672 L 612 704 Z"/>
    <path d="M982 704 L 982 674 L 977 674 L 977 667 L 982 667 L 982 658 L 989 658 L 989 667 L 994 667 L 994 674 L 989 674 L 989 704 Z"/>
  </g>
  <g stroke="#2a2030" stroke-width="5" stroke-linecap="round" fill="none">
    <path d="M652 704 L 662 662"/><path d="M642 672 L 674 680" stroke="#3a2c2a" stroke-width="4"/>
    <path d="M946 704 L 936 666"/><path d="M928 676 L 958 668" stroke="#3a2c2a" stroke-width="4"/>
  </g>

  <!-- kabut tanah -->
  <g filter="url(#blurBig)" opacity=".5">
    <ellipse cx="260" cy="712" rx="430" ry="24" fill="#7d6a92"/>
    <ellipse cx="1340" cy="720" rx="420" ry="22" fill="#7d6a92"/>
    <ellipse cx="800" cy="736" rx="520" ry="18" fill="#9a6682" opacity=".6"/>
  </g>

  <!-- batu depan -->
  <path d="M0 900 L0 828 C 46 812 92 824 130 852 C 160 876 176 892 190 900 Z" fill="#05040a"/>
  <path d="M1600 900 L1600 832 C 1554 816 1508 826 1468 856 C 1438 878 1422 892 1408 900 Z" fill="#05040a"/>
</svg>
</div>
  <div class="stage-tint"></div>
  <div class="fog fog-a"></div>
  <div class="fog fog-b"></div>
</div>
<canvas id="embers" aria-hidden="true"></canvas>

<div id="app">
  <header class="hud">
    <div class="brand">
      <svg class="crest" viewBox="0 0 48 48" aria-hidden="true">
        <defs>
          <linearGradient id="crestGold" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stop-color="#f8e2a6"/><stop offset=".5" stop-color="#c99b50"/><stop offset="1" stop-color="#7d5626"/>
          </linearGradient>
          <linearGradient id="crestFlame" x1="0" y1="1" x2="0" y2="0">
            <stop offset="0" stop-color="#8f1d25"/><stop offset=".55" stop-color="#ff6a2e"/><stop offset="1" stop-color="#ffd58a"/>
          </linearGradient>
        </defs>
        <path d="M24 2.5 L42.5 9.5 V24 C42.5 34 34.5 41.5 24 45.5 C13.5 41.5 5.5 34 5.5 24 V9.5 Z" fill="#0b0812" stroke="url(#crestGold)" stroke-width="1.6"/>
        <path d="M24 2.5 L42.5 9.5 V24 C42.5 34 34.5 41.5 24 45.5 Z" fill="#d4ad63" opacity=".07"/>
        <path d="M24 11 C 29.5 17 33 21.5 31 28.5 C 30 33.5 27 36.5 24 38 C 21 36.5 18 33.5 17 28.5 C 15 21.5 18.5 17 24 11 Z" fill="url(#crestFlame)"/>
        <path d="M24 20.5 C 27 24.5 28 27.5 26.2 31.2 C 25.2 33.4 24 34.5 24 34.5 C 24 34.5 22.8 33.4 21.8 31.2 C 20 27.5 21 24.5 24 20.5 Z" fill="#140a10"/>
        <circle cx="24" cy="29.6" r="1.7" fill="#ffd58a"/>
        <path d="M14 11.5 L24 7.5 L34 11.5" fill="none" stroke="url(#crestGold)" stroke-width=".8" opacity=".6"/>
      </svg>
      <div class="brand-text">
        <h1 class="brand-title">Sumpah Abu</h1>
        <span class="brand-sub">Kronik Pertarungan Giliran</span>
      </div>
    </div>

    <div class="stage-hud">
      <div class="stage-line">
        <span class="stage-tier">Tahap <b id="stageRoman">I</b> <i>/ III</i></span>
        <span class="stage-dot" aria-hidden="true"></span>
        <span class="stage-title" id="stageName">Rawa Terkutuk</span>
      </div>
      <ol class="round-track" id="roundTrack" aria-label="Kemajuan ronde"></ol>
    </div>

    <div class="hud-right">
      <button class="hud-btn" id="btnRules" type="button" title="Cara bertarung">
        <svg><use href="#i-scroll"/></svg><span>Aturan</span>
      </button>
      <div class="coin-pill" id="coinPill" title="Koin">
        <svg><use href="#i-coin"/></svg><b id="coinAmt">0</b>
      </div>
    </div>
  </header>

  <main class="arena" id="arena">
    <div class="arena-frame" aria-hidden="true"><i class="c tl"></i><i class="c tr"></i><i class="c bl"></i><i class="c br"></i></div>

    <div class="round-seal" id="roundSeal" aria-hidden="true">
      <span>Ronde</span><b id="sealNum">I</b><em>dari V</em>
    </div>

    <section class="proclaim" id="proclaim" aria-live="polite">
      <span class="pro-kicker" id="proKicker">Tahap I dari III</span>
      <h1 class="pro-title" id="proTitle">Rawa Terkutuk</h1>
      <div class="orn" aria-hidden="true"><i></i><svg><use href="#i-flame"/></svg><i></i></div>
      <p class="pro-lore" id="proLore"></p>
      <div class="pro-boss">
        <svg aria-hidden="true"><use href="#i-skull"/></svg>
        <span>Bos Penjaga</span>
        <b id="proBoss">Queen Slime</b>
      </div>
      <p class="pro-hint">Lima ronde menanti. Di awal tiap ronde, darahmu pulih <b>25</b>.</p>
    </section>

    <div class="fighter hero" id="heroFighter">
      <div class="plate plate-hero">
        <div class="plate-head">
          <div class="plate-id">
            <span class="eyebrow">Peziarah Sumpah</span>
            <h2 class="pname" id="heroName">Ksatria Abu</h2>
          </div>
          <span class="plate-sigil" aria-hidden="true"><svg><use href="#i-flame"/></svg></span>
        </div>
        <div class="hpbar hero-hp" id="heroHp" role="meter" aria-label="Darah Ksatria Abu" aria-valuemin="0" aria-valuemax="100">
          <div class="ghost"></div><div class="fill"></div><div class="ticks"><i></i><i></i><i></i></div>
        </div>
        <div class="hp-meta">
          <span class="hp-label">Darah</span>
          <span class="hp-num"><b id="heroHpNum">100</b><i>/</i>100</span>
        </div>
        <div class="gear-row" id="heroGear">
          <span class="chip gear"><svg><use href="#i-sword"/></svg><span><b id="heroWeapon">Tangan kosong</b><em id="heroDmg">DMG 15</em></span></span>
          <span class="chip gear"><svg><use href="#i-shield"/></svg><span><b id="heroArmor">Tanpa Armor</b><em id="heroDef">DEF 5</em></span></span>
          <span class="chip gear crit"><svg><use href="#i-crit"/></svg><span><b>Kritis</b><em id="heroCrit">20%</em></span></span>
        </div>
      </div>
      <div class="art-stage hero-stage" id="heroStage">
        <div class="art-aura" aria-hidden="true"></div>
        <div class="art-svg" id="heroArt"></div>
        <div class="buff-badge" id="buffBadge" role="status">
          <svg aria-hidden="true"><use href="#i-flame"/></svg>
          <span><b>Tahan Sempurna</b><em>Serangan berikutnya ×2</em></span>
        </div>
      </div>
    </div>

    <div class="fighter enemy absent" id="enemyFighter">
      <div class="plate plate-enemy">
        <div class="plate-head">
          <div class="plate-id">
            <span class="eyebrow" id="enemyEyebrow">Penghuni</span>
            <h2 class="pname enemy-name" id="enemyName">—</h2>
          </div>
          <span class="boss-tag" id="enemyBossTag"><svg aria-hidden="true"><use href="#i-crown"/></svg>Bos</span>
        </div>
        <div class="hpbar enemy-hp" id="enemyHp" role="meter" aria-label="Darah musuh" aria-valuemin="0" aria-valuemax="100">
          <div class="ghost"></div><div class="fill"></div><div class="ticks"><i></i><i></i><i></i></div>
        </div>
        <div class="hp-meta">
          <span class="hp-label" id="enemyHpLabel">Darah musuh</span>
          <span class="hp-num"><b id="enemyHpNum">0</b><i>/</i><span id="enemyHpMax">0</span></span>
        </div>
        <div class="enemy-chips" id="enemyChips"></div>
      </div>
      <div class="art-stage enemy-stage" id="enemyStage">
        <div class="aura-ring" aria-hidden="true"></div>
        <div class="art-aura" aria-hidden="true"></div>
        <div class="art-svg" id="enemyArt"></div>
      </div>
    </div>

    <div class="fx" id="fx" aria-hidden="true"></div>
    <div class="banner" id="banner" aria-live="polite"></div>
    <div class="callout" id="callout" aria-hidden="true"></div>
    <div class="turn-hint" id="turnHint" aria-hidden="true"></div>
    <div class="hurt-vignette" id="hurtVignette" aria-hidden="true"></div>
    <div class="gold-vignette" id="goldVignette" aria-hidden="true"></div>
  </main>

  <footer class="dock">
    <section class="log-panel" aria-label="Kronik pertempuran">
      <div class="log-head"><span class="lh-title">Kronik</span><span class="lh-line"></span><small>Catatan Pertarungan</small></div>
      <div class="log" id="log"></div>
    </section>
    <section class="actions" id="actions" aria-label="Tindakan"></section>
  </footer>
</div>

<div class="overlay" id="overlay"></div>
<div class="toasts" id="toasts" aria-live="polite"></div>
<div class="grain" aria-hidden="true"></div>
<noscript><div class="noscript">Aktifkan JavaScript untuk memainkan Sumpah Abu.</div></noscript>

<script>
/* ==========================================================================
   ILUSTRASI — digambar tangan dengan SVG (gaya siluet dengan rim-light)
   ========================================================================== */

const PALETTES = {
  slime: {
    1: { a: '#a4dd72', b: '#3d8a54', c: '#0c2c28', core: '#e9ffb2', glow: '#8dff8f', eye: '#f6ffb8', horn: '#6fae6a' },
    2: { a: '#f4cf7a', b: '#a3602b', c: '#30170e', core: '#fff2c2', glow: '#ffb254', eye: '#fff6c8', horn: '#e0b56a' },
    3: { a: '#f08ac4', b: '#78236a', c: '#260a2a', core: '#ffe2f4', glow: '#ff6fc4', eye: '#ffe6f6', horn: '#ff9ad6' }
  },
  goblin: {
    1: { skin: '#7d9a56', skinHi: '#a9c378', dark: '#142218', cloth: '#3d2b20', clothHi: '#5a4030', metal: '#a9b2b4', eye: '#e9ff7a', glow: '#a4ff52', blade: '#dfe6da' },
    2: { skin: '#5f8f9c', skinHi: '#8fbcc6', dark: '#0f2228', cloth: '#2c2a3a', clothHi: '#42405a', metal: '#bccbd2', eye: '#8ff2ff', glow: '#5fd8ff', blade: '#e2f4f6' },
    3: { skin: '#b3574e', skinHi: '#dc8a72', dark: '#280f16', cloth: '#311a26', clothHi: '#4b2838', metal: '#dcc49c', eye: '#ffd36b', glow: '#ff7a3c', blade: '#f4e2c4' }
  },
  orc: {
    1: { skin: '#678452', skinHi: '#8da870', dark: '#132010', armor: '#2a2a33', armorHi: '#41414f', metal: '#9295a0', eye: '#ffb347', glow: '#ff7a3a', cloth: '#3a2018', accent: '#b33a2e', bone: '#e3d8bd' },
    2: { skin: '#55708a', skinHi: '#7c9bb4', dark: '#0f1a26', armor: '#242b38', armorHi: '#3a4356', metal: '#9fadbe', eye: '#8fe6ff', glow: '#5fd0ff', cloth: '#1f2636', accent: '#3a6ea8', bone: '#dfe4e6' },
    3: { skin: '#7a3036', skinHi: '#a64e4c', dark: '#1e0a0e', armor: '#221922', armorHi: '#3a2a36', metal: '#b59070', eye: '#ffd36b', glow: '#ff5a2e', cloth: '#3a1014', accent: '#ff7a3a', bone: '#ecdcbc' }
  },
  queen_slime: { a: '#f0a2e4', b: '#8a2fb0', c: '#260b3c', core: '#ffe9b0', glow: '#dd78ff', eye: '#fff0b8', crown: '#f7d57e', crownDark: '#9a6526', gem: '#ff5f8f' },
  goblin_lord: { skin: '#5a9a7a', skinHi: '#86bf9a', dark: '#0c231d', cape: '#2a1436', capeHi: '#3d1f4d', bone: '#e9dfc4', metal: '#c9b27a', eye: '#c8ff9c', glow: '#6bffb4', cloth: '#1d2a26', blade: '#dff7ea' },
  orc_lord: { skin: '#7a3034', skinHi: '#a85450', dark: '#1c090c', armor: '#1e161d', armorHi: '#352a34', metal: '#c9a26a', eye: '#ffd36b', glow: '#ff5a2e', hot: '#ffe08a', cloth: '#3c1016', bone: '#eadcbe' }
};

const ART_SCALE = {
  slime: { 1: 0.78, 2: 0.88, 3: 0.98 },
  goblin: { 1: 0.9, 2: 0.96, 3: 1.02 },
  orc: { 1: 0.9, 2: 0.95, 3: 1.0 },
  queen_slime: { 1: 1.04, 2: 1.04, 3: 1.04 },
  goblin_lord: { 1: 1.02, 2: 1.02, 3: 1.02 },
  orc_lord: { 1: 1.04, 2: 1.04, 3: 1.04 }
};

/* ------------------------------------------------------------------ HERO -- */
function heroSVG() {
  return `<svg viewBox="0 0 320 430" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Ksatria Abu">
  <defs>
    <linearGradient id="hCloak" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#2c1c31"/><stop offset=".55" stop-color="#160f20"/><stop offset="1" stop-color="#08060f"/></linearGradient>
    <linearGradient id="hArmor" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#4c3f5f"/><stop offset=".45" stop-color="#2a2239"/><stop offset="1" stop-color="#110d1b"/></linearGradient>
    <linearGradient id="hArmorHi" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#6f5e86"/><stop offset="1" stop-color="#2c243c"/></linearGradient>
    <linearGradient id="hHood" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#40314f"/><stop offset=".5" stop-color="#1d1529"/><stop offset="1" stop-color="#0a0711"/></linearGradient>
    <linearGradient id="hBlade" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff5df"/><stop offset=".32" stop-color="#ffc56e"/><stop offset=".72" stop-color="#ff7f38"/><stop offset="1" stop-color="#d63f2a"/></linearGradient>
    <linearGradient id="hGold" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#f7de9c"/><stop offset=".5" stop-color="#c4944a"/><stop offset="1" stop-color="#6f4c22"/></linearGradient>
    <linearGradient id="hTabard" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#6e1c25"/><stop offset="1" stop-color="#2a0a11"/></linearGradient>
    <linearGradient id="hLeather" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#3d2b22"/><stop offset="1" stop-color="#1a120e"/></linearGradient>
    <filter id="hGlow" x="-90%" y="-25%" width="280%" height="150%"><feGaussianBlur stdDeviation="6" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
    <filter id="hSoft" x="-60%" y="-60%" width="220%" height="220%"><feGaussianBlur stdDeviation="9"/></filter>
  </defs>

  <ellipse cx="158" cy="412" rx="126" ry="16" fill="#000" opacity=".6" filter="url(#hSoft)"/>
  <ellipse cx="248" cy="408" rx="48" ry="8" fill="#ff8a3a" opacity=".28" filter="url(#hSoft)"/>

  <!-- jubah -->
  <path d="M132 148 C 98 160 66 206 48 268 C 34 316 26 360 36 400 L 54 394 L 64 405 L 78 392 L 86 401 C 82 362 90 324 102 290 C 112 258 128 222 144 202 Z" fill="url(#hCloak)"/>
  <path d="M134 170 C 108 196 88 244 78 300 C 72 336 70 366 76 393 C 88 360 98 320 112 286 C 122 260 136 230 146 208 Z" fill="#3a2742" opacity=".45"/>
  <path d="M130 149 C 98 162 66 207 48 268 C 35 312 28 356 36 398" fill="none" stroke="#e2a273" stroke-opacity=".3" stroke-width="2"/>
  <path d="M104 236 C 90 274 82 322 82 372" fill="none" stroke="#07050c" stroke-opacity=".55" stroke-width="2"/>

  <!-- kaki belakang -->
  <path d="M122 296 L 110 386 L 138 394 L 152 314 Z" fill="#1a1326"/>
  <path d="M108 380 L 144 387 L 148 402 L 103 402 Z" fill="#241b2e"/>
  <path d="M136 389 L 148 390 L 148 402 L 134 402 Z" fill="#3a2e4b"/>
  <path d="M118 310 L 112 372" stroke="#54466c" stroke-opacity=".4" stroke-width="2"/>

  <!-- kaki depan -->
  <path d="M164 306 L 180 385 L 212 393 L 200 308 Z" fill="url(#hArmor)"/>
  <path d="M197 316 L 210 388" stroke="#8d7cab" stroke-opacity=".5" stroke-width="2.2"/>
  <path d="M177 381 L 214 387 L 223 400 L 175 401 Z" fill="#2f253a"/>
  <path d="M210 388 L 222 390 L 223 400 L 208 400 Z" fill="#4a3b60"/>
  <path d="M182 338 L 204 333 L 208 354 L 187 359 Z" fill="url(#hArmorHi)" stroke="#8f7dac" stroke-opacity=".35" stroke-width="1"/>
  <circle cx="195" cy="346" r="2.6" fill="url(#hGold)"/>

  <!-- tabard -->
  <path d="M136 296 L 198 292 L 194 342 L 178 326 L 164 354 L 150 331 L 133 349 Z" fill="url(#hTabard)"/>
  <path d="M136 296 L 150 331 M198 292 L 178 326 L 164 354" fill="none" stroke="url(#hGold)" stroke-opacity=".55" stroke-width="1.4"/>
  <path d="M164 306 L 172 316 L 164 326 L 156 316 Z" fill="url(#hGold)" opacity=".85"/>

  <!-- kuiras -->
  <path d="M116 166 C 138 152 180 150 202 162 L 210 236 L 196 300 L 134 300 L 114 238 Z" fill="url(#hArmor)"/>
  <path d="M128 186 C 146 174 176 172 196 180 L 200 204 C 176 192 148 194 126 206 Z" fill="url(#hArmorHi)" opacity=".65"/>
  <path d="M128 258 C 150 266 178 264 202 256 M130 274 C 152 282 180 280 202 272" fill="none" stroke="#0a0712" stroke-opacity=".65" stroke-width="2"/>
  <path d="M166 162 L 168 298" fill="none" stroke="url(#hGold)" stroke-opacity=".55" stroke-width="1.8"/>
  <path d="M166 208 L 175 220 L 166 234 L 157 220 Z" fill="none" stroke="url(#hGold)" stroke-width="1.6"/>
  <circle cx="166" cy="221" r="2.4" fill="#ffb45c"/>
  <path d="M118 170 C 136 156 178 154 200 165" fill="none" stroke="#b49dd6" stroke-opacity=".35" stroke-width="2"/>

  <!-- sabuk -->
  <path d="M132 289 L 204 285 L 204 302 L 132 304 Z" fill="url(#hLeather)"/>
  <path d="M132 290 L 204 286" stroke="#c4944a" stroke-opacity=".55" stroke-width="1.2"/>
  <path d="M168 284 L 179 294 L 168 305 L 157 294 Z" fill="url(#hGold)"/>
  <path d="M168 289 L 173 294 L 168 299 L 163 294 Z" fill="#2a0d12"/>

  <!-- bahu kiri (dekat) -->
  <path d="M116 170 C 96 160 76 172 74 194 L 92 210 L 116 201 Z" fill="url(#hArmorHi)"/>
  <path d="M82 192 C 76 206 84 222 100 230 L 112 214 L 96 206 Z" fill="url(#hArmor)"/>
  <path d="M76 192 C 80 178 94 168 112 170" fill="none" stroke="#c9b4e6" stroke-opacity=".45" stroke-width="2"/>
  <path d="M99 165 L 85 143 L 112 158 Z" fill="url(#hArmorHi)"/>
  <path d="M80 196 C 78 206 86 216 98 222" fill="none" stroke="url(#hGold)" stroke-opacity=".55" stroke-width="1.5"/>

  <!-- bahu kanan (jauh) -->
  <path d="M198 164 C 218 154 242 162 248 184 L 238 204 L 206 196 Z" fill="url(#hArmorHi)"/>
  <path d="M234 172 L 257 151 L 246 186 Z" fill="#5b4a74"/>
  <path d="M204 165 C 220 158 238 164 245 182" fill="none" stroke="#e0b78c" stroke-opacity=".42" stroke-width="2"/>
  <path d="M208 196 C 222 202 234 202 244 196" fill="none" stroke="url(#hGold)" stroke-opacity=".55" stroke-width="1.5"/>

  <!-- gorget -->
  <path d="M150 146 L 190 146 L 198 168 L 144 168 Z" fill="#241c33"/>
  <path d="M148 162 L 196 162" stroke="url(#hGold)" stroke-opacity=".6" stroke-width="1.5"/>

  <!-- kepala -->
  <path d="M148 102 C 132 86 138 60 163 47 C 152 64 158 82 176 90 Z" fill="#251b32"/>
  <path d="M144 104 C 146 76 170 56 198 62 C 222 68 238 90 236 118 L 230 142 L 208 152 L 196 158 L 152 156 C 140 140 138 120 144 104 Z" fill="url(#hHood)"/>
  <path d="M186 100 C 204 92 224 100 230 118 L 228 136 L 210 144 L 192 134 Z" fill="#06040b"/>
  <path d="M200 110 L 226 117 L 224 123 L 202 117 Z" fill="#ffb45c" filter="url(#hGlow)"/>
  <path d="M196 130 L 228 132 L 222 147 L 200 151 Z" fill="#241c33"/>
  <path d="M206 137 L 221 138 M205 142 L 219 143" stroke="#ff8a3a" stroke-opacity=".55" stroke-width="1.4"/>
  <path d="M156 86 C 172 62 199 58 219 68 C 229 74 234 86 236 100" fill="none" stroke="#eab27e" stroke-opacity=".42" stroke-width="2.2"/>
  <path d="M148 104 C 142 115 141 129 146 142" fill="none" stroke="#8d75ad" stroke-opacity=".35" stroke-width="1.8"/>
  <path d="M167 143 L 175 151 L 167 159 L 159 151 Z" fill="url(#hGold)"/>
  <circle cx="167" cy="151" r="2.2" fill="#ff7a3a"/>

  <!-- lengan pedang -->
  <path d="M212 188 C 234 190 248 208 250 234 L 238 242 L 216 210 Z" fill="url(#hArmor)"/>
  <path d="M236 222 L 259 226 L 262 262 L 240 267 Z" fill="url(#hArmorHi)"/>
  <path d="M238 234 L 260 238 M239 248 L 261 252" stroke="url(#hGold)" stroke-opacity=".65" stroke-width="1.5"/>
  <path d="M250 226 C 257 238 260 250 261 261" fill="none" stroke="#e0b78c" stroke-opacity=".4" stroke-width="1.8"/>

  <!-- gagang & pommel pedang -->
  <rect x="236" y="212" width="12" height="76" rx="3" fill="url(#hLeather)"/>
  <path d="M236 224 L 248 228 M236 234 L 248 238 M236 244 L 248 248 M236 254 L 248 258" stroke="#0d0908" stroke-opacity=".7" stroke-width="1.5"/>
  <circle cx="242" cy="209" r="9" fill="url(#hGold)"/>
  <circle cx="242" cy="209" r="4" fill="#32121a"/>

  <!-- tangan -->
  <circle cx="242" cy="265" r="14" fill="#2b2239" stroke="#75648f" stroke-opacity=".6" stroke-width="1.4"/>
  <path d="M232 260 L 252 262 M232 267 L 252 270 M234 274 L 249 277" stroke="#120d1c" stroke-opacity=".8" stroke-width="1.6"/>

  <!-- penjaga tangan -->
  <path d="M206 287 C 222 277 264 277 280 287 L 277 297 C 262 289 224 289 209 297 Z" fill="url(#hGold)"/>
  <path d="M232 288 L 243 281 L 254 288 L 243 297 Z" fill="#ff7a3a" filter="url(#hGlow)"/>

  <!-- bilah menyala -->
  <g filter="url(#hGlow)">
    <path d="M233 292 L 253 292 L 258 390 L 244 421 L 230 390 Z" fill="url(#hBlade)"/>
    <path d="M242 296 L 244 408" stroke="#fff8e8" stroke-opacity=".85" stroke-width="2"/>
    <path d="M236 300 L 236 388 M250 300 L 250 388" stroke="#fff1cf" stroke-opacity=".35" stroke-width="1"/>
    <path d="M243 316 L 247 324 L 243 332 L 239 324 Z M243 344 L 247 352 L 243 360 L 239 352 Z" fill="#fff6e0" opacity=".75"/>
  </g>

  <!-- percikan bara -->
  <g fill="#ffb45c">
    <circle cx="266" cy="366" r="2.2" filter="url(#hGlow)"/><circle cx="222" cy="342" r="1.8" filter="url(#hGlow)"/>
    <circle cx="274" cy="318" r="1.6" filter="url(#hGlow)"/><circle cx="228" cy="388" r="1.5"/>
    <circle cx="268" cy="284" r="1.2"/><circle cx="258" cy="400" r="1.4"/><circle cx="219" cy="306" r="1.1"/>
  </g>
  </svg>`;
}

/* ----------------------------------------------------------------- SLIME -- */
function slimeSVG(p, tier) {
  const horns = tier >= 2 ? `
    <path d="M106 154 C 88 130 84 108 92 86 C 106 104 122 120 142 128 Z" fill="url(#sHorn)"/>
    <path d="M214 120 C 224 96 240 80 262 70 C 256 94 246 114 232 132 Z" fill="url(#sHorn)"/>` : '';
  const cracks = tier >= 3 ? `
    <g fill="none" stroke="${p.glow}" stroke-width="2.4" stroke-linecap="round" opacity=".85" filter="url(#sGlow)">
      <path d="M92 224 C 106 212 116 228 130 216"/><path d="M232 234 C 244 220 254 236 268 224"/><path d="M182 270 C 192 256 204 268 216 258"/>
    </g>` : '';
  return `<svg viewBox="0 0 340 310" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Slime">
  <defs>
    <radialGradient id="sBody" cx=".36" cy=".24" r=".85"><stop offset="0" stop-color="${p.a}"/><stop offset=".45" stop-color="${p.b}"/><stop offset="1" stop-color="${p.c}"/></radialGradient>
    <radialGradient id="sCore" cx=".5" cy=".5" r=".5"><stop offset="0" stop-color="${p.core}"/><stop offset=".5" stop-color="${p.core}" stop-opacity=".7"/><stop offset="1" stop-color="${p.glow}" stop-opacity="0"/></radialGradient>
    <linearGradient id="sHorn" x1="0" y1="1" x2="0" y2="0"><stop offset="0" stop-color="${p.b}"/><stop offset="1" stop-color="${p.horn}"/></linearGradient>
    <filter id="sGlow" x="-60%" y="-60%" width="220%" height="220%"><feGaussianBlur stdDeviation="7" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
    <filter id="sSoft" x="-60%" y="-60%" width="220%" height="220%"><feGaussianBlur stdDeviation="12"/></filter>
  </defs>
  <ellipse cx="170" cy="282" rx="128" ry="17" fill="#000" opacity=".55" filter="url(#sSoft)"/>
  <ellipse cx="170" cy="286" rx="142" ry="20" fill="${p.glow}" opacity=".2" filter="url(#sSoft)"/>
  ${horns}
  <!-- genangan -->
  <path d="M26 272 C 18 268 24 252 52 246 L 288 246 C 318 252 324 268 312 274 C 280 286 60 286 26 272 Z" fill="${p.c}" opacity=".92"/>
  <path d="M58 246 C 58 266 62 282 74 286 C 86 282 84 262 82 246 Z" fill="${p.b}"/>
  <path d="M270 246 C 272 262 278 274 288 274 C 296 268 290 254 286 244 Z" fill="${p.b}"/>
  <!-- tubuh -->
  <path d="M52 250 C 42 214 58 170 96 136 C 126 108 168 92 204 96 C 252 100 292 140 298 196 C 306 220 304 240 290 252 C 240 266 100 266 52 250 Z" fill="url(#sBody)"/>
  <!-- inti cahaya -->
  <ellipse cx="174" cy="206" rx="70" ry="54" fill="url(#sCore)" filter="url(#sGlow)"/>
  <ellipse cx="174" cy="206" rx="28" ry="22" fill="${p.core}" opacity=".5"/>
  <path d="M152 210 C 158 192 180 182 200 190 C 184 194 172 204 170 220 C 182 226 194 224 206 216 C 196 234 168 238 154 224 Z" fill="${p.core}" opacity=".75"/>
  <!-- kilau -->
  <path d="M92 154 C 118 124 158 110 196 112" fill="none" stroke="#fff" stroke-opacity=".35" stroke-width="7" stroke-linecap="round"/>
  <ellipse cx="112" cy="206" rx="7" ry="9" fill="none" stroke="#fff" stroke-opacity=".28" stroke-width="2"/>
  <ellipse cx="232" cy="150" rx="4" ry="5" fill="none" stroke="#fff" stroke-opacity=".25" stroke-width="1.6"/>
  <circle cx="252" cy="176" r="3" fill="#fff" opacity=".22"/>
  ${cracks}
  <!-- mata -->
  <path d="M112 200 L 158 190 L 154 212 L 118 214 Z" fill="#07060c"/>
  <path d="M228 200 L 182 190 L 186 212 L 222 214 Z" fill="#07060c"/>
  <ellipse cx="135" cy="202" rx="6.5" ry="7.5" fill="${p.eye}" filter="url(#sGlow)"/>
  <ellipse cx="205" cy="202" rx="6.5" ry="7.5" fill="${p.eye}" filter="url(#sGlow)"/>
  <rect x="133.5" y="195" width="3" height="14" rx="1.5" fill="#0a0710"/><rect x="203.5" y="195" width="3" height="14" rx="1.5" fill="#0a0710"/>
  <!-- mulut -->
  <path d="M134 232 C 154 244 190 244 210 232 L 200 246 L 190 238 L 178 250 L 166 240 L 154 250 L 144 238 L 136 246 Z" fill="#07060c"/>
  <!-- rim -->
  <path d="M206 96 C 252 102 290 142 298 194" fill="none" stroke="${p.a}" stroke-opacity=".45" stroke-width="2.4"/>
  </svg>`;
}

/* ---------------------------------------------------------------- GOBLIN -- */
function goblinSVG(p, tier) {
  const pauldron = tier >= 2 ? `
    <path d="M246 158 C 272 164 290 186 290 212 L 266 218 L 252 190 Z" fill="#2c2a33"/>
    <path d="M262 160 L 276 130 L 288 166 Z" fill="${p.metal}"/>
    <path d="M250 170 C 268 178 282 194 286 214" fill="none" stroke="${p.metal}" stroke-opacity=".55" stroke-width="2"/>` : '';
  const crest = tier >= 3 ? `
    <path d="M176 84 L 162 54 L 194 76 Z" fill="${p.metal}"/>
    <path d="M196 80 L 202 46 L 216 82 Z" fill="${p.metal}"/>` : '';
  const paint = tier >= 3 ? `
    <path d="M142 142 C 152 148 162 150 172 148 M150 150 C 158 156 168 158 178 156" fill="none" stroke="${p.glow}" stroke-width="2.2" opacity=".85" filter="url(#gGlow)"/>` : '';
  return `<svg viewBox="0 0 360 370" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Goblin">
  <defs>
    <linearGradient id="gBody" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="${p.skin}"/><stop offset=".6" stop-color="${p.dark}"/><stop offset="1" stop-color="#070a0c"/></linearGradient>
    <linearGradient id="gHead" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="${p.skinHi}"/><stop offset=".55" stop-color="${p.skin}"/><stop offset="1" stop-color="${p.dark}"/></linearGradient>
    <linearGradient id="gBlade" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#f8fbf6"/><stop offset=".5" stop-color="${p.blade}"/><stop offset="1" stop-color="#3c464c"/></linearGradient>
    <linearGradient id="gCloth" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${p.clothHi}"/><stop offset="1" stop-color="${p.cloth}"/></linearGradient>
    <filter id="gGlow" x="-80%" y="-80%" width="260%" height="260%"><feGaussianBlur stdDeviation="5" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
    <filter id="gSoft" x="-60%" y="-60%" width="220%" height="220%"><feGaussianBlur stdDeviation="10"/></filter>
  </defs>
  <ellipse cx="190" cy="346" rx="128" ry="15" fill="#000" opacity=".58" filter="url(#gSoft)"/>
  <ellipse cx="182" cy="348" rx="150" ry="18" fill="${p.glow}" opacity=".13" filter="url(#gSoft)"/>

  <!-- kaki belakang -->
  <path d="M226 248 C 260 258 286 284 296 314 L 330 320 C 341 324 339 339 326 340 L 270 340 C 250 326 228 304 212 282 Z" fill="${p.dark}"/>
  <path d="M296 318 C 308 322 318 324 330 324" fill="none" stroke="${p.skin}" stroke-opacity=".4" stroke-width="2"/>

  <!-- tubuh bungkuk -->
  <path d="M154 190 C 178 152 226 142 262 168 C 292 192 298 242 276 286 C 254 316 204 316 176 292 C 148 268 136 222 154 190 Z" fill="url(#gBody)"/>
  <path d="M236 160 C 272 172 294 206 290 250" fill="none" stroke="${p.glow}" stroke-opacity=".3" stroke-width="2.4"/>
  <path d="M210 150 C 242 146 274 164 288 192 L 270 204 L 252 186 L 236 200 L 218 180 Z" fill="url(#gCloth)"/>

  <!-- kalung gigi -->
  <g fill="${p.metal}" opacity=".85">
    <path d="M178 206 L 182 220 L 188 208 Z"/><path d="M196 210 L 200 226 L 206 211 Z"/><path d="M214 211 L 218 226 L 224 210 Z"/><path d="M232 206 L 236 220 L 242 204 Z"/>
  </g>
  <path d="M174 202 C 194 216 224 214 246 200" fill="none" stroke="#16110d" stroke-width="2.2"/>

  <!-- kain pinggang -->
  <path d="M196 278 C 226 288 262 282 282 262 L 300 302 L 276 290 L 262 322 L 246 296 L 226 328 L 212 298 L 188 312 Z" fill="url(#gCloth)"/>
  <path d="M204 284 C 232 290 262 284 280 268" fill="none" stroke="${p.metal}" stroke-opacity=".4" stroke-width="2"/>

  <!-- kaki depan -->
  <path d="M192 286 C 180 308 162 322 128 326 L 130 342 L 202 342 C 218 326 222 306 220 286 Z" fill="url(#gBody)"/>
  <g fill="${p.metal}"><path d="M130 327 L 112 330 L 128 334 Z"/><path d="M126 335 L 106 339 L 128 341 Z"/></g>

  <!-- telinga besar -->
  <path d="M196 96 C 232 92 276 66 308 30 C 294 74 268 108 236 126 Z" fill="url(#gHead)"/>
  <path d="M220 100 C 248 86 272 66 290 46 C 276 74 258 94 236 110 Z" fill="${p.dark}" opacity=".55"/>
  <path d="M204 94 C 236 88 272 66 302 36" fill="none" stroke="${p.glow}" stroke-opacity=".45" stroke-width="2"/>
  ${crest}

  <!-- kepala -->
  <path d="M132 122 C 134 90 166 70 200 80 C 230 88 244 116 236 146 C 228 176 198 192 164 184 C 138 176 124 152 132 122 Z" fill="url(#gHead)"/>
  <!-- hidung panjang -->
  <path d="M136 134 C 114 138 94 150 80 168 C 100 167 126 160 148 150 Z" fill="${p.skin}"/>
  <path d="M88 164 C 96 158 104 154 112 152" fill="none" stroke="${p.dark}" stroke-opacity=".6" stroke-width="2"/>
  <!-- alis & mata -->
  <path d="M142 120 C 156 110 176 110 192 120" fill="none" stroke="${p.dark}" stroke-width="5" stroke-linecap="round"/>
  <path d="M196 122 C 204 118 214 120 222 126" fill="none" stroke="${p.dark}" stroke-width="4" stroke-linecap="round"/>
  <path d="M142 128 L 168 123 L 166 140 L 147 142 Z" fill="#07060c"/>
  <path d="M182 126 L 200 129 L 195 142 L 182 140 Z" fill="#07060c"/>
  <circle cx="156" cy="131" r="5" fill="${p.eye}" filter="url(#gGlow)"/>
  <circle cx="189" cy="134" r="4" fill="${p.eye}" filter="url(#gGlow)"/>
  <rect x="154.5" y="127" width="2.2" height="8" rx="1.1" fill="#07060c"/><rect x="188" y="131" width="2" height="6" rx="1" fill="#07060c"/>
  ${paint}
  <!-- mulut -->
  <path d="M120 158 C 140 170 174 172 200 156 C 190 180 162 192 138 184 C 128 178 122 168 120 158 Z" fill="#07060c"/>
  <g fill="${p.metal}"><path d="M127 162 L 132 176 L 138 166 Z"/><path d="M150 172 L 155 187 L 163 173 Z"/><path d="M180 168 L 185 181 L 193 163 Z"/></g>
  <path d="M136 184 C 152 190 170 190 184 182" fill="none" stroke="${p.skinHi}" stroke-opacity=".35" stroke-width="2"/>

  ${pauldron}

  <!-- lengan depan + golok -->
  <path d="M196 196 C 178 190 158 206 148 228 L 170 256 L 198 232 Z" fill="url(#gBody)"/>
  <path d="M150 232 L 176 254 L 140 280 L 122 262 Z" fill="${p.skin}"/>
  <path d="M126 262 L 148 280" fill="none" stroke="${p.dark}" stroke-opacity=".65" stroke-width="3"/>
  <!-- bilah -->
  <path d="M112 262 L 132 282 L 66 340 L 42 318 Z" fill="url(#gBlade)"/>
  <path d="M126 280 L 52 332" fill="none" stroke="${p.glow}" stroke-width="2.6" opacity=".9" filter="url(#gGlow)"/>
  <path d="M118 268 L 74 316" fill="none" stroke="#fff" stroke-opacity=".4" stroke-width="1.4"/>
  <path d="M104 258 L 126 250 L 136 262 L 122 286 L 108 276 Z" fill="#2a2226" stroke="${p.metal}" stroke-opacity=".5" stroke-width="1.4"/>
  <circle cx="64" cy="336" r="3" fill="${p.glow}" filter="url(#gGlow)"/>
  <circle cx="54" cy="330" r="1.6" fill="${p.glow}"/><circle cx="74" cy="344" r="1.4" fill="${p.glow}"/>
  <!-- tangan -->
  <circle cx="128" cy="266" r="14" fill="url(#gHead)"/>
  <path d="M120 260 C 126 266 132 270 138 272" fill="none" stroke="${p.dark}" stroke-opacity=".7" stroke-width="2"/>
  </svg>`;
}

/* ---------------------------------------------------------------- ORC ---- */
function orcSVG(p, tier) {
  const horns = tier >= 2 ? `
    <path d="M148 76 C 128 62 112 44 108 20 C 130 34 150 48 166 64 Z" fill="url(#oHorn)"/>
    <path d="M204 66 C 222 50 238 34 246 10 C 252 36 242 62 224 80 Z" fill="url(#oHorn)"/>
    ${tier >= 3 ? `<path d="M108 22 C 102 14 102 8 106 2 C 114 10 120 20 124 32 Z" fill="url(#oHorn)"/>
    <path d="M246 12 C 252 6 258 2 264 2 C 260 12 252 22 244 30 Z" fill="url(#oHorn)"/>
    <path d="M126 44 C 112 42 100 36 90 26 M228 38 C 244 38 258 32 268 22" fill="none" stroke="${p.dark}" stroke-opacity=".5" stroke-width="2"/>` : ''}` : '';
  const cracks = tier >= 3 ? `
    <g fill="none" stroke="${p.glow}" stroke-width="2.6" stroke-linecap="round" opacity=".85" filter="url(#oGlow)">
      <path d="M176 214 C 190 232 178 246 196 262"/><path d="M286 200 C 300 216 290 232 306 246"/>
      <path d="M262 288 C 276 302 268 318 284 330"/><path d="M204 306 C 218 320 208 334 222 346"/>
    </g>` : '';
  return `<svg viewBox="0 0 420 420" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Orc">
  <defs>
    <linearGradient id="oBody" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="${p.skin}"/><stop offset=".55" stop-color="${p.dark}"/><stop offset="1" stop-color="#07080b"/></linearGradient>
    <linearGradient id="oSkin" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="${p.skinHi}"/><stop offset=".6" stop-color="${p.skin}"/><stop offset="1" stop-color="${p.dark}"/></linearGradient>
    <linearGradient id="oArmor" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="${p.armorHi}"/><stop offset="1" stop-color="${p.armor}"/></linearGradient>
    <linearGradient id="oMetal" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#f0eee6"/><stop offset=".45" stop-color="${p.metal}"/><stop offset="1" stop-color="#2c3038"/></linearGradient>
    <linearGradient id="oHorn" x1="0" y1="1" x2="0" y2="0"><stop offset="0" stop-color="${p.dark}"/><stop offset=".5" stop-color="${p.metal}"/><stop offset="1" stop-color="#f4ead2"/></linearGradient>
    <linearGradient id="oBlade" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#f4f1e8"/><stop offset=".45" stop-color="${p.metal}"/><stop offset="1" stop-color="#333840"/></linearGradient>
    <linearGradient id="oCloth" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${p.cloth}"/><stop offset="1" stop-color="#0c080a"/></linearGradient>
    <filter id="oGlow" x="-80%" y="-80%" width="260%" height="260%"><feGaussianBlur stdDeviation="5" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
    <filter id="oSoft" x="-60%" y="-60%" width="220%" height="220%"><feGaussianBlur stdDeviation="12"/></filter>
  </defs>
  <ellipse cx="222" cy="400" rx="152" ry="18" fill="#000" opacity=".58" filter="url(#oSoft)"/>
  <ellipse cx="210" cy="402" rx="170" ry="20" fill="${p.glow}" opacity=".14" filter="url(#oSoft)"/>

  <!-- kaki belakang -->
  <path d="M236 300 C 260 322 286 348 296 372 L 352 376 C 367 380 366 396 350 398 L 286 398 C 262 380 238 352 218 322 Z" fill="${p.dark}"/>
  <g fill="${p.bone}"><path d="M350 377 L 370 380 L 350 384 Z"/><path d="M344 387 L 366 390 L 346 394 Z"/></g>

  <!-- tubuh -->
  <path d="M124 190 C 158 146 250 132 304 162 C 346 190 360 254 338 312 C 316 362 256 382 206 362 C 154 340 114 278 124 190 Z" fill="url(#oBody)"/>
  <path d="M160 166 C 200 148 264 150 304 178 C 322 192 334 212 338 236 C 290 200 218 198 140 232 C 146 206 152 182 160 166 Z" fill="${p.skinHi}" opacity=".24"/>
  <path d="M212 228 C 240 246 286 246 316 224 M206 274 C 236 290 284 288 318 268 M212 316 C 240 328 282 326 310 308" fill="none" stroke="${p.dark}" stroke-opacity=".6" stroke-width="3" stroke-linecap="round"/>
  <path d="M262 232 L 262 348" stroke="${p.dark}" stroke-opacity=".45" stroke-width="3"/>
  <path d="M168 210 C 184 218 196 232 200 250 M296 190 C 314 196 330 214 340 238" fill="none" stroke="${p.skinHi}" stroke-opacity=".35" stroke-width="2.4" stroke-linecap="round"/>
  ${cracks}

  <!-- sabuk & tengkorak -->
  <path d="M180 320 C 224 344 288 340 330 306 L 344 334 C 302 372 228 374 176 346 Z" fill="url(#oArmor)"/>
  <path d="M182 324 C 226 348 288 344 330 312" fill="none" stroke="${p.metal}" stroke-opacity=".35" stroke-width="1.6"/>
  <ellipse cx="262" cy="344" rx="17" ry="15" fill="${p.bone}"/>
  <ellipse cx="256" cy="342" rx="4" ry="5" fill="#0a0809"/><ellipse cx="267" cy="342" rx="4" ry="5" fill="#0a0809"/>
  <path d="M262 348 L 259 353 L 265 353 Z" fill="#0a0809"/>
  <path d="M256 356 L 256 360 M262 357 L 262 361 M268 356 L 267 360" stroke="#0a0809" stroke-width="1.6"/>

  <!-- kain pinggang -->
  <path d="M232 360 L 288 362 L 306 414 L 280 396 L 262 420 L 244 394 L 226 408 Z" fill="url(#oCloth)"/>
  <path d="M238 364 L 290 366" stroke="${p.metal}" stroke-opacity=".3" stroke-width="1.6"/>

  <!-- kaki depan -->
  <path d="M168 332 C 156 356 140 374 106 380 L 108 398 L 190 398 C 206 378 210 354 208 334 Z" fill="url(#oBody)"/>
  <path d="M100 396 L 194 396 L 194 400 L 100 402 Z" fill="${p.dark}"/>
  <path d="M150 352 L 184 346 L 192 370 L 160 380 Z" fill="url(#oArmor)" stroke="${p.armorHi}" stroke-width="1.2"/>
  <circle cx="172" cy="362" r="3" fill="${p.metal}"/>
  <path d="M152 356 L 132 346 L 154 370 Z" fill="url(#oMetal)"/>
  <g fill="${p.bone}"><path d="M106 381 L 88 385 L 108 388 Z"/><path d="M112 392 L 96 397 L 118 398 Z"/></g>

  <!-- kepala -->
  <path d="M126 104 L 106 92 L 130 120 Z" fill="${p.skin}"/>
  <path d="M228 108 L 248 98 L 230 124 Z" fill="${p.skin}"/>
  <path d="M124 108 C 128 76 162 58 196 68 C 226 78 238 106 230 136 L 206 150 L 160 148 L 132 138 Z" fill="url(#oSkin)"/>
  <path d="M132 126 C 150 142 192 146 224 128 L 218 152 C 192 168 154 162 136 146 Z" fill="${p.dark}"/>
  <path d="M144 142 C 140 124 148 110 158 100 C 158 118 160 132 164 144 Z" fill="${p.bone}"/>
  <path d="M196 144 C 198 126 208 112 218 104 C 212 122 210 136 208 146 Z" fill="${p.bone}"/>
  <path d="M176 146 L 179 155 L 183 147 Z M188 146 L 191 154 L 194 145 Z" fill="${p.bone}"/>
  <path d="M132 96 C 150 88 178 90 198 102" fill="none" stroke="${p.dark}" stroke-width="7" stroke-linecap="round"/>
  <path d="M206 102 C 214 98 222 98 230 102" fill="none" stroke="${p.dark}" stroke-width="5" stroke-linecap="round"/>
  <path d="M140 104 L 164 102 L 160 116 L 144 116 Z" fill="#07060b"/>
  <path d="M180 104 L 202 106 L 196 118 L 182 116 Z" fill="#07060b"/>
  <circle cx="152" cy="109" r="4.6" fill="${p.eye}" filter="url(#oGlow)"/>
  <circle cx="190" cy="111" r="4.2" fill="${p.eye}" filter="url(#oGlow)"/>
  <rect x="150.5" y="104" width="2.4" height="10" rx="1.2" fill="#07060b"/><rect x="188.6" y="106.5" width="2.2" height="9" rx="1.1" fill="#07060b"/>
  <path d="M164 118 C 170 113 182 113 188 118" fill="none" stroke="${p.dark}" stroke-opacity=".65" stroke-width="2.4"/>
  <!-- helm -->
  <path d="M138 82 C 148 58 186 50 214 66 L 208 84 C 186 74 162 78 150 92 Z" fill="url(#oArmor)" stroke="${p.armorHi}" stroke-width="1.4"/>
  <path d="M152 72 C 168 64 190 64 206 70" fill="none" stroke="${p.metal}" stroke-opacity=".55" stroke-width="2"/>
  <circle cx="158" cy="76" r="2.2" fill="${p.metal}"/><circle cx="196" cy="72" r="2.2" fill="${p.metal}"/>
  ${horns}

  <!-- bahu kiri besar -->
  <path d="M96 192 C 98 162 132 146 166 160 L 170 202 L 138 226 L 102 216 Z" fill="url(#oArmor)"/>
  <path d="M104 184 C 108 166 130 156 152 162 L 146 184 L 116 198 Z" fill="${p.armorHi}" opacity=".6"/>
  <path d="M114 164 L 92 124 L 132 154 Z" fill="url(#oMetal)"/>
  <path d="M142 150 L 146 112 L 166 152 Z" fill="url(#oMetal)"/>
  <path d="M100 180 L 78 160 L 104 168 Z" fill="url(#oMetal)"/>
  <path d="M98 194 C 102 172 128 154 160 160" fill="none" stroke="${p.skinHi}" stroke-opacity=".35" stroke-width="2"/>
  <circle cx="158" cy="196" r="3" fill="${p.metal}"/><circle cx="112" cy="210" r="3" fill="${p.metal}"/>

  <!-- bahu kanan -->
  <path d="M282 160 C 314 150 346 164 354 194 L 324 206 L 292 194 Z" fill="url(#oArmor)"/>
  <path d="M322 158 L 332 132 L 344 162 Z" fill="url(#oMetal)"/>
  <path d="M288 160 C 314 154 338 166 350 190" fill="none" stroke="${p.glow}" stroke-opacity=".3" stroke-width="2.2"/>

  <!-- lengan depan -->
  <path d="M120 206 C 98 224 92 258 102 288 L 134 294 L 150 242 Z" fill="url(#oBody)"/>
  <path d="M94 264 L 142 252 L 150 302 L 112 318 L 92 296 Z" fill="url(#oArmor)"/>
  <path d="M100 270 L 138 260 L 142 286 L 108 298 Z" fill="${p.armorHi}" opacity=".5"/>
  <circle cx="110" cy="272" r="2.6" fill="${p.metal}"/><circle cx="132" cy="267" r="2.6" fill="${p.metal}"/><circle cx="118" cy="304" r="2.6" fill="${p.metal}"/>
  <circle cx="112" cy="322" r="20" fill="url(#oSkin)"/>
  <path d="M100 312 C 108 320 118 324 128 326 M100 324 C 108 330 116 332 124 334" fill="none" stroke="${p.dark}" stroke-opacity=".7" stroke-width="2.2" stroke-linecap="round"/>

  <!-- golok raksasa -->
  <line x1="140" y1="350" x2="58" y2="250" stroke="#33241c" stroke-width="12" stroke-linecap="round"/>
  <path d="M72 238 L 88 254 M82 252 L 98 268 M92 266 L 108 282" stroke="${p.metal}" stroke-opacity=".55" stroke-width="2.4"/>
  <circle cx="142" cy="352" r="8" fill="url(#oMetal)"/>
  <path d="M60 250 C 52 226 42 202 30 180 L 14 186 C 6 212 0 240 4 266 C 8 280 20 290 36 290 C 46 282 54 272 66 262 Z" fill="url(#oBlade)"/>
  <path d="M58 248 C 50 224 40 200 28 182" fill="none" stroke="#fff" stroke-opacity=".4" stroke-width="1.6"/>
  <path d="M14 186 C 6 212 0 240 4 266 C 8 280 20 290 36 290" fill="none" stroke="${p.glow}" stroke-width="2.8" opacity=".9" filter="url(#oGlow)"/>
  <path d="M44 208 L 56 214 M34 228 L 48 232 M26 250 L 40 252" stroke="${p.dark}" stroke-opacity=".55" stroke-width="2.2" stroke-linecap="round"/>
  <circle cx="56" cy="196" r="2.4" fill="${p.metal}"/><circle cx="46" cy="212" r="2.4" fill="${p.metal}"/>
  </svg>`;
}

/* ----------------------------------------------------------- QUEEN SLIME -- */
function queenSlimeSVG(p) {
  return `<svg viewBox="0 0 440 380" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Queen Slime">
  <defs>
    <radialGradient id="qBody" cx=".36" cy=".22" r=".88"><stop offset="0" stop-color="${p.a}"/><stop offset=".42" stop-color="${p.b}"/><stop offset="1" stop-color="${p.c}"/></radialGradient>
    <radialGradient id="qCore" cx=".5" cy=".5" r=".5"><stop offset="0" stop-color="${p.core}"/><stop offset=".45" stop-color="${p.core}" stop-opacity=".75"/><stop offset="1" stop-color="${p.glow}" stop-opacity="0"/></radialGradient>
    <linearGradient id="qCrown" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#f7d57e"/><stop offset=".5" stop-color="#c08a3a"/><stop offset="1" stop-color="#6e4318"/></linearGradient>
    <linearGradient id="qCrownHi" x1="0" y1="1" x2="0" y2="0"><stop offset="0" stop-color="#c08a3a"/><stop offset=".55" stop-color="#ffe7a0"/><stop offset="1" stop-color="#f7d57e"/></linearGradient>
    <radialGradient id="qDrop" cx=".35" cy=".3" r=".75"><stop offset="0" stop-color="#fff" stop-opacity=".85"/><stop offset=".45" stop-color="${p.a}"/><stop offset="1" stop-color="${p.b}"/></radialGradient>
    <filter id="qGlow" x="-80%" y="-80%" width="260%" height="260%"><feGaussianBlur stdDeviation="7" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
    <filter id="qSoft" x="-60%" y="-60%" width="220%" height="220%"><feGaussianBlur stdDeviation="13"/></filter>
  </defs>
  <ellipse cx="220" cy="346" rx="160" ry="22" fill="#000" opacity=".58" filter="url(#qSoft)"/>
  <ellipse cx="220" cy="352" rx="186" ry="26" fill="${p.glow}" opacity=".3" filter="url(#qSoft)"/>

  <!-- tetesan melayang -->
  <g filter="url(#qGlow)">
    <circle cx="70" cy="170" r="7" fill="url(#qDrop)"/><circle cx="372" cy="150" r="5.5" fill="url(#qDrop)"/>
    <circle cx="398" cy="238" r="6.5" fill="url(#qDrop)"/><circle cx="104" cy="112" r="4.5" fill="url(#qDrop)"/>
    <circle cx="356" cy="86" r="4" fill="url(#qDrop)"/><circle cx="46" cy="238" r="4.5" fill="url(#qDrop)"/>
  </g>

  <!-- tendril & genangan -->
  <path d="M62 318 C 52 342 58 362 74 366 C 90 362 88 340 82 316 Z" fill="${p.b}"/>
  <path d="M346 314 C 350 336 358 352 372 350 C 382 344 376 326 368 312 Z" fill="${p.b}"/>
  <path d="M26 330 C 12 322 22 300 56 292 L 384 300 C 414 308 424 326 410 336 C 356 364 92 364 26 330 Z" fill="${p.c}" opacity=".95"/>

  <!-- tubuh -->
  <path d="M26 330 C 12 322 22 300 56 292 C 86 270 96 226 128 198 C 154 140 198 100 242 98 C 302 96 352 138 364 200 C 398 222 416 264 408 298 C 428 316 418 336 384 342 C 318 362 96 362 26 330 Z" fill="url(#qBody)"/>
  <path d="M28 332 C 96 360 320 364 398 338" fill="none" stroke="${p.glow}" stroke-opacity=".3" stroke-width="2.4"/>

  <!-- permata di dalam gel -->
  <g filter="url(#qGlow)">
    <path d="M116 258 L 128 272 L 116 286 L 104 272 Z" fill="${p.gem}" opacity=".9"/>
    <path d="M326 252 L 336 264 L 326 276 L 316 264 Z" fill="${p.core}" opacity=".85"/>
    <path d="M160 306 L 168 314 L 160 322 L 152 314 Z" fill="${p.glow}" opacity=".8"/>
    <path d="M292 302 L 299 310 L 292 318 L 285 310 Z" fill="${p.gem}" opacity=".8"/>
  </g>
  <path d="M112 262 L 118 268" stroke="#fff" stroke-opacity=".6" stroke-width="2" stroke-linecap="round"/>
  <path d="M322 256 L 327 261" stroke="#fff" stroke-opacity=".6" stroke-width="1.6" stroke-linecap="round"/>

  <!-- inti cahaya -->
  <ellipse cx="222" cy="226" rx="92" ry="70" fill="url(#qCore)" filter="url(#qGlow)"/>
  <path d="M192 232 C 198 208 228 194 258 204 C 236 208 218 222 214 244 C 230 254 250 250 266 240 C 254 264 214 270 194 250 Z" fill="${p.core}" opacity=".8"/>
  <ellipse cx="222" cy="228" rx="26" ry="20" fill="#fff" opacity=".22"/>

  <!-- kilau -->
  <path d="M110 192 C 146 142 198 120 254 122" fill="none" stroke="#fff" stroke-opacity=".34" stroke-width="9" stroke-linecap="round"/>
  <ellipse cx="96" cy="244" rx="8" ry="11" fill="none" stroke="#fff" stroke-opacity=".26" stroke-width="2.2"/>
  <ellipse cx="330" cy="128" rx="5" ry="7" fill="none" stroke="#fff" stroke-opacity=".28" stroke-width="1.8"/>
  <circle cx="288" cy="116" r="4" fill="#fff" opacity=".25"/>
  <circle cx="140" cy="154" r="3" fill="#fff" opacity=".3"/>

  <!-- mata -->
  <path d="M140 228 C 158 214 186 214 202 228 C 186 246 158 248 140 234 Z" fill="#08060d"/>
  <path d="M268 226 C 284 212 312 214 326 228 C 312 246 286 248 268 234 Z" fill="#08060d"/>
  <ellipse cx="172" cy="231" rx="11" ry="13" fill="${p.eye}" filter="url(#qGlow)"/>
  <ellipse cx="296" cy="230" rx="11" ry="13" fill="${p.eye}" filter="url(#qGlow)"/>
  <rect x="169" y="220" width="6" height="22" rx="3" fill="#08060d"/><rect x="293" y="219" width="6" height="22" rx="3" fill="#08060d"/>
  <circle cx="167" cy="227" r="2.6" fill="#fff"/><circle cx="291" cy="226" r="2.6" fill="#fff"/>
  <!-- mata ketiga -->
  <path d="M220 178 C 228 168 240 168 248 178 C 240 190 228 190 220 178 Z" fill="#08060d"/>
  <ellipse cx="234" cy="179" rx="4.5" ry="6.5" fill="${p.eye}" filter="url(#qGlow)"/>
  <rect x="232.6" y="173.5" width="2.8" height="11" rx="1.4" fill="#08060d"/>

  <!-- mulut -->
  <path d="M194 270 C 212 282 238 282 256 270 C 246 292 220 298 200 286 Z" fill="#08060d"/>
  <path d="M198 276 L 203 286 L 208 280 Z M246 278 L 242 288 L 237 281 Z" fill="${p.core}"/>

  <!-- mahkota -->
  <g transform="rotate(-7 236 96)">
    <path d="M172 92 L 172 46 L 202 76 L 226 30 L 248 72 L 280 38 L 298 86 Z" fill="url(#qCrownHi)" stroke="${p.crownDark}" stroke-opacity=".55" stroke-width="1.4"/>
    <path d="M176 74 L 190 84 M208 74 L 216 84 M240 68 L 240 82 M262 68 L 256 82 M284 62 L 280 82" stroke="${p.crownDark}" stroke-opacity=".5" stroke-width="1.6"/>
    <path d="M170 90 L 300 84 L 304 112 L 174 118 Z" fill="url(#qCrown)" stroke="${p.crownDark}" stroke-opacity=".65" stroke-width="1.4"/>
    <path d="M174 100 L 302 94" stroke="#fff3c4" stroke-opacity=".45" stroke-width="1.6"/>
    <circle cx="172" cy="44" r="6" fill="url(#qCrown)"/><circle cx="226" cy="28" r="7" fill="url(#qCrown)"/>
    <circle cx="280" cy="36" r="6" fill="url(#qCrown)"/><circle cx="250" cy="34" r="4" fill="url(#qCrown)"/>
    <circle cx="204" cy="104" r="6" fill="${p.gem}"/><circle cx="238" cy="101" r="7" fill="${p.core}"/><circle cx="272" cy="98" r="5.5" fill="#9a7bff"/>
    <circle cx="202" cy="102" r="2" fill="#fff" opacity=".8"/><circle cx="236" cy="99" r="2.2" fill="#fff" opacity=".8"/><circle cx="270" cy="96" r="1.8" fill="#fff" opacity=".7"/>
    <path d="M172 112 C 184 128 204 126 218 110 C 204 118 186 118 172 112 Z" fill="${p.b}" opacity=".92"/>
  </g>

  <!-- rim -->
  <path d="M246 98 C 302 98 350 140 364 200 C 396 220 414 262 408 298" fill="none" stroke="${p.a}" stroke-opacity=".5" stroke-width="2.6"/>
  </svg>`;
}

/* ----------------------------------------------------------- GOBLIN LORD -- */
function goblinLordSVG(p) {
  return `<svg viewBox="0 0 400 400" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Goblin Lord">
  <defs>
    <linearGradient id="glBody" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="${p.skinHi}"/><stop offset=".5" stop-color="${p.skin}"/><stop offset="1" stop-color="${p.dark}"/></linearGradient>
    <linearGradient id="glCape" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="${p.capeHi}"/><stop offset=".55" stop-color="${p.cape}"/><stop offset="1" stop-color="#0e0814"/></linearGradient>
    <linearGradient id="glBlade" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#f4fffa"/><stop offset=".5" stop-color="${p.blade}"/><stop offset="1" stop-color="#2e5e52"/></linearGradient>
    <linearGradient id="glGold" x1="0" y1="1" x2="0" y2="0"><stop offset="0" stop-color="#7a5a2e"/><stop offset=".55" stop-color="${p.metal}"/><stop offset="1" stop-color="#f6e3ae"/></linearGradient>
    <linearGradient id="glFur" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#3a2a3c"/><stop offset="1" stop-color="#150e1c"/></linearGradient>
    <filter id="glGlow" x="-80%" y="-80%" width="260%" height="260%"><feGaussianBlur stdDeviation="6" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
    <filter id="glSoft" x="-60%" y="-60%" width="220%" height="220%"><feGaussianBlur stdDeviation="12"/></filter>
  </defs>
  <ellipse cx="204" cy="380" rx="122" ry="17" fill="#000" opacity=".58" filter="url(#glSoft)"/>
  <ellipse cx="200" cy="382" rx="150" ry="20" fill="${p.glow}" opacity=".15" filter="url(#glSoft)"/>

  <!-- jubah -->
  <path d="M196 128 C 256 116 312 150 356 206 C 378 246 384 308 370 358 L 340 342 L 322 378 L 294 344 L 266 372 L 240 326 L 216 262 Z" fill="url(#glCape)"/>
  <path d="M236 150 C 276 186 304 250 316 330 M288 164 C 322 208 342 268 346 332" fill="none" stroke="#0e0814" stroke-opacity=".55" stroke-width="3"/>
  <path d="M204 128 C 258 120 312 152 354 206 C 375 244 382 304 370 352" fill="none" stroke="${p.glow}" stroke-opacity=".3" stroke-width="2.6"/>
  <path d="M330 250 C 348 280 352 320 344 352" fill="none" stroke="${p.capeHi}" stroke-opacity=".5" stroke-width="2"/>

  <!-- kaki belakang -->
  <path d="M214 282 C 238 304 252 332 258 366 L 292 372 L 290 384 L 226 384 L 206 326 Z" fill="${p.dark}"/>
  <g fill="${p.metal}"><path d="M286 372 L 304 376 L 288 380 Z"/><path d="M280 380 L 298 384 L 282 386 Z"/></g>

  <!-- tubuh -->
  <path d="M172 168 C 200 148 240 150 262 176 C 282 206 282 256 264 300 C 246 322 208 322 188 300 C 166 272 158 212 172 168 Z" fill="url(#glBody)"/>
  <path d="M242 176 C 268 200 274 248 258 292" fill="none" stroke="${p.glow}" stroke-opacity=".3" stroke-width="2.4"/>

  <!-- dada berpelat -->
  <path d="M186 190 C 208 178 242 180 258 194 L 252 250 L 232 262 L 212 246 L 190 248 Z" fill="${p.cloth}" stroke="${p.metal}" stroke-opacity=".35" stroke-width="1.4"/>
  <path d="M196 206 C 212 200 232 200 248 208 M194 222 C 212 216 234 216 250 224 M196 238 C 212 232 230 232 246 240" fill="none" stroke="${p.bone}" stroke-opacity=".55" stroke-width="2" stroke-linecap="round"/>
  <path d="M218 182 L 226 192 L 218 204 L 210 192 Z" fill="${p.glow}" filter="url(#glGlow)"/>

  <!-- sabuk & kain -->
  <path d="M188 296 L 266 294 L 270 314 L 186 318 Z" fill="#161016"/>
  <circle cx="226" cy="305" r="8" fill="url(#glGold)"/><circle cx="226" cy="305" r="3" fill="${p.glow}" filter="url(#glGlow)"/>
  <path d="M206 316 L 252 316 L 258 384 L 240 364 L 226 392 L 212 364 L 198 380 Z" fill="url(#glCape)"/>
  <path d="M208 318 L 252 318" stroke="${p.metal}" stroke-opacity=".4" stroke-width="1.6"/>

  <!-- kaki depan -->
  <path d="M184 304 C 174 330 160 352 138 364 L 140 380 L 204 380 C 214 356 216 330 214 306 Z" fill="url(#glBody)"/>
  <path d="M136 366 L 204 368 L 206 382 L 134 382 Z" fill="${p.dark}"/>
  <g fill="${p.metal}"><path d="M138 368 L 120 374 L 138 376 Z"/><path d="M138 376 L 122 382 L 140 382 Z"/></g>
  <path d="M184 336 L 206 332 L 212 354 L 190 360 Z" fill="${p.cloth}" stroke="${p.metal}" stroke-opacity=".45" stroke-width="1.2"/>

  <!-- tanduk rusa -->
  <g fill="none" stroke="${p.bone}" stroke-width="7" stroke-linecap="round" stroke-linejoin="round">
    <path d="M156 86 C 136 68 118 44 108 12"/>
    <path d="M132 62 C 114 56 100 46 90 32"/>
    <path d="M120 42 C 108 32 102 20 100 8"/>
    <path d="M222 82 C 244 60 264 36 286 12"/>
    <path d="M248 54 C 266 50 284 40 298 26"/>
    <path d="M264 34 C 280 24 290 14 294 4"/>
  </g>
  <g fill="none" stroke="${p.dark}" stroke-opacity=".45" stroke-width="2.2" stroke-linecap="round">
    <path d="M140 68 L 146 76 M128 50 L 134 58 M132 58 L 138 64 M236 62 L 242 70 M252 44 L 258 52"/>
  </g>

  <!-- kepala -->
  <path d="M142 122 C 144 90 174 70 206 78 C 234 86 246 112 238 142 C 228 168 200 182 170 174 C 148 166 138 146 142 122 Z" fill="url(#glBody)"/>
  <path d="M146 132 C 124 134 102 144 86 160 C 106 160 130 156 154 148 Z" fill="${p.skin}"/>
  <path d="M120 154 C 130 150 140 147 150 146" fill="none" stroke="${p.dark}" stroke-opacity=".6" stroke-width="2"/>
  <path d="M142 122 C 158 110 180 110 198 122" fill="none" stroke="${p.dark}" stroke-width="6" stroke-linecap="round"/>
  <path d="M204 122 C 214 120 224 124 232 132" fill="none" stroke="${p.dark}" stroke-width="5" stroke-linecap="round"/>
  <path d="M146 128 L 174 124 L 170 142 L 150 144 Z" fill="#06050a"/>
  <path d="M188 126 L 210 130 L 204 144 L 188 142 Z" fill="#06050a"/>
  <circle cx="161" cy="132" r="5.4" fill="${p.eye}" filter="url(#glGlow)"/>
  <circle cx="198" cy="134" r="4.4" fill="${p.eye}" filter="url(#glGlow)"/>
  <rect x="159.6" y="127" width="2.4" height="9.5" rx="1.2" fill="#06050a"/><rect x="197" y="130.6" width="2.2" height="7.6" rx="1.1" fill="#06050a"/>
  <!-- lukisan perang -->
  <g fill="none" stroke="${p.glow}" stroke-width="2.2" stroke-linecap="round" opacity=".85" filter="url(#glGlow)">
    <path d="M146 148 L 164 154"/><path d="M172 150 L 190 146"/><path d="M214 148 L 228 142"/>
  </g>
  <!-- mulut -->
  <path d="M122 158 C 140 170 168 172 192 156 C 182 178 154 188 132 180 C 126 174 123 166 122 158 Z" fill="#06050a"/>
  <g fill="${p.bone}"><path d="M128 162 L 133 176 L 139 167 Z"/><path d="M150 172 L 155 186 L 163 174 Z"/><path d="M174 168 L 180 180 L 187 162 Z"/></g>

  <!-- mahkota ranting -->
  <path d="M152 84 L 164 62 L 180 78 L 196 54 L 212 76 L 228 62 L 238 88 L 226 94 L 152 90 Z" fill="url(#glGold)" stroke="#4a3418" stroke-opacity=".6" stroke-width="1.3"/>
  <path d="M154 82 L 164 66 L 178 80 L 196 58 L 210 78 L 226 66 L 236 86" fill="none" stroke="#fff3c8" stroke-opacity=".5" stroke-width="1.4"/>
  <circle cx="196" cy="74" r="5" fill="${p.glow}" filter="url(#glGlow)"/>
  <circle cx="196" cy="74" r="1.8" fill="#fff"/>

  <!-- mantel bulu -->
  <path d="M148 168 C 158 142 190 130 220 134 C 256 132 284 150 294 178 L 278 192 L 266 176 L 252 196 L 236 178 L 220 198 L 204 178 L 188 196 L 174 176 L 158 190 Z" fill="url(#glFur)"/>
  <path d="M164 166 C 180 152 200 146 220 146 M236 148 C 254 152 270 164 280 180" fill="none" stroke="#5a4460" stroke-opacity=".55" stroke-width="2" stroke-linecap="round"/>
  <path d="M152 168 C 162 144 190 132 218 134" fill="none" stroke="${p.skinHi}" stroke-opacity=".3" stroke-width="2"/>

  <!-- bahu tengkorak -->
  <g transform="translate(288 180)">
    <ellipse cx="0" cy="0" rx="19" ry="17" fill="${p.bone}"/>
    <ellipse cx="-7" cy="-2" rx="4.6" ry="5.6" fill="#08070c"/><ellipse cx="7" cy="-2" rx="4.6" ry="5.6" fill="#08070c"/>
    <path d="M0 4 L -3 10 L 3 10 Z" fill="#08070c"/>
    <path d="M-7 15 L -7 20 M-2 16 L -2 21 M3 16 L 3 21 M8 15 L 8 20" stroke="#08070c" stroke-width="1.8"/>
    <path d="M-14 -10 C -24 -20 -24 -32 -18 -38 C -14 -28 -8 -20 0 -16 Z" fill="${p.bone}"/>
    <path d="M14 -10 C 24 -20 24 -32 18 -38 C 14 -28 8 -20 0 -16 Z" fill="${p.bone}"/>
  </g>

  <!-- lengan depan -->
  <path d="M186 190 C 166 186 150 200 142 220 L 164 240 L 190 220 Z" fill="url(#glBody)"/>
  <path d="M146 214 L 170 238 L 136 262 L 118 244 Z" fill="${p.cloth}" stroke="${p.metal}" stroke-opacity=".45" stroke-width="1.4"/>
  <path d="M142 226 L 160 244" stroke="${p.metal}" stroke-opacity=".5" stroke-width="2"/>

  <!-- bilah arwah -->
  <path d="M118 246 C 92 250 62 276 42 320 C 72 302 102 288 132 280 L 138 262 Z" fill="url(#glBlade)"/>
  <path d="M112 258 C 90 268 68 288 50 312" fill="none" stroke="#fff" stroke-opacity=".45" stroke-width="1.5"/>
  <path d="M116 248 C 92 254 64 278 44 318" fill="none" stroke="${p.glow}" stroke-width="3" filter="url(#glGlow)"/>
  <g fill="none" stroke="${p.glow}" stroke-width="2.6" stroke-linecap="round" filter="url(#glGlow)" opacity=".85">
    <path d="M40 324 C 28 312 30 296 42 286"/><path d="M26 304 C 18 294 20 280 30 272"/><path d="M34 338 C 24 332 18 322 20 312"/>
  </g>
  <path d="M108 250 L 128 242 L 140 258 L 134 276 L 116 264 Z" fill="#2b2430" stroke="${p.metal}" stroke-opacity=".6" stroke-width="1.4"/>
  <circle cx="126" cy="258" r="3" fill="${p.glow}" filter="url(#glGlow)"/>
  <circle cx="124" cy="250" r="14" fill="url(#glBody)"/>
  <path d="M116 244 C 122 250 128 254 134 256" fill="none" stroke="${p.dark}" stroke-opacity=".7" stroke-width="2"/>

  <!-- percikan arwah -->
  <g fill="${p.glow}" filter="url(#glGlow)">
    <circle cx="44" cy="266" r="2.2"/><circle cx="62" cy="238" r="1.6"/><circle cx="88" cy="296" r="1.8"/>
    <circle cx="30" cy="286" r="1.4"/><circle cx="330" cy="310" r="2"/><circle cx="308" cy="200" r="1.6"/>
  </g>
  <path d="M240 102 C 250 116 246 136 238 148" fill="none" stroke="${p.glow}" stroke-opacity=".35" stroke-width="2.2"/>
  </svg>`;
}

/* -------------------------------------------------------------- ORC LORD -- */
function orcLordSVG(p) {
  return `<svg viewBox="0 0 460 460" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Orc Lord">
  <defs>
    <linearGradient id="olBody" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="${p.skin}"/><stop offset=".5" stop-color="${p.dark}"/><stop offset="1" stop-color="#080406"/></linearGradient>
    <linearGradient id="olHead" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="${p.skinHi}"/><stop offset=".55" stop-color="${p.skin}"/><stop offset="1" stop-color="${p.dark}"/></linearGradient>
    <linearGradient id="olArmor" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="${p.armorHi}"/><stop offset="1" stop-color="${p.armor}"/></linearGradient>
    <linearGradient id="olMetal" x1="0" y1="1" x2="1" y2="0"><stop offset="0" stop-color="#6b4c28"/><stop offset=".55" stop-color="${p.metal}"/><stop offset="1" stop-color="#f8e4b4"/></linearGradient>
    <linearGradient id="olHorn" x1="0" y1="1" x2="0" y2="0"><stop offset="0" stop-color="#2a1a1e"/><stop offset=".55" stop-color="#a88a62"/><stop offset="1" stop-color="#f0dcae"/></linearGradient>
    <linearGradient id="olBlade" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#fff3da"/><stop offset=".45" stop-color="${p.metal}"/><stop offset="1" stop-color="#4a3a30"/></linearGradient>
    <linearGradient id="olCloth" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${p.cloth}"/><stop offset="1" stop-color="#100508"/></linearGradient>
    <linearGradient id="olCape" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#5e1c24"/><stop offset=".5" stop-color="${p.cloth}"/><stop offset="1" stop-color="#110508"/></linearGradient>
    <filter id="olGlow" x="-80%" y="-80%" width="260%" height="260%"><feGaussianBlur stdDeviation="6" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
    <filter id="olSoft" x="-60%" y="-60%" width="220%" height="220%"><feGaussianBlur stdDeviation="15"/></filter>
  </defs>
  <ellipse cx="232" cy="438" rx="176" ry="24" fill="#000" opacity=".6" filter="url(#olSoft)"/>
  <ellipse cx="220" cy="442" rx="200" ry="26" fill="${p.glow}" opacity=".22" filter="url(#olSoft)"/>

  <!-- jubah -->
  <path d="M268 140 C 330 132 390 172 418 242 C 434 300 432 374 412 428 L 382 402 L 360 440 L 334 396 L 306 432 L 282 372 L 266 258 Z" fill="url(#olCape)"/>
  <path d="M300 150 C 344 188 372 260 380 350 M340 166 C 380 214 402 300 400 380" fill="none" stroke="#120608" stroke-opacity=".55" stroke-width="3.4"/>
  <path d="M272 140 C 332 134 390 172 416 242 C 432 298 430 370 414 422" fill="none" stroke="${p.glow}" stroke-opacity=".32" stroke-width="2.6"/>

  <!-- kaki belakang -->
  <path d="M258 322 C 284 344 310 376 320 404 L 386 408 C 404 412 404 432 384 434 L 310 432 C 286 414 260 380 240 344 Z" fill="${p.dark}"/>
  <path d="M302 382 L 348 392 L 372 424 L 330 420 Z" fill="url(#olArmor)"/>
  <path d="M308 388 L 342 396" fill="none" stroke="${p.armorHi}" stroke-opacity=".7" stroke-width="2"/>
  <g fill="${p.metal}"><path d="M384 409 L 408 414 L 386 418 Z"/><path d="M380 420 L 408 427 L 382 430 Z"/></g>

  <!-- tubuh -->
  <path d="M124 212 C 154 150 268 134 340 170 C 392 200 408 280 382 340 C 354 398 280 416 220 392 C 158 366 108 292 124 212 Z" fill="url(#olBody)"/>
  <path d="M160 180 C 200 152 276 150 326 178 C 350 194 368 220 376 250 C 322 214 236 208 138 244 C 142 222 150 198 160 180 Z" fill="${p.skinHi}" opacity=".24"/>
  <path d="M226 232 C 252 254 300 256 334 236 M218 292 C 252 312 300 312 336 290 M250 258 L 250 360 M286 262 L 286 362" fill="none" stroke="${p.dark}" stroke-opacity=".6" stroke-width="3.6" stroke-linecap="round"/>
  <path d="M170 226 C 184 244 180 262 196 278 M326 208 C 336 222 348 232 356 250 M196 320 C 208 332 206 346 218 356" fill="none" stroke="${p.skinHi}" stroke-opacity=".35" stroke-width="2.4" stroke-linecap="round"/>
  <g fill="none" stroke="${p.glow}" stroke-width="2.8" stroke-linecap="round" opacity=".9" filter="url(#olGlow)">
    <path d="M236 208 C 248 224 238 236 254 248"/><path d="M300 196 C 316 210 308 228 324 238"/>
    <path d="M336 286 C 350 298 344 312 358 320"/><path d="M196 300 C 208 314 200 328 212 340"/>
  </g>

  <!-- kaki depan -->
  <path d="M170 366 C 158 392 138 414 100 420 L 102 438 L 196 438 C 214 416 220 390 216 368 Z" fill="url(#olBody)"/>
  <path d="M152 390 L 192 384 L 202 414 L 162 424 Z" fill="url(#olArmor)" stroke="${p.metal}" stroke-opacity=".4" stroke-width="1.4"/>
  <path d="M160 398 L 140 388 L 162 418 Z" fill="url(#olMetal)"/>
  <circle cx="178" cy="404" r="3.4" fill="${p.metal}"/>
  <path d="M96 424 L 198 424 L 198 440 L 94 440 Z" fill="${p.dark}"/>
  <g fill="${p.metal}"><path d="M102 422 L 82 428 L 104 430 Z"/><path d="M106 434 L 88 442 L 112 440 Z"/></g>

  <!-- sabuk & tengkorak -->
  <path d="M180 346 C 228 374 302 370 352 330 L 366 362 C 312 406 228 408 174 374 Z" fill="url(#olArmor)"/>
  <path d="M182 350 C 228 378 300 374 350 334" fill="none" stroke="${p.metal}" stroke-opacity=".4" stroke-width="1.8"/>
  <ellipse cx="276" cy="372" rx="22" ry="18" fill="${p.bone}"/>
  <ellipse cx="268" cy="369" rx="5.4" ry="6.4" fill="#0a0608"/><ellipse cx="284" cy="369" rx="5.4" ry="6.4" fill="#0a0608"/>
  <path d="M276 375 L 272 382 L 280 382 Z" fill="#0a0608"/>
  <path d="M268 387 L 268 393 M274 388 L 274 394 M280 388 L 280 394 M286 386 L 285 392" stroke="#0a0608" stroke-width="2"/>
  <g fill="${p.metal}"><circle cx="212" cy="366" r="3.4"/><circle cx="232" cy="372" r="3.4"/><circle cx="320" cy="360" r="3.4"/><circle cx="340" cy="348" r="3.4"/></g>

  <!-- kain pinggang -->
  <path d="M238 392 L 314 394 L 334 458 L 302 434 L 282 462 L 258 430 L 236 448 Z" fill="url(#olCloth)"/>
  <path d="M240 398 L 314 400" stroke="${p.metal}" stroke-opacity=".45" stroke-width="1.8"/>

  <!-- bahu kanan (jauh) -->
  <path d="M306 168 C 344 152 386 172 394 212 L 362 230 L 324 214 Z" fill="url(#olArmor)"/>
  <path d="M352 158 L 362 128 L 378 164 Z" fill="url(#olMetal)"/>
  <path d="M376 172 L 402 148 L 398 188 Z" fill="url(#olMetal)"/>
  <path d="M312 168 C 342 158 374 172 388 204" fill="none" stroke="${p.glow}" stroke-opacity=".35" stroke-width="2.4"/>

  <!-- kepala -->
  <path d="M122 108 L 100 92 L 128 128 Z" fill="${p.skin}"/>
  <path d="M236 110 L 258 98 L 238 130 Z" fill="${p.skin}"/>
  <path d="M116 118 C 120 80 160 58 202 68 C 234 78 250 110 240 146 L 216 162 L 164 160 L 132 148 Z" fill="url(#olHead)"/>
  <path d="M132 134 C 152 152 200 156 236 136 L 230 164 C 200 180 160 174 138 158 Z" fill="${p.dark}"/>
  <path d="M142 150 C 134 124 144 102 162 90 C 160 114 162 134 170 152 Z" fill="${p.bone}"/>
  <path d="M198 154 C 202 128 214 108 230 98 C 222 122 218 142 216 156 Z" fill="${p.bone}"/>
  <path d="M144 142 C 140 124 146 108 158 98" fill="none" stroke="#fff" stroke-opacity=".35" stroke-width="1.6"/>
  <path d="M178 162 L 181 172 L 185 163 Z M190 162 L 193 171 L 197 161 Z" fill="${p.bone}"/>
  <path d="M130 96 C 150 86 180 88 202 102" fill="none" stroke="${p.dark}" stroke-width="8" stroke-linecap="round"/>
  <path d="M208 102 C 218 98 228 100 236 108" fill="none" stroke="${p.dark}" stroke-width="6" stroke-linecap="round"/>
  <path d="M136 102 L 162 100 L 158 116 L 142 116 Z" fill="#07060b"/>
  <path d="M178 102 L 202 106 L 196 120 L 180 118 Z" fill="#07060b"/>
  <circle cx="150" cy="108" r="5.2" fill="${p.eye}" filter="url(#olGlow)"/>
  <circle cx="191" cy="110" r="4.8" fill="${p.eye}" filter="url(#olGlow)"/>
  <rect x="148.4" y="102" width="2.8" height="12" rx="1.4" fill="#07060b"/><rect x="189.4" y="104.6" width="2.6" height="11" rx="1.3" fill="#07060b"/>
  <path d="M198 118 C 196 128 202 134 198 142" fill="none" stroke="${p.glow}" stroke-width="2.6" stroke-linecap="round" filter="url(#olGlow)"/>
  <path d="M160 118 C 168 112 184 112 192 118" fill="none" stroke="${p.dark}" stroke-opacity=".6" stroke-width="2.4"/>
  <!-- tanduk raksasa -->
  <path d="M124 96 C 96 84 72 60 58 18 C 86 38 114 54 146 72 Z" fill="url(#olHorn)"/>
  <path d="M120 84 C 98 72 80 52 66 26" fill="none" stroke="#f4e4c4" stroke-opacity=".32" stroke-width="2"/>
  <path d="M98 72 L 90 84 M80 54 L 72 64 M110 88 L 104 100 M132 76 L 128 90" fill="none" stroke="${p.dark}" stroke-opacity=".45" stroke-width="2"/>
  <path d="M218 76 C 248 58 270 32 284 2 C 290 36 270 72 240 104 Z" fill="url(#olHorn)"/>
  <path d="M232 70 C 252 54 268 34 278 12" fill="none" stroke="#f4e4c4" stroke-opacity=".32" stroke-width="2"/>
  <path d="M248 58 L 256 68 M262 40 L 272 48 M236 80 L 242 92" fill="none" stroke="${p.dark}" stroke-opacity=".45" stroke-width="2"/>
  <!-- mahkota besi -->
  <path d="M146 80 L 158 52 L 174 74 L 190 44 L 206 72 L 224 52 L 238 84 L 226 92 L 146 88 Z" fill="url(#olMetal)" stroke="#3a2412" stroke-opacity=".6" stroke-width="1.4"/>
  <path d="M150 76 L 158 58 L 172 78 L 190 50 L 204 76 L 222 58 L 234 82" fill="none" stroke="#fff3ce" stroke-opacity=".5" stroke-width="1.4"/>
  <circle cx="190" cy="70" r="5.6" fill="${p.glow}" filter="url(#olGlow)"/>
  <circle cx="190" cy="70" r="2" fill="${p.hot}"/>
  <circle cx="166" cy="82" r="2.8" fill="${p.metal}"/><circle cx="214" cy="82" r="2.8" fill="${p.metal}"/>

  <!-- bahu kiri raksasa -->
  <path d="M86 206 C 86 168 128 146 168 164 L 174 212 L 138 238 L 98 230 Z" fill="url(#olArmor)"/>
  <path d="M96 196 C 100 174 126 160 152 168 L 146 194 L 112 210 Z" fill="${p.armorHi}" opacity=".6"/>
  <path d="M104 168 L 78 120 L 124 156 Z" fill="url(#olMetal)"/>
  <path d="M136 154 L 142 104 L 166 154 Z" fill="url(#olMetal)"/>
  <path d="M158 160 L 180 124 L 184 170 Z" fill="url(#olMetal)"/>
  <path d="M90 200 C 96 172 128 152 166 164" fill="none" stroke="${p.glow}" stroke-opacity=".35" stroke-width="2.4"/>
  <circle cx="160" cy="206" r="3.6" fill="${p.metal}"/><circle cx="104" cy="220" r="3.6" fill="${p.metal}"/>

  <!-- lengan depan -->
  <path d="M128 228 C 96 240 80 274 86 310 L 122 324 L 148 262 Z" fill="url(#olBody)"/>
  <path d="M80 282 L 136 266 L 148 324 L 102 348 L 74 320 Z" fill="url(#olArmor)"/>
  <path d="M86 288 L 128 276 L 134 304 L 96 320 Z" fill="${p.armorHi}" opacity=".55"/>
  <path d="M84 312 L 138 300" fill="none" stroke="${p.glow}" stroke-opacity=".4" stroke-width="2" filter="url(#olGlow)"/>
  <circle cx="94" cy="318" r="3.2" fill="${p.metal}"/><circle cx="122" cy="294" r="3.2" fill="${p.metal}"/><circle cx="134" cy="318" r="3.2" fill="${p.metal}"/>

  <!-- kapak perang raksasa -->
  <g transform="translate(77.8 226.4) rotate(-18)">
    <rect x="-6" y="-30" width="12" height="238" rx="4" fill="#3a2318"/>
    <path d="M-6 90 L 6 90 M-6 112 L 6 112 M-6 134 L 6 134 M-6 156 L 6 156" stroke="${p.metal}" stroke-opacity=".55" stroke-width="3"/>
    <circle cx="0" cy="210" r="11" fill="url(#olMetal)"/><circle cx="0" cy="210" r="4" fill="#2a1810"/>
    <path d="M0 -52 L -9 -46 L 0 -96 L 9 -46 Z" fill="url(#olMetal)"/>
    <path d="M-8 -46 C -36 -56 -62 -34 -72 4 C -66 40 -38 62 -8 64 Z" fill="url(#olBlade)"/>
    <path d="M8 -46 C 36 -56 62 -34 72 4 C 66 40 38 62 8 64 Z" fill="url(#olBlade)"/>
    <path d="M-10 -47 C -37 -56 -62 -34 -72 4 C -66 40 -38 62 -10 64" fill="none" stroke="${p.glow}" stroke-width="3.2" filter="url(#olGlow)"/>
    <path d="M10 -47 C 37 -56 62 -34 72 4 C 66 40 38 62 10 64" fill="none" stroke="${p.glow}" stroke-width="3.2" filter="url(#olGlow)"/>
    <path d="M0 -94 L 0 -58" stroke="${p.hot}" stroke-width="2.6" filter="url(#olGlow)"/>
    <path d="M-12 -42 C -36 -48 -56 -28 -64 4 C -58 34 -36 54 -12 56" fill="none" stroke="#fff5de" stroke-opacity=".38" stroke-width="1.6"/>
    <path d="M12 -42 C 36 -48 56 -28 64 4 C 58 34 36 54 12 56" fill="none" stroke="#fff5de" stroke-opacity=".38" stroke-width="1.6"/>
    <g fill="none" stroke="${p.glow}" stroke-width="2.4" stroke-linecap="round" opacity=".9" filter="url(#olGlow)">
      <path d="M-30 -14 L -44 6 L -30 26"/><path d="M30 -14 L 44 6 L 30 26"/><path d="M-46 2 L -36 10 M46 2 L 36 10"/>
    </g>
    <rect x="-17" y="-54" width="34" height="116" rx="7" fill="url(#olArmor)" stroke="${p.metal}" stroke-opacity=".5" stroke-width="1.4"/>
    <path d="M-17 -20 L 17 -20 M-17 24 L 17 24" stroke="${p.metal}" stroke-opacity=".55" stroke-width="3"/>
    <circle cx="0" cy="-34" r="4" fill="${p.metal}"/><circle cx="0" cy="38" r="4" fill="${p.metal}"/>
  </g>

  <!-- tangan mencengkeram -->
  <circle cx="118" cy="350" r="24" fill="url(#olHead)"/>
  <path d="M102 340 C 112 350 124 354 136 356 M102 354 C 112 362 124 366 136 366 M108 368 C 116 374 124 376 132 376" fill="none" stroke="${p.dark}" stroke-opacity=".65" stroke-width="2.6" stroke-linecap="round"/>
  <path d="M104 334 C 112 326 126 326 136 332" fill="none" stroke="${p.hot}" stroke-opacity=".35" stroke-width="2.2"/>

  <!-- bara beterbangan -->
  <g fill="${p.hot}">
    <circle cx="34" cy="242" r="2.6" filter="url(#olGlow)"/><circle cx="60" cy="150" r="2.2" filter="url(#olGlow)"/>
    <circle cx="150" cy="196" r="2.2" filter="url(#olGlow)"/><circle cx="168" cy="128" r="1.8" filter="url(#olGlow)"/>
    <circle cx="22" cy="290" r="1.8"/><circle cx="108" cy="168" r="1.6"/><circle cx="70" cy="196" r="1.4"/>
    <circle cx="188" cy="230" r="1.6"/><circle cx="40" cy="210" r="1.4"/>
  </g>
  </svg>`;
}

/* ------------------------------------------------------------ PEMILIH ART -- */
function buildEnemyArt(enemy) {
  const tier = enemy.tier || 1;
  let svg = '', glow = '#ff8a3a';
  if (enemy.art === 'slime') {
    const p = PALETTES.slime[tier]; svg = slimeSVG(p, tier); glow = p.glow;
  } else if (enemy.art === 'goblin') {
    const p = PALETTES.goblin[tier]; svg = goblinSVG(p, tier); glow = p.glow;
  } else if (enemy.art === 'orc') {
    const p = PALETTES.orc[tier]; svg = orcSVG(p, tier); glow = p.glow;
  } else if (enemy.art === 'queen_slime') {
    const p = PALETTES.queen_slime; svg = queenSlimeSVG(p); glow = p.glow;
  } else if (enemy.art === 'goblin_lord') {
    const p = PALETTES.goblin_lord; svg = goblinLordSVG(p); glow = p.glow;
  } else if (enemy.art === 'orc_lord') {
    const p = PALETTES.orc_lord; svg = orcLordSVG(p); glow = p.glow;
  }
  const scales = ART_SCALE[enemy.art] || {};
  return { svg, glow, scale: scales[tier] || 1 };
}

/* ==========================================================================
   INTI — utilitas, efek, suara, log, HUD kecil
   ========================================================================== */
'use strict';

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
const ROMAN = ['0', 'I', 'II', 'III', 'IV', 'V', 'VI'];
const roman = (n) => ROMAN[n] || String(n);
const REDUCED = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
const T = (ms) => (REDUCED ? Math.min(ms, 30) : ms);
const wait = (ms) => new Promise((resolve) => setTimeout(resolve, T(ms)));
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const icon = (name) => `<svg aria-hidden="true"><use href="#i-${name}"/></svg>`;

let state = null;
let vis = { heroHp: 100, enemyHp: 0, enemyMax: 100, coin: 0 };
let locked = false;
let modal = null;
let enemyKey = '';
let bannerTimer = null;

/* ------------------------------------------------------------------ SUARA -- */
const SFX = (() => {
  let ctx = null;
  let enabled = true;
  try { enabled = localStorage.getItem('sumpah_abu_sound') !== '0'; } catch (e) { /* abaikan */ }
  function ac() {
    if (!ctx) {
      const C = window.AudioContext || window.webkitAudioContext;
      if (!C) return null;
      try { ctx = new C(); } catch (e) { return null; }
    }
    if (ctx.state === 'suspended') { try { ctx.resume(); } catch (e) { /* abaikan */ } }
    return ctx;
  }
  function tone({ f = 440, f2 = 0, t = 0.18, type = 'sine', g = 0.08, delay = 0 }) {
    if (!enabled) return;
    const a = ac(); if (!a) return;
    const o = a.createOscillator(); const gn = a.createGain();
    const t0 = a.currentTime + delay;
    o.type = type; o.frequency.setValueAtTime(Math.max(20, f), t0);
    if (f2) o.frequency.exponentialRampToValueAtTime(Math.max(20, f2), t0 + t);
    gn.gain.setValueAtTime(0.0001, t0);
    gn.gain.exponentialRampToValueAtTime(Math.max(0.0002, g), t0 + 0.014);
    gn.gain.exponentialRampToValueAtTime(0.0001, t0 + t);
    o.connect(gn); gn.connect(a.destination);
    o.start(t0); o.stop(t0 + t + 0.04);
  }
  function noise({ t = 0.16, g = 0.12, f = 1200, q = 0.8, delay = 0 }) {
    if (!enabled) return;
    const a = ac(); if (!a) return;
    const len = Math.max(1, Math.floor(a.sampleRate * t));
    const buf = a.createBuffer(1, len, a.sampleRate);
    const d = buf.getChannelData(0);
    for (let i = 0; i < len; i++) d[i] = (Math.random() * 2 - 1) * Math.pow(1 - i / len, 2.2);
    const src = a.createBufferSource(); src.buffer = buf;
    const bp = a.createBiquadFilter(); bp.type = 'bandpass'; bp.frequency.value = f; bp.Q.value = q;
    const gn = a.createGain(); gn.gain.value = g;
    src.connect(bp); bp.connect(gn); gn.connect(a.destination);
    src.start(a.currentTime + delay);
  }
  return {
    tone, noise,
    get enabled() { return enabled; },
    toggle() {
      enabled = !enabled;
      try { localStorage.setItem('sumpah_abu_sound', enabled ? '1' : '0'); } catch (e) { /* abaikan */ }
      if (enabled) tone({ f: 660, t: 0.09, type: 'triangle', g: 0.05 });
      return enabled;
    },
  };
})();

const sfx = {
  click: () => SFX.tone({ f: 320, f2: 220, t: 0.07, type: 'triangle', g: 0.045 }),
  slash: () => { SFX.noise({ t: 0.16, g: 0.13, f: 1800, q: 0.7 }); SFX.tone({ f: 880, f2: 260, t: 0.16, type: 'sawtooth', g: 0.03 }); },
  crit: () => { SFX.noise({ t: 0.22, g: 0.18, f: 2600, q: 0.6 }); SFX.tone({ f: 1320, f2: 440, t: 0.26, type: 'square', g: 0.04 }); },
  hit: () => { SFX.tone({ f: 130, f2: 45, t: 0.26, type: 'sine', g: 0.22 }); SFX.noise({ t: 0.14, g: 0.12, f: 320, q: 0.6 }); },
  guard: () => { SFX.tone({ f: 520, f2: 180, t: 0.16, type: 'triangle', g: 0.09 }); SFX.noise({ t: 0.1, g: 0.07, f: 700, q: 1 }); },
  perfect: () => { SFX.tone({ f: 1175, t: 0.5, g: 0.08 }); SFX.tone({ f: 1760, t: 0.7, g: 0.05, delay: 0.05 }); SFX.tone({ f: 2349, t: 0.8, g: 0.03, delay: 0.1 }); },
  heal: () => { [523, 659, 784, 1046].forEach((f, i) => SFX.tone({ f, t: 0.22, g: 0.055, delay: i * 0.07 })); },
  coin: () => { SFX.tone({ f: 1568, t: 0.14, type: 'square', g: 0.03 }); SFX.tone({ f: 2093, t: 0.22, type: 'square', g: 0.026, delay: 0.07 }); },
  death: () => { SFX.tone({ f: 196, f2: 49, t: 0.7, type: 'sawtooth', g: 0.06 }); },
  banner: () => { SFX.tone({ f: 146, t: 0.5, type: 'triangle', g: 0.08 }); SFX.tone({ f: 220, t: 0.6, type: 'triangle', g: 0.045, delay: 0.08 }); },
  buy: () => { SFX.tone({ f: 880, t: 0.1, type: 'triangle', g: 0.055 }); SFX.tone({ f: 1320, t: 0.16, type: 'triangle', g: 0.045, delay: 0.06 }); },
  fail: () => { SFX.tone({ f: 220, f2: 110, t: 0.28, type: 'sawtooth', g: 0.045 }); },
};

function initSoundButton() {
  const right = $('.hud-right');
  if (!right) return;
  const btn = document.createElement('button');
  btn.type = 'button'; btn.id = 'btnSound';
  const render = () => {
    btn.className = 'hud-btn icon-only' + (SFX.enabled ? '' : ' off');
    btn.title = 'Suara: ' + (SFX.enabled ? 'nyala' : 'mati');
    btn.setAttribute('aria-label', btn.title);
    btn.innerHTML = `<svg aria-hidden="true"><use href="#${SFX.enabled ? 'i-sound' : 'i-mute'}"/></svg>`;
  };
  render();
  btn.addEventListener('click', () => { SFX.toggle(); render(); });
  right.insertBefore(btn, right.firstChild);
}

/* -------------------------------------------------------------------- LOG -- */
function logBox() { return document.getElementById('log'); }
function logLine(html, cls = '') {
  const box = logBox(); if (!box) return;
  const div = document.createElement('div');
  div.className = 'log-line' + (cls ? ' ' + cls : '');
  div.innerHTML = html;
  box.appendChild(div);
  while (box.children.length > 90) box.removeChild(box.firstChild);
  box.scrollTop = box.scrollHeight;
}
function logRound(n) {
  const box = logBox(); if (!box) return;
  const div = document.createElement('div');
  div.className = 'log-round'; div.textContent = `Ronde ${roman(n)}`;
  box.appendChild(div);
  while (box.children.length > 90) box.removeChild(box.firstChild);
  box.scrollTop = box.scrollHeight;
}
function clearLog() { const box = logBox(); if (box) box.innerHTML = ''; }

/* ---------------------------------------------------------------- TOASTS -- */
function toast(msg, kind = 'ok') {
  const box = document.getElementById('toasts'); if (!box) return;
  const t = document.createElement('div');
  t.className = 'toast' + (kind === 'err' ? ' err' : '');
  t.setAttribute('role', kind === 'err' ? 'alert' : 'status');
  t.innerHTML = `<svg aria-hidden="true"><use href="#${kind === 'err' ? 'i-warn' : 'i-check'}"/></svg><span>${esc(msg)}</span>`;
  box.appendChild(t);
  setTimeout(() => { t.classList.add('out'); setTimeout(() => t.remove(), 320); }, 2700);
}

/* ---------------------------------------------------------------- BANNER -- */
function showBanner(kicker, title, sub = '', kind = '', hold = 1550) {
  const b = document.getElementById('banner'); if (!b) return;
  clearTimeout(bannerTimer);
  b.className = 'banner' + (kind ? ' ' + kind : '');
  b.innerHTML = `<div class="bn-inner"><span class="bn-kicker">${esc(kicker)}</span><h2 class="bn-title">${esc(title)}</h2>${sub ? `<span class="bn-sub">${esc(sub)}</span>` : ''}</div>`;
  void b.offsetWidth;
  b.classList.add('show');
  bannerTimer = setTimeout(() => b.classList.remove('show'), REDUCED ? Math.min(hold, 1100) : hold);
}
function showCallout(title, sub = '', cls = '', hold = 1350) {
  const c = document.getElementById('callout'); if (!c) return;
  clearTimeout(c._t);
  c.className = 'callout' + (cls ? ' ' + cls : '');
  c.innerHTML = `<b>${esc(title)}</b>${sub ? `<span>${esc(sub)}</span>` : ''}`;
  void c.offsetWidth;
  c.classList.add('show');
  c._t = setTimeout(() => c.classList.remove('show'), REDUCED ? 1000 : hold);
}

/* ---------------------------------------------------------------- EFEK FX -- */
function anchor(side, dy = 0.38) {
  const stage = document.getElementById(side === 'hero' ? 'heroStage' : 'enemyStage');
  const f = document.getElementById('fx');
  if (!stage || !f) return { x: 0, y: 0 };
  const r = stage.getBoundingClientRect(); const fr = f.getBoundingClientRect();
  return { x: r.left + r.width / 2 - fr.left, y: r.top + r.height * dy - fr.top };
}
function pulse(target, cls, dur = 500) {
  if (REDUCED) return;
  const el = typeof target === 'string' ? document.querySelector(target) : target;
  if (!el) return;
  el.classList.remove(cls); void el.offsetWidth; el.classList.add(cls);
  const key = '_t_' + cls;
  clearTimeout(el[key]);
  el[key] = setTimeout(() => el.classList.remove(cls), dur + 50);
}
function pulseStage(side, cls, dur = 500) {
  pulse(side === 'hero' ? document.getElementById('heroStage') : document.getElementById('enemyStage'), cls, dur);
}
function floatEl(html, cls, x, y, life = 1500) {
  if (REDUCED) return;
  const fx = document.getElementById('fx'); if (!fx) return;
  const n = document.createElement('div');
  n.className = 'float ' + cls; n.style.left = x + 'px'; n.style.top = y + 'px'; n.innerHTML = html;
  fx.appendChild(n); setTimeout(() => n.remove(), life);
}
function floatDamage(side, amount, { crit = false, doubled = false } = {}) {
  const p = anchor(side, side === 'enemy' ? 0.36 : 0.4);
  const x = p.x + (Math.random() * 34 - 17);
  const tag = [crit ? 'Kritis' : '', doubled ? '×2' : ''].filter(Boolean).join(' · ');
  const html = (tag ? `<span class="float-tag${doubled ? ' x2' : ''}">${tag}</span>` : '') + `<span class="num">−${amount}</span>`;
  floatEl(html, side === 'enemy' ? ('dmg-enemy' + (crit ? ' crit' : '')) : 'dmg-hero', x, p.y + (crit ? -6 : 0), crit ? 1500 : 1400);
}
function floatZero(side, label = 'Tertahan') {
  const p = anchor(side, 0.4);
  floatEl(`<span class="float-tag">${esc(label)}</span><span class="num">0</span>`, 'dmg-zero', p.x, p.y);
}
function floatHeal(amount) {
  const p = anchor('hero', 0.36);
  floatEl(`<span class="num">+${amount}</span>`, 'heal', p.x, p.y);
}
function floatCoin(amount, x, y, label = 'koin') {
  floatEl(`<span class="num">+${amount} ${esc(label)}</span>`, 'coin', x, y + 30, 1500);
}
function slashFx(x, y, crit = false) {
  if (REDUCED) return;
  const fx = document.getElementById('fx'); if (!fx) return;
  [[-26, 0], [34, 95]].forEach(([rot, delay]) => {
    const d = document.createElement('div');
    d.className = 'fx-slash' + (crit ? ' crit' : '');
    d.style.left = x + 'px'; d.style.top = y + 'px';
    d.style.setProperty('--rot', rot + 'deg');
    d.style.animationDelay = delay + 'ms';
    fx.appendChild(d); setTimeout(() => d.remove(), 950);
  });
}
function burstFx(x, y, cls = 'fx-burst', life = 900) {
  if (REDUCED) return;
  const fx = document.getElementById('fx'); if (!fx) return;
  const d = document.createElement('div'); d.className = cls; d.style.left = x + 'px'; d.style.top = y + 'px';
  fx.appendChild(d); setTimeout(() => d.remove(), life);
}
function sparks(x, y, colors, n = 10) {
  if (REDUCED) return;
  const fx = document.getElementById('fx'); if (!fx) return;
  for (let i = 0; i < n; i++) {
    const s = document.createElement('div'); s.className = 'fx-spark';
    s.style.left = (x + Math.random() * 70 - 35) + 'px'; s.style.top = (y + Math.random() * 70 - 35) + 'px';
    const a = Math.random() * Math.PI * 2, d = 44 + Math.random() * 86;
    s.style.setProperty('--dx', (Math.cos(a) * d).toFixed(0) + 'px');
    s.style.setProperty('--dy', (Math.sin(a) * d - 34).toFixed(0) + 'px');
    s.style.setProperty('--c', colors[i % colors.length]);
    s.style.animationDelay = Math.floor(Math.random() * 110) + 'ms';
    fx.appendChild(s); setTimeout(() => s.remove(), 1150);
  }
}
function flashVignette(id, dur = 650) {
  if (REDUCED) return;
  pulse(document.getElementById(id), 'show', dur);
}

/* ----------------------------------------------------------- HP & KOIN ----- */
function setHp(side, value, animate = true) {
  const bar = document.getElementById(side === 'hero' ? 'heroHp' : 'enemyHp');
  if (!bar) return;
  const max = side === 'hero' ? ((state && state.hero && state.hero.max_hp) || 100) : (vis.enemyMax || 100);
  const v = clamp(Math.round(value), 0, max);
  if (side === 'hero') vis.heroHp = v; else vis.enemyHp = v;
  const pct = (v / max * 100).toFixed(2) + '%';
  const fill = $('.fill', bar), ghost = $('.ghost', bar);
  if (!animate) {
    bar.classList.add('no-anim');
    fill.style.width = pct; ghost.style.width = pct;
    void bar.offsetWidth;
    bar.classList.remove('no-anim');
  } else {
    fill.style.width = pct; ghost.style.width = pct;
  }
  bar.classList.toggle('low', v > 0 && v / max <= 0.3);
  bar.setAttribute('aria-valuenow', String(v));
  bar.setAttribute('aria-valuemax', String(max));
  const num = document.getElementById(side === 'hero' ? 'heroHpNum' : 'enemyHpNum');
  if (num) num.textContent = String(v);
}
function setCoin(value, animate = false) {
  vis.coin = value;
  const b = document.getElementById('coinAmt'); if (!b) return;
  b.textContent = String(value);
  if (animate && !REDUCED) pulse(document.getElementById('coinPill'), 'bump', 560);
}
function tweenCoin(to) {
  const from = vis.coin;
  if (REDUCED || from === to) { setCoin(to, true); return; }
  const pill = document.getElementById('coinPill');
  if (pill) pulse(pill, 'bump', 620);
  const el = document.getElementById('coinAmt');
  const t0 = performance.now(), dur = 680;
  const step = (now) => {
    const k = clamp((now - t0) / dur, 0, 1);
    const val = Math.round(from + (to - from) * (1 - Math.pow(1 - k, 3)));
    vis.coin = val; if (el) el.textContent = String(val);
    if (k < 1) requestAnimationFrame(step);
    else { vis.coin = to; if (el) el.textContent = String(to); }
  };
  requestAnimationFrame(step);
}

/* ------------------------------------------------------- LATAR: BINTANG --- */
function initStars() {
  const g = document.getElementById('stars'); if (!g) return;
  let seed = 20261228;
  const rnd = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
  const NS = 'http://www.w3.org/2000/svg';
  for (let i = 0; i < 110; i++) {
    const x = rnd() * 1600, y = rnd() * 420;
    const dx = x - 800, dy = y - 252;
    if (dx * dx + dy * dy < 205 * 205) continue;
    const c = document.createElementNS(NS, 'circle');
    c.setAttribute('cx', x.toFixed(1)); c.setAttribute('cy', y.toFixed(1));
    c.setAttribute('r', (0.5 + rnd() * 1.5).toFixed(2));
    c.setAttribute('fill', rnd() < 0.22 ? '#ffd9bd' : '#f6e4cc');
    c.setAttribute('opacity', (0.2 + rnd() * 0.55).toFixed(2));
    c.setAttribute('class', 'star');
    c.style.animationDelay = (rnd() * 4.5).toFixed(2) + 's';
    c.style.animationDuration = (2.6 + rnd() * 3.4).toFixed(2) + 's';
    g.appendChild(c);
  }
}

/* ------------------------------------------------------- LATAR: BARA API -- */
function initEmbers() {
  const c = document.getElementById('embers'); if (!c) return;
  const ctx = c.getContext('2d'); if (!ctx) return;
  let w = 0, h = 0, parts = [];
  function resize() {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    w = c.clientWidth || window.innerWidth; h = c.clientHeight || window.innerHeight;
    c.width = Math.floor(w * dpr); c.height = Math.floor(h * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }
  const spawn = (initial) => ({
    x: Math.random() * w, y: initial ? Math.random() * h : h + 8 + Math.random() * 40,
    vx: (Math.random() * 2 - 1) * 9, vy: -(13 + Math.random() * 32),
    r: 0.55 + Math.random() * 1.35, life: 0, ttl: 5 + Math.random() * 7.5, ph: Math.random() * 6.283,
    hot: Math.random() < 0.68,
  });
  function seed() {
    parts = [];
    if (REDUCED) return;
    const n = Math.round(clamp(w / 30, 20, 54));
    for (let i = 0; i < n; i++) { const p = spawn(true); p.life = Math.random() * p.ttl; parts.push(p); }
  }
  resize(); seed();
  window.addEventListener('resize', () => { resize(); seed(); });
  if (REDUCED) { ctx.clearRect(0, 0, w, h); return; }
  let last = performance.now();
  function frame(now) {
    const dt = Math.min((now - last) / 1000, 0.05); last = now;
    ctx.clearRect(0, 0, w, h);
    for (const p of parts) {
      p.life += dt;
      if (p.life >= p.ttl || p.y < -24) { Object.assign(p, spawn(false)); continue; }
      p.x += (p.vx + Math.sin(now / 1000 * 1.4 + p.ph) * 15) * dt;
      p.y += p.vy * dt;
      const k = p.life / p.ttl;
      const fade = Math.sin(Math.PI * clamp(k, 0, 1));
      const flick = 0.55 + 0.45 * Math.sin(now / 85 + p.ph * 3);
      const a = fade * flick;
      if (a <= 0.01) continue;
      const col = p.hot ? '255,118,52' : '255,188,112';
      ctx.beginPath();
      ctx.fillStyle = `rgba(${col},${(0.09 * a).toFixed(3)})`;
      ctx.arc(p.x, p.y, p.r * 3.4, 0, 6.283); ctx.fill();
      ctx.beginPath();
      ctx.fillStyle = `rgba(${p.hot ? '255,150,84' : '255,214,156'},${(0.62 * a).toFixed(3)})`;
      ctx.arc(p.x, p.y, p.r, 0, 6.283); ctx.fill();
    }
    requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);
}

/* ==========================================================================
   RENDER — HUD, petarung, aksi, dan jendela overlay
   ========================================================================== */

function insertSvg(container, svgText, label) {
  container.innerHTML = svgText;
  const svg = container.querySelector('svg');
  if (svg) {
    svg.setAttribute('preserveAspectRatio', 'xMidYMax meet');
    if (label) svg.setAttribute('aria-label', label);
  }
  return svg;
}

/* ------------------------------------------------------------------- HUD -- */
function renderHud(s) {
  document.getElementById('stageRoman').textContent = roman(s.stage);
  document.getElementById('stageName').textContent = s.stage_name;
  setCoin(s.coin, false);
  document.title = `Sumpah Abu — ${s.stage_name}`;

  const track = document.getElementById('roundTrack');
  let html = '';
  for (let i = 1; i <= s.total_rounds; i++) {
    const boss = i === s.total_rounds;
    const done = i <= s.wins;
    const cur = !done && i === s.round && s.phase === 'battle';
    const lost = s.phase === 'intermission' && s.summary && !s.summary.cleared && i === s.round;
    const cls = 'pip-wrap' + (done ? ' done' : '') + (cur ? ' current' : '') + (boss ? ' boss' : '') + (lost ? ' lost' : '');
    const label = boss ? `Ronde ${roman(i)} — bos` : `Ronde ${roman(i)}`;
    html += `<li class="${cls}" title="${label}" aria-label="${label}"><span class="pip"></span>${boss ? '<svg class="pip-crown" aria-hidden="true"><use href="#i-crown"/></svg>' : ''}</li>`;
  }
  track.innerHTML = html;
  const seal = document.getElementById('sealNum');
  if (seal) seal.textContent = roman(s.round);
}

/* ------------------------------------------------------------------ HERO -- */
function renderHero(s) {
  const h = s.hero;
  const name = h.name || 'Ksatria Abu';
  const nameEl = document.getElementById('heroName');
  if (nameEl) nameEl.textContent = name;
  const hpBar = document.getElementById('heroHp');
  if (hpBar) hpBar.setAttribute('aria-label', `Darah ${name}`);
  const art = document.getElementById('heroArt');
  if (art.dataset.ready !== '1') {
    insertSvg(art, heroSVG(), name);
    art.dataset.ready = '1';
  } else {
    const svg = art.querySelector('svg');
    if (svg) svg.setAttribute('aria-label', name);
  }
  document.getElementById('heroWeapon').textContent = h.weapon;
  document.getElementById('heroDmg').textContent = `DMG ${h.damage}`;
  document.getElementById('heroArmor').textContent = h.armor;
  document.getElementById('heroDef').textContent = `DEF ${h.defense}`;
  document.getElementById('heroCrit').textContent = `${h.crit}%`;
  document.getElementById('buffBadge').classList.toggle('show', !!h.double_next && s.phase === 'battle');
  vis.enemyMax = s.enemy ? s.enemy.max_hp : vis.enemyMax;
  setHp('hero', h.hp, false);
}

/* ----------------------------------------------------------------- MUSUH -- */
function renderEnemy(s) {
  const f = document.getElementById('enemyFighter');
  const plate = f.querySelector('.plate');
  const e = s.enemy;
  if (!e) {
    f.classList.add('absent');
    f.classList.remove('boss', 'dead', 'enter');
    plate.classList.remove('boss');
    enemyKey = '';
    document.getElementById('enemyChips').innerHTML = '';
    return;
  }
  f.classList.remove('absent');
  const key = `${s.stage}|${s.round}|${e.nama}|${e.art}|${e.tier}`;
  const fresh = key !== enemyKey;
  enemyKey = key;

  document.getElementById('enemyName').textContent = e.nama;
  document.getElementById('enemyEyebrow').textContent = (e.is_boss ? 'Penguasa ' : 'Penghuni ') + s.stage_name;
  f.classList.toggle('boss', !!e.is_boss);
  plate.classList.toggle('boss', !!e.is_boss);

  if (fresh) {
    const built = buildEnemyArt(e);
    const art = document.getElementById('enemyArt');
    art.style.setProperty('--size', built.scale || 1);
    document.getElementById('enemyStage').style.setProperty('--glow', built.glow || '#ff8a3a');
    insertSvg(art, built.svg, e.nama);
    f.classList.remove('dead', 'enter');
    if (s.phase === 'battle') {
      void f.offsetWidth;
      f.classList.add('enter');
      clearTimeout(f._enterT);
      f._enterT = setTimeout(() => f.classList.remove('enter'), 820);
    }
  }

  vis.enemyMax = e.max_hp;
  document.getElementById('enemyHpMax').textContent = String(e.max_hp);
  setHp('enemy', e.hp, false);

  const chips = [];
  if (e.strong) {
    chips.push(`<span class="echip strong">${icon('warn')}Jurus Kuat <b>${e.incoming}</b></span>`);
  } else {
    chips.push(`<span class="echip">${icon('sword')}Pukulan <b>${e.incoming}</b></span>`);
  }
  chips.push(`<span class="echip reward">${icon('coin')}Hadiah <b>+${e.reward}</b></span>`);
  if (e.is_boss) chips.push(`<span class="echip bosscrown">${icon('skull')}Ronde V · Bos</span>`);
  document.getElementById('enemyChips').innerHTML = chips.join('');
}

/* ---------------------------------------------------------------- AKSI ---- */
function renderActions(s) {
  const box = document.getElementById('actions');
  if (!box || !s) return;
  const dis = (locked || s.phase === 'round_won') ? ' disabled' : '';
  if (s.phase === 'ready') {
    box.innerHTML = `<button class="act act-start" type="button" data-act="start"${locked ? ' disabled' : ''}>
      <span class="act-ico">${icon('sword')}</span>
      <span class="act-body"><span class="act-label">Masuk Arena</span><span class="act-sub">Tahap ${roman(s.stage)} · ${esc(s.stage_name)} — <b>Enter</b></span></span>
      <kbd>↵</kbd>
    </button>`;
    return;
  }
  if (s.phase === 'battle') {
    const h = s.hero, p = s.potion;
    const canPotion = p.count > 0 && h.hp < h.max_hp;
    const atkSub = h.double_next
      ? `<span class="hot">×2</span> DMG <b>${h.damage * 2}–${(h.damage + 10) * 2}</b>`
      : `DMG <b>${h.damage}–${h.damage + 10}</b> · kritis ${h.crit}%`;
    const potSub = p.count <= 0
      ? '<span class="off">Ramuan habis</span>'
      : (h.hp >= h.max_hp ? '<span class="off">Darah masih penuh</span>' : `Pulihkan <b>${p.heal}</b> · sisa <b>${p.count}</b>`);
    box.innerHTML = `
      <button class="act act-atk" type="button" data-act="attack"${dis}>
        <span class="act-ico">${icon('sword')}</span>
        <span class="act-body"><span class="act-label">Serang</span><span class="act-sub">${atkSub}</span></span><kbd>1</kbd>
      </button>
      <button class="act act-potion" type="button" data-act="potion"${(dis || !canPotion) ? ' disabled' : ''}>
        <span class="act-ico">${icon('flask')}</span>
        <span class="act-body"><span class="act-label">Ramuan</span><span class="act-sub">${potSub}</span></span><kbd>2</kbd>
      </button>
      <button class="act act-block" type="button" data-act="block"${dis}>
        <span class="act-ico">${icon('shield')}</span>
        <span class="act-body"><span class="act-label">Tahan</span><span class="act-sub">Sempurna <b>25%</b> · <span class="hot">×2</span></span></span><kbd>3</kbd>
      </button>`;
    return;
  }
  if (s.phase === 'round_won') {
    box.innerHTML = `<div class="dock-idle">${icon('spark')}<span>Ronde berikutnya bersiap<span class="dots"></span></span></div>`;
    return;
  }
  box.innerHTML = `<div class="dock-idle">${icon('scroll')}<span>Peziarah beristirahat sejenak<span class="dots"></span></span></div>`;
}

function updateTurnHint() {
  const el = document.getElementById('turnHint');
  if (!el || !state) return;
  const show = state.phase === 'battle' && !locked;
  el.classList.toggle('show', show);
  if (show) el.innerHTML = 'Pilih tindakan — <b>1</b> Serang &nbsp;·&nbsp; <b>2</b> Ramuan &nbsp;·&nbsp; <b>3</b> Tahan';
}

function setLocked(v) {
  locked = v;
  if (state) renderActions(state);
  updateTurnHint();
}

/* -------------------------------------------------------------- RENDER ALL */
function renderAll(s) {
  state = s;
  document.body.dataset.phase = s.phase;
  document.body.dataset.stage = String(s.stage);
  renderProclaim(s);
  renderHud(s);
  renderHero(s);
  renderEnemy(s);
  document.getElementById('enemyFighter').classList.toggle('dead', !!(s.enemy && s.enemy.hp <= 0 && (s.phase === 'round_won' || s.phase === 'intermission')));
  document.getElementById('heroFighter').classList.toggle('dead', s.phase === 'intermission' && !s.hero.alive);
  renderActions(s);
  updateTurnHint();
  renderOverlay(s);
}

/* ==========================================================================
   OVERLAY — ringkasan, toko, aturan, perpisahan, konfirmasi
   ========================================================================== */
function summaryHTML(s) {
  const su = s.summary || {};
  const cleared = !!su.cleared;
  const earned = su.coins || 0, wins = su.wins || 0, total = su.total_rounds || s.total_rounds;
  const before = su.stage_before || s.stage, after = su.stage_after || s.stage;
  const enemyName = cleared ? (su.boss || s.stage_boss) : (s.enemy ? s.enemy.nama : 'musuh');
  let note, stageEm, secondEm;
  if (cleared && su.advanced) {
    note = `<div class="note">${icon('crown')}<span>Tahap ${roman(before)} telah ditaklukkan. Gerbang menuju <b>Tahap ${roman(after)} — ${esc(su.next_stage_name)}</b> kini terbuka, dan barang-barang barunya sudah menanti di toko.</span></div>`;
    stageEm = `→ ${roman(after)} · ${esc(su.next_stage_name)}`;
    secondEm = `Bos: ${esc(enemyName)}`;
  } else if (cleared) {
    note = `<div class="note">${icon('crown')}<span><b>Ketiga tahap telah kau taklukkan.</b> Sumpah Abu terpenuhi — tetapi bayangan di ambang pintu masih menanti untuk ditempa ulang.</span></div>`;
    stageEm = `Tuntas · ${roman(before)}`;
    secondEm = `Bos: ${esc(enemyName)}`;
  } else {
    note = `<div class="note warn">${icon('skull')}<span>Kau tumbang di ronde <b>${roman(su.round || s.round)}</b> di hadapan <b>${esc(enemyName)}</b>. Koin penghiburan telah ditambahkan, dan langkahmu tetap di Tahap ${roman(before)} — ${esc(su.stage_name || s.stage_name)}.</span></div>`;
    stageEm = `Tetap di ${esc(su.stage_name || s.stage_name)}`;
    secondEm = `Tumbang di ronde ${roman(su.round || s.round)}`;
  }
  const finalWin = cleared && !su.advanced;
  const lead = cleared
    ? (finalWin
      ? `<b>${esc(enemyName)}</b> telah rebah, dan benteng terakhir para Orc sunyi. Tiga tahap, lima belas ronde — sumpahmu genap sudah.`
      : `<b>${esc(enemyName)}</b> telah rebah. Kabut di ${esc(su.stage_name || s.stage_name)} menyibak untuk sesaat, dan kau berdiri di antara puing kemenangan.`)
    : 'Luka terlalu dalam, dan kegelapan menelanmu sebelum musuh sempat jatuh. Namun setiap tetes darah meninggalkan jejak.';
  const kicker = cleared ? (finalWin ? 'Kemenangan Sempurna' : 'Kemenangan') : 'Kekalahan';
  const mTitle = cleared ? (finalWin ? 'Sumpah Terpenuhi' : 'Tahap Ditaklukkan') : 'Kau Tumbang';
  return `<div class="modal ${cleared ? 'cleared' : 'fail'} inter" role="dialog" aria-modal="true" aria-labelledby="mTitle">
    <div class="m-centered">
      <div class="m-emblem">${icon(cleared ? 'crown' : 'skull')}</div>
      <span class="m-kicker">${kicker}</span>
      <h2 class="m-title" id="mTitle">${mTitle}</h2>
      <div class="m-orn"><i></i></div>
      <p class="m-lead">${lead}</p>
    </div>
    <div class="stats">
      <div class="stat"><span>Koin Diraih</span><b>+${earned}</b><em>Total ${s.coin} koin</em></div>
      <div class="stat"><span>Ronde Menang</span><b>${wins}<small>/ ${total}</small></b><em>${secondEm}</em></div>
      <div class="stat"><span>Tahap</span><b>${roman(before)}<small>/ ${roman(s.max_stage)}</small></b><em>${stageEm}</em></div>
    </div>
    ${note}
    <div class="m-actions">
      <button class="btn btn-primary btn-lg" type="button" data-open-shop>${icon('bag')}Kunjungi Toko</button>
      <button class="btn btn-ghost" type="button" data-act-continue>${icon('sword')}Lanjut Bertarung</button>
      <button class="btn btn-quiet" type="button" data-act-quit>${icon('door')}Simpan &amp; Keluar</button>
    </div>
  </div>`;
}

function shopCardHTML(kind, item, idx) {
  const isW = kind === 'weapon';
  const icons = isW ? ['dagger', 'golok', 'pedang'] : ['leather', 'iron', 'knight'];
  const unavailable = item.equipped || item.locked || item.outclassed || !item.affordable;
  let cls = 'shop-card';
  if (item.equipped) cls += ' equipped';
  if (item.locked) cls += ' locked';
  if (item.outclassed) cls += ' outclassed';
  if (!item.affordable && !item.equipped && !item.locked && !item.outclassed) cls += ' poor';
  let stateHtml;
  if (item.equipped) stateHtml = `${icon('check')}Dipakai`;
  else if (item.locked) stateHtml = `${icon('lock')}Terkunci`;
  else if (item.outclassed) stateHtml = 'Tak lebih kuat';
  else if (!item.affordable) stateHtml = 'Koin kurang';
  else stateHtml = 'Beli';
  const stat = isW
    ? `DMG <b>${item.dmg}</b> <span>· Kritis ${item.crit}%</span>`
    : `DEF <b>${item.defense}</b>`;
  const delta = item.delta
    ? `<span class="${item.delta > 0 ? 'up' : 'down'}">(${item.delta > 0 ? '+' : ''}${item.delta})</span>`
    : '';
  const tier = isW
    ? `Tahap ${roman(item.stages)} · Senjata`
    : `Tahap ${roman(item.stages)} · Zirah`;
  return `<button class="${cls}" type="button" data-buy="${kind}" data-index="${idx}"${unavailable ? ' disabled' : ''}>
    <span class="sc-top"><span class="sc-ico">${icon(icons[idx - 1])}</span><span class="sc-titles"><span class="sc-name">${esc(item.nama)}</span><span class="sc-tier">${tier}</span></span></span>
    <span class="sc-stats">${stat} ${delta}</span>
    <span class="sc-foot"><span class="sc-price">${icon('coin')}${item.harga}</span><span class="sc-state">${stateHtml}</span></span>
  </button>`;
}

function shopHTML(s) {
  const sh = s.shop, p = sh.potion;
  const canPotion = !p.full && p.affordable;
  const pCls = 'potion-row' + (p.full ? ' full' : '') + (!p.affordable && !p.full ? ' poor' : '');
  const pState = p.full ? 'Penuh' : (!p.affordable ? 'Koin kurang' : 'Beli');
  const pips = Array.from({ length: p.max }, (_, i) => `<i class="${i < p.count ? 'on' : ''}"></i>`).join('');
  return `<div class="modal shop" role="dialog" aria-modal="true" aria-labelledby="mTitle">
    <button class="x" type="button" data-shop-back aria-label="Kembali ke ringkasan">✕</button>
    <div class="shop-head">
      <div>
        <span class="m-kicker">Toko Pengembara</span>
        <h2 class="m-title" id="mTitle">Bekal Sebelum Fajar</h2>
        <p class="m-lead">Tukarkan koinmu sebelum melangkah lebih jauh. Barang tahap berikutnya terkunci sampai gerbangnya terbuka.</p>
      </div>
      <div class="shop-balance"><div class="coin-pill" title="Koin">${icon('coin')}<b>${s.coin}</b></div></div>
    </div>
    <div class="m-orn"><i></i></div>
    <div class="shop-body">
      <div class="shop-section">
        <h3>${icon('flask')}Ramuan</h3>
        <button class="${pCls}" type="button" data-buy="potion"${canPotion ? '' : ' disabled'}>
          <span class="sc-ico">${icon('flask')}</span>
          <span class="pr-body">
            <span class="pr-title"><span class="sc-name">Ramuan Merah</span><span class="pips-mini" aria-hidden="true">${pips}</span></span>
            <span class="pr-desc">Pulihkan ${p.heal} darah · tak memicu serangan musuh · maks ${p.max}</span>
          </span>
          <span class="sc-foot"><span class="sc-price">${icon('coin')}${p.price}</span><span class="sc-state">${pState}</span></span>
        </button>
      </div>
      <div class="shop-section">
        <h3>${icon('sword')}Senjata <small>menaikkan DMG &amp; peluang kritis</small></h3>
        <div class="shop-grid">${sh.weapons.map((w, i) => shopCardHTML('weapon', w, i + 1)).join('')}</div>
      </div>
      <div class="shop-section">
        <h3>${icon('shield')}Zirah <small>mengurangi damage yang masuk</small></h3>
        <div class="shop-grid">${sh.armors.map((a, i) => shopCardHTML('armor', a, i + 1)).join('')}</div>
      </div>
    </div>
    <div class="shop-foot">
      <span class="hint">Koinmu <b>${s.coin}</b> · setiap pembelian langsung tersimpan.</span>
      <div class="m-actions">
        <button class="btn btn-ghost" type="button" data-shop-back>Kembali</button>
        <button class="btn btn-primary" type="button" data-act-continue>${icon('sword')}Lanjut Bertarung</button>
      </div>
    </div>
  </div>`;
}

function rulesHTML() {
  const rules = [
    ['crown', 'Jalan Tiga Tahap', 'Taklukkan <b>lima ronde</b> di setiap tahap: tiga musuh biasa, lalu <b>bos</b> di ronde kelima. Kemenangan sempurna membuka tahap berikutnya: Rawa Terkutuk → Hutan Tulang → Singgasana Darah.'],
    ['sword', 'Serang', 'Damage sebesar DMG senjatamu (15 untuk tangan kosong), ditambah <b>5–10</b> bila kritis. Peluang kritis mengikuti senjata. Jika musuh masih hidup, ia langsung membalas dengan pukulan yang tertera di kartunya.'],
    ['flask', 'Ramuan', 'Memulihkan <b>25 darah</b> tanpa memicu serangan musuh — tetapi tetap dihitung sebagai satu giliran. Maksimal 6 ramuan, harga 30 koin. Tak bisa diminum saat darah penuh.'],
    ['shield', 'Tahan', '<span class="good">25% peluang tahan sempurna</span>: tanpa damage dan serangan berikutnya <b>×2</b>. Jika gagal, kau menerima <b>setengah</b> pukulan musuh (setelah dikurangi zirah).'],
    ['warn', 'Jurus Kuat', 'Di ronde kelima, setiap <b>giliran ketiga</b> bos melancarkan Jurus Kuat: pukulannya dilipat dua dan ditandai merah di kartu musuh. Hitung giliranmu sebelum menyerang.'],
    ['flame', 'Pemulihan & Kekalahan', 'Di awal tiap ronde, darahmu pulih <b>25</b>. Jika tumbang, kau menerima koin penghiburan: seperempat damage yang berhasil kau timpakan (paling banyak sepertiga hadiah musuh), dan tetap bertarung di tahap yang sama.'],
    ['bag', 'Toko', 'Toko buka di antara pertarungan. Senjata menaikkan DMG dan peluang kritis; zirah mengurangi damage yang masuk. Setiap pembelian dan kemenangan langsung tersimpan ke <b>save.json</b>.'],
  ];
  return `<div class="modal rules" role="dialog" aria-modal="true" aria-labelledby="mTitle">
    <button class="x" type="button" data-close aria-label="Tutup aturan">✕</button>
    <span class="m-kicker">Kitab Peziarah</span>
    <h2 class="m-title" id="mTitle">Aturan Bertarung</h2>
    <div class="m-orn"><i></i></div>
    <div class="rule-list">
      ${rules.map(([ic, h, p]) => `<div class="rule-item"><span class="rule-ico">${icon(ic)}</span><div><h4>${h}</h4><p>${p}</p></div></div>`).join('')}
      <div class="rule-stages">
        <div class="rule-stage"><span>Tahap I</span><b>Rawa Terkutuk</b><em>Queen Slime</em></div>
        <div class="rule-stage"><span>Tahap II</span><b>Hutan Tulang</b><em>Goblin Lord</em></div>
        <div class="rule-stage"><span>Tahap III</span><b>Singgasana Darah</b><em>Orc Lord</em></div>
      </div>
    </div>
    <div class="m-foot">
      <button class="btn btn-quiet" type="button" data-reset-ask>Mulai Ulang Perjalanan</button>
      <button class="btn btn-ghost" type="button" data-close>Tutup</button>
    </div>
  </div>`;
}

function farewellHTML(s) {
  const f = s.farewell || {};
  const name = f.name || (s.hero && s.hero.name) || 'Peziarah';
  const kv = [
    ['Peziarah', esc(name)],
    ['Tahap', `${roman(f.stage || s.stage)} · ${esc(f.stage_name || s.stage_name)}`],
    ['Koin', String(f.coin ?? s.coin)],
    ['Ramuan', `${f.potions ?? s.potion.count} / ${s.potion.max}`],
    ['Senjata', `${esc(f.weapon || s.hero.weapon)} · DMG ${f.damage ?? s.hero.damage}`],
    ['Zirah', `${esc(f.armor || s.hero.armor)} · DEF ${f.defense ?? s.hero.defense}`],
    ['Peluang Kritis', `${f.crit ?? s.hero.crit}%`],
  ];
  return `<div class="modal farewell" role="dialog" aria-modal="true" aria-labelledby="mTitle">
    <button class="x" type="button" data-act-continue aria-label="Kembali ke awal">✕</button>
    <div class="m-centered">
      <div class="m-emblem">${icon('flame')}</div>
      <span class="m-kicker">Perjalanan Tersimpan</span>
      <h2 class="m-title" id="mTitle">Sampai Jumpa, ${esc(name)}</h2>
      <div class="m-orn"><i></i></div>
      <p class="m-lead">Langkahmu berhenti di ambang <b>${esc(f.stage_name || s.stage_name)}</b>. Api unggun masih menyala saat kau kembali nanti — bara dan sumpahmu menanti.</p>
    </div>
    <div class="kv-grid">${kv.map(([k, v]) => `<div class="kv"><span>${k}</span><b>${v}</b></div>`).join('')}</div>
    <div class="m-actions">
      <button class="btn btn-primary btn-lg" type="button" data-act-continue>${icon('arrow')}Kembali ke Awal</button>
      <button class="btn btn-quiet" type="button" data-reset-ask style="grid-column:1/-1">Mulai Perjalanan Baru</button>
    </div>
  </div>`;
}

function namepickHTML(s) {
  const current = (s.hero && s.hero.name) || 'Ksatria Abu';
  return `<div class="modal namepick" role="dialog" aria-modal="true" aria-labelledby="mTitle">
    <button class="x" type="button" data-close aria-label="Batal">✕</button>
    <div class="m-centered">
      <div class="m-emblem">${icon('flame')}</div>
      <span class="m-kicker">Tulis Namamu</span>
      <h2 class="m-title" id="mTitle">Sebelum Masuk Arena</h2>
      <div class="m-orn"><i></i></div>
      <p class="m-lead">Kabut menanti sebuah nama. Siapa peziarah yang hendak menempuh sumpah ini?</p>
    </div>
    <form class="name-form" id="nameForm" autocomplete="off" novalidate>
      <label class="name-label" for="nameInput">Nama peziarah</label>
      <input class="name-input" id="nameInput" name="name" type="text" maxlength="20" value="${esc(current)}" placeholder="Ksatria Abu" spellcheck="false" autocomplete="off" autocapitalize="words" enterkeyhint="go">
      <div class="name-hint">Maksimal 20 karakter. Biarkan kosong untuk memakai <b>Ksatria Abu</b>.</div>
      <div class="m-actions">
        <button class="btn btn-primary btn-lg" type="submit">${icon('sword')}Masuk Arena</button>
        <button class="btn btn-quiet" type="button" data-close>Batal</button>
      </div>
    </form>
  </div>`;
}

function confirmHTML() {
  return `<div class="modal confirm" role="alertdialog" aria-modal="true" aria-labelledby="mTitle">
    <button class="x" type="button" data-close aria-label="Batal">✕</button>
    <span class="m-kicker">Hapus Jejak</span>
    <h2 class="m-title" id="mTitle">Mulai dari Awal?</h2>
    <div class="m-orn"><i></i></div>
    <p class="m-lead">Seluruh kemajuan — <b>koin, perlengkapan, dan tahap</b> — akan dihapus dari save. Tindakan ini tak bisa dibatalkan.</p>
    <div class="m-actions">
      <button class="btn btn-quiet" type="button" data-close>Batal</button>
      <button class="btn btn-danger" type="button" data-act-reset-confirm>${icon('flame')}Ya, Hapus</button>
    </div>
  </div>`;
}

function renderOverlay(s) {
  const ov = document.getElementById('overlay');
  if (!ov) return;
  if (!modal) {
    if (ov.classList.contains('show')) { ov.classList.remove('show'); ov.innerHTML = ''; }
    return;
  }
  let inner = '';
  if (modal.type === 'inter') inner = modal.view === 'shop' ? shopHTML(s) : summaryHTML(s);
  else if (modal.type === 'rules') inner = rulesHTML();
  else if (modal.type === 'farewell') inner = farewellHTML(s);
  else if (modal.type === 'confirm') inner = confirmHTML();
  else if (modal.type === 'namepick') inner = namepickHTML(s);
  const scrimClose = modal.type === 'rules' || modal.type === 'confirm';
  ov.innerHTML = `<div class="scrim"${scrimClose ? ' data-close="1"' : ''}></div>${inner}`;
  ov.classList.add('show');
}

function openModal(m) {
  modal = m;
  if (state) renderOverlay(state);
  const ov = document.getElementById('overlay');
  const target = m.type === 'namepick'
    ? ov && ov.querySelector('#nameInput')
    : ov && ov.querySelector('.modal .btn-primary, .modal .btn');
  if (target) {
    target.focus({ preventScroll: true });
    if (m.type === 'namepick' && typeof target.select === 'function') target.select();
  }
}
function closeModal() {
  modal = null;
  if (state) renderOverlay(state);
}

/* ==========================================================================
   ALUR — panggilan API, pemutaran event, modal, papan ketik
   ========================================================================== */

let modalBack = null;

function renderProclaim(s) {
  const k = document.getElementById('proKicker');
  if (!k) return;
  k.textContent = `Tahap ${roman(s.stage)} dari ${roman(s.max_stage)}`;
  document.getElementById('proTitle').textContent = s.stage_name;
  document.getElementById('proLore').textContent = s.stage_lore;
  document.getElementById('proBoss').textContent = s.stage_boss;
}

function applyState(s) {
  renderAll(s);
}

async function api(path, body) {
  let res;
  try {
    res = await fetch(path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body || {}),
    });
  } catch (e) {
    throw new Error('Server lokal tidak menjawab. Pastikan jendela terminal masih terbuka.');
  }
  let data = null;
  try { data = await res.json(); } catch (e) { /* bukan JSON */ }
  if (!data || !data.ok) throw new Error((data && data.error) || 'Terjadi kesalahan di dalam gua.');
  return data;
}

function apiError(e) {
  const msg = (e && e.message) || 'Terjadi kesalahan.';
  sfx.fail();
  toast(msg, 'err');
  logLine(`<span class="bad">${esc(msg)}</span>`, 'bad');
}

function shakeScreen() {
  if (REDUCED) return;
  pulse(document.getElementById('app'), 'shake', 380);
}

/* ==========================================================================
   PEMUTARAN EVENT
   ========================================================================== */
async function playEvents(events, s) {
  for (const ev of (events || [])) {
    await playEvent(ev, s);
  }
}

async function playEvent(ev, s) {
  if (!ev || !ev.type) return;
  const enemyName = (s && s.enemy && s.enemy.nama) || 'Musuh';

  if (ev.type === 'round_start') {
    logRound(ev.round);
    if (ev.heal > 0) {
      setHp('hero', ev.hp, true);
      floatHeal(ev.heal);
      pulseStage('hero', 'heal', 950);
      sfx.heal();
      logLine(`Darahmu pulih <b>${ev.heal}</b> di awal ronde.`, 'heal');
    } else {
      setHp('hero', ev.hp, true);
      logLine('Ronde baru dimulai.', 'dim');
    }
    await wait(560);
    return;
  }

  if (ev.type === 'player_attack') {
    pulseStage('hero', 'lunge-r', 430);
    sfx.slash();
    if (ev.crit) sfx.crit();
    await wait(150);
    const pt = anchor('enemy', 0.36);
    slashFx(pt.x, pt.y, ev.crit);
    await wait(90);
    pulseStage('enemy', 'hit', 480);
    floatDamage('enemy', ev.damage, { crit: ev.crit, doubled: ev.doubled });
    if (ev.crit) {
      showCallout('Serangan Kritis!', ev.doubled ? 'Tebasan ×2 membara menembus zirah' : 'Tebasan membara menembus zirah', 'crit');
      shakeScreen();
    }
    sparks(pt.x, pt.y, ev.crit ? ['#ffe2a0', '#ffb04a', '#fff6dc'] : ['#ffd9a8', '#ff9a50', '#fff0d0'], ev.crit ? 16 : 9);
    setHp('enemy', ev.enemy_hp, true);
    if (ev.crit) {
      logLine(`<span class="crit">Serangan kritis!</span> <b>${esc(enemyName)}</b> menerima <span class="crit">${ev.damage}</span> damage${ev.doubled ? ' (×2)' : ''}.`, 'crit');
    } else {
      logLine(`Kau menyerang <b>${esc(enemyName)}</b> — <b>${ev.damage}</b> damage${ev.doubled ? ' (×2)' : ''}.`);
    }
    await wait(ev.crit ? 760 : 560);
    return;
  }

  if (ev.type === 'enemy_attack') {
    pulseStage('enemy', 'lunge-l', 430);
    sfx.slash();
    await wait(160);
    const pt = anchor('hero', 0.4);
    slashFx(pt.x, pt.y, false);
    await wait(70);
    floatDamage('hero', ev.taken);
    if (ev.taken > 0) {
      pulseStage('hero', 'hit', 480);
      shakeScreen();
      flashVignette('hurtVignette', 640);
      sfx.hit();
      sparks(pt.x, pt.y, ['#ff8a7a', '#ffd0b0', '#c22a36'], 9);
      if (ev.strong) {
        logLine(`<span class="bad">Jurus Kuat!</span> <b>${esc(enemyName)}</b> menghantam dengan ${ev.raw} damage — kau menerima <span class="bad">${ev.taken}</span>.`, 'bad');
      } else {
        logLine(`<b>${esc(enemyName)}</b> membalas — kau menerima <span class="bad">${ev.taken}</span> damage.`, 'bad');
      }
    } else {
      pulseStage('hero', 'guard', 600);
      sfx.guard();
      floatZero('hero', 'Zirah menahan');
      logLine(`<b>${esc(enemyName)}</b> menyerang, tetapi zirahmu menahan seluruhnya.`, 'dim');
    }
    setHp('hero', ev.hp, true);
    await wait(640);
    return;
  }

  if (ev.type === 'enemy_defeated') {
    sfx.death();
    const pt = anchor('enemy', 0.4);
    pulseStage('enemy', 'hit', 500);
    sparks(pt.x, pt.y, ['#c9a2ff', '#ffd9a8', '#8a5cf0', '#ffe9c0'], 20);
    burstFx(pt.x, pt.y, 'fx-burst', 620);
    await wait(220);
    document.getElementById('enemyFighter').classList.add('dead');
    logLine(`<b>${esc(ev.name)}</b> tumbang! Kau meraih <span class="gold">+${ev.reward} koin</span>.`, 'good');
    floatCoin(ev.reward, pt.x, pt.y - 26, 'koin');
    tweenCoin(ev.coin);
    sfx.coin();
    flashVignette('goldVignette', 900);
    await wait(820);
    return;
  }

  if (ev.type === 'stage_clear') {
    sfx.banner();
    if (ev.advanced) {
      logLine(`Tahap ${roman(ev.stage_before)} ditaklukkan. Gerbang menuju <b>Tahap ${roman(ev.stage_after)}</b> terbuka.`, 'good');
    } else {
      logLine('Ketiga tahap telah kau taklukkan — Sumpah Abu terpenuhi.', 'good');
    }
    await wait(380);
    return;
  }

  if (ev.type === 'hero_defeated') {
    sfx.death();
    sfx.fail();
    const pt = anchor('hero', 0.42);
    sparks(pt.x, pt.y, ['#ff8a7a', '#ffd0b0', '#6a1a22'], 14);
    await wait(160);
    document.getElementById('heroFighter').classList.add('dead');
    logLine(`Kau tumbang di ronde ${roman(ev.round)}. Koin penghiburan: <span class="gold">+${ev.reward}</span>.`, 'bad');
    tweenCoin(ev.coin);
    sfx.coin();
    await wait(950);
    return;
  }

  if (ev.type === 'potion') {
    sfx.heal();
    pulseStage('hero', 'heal', 960);
    const pt = anchor('hero', 0.42);
    burstFx(pt.x, pt.y, 'fx-pillar', 1020);
    floatHeal(ev.heal);
    setHp('hero', ev.hp, true);
    logLine(`Kau meminum ramuan — darahmu pulih <b>${ev.heal}</b>. Sisa ramuan: <b>${ev.potions}</b>.`, 'heal');
    await wait(860);
    return;
  }

  if (ev.type === 'block') {
    const pt = anchor('hero', 0.42);
    if (ev.perfect) {
      sfx.perfect();
      pulseStage('hero', 'guard', 680);
      burstFx(pt.x, pt.y - 8, 'fx-shield', 760);
      burstFx(pt.x, pt.y, 'fx-ring', 900);
      burstFx(pt.x, pt.y, 'fx-ring r2', 1000);
      burstFx(pt.x, pt.y, 'fx-ring r3', 1100);
      sparks(pt.x, pt.y, ['#bfe0ff', '#8fb8ff', '#ffffff', '#ffe6b0'], 14);
      floatZero('hero', 'Tahan Sempurna');
      showCallout('Tahan Sempurna!', 'Serangan berikutnya ×2', '', 1250);
      const badge = document.getElementById('buffBadge');
      if (badge) badge.classList.add('show');
      setHp('hero', ev.hp, true);
      logLine('<b>Tahan sempurna!</b> Tak ada damage — serangan berikutnya <span class="crit">×2</span>.', 'good');
      await wait(880);
    } else {
      sfx.guard();
      burstFx(pt.x, pt.y - 8, 'fx-shield', 720);
      await wait(130);
      if (ev.taken > 0) {
        sfx.hit();
        pulseStage('hero', 'hit', 470);
        floatDamage('hero', ev.taken);
        shakeScreen();
        flashVignette('hurtVignette', 620);
        sparks(pt.x, pt.y, ['#bfd4ff', '#8fa8e8', '#ffd0b0'], 8);
      } else {
        pulseStage('hero', 'guard', 600);
        floatZero('hero', 'Tertahan');
      }
      setHp('hero', ev.hp, true);
      logLine(`Kau menahan serangan — menerima <span class="${ev.taken > 0 ? 'bad' : 'good'}">${ev.taken}</span> damage (${ev.raw} ÷ 2 − ${ev.defense} zirah).`, ev.taken > 0 ? 'bad' : 'good');
      await wait(660);
    }
    return;
  }

  if (ev.type === 'buy') {
    if (ev.kind === 'potion') logLine(`Kau membeli <b>Ramuan Merah</b> seharga ${ev.price} koin.`, 'buy');
    else logLine(`Kau membeli <b>${esc(ev.name)}</b> seharga ${ev.price} koin.`, 'buy');
    return;
  }
}

/* ==========================================================================
   ALUR UTAMA
   ========================================================================== */
function askName() {
  if (locked || !state || state.phase !== 'ready' || modal) return;
  sfx.click();
  openModal({ type: 'namepick' });
}

async function startGame(name) {
  if (locked || !state || state.phase !== 'ready') return;
  if (name === undefined) { askName(); return; }
  if (modal && modal.type !== 'namepick') return;
  setLocked(true);
  sfx.click();
  try {
    const data = await api('/api/start', { name });
    modal = null; modalBack = null;
    applyState(data.state);
    setLocked(false);
    const e = data.state.enemy;
    const heroName = (data.state.hero && data.state.hero.name) || 'Peziarah';
    logRound(1);
    logLine(`<b>${esc(heroName)}</b> melangkah ke <b>${esc(data.state.stage_name)}</b>. ${e ? `<b>${esc(e.nama)}</b> menghadang!` : ''}`, 'dim');
    showBanner(`Tahap ${roman(data.state.stage)} — ${data.state.stage_name}`, 'Ronde I', e ? `Lawanmu: ${e.nama} (${e.max_hp} darah)` : '', '', 1500);
    sfx.banner();
  } catch (e) {
    setLocked(false);
    apiError(e);
  }
}

async function doAction(kind) {
  if (locked || !state || state.phase !== 'battle' || modal) return;
  if (kind === 'potion' && (state.potion.count <= 0 || state.hero.hp >= state.hero.max_hp)) return;
  if (!['attack', 'potion', 'block'].includes(kind)) return;
  setLocked(true);
  sfx.click();
  let data;
  try {
    data = await api('/api/action', { action: kind });
  } catch (e) {
    setLocked(false);
    apiError(e);
    return;
  }
  await playEvents(data.events, data.state);
  applyState(data.state);
  if (data.state.phase === 'round_won') {
    await wait(950);
    await advanceRound();
  } else if (data.state.phase === 'intermission') {
    setLocked(false);
    await enterIntermission(data.state, false);
  } else {
    setLocked(false);
  }
}

async function advanceRound() {
  if (locked && (!state || state.phase !== 'round_won')) return;
  setLocked(true);
  let data;
  try {
    data = await api('/api/next_round', {});
  } catch (e) {
    setLocked(false);
    apiError(e);
    return;
  }
  const ns = data.state;
  state = ns;
  document.body.dataset.phase = ns.phase;
  document.body.dataset.stage = String(ns.stage);
  renderHud(ns);
  renderEnemy(ns);
  renderActions(ns);
  renderOverlay(ns);
  renderProclaim(ns);
  await playEvents(data.events, ns);
  applyState(ns);
  if (ns.phase === 'battle' && ns.enemy) {
    showBanner(`Ronde ${roman(ns.round)}`, ns.enemy.is_boss ? 'Bos Menanti' : ns.enemy.nama, ns.enemy.is_boss ? `${ns.enemy.nama} — ${ns.enemy.max_hp} darah` : `Darah ${ns.enemy.max_hp} · Pukulan ${ns.enemy.incoming}`, '', 1350);
  }
  setLocked(false);
}

async function enterIntermission(s, instant) {
  if (instant) {
    openModal({ type: 'inter', view: 'summary' });
    return;
  }
  const su = s.summary || {};
  if (su.cleared) {
    const title = su.advanced ? 'Tahap Ditaklukkan' : 'Sumpah Terpenuhi';
    const sub = su.advanced && su.next_stage_name
      ? `Gerbang menuju ${su.next_stage_name} terbuka`
      : 'Ketiga tahap telah kau taklukkan';
    showBanner('Kemenangan', title, sub, su.advanced ? 'stage' : '', 1700);
  } else {
    showBanner('Kekalahan', 'Kau Tumbang', `Tumbang di ronde ${roman(su.round || s.round)} — ${s.stage_name}`, 'fail', 1700);
  }
  sfx.banner();
  await wait(1350);
  if (state && state.phase === 'intermission') {
    openModal({ type: 'inter', view: 'summary' });
  }
}

async function doBuy(kind, index) {
  if (locked || !state || state.phase !== 'intermission') return;
  setLocked(true);
  let data;
  try {
    data = await api('/api/buy', { kind, index });
  } catch (e) {
    setLocked(false);
    apiError(e);
    return;
  }
  const ev = data.events && data.events[0];
  const oldCoin = vis.coin;
  state = data.state;
  if (modal && modal.type === 'inter') modal = { type: 'inter', view: 'shop' };
  vis.coin = oldCoin;
  renderAll(state);
  if (ev) {
    logLine(ev.kind === 'potion'
      ? `Kau membeli <b>Ramuan Merah</b> seharga ${ev.price} koin.`
      : `Kau membeli <b>${esc(ev.name)}</b> seharga ${ev.price} koin.`, 'buy');
    tweenCoin(ev.coin);
  }
  sfx.buy();
  const sel = kind === 'potion' ? '[data-buy="potion"]' : `[data-buy="${kind}"][data-index="${index}"]`;
  const card = document.querySelector(sel);
  if (card) {
    card.classList.add('bought');
    setTimeout(() => card.classList.remove('bought'), 700);
  }
  sfx.click();
  if (kind === 'potion') toast('Ramuan Merah ditambahkan ke kantong.');
  else if (ev) toast(`${ev.name} kini kau pakai.`);
  await wait(300);
  setLocked(false);
}

async function continueGame() {
  if (locked) return;
  setLocked(true);
  sfx.click();
  try {
    const data = await api('/api/continue', {});
    modal = null; modalBack = null;
    applyState(data.state);
    clearLog();
    logLine(`Kau kembali ke ambang <b>${esc(data.state.stage_name)}</b>. Sumpah belum selesai.`, 'dim');
    setLocked(false);
  } catch (e) {
    setLocked(false);
    apiError(e);
  }
}

async function quitGame() {
  if (locked) return;
  setLocked(true);
  sfx.click();
  try {
    const data = await api('/api/quit', {});
    modal = { type: 'farewell' };
    applyState(data.state);
    logLine('Perjalanan disimpan. Sampai jumpa, peziarah.', 'dim');
    setLocked(false);
  } catch (e) {
    setLocked(false);
    apiError(e);
  }
}

async function doReset() {
  if (locked) return;
  setLocked(true);
  sfx.click();
  try {
    const data = await api('/api/reset', {});
    modal = null; modalBack = null;
    applyState(data.state);
    clearLog();
    logLine('Jejak lama terhapus. Perjalanan baru dimulai dari Rawa Terkutuk.', 'dim');
    toast('Perjalanan baru dimulai.');
    setLocked(false);
  } catch (e) {
    setLocked(false);
    apiError(e);
  }
}

/* ==========================================================================
   MODAL & INTERAKSI
   ========================================================================== */
function openRules() {
  if (modal && modal.type === 'confirm') return;
  sfx.click();
  openModal({ type: 'rules' });
}
function askReset() {
  sfx.click();
  modalBack = modal;
  openModal({ type: 'confirm' });
}
function closeOverlay() {
  sfx.click();
  if (modal && modal.type === 'confirm' && modalBack) {
    modal = modalBack; modalBack = null;
    renderOverlay(state);
    return;
  }
  modalBack = null;
  modal = null;
  renderOverlay(state);
  if (state && state.phase === 'intermission') openModal({ type: 'inter', view: 'summary' });
  else if (state && state.phase === 'farewell') openModal({ type: 'farewell' });
}

function bindEvents() {
  document.addEventListener('click', (ev) => {
    const t = ev.target instanceof Element ? ev.target : null;
    if (!t) return;
    const btn = t.closest('button, [data-close]');
    if (!btn || btn.disabled) return;

    if (btn.id === 'btnRules') { openRules(); return; }
    if (btn.id === 'btnSound') return;

    if (btn.matches('[data-close]')) { closeOverlay(); return; }
    if (btn.matches('[data-shop-back]')) {
      if (modal && modal.type === 'inter') { sfx.click(); modal = { type: 'inter', view: 'summary' }; renderOverlay(state); }
      return;
    }
    if (btn.matches('[data-open-shop]')) {
      if (modal && modal.type === 'inter') { sfx.click(); modal = { type: 'inter', view: 'shop' }; renderOverlay(state); }
      return;
    }
    if (btn.matches('[data-buy]')) {
      doBuy(btn.dataset.buy, btn.dataset.index ? Number(btn.dataset.index) : undefined);
      return;
    }
    if (btn.matches('[data-act-continue]')) { continueGame(); return; }
    if (btn.matches('[data-act-quit]')) { quitGame(); return; }
    if (btn.matches('[data-act-reset-confirm]')) { doReset(); return; }
    if (btn.matches('[data-reset-ask]')) { askReset(); return; }

    const act = btn.dataset.act;
    if (act === 'start') { startGame(); return; }
    if (act === 'attack' || act === 'potion' || act === 'block') { doAction(act); return; }
  });

  document.addEventListener('submit', (ev) => {
    const form = ev.target;
    if (!form || form.id !== 'nameForm') return;
    ev.preventDefault();
    if (locked) return;
    const input = document.getElementById('nameInput');
    startGame(input ? input.value : '');
  });

  document.addEventListener('keydown', (ev) => {
    if (ev.repeat || ev.ctrlKey || ev.metaKey || ev.altKey) return;
    const k = ev.key;
    if (k === 'Escape') {
      if (!modal) return;
      ev.preventDefault();
      if (modal.type === 'inter' && modal.view === 'shop') {
        sfx.click(); modal = { type: 'inter', view: 'summary' }; renderOverlay(state);
      } else {
        closeOverlay();
      }
      return;
    }
    if (modal || !state) return;
    if (state.phase === 'ready') {
      if (k === 'Enter') { ev.preventDefault(); startGame(); }
      return;
    }
    if (state.phase === 'battle') {
      if (k === '1') { ev.preventDefault(); doAction('attack'); }
      else if (k === '2') { ev.preventDefault(); doAction('potion'); }
      else if (k === '3') { ev.preventDefault(); doAction('block'); }
    }
  });
}

/* ==========================================================================
   MULAI
   ========================================================================== */
async function init() {
  initStars();
  initEmbers();
  initSoundButton();
  bindEvents();
  if (window.matchMedia && window.matchMedia('(hover: hover)').matches) {
    // fokus awal agar tombol Enter langsung bekerja tanpa klik
    window.addEventListener('load', () => { try { document.body.focus(); } catch (e) { /* abaikan */ } });
  }
  let s;
  try {
    const res = await fetch('/api/state', { cache: 'no-store' });
    const data = await res.json();
    if (!data || !data.ok) throw new Error('Gagal memuat keadaan permainan.');
    s = data.state;
  } catch (e) {
    applyState({
      phase: 'offline', stage: 1, max_stage: 3, stage_name: 'Rawa Terkutuk', stage_lore: '', stage_boss: 'Queen Slime',
      stages: [], round: 1, total_rounds: 5, wins: 0, coin: 0,
      hero: { name: 'Ksatria Abu', hp: 100, max_hp: 100, weapon: 'Tangan kosong', armor: 'Tanpa Armor', damage: 15, crit: 20, defense: 5, double_next: false, alive: true },
      potion: { count: 0, max: 6, price: 30, heal: 25 }, enemy: null, turn: 0, summary: null, farewell: null,
      shop: { weapons: [], armors: [], potion: { price: 30, count: 0, max: 6, heal: 25, full: false, affordable: false } },
    });
    document.getElementById('actions').innerHTML = `<div class="dock-idle">${icon('warn')}<span>Server lokal tidak terhubung</span></div>`;
    document.getElementById('turnHint').classList.remove('show');
    toast((e && e.message) || 'Server lokal tidak terhubung.', 'err');
    return;
  }

  applyState(s);

  if (s.phase === 'battle') {
    logRound(s.round);
    logLine(`Pertarungan dilanjutkan — ronde ${roman(s.round)} melawan <b>${esc(s.enemy ? s.enemy.nama : 'musuh')}</b>.`, 'dim');
    setLocked(false);
  } else if (s.phase === 'round_won') {
    logRound(s.round);
    logLine('Ronde diraih. Bersiap untuk ronde berikutnya…', 'dim');
    setLocked(true);
    await wait(700);
    await advanceRound();
  } else if (s.phase === 'intermission') {
    await enterIntermission(s, true);
  } else if (s.phase === 'farewell') {
    openModal({ type: 'farewell' });
  } else if (s.phase === 'ready') {
    if (s.coin > 0 && s.stage > 1) {
      logLine(`Perjalananmu tersimpan di <b>Tahap ${roman(s.stage)} — ${esc(s.stage_name)}</b>. Koinmu ${s.coin}.`, 'dim');
    } else if (s.coin > 0) {
      logLine(`Perjalananmu tersimpan di <b>${esc(s.stage_name)}</b>. Koinmu ${s.coin}.`, 'dim');
    } else {
      logLine('Kabut menyelimuti Rawa Terkutuk. Tekan <b>Masuk Arena</b> untuk memulai.', 'dim');
    }
  }
}

if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
else init();
</script>
</body>
</html>
"""

if __name__ == "__main__":
    raise SystemExit(main())
