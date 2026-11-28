"""Главный объект игры: цикл, смена состояний, общие ресурсы."""
from types import SimpleNamespace

import pygame

from . import gamelog
from .entities.enemy import load_enemy_defs
from .play_state import PlayState
from .renderer import Display, Effects, make_vignette
from .save_system import SaveSystem
from .settings import FPS, GAME_W, GAME_H, MAX_DT, load_config
from .sprites import SpriteBook
from .ui.text import draw_text
from .graphics_settings import sanitize as sanitize_gfx
from .lighting import Lighting
from .steam import Steam
from .systems import characters as char_logic
from . import i18n
from .bestiary import BestiaryState
from .systems.quality import AdaptiveQuality
from .ui import text as text_ui
from .states import (MenuState, SettingsState, IntroState, EndScreen, EndingState, CreditsState,
                     CharacterSelectState, GraphicsSettingsState)
from .systems.audio import AudioManager
from .systems.events import load_events
from .systems.items import ItemDatabase


class Game:
    def __init__(self):
        self.cfg = load_config()
        self.save = SaveSystem()
        settings = self.save.data["settings"]
        self.data = SimpleNamespace(items=ItemDatabase.from_file(), enemies=load_enemy_defs(), events=load_events())
        self.characters = char_logic.load_characters(self.data.items)
        self.selected_char = char_logic.DEFAULT_ID
        self.steam = Steam()
        self.gfx = sanitize_gfx(settings.get("graphics"))   # настройки теней, света и смены дня и ночи
        self.lighting = Lighting()
        self.quality = AdaptiveQuality(FPS)   # подстраивает качество эффектов под скорость игры
        i18n.set_language(i18n.sanitize_language(settings.get("language")))   # по умолчанию английский
        self.display = Display(self.cfg["window_scale"], self.cfg["fullscreen"], self.cfg.get("gpu_present", True))
        self.display.fill_mode = settings.get("fill", "blur")
        self.sprites = SpriteBook(list(self.data.items.items.values()), self.characters)
        from .entities.projectile import sprites_ref
        sprites_ref.book = self.sprites
        self.audio = AudioManager(settings.get("volume", self.cfg["master_volume"]))
        self.effects = Effects(self.cfg["max_particles"], settings.get("screen_shake", True))
        self.vignette = make_vignette((GAME_W, GAME_H))
        self.clock = pygame.time.Clock()
        self.running = True
        self.show_fps = bool(settings.get("show_fps", False))
        self.audio.music.play("menu")
        self.state = MenuState(self)
        self._logged_state = None
        gamelog.log(f"game started: language={settings.get('language')}, characters={len(self.characters)}, "
                    f"unlocked={len(self.unlocked_chars())}")

    # --- переходы между состояниями ---
    def go_menu(self):
        self.audio.update_glitch(False, 0)
        self.audio.music.play("menu")
        self.effects.particles.clear()
        self.state = MenuState(self)

    def go_settings(self):
        self.state = SettingsState(self)

    def go_bestiary(self):
        self.state = BestiaryState(self)

    def set_language(self, language):
        """Сменить язык интерфейса (en/ru) и запомнить выбор."""
        language = i18n.sanitize_language(language)
        i18n.set_language(language)
        text_ui.clear_caches()
        self.save.data["settings"]["language"] = language
        self.save.write()

    def record_defeat(self, kind):
        """Запомнить, что игрок победил моба/босса этого вида: запись появится в бестиарии."""
        seen = self.save.data.setdefault("defeated", [])
        if kind not in seen:
            seen.append(kind)
            self.save.write()

    def go_graphics(self, back_state=None):
        """Экран настроек графики; back_state — куда вернуться (например, на паузу)."""
        self.state = GraphicsSettingsState(self, back_state)

    def save_graphics(self):
        self.save.data["settings"]["graphics"] = dict(self.gfx)
        self.save.write()

    def unlocked_chars(self):
        return char_logic.unlocked_ids(self.characters, self.save.data, self.cfg.get("unlock_all_characters", False))

    def new_game(self):
        """«Новая игра»: сначала выбор персонажа."""
        self.state = CharacterSelectState(self)

    def begin_run(self, char_id):
        if char_id not in self.unlocked_chars():
            return
        self.selected_char = char_id
        gamelog.log(f"new game: character {char_id}")
        self.save.data["current_run"] = None
        self.effects.flash_t = 0
        if self.save.data["runs"] == 0:
            self.audio.music.stop()  # вступление идёт без музыки
            self.state = IntroState(self)
        else:
            self.start_new_run()

    def start_new_run(self):
        self.effects.flash_t = 0
        self.effects.particles.clear()
        self.state = PlayState(self)

    def continue_run(self):
        snap = self.save.data.get("current_run")
        try:
            self.state = PlayState(self, snap)
        except (KeyError, ValueError, TypeError):  # повреждённый снимок забега
            self.save.data["current_run"] = None
            self.save.write()
            self.start_new_run()

    def go_death(self, play):
        self.audio.update_glitch(False, 0)
        self.audio.music.play("menu")
        if play.zone.get("arena"):  # поражение от The Shine — плохая концовка
            self.go_ending(play, "bad")
            return
        self.state = EndScreen(self, play, False)

    def go_ending(self, play, kind):
        self.audio.update_glitch(False, 0)
        self.audio.music.play("menu")
        self.steam.unlock("ENDING_" + kind.upper())
        endings = self.save.data["endings"]
        if not play.cheated and kind not in endings:
            endings.append(kind)
            self.save.write()
        self.state = EndingState(self, play, kind)

    def go_credits(self):
        self.audio.music.play("menu")
        self.state = CreditsState(self)

    def go_victory(self, play):
        self.audio.update_glitch(False, 0)
        self.audio.music.play("menu")
        self.state = EndScreen(self, play, True)

    def quit(self):
        self.running = False

    @staticmethod
    def _combo(event, *second_keys):
        """F4 + клавиша (в любом порядке нажатия). F4 + 1 — счётчик FPS, F4 + T — тест-меню, F4 + 3 — консоль."""
        keys = pygame.key.get_pressed()
        if event.key == pygame.K_F4:
            return any(keys[k] for k in second_keys)
        return event.key in second_keys and keys[pygame.K_F4]

    # --- цикл ---
    def run(self):
        while self.running:
            raw_dt = self.clock.tick(FPS) / 1000.0
            dt = min(raw_dt, MAX_DT)
            self.quality.update(raw_dt)
            self.lighting.quality = self.quality.effective(self.gfx.get("effects_quality", "auto"))
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    self.running = False
                elif event.type == pygame.WINDOWFOCUSLOST:
                    handler = getattr(self.state, "on_focus_lost", None)
                    if handler:
                        handler()
                elif event.type == pygame.KEYDOWN and event.key == pygame.K_F11:
                    self.display.toggle_fullscreen()
                elif event.type == pygame.KEYDOWN and self._combo(event, pygame.K_t):
                    if isinstance(self.state, PlayState):  # тест-меню доступно только в игре
                        self.state.toggle_debug()
                elif event.type == pygame.KEYDOWN and self._combo(event, pygame.K_3, pygame.K_KP3):
                    if isinstance(self.state, PlayState):  # консоль разработчика — только в забеге
                        self.state.toggle_console()
                elif event.type == pygame.KEYDOWN and self._combo(event, pygame.K_2, pygame.K_KP2):
                    if isinstance(self.state, PlayState):  # статистика персонажа — только в игре
                        self.state.toggle_stats()
                elif event.type == pygame.KEYDOWN and self._combo(event, pygame.K_1, pygame.K_KP1):
                    self.show_fps = not self.show_fps
                    self.save.data["settings"]["show_fps"] = self.show_fps
                else:
                    if event.type in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP, pygame.MOUSEMOTION):
                        event.pos_game = self.display.to_game(event.pos)
                    self.state.handle_event(event)
            if type(self.state) is not self._logged_state:   # смена экрана — в журнал
                self._logged_state = type(self.state)
                gamelog.log(f"screen: {self._logged_state.__name__}")
            self.steam.update()
            self.state.update(dt)
            self.state.draw(self.display.surface)
            if self.show_fps:
                draw_text(self.display.surface, f"FPS {self.clock.get_fps():.0f}", (GAME_W - 6, 4), "gold", 9, "topright")
            self.display.present()
        self.save.write()
