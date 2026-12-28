import random
import json


# --- UI ---
def bar(hp, max_hp):
    isi = max(hp, 0) * 10 // max_hp
    kosong = 10 - isi
    return "[" + "#" * isi + "-" * kosong + "]"


# --- ATURAN DASAR
max_hp = 100
lose_reward = 10
dmg_hero = 15
hero_hp = max_hp
stages = 1
nama_senjata = "Tangan kosong"
jumlah_ronde = 5

# CURRENCY AND SHOP
harga_potion = 30

# --- GAME LOAD ---
try:
    with open("save.json", "r") as file:
        data = json.load(file)
    coin = data["coin"]
    potions = data["potions"]
    dmg_hero = data.get("dmg_hero", dmg_hero)
    nama_senjata = data.get("nama_senjata", nama_senjata)
    stages = data.get("stages", stages)
except FileNotFoundError:
    coin = 0
    potions = 0

# enemies
enemies = {
    1: [
        {"nama": "slime", "hp": 80, "dmg": 15},
        {"nama": "goblin", "hp": 90, "dmg": 20},
        {"nama": "Orc", "hp": 100, "dmg": 25},
    ],
    2: [
        {"nama": "Great Slime", "hp": 90, "dmg": 20},
        {"nama": "Great Goblin", "hp": 120, "dmg": 25},
        {"nama": "Great Orc", "hp": 150, "dmg": 30},
    ],
    3: [
        {"nama": "Apex Slime", "hp": 115, "dmg": 25},
        {"nama": "Apex Goblin", "hp": 170, "dmg": 30},
        {"nama": "Apex Orc", "hp": 200, "dmg": 35},
    ],
}

bosses = {
    1: [
        {"nama": "Queen Slime", "hp": 300, "dmg": 25},
    ],
    2: [
        {"nama": "Goblin Lord", "hp": 330, "dmg": 25},
    ],
    3: [{"nama": "Orc Lord", "hp": 370, "dmg": 25}],
}

# --- WEAPON ---
weapons = [
    {"nama": "dagger", "dmg": 20, "harga": 150, "stages": 1},
    {"nama": "golok", "dmg": 25, "harga": 200, "stages": 2},
    {"nama": "pedang", "dmg": 30, "harga": 250, "stages": 3},
]
keluar = False
# --- MAIN PROGRAM ---
while True:
    hero_hp = max_hp
    print("=" * 30)
    print(f"Senjata : {nama_senjata}")
    print(f"Damage  : {dmg_hero}")
    print(f"Stage   : {stages}")
    print("=" * 30)
    input("Tekan Enter untuk mulai...")
    # ---STAGES Program---
    menang = 0
    # --- RONDE PROGRAM ---
    for ronde in range(1, jumlah_ronde + 1):
        print(f"\n--- RONDE {ronde} ---")
        if ronde == 5:
            enemy = bosses[stages]
            print(f"BOSS {enemy['nama']} TELAH MUNCUL!!!")
        else:
            enemy = random.choice(enemies[stages])

            hero_hp = max(hero_hp, 0)
            hero_hp += max_hp * 25 // 100
            if hero_hp > max_hp:
                hero_hp = max_hp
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
                hero_hp += 25
                potions -= 1
                damage = 0

                print(f"HP kamu sekarang {hero_hp}")
                continue
            else:

                peluangCrit = random.randint(1, 100)
                if peluangCrit > 80:
                    crit = random.randint(5, 10)
                    damage = dmg_hero + crit
                    print("CRITICAL!")
                else:
                    damage = dmg_hero + 0

            enemy_hp -= damage
            enemy_hp = max(enemy_hp, 0)
            print(f"Damage kamu : {damage}, sisa HP musuh: {enemy_hp}")

            if enemy_hp > 0:
                hero_hp -= dmg_enemy
                print(f"Musuh menyerang! sisa HP hero {hero_hp}")
            else:
                print("Musuh kalah")

        if enemy_hp <= 0:
            hadiah = hero_hp * 2
            coin += hadiah
            menang += 1
            print(f"Selamat kamu menang!,hadiah kamu : {hadiah}, total coin : {coin}")
        else:
            damage_Masuk = enemy["hp"] - enemy_hp
            hadiah = damage_Masuk // 2
            coin += hadiah
            print(f"kamu kalah, hadiah kamu : {hadiah} coin , total coin : {coin}")

    if menang == jumlah_ronde:
        stages += 1
        print(f"kamu naik ke stage {stages}")
    # --- TOKO ---
    while True:
        print(f"\n--- TOKO (Coin: {coin}) ---")
        print("1. Potion (30 coin)")
        print("2. Senjata")
        print("3. Lanjut")
        print("4. Keluar")
        pilih = input("Pilih: ").strip()
        match pilih:
            case "1":
                if coin >= 30:
                    coin -= 30
                    potions += 1
                    print(f"Potion kamu: {potions}")
                else:
                    print("Coin tidak cukup!")
            case "2":
                print("Toko senjata segera dibuka!")
                for nomor, senjata in enumerate(weapons, 1):
                    if stages >= senjata["stages"]:
                        print(f"{nomor}. {senjata['nama']} - {senjata['harga']} coin")
                    else:
                        print(f"{nomor}. ??? (terkunci)")
                nomor_beli = input("PILIH NOMOR SENJATA (0 = batal): ").strip()

                if nomor_beli in ["1", "2", "3"]:
                    senjata = weapons[int(nomor_beli) - 1]

                    if stages < senjata["stages"]:
                        print("Senjata masih terkunci!")
                    elif coin < senjata["harga"]:
                        print("Coin tidak cukup")
                    else:
                        coin -= senjata["harga"]
                        dmg_hero = senjata["dmg"]
                        nama_senjata = senjata["nama"]
                        print(f"kamu membeli {senjata["nama"]}!")
            case "3":
                print("Lanjut bertarung!")
                break
            case "4":
                keluar = True
                break
    data = {
        "coin": coin,
        "potions": potions,
        "dmg_hero": dmg_hero,
        "nama_senjata": nama_senjata,
        "stages": stages,
    }

    with open("save.json", "w") as file:
        json.dump(data, file)

    if keluar:
        print("Permainan berakhir")
        break
