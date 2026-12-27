import random
import json


# --- UI ---
def bar(hp, max_hp):
    isi = max(hp, 0) * 10 // max_hp
    kosong = 10 - isi
    return "[" + "#" * isi + "-" * kosong + "]"


# --- ATURAN DASAR
lose_reward = 10
dmg_hero = 15
hero_hp = 100

# CURRENCY AND SHOP
harga_potion = 30

# --- GAME LOAD ---
try:
    with open("save.json", "r") as file:
        data = json.load(file)
    coin = data["coin"]
    potions = data["potions"]
except FileNotFoundError:
    coin = 0
    potions = 0

# enemies
enemies = [
    {"nama": "slime", "hp": 80, "dmg": 15},
    {"nama": "goblin", "hp": 90, "dmg": 20},
    {"nama": "slime", "hp": 100, "dmg": 25},
]

# --- MAIN PROGRAM ---

for ronde in range(1, 4):
    print(f"\n--- RONDE {ronde} ---")
    lose_reward = 10
    dmg_hero = 15
    hero_hp = 100
    enemy = random.choice(enemies)
    enemy_hp = enemy["hp"]
    dmg_enemy = enemy["dmg"]
    print(f"\n{enemy['nama']} muncul! HP : {enemy_hp}")
    while enemy_hp > 0 and hero_hp > 0:
        print("=" * 30)
        print(f"HERO  {bar(hero_hp, 100)} {hero_hp}/100")
        print(
            f"{enemy['nama'].upper()}  {bar(enemy_hp,enemy['hp'])} {enemy_hp}/{enemy['hp']}"
        )
        print(f"DMG musuh: {enemy['dmg']} | Coin: {coin}")
        print("=" * 30)
        pilihan = input(f"1. Attack  2. Potion ({potions}) : ")

        if pilihan == "2" and potions > 0:
            hero_hp += 25  # potion memulihkan berapa HP?
            potions -= 1  # berkurang satu
            damage = 0  # giliran ini tidak menyerang
            print(f"HP kamu sekarang {hero_hp}")
        else:
            # pindahkan kode crit dan damage ke sini
            peluangCrit = random.randint(1, 100)
            if peluangCrit > 80:
                crit = random.randint(5, 10)
                damage = dmg_hero + crit
                print("CRITICAL!")
            else:
                damage = dmg_hero + 0

        enemy_hp -= damage

        if enemy_hp > 0:
            hero_hp -= dmg_enemy
            print(f"Musuh menyerang! sisa HP hero {hero_hp}")
        else:
            enemy_hp = 0
            print("Musuh kalah")

        print(f"Damage kamu : {damage}, sisa HP musuh: {enemy_hp}")
    if enemy_hp <= 0:
        hadiah = hero_hp * 2
        coin += hadiah
        print(f"Selamat kamu menang!,hadiah kamu : {hadiah}, total coin : {coin}")
    else:
        damage_Masuk = enemy["hp"] - enemy_hp
        hadiah = damage_Masuk // 2
        coin += hadiah
        print(f"kamu kalah, hadiah kamu : {hadiah}, total coin : {coin}")

    beli = (
        input(f"Coin: {coin}. Beli potion seharga {harga_potion}? (y/n): ")
        .lower()
        .strip()
    )
    if beli == "y":
        if coin >= 30:
            coin -= 30
            potions += 1
            print(f"Potion kamu: {potions}")
        else:
            print("Coin tidak cukup!")
    data = {"coin": coin, "potions": potions}

    with open("save.json", "w") as file:
        json.dump(data, file)
