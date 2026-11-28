"""THE SHINE — точка входа. Запуск: python main.py"""
import sys
import traceback
from pathlib import Path

try:
    import pygame
except ImportError:
    print("Не найден pygame. Установите: python -m pip install -r requirements.txt")
    sys.exit(1)


def main():
    if sys.platform == "win32":  # отдельный идентификатор приложения: в панели задач будет иконка игры
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("FreeDomStudio.TheShine")
        except (AttributeError, OSError):
            pass
    from game import gamelog
    gamelog.start()               # saves/log.txt — журнал игры
    gamelog.install_excepthook()
    pygame.mixer.pre_init(44100, -16, 2, 512)
    pygame.init()
    from game.app_icon import apply_icon
    apply_icon()
    try:
        from game.game import Game
        Game().run()
    except (pygame.error, OSError, ValueError, KeyError) as exc:
        gamelog.error(f"fatal error: {exc}", exc)
        from game.settings import SAVE_DIR
        log = SAVE_DIR / "crash.log"
        try:
            log.parent.mkdir(exist_ok=True)
            log.write_text(traceback.format_exc(), encoding="utf-8")
        except OSError:
            pass
        print(f"Ошибка: {exc}\nПодробности: {log}")
        sys.exit(1)
    except Exception as exc:  # noqa: BLE001 — любая другая ошибка тоже должна попасть в журнал
        gamelog.error(f"unhandled error: {exc}", exc)
        raise
    finally:
        gamelog.log("game exit")
        gamelog.close()
        pygame.quit()


if __name__ == "__main__":
    main()
