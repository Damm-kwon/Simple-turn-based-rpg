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
defense = 5
crit_senjata = 20
maxpotion = 6
nama_armor = "Tanpa Armor"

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
    crit_senjata = data.get("crit_senjata", crit_senjata)
    nama_armor = data.get("nama_armor", nama_armor)
except FileNotFoundError:
    coin = 0
    potions = 0

# ----------------------------------------------------------- ENEMIES ------------------------------------------
enemies = {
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

# --- BOSSES ---
bosses = {
    1: {"nama": "Queen Slime", "hp": 180, "dmg": 18, "reward": 100},
    2: {"nama": "Goblin Lord", "hp": 250, "dmg": 23, "reward": 150},
    3: {"nama": "Orc Lord", "hp": 320, "dmg": 28, "reward": 200},
}

# ----------------------------------------------------------- PERLENGKAPAN ------------------------------------------------------
weapons = [
    {"nama": "Dagger", "dmg": 20, "harga": 150, "stages": 1, "crit": 20},
    {"nama": "Golok", "dmg": 25, "harga": 350, "stages": 2, "crit": 25},
    {"nama": "Pedang", "dmg": 30, "harga": 700, "stages": 3, "crit": 30},
]
# ------------------------------------------------------------- ARMOR -----------------------------------------------------------
armors = [
    {"nama": "Leather Armor", "defense": 7, "harga": 150, "stages": 1},
    {"nama": "Iron Armor", "defense": 10, "harga": 350, "stages": 2},
    {"nama": "Knight Armor", "defense": 15, "harga": 700, "stages": 3},
]
# -------------------------------------------------------- MAIN PROGRAM ---------------------------------------------------
keluar = False
while True:
    hero_hp = max_hp
    print("=" * 30)
    print(f"Stage   : {stages}")
    print(f"Senjata : {nama_senjata}")
    print(f"Armor   : {nama_armor} (def {defense})")
    print(f"Damage  : {dmg_hero}")
    print(f"Coin    : {coin}")
    print("=" * 30)
    input("Tekan Enter untuk mulai...")
    # ---STAGES Program---
    menang = 0
    # ---------------------------------------------------------- RONDE PROGRAM --------------------------------------------------
    for ronde in range(1, jumlah_ronde + 1):
        print(f"\n--- RONDE {ronde} ---")
        if ronde == jumlah_ronde:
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
        bonus = 0
        pengali = 1
        giliran = 0
        while enemy_hp > 0 and hero_hp > 0:
            giliran += 1
            jurus_kuat = ronde == jumlah_ronde and giliran % 3 == 0
            pukulan = dmg_enemy
            if jurus_kuat:
                pukulan = dmg_enemy * 2
                print(f"⚠️ {enemy['nama']} bersiap mengeluarkan jurus kuat!")
            print("=" * 30)
            print(f"HERO  {bar(hero_hp, 100)} {hero_hp}/100")
            print(
                f"{enemy['nama'].upper()}  {bar(enemy_hp,enemy['hp'])} {enemy_hp}/{enemy['hp']}"
            )
            print(f"DMG musuh: {pukulan} | Coin: {coin}")
            print("=" * 30)
            pilihan = input(f"1. Attack  2. Potion ({potions}) \n3. Block : ")

            # -------------------------------------------POTIONS---------------------------------------------------------

            if pilihan == "2" and potions > 0:
                hero_hp += 25
                hero_hp = min(hero_hp, max_hp)
                potions -= 1
                damage = 0

                print(f"HP kamu sekarang {hero_hp}")
                continue
            elif pilihan == "2":
                print("Potionmu habis")
                continue
            # ----------------------------------SISTEM BLOCK SERANGAN -------------------------------------------
            elif pilihan == "3":
                if random.randint(1, 100) <= 25:
                    block_damage = 0
                    pengali = 2
                    print("Perfect Block!!")
                else:
                    block_damage = max(pukulan // 2 - defense, 0)
                    hero_hp -= block_damage
                    bonus = dmg_hero + bonus
                    print(
                        f"Kamu menahan! Damage yang masuk: {block_damage}, sisa HP : {hero_hp}"
                    )
                continue
            else:

                # ------------------------------------------------ATTACK PROGRAM-----------------------------------

                peluangCrit = random.randint(1, 100)
                if peluangCrit <= crit_senjata:
                    crit = random.randint(5, 10)
                    damage = dmg_hero + crit
                    print("CRITICAL!")
                else:
                    damage = dmg_hero + 0
            damage = damage * pengali
            pengali = 1
            enemy_hp -= damage
            enemy_hp = max(enemy_hp, 0)
            print(f"Damage kamu : {damage}, sisa HP musuh: {enemy_hp}")

            if enemy_hp > 0:
                hero_hp -= max(pukulan - defense, 0)
                print(f"Musuh menyerang! {pukulan}, sisa HP hero {hero_hp}\n")
            else:
                print("Musuh kalah")

        if enemy_hp <= 0:
            hadiah = enemy["reward"]
            coin += hadiah
            menang += 1

            print(
                f"Selamat kamu menang! "
                f"Hadiah: {hadiah} coin, "
                f"Total coin: {coin}"
            )
        else:
            damage_masuk = enemy["hp"] - enemy_hp

            hadiah = min(damage_masuk // 4, enemy["reward"] // 3)

            coin += hadiah

            print(
                f"Kamu kalah! "
                f"Hadiah partisipasi: {hadiah} coin, "
                f"Total coin: {coin}\n"
            )
            break
    if menang == jumlah_ronde and stages < 3:
        stages += 1
        print(f"kamu naik ke stage {stages}")

    # --------------------------------------TOKO--------------------------------------------------
    while True:
        print("---MENU---")
        print("1. Toko 2. Lanjut \n3. Keluar")
        pilih = input("Pilih: ").strip()
        match pilih:
            case "1":
                keluar = False
                while True:
                    print("----Toko----")
                    print(f"Coin mu: {coin}")
                    print("1. Potion(30c) 2. Senjata \n3. Armor       4. Kembali")
                    Toko = input("Pilih:").strip()
                    match Toko:
                        case "1":
                            if potions >= maxpotion:
                                print("Potion mencapai batas")
                            elif coin >= 30:
                                coin -= 30
                                potions += 1
                                print(f"Potion kamu: {potions}")
                            else:
                                print("Coin tidak cukup!")
                        case "2":
                            print("Toko senjata segera dibuka!")
                            for nomor, senjata in enumerate(weapons, 1):
                                if stages >= senjata["stages"]:
                                    print(
                                        f"{nomor}. {senjata['nama']} - {senjata['harga']} coin, DMG : {senjata['dmg']}"
                                    )
                                else:
                                    print(f"{nomor}. ??? (terkunci)")
                            nomor_beli = input(
                                "PILIH NOMOR SENJATA (0 = batal): "
                            ).strip()

                            if nomor_beli in ["1", "2", "3"]:
                                senjata = weapons[int(nomor_beli) - 1]

                                if stages < senjata["stages"]:
                                    print("Senjata masih terkunci!")
                                elif coin < senjata["harga"]:
                                    print("Coin tidak cukup")
                                else:
                                    coin -= senjata["harga"]
                                    dmg_hero = senjata["dmg"]
                                    crit_senjata = senjata["crit"]
                                    nama_senjata = senjata["nama"]
                                    print(f"kamu membeli {senjata['nama']}!")
                        case "3":
                            for nomor, armor in enumerate(armors, 1):
                                if stages >= armor["stages"]:
                                    print(
                                        f"{nomor}. {armor['nama']} (def {armor['defense']}) - {armor['harga']} coin"
                                    )
                                else:
                                    print(f"{nomor}. ??? (terkunci)")
                                    nomor_beli = input(
                                        "PILIH NOMOR ARMOR (0 = batal): "
                                    ).strip()

                            if nomor_beli in ["1", "2", "3"]:
                                armor = armors[int(nomor_beli) - 1]

                                if stages < armor["stages"]:
                                    print("Armor masih terkunci!")
                                elif coin < armor["harga"]:
                                    print("Coin tidak cukup")
                                else:
                                    coin -= armor["harga"]
                                    defense = armor["defense"]
                                    nama_armor = armor["nama"]
                                    print(f"Kamu membeli {armor['nama']}!")
                        case "4":
                            print("Kembali")
                            keluar = True
                            break
            case "2":
                print("Lanjut bertarung!")
                break
            case "3":
                keluar = True
                break
    data = {
        "coin": coin,
        "potions": potions,
        "dmg_hero": dmg_hero,
        "nama_senjata": nama_senjata,
        "stages": stages,
        "crit_senjata": crit_senjata,
        "nama_armor": nama_armor,
    }

    with open("save.json", "w") as file:
        json.dump(data, file)

    if keluar:
        print("Permainan berakhir")
        break
