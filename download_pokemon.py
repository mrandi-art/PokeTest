#!/usr/bin/env python3
"""
Run once on VPS to download all Pokémon names + official artwork locally.
Usage: python3 download_pokemon.py
"""
import asyncio
import aiohttp
import os
import json

SPRITES_DIR = "pokemon_sprites"
DATA_FILE   = "pokemon_data.json"
os.makedirs(SPRITES_DIR, exist_ok=True)

# All IDs used across REGION_DEX (1–1025 covers everything)
ALL_IDS = list(range(1, 1026))

async def download_one(session, sem, pid, results):
    async with sem:
        img_path = os.path.join(SPRITES_DIR, f"{pid}.png")
        # Skip if already downloaded
        if os.path.exists(img_path) and pid in results:
            return

        try:
            url = f"https://pokeapi.co/api/v2/pokemon/{pid}"
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=15)) as r:
                if r.status != 200:
                    print(f"  #{pid}: HTTP {r.status}, skipping")
                    return
                data = await r.json()

            name = data["name"].replace("-", " ").title()
            artwork = data["sprites"]["other"]["official-artwork"]["front_default"]
            shiny   = data["sprites"]["other"]["official-artwork"]["front_shiny"]

            results[pid] = {"name": name, "artwork": artwork, "shiny": shiny}

            # Download artwork image
            if artwork and not os.path.exists(img_path):
                async with session.get(artwork, timeout=aiohttp.ClientTimeout(total=20)) as img_r:
                    if img_r.status == 200:
                        with open(img_path, "wb") as f:
                            f.write(await img_r.read())

            # Download shiny image
            shiny_path = os.path.join(SPRITES_DIR, f"{pid}_shiny.png")
            if shiny and not os.path.exists(shiny_path):
                async with session.get(shiny, timeout=aiohttp.ClientTimeout(total=20)) as img_r:
                    if img_r.status == 200:
                        with open(shiny_path, "wb") as f:
                            f.write(await img_r.read())

            print(f"  #{pid} {name} ✓")

        except Exception as e:
            print(f"  #{pid} ERROR: {e}")


async def main():
    # Load existing data
    results = {}
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE) as f:
            results = {int(k): v for k, v in json.load(f).items()}
        print(f"Resuming — {len(results)} already done")

    sem = asyncio.Semaphore(10)  # 10 concurrent requests
    connector = aiohttp.TCPConnector(limit=10)
    async with aiohttp.ClientSession(connector=connector) as session:
        tasks = [download_one(session, sem, pid, results) for pid in ALL_IDS]
        await asyncio.gather(*tasks)

    with open(DATA_FILE, "w") as f:
        json.dump({str(k): v for k, v in results.items()}, f)

    print(f"\nDone! {len(results)} Pokémon saved to {DATA_FILE} and {SPRITES_DIR}/")

asyncio.run(main())
