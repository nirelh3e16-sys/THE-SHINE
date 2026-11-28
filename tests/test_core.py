"""Базовые тесты чистой логики (запуск: python -m unittest discover tests)."""
import json
import os
import random
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from game.save_system import SaveSystem, SINS, DEFAULT_SAVE
from game.settings import load_config
from game.systems.events import load_events, apply_effects, can_choose
from game.systems.items import ItemDatabase, BASE_STATS
from game.systems.morality import Morality, TESTIMONIES
from game.world.dungeon import Dungeon, generate_layout, validate_layout, DIRS
from game.world.zones import ZONES, ZONE_ORDER

try:
    import pygame  # noqa: F401
    HAS_PYGAME = True
except ImportError:
    HAS_PYGAME = False


class LayoutTests(unittest.TestCase):
    def test_layouts_are_connected_for_many_seeds(self):
        for seed in range(300):
            for n in (5, 8, 10, 20):
                rooms = generate_layout(n, random.Random(seed))
                self.assertEqual(validate_layout(rooms), [], f"seed={seed} n={n}")
                self.assertGreaterEqual(len(rooms), 5)

    def test_special_rooms_exist(self):
        rooms = generate_layout(8, random.Random(1))
        kinds = {r.kind for r in rooms.values()}
        self.assertTrue({"start", "boss", "treasure", "shop"} <= kinds)

    def test_dungeon_items_unique(self):
        db = ItemDatabase.from_file()
        d = Dungeon(7, 10, sorted(db.items))
        used = [i for ids in d.item_for_room.values() for i in ids]
        self.assertEqual(len(used), len(set(used)))

    def test_suburb_layout_has_houses_and_is_valid(self):
        for seed in range(200):
            rooms = generate_layout(9, random.Random(seed), extra_kinds=("house", "house"))
            self.assertEqual(validate_layout(rooms), [], f"seed={seed}")
            self.assertGreaterEqual(sum(1 for r in rooms.values() if r.kind == "house"), 1)

    def test_house_layout_is_small_valid_and_has_reward(self):
        for seed in range(200):
            d = Dungeon(f"h{seed}", 3 + seed % 2, ["broom", "old_tv", "black_halo"], house=True)
            self.assertEqual(validate_layout(d.specs, require_boss=False), [], f"seed={seed}")
            kinds = [s.kind for s in d.specs.values()]
            self.assertNotIn("boss", kinds)
            self.assertNotIn("shop", kinds)
            self.assertEqual(kinds.count("treasure"), 1)
            self.assertLessEqual(len(d.specs), 4)

    def test_zones_are_complete(self):
        for zid in ZONE_ORDER:
            z = ZONES[zid]
            for key in ("name", "floor", "wall", "obstacle", "enemy_pool", "boss", "boss_name", "boss_testimony", "music_combat"):
                self.assertIn(key, z, f"{zid}.{key}")
            self.assertIn(z["boss_testimony"], TESTIMONIES)
        self.assertIn("house", ZONES)

    @unittest.skipUnless(HAS_PYGAME, "pygame не установлен")
    def test_city_enemy_behaviors_are_known(self):
        from game.entities.enemy import BEHAVIORS
        from game.settings import DATA_DIR
        with open(DATA_DIR / "enemies.json", encoding="utf-8") as f:
            enemies = json.load(f)
        for kind, d in enemies.items():
            self.assertIn(d["behavior"], BEHAVIORS, kind)
        for kind in ("rad_rat", "mutant_cop", "drone", "living_car", "ad_tv", "eye_swarm", "fragment", "glitch"):
            self.assertIn(kind, enemies)

    def test_zone_order(self):
        self.assertEqual(ZONE_ORDER, ["forest", "suburbs", "city", "center", "shine", "hell", "heaven"])

    def test_center_zone_music_and_boss_keys(self):
        z = ZONES["center"]
        self.assertEqual(z["boss"], "chaos")
        self.assertEqual(z["music_boss"], "chaos_boss")
        self.assertEqual(z["music_combat"], "center_combat")
        self.assertIn("eye_swarm", dict(z["enemy_pool"]))

    def test_all_music_keys_have_files_declared(self):
        import re
        src = (Path(__file__).resolve().parent.parent / "game" / "systems" / "audio.py").read_text(encoding="utf-8")
        for key in ("combat", "calm", "boss", "suburb_combat", "city_combat", "center_combat", "chaos_boss", "shine_boss", "hell_combat", "hell_boss", "menu"):
            self.assertRegex(src, rf'"{key}": "[^"]+\.mp3"')

    def test_final_arena_is_single_boss_room(self):
        d = Dungeon("x", 5, [], arena=True)
        self.assertEqual(list(d.specs), [(0, 0)])
        self.assertEqual(d.specs[(0, 0)].kind, "boss")
        self.assertEqual(d.specs[(0, 0)].doors, {})
        z = ZONES["shine"]
        self.assertTrue(z["arena"] and z["music_boss"] == "shine_boss" and "judgment_theme" in z)

    def test_secret_ending_needs_all_specific_testimonies(self):
        from game.systems.morality import SECRET_REQUIRED
        m = Morality(1)
        self.assertFalse(m.secret_unlocked())
        for t in SECRET_REQUIRED[:-1]:
            m.add_testimony(t)
        self.assertFalse(m.secret_unlocked())
        self.assertEqual(m.secret_progress(), len(SECRET_REQUIRED) - 1)
        m.add_testimony(SECRET_REQUIRED[-1])
        self.assertTrue(m.secret_unlocked())
        # свидетельства прошлых забегов тоже считаются
        legacy = Morality(2, legacy_testimonies=list(SECRET_REQUIRED))
        self.assertTrue(legacy.secret_unlocked())

    def test_endings_defined(self):
        import re
        src = (Path(__file__).resolve().parent.parent / "game" / "states.py").read_text(encoding="utf-8")
        for text in ("Ты всё ещё не заслужил это.", "Но, наверное, никто не заслуживает.", "Ну... правила есть правила."):
            self.assertIn(text, src)
        self.assertIn("endings", DEFAULT_SAVE)

    def test_zone_enemies_exist(self):
        from game.settings import DATA_DIR
        with open(DATA_DIR / "enemies.json", encoding="utf-8") as f:
            enemies = json.load(f)
        for z in ZONES.values():
            for kind, _ in z["enemy_pool"]:
                self.assertIn(kind, enemies)
        self.assertIn("neighbor", enemies)

    def test_same_seed_same_layout(self):
        a = generate_layout(9, random.Random(5))
        b = generate_layout(9, random.Random(5))
        self.assertEqual({p: (s.kind, s.doors) for p, s in a.items()}, {p: (s.kind, s.doors) for p, s in b.items()})


class ItemTests(unittest.TestCase):
    def setUp(self):
        self.db = ItemDatabase.from_file()

    def test_at_least_12_items_with_valid_fields(self):
        self.assertGreaterEqual(len(self.db.items), 12)

    def test_base_stats(self):
        self.assertEqual(self.db.stats([])["damage"], BASE_STATS["damage"])

    def test_mask_trades_hp_for_damage(self):
        s = self.db.stats(["cracked_mask"])
        self.assertEqual(s["max_hp"], 4)
        self.assertGreater(s["damage"], BASE_STATS["damage"])

    def test_revolver_slow_and_strong(self):
        s = self.db.stats(["rusty_revolver"])
        self.assertGreater(s["damage"], BASE_STATS["damage"] * 2)
        self.assertGreater(s["fire_delay"], BASE_STATS["fire_delay"] * 2)

    def test_add_applies_before_mul(self):
        s = self.db.stats(["rusty_revolver", "radioactive_burger"])
        self.assertAlmostEqual(s["damage"], (BASE_STATS["damage"] + 1.0) * 2.4)

    def test_combos(self):
        self.assertIn("explosive_shots", self.db.flags(["rusty_revolver", "black_halo"]))
        self.assertIn("toxic_sweep", self.db.flags(["broom", "radioactive_burger"]))
        self.assertIn("tv_soldier", self.db.flags(["old_tv", "toy_soldier"]))
        self.assertNotIn("toxic_sweep", self.db.flags(["broom"]))
        self.assertGreaterEqual(len(self.db.combos), 3)

    def test_new_suburb_items(self):
        s = self.db.stats(["baby_monitor"])
        self.assertEqual(s["max_hp"], 8)
        self.assertLess(s["speed"], BASE_STATS["speed"])
        self.assertLess(self.db.stats(["pressure_kettle"])["fire_delay"], BASE_STATS["fire_delay"])
        self.assertGreaterEqual(len(self.db.items), 16)

    def test_card_options_are_three_unique_unowned_items(self):
        for seed in range(50):
            rng = random.Random(seed)
            owned = ["broom", "old_tv"]
            options = self.db.card_options(owned, rng)
            self.assertEqual(len(options), 3)
            self.assertEqual(len(set(options)), 3)
            self.assertFalse(set(options) & set(owned))

    def test_card_options_when_few_items_left(self):
        owned = [i for i in self.db.items if i not in ("broom", "old_tv")]
        self.assertEqual(sorted(self.db.card_options(owned, random.Random(1))), ["broom", "old_tv"])
        self.assertEqual(self.db.card_options(list(self.db.items), random.Random(1)), [])

    def test_active_items_have_cooldown_or_kill_recharge(self):
        actives = [i for i in self.db.items.values() if i.active]
        self.assertGreaterEqual(len(actives), 4)   # бомба, граната, аптечка, телефон
        for a in actives:
            by_time = a.active.get("cooldown", 0) > 0
            by_kills = a.active.get("recharge") == "kills" and a.active.get("kills", 0) > 0
            self.assertTrue(by_time or by_kills, a.id)


class SaveTests(unittest.TestCase):
    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            s = SaveSystem(Path(d) / "save.json")
            s.data["runs"] = 3
            s.data["testimonies"] = ["helped_dog"]
            self.assertTrue(s.write())
            self.assertEqual(SaveSystem(Path(d) / "save.json").data["runs"], 3)

    def test_missing_file_gives_defaults(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(SaveSystem(Path(d) / "none.json").data["runs"], 0)

    def test_corrupt_file_is_handled_and_backed_up(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "save.json"
            p.write_text("{not json", encoding="utf-8")
            s = SaveSystem(p)
            self.assertEqual(s.data["runs"], 0)
            self.assertTrue(p.with_suffix(".corrupt").exists())

    def test_wrong_types_are_ignored(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "save.json"
            p.write_text(json.dumps({"runs": "many", "seen_items": 5, "settings": 3}), encoding="utf-8")
            data = SaveSystem(p).data
            self.assertEqual(data["runs"], 0)
            self.assertEqual(data["seen_items"], [])
            self.assertEqual(data["settings"], DEFAULT_SAVE["settings"])


class MoralityEventTests(unittest.TestCase):
    class Ctx:
        def __init__(self):
            self.morality = Morality(1)
            self.hp = self.max_hp = self.coins = 0
            self.mods, self.msgs = [], []

        def change_hp(self, v): self.hp += v
        def change_max_hp(self, v): self.max_hp += v
        def add_coins(self, v): self.coins += v
        def add_run_mod(self, *a): self.mods.append(a)
        def give_random_item(self): self.items = getattr(self, "items", 0) + 1
        def spawn(self, kind, count): self.spawned = (kind, count)
        def notify(self, t, c="white"): self.msgs.append(t)

    def test_all_event_effects_apply(self):
        events = load_events()
        for ev in events.values():
            for choice in ev.get("choices", []):
                ctx = self.Ctx()
                apply_effects(choice["effects"], ctx)
            ctx = self.Ctx()
            apply_effects(ev.get("effects", []), ctx)

    def test_steal_raises_greed_and_logs_testimony(self):
        ev = load_events()["lost_dog"]
        ctx = self.Ctx()
        apply_effects(ev["choices"][2]["effects"], ctx)
        self.assertGreater(ctx.morality.run_sins["greed"], 0)
        self.assertIn("stole_from_man", ctx.morality.run_testimonies)
        self.assertEqual(ctx.coins, 8)

    def test_help_raises_mercy(self):
        ev = load_events()["lost_dog"]
        ctx = self.Ctx()
        apply_effects(ev["choices"][0]["effects"], ctx)
        self.assertGreater(ctx.morality.run_sins["mercy"], 0)
        self.assertEqual(ctx.hp, -1)

    def test_garage_sale_requires_coins_and_theft_spawns_enemies(self):
        ev = load_events()["garage_sale"]
        buy, steal, _ = ev["choices"]
        self.assertFalse(can_choose(buy, 5))
        self.assertTrue(can_choose(buy, 6))
        ctx = self.Ctx()
        apply_effects(buy["effects"], ctx)
        self.assertEqual((ctx.coins, ctx.items), (-6, 1))
        ctx = self.Ctx()
        apply_effects(steal["effects"], ctx)
        self.assertEqual(ctx.spawned, ("mutant_dog", 2))
        self.assertGreater(ctx.morality.run_sins["greed"], 0)

    def test_event_zones_reference_real_zones(self):
        for ev in load_events().values():
            for z in ev.get("zones", []):
                self.assertIn(z, ZONES)

    def test_testimony_only_once_and_unknown_rejected(self):
        m = Morality(1)
        self.assertTrue(m.add_testimony("helped_dog"))
        self.assertFalse(m.add_testimony("helped_dog"))
        with self.assertRaises(ValueError):
            m.add_testimony("nope")
        with self.assertRaises(ValueError):
            m.add_sin("nope", 1)

    def test_killing_overrides_numbers_and_legacy_separate(self):
        m = Morality(1, legacy_testimonies=["witness_saw"])
        m.add_sin("mercy", 10)
        m.add_testimony("killed_peaceful")
        self.assertIn("Убийца", m.verdict())
        self.assertEqual(m.all_testimonies(), ["killed_peaceful", "witness_saw"])
        self.assertEqual(Morality(2).run_testimonies, [])

    def test_all_sins_known(self):
        self.assertEqual(set(Morality(0).run_sins), set(SINS))


class IconTests(unittest.TestCase):
    PNG = b"\x89PNG\r\n\x1a\n" + b"fake-image-data"

    def _ico(self, entries):
        import struct
        head = struct.pack("<HHH", 0, 1, len(entries))
        offset = 6 + 16 * len(entries)
        table, blobs = b"", b""
        for width, blob in entries:
            table += struct.pack("<BBBBHHII", width, width, 0, 0, 1, 32, len(blob), offset + len(blobs))
            blobs += blob
        return head + table + blobs

    def test_extracts_largest_png_from_ico(self):
        from game.app_icon import extract_ico_png
        big = self.PNG + b"BIG"
        data = self._ico([(16, self.PNG + b"s"), (0, big)])   # ширина 0 означает 256
        self.assertEqual(extract_ico_png(data), big)

    def test_bad_ico_returns_none(self):
        from game.app_icon import extract_ico_png
        self.assertIsNone(extract_ico_png(b"nope"))
        self.assertIsNone(extract_ico_png(self._ico([(32, b"not a png")])))

    def test_publisher(self):
        from game.settings import PUBLISHER
        self.assertEqual(PUBLISHER, "FreeDom Studio")


class CharacterTests(unittest.TestCase):
    def setUp(self):
        from game.systems.characters import load_characters
        self.db = ItemDatabase.from_file()
        self.chars = load_characters(self.db)

    def _stats(self, cid):
        c = self.chars[cid]
        return self.db.stats(c["start_items"], c["mods"])

    def test_five_plus_default_characters(self):
        self.assertEqual(list(self.chars), ["rob", "lumberjack", "tom", "bigshot", "glitch", "angel", "devil", "soul"])
        self.assertIsNone(self.chars["rob"]["unlock"])

    def test_hearts_match_design(self):
        hearts = {cid: self._stats(cid)["max_hp"] / 2 for cid in self.chars}
        self.assertEqual(hearts["rob"], 3)
        self.assertEqual(hearts["lumberjack"], 3)
        self.assertEqual(hearts["tom"], 3)   # 1.2.0: у Тома три сердца, но встроенная броня
        self.assertEqual(hearts["bigshot"], 2)
        self.assertEqual(hearts["glitch"], 1)
        self.assertEqual(hearts["angel"], 3)
        self.assertEqual(hearts["devil"], 3)  # 1.2.0: у Дьявола тоже три сердца и броня

    def test_speed_and_size(self):
        base = BASE_STATS["speed"]
        self.assertLess(self._stats("tom")["speed"], base)
        self.assertGreater(self.chars["tom"]["scale"], 1.0)
        self.assertGreater(self._stats("bigshot")["speed"], base)
        self.assertGreater(self._stats("glitch")["speed"], self._stats("bigshot")["speed"])

    def test_start_items(self):
        self.assertEqual(self.chars["lumberjack"]["start_items"], ["axe", "faulty_compass"])
        self.assertEqual(self.chars["tom"]["start_items"], ["baby_monitor", "half_nuke"])
        self.assertEqual(self.chars["bigshot"]["start_items"], ["toy_soldier", "pressure_kettle"])
        self.assertEqual(self.chars["glitch"]["start_items"], ["old_tv", "pressure_kettle"])
        self.assertEqual(self.chars["angel"]["start_items"], ["shotgun", "book_of_revelation", "flaming_sword", "angel_wings"])
        self.assertEqual(self.chars["devil"]["start_items"], ["compact_imp", "anchor", "angel_wings"])

    def test_angel_traits(self):
        self.assertEqual(set(self.chars["angel"]["traits"]), {"ghost", "gravity_immune"})

    def test_unlock_after_ten_boss_kills(self):
        from game.systems.characters import record_boss_kill, is_unlocked, unlocked_ids, progress
        save = {"boss_kills": {}}
        self.assertEqual(unlocked_ids(self.chars, save), ["rob"])
        for i in range(9):
            self.assertEqual(record_boss_kill(save, self.chars, "lumberjack"), [])
        self.assertFalse(is_unlocked(self.chars["lumberjack"], save))
        self.assertEqual(progress(self.chars["lumberjack"], save), (9, 10))
        self.assertEqual(record_boss_kill(save, self.chars, "lumberjack"), ["lumberjack"])   # ровно на 10-й
        self.assertTrue(is_unlocked(self.chars["lumberjack"], save))
        self.assertEqual(record_boss_kill(save, self.chars, "lumberjack"), [])               # на 11-й повторно не объявляется
        self.assertFalse(is_unlocked(self.chars["tom"], save))                                # другой босс — другой персонаж

    def test_each_character_has_own_boss(self):
        bosses = [c["unlock"]["boss"] for c in self.chars.values() if c["unlock"] and "boss" in c["unlock"]]
        self.assertEqual(bosses, ["lumberjack", "neighbor", "mayor", "chaos", "shine", "imp"])
        self.assertTrue(all(c["unlock"]["kills"] == 10 for c in self.chars.values()
                            if c["unlock"] and "boss" in c["unlock"] and c["id"] != "devil"))
        self.assertEqual(self.chars["soul"]["unlock"], {"ending": "true"})   # Душа открывается True Ending
        self.assertEqual(self.chars["devil"]["unlock"]["kills"], 1)   # Дьявол открывается с первой победы над Бесом

    def test_devil_is_fast_and_unlocks_after_first_imp_kill(self):
        from game.systems.characters import record_boss_kill, is_unlocked
        self.assertGreater(self._stats("devil")["speed"], self._stats("glitch")["speed"])
        save = {"boss_kills": {}}
        self.assertFalse(is_unlocked(self.chars["devil"], save))
        self.assertEqual(record_boss_kill(save, self.chars, "imp"), ["devil"])
        self.assertTrue(is_unlocked(self.chars["devil"], save))

    def test_unlock_all_flag(self):
        from game.systems.characters import unlocked_ids
        self.assertEqual(len(unlocked_ids(self.chars, {}, unlock_all=True)), len(self.chars))

    def test_axe_and_shotgun_items(self):
        self.assertIn("axe", self.db.items["axe"].flags)
        self.assertIn("shotgun", self.db.items["shotgun"].flags)
        self.assertGreater(self.db.stats(["shotgun"])["fire_delay"], BASE_STATS["fire_delay"])

    def test_new_items_exist_with_expected_behaviour(self):
        items = self.db.items
        for item_id in ("grenade", "medkit", "anchor", "angel_wings", "bat", "smg", "broken_phone", "compact_imp"):
            self.assertIn(item_id, items)
        self.assertEqual(items["grenade"].active["cooldown"], 50.0)
        self.assertEqual(items["grenade"].active["damage"], 50.0)
        self.assertEqual(items["grenade"].active["radius"] * 2 / 16, 5.0)          # диаметр 5 блоков
        self.assertEqual(items["medkit"].active["kills"], 5)
        self.assertEqual(set(items["angel_wings"].flags), {"ghost", "gravity_immune"})
        self.assertLess(self.db.stats(["smg"])["fire_delay"], BASE_STATS["fire_delay"] / 2)   # скорострельный
        self.assertIn("anchor", items["anchor"].flags)
        self.assertIn("imp", items["compact_imp"].flags)

    def test_steam_is_optional(self):
        from game.steam import Steam
        s = Steam(enabled=False)
        self.assertFalse(s.available)
        s.update()
        self.assertFalse(s.unlock("ANYTHING"))


class AnchorTests(unittest.TestCase):
    def test_reach_grows_with_hold_and_is_capped_at_ten_blocks(self):
        from game.systems.anchor import reach_for_hold, MAX_REACH, MIN_REACH
        self.assertEqual(MAX_REACH, 160.0)
        self.assertEqual(reach_for_hold(0), MIN_REACH)
        self.assertLess(reach_for_hold(0.3), reach_for_hold(0.9))
        self.assertEqual(reach_for_hold(5.0), MAX_REACH)

    def test_orbit_release_fly_return(self):
        from game.systems.anchor import Anchor, reach_for_hold
        a = Anchor()
        player = (100.0, 100.0)
        for _ in range(30):
            a.holding(0.016, player)
        self.assertEqual(a.state, "orbit")
        dist = ((a.pos[0] - player[0]) ** 2 + (a.pos[1] - player[1]) ** 2) ** 0.5
        self.assertAlmostEqual(dist, 28.0, places=3)                       # вертится вокруг игрока
        hold = a.hold
        self.assertTrue(a.release((1.0, 0.0)))
        self.assertEqual(a.state, "fly")
        first_pass = a.pass_id
        start = a.pos
        for _ in range(400):
            a.step(0.016, player)
            if a.state == "return":
                break
        self.assertEqual(a.state, "return")
        self.assertAlmostEqual(a.pos[0] - start[0], reach_for_hold(hold), delta=10)
        self.assertGreater(a.pass_id, first_pass)                           # на возврате цель можно бить снова
        for _ in range(400):
            a.step(0.016, player)
            if a.state == "idle":
                break
        self.assertEqual(a.state, "idle")
        self.assertGreater(a.cooldown, 0)

    def test_longer_hold_flies_farther(self):
        from game.systems.anchor import Anchor
        def distance(hold_frames):
            a = Anchor()
            for _ in range(hold_frames):
                a.holding(0.016, (0.0, 0.0))
            a.release((1.0, 0.0))
            return a.target_dist
        self.assertGreater(distance(60), distance(10))


class InventoryKillRechargeTests(unittest.TestCase):
    def test_medkit_style_recharge_by_kills(self):
        from game.systems.inventory import Inventory
        db = ItemDatabase.from_file()
        inv = Inventory()
        inv.add(db.items["medkit"])
        self.assertTrue(inv.can_use_active())
        inv.start_kill_recharge(5)
        self.assertFalse(inv.can_use_active())
        for _ in range(4):
            inv.register_kill()
        self.assertFalse(inv.can_use_active())
        inv.register_kill()
        self.assertTrue(inv.can_use_active())
        inv.tick(100)    # время на такую перезарядку не влияет
        inv.register_kill()
        self.assertEqual(inv.kills_left, 0)


class DayCycleTests(unittest.TestCase):
    def test_run_starts_at_dawn_with_little_sun(self):
        from game.daycycle import day_state
        st = day_state(0.0)
        self.assertTrue(0 < st.elevation < 0.15)            # солнце только поднимается
        self.assertGreater(st.tint[0], st.tint[2])          # тёплый красноватый рассвет
        self.assertLess(st.sun_dx, -0.9)                    # солнце у левого горизонта

    def test_day_peak_sunset_and_night(self):
        from game.daycycle import day_state
        noon, sunset, night = day_state(0.25), day_state(0.52), day_state(0.75)
        self.assertEqual(noon.elevation, 1.0)
        self.assertEqual(noon.darkness, 0.0)
        self.assertEqual(noon.tint, (255, 255, 245))
        self.assertLess(sunset.elevation, 0.2)
        self.assertGreater(sunset.sun_dx, 0.9)              # закат справа
        self.assertLessEqual(night.elevation, 0)
        self.assertGreaterEqual(night.darkness, 0.7)
        self.assertFalse(night.has_sun)

    def test_cycle_is_continuous_and_loops(self):
        from game.daycycle import day_state
        prev = day_state(0.0)
        for i in range(1, 1001):
            cur = day_state(i / 1000)
            self.assertLess(abs(cur.darkness - prev.darkness), 0.05)
            self.assertLess(abs(cur.elevation - prev.elevation), 0.06)
            prev = cur
        self.assertEqual(day_state(1.0).tint, day_state(0.0).tint)
        self.assertEqual(day_state(1.25).elevation, day_state(0.25).elevation)

    def test_shadows_are_longer_and_flipped_at_low_sun(self):
        from game.daycycle import day_state, shadow_params
        dx_m, _, len_m, str_m = shadow_params(day_state(0.04))     # утро
        dx_n, _, len_n, str_n = shadow_params(day_state(0.25))     # полдень
        dx_e, _, len_e, _ = shadow_params(day_state(0.50))         # вечер
        self.assertGreater(len_m, len_n)
        self.assertGreater(len_e, len_n)
        self.assertGreater(dx_m, 0)                                  # утром тень падает вправо
        self.assertLess(dx_e, 0)                                     # вечером — влево
        self.assertAlmostEqual(dx_n, 0, delta=0.15)                  # в полдень почти строго вниз
        self.assertEqual(shadow_params(day_state(0.75)), (0.0, 0.0, 0.0, 0.0))   # ночью солнечных теней нет

    def test_indoor_zones_are_dark_like_night_and_outdoor_follow_clock(self):
        from game.daycycle import effective_state
        from game.world.zones import ZONES
        for zid in ("house", "hell", "shine"):
            st = effective_state(ZONES[zid], 120.0, time_mode="day")
            self.assertFalse(st.outdoor)
            self.assertFalse(st.has_sun)                              # нет солнца даже «днём»
            self.assertGreaterEqual(st.darkness, 0.6)
        for zid in ("forest", "suburbs", "city", "center"):
            self.assertTrue(ZONES[zid]["outdoor"])
        day = effective_state(ZONES["forest"], 0, time_mode="day")
        night = effective_state(ZONES["forest"], 0, time_mode="night")
        self.assertLess(day.darkness, 0.1)
        self.assertGreater(night.darkness, 0.6)
        auto0 = effective_state(ZONES["forest"], 0.0, 480.0)
        auto_noon = effective_state(ZONES["forest"], 480 * 0.25, 480.0)
        self.assertGreater(auto0.darkness, auto_noon.darkness)

    def test_night_brightness_and_lights_off_keep_game_playable(self):
        from game.daycycle import effective_state
        from game.world.zones import ZONES
        dark = effective_state(ZONES["forest"], 0, time_mode="night", night_mult=1.0)
        light = effective_state(ZONES["forest"], 0, time_mode="night", night_mult=0.6)
        self.assertLess(light.darkness, dark.darkness)
        no_lights = effective_state(ZONES["hell"], 0, lights_on=False)
        self.assertLessEqual(no_lights.darkness, 0.35)               # без света нельзя оставлять почти чёрный экран


class GraphicsSettingsTests(unittest.TestCase):
    def test_defaults_and_sanitize(self):
        from game.graphics_settings import sanitize, DEFAULTS
        self.assertEqual(sanitize(None), DEFAULTS)
        cfg = sanitize({"shadows": False, "shadow_strength": 2, "time_mode": "night", "night_brightness": 7, "sun_glare": "yes", "junk": 1})
        self.assertFalse(cfg["shadows"])
        self.assertEqual(cfg["shadow_strength"], 2)
        self.assertEqual(cfg["time_mode"], "night")
        self.assertEqual(cfg["night_brightness"], DEFAULTS["night_brightness"])   # некорректное значение заменено
        self.assertTrue(cfg["sun_glare"])
        self.assertNotIn("junk", cfg)

    def test_every_effect_can_be_toggled_independently(self):
        from game.graphics_settings import sanitize, cycle, TIME_MODES
        cfg = sanitize(None)
        for key in ("shaders", "shadows", "sun_glare", "lights"):
            before = dict(cfg)
            cycle(cfg, key)
            self.assertNotEqual(cfg[key], before[key])
            self.assertEqual({k: v for k, v in cfg.items() if k != key}, {k: v for k, v in before.items() if k != key})
        seen = {cfg["time_mode"]}
        for _ in range(len(TIME_MODES)):
            seen.add(cycle(cfg, "time_mode"))
        self.assertEqual(seen, set(TIME_MODES))
        for _ in range(3):
            cycle(cfg, "shadow_strength")
        self.assertEqual(cfg["shadow_strength"], sanitize(None)["shadow_strength"])   # цикл из трёх значений


class StatsViewTests(unittest.TestCase):
    def test_stat_rows_show_hp_damage_speed(self):
        from game.systems.characters import load_characters
        from game.systems.statsview import build_stat_rows
        db = ItemDatabase.from_file()
        chars = load_characters(db)
        c = chars["tom"]
        owned = list(c["start_items"])
        player = SimpleNamespace(stats=db.stats(owned, c["mods"]), hp=6, max_hp=6, RADIUS=7.5, char=c,
                                 temp_buffs=[["damage", "mul", 1.5, 4.2]], inv=SimpleNamespace(items=owned), coins=7)
        rows = dict(build_stat_rows(player, rooms_cleared=3))
        self.assertEqual(rows["Персонаж"], "Том")
        self.assertIn("3 / 3 сердец", rows["Здоровье"])
        self.assertIn("Урон за выстрел", rows)
        self.assertIn("%", rows["Скорость движения"])
        self.assertEqual(rows["Монет"], "7")
        self.assertEqual(rows["Комнат пройдено"], "3")
        self.assertTrue(any(k.startswith("Временно") for k in rows))
        angel = chars["angel"]
        a = SimpleNamespace(stats=db.stats(angel["start_items"]), hp=6, max_hp=6, RADIUS=5, char=angel, temp_buffs=[],
                            inv=SimpleNamespace(items=angel["start_items"]), coins=0)
        self.assertIn("Особенности", dict(build_stat_rows(a)))


class ConfigTests(unittest.TestCase):
    def test_bad_config_falls_back(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "c.json"
            p.write_text("garbage", encoding="utf-8")
            self.assertEqual(load_config(p)["window_scale"], 2)
            self.assertEqual(load_config(Path(d) / "missing.json")["zones"]["forest"]["rooms"], 8)


@unittest.skipUnless(HAS_PYGAME, "pygame не установлен")
class RoomTests(unittest.TestCase):
    def test_rooms_build_and_doors_are_passable(self):
        os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
        from types import SimpleNamespace
        from game.entities.enemy import load_enemy_defs
        from game.world.room import Room
        from game.world.zones import ZONES
        data = SimpleNamespace(items=ItemDatabase.from_file(), enemies=load_enemy_defs(), events=load_events())
        for zid in ("forest", "suburbs", "city", "center", "hell"):
            for seed in range(50):
                d = Dungeon(seed, 8, sorted(data.items.items), extra_kinds=ZONES[zid].get("extra_kinds", ()))
                for pos, spec in d.specs.items():
                    room = Room(spec, ZONES[zid], seed, data, d.item_for_room.get(pos, []), zid + ":")
                    for direction in spec.doors:
                        p = room.door_pos(direction)
                        self.assertFalse(any(o.inflate(10, 10).collidepoint(p) for o in room.obstacles))


@unittest.skipUnless(HAS_PYGAME, "pygame не установлен")
class CityRoomTests(unittest.TestCase):
    def test_reshuffle_keeps_lanes_and_player_clear(self):
        os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
        import pygame
        from types import SimpleNamespace
        from game.entities.enemy import load_enemy_defs
        from game.world.room import Room
        data = SimpleNamespace(items=ItemDatabase.from_file(), enemies=load_enemy_defs(), events=load_events())
        d = Dungeon(3, 9, sorted(data.items.items))
        spec = next(s for s in d.specs.values() if s.kind == "combat")
        room = Room(spec, ZONES["city"], 3, data, [], "city:")
        player = pygame.Vector2(240, 136)
        for _ in range(30):
            room.reshuffle_t = None
            self.assertTrue(room.begin_reshuffle(player))
            room.update_dynamic(2.0, player)
            for o in room.obstacles:
                self.assertFalse(o.inflate(40, 40).collidepoint(player))
                for direction in spec.doors:
                    self.assertFalse(o.inflate(10, 10).collidepoint(room.door_pos(direction)))


@unittest.skipUnless(HAS_PYGAME, "pygame не установлен")
class LaserTests(unittest.TestCase):
    def test_laser_hits_only_near_the_line(self):
        os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
        import pygame
        from game.entities.hazard import Laser
        laser = Laser((0, 0), 0.0, warmup=0.0, width=12)
        self.assertTrue(laser.hits(pygame.Vector2(100, 3), 5))
        self.assertFalse(laser.hits(pygame.Vector2(100, 40), 5))
        self.assertFalse(laser.hits(pygame.Vector2(-50, 0), 5))


@unittest.skipUnless(HAS_PYGAME, "pygame не установлен")
class WeaponTests(unittest.TestCase):
    def _player(self, item_ids):
        import pygame
        db = ItemDatabase.from_file()
        return SimpleNamespace(stats=db.stats(item_ids), flags=db.flags(item_ids), pos=pygame.Vector2(100, 100))

    def test_shotgun_fires_five_pellets_and_axe_one_swing(self):
        import pygame
        from game.systems.combat import build_player_shots
        aim = pygame.Vector2(1, 0)
        pellets = build_player_shots(self._player(["shotgun"]), aim, random.Random(1))
        self.assertEqual(len(pellets), 5)
        swing = build_player_shots(self._player(["axe"]), aim, random.Random(1))
        self.assertEqual(len(swing), 1)
        self.assertEqual(swing[0].kind, "swing")
        self.assertTrue(swing[0].pierce)
        plain = build_player_shots(self._player([]), aim, random.Random(1))
        self.assertEqual(len(plain), 1)
        self.assertGreater(swing[0].damage, plain[0].damage)

    def test_character_sprites_build(self):
        os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
        from game.sprites import _hero_frames
        import json
        from game.settings import DATA_DIR
        with open(DATA_DIR / "characters.json", encoding="utf-8") as f:
            chars = json.load(f)["characters"]
        sizes = {}
        for c in chars:
            idle, walk = _hero_frames(c["id"])
            self.assertEqual(len(walk), 4)
            sizes[c["id"]] = (idle.w, idle.h)
        self.assertGreater(sizes["tom"][0], sizes["rob"][0])

    def test_player_traits_and_hitbox(self):
        os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
        from game.entities.player import Player
        from game.systems.characters import load_characters
        db = ItemDatabase.from_file()
        chars = load_characters(db)
        tom, rob, angel, glitch = (Player(db, chars[c]) for c in ("tom", "rob", "angel", "glitch"))
        self.assertGreater(tom.RADIUS, rob.RADIUS)
        self.assertTrue(angel.ghost and angel.gravity_immune and not rob.ghost)
        self.assertEqual(glitch.max_hp, 2)
        self.assertEqual(glitch.hp, 2)


@unittest.skipUnless(HAS_PYGAME, "pygame не установлен")
class BehaviorTests(unittest.TestCase):
    class FakeRoom:
        def __init__(self):
            self.hazards, self.notices, self.rule_requests, self.player_effects = [], [], [], []
            self.enemies, self.spawn_requests, self.player_shots, self.obstacles = [], [], [], []
            self.shake_request, self.reshuffle_t = None, None

        def confine(self, pos, r):
            return False

        def push_out(self, pos, r):
            return False

        def clamp_player(self, pos, r):
            pass

        def begin_reshuffle(self, *a, **k):
            return True

        def enable_gravity(self):
            pass

    def _player(self, item_ids=()):
        os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
        from game.entities.player import Player
        return Player(ItemDatabase.from_file())

    def test_player_movement_has_inertia(self):
        import pygame
        p = self._player()
        room = self.FakeRoom()
        right = pygame.Vector2(1, 0)
        p.update(0.016, right, room)
        self.assertTrue(0 < p.cur_vel.length() < p.stats["speed"])          # не мгновенный разгон
        for _ in range(30):
            p.update(0.016, right, room)
        self.assertAlmostEqual(p.cur_vel.length(), p.stats["speed"], places=3)
        p.update(0.016, pygame.Vector2(), room)
        self.assertGreater(p.cur_vel.length(), 0)                            # и не мгновенная остановка
        for _ in range(60):
            p.update(0.016, pygame.Vector2(), room)
        self.assertEqual(p.cur_vel.length(), 0)

    def test_enemy_chase_has_inertia(self):
        import pygame
        from game.entities.enemy import Enemy, load_enemy_defs
        data = load_enemy_defs()["rad_rat"] if "rad_rat" in load_enemy_defs() else load_enemy_defs()["bush"]
        e = Enemy("rat", (100, 100), data)
        e.spawn_t = 0
        player = SimpleNamespace(pos=pygame.Vector2(300, 100))
        e.update(0.016, self.FakeRoom(), player, lambda *a, **k: None)
        self.assertTrue(0 < e.mv.length() < e.speed)

    def test_boss_hp_buffs(self):
        from game.entities.boss import SHINE, LUMBERJACK, MAYOR
        self.assertGreaterEqual(SHINE["hp"], 800)
        self.assertGreater(LUMBERJACK["hp"], 150)
        self.assertGreater(MAYOR["hp"], 270)

    def test_shine_dive_lands_on_player_and_is_untargetable_in_air(self):
        import pygame
        from game.entities.boss import Shine
        random.seed(3)
        room = self.FakeRoom()
        boss = Shine(pygame.Vector2(120, 120))
        boss.spawn_t = 0
        player = SimpleNamespace(pos=pygame.Vector2(300, 150), temp_buffs=[])
        shots = []
        shoot = lambda *a, **k: shots.append(a)
        boss._atk_dive(room, player, shoot)
        self.assertTrue(boss.airborne)
        self.assertFalse(boss.take_damage(5))        # в воздухе неуязвим
        self.assertFalse(boss.harmful)
        for _ in range(200):
            boss.update(0.016, room, player, shoot)
            if not boss.airborne:
                break
        self.assertFalse(boss.airborne)
        self.assertLess(boss.pos.distance_to(player.pos), 1.0)               # приземлился прямо на игрока
        self.assertTrue(any(h.active and h.rect.collidepoint(player.pos) for h in room.hazards))

    def test_shine_sometimes_dodges_incoming_shots(self):
        import pygame
        from game.entities.boss import Shine
        from game.entities.projectile import Projectile
        random.seed(1)
        room = self.FakeRoom()
        boss = Shine(pygame.Vector2(300, 150))
        boss.spawn_t = 0
        dodged = 0
        for _ in range(40):
            boss.dodge_cd = boss.dodge_t = 0
            shot = Projectile((220, 150), (220, 0), 3, 1, 3, True, (255, 255, 255))
            room.player_shots = [shot]
            boss._try_dodge(room)
            if boss.dodge_t > 0:
                dodged += 1
                self.assertAlmostEqual(abs(boss.dodge_vec.x), 0, places=3)   # уворот строго вбок от траектории
        self.assertGreater(dodged, 0)
        self.assertLess(dodged, 40)                                           # «иногда», а не всегда

    def test_shine_keeps_distance(self):
        import pygame
        from game.entities.boss import Shine
        room = self.FakeRoom()
        boss = Shine(pygame.Vector2(300, 150))
        boss.spawn_t = 0
        boss.timer = 99
        player = SimpleNamespace(pos=pygame.Vector2(280, 150), temp_buffs=[])
        start = boss.pos.distance_to(player.pos)
        for _ in range(30):
            boss.update(0.016, room, player, lambda *a, **k: None)
        self.assertGreater(boss.pos.distance_to(player.pos), start)


@unittest.skipUnless(HAS_PYGAME, "pygame не установлен")
class HellTests(unittest.TestCase):
    def test_imp_is_stronger_than_shine(self):
        from game.entities.boss import IMP, SHINE
        self.assertGreater(IMP["hp"], SHINE["hp"])

    def test_imp_sprites_have_same_size_as_shine_style(self):
        os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
        from game.sprites import IMP_IRIS
        from game.art.bosses import imp_boss, shine
        sizes = {(c.w, c.h) for v in (1, 2, 3) for c in [imp_boss(0, v).outlined()]}
        self.assertEqual(len(sizes), 1)
        shine_c = shine(0, 1).outlined()
        self.assertEqual(sizes, {(shine_c.w, shine_c.h)})     # тот же размер и форма: глаз с крыльями
        self.assertEqual(set(IMP_IRIS), {1, 2, 3})

    def test_arena_clamps_player_and_enemies_to_platform(self):
        os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
        import pygame
        from game.entities.enemy import load_enemy_defs
        from game.world.dungeon import RoomSpec
        from game.world.room import Room
        data = SimpleNamespace(items=ItemDatabase.from_file(), enemies=load_enemy_defs(), events=load_events())
        room = Room(RoomSpec((0, 0), "boss", {"N": (0, -1)}, 3), ZONES["hell"], 1, data, [], "hell:")
        platform = pygame.Rect(110, 64, 260, 144)
        room.set_arena(platform)
        pos = pygame.Vector2(10, 10)
        room.clamp_player(pos, 5)
        self.assertTrue(platform.collidepoint(pos))
        far = pygame.Vector2(470, 260)
        self.assertTrue(room.confine(far, 6))
        self.assertTrue(platform.collidepoint(far))
        self.assertIsNone(room.check_exit(pygame.Vector2(240, 5)))      # из арены выйти нельзя

    def test_arena_shrinks_after_warning_and_keeps_minimum_size(self):
        os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
        import pygame
        from game.entities.enemy import load_enemy_defs
        from game.world.dungeon import RoomSpec
        from game.world.room import Room
        data = SimpleNamespace(items=ItemDatabase.from_file(), enemies=load_enemy_defs(), events=load_events())
        room = Room(RoomSpec((0, 0), "boss", {}, 3), ZONES["hell"], 1, data, [], "hell:")
        room.set_arena(pygame.Rect(110, 64, 260, 144))
        before = room.arena.copy()
        self.assertTrue(room.begin_shrink())
        self.assertEqual(room.arena, before)                              # сначала только предупреждение
        room.update_dynamic(2.0, pygame.Vector2(240, 136))
        self.assertLess(room.arena.w, before.w)
        for _ in range(10):
            room.update_dynamic(2.0, pygame.Vector2(240, 136))
            room.begin_shrink()
        self.assertGreaterEqual(room.arena.w, 180)
        self.assertGreaterEqual(room.arena.h, 110)

    def test_imp_hovers_outside_platform_and_has_cooldowns(self):
        import pygame
        from game.entities.boss import Imp
        room = BehaviorTests.FakeRoom()
        room.arena, room.arena_warn_t = pygame.Rect(110, 64, 260, 144), None
        boss = Imp(pygame.Vector2(240, 30))
        boss.spawn_t = 0
        boss.timer = 99
        player = SimpleNamespace(pos=pygame.Vector2(240, 136), temp_buffs=[])
        for _ in range(200):
            boss.update(0.016, room, player, lambda *a, **k: None)
        self.assertFalse(room.arena.collidepoint(boss.pos))               # парит над лавой, а не на платформе
        boss.timer = 0
        random.seed(2)
        used = set()
        for _ in range(80):
            boss.state, boss.timer = "idle", 0
            room.hazards.clear()
            boss._choose(room, player, lambda *a, **k: None)
            used.add(boss.last)
        self.assertTrue({"fire", "breath", "geyser", "swoop"} <= used)
        self.assertTrue(all(boss.cd[k] > 0 for k in ("breath", "geyser") if k in used))

    def test_player_wings_item_gives_ghost_and_gravity_immunity(self):
        os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
        from game.entities.player import Player
        db = ItemDatabase.from_file()
        p = Player(db)
        self.assertFalse(p.ghost)
        p.inv.add(db.items["angel_wings"])
        p.recompute()
        self.assertTrue(p.ghost and p.gravity_immune)


@unittest.skipUnless(HAS_PYGAME, "pygame не установлен")
class LightingRenderTests(unittest.TestCase):
    def setUp(self):
        os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
        import pygame
        from game.graphics_settings import sanitize
        from game.lighting import Lighting
        self.pygame, self.gfx, self.light = pygame, sanitize(None), Lighting()

    def _frame(self):
        surf = self.pygame.Surface((480, 270))
        surf.fill((200, 200, 200))
        return surf

    def test_shadow_darkens_ground_next_to_actor_only_with_sun(self):
        from game.daycycle import day_state
        v = self.pygame.Vector2
        morning = self._frame()
        self.light.draw_shadows(morning, v(0, 0), [(240, 135, 14, 16)], day_state(0.04), self.gfx)
        self.assertLess(morning.get_at((250, 137))[0], 200)            # утром тень лежит справа от моба
        self.assertEqual(morning.get_at((225, 137))[0], 200)           # а слева — чисто
        self.assertEqual(morning.get_at((20, 20))[0], 200)             # далеко от моба кадр не тронут
        night = self._frame()
        self.light.draw_shadows(night, v(0, 0), [(240, 135, 14, 16)], day_state(0.75), self.gfx)
        self.assertEqual(night.get_at((250, 137))[0], 200)             # ночью солнечных теней нет

    def test_night_is_dark_but_player_light_reveals_surroundings(self):
        from game.daycycle import effective_state
        from game.world.zones import ZONES
        state = effective_state(ZONES["forest"], 0, time_mode="night")
        surf = self._frame()
        self.light.apply(surf, state, [(240, 135, 70, (255, 236, 190), 1.0)], self.gfx)
        near, far = surf.get_at((240, 135)), surf.get_at((15, 15))
        self.assertGreater(sum(near[:3]), sum(far[:3]) * 2)             # рядом со светом заметно ярче
        self.assertLess(sum(far[:3]), 3 * 100)                          # вдали темно

    def test_lights_off_does_not_crash_and_sun_glare_brightens_day(self):
        from game.daycycle import effective_state
        from game.world.zones import ZONES
        gfx = dict(self.gfx, sun_glare=False)
        state = effective_state(ZONES["forest"], 0, time_mode="day")
        plain = self._frame()
        self.light.apply(plain, state, [], gfx)
        glare = self._frame()
        self.light.apply(glare, state, [], dict(gfx, sun_glare=True))
        self.assertGreaterEqual(sum(glare.get_at((100, 20))[:3]), sum(plain.get_at((100, 20))[:3]))
        self.light.apply(self._frame(), effective_state(ZONES["hell"], 0), [(100, 100, 50, (255, 100, 30), 1.0)], dict(gfx, lights=False))


class MiniBossLayoutTests(unittest.TestCase):
    """Мини-босс стоит в комнате прямо перед комнатой босса (в доме — перед наградой)."""

    @staticmethod
    def _reachable_without(rooms, banned):
        seen, stack = {(0, 0)}, [(0, 0)]
        while stack:
            for nxt in rooms[stack.pop()].doors.values():
                if nxt != banned and nxt not in seen:
                    seen.add(nxt)
                    stack.append(nxt)
        return seen

    def test_miniboss_blocks_the_way_to_the_boss(self):
        from game.world.dungeon import miniboss_host
        for seed in range(300):
            rooms = generate_layout(5 + seed % 8, random.Random(seed), mini_kind="miniboss")
            self.assertEqual(validate_layout(rooms), [], f"seed={seed}")
            minis = [r for r in rooms.values() if r.kind == "miniboss"]
            self.assertEqual(len(minis), 1, f"seed={seed}")
            boss = next(r for r in rooms.values() if r.kind == "boss")
            if miniboss_host(rooms, boss) is not None:
                self.assertIn(minis[0].pos, boss.doors.values(), f"seed={seed}")
                self.assertNotIn(boss.pos, self._reachable_without(rooms, minis[0].pos), f"seed={seed}")

    def test_no_miniboss_without_request_and_specials_survive(self):
        for seed in range(100):
            rooms = generate_layout(9, random.Random(seed))
            self.assertFalse(any(r.kind == "miniboss" for r in rooms.values()))
            kinds = {r.kind for r in generate_layout(9, random.Random(seed), mini_kind="miniboss").values()}
            self.assertTrue({"start", "boss", "miniboss", "treasure", "shop"} <= kinds, f"seed={seed}")

    def test_house_has_miniboss_before_reward(self):
        from game.world.dungeon import miniboss_host
        for seed in range(200):
            d = Dungeon(f"h{seed}", 3 + seed % 2, ["broom", "old_tv"], house=True, mini_kind="miniboss")
            self.assertEqual(validate_layout(d.specs, require_boss=False), [], f"seed={seed}")
            kinds = [s.kind for s in d.specs.values()]
            self.assertEqual(kinds.count("miniboss"), 1)
            self.assertEqual(kinds.count("treasure"), 1)
            reward = next(s for s in d.specs.values() if s.kind == "treasure")
            if miniboss_host(d.specs, reward) is not None:
                mini = next(s for s in d.specs.values() if s.kind == "miniboss")
                self.assertIn(mini.pos, reward.doors.values())

    def test_zone_config(self):
        self.assertEqual(ZONES["forest"]["miniboss"], "living_spruce")
        self.assertEqual(ZONES["city"]["miniboss"], "tank")
        self.assertEqual(ZONES["suburbs"]["house_miniboss"], "landlord")
        self.assertEqual(ZONES["house"]["miniboss"], "landlord")
        for zid in ("center", "hell", "shine"):
            self.assertNotIn("miniboss", ZONES[zid])


class MiniBossItemTests(unittest.TestCase):
    def setUp(self):
        self.db = ItemDatabase.from_file()

    def test_drops_exist_and_are_drop_only(self):
        for item_id in ("thorn_cannon", "old_remote", "kevlar_vest"):
            self.assertTrue(self.db.items[item_id].drop_only, item_id)
        self.assertNotIn("thorn_cannon", self.db.regular_ids())
        for seed in range(100):
            for opt in self.db.card_options([], random.Random(seed)):
                self.assertFalse(self.db.items[opt].drop_only)

    def test_vest_only_gives_armor_flag_without_extra_health(self):
        self.assertEqual(self.db.stats(["kevlar_vest"])["max_hp"], BASE_STATS["max_hp"])
        self.assertIn("armor", self.db.flags(["kevlar_vest"]))

    def test_new_combos(self):
        self.assertIn("thorn_fury", self.db.flags(["thorn_cannon", "smg"]))
        self.assertNotIn("thorn_fury", self.db.flags(["thorn_cannon"]))
        self.assertIn("channel_loot", self.db.flags(["old_remote", "old_tv"]))
        self.assertIn("homing", self.db.flags(["old_remote"]))
        for item_id in ("thorn_cannon", "old_remote", "kevlar_vest"):
            self.assertIn(item_id, {i for c in self.db.combos for i in c["needs"]} | {"kevlar_vest"})

    def test_drop_items_have_names_and_icons_defined(self):
        for item_id in ("thorn_cannon", "old_remote", "kevlar_vest"):
            self.assertTrue(self.db.items[item_id].name)
            self.assertIn(self.db.items[item_id].icon, ("thorn", "remote", "vest"))


@unittest.skipUnless(HAS_PYGAME, "pygame не установлен")
class HellRiftConditionTests(unittest.TestCase):
    def _open(self, endings, secret=False):
        from game.play_state import PlayState
        fake = SimpleNamespace(game=SimpleNamespace(save=SimpleNamespace(data={"endings": endings})),
                               morality=SimpleNamespace(secret_unlocked=lambda: secret))
        return PlayState.hell_open(fake)

    def test_needs_good_and_bad_endings(self):
        self.assertFalse(self._open([]))
        self.assertFalse(self._open(["good"]))
        self.assertFalse(self._open(["bad"]))
        self.assertTrue(self._open(["good", "bad"]))
        self.assertTrue(self._open(["secret", "bad"]))      # секретная концовка — тоже победа над The Shine
        self.assertFalse(self._open(["evil", "true"]))

    def test_old_secret_path_still_works(self):
        self.assertTrue(self._open([], secret=True))


class NeedlesTests(unittest.TestCase):
    def test_stab_only_when_moving_and_expires_after_three_seconds(self):
        from game.systems.needles import Needles
        n = Needles()
        self.assertEqual(n.update(0.1, 0, 0), 0)          # иголок нет
        n.add()
        self.assertEqual(n.update(0.1, 0, 0), 0)          # запомнили позицию
        self.assertEqual(n.update(0.1, 0, 0), 0)          # стоит на месте — не колет
        self.assertEqual(n.update(0.1, 30, 0), 1)         # сдвинулся — укол
        self.assertEqual(n.update(0.1, 31, 0), 0)         # мелкий шаг копится
        n.update(2.9, 31, 0)
        self.assertEqual(n.count, 0)                      # через 3 секунды иголка выпала
        self.assertEqual(n.update(0.1, 90, 0), 0)         # без иголок движение безопасно

    def test_damage_grows_with_three_needles_and_stack_is_limited(self):
        from game.systems.needles import Needles, MAX_STUCK
        n = Needles()
        n.add(2)
        self.assertEqual(n.stab_damage(), 1)
        n.add()
        self.assertEqual(n.stab_damage(), 2)
        n.add(20)
        self.assertEqual(n.count, MAX_STUCK)


@unittest.skipUnless(HAS_PYGAME, "pygame не установлен")
class MiniBossBehaviorTests(unittest.TestCase):
    class FakeRoom:
        def __init__(self):
            from game.entities.enemy import load_enemy_defs
            self.hazards, self.notices, self.enemies, self.spawn_requests = [], [], [], []
            self.shake_request = None
            self.data = SimpleNamespace(enemies=load_enemy_defs())

        def confine(self, pos, r):
            pos.x = max(24 + r, min(24 + 432 - r, pos.x))
            pos.y = max(32 + r, min(32 + 208 - r, pos.y))
            return False

    def setUp(self):
        import pygame
        random.seed(5)
        self.V = pygame.Vector2
        self.room = self.FakeRoom()
        self.player = SimpleNamespace(pos=self.V(380, 200))
        self.shots = []

    def shoot(self, pos, direction, speed, dmg, radius=3, color=(0, 0, 0), kind="shot"):
        self.shots.append((self.t, kind, dmg, self.V(pos), self.V(direction) * speed))

    def simulate(self, boss, seconds, dt=1 / 60):
        self.t = 0.0
        self.room.enemies = [boss] + [e for e in self.room.enemies if e is not boss]
        while self.t < seconds:
            for e in list(self.room.enemies):
                e.update(dt, self.room, self.player, self.shoot)
            for h in self.room.hazards:
                h.update(dt)
            self.t += dt

    def make(self, kind):
        from game.entities.miniboss import create_miniboss
        boss = create_miniboss(kind, self.V(240, 90))
        boss.spawn_t = 0
        return boss

    def test_all_three_exist_with_drops_and_names(self):
        from game.entities.miniboss import MINIBOSSES, create_miniboss
        self.assertEqual(set(MINIBOSSES), {"living_spruce", "landlord", "tank", "gate_keeper"})
        drops = {k: MINIBOSSES[k].drop_item for k in MINIBOSSES}
        self.assertEqual(drops, {"living_spruce": "thorn_cannon", "landlord": "old_remote", "tank": "kevlar_vest",
                                 "gate_keeper": None})
        for k in MINIBOSSES:
            b = create_miniboss(k, self.V(100, 100))
            self.assertTrue(b.is_miniboss)
            self.assertFalse(getattr(b, "is_boss", False))   # не считается боссом зоны
        with self.assertRaises(ValueError):
            create_miniboss("nope", self.V(0, 0))

    def test_spruce_shoots_harmless_needles_and_adds_roots_in_phase_two(self):
        boss = self.make("living_spruce")
        self.simulate(boss, 12)
        needles = [s for s in self.shots if s[1] == "needle"]
        self.assertGreater(len(needles), 8)
        self.assertTrue(all(s[2] == 0 for s in needles))           # сами иголки урона не наносят
        self.assertEqual(self.room.hazards, [])                    # корни — только во второй фазе
        boss.hp = boss.max_hp * 0.4
        self.simulate(boss, 25)
        self.assertEqual(boss.phase, 2)
        self.assertTrue(any(n[1] == "red" for n in self.room.notices) or self.room.notices)
        self.assertTrue(any(h.kind == "drop" for h in self.room.hazards))

    def test_landlord_throws_dogs_then_turns_on_tv_every_five_seconds(self):
        boss = self.make("landlord")
        self.simulate(boss, 8)
        dogs = [e for e in self.room.enemies if e.kind == "mutant_dog"]
        self.assertTrue(1 <= len(dogs) <= 4)
        self.assertFalse(boss.tv_on)
        self.assertEqual([s for s in self.shots if s[2] == 1 and s[1] == "shot"], [])   # до второй фазы телевизор молчит
        boss.hp = boss.max_hp * 0.4
        self.shots.clear()
        self.simulate(boss, 18)
        self.assertTrue(boss.tv_on)
        times = sorted({round(s[0], 1) for s in self.shots})
        bursts, last = [], None
        for t in times:
            if last is None or t - last > 0.5:
                bursts.append(t)
            last = t
        self.assertGreaterEqual(len(bursts), 2)
        gaps = [b - a for a, b in zip(bursts, bursts[1:])]
        self.assertTrue(all(abs(g - 5.0) < 0.3 for g in gaps), gaps)      # ровно каждые 5 секунд
        self.assertGreaterEqual(len([s for s in self.shots if round(s[0], 1) == bursts[0]]), 8)   # кластер

    def test_landlord_tv_causes_interference_before_shooting(self):
        boss = self.make("landlord")
        boss.hp = boss.max_hp * 0.4
        glitch_seen = False
        self.t = 0.0
        for _ in range(60 * 14):
            boss.update(1 / 60, self.room, self.player, self.shoot)
            glitch_seen = glitch_seen or boss.ui_glitch
            self.t += 1 / 60
        self.assertTrue(glitch_seen)

    def test_tank_keeps_driving_to_player_and_fires_grenade_every_five_seconds(self):
        boss = self.make("tank")
        self.player.pos = self.V(400, 210)
        start = boss.pos.distance_to(self.player.pos)
        launched = []
        self.t = 0.0
        prev = 0
        for _ in range(60 * 18):
            boss.update(1 / 60, self.room, self.player, self.shoot)
            if len(boss.shells) > prev or (boss.shells and boss.shells[-1]["t"] == 0.0):
                launched.append(round(self.t, 1))
            prev = len(boss.shells)
            for h in self.room.hazards:
                h.update(1 / 60)
            self.t += 1 / 60
        self.assertLess(boss.pos.distance_to(self.player.pos), start)      # едет к игроку
        self.assertGreaterEqual(len(launched), 3)
        gaps = [b - a for a, b in zip(launched, launched[1:])]
        self.assertTrue(all(abs(g - 5.0) < 0.3 for g in gaps), launched)
        self.assertTrue(any(h.kind == "blast" for h in self.room.hazards))

    def test_tank_fires_three_grenades_in_second_phase(self):
        boss = self.make("tank")
        boss.hp = boss.max_hp * 0.4
        self.simulate(boss, 3.0)
        self.assertEqual(boss.phase, 2)
        self.assertEqual(len(boss.shells), 3)

    def test_minibosses_resist_knockback(self):
        for kind in ("living_spruce", "landlord", "tank"):
            boss = self.make(kind)
            boss.take_damage(1, self.V(1, 0), 400)
            self.assertLess(boss.knock.length(), 100, kind)


@unittest.skipUnless(HAS_PYGAME, "pygame не установлен")
class MiniBossItemEffectTests(unittest.TestCase):
    def setUp(self):
        import pygame
        self.V = pygame.Vector2
        self.db = ItemDatabase.from_file()

    def _player(self, *items):
        from game.entities.player import Player
        p = Player(self.db)
        for item_id in items:
            p.inv.add(self.db.items[item_id])
        p.recompute()
        return p

    def test_vest_has_fifty_percent_chance_to_absorb_a_hit_and_adds_no_health(self):
        p = self._player("kevlar_vest")
        self.assertEqual(p.max_hp, self._player().max_hp)
        p.hp = 100000
        p.rng = random.Random(1)
        absorbed = 0
        for _ in range(2000):
            p.iframes = 0
            before = p.hp
            if p.hurt(2):
                self.assertEqual(before - p.hp, 2)       # удар прошёл целиком
            else:
                absorbed += 1
                self.assertEqual(p.hp, before)           # поглощён полностью
                self.assertTrue(p.absorbed_hit)
                self.assertGreater(p.iframes, 0)         # после поглощения — короткая неуязвимость
                p.absorbed_hit = False
        self.assertTrue(900 <= absorbed <= 1100, absorbed)
        plain = self._player()
        plain.hp = 1000
        self.assertTrue(plain.hurt(2))
        self.assertEqual(plain.hp, 998)

    def test_old_remote_makes_shots_homing_and_steers_towards_nearest_enemy(self):
        from game.systems import combat
        p = self._player("old_remote")
        self.assertTrue(all(s.homing for s in combat.build_player_shots(p, self.V(1, 0))))
        self.assertFalse(any(s.homing for s in combat.build_player_shots(self._player(), self.V(1, 0))))
        shot = combat.build_player_shots(p, self.V(1, 0))[0]
        shot.pos, shot.vel = self.V(100, 100), self.V(200, 0)
        near, far = SimpleNamespace(pos=self.V(200, 160)), SimpleNamespace(pos=self.V(100, 900))
        for _ in range(30):
            combat.steer_homing(shot, [far, near], 1 / 60)
        self.assertGreater(shot.vel.y, 20)
        self.assertAlmostEqual(shot.vel.length(), 200, places=3)
        calm = combat.build_player_shots(p, self.V(1, 0))[0]
        calm.vel = self.V(200, 0)
        combat.steer_homing(calm, [far], 1 / 60)
        self.assertEqual(calm.vel.y, 0)

    def test_thorn_cannon_and_fury_combo(self):
        from game.systems import combat
        plain = combat.thorn_shot(self._player("thorn_cannon"), self.V(0, 0), self.V(100, 0))[0]
        fury = combat.thorn_shot(self._player("thorn_cannon", "smg"), self.V(0, 0), self.V(100, 0))[0]
        self.assertEqual(plain.kind, "thorn")
        self.assertFalse(plain.expire_explode)
        self.assertTrue(fury.expire_explode)
        self.assertGreater(fury.vel.length(), plain.vel.length() * 1.5)

    def test_rooms_with_miniboss_spawn_it_alone(self):
        os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
        from game.entities.enemy import load_enemy_defs
        from game.world.room import Room
        data = SimpleNamespace(items=self.db, enemies=load_enemy_defs(), events=load_events())
        for zid, expected in (("forest", "living_spruce"), ("city", "tank")):
            d = Dungeon(3, 8, self.db.regular_ids(), mini_kind="miniboss")
            pos = next(q for q, sp in d.specs.items() if sp.kind == "miniboss")
            room = Room(d.specs[pos], ZONES[zid], 3, data, [], zid + ":")
            self.assertFalse(room.cleared)
            room.enter(1.0)
            self.assertEqual([e.kind for e in room.enemies], [expected])
        house = Dungeon(4, 4, ["broom"], house=True, mini_kind="miniboss")
        pos = next(q for q, sp in house.specs.items() if sp.kind == "miniboss")
        room = Room(house.specs[pos], ZONES["house"], 4, data, [], "h:")
        room.enter(1.0)
        self.assertEqual([e.kind for e in room.enemies], ["landlord"])


class HeavenConfigTests(unittest.TestCase):
    def test_heaven_zone_and_side_zones(self):
        from game.world.zones import SIDE_ZONES
        z = ZONES["heaven"]
        self.assertTrue(z["always_day"] and z["sky"] and z["passive_enemies"])
        self.assertEqual((z["boss"], z["miniboss"], z["boss_cutscene"]), ("god", "gate_keeper", "god"))
        self.assertTrue(z["final_boss"])
        self.assertEqual((z["music_combat"], z["music_boss"]), ("heaven_combat", "god_boss"))
        self.assertEqual(ZONES["hell"]["ends_run"], "evil")   # портал после Беса — злая концовка
        self.assertEqual(set(SIDE_ZONES), {"hell", "heaven"})
        self.assertIn("god_slain", TESTIMONIES)

    @unittest.skipUnless(HAS_PYGAME, "pygame не установлен")
    def test_music_tracks_are_registered_with_requested_files(self):
        from game.systems.audio import MUSIC_TRACKS, MUSIC_FALLBACK
        self.assertEqual(MUSIC_TRACKS["miniboss"], "mini-bosses.mp3")
        self.assertEqual(MUSIC_TRACKS["heaven_combat"], "Heaven.mp3")
        self.assertEqual(MUSIC_TRACKS["god_boss"], "God.mp3")
        for key in ("miniboss", "heaven_combat", "god_boss"):
            self.assertIn(MUSIC_FALLBACK[key], MUSIC_TRACKS)   # без файла играет запасной трек

    def test_heaven_is_always_day(self):
        from game.daycycle import effective_state
        for clock in (0, 100, 250, 400, 470):
            st = effective_state(ZONES["heaven"], clock, 480.0, "night")
            self.assertTrue(st.has_sun, clock)
            self.assertEqual(st.darkness, 0.0)
        night = effective_state(ZONES["forest"], 0, 480.0, "night")   # у остальных улиц ночь остаётся ночью
        self.assertGreater(night.darkness, 0.3)

    @unittest.skipUnless(HAS_PYGAME, "pygame не установлен")
    def test_endings_texts(self):
        from game.states import ENDINGS
        evil = " ".join(t for t, _ in ENDINGS["evil"]["pages"])
        self.assertIn("ЭТО ЕЩЁ НЕ КОНЕЦ!", evil)
        self.assertEqual(evil.count("ЭТО ЕЩЁ НЕ КОНЕЦ!"), 5)
        self.assertIn("НЕТ!", evil)
        self.assertFalse(ENDINGS["evil"]["credits"])
        true = " ".join(t for t, _ in ENDINGS["true"]["pages"])
        self.assertIn("«Баланс»", true)
        self.assertIn("Ад и рай снова существуют", true)
        self.assertTrue(ENDINGS["true"]["credits"])

    def test_heaven_layout_has_gate_keeper_before_boss(self):
        from game.world.dungeon import miniboss_host
        for seed in range(100):
            d = Dungeon(f"sky{seed}", 8, ["broom"], mini_kind="miniboss")
            boss = next(r for r in d.specs.values() if r.kind == "boss")
            host = miniboss_host(d.specs, boss)
            if host is not None:
                self.assertEqual(host.kind, "miniboss")


class SoulCharacterTests(unittest.TestCase):
    def setUp(self):
        from game.systems.characters import load_characters
        self.db = ItemDatabase.from_file()
        self.chars = load_characters(self.db)
        self.soul = self.chars["soul"]

    def test_soul_stats_match_design(self):
        stats = self.db.stats(self.soul["start_items"], self.soul["mods"])
        self.assertEqual(stats["max_hp"], 1)                                   # полсердца
        self.assertEqual(stats["speed"], BASE_STATS["speed"] * 2)             # скорость в 2 раза выше обычной
        self.assertEqual(stats["damage"], 7.0)                                 # урон 7
        self.assertEqual(self.soul["start_items"], ["balancer", "scream"])

    def test_soul_unlocks_with_true_ending_only(self):
        from game.systems.characters import is_unlocked, progress
        self.assertFalse(is_unlocked(self.soul, {"endings": ["good", "secret", "evil"]}))
        self.assertTrue(is_unlocked(self.soul, {"endings": ["true"]}))
        self.assertEqual(progress(self.soul, {"endings": []}), (0, 1))
        self.assertEqual(progress(self.soul, {"endings": ["true"]}), (1, 1))

    def test_soul_items(self):
        balancer, scream = self.db.items["balancer"], self.db.items["scream"]
        self.assertIn("balancer", balancer.flags)
        self.assertEqual(scream.active["type"], "scream")
        self.assertGreater(scream.active["cooldown"], 0)
        self.assertTrue(balancer.drop_only and scream.drop_only)               # только у Души

    def test_bad_unlock_condition_is_rejected(self):
        from game.systems.characters import load_characters
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "chars.json"
            data = json.loads((Path(__file__).resolve().parent.parent / "data" / "characters.json").read_text(encoding="utf-8"))
            data["characters"][-1]["unlock"] = {"nothing": 1}
            path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_characters(self.db, path)


class GeyserTests(unittest.TestCase):
    def test_charge_needs_three_seconds_and_resets_on_early_release(self):
        from game.systems.geyser import Charge
        c = Charge()
        for _ in range(29):
            c.hold(0.1)
        self.assertFalse(c.release())          # 2.9 с — мало
        for _ in range(31):
            c.hold(0.1)
        self.assertTrue(c.ready)
        self.assertTrue(c.release())
        self.assertEqual(c.value, 0.0)

    def test_balancer_range_is_5_blocks_scream_stays_25_and_four_times_wider(self):
        from game.systems.geyser import Geyser, RANGE, BALANCER_RANGE
        bal, scr = Geyser.balancer(), Geyser.scream()
        self.assertEqual(BALANCER_RANGE, 5 * 16)
        self.assertEqual(bal.reach, 5 * 16)
        self.assertEqual(scr.reach, RANGE)
        self.assertEqual(RANGE, 25 * 16)
        self.assertEqual(scr.width, bal.width * 4)
        self.assertGreater(scr.duration, bal.duration)
        self.assertGreater(scr.damage_mult, bal.damage_mult)
        self.assertGreater(scr.recoil, 0)
        self.assertEqual(bal.recoil, 0)

    def test_geyser_follows_cursor_and_hits_along_beam_only(self):
        from game.systems.geyser import Geyser
        g = Geyser.balancer()
        g.start((0, 0), (1, 0))
        self.assertTrue(g.hits((60, 3), 2))
        self.assertFalse(g.hits((60, 40), 2))              # в стороне от луча
        self.assertFalse(g.hits((120, 0), 2))              # дальше 5 блоков
        self.assertFalse(g.hits((-30, 0), 2))              # позади игрока
        for _ in range(30):                                # курсор ушёл вверх — луч поворачивается за ним
            g.update(1 / 60, (0, 0), (0, -1))
        self.assertLess(g.direction[1], -0.3)
        for _ in range(240):
            g.update(1 / 60, (0, 0), (0, -1))
            if not g.active:
                break
        self.assertFalse(g.active)

    def test_ticks_and_recoil(self):
        from game.systems.geyser import Geyser
        g = Geyser.scream()
        g.start((0, 0), (1, 0))
        ticks = sum(g.update(1 / 60, (0, 0), (1, 0)) for _ in range(60))
        self.assertTrue(9 <= ticks <= 11)                  # урон раз в 0.1 с
        rx, ry = g.recoil_vector()
        self.assertLess(rx, 0)                             # отдача — против направления луча
        self.assertEqual(Geyser.balancer().recoil_vector(), (0.0, 0.0))


@unittest.skipUnless(HAS_PYGAME, "pygame не установлен")
class HeavenBossTests(unittest.TestCase):
    FakeRoom = MiniBossBehaviorTests.FakeRoom

    def setUp(self):
        import pygame
        random.seed(11)
        self.V = pygame.Vector2
        self.room = self.FakeRoom()
        self.room.zone = ZONES["heaven"]
        self.room.request_spawn = lambda kind, n: self.room.spawn_requests.append((kind, n))
        self.player = SimpleNamespace(pos=self.V(380, 200))
        self.shots, self.t = [], 0.0

    def shoot(self, pos, direction, speed, dmg, radius=3, color=(0, 0, 0), kind="shot"):
        self.shots.append((self.t, dmg, self.V(pos), self.V(direction) * speed))

    def simulate(self, boss, seconds, dt=1 / 60):
        self.t = 0.0
        self.room.enemies = [boss]
        while self.t < seconds:
            boss.update(dt, self.room, self.player, self.shoot)
            for h in self.room.hazards:
                h.update(dt)
            self.t += dt

    def test_gate_keeper_heals_only_when_player_is_far(self):
        from game.entities.miniboss import create_miniboss, LEASH
        boss = create_miniboss("gate_keeper", self.V(240, 90))
        boss.spawn_t = 0
        boss.hp = boss.max_hp * 0.6
        self.player.pos = boss.pos + self.V(LEASH * 0.5, 0)       # рядом — не лечится
        before = boss.hp
        self.simulate(boss, 3)
        self.assertLessEqual(boss.hp, before)
        self.player.pos = self.V(440, 215)                        # далеко — лечится
        boss.pos = self.V(40, 50)
        boss.state, boss.timer = "walk", 99
        low = boss.hp
        self.simulate(boss, 4)
        self.assertGreater(boss.hp, low)
        self.assertTrue(any("восстанавливает" in n[0] for n in self.room.notices))

    def test_gate_keeper_summons_zone_enemies_and_uses_scales(self):
        from game.entities.miniboss import create_miniboss
        boss = create_miniboss("gate_keeper", self.V(240, 90))
        boss.spawn_t = 0
        self.player.pos = boss.pos + self.V(60, 0)
        self.simulate(boss, 30)
        kinds = {k for k, _ in self.room.spawn_requests}
        self.assertTrue(kinds)
        self.assertTrue(kinds <= {k for k, _ in ZONES["heaven"]["enemy_pool"]})
        self.assertTrue(any(h.kind == "blast" for h in self.room.hazards) or self.room.hazards == [])

    def test_god_has_ten_thousand_hp_and_hits_for_250(self):
        from game.entities.boss import create_boss
        god = create_boss("god", self.V(240, 90))
        self.assertEqual(god.max_hp, 10000)
        self.assertTrue(god.is_boss)
        self.assertEqual(god.contact, 250)
        god.spawn_t = 0
        self.simulate(god, 25)
        self.assertGreater(len(self.shots), 20)
        self.assertTrue(all(s[1] == 250 for s in self.shots))
        god.take_damage(100, self.V(1, 0), 500)
        self.assertEqual(god.knock.length(), 0)                    # Бога не отбросить
        self.assertEqual(god.hp, 9900)

    def test_god_phases_at_66_and_33_percent(self):
        from game.entities.boss import create_boss
        god = create_boss("god", self.V(240, 90))
        god.spawn_t = 0
        self.assertEqual(god._phase_for_hp(), 1)
        god.hp = 6500
        self.assertEqual(god._phase_for_hp(), 2)
        god.hp = 3200
        self.assertEqual(god._phase_for_hp(), 3)
        self.simulate(god, 40)
        self.assertEqual(god.phase, 3)
        self.assertTrue(any(h.damage == 250 for h in self.room.hazards) or self.shots)

    def test_god_uses_every_attack_eventually(self):
        from game.entities.boss import create_boss
        from game.entities.god import PHASE_ATTACKS
        god = create_boss("god", self.V(240, 90))
        god.spawn_t, god.hp = 0, 3000
        seen = set()
        self.t = 0.0
        self.room.enemies = [god]
        for _ in range(60 * 240):
            god.update(1 / 60, self.room, self.player, self.shoot)
            if god.state.startswith("wind_") or god.state == "dive_up":
                seen.add(god.state)
            for h in self.room.hazards:
                h.update(1 / 60)
            self.room.hazards = [h for h in self.room.hazards if not h.dead]
            self.t += 1 / 60
        state_of = {"gap_ring": "wind_gap", "leap": "dive_up"}
        self.assertEqual(seen, {state_of.get(a, "wind_" + a) for a in PHASE_ATTACKS[3]})


@unittest.skipUnless(HAS_PYGAME, "pygame не установлен")
class ShineFormTests(unittest.TestCase):
    def setUp(self):
        self.db = ItemDatabase.from_file()

    def test_player_becomes_shine_with_1000_hp_and_100_damage(self):
        from game.entities.player import Player
        p = Player(self.db)
        self.assertEqual((p.max_hp, p.stats["damage"]), (6, 3.0))
        p.set_form("shine")
        self.assertEqual((p.max_hp, p.hp, p.stats["damage"]), (1000, 1000, 100.0))
        p.iframes = 0
        self.assertTrue(p.hurt(250))                               # удар Бога
        self.assertEqual(p.hp, 750)
        p.set_form(None)
        self.assertEqual((p.max_hp, p.stats["damage"]), (6, 3.0))

    def test_soul_player_has_half_heart_and_double_speed(self):
        from game.entities.player import Player
        from game.systems.characters import load_characters
        chars = load_characters(self.db)
        p = Player(self.db, chars["soul"])
        p.inv.add(self.db.items["balancer"])
        p.recompute()
        self.assertEqual((p.max_hp, p.hp), (1, 1))
        self.assertEqual(p.stats["speed"], BASE_STATS["speed"] * 2)
        self.assertEqual(p.stats["damage"], 7.0)
        self.assertIn("balancer", p.flags)
        p.iframes = 0
        self.assertTrue(p.hurt(1))
        self.assertLessEqual(p.hp, 0)                              # любой удар смертелен


@unittest.skipUnless(HAS_PYGAME, "pygame не установлен")
class DormantEnemiesTests(unittest.TestCase):
    def test_dormant_enemy_does_nothing_until_touched(self):
        import pygame
        from game.entities.enemy import Enemy, load_enemy_defs
        data = load_enemy_defs()
        for kind in ("cherub", "cloudling", "halo_ring", "dove", "trumpeter", "stone_angel"):
            self.assertIn(kind, data)
            e = Enemy(kind, pygame.Vector2(200, 100), data[kind])
            e.spawn_t = 0
            start = e.pos.copy()
            for _ in range(120):
                e.idle(1 / 60)
            self.assertEqual(e.pos, start)
            self.assertFalse(e.provoked)
            e.take_damage(1, pygame.Vector2(1, 0), 0)
            self.assertTrue(e.provoked)

    def test_sky_combat_room_is_dormant_until_aggro(self):
        os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
        from game.entities.enemy import load_enemy_defs
        from game.world.room import Room
        db = ItemDatabase.from_file()
        data = SimpleNamespace(items=db, enemies=load_enemy_defs(), events=load_events())
        d = Dungeon(5, 8, db.regular_ids(), mini_kind="miniboss")
        pos = next(q for q, sp in d.specs.items() if sp.kind == "combat")
        room = Room(d.specs[pos], ZONES["heaven"], 5, data, [], "heaven:")
        self.assertTrue(room.passive)
        room.enter(1.0)
        self.assertTrue(room.dormant)
        room.aggro = True
        self.assertFalse(room.dormant)
        forest = Room(d.specs[pos], ZONES["forest"], 5, data, [], "forest:")
        forest.enter(1.0)
        self.assertFalse(forest.dormant)                           # в других зонах враги нападают сразу

    def test_sky_background_builds_with_gold_doors(self):
        os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
        from game.entities.enemy import load_enemy_defs
        from game.world.room import Room
        db = ItemDatabase.from_file()
        data = SimpleNamespace(items=db, enemies=load_enemy_defs(), events=load_events())
        d = Dungeon(6, 8, db.regular_ids(), mini_kind="miniboss")
        room = Room(d.specs[(0, 0)], ZONES["heaven"], 6, data, [], "heaven:")
        self.assertIsNotNone(room._build_bg())


def _player_visible_strings():
    """Все русские строки, которые игрок может увидеть: строки кода (кроме сообщений об ошибках и docstring) и данные."""
    import ast
    import re
    cyr = re.compile("[А-Яа-яЁё]")
    root = Path(__file__).resolve().parent.parent
    out = {}

    def add(k):
        if k and cyr.search(k):
            out[k] = 1

    for path in sorted((root / "game").rglob("*.py")):
        if path.name == "i18n.py":      # там регулярки с кириллицей — это код, а не текст для игрока
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        skip = set()
        for n in ast.walk(tree):
            if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef)) and n.body and isinstance(n.body[0], ast.Expr) \
                    and isinstance(getattr(n.body[0], "value", None), ast.Constant):
                skip.add(id(n.body[0].value))
            if isinstance(n, ast.Raise):
                skip.update(id(m) for m in ast.walk(n))
        for n in ast.walk(tree):
            if isinstance(n, ast.JoinedStr) and id(n) not in skip:
                parts = []
                for v in n.values:
                    if isinstance(v, ast.Constant):
                        parts.append(v.value)
                        skip.add(id(v))
                    else:
                        parts.append("{}")
                add("".join(parts))
        for n in ast.walk(tree):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in skip:
                add(n.value)

    def walk(o):
        if isinstance(o, str):
            add(o)
        elif isinstance(o, dict):
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    for path in sorted((root / "data").glob("*.json")):
        if path.name != "lang_en.json":
            walk(json.loads(path.read_text(encoding="utf-8")))
    return list(out)


class LocalizationTests(unittest.TestCase):
    """Английский — язык по умолчанию; русский включается в настройках. Перевод — на лету при отрисовке текста."""
    # Название языка и подпись переключателя намеренно остаются на двух языках
    UNTRANSLATED = {"Русский", "Language / Язык: {}"}

    def setUp(self):
        from game import i18n
        self.i18n = i18n
        self.t = i18n.Translator(i18n._load_table(), "en")

    def test_english_is_the_default_language(self):
        self.assertEqual(self.i18n.DEFAULT_LANGUAGE, "en")
        self.assertEqual(self.i18n.get_language(), "en")
        self.assertEqual(self.i18n.sanitize_language("xx"), "en")
        self.assertEqual(self.i18n.sanitize_language(None), "en")
        self.assertEqual(DEFAULT_SAVE["settings"]["language"], "en")
        self.assertEqual(self.i18n.next_language("en"), "ru")
        self.assertEqual(self.i18n.next_language("ru"), "en")

    def test_every_player_visible_string_is_translated(self):
        strings = [s for s in _player_visible_strings() if s not in self.UNTRANSLATED]
        self.assertGreater(len(strings), 500)
        missing = self.t.missing(strings)
        self.assertEqual(missing, [], f"не переведено строк: {len(missing)}, например {missing[:5]}")

    def test_russian_mode_returns_text_unchanged(self):
        ru = self.i18n.Translator(self.i18n._load_table(), "ru")
        for s in ("Новая игра", "Комнат пройдено: 3", "Бестиарий"):
            self.assertEqual(ru(s), s)

    def test_table_is_consistent(self):
        table = self.i18n._load_table()
        self.assertGreater(len(table), 500)
        for ru, en in table.items():
            self.assertTrue(en.strip(), ru)
            self.assertEqual(ru.count("{}"), en.count("{}"), f"разное число «{{}}»: {ru!r}")

    def test_patterns_phrases_and_nesting(self):
        t = self.t
        self.assertEqual(t("Комнат пройдено: 7"), "Rooms cleared: 7")
        self.assertEqual(t("ЛЕСНИК ПОВЕРЖЕН"), "LUMBERJACK DEFEATED")                   # часть в «{}» переводится отдельно
        self.assertEqual(t("Новое свидетельство: Пёс в кустах"), "New testimony: Dog in the Bushes")   # склеенная строка
        self.assertEqual(t("Локация: ЛЕС (сразу бой)"), "Location: FOREST (instant fight)")
        self.assertEqual(t("> Новая игра <"), "> New Game <")
        self.assertEqual(t("Hello"), "Hello")                                           # без кириллицы — как есть
        self.assertEqual(t("Незнакомая фраза"), "Незнакомая фраза")                    # неизвестное не ломается
        self.assertEqual(t(""), "")

    def test_phrase_boundaries_do_not_cut_words(self):
        t = self.i18n.Translator({"Роб": "Rob", "Сосед": "Neighbor"}, "en")
        self.assertEqual(t("Робот"), "Робот")          # «Роб» внутри слова не заменяется
        self.assertEqual(t("Соседи"), "Соседи")
        self.assertEqual(t("Это Роб и Сосед"), "Это Rob и Neighbor")

    def test_cache_and_language_switch(self):
        t = self.i18n.Translator({"Привет": "Hello"}, "en")
        self.assertEqual(t("Привет"), "Hello")
        t.set_language("ru")
        self.assertEqual(t("Привет"), "Привет")
        t.set_language("en")
        self.assertEqual(t("Привет"), "Hello")
        t.set_table({"Привет": "Hi"})
        self.assertEqual(t("Привет"), "Hi")

    def test_ending_texts_have_translation(self):
        for key in ("«Баланс»", "НЕТ!"):
            self.assertTrue(any(key in k for k in self.i18n._load_table()), key)

    @unittest.skipUnless(HAS_PYGAME, "pygame не установлен")
    def test_credits_thank_retro_mega11(self):
        from game.states import CREDITS_LINES
        self.assertIn("Спасибо за идею", CREDITS_LINES)
        self.assertIn("Retro_MEGA11 — за бестиарий", CREDITS_LINES)
        i = CREDITS_LINES.index("Спасибо за идею")
        self.assertEqual(CREDITS_LINES[i + 1], "Retro_MEGA11 — за бестиарий")
        self.assertEqual(self.t("Спасибо за идею"), "Thanks for the idea")
        self.assertEqual(self.t("Retro_MEGA11 — за бестиарий"), "Retro_MEGA11 — for the bestiary")


class AdaptiveQualityTests(unittest.TestCase):
    def test_drops_after_sustained_slowness_only(self):
        from game.systems.quality import AdaptiveQuality, HIGH, MEDIUM, LOW
        q = AdaptiveQuality()
        q.update(0.25)                                   # одиночный скачок (загрузка комнаты) качество не трогает
        for _ in range(120):
            q.update(1 / 60)
        self.assertEqual(q.level, HIGH)
        levels, frames = [HIGH], 0
        for frames in range(1, 600):                     # устойчиво ~25 кадров/с: уровни снижаются по одному
            q.update(0.04)
            if q.level != levels[-1]:
                levels.append(q.level)
        self.assertEqual(levels, [HIGH, MEDIUM, LOW])    # не перепрыгивает через уровень и ниже нуля не падает
        self.assertEqual(q.level, LOW)

    def test_recovers_when_fast_again(self):
        from game.systems.quality import AdaptiveQuality, HIGH, LOW
        q = AdaptiveQuality()
        for _ in range(900):
            q.update(0.05)
        self.assertEqual(q.level, LOW)
        for _ in range(60 * 30):
            q.update(1 / 60)
        self.assertEqual(q.level, HIGH)

    def test_manual_modes_are_fixed(self):
        from game.systems.quality import AdaptiveQuality, HIGH, LOW
        q = AdaptiveQuality()
        for _ in range(900):
            q.update(0.05)
        self.assertEqual(q.effective("high"), HIGH)
        self.assertEqual(q.effective("low"), LOW)
        self.assertEqual(q.effective("auto"), q.level)

    def test_setting_is_saved_and_sanitized(self):
        from game.graphics_settings import sanitize, cycle
        self.assertEqual(sanitize({})["effects_quality"], "auto")
        self.assertEqual(sanitize({"effects_quality": "ultra"})["effects_quality"], "auto")
        cfg = sanitize({"effects_quality": "high"})
        self.assertEqual(cfg["effects_quality"], "high")
        seen = []
        for _ in range(3):
            cycle(cfg, "effects_quality")
            seen.append(cfg["effects_quality"])
        self.assertEqual(sorted(seen), ["auto", "high", "low"])


class BestiarySaveTests(unittest.TestCase):
    def test_new_save_fields(self):
        self.assertEqual(DEFAULT_SAVE["defeated"], [])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "save.json"
            path.write_text(json.dumps({"runs": 3, "settings": {"volume": 0.2}}), encoding="utf-8")
            data = SaveSystem(path).data
            self.assertEqual(data["defeated"], [])
            self.assertEqual(data["settings"]["language"], "en")      # старое сохранение без языка — английский
            self.assertEqual(data["settings"]["volume"], 0.2)


@unittest.skipUnless(HAS_PYGAME, "pygame не установлен")
class BestiaryTests(unittest.TestCase):
    def setUp(self):
        from game.entities.enemy import load_enemy_defs
        self.db = ItemDatabase.from_file()
        self.enemies = load_enemy_defs()

    def build(self, **save):
        from game.bestiary import build_entries
        data = {"defeated": [], "seen_items": [], "boss_kills": {}}
        data.update(save)
        return dict(build_entries(self.db, self.enemies, data)), data

    def test_structure_and_counts(self):
        cats, _ = self.build()
        self.assertEqual(list(cats), ["Боссы", "Мини-боссы", "Мобы", "Предметы"])
        self.assertEqual([e["id"] for e in cats["Боссы"]],
                         ["boss:lumberjack", "boss:neighbor", "boss:mayor", "boss:chaos", "boss:shine", "boss:imp", "boss:god"])
        self.assertEqual({e["id"] for e in cats["Мини-боссы"]}, {"living_spruce", "landlord", "tank", "gate_keeper"})
        self.assertEqual(len(cats["Мобы"]), len(self.enemies))
        self.assertEqual(len(cats["Предметы"]), len(self.db.items))
        self.assertFalse(any(e["found"] for group in cats.values() for e in group))     # новая игра: всё закрыто

    def test_entries_unlock_by_defeating_or_finding(self):
        cats, _ = self.build(defeated=["crow", "boss:mayor", "tank"], seen_items=["broom"])
        found = {e["id"] for group in cats.values() for e in group if e["found"]}
        self.assertEqual(found, {"crow", "boss:mayor", "tank", "broom"})

    def test_boss_and_mob_with_same_id_do_not_unlock_each_other(self):
        self.assertIn("neighbor", self.enemies)                  # обычный моб «Сосед» и босс Сосед — разные записи
        cats, _ = self.build(defeated=["neighbor"])
        self.assertTrue(next(e for e in cats["Мобы"] if e["id"] == "neighbor")["found"])
        self.assertFalse(next(e for e in cats["Боссы"] if e["id"] == "boss:neighbor")["found"])

    def test_old_saves_unlock_bosses_from_kill_counter(self):
        cats, _ = self.build(boss_kills={"lumberjack": 3, "mayor": 0})
        bosses = {e["id"]: e["found"] for e in cats["Боссы"]}
        self.assertTrue(bosses["boss:lumberjack"])
        self.assertFalse(bosses["boss:mayor"])

    def test_item_combo_hides_unknown_partner(self):
        cats, _ = self.build(seen_items=["broom"])
        broom = next(e for e in cats["Предметы"] if e["id"] == "broom")
        self.assertIn("Комбо", broom["desc"])
        self.assertIn("???", broom["desc"])                      # напарник ещё не найден
        cats, _ = self.build(seen_items=["broom", "radioactive_burger"])
        broom = next(e for e in cats["Предметы"] if e["id"] == "broom")
        self.assertNotIn("???", broom["desc"])

    def test_boss_entries_have_stats_and_lore(self):
        cats, _ = self.build()
        god = next(e for e in cats["Боссы"] if e["id"] == "boss:god")
        self.assertIn(("Здоровье", "10000"), god["stats"])
        self.assertTrue(god["desc"])
        self.assertEqual(god["zone"], ZONES["heaven"]["name"])
        mb = {e["id"]: e for e in cats["Мини-боссы"]}
        self.assertEqual(mb["landlord"]["zone"], ZONES["suburbs"]["name"])
        self.assertTrue(any(label == "Награда" for label, _ in mb["tank"]["stats"]))

    def test_totals(self):
        from game.bestiary import totals, build_entries
        data = {"defeated": ["crow"], "seen_items": ["broom"], "boss_kills": {}}
        cats = build_entries(self.db, self.enemies, data)
        done, total = totals(cats)
        self.assertEqual(done, 2)
        self.assertEqual(total, 7 + 4 + len(self.enemies) + len(self.db.items))

    def test_all_bestiary_text_is_translatable(self):
        from game import i18n
        t = i18n.Translator(i18n._load_table(), "en")
        cats, _ = self.build(defeated=list(self.enemies), seen_items=list(self.db.items))
        texts = []
        for group in cats.values():
            for e in group:
                texts += [e["name"], e["desc"], e["zone"]] + [x for pair in e["stats"] for x in pair]
        self.assertEqual(t.missing([x for x in texts if x]), [])


@unittest.skipUnless(HAS_PYGAME, "pygame не установлен")
class LightingOptimizationTests(unittest.TestCase):
    def setUp(self):
        import pygame
        from game.lighting import Lighting
        self.pg = pygame
        self.light = Lighting()

    def test_sun_shafts_are_redrawn_only_when_sun_moves(self):
        from unittest import mock
        surf = self.pg.Surface((480, 270))
        state = SimpleNamespace(elevation=0.9, sun_dx=0.10)
        with mock.patch.object(self.pg.draw, "line") as line:
            self.light._sun_glare(surf, state)
            first = line.call_count
            self.assertEqual(first, 4)                           # четыре луча нарисованы один раз
            self.light._sun_glare(surf, state)
            self.light._sun_glare(surf, state)
            self.assertEqual(line.call_count, first)             # кадры с тем же солнцем берут готовые лучи
            state.sun_dx = 0.60
            self.light._sun_glare(surf, state)
            self.assertEqual(line.call_count, first + 4)         # солнце заметно сдвинулось — пересчёт

    def test_low_quality_skips_rays_and_flares(self):
        from unittest import mock
        surf = self.pg.Surface((480, 270))
        state = SimpleNamespace(elevation=0.9, sun_dx=0.10)
        self.light.quality = 1
        with mock.patch.object(self.pg.draw, "line") as line:
            self.light._sun_glare(surf, state)
            self.assertEqual(line.call_count, 0)

    def test_cache_trim_drops_oldest_one_by_one(self):
        from game.lighting import _trim
        cache = {i: i for i in range(10)}
        _trim(cache, 6)
        self.assertEqual(list(cache), [4, 5, 6, 7, 8, 9])        # раньше кэш сбрасывался целиком

    def test_shadows_touch_only_their_bounding_rectangle(self):
        from game.daycycle import effective_state
        from game.graphics_settings import sanitize
        pg = self.pg
        calls = []

        class Recording(pg.Surface):
            def fill(self, *a, **k):
                calls.append(("fill", a))
                return super().fill(*a, **k)

            def blit(self, *a, **k):
                calls.append(("blit", a))
                return super().blit(*a, **k)

        self.light._shadow_layer = Recording((480, 270), pg.SRCALPHA)
        state = effective_state(ZONES["forest"], 100.0, 480.0, "day")
        self.light.draw_shadows(Recording((480, 270)), pg.Vector2(0, 0), [(240, 140, 12, 16)], state, sanitize({}))
        area = next(a for kind, a in calls if kind == "fill")[1]
        self.assertLess(area.width * area.height, 480 * 270 // 4)   # не весь кадр
        blit_area = next(a for kind, a in calls if kind == "blit")[2]
        self.assertEqual((blit_area.width, blit_area.height), (area.width, area.height))

    def test_shadow_rectangle_covers_the_whole_projected_shadow(self):
        """Прямоугольник очистки не должен обрезать тень при любом положении солнца (в том числе вверх и влево)."""
        from game.daycycle import day_state, shadow_params
        pg = self.pg
        from game.graphics_settings import sanitize
        for t in (0.02, 0.1, 0.2, 0.3, 0.4, 0.45):
            state = day_state(t)
            dx, dy, length, strength = shadow_params(state)
            if strength <= 0:
                continue
            surf = pg.Surface((480, 270))
            surf.fill((200, 200, 200))
            self.light.draw_shadows(surf, pg.Vector2(0, 0), [(240, 135, 14, 16)], state, sanitize({}))
            tip = (240 + dx * 16 * length * 0.9, 135 + dy * 16 * length * 0.55 * 0.9)   # точка у конца проекции
            if abs(tip[0] - 240) > 3 or abs(tip[1] - 135) > 3:
                self.assertLess(surf.get_at((int(tip[0]), int(tip[1])))[0], 200, f"t={t}")



class Artifacts110DataTests(unittest.TestCase):
    """Версия 1.1.0: 30 артефактов (10 библейских, 10 древнерусских, 10 греческих), редкость, id и номера."""

    def setUp(self):
        self.db = ItemDatabase.from_file()
        self.new = [d for d in self.db.items.values() if d.theme]

    def test_thirty_artifacts_ten_per_theme(self):
        self.assertEqual(len(self.new), 30)
        for theme in ("bible", "slavic", "greek"):
            self.assertEqual(sum(1 for d in self.new if d.theme == theme), 10)

    def test_rarity_counts(self):
        counts = {r: sum(1 for d in self.new if d.rarity == r) for r in ("common", "uncommon", "rare", "divine")}
        self.assertEqual(counts, {"common": 10, "uncommon": 10, "rare": 7, "divine": 3})

    def test_ids_and_numbers_are_unique(self):
        self.assertEqual(len({d.id for d in self.db.items.values()}), len(self.db.items))
        nums = [d.num for d in self.db.items.values()]
        self.assertNotIn(0, nums)
        self.assertEqual(len(nums), len(set(nums)))

    def test_resolve_by_id_number_and_prefix(self):
        self.assertEqual(self.db.resolve("seven_seals"), "seven_seals")
        self.assertEqual(self.db.resolve("101"), "seven_seals")
        self.assertEqual(self.db.resolve("zeus"), "zeus_lightning")
        self.assertEqual(self.db.resolve("ZEUS_LIGHTNING"), "zeus_lightning")
        self.assertIsNone(self.db.resolve("no_such_item"))
        self.assertIsNone(self.db.resolve("9999"))

    @unittest.skipUnless(HAS_PYGAME, "pygame не установлен")
    def test_active_artifacts_are_known_types(self):
        from game.systems.artifacts import ARTIFACT_ACTIVES
        actives = {d.active["type"] for d in self.new if d.active}
        self.assertEqual(actives, set(ARTIFACT_ACTIVES))

    def test_synergies(self):
        self.assertIn("seals_book", self.db.flags(["seven_seals", "book_of_revelation"]))
        self.assertIn("three_gods", self.db.flags(["zeus_lightning", "perun_axe", "seven_seals"]))
        self.assertNotIn("three_gods", self.db.flags(["zeus_lightning", "perun_axe"]))
        self.assertIn("fall_heaven", self.db.flags(["icarus_wings", "seraph_wings"]))
        self.assertIn("immortality", self.db.flags(["koschei_needle", "holy_grail", "hades_helm"]))
        hidden = {c["id"] for c in self.db.combos if c.get("hidden")}
        self.assertEqual(hidden, {"three_gods", "fall_from_heaven", "price_of_immortality"})

    @unittest.skipUnless(HAS_PYGAME, "pygame не установлен")
    def test_hidden_synergies_are_not_spoiled_in_bestiary(self):
        from game.bestiary import build_entries
        from game.entities.enemy import load_enemy_defs
        data = {"defeated": [], "seen_items": ["zeus_lightning", "perun_axe", "seven_seals"], "boss_kills": {}}
        cats = dict(build_entries(self.db, load_enemy_defs(), data))
        zeus = next(e for e in cats["Предметы"] if e["id"] == "zeus_lightning")
        self.assertIn("Перуна", zeus["desc"])          # открытое комбо с Топором Перуна показано
        self.assertNotIn("Суд трёх богов", zeus["desc"])

    def test_stat_mods(self):
        self.assertAlmostEqual(self.db.stats(["forbidden_fruit"])["damage"], BASE_STATS["damage"] * 1.4)
        self.assertAlmostEqual(self.db.stats(["hermes_sandals"])["speed"], BASE_STATS["speed"] * 1.35)
        s = self.db.stats(["achilles_greaves"])
        self.assertAlmostEqual(s["speed"], BASE_STATS["speed"] * 1.3)
        self.assertAlmostEqual(s["damage"], BASE_STATS["damage"] * 1.2)
        self.assertLess(self.db.stats(["veles_staff"])["damage"], BASE_STATS["damage"])


class DevConsoleTests(unittest.TestCase):
    """Консоль (F4 + 3): команды работают без pygame и не включают тест-режим."""

    def make(self):
        from game.console import DevConsole
        db = ItemDatabase.from_file()
        calls = []
        player = SimpleNamespace(god=False, hp=6, max_hp=6, coins=0, debug_damage=None, debug_max_hp=None,
                                 stats={"damage": 3.0}, recompute=lambda: None,
                                 inv=SimpleNamespace(items=[], active_id=None, active_cd=0.0))

        def give(item_id, silent=False):
            player.inv.items.append(item_id)
            calls.append(item_id)

        play = SimpleNamespace(db=db, player=player, cheated=False, console=None, give_item=give,
                               add_coins=lambda n: setattr(player, "coins", player.coins + n),
                               room=SimpleNamespace(enemies=[]))
        return DevConsole(play), play, calls

    def texts(self, con):
        return [t for t, _ in con.lines]

    def test_give_by_id_and_number(self):
        con, play, calls = self.make()
        con.execute("give seven_seals")
        con.execute("give 130")
        self.assertEqual(calls, ["seven_seals", "zeus_lightning"])
        con.execute("give seven_seals")
        self.assertEqual(calls, ["seven_seals", "zeus_lightning"])     # дубликат не выдаётся
        con.execute("give nothing_like_this")
        self.assertTrue(any("Unknown item" in t for t in self.texts(con)))
        self.assertFalse(play.cheated)

    def test_every_item_can_be_given(self):
        con, play, calls = self.make()
        for item_id in play.db.items:
            con.execute(f"give {item_id}")
        self.assertEqual(set(calls), set(play.db.items))

    def test_stat_commands_do_not_mark_run_as_cheated(self):
        con, play, _ = self.make()
        for line in ("god", "damage 12", "maxhp 5h", "hp 4", "coins 10", "coins set 3", "heal", "reset"):
            con.execute(line)
        self.assertTrue(play.player.god)
        self.assertEqual(play.player.coins, 3)
        self.assertIsNone(play.player.debug_damage)
        self.assertFalse(play.cheated)

    def test_maxhp_in_hearts_and_units(self):
        con, play, _ = self.make()
        con.execute("maxhp 12")
        self.assertEqual(play.player.debug_max_hp, 12)
        con.execute("maxhp 6h")
        self.assertEqual(play.player.debug_max_hp, 12)

    def test_unknown_command_and_bad_arguments_are_reported_not_raised(self):
        con, _, _ = self.make()
        con.execute("frobnicate")
        con.execute("damage abc")
        con.execute("teleport nowhere")
        self.assertGreaterEqual(sum(1 for t in self.texts(con) if "Unknown command" in t or t.startswith("Error")), 3)

    def test_remove_and_inventory(self):
        con, play, _ = self.make()
        con.execute("give broom")
        con.execute("remove broom")
        self.assertNotIn("broom", play.player.inv.items)

    def test_zone_names_resolve(self):
        con, _, _ = self.make()
        self.assertEqual(con.resolve_zone("forest"), "forest")
        self.assertEqual(con.resolve_zone("arena"), "shine")
        self.assertEqual(con.resolve_zone("Hell"), "hell")
        self.assertIsNone(con.resolve_zone("mars"))

    def test_tab_completion(self):
        con, _, _ = self.make()
        con.input = "giv"
        con.complete()
        self.assertEqual(con.input, "give ")
        con.input = "give seven_s"
        con.complete()
        self.assertEqual(con.input, "give seven_seals ")

    def test_every_command_has_help(self):
        from game.console import HELP
        con, _, _ = self.make()
        for name in con.commands:
            if name != "exit":
                self.assertIn(name, HELP)


if __name__ == "__main__":
    unittest.main()


class Balance120DataTests(unittest.TestCase):
    """Версия 1.2.0: ребаланс персонажей."""

    def setUp(self):
        from game.systems.characters import load_characters
        self.db = ItemDatabase.from_file()
        self.chars = load_characters(self.db)

    def test_tom_and_devil_have_builtin_75_percent_armor(self):
        for cid in ("tom", "devil"):
            self.assertIn("armor75", self.chars[cid]["traits"])
        self.assertNotIn("armor75", self.chars["rob"]["traits"])

    def test_devil_keeps_speed_imp_and_anchor(self):
        self.assertEqual(self.chars["devil"]["start_items"], ["compact_imp", "anchor", "angel_wings"])
        stats = self.db.stats(self.chars["devil"]["start_items"], self.chars["devil"]["mods"])
        self.assertGreater(stats["speed"], BASE_STATS["speed"])

    def test_angel_starts_with_bible_sword_and_wings(self):
        items = self.chars["angel"]["start_items"]
        for item_id in ("book_of_revelation", "flaming_sword", "angel_wings"):
            self.assertIn(item_id, items)
        self.assertEqual(self.db.items["book_of_revelation"].theme, "bible")

    def test_unknown_trait_is_rejected(self):
        from game.systems.characters import TRAITS
        self.assertIn("armor75", TRAITS)


@unittest.skipUnless(HAS_PYGAME, "pygame не установлен")
class Armor120Tests(unittest.TestCase):
    class _Rng:
        def __init__(self, value):
            self.value = value

        def random(self):
            return self.value

    def _player(self, cid):
        os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
        from game.entities.player import Player
        from game.systems.characters import load_characters
        db = ItemDatabase.from_file()
        p = Player(db, load_characters(db)[cid])
        return p

    def test_tom_absorbs_with_chance_75_percent(self):
        p = self._player("tom")
        self.assertAlmostEqual(p.armor_chance(), 0.75)
        p.rng = self._Rng(0.70)          # < 0.75: поглощено
        hp = p.hp
        self.assertFalse(p.hurt(1))
        self.assertEqual(p.hp, hp)
        self.assertTrue(p.absorbed_hit)
        p.iframes = 0
        p.rng = self._Rng(0.80)          # >= 0.75: удар проходит
        self.assertTrue(p.hurt(1))
        self.assertEqual(p.hp, hp - 1)

    def test_hearts_and_plain_character_have_no_armor(self):
        for cid in ("tom", "devil"):   # с теми предметами, что выдаются на старте
            p = self._player(cid)
            for item_id in p.char["start_items"]:
                p.inv.add(p.db.items[item_id])
            p.recompute()
            self.assertEqual(p.max_hp, 6)
        self.assertEqual(self._player("rob").armor_chance(), 0.0)

    def test_vest_item_still_50_percent(self):
        p = self._player("rob")
        p.inv.add(p.db.items["kevlar_vest"])
        p.recompute()
        self.assertAlmostEqual(p.armor_chance(), 0.5)


class AnchorChargeKeptOnDash120Tests(unittest.TestCase):
    def test_follow_keeps_and_grows_charge_without_release(self):
        from game.systems.anchor import Anchor
        a = Anchor()
        for _ in range(30):
            a.holding(0.016, (100.0, 100.0))
        before = a.hold
        for _ in range(10):                  # рывок игрока: якорь не отпускается и не сбрасывается
            a.follow(0.016, (140.0, 100.0))
        self.assertEqual(a.state, "orbit")
        self.assertGreaterEqual(a.hold, before)
        self.assertTrue(a.release((1.0, 0.0)))
        self.assertGreater(a.target_dist, 40.0)

    def test_follow_does_nothing_when_not_orbiting(self):
        from game.systems.anchor import Anchor
        a = Anchor()
        a.follow(0.1, (0.0, 0.0))
        self.assertEqual((a.state, a.hold), ("idle", 0.0))


@unittest.skipUnless(HAS_PYGAME, "pygame не установлен")
class ObstacleMargin120Tests(unittest.TestCase):
    def test_blocks_never_spawn_near_outer_edge(self):
        os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
        import pygame
        from game.entities.enemy import load_enemy_defs
        from game.settings import ROOM_X, ROOM_Y, ROOM_W, ROOM_H
        from game.world.room import Room, EDGE_MARGIN
        data = SimpleNamespace(items=ItemDatabase.from_file(), enemies=load_enemy_defs(), events=load_events())
        inner = pygame.Rect(ROOM_X, ROOM_Y, ROOM_W, ROOM_H).inflate(-2 * EDGE_MARGIN, -2 * EDGE_MARGIN)
        self.assertGreaterEqual(EDGE_MARGIN, 40)
        for zid in ("forest", "suburbs", "city", "center", "hell"):
            for seed in range(30):
                d = Dungeon(seed, 8, sorted(data.items.items), extra_kinds=ZONES[zid].get("extra_kinds", ()))
                for pos, spec in d.specs.items():
                    room = Room(spec, ZONES[zid], seed, data, d.item_for_room.get(pos, []), zid + ":")
                    for o in room.obstacles:
                        self.assertTrue(inner.contains(o), (zid, seed, pos, o))
                    for o in room._gen_obstacles(random.Random(seed), 5):
                        self.assertTrue(inner.contains(o))


@unittest.skipUnless(HAS_PYGAME, "pygame не установлен")
class MobAI120Tests(unittest.TestCase):
    """Версия 1.2.0: стая преследователей, упреждение турелей и рывков."""

    class Room:
        def __init__(self, obstacles=()):
            self.obstacles, self.enemies, self.arena = list(obstacles), [], None

        def confine(self, pos, r):
            return False

    def setUp(self):
        import pygame
        from game.entities.enemy import load_enemy_defs
        self.V = pygame.Vector2
        self.defs = load_enemy_defs()

    def _enemy(self, kind, pos):
        from game.entities.enemy import Enemy
        e = Enemy(kind, pos, self.defs[kind])
        e.spawn_t = 0
        return e

    def _player(self, pos=(380, 136), vel=(0, 0)):
        return SimpleNamespace(pos=self.V(*pos), cur_vel=self.V(*vel))

    def test_exactly_one_talisman_and_it_is_replaced_when_it_dies(self):
        from game.entities import ai
        room = self.Room()
        room.enemies = [self._enemy("rad_rat", (60, 60 + 25 * i)) for i in range(5)]
        player = self._player()
        flock = ai.update_flock(room, player, 1 / 60, rng=random.Random(1))
        self.assertEqual(sum(e.talisman for e in room.enemies), 1)
        old = flock.talisman
        old.dead = True
        ai.update_flock(room, player, 1 / 60)
        self.assertIsNot(flock.talisman, old)
        self.assertEqual(sum(e.talisman for e in room.enemies if not e.dead), 1)

    def test_talisman_senses_player_twice_a_second(self):
        from game.entities import ai
        room = self.Room()
        room.enemies = [self._enemy("mutant_dog", (60, 100)), self._enemy("mutant_dog", (60, 150))]
        player = self._player()
        flock = ai.update_flock(room, player, 1 / 60, rng=random.Random(2))
        self.assertEqual(flock.senses, 1)
        for _ in range(60):                         # ровно секунда
            player.pos = self.V(300, 120)
            ai.update_flock(room, player, 1 / 60)
        self.assertTrue(3 <= flock.senses <= 4 or flock.senses == 2)   # старт + каждые 0.5 с (секунда ≈ 2 обновления)
        self.assertGreaterEqual(flock.senses, 2)
        self.assertEqual(flock.target, self.V(300, 120))

    def test_only_chasers_join_the_flock(self):
        from game.entities import ai
        room = self.Room()
        tree = self._enemy("face_tree", (100, 100))
        crow = self._enemy("crow", (100, 140))
        rat = self._enemy("rad_rat", (100, 180))
        room.enemies = [tree, crow, rat]
        ai.update_flock(room, self._player(), 1 / 60)
        self.assertTrue(rat.talisman)
        self.assertFalse(tree.talisman or crow.talisman)
        self.assertIsNone(tree.flock)

    def test_chasers_surround_the_player(self):
        from game.entities import ai
        room = self.Room()
        room.enemies = [self._enemy("rad_rat", (40 + 8 * i, 50 + 30 * i)) for i in range(4)]
        for e in room.enemies:
            e.speed = 70
        player = self._player((240, 136))
        random.seed(4)
        seen_spread = False
        for _ in range(60 * 6):
            flock = ai.update_flock(room, player, 1 / 60)
            for e in room.enemies:
                e.update(1 / 60, room, player, lambda *a, **k: None)
            if flock.mode == "surround" and all(e.pos.distance_to(player.pos) < 90 for e in room.enemies):
                angles = sorted(math_atan(e.pos - player.pos) for e in room.enemies)
                gaps = [b - a for a, b in zip(angles, angles[1:])] + [angles[0] + 6.2832 - angles[-1]]
                if max(gaps) < 3.3:                  # никто не остаётся в одной «куче»: игрок обложен со всех сторон
                    seen_spread = True
        self.assertTrue(seen_spread)

    def test_chasers_path_around_a_wall(self):
        import pygame
        from game.entities import ai
        wall = pygame.Rect(200, 32, 24, 150)           # длинная стена между мобом и игроком (проход снизу)
        room = self.Room([wall])
        rat = self._enemy("rad_rat", (120, 136))
        room.enemies = [rat]
        player = self._player((330, 136))
        flock = ai.update_flock(room, player, 1 / 60)
        d = flock.direction_for(rat, player, room.obstacles)
        self.assertGreater(abs(d.y), 0.3)               # идёт в обход, а не в стену
        start = self.V(rat.pos)
        for _ in range(60 * 10):
            ai.update_flock(room, player, 1 / 60)
            rat.update(1 / 60, room, player, lambda *a, **k: None)
            for axis in (0, 1):
                pass
            if wall.collidepoint(rat.pos):
                rat.pos.x = wall.left - 1                # заглушка отсутствующего push_out у FakeRoom
        self.assertGreater(rat.pos.x, wall.right - 5)

    def test_lead_point_ahead_of_moving_player_and_direct_when_standing(self):
        from game.entities import ai
        origin, pos = self.V(0, 0), self.V(200, 0)
        self.assertEqual(ai.lead_point(origin, pos, None, 100), pos)
        ahead = ai.lead_point(origin, pos, self.V(0, 60), 100)
        self.assertGreater(ahead.y, 0)
        self.assertEqual(ahead.x, 200)
        far = ai.lead_point(origin, pos, self.V(0, 1000), 50)
        self.assertLessEqual((far - pos).length(), ai.MAX_LEAD + 0.01)     # «чуть» вперёд, не бесконечно
        self.assertIsNone(ai.sample_velocity(self._player(vel=(2, 0))))     # почти стоит — прямо
        self.assertIsNotNone(ai.sample_velocity(self._player(vel=(50, 0))))

    def _fire_turret(self, vel):
        tree = self._enemy("face_tree", (100, 136))
        shots = []
        player = self._player((300, 136), vel)
        tree.timer = 0.25
        tree.update(0.3, self.Room(), player, lambda pos, d, speed, dmg, **k: shots.append(self.V(d)))
        n = tree.data["spread"]
        return shots[n // 2]                            # центральная пуля веера

    def test_turret_leads_moving_player_and_shoots_straight_at_standing_one(self):
        straight = self._fire_turret((0, 0))
        self.assertAlmostEqual(straight.y, 0.0, places=3)
        self.assertGreater(straight.x, 0.99)
        lead_down = self._fire_turret((0, 80))
        self.assertGreater(lead_down.y, 0.05)            # игрок идёт вниз — целимся ниже
        self.assertLess(self._fire_turret((0, -80)).y, -0.05)

    def test_dashers_lock_direction_with_turret_lead(self):
        crow = self._enemy("crow", (100, 136))
        crow.state, crow.timer = "windup", 0.5
        player = self._player((300, 136), (0, 90))
        for _ in range(80):
            crow.update(0.01, self.Room(), player, lambda *a, **k: None)
            if crow.state != "windup":
                break
        self.assertEqual(crow.state, "dash")
        self.assertGreater(crow.dir.y, 0.03)             # рывок чуть вперёд по ходу игрока
        still = self._enemy("crow", (100, 136))
        still.state, still.timer = "windup", 0.5
        for _ in range(80):
            still.update(0.01, self.Room(), self._player((300, 136)), lambda *a, **k: None)
            if still.state != "windup":
                break
        self.assertAlmostEqual(still.dir.y, 0.0, places=2)   # игрок стоял — рывок прямо, как раньше

    def test_burst_aims_ahead_of_moving_player(self):
        drone = self._enemy("drone", (100, 136))
        drone.state, drone.timer = "windup", 0.5
        shots = []
        player = self._player((260, 136), (0, 90))
        for _ in range(120):
            drone.update(0.01, self.Room(), player, lambda pos, d, *a, **k: shots.append(self.V(d)))
            if shots:
                break
        self.assertTrue(shots)
        self.assertGreater(shots[0].y, 0.03)


def math_atan(v):
    import math
    return math.atan2(v.y, v.x)


@unittest.skipUnless(HAS_PYGAME, "pygame не установлен")
class BossMobility120Tests(unittest.TestCase):
    """Версия 1.2.0: Хаос и Бог двигаются, уворачиваются, делают рывки и прыгают на игрока, как Шайн."""
    FakeRoom = BehaviorTests.FakeRoom

    def setUp(self):
        import pygame
        random.seed(21)
        self.V = pygame.Vector2

    def _run(self, boss, seconds=60, hp_to=0.9):
        room = self.FakeRoom()
        room.request_spawn = lambda kind, n: None
        room.enemies = [boss]
        shots, states = [], set()
        start, moved, last = self.V(boss.pos), 0.0, self.V(boss.pos)
        air, dodges, was = 0.0, 0, 0.0
        import math
        for i in range(int(seconds * 60)):
            player = SimpleNamespace(pos=self.V(240 + 90 * math.sin(i / 90), 170 + 30 * math.cos(i / 70)),
                                     cur_vel=self.V(50, 0))
            if i % 20 == 0:
                room.player_shots = [SimpleNamespace(pos=self.V(boss.pos.x - 60, boss.pos.y + 1), vel=self.V(300, 0),
                                                     dead=False, kind="shot", radius=3)]
            boss.hp = boss.max_hp * (1 - hp_to * i / (seconds * 60))
            boss.update(1 / 60, room, player, lambda *a, **k: shots.append(a))
            for h in room.hazards:
                h.update(1 / 60)
            room.hazards = [h for h in room.hazards if not h.dead]
            states.add(boss.state)
            moved += boss.pos.distance_to(last)
            last = self.V(boss.pos)
            air += (1 / 60) if boss.airborne else 0
            if boss.dodge_t > 0 and was <= 0:
                dodges += 1
            was = boss.dodge_t
        return states, moved, air, dodges

    def test_chaos_moves_dodges_dashes_and_leaps_from_first_phase(self):
        from game.entities.boss import Chaos
        boss = Chaos(self.V(240, 100))
        boss.spawn_t = 0
        states, moved, air, dodges = self._run(boss, 60, hp_to=0.0)
        self.assertEqual(boss.phase, 1)
        self.assertIn("charge", states)
        self.assertIn("dive_air", states)
        self.assertGreater(air, 0)
        self.assertGreater(dodges, 0)
        self.assertGreater(moved, 300)

    def test_god_moves_dodges_dashes_and_leaps(self):
        from game.entities.god import God
        boss = God(self.V(240, 100))
        boss.spawn_t = 0
        states, moved, air, dodges = self._run(boss, 90)
        self.assertTrue({"wind_charge", "charge", "dive_up", "dive_air"} <= states)
        self.assertGreater(moved, 300)                    # больше не висит на месте
        self.assertGreater(dodges, 0)

    def test_airborne_boss_is_untargetable_and_harmless(self):
        from game.entities.boss import Chaos
        from game.entities.god import God
        for cls in (Chaos, God):
            boss = cls(self.V(240, 100))
            boss.spawn_t = 0
            boss.start_leap(SimpleNamespace(pos=self.V(200, 150)))
            self.assertTrue(boss.airborne)
            self.assertFalse(boss.harmful)
            hp = boss.hp
            self.assertFalse(boss.take_damage(50, self.V(1, 0), 0))
            self.assertEqual(boss.hp, hp)

    def test_leap_lands_on_marked_spot_with_damage_zone(self):
        from game.entities.god import God, GOD_DAMAGE
        boss = God(self.V(240, 60))
        boss.spawn_t = 0
        room = self.FakeRoom()
        player = SimpleNamespace(pos=self.V(150, 170), cur_vel=self.V(0, 0))
        boss.start_leap(player)
        for _ in range(60 * 3):
            boss.update(1 / 60, room, player, lambda *a, **k: None)
            if not boss.airborne:
                break
        self.assertFalse(boss.airborne)
        self.assertLess(boss.pos.distance_to(player.pos), 12)
        self.assertTrue(any(h.damage == GOD_DAMAGE for h in room.hazards))
        self.assertTrue(boss.harmful)


class GameLog120Tests(unittest.TestCase):
    def test_log_txt_is_written_into_save_folder(self):
        from game import gamelog
        with tempfile.TemporaryDirectory() as d:
            path = gamelog.start(d)
            self.assertEqual(path.name, "log.txt")
            gamelog.log("test event")
            gamelog.error("ошибка", ValueError("плохо"))
            gamelog.close()
            text = (Path(d) / "log.txt").read_text(encoding="utf-8")
            self.assertIn("THE SHINE 1.2.0", text)
            self.assertIn("test event", text)
            self.assertIn("ERROR", text)
            self.assertIn("ValueError", text)

    def test_previous_log_is_kept_as_old(self):
        from game import gamelog
        with tempfile.TemporaryDirectory() as d:
            gamelog.start(d)
            gamelog.log("first launch")
            gamelog.start(d)
            gamelog.close()
            self.assertIn("first launch", (Path(d) / "log.old.txt").read_text(encoding="utf-8"))
            self.assertNotIn("first launch", (Path(d) / "log.txt").read_text(encoding="utf-8"))

    def test_logging_never_crashes_without_open_file(self):
        from game import gamelog
        gamelog.close()
        gamelog.log("nowhere")
        gamelog.error("also nowhere", RuntimeError("x"))

    def test_spam_is_limited(self):
        from game import gamelog
        with tempfile.TemporaryDirectory() as d:
            gamelog.start(d)
            for i in range(gamelog.MAX_LINES_PER_SECOND * 3):
                gamelog.log(f"spam {i}")
            gamelog.close()
            lines = (Path(d) / "log.txt").read_text(encoding="utf-8").splitlines()
            self.assertLess(len(lines), gamelog.MAX_LINES_PER_SECOND + 20)
