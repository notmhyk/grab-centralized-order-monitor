import ctypes
import logging
import os
import threading
import time
from pathlib import Path
from typing import Optional

logger = logging.getLogger("GrabMonitor1B.AudioPlayer")

class AudioPlayer:
    def __init__(self, audio_file: Optional[Path] = None):
        if audio_file is None:
            base_dir = Path(__file__).resolve().parent.parent
            audio_file = base_dir / "ringtone" / "Grab_Ringtone_3s.mp3"
            if not audio_file.exists():
                audio_file = base_dir / "static" / "ringtone" / "Grab_Ringtone_3s.mp3"
        self.audio_file = audio_file
        self.enabled = True
        self._state_lock = threading.Lock()
        self._play_event = threading.Event()
        self._is_playing = False
        self._play_started_at = 0.0
        self._replay_requested = False

        self._worker_thread = threading.Thread(
            target=self._audio_worker_loop,
            daemon=True,
            name="GrabRingtoneWorker1B"
        )
        self._worker_thread.start()

    def play_ringtone(self, duration_seconds: Optional[float] = None):
        """
        Triggers full ringtone playback asynchronously on a dedicated STA thread.
        Never cuts off an already-playing ringtone; if another order arrives mid-ring,
        queues a clean follow-up ring after the current one completes.
        """
        if not self.enabled:
            return
        if not self.audio_file.exists():
            logger.warning(f"Ringtone audio file not found at: {self.audio_file}")
            return

        with self._state_lock:
            if self._is_playing:
                # If already past 1.2s of the current ringtone, queue one follow-up play
                if (time.monotonic() - self._play_started_at) > 1.2:
                    self._replay_requested = True
                return
            self._play_event.set()

    def _audio_worker_loop(self):
        # Initialize Single-Threaded Apartment (STA) required by Windows MCI DirectShow (mpegvideo)
        try:
            ctypes.windll.ole32.CoInitializeEx(None, 2)
        except Exception:
            pass

        alias = "grab_order_ringtone_1b"
        file_str = os.path.abspath(str(self.audio_file))
        buf = ctypes.create_unicode_buffer(256)
        device_opened = False

        def ensure_open() -> bool:
            nonlocal device_opened
            if device_opened:
                return True
            rc = ctypes.windll.winmm.mciSendStringW(
                f'open "{file_str}" type mpegvideo alias {alias}', buf, 256, None
            )
            if rc == 0:
                device_opened = True
                return True
            # Retry after closing any stale alias
            ctypes.windll.winmm.mciSendStringW(f"close {alias}", None, 0, None)
            rc = ctypes.windll.winmm.mciSendStringW(
                f'open "{file_str}" type mpegvideo alias {alias}', buf, 256, None
            )
            device_opened = (rc == 0)
            return device_opened

        while True:
            self._play_event.wait()
            self._play_event.clear()

            while True:
                if not self.enabled:
                    with self._state_lock:
                        self._is_playing = False
                        self._replay_requested = False
                    break

                with self._state_lock:
                    self._is_playing = True
                    self._play_started_at = time.monotonic()

                try:
                    if ensure_open():
                        # Play the ENTIRE ringtone from 0 to end with 'wait'
                        # ('wait' runs an internal Win32 message loop inside winmm.dll so playback never stalls or cuts early)
                        rc = ctypes.windll.winmm.mciSendStringW(
                            f"play {alias} from 0 wait", buf, 256, None
                        )
                        if rc != 0:
                            device_opened = False
                            if ensure_open():
                                ctypes.windll.winmm.mciSendStringW(
                                    f"play {alias} from 0 wait", buf, 256, None
                                )
                except Exception as e:
                    logger.debug(f"Audio playback notice: {e}")
                    device_opened = False

                with self._state_lock:
                    if self._replay_requested and self.enabled:
                        self._replay_requested = False
                        continue
                    self._is_playing = False
                    break

default_audio_player = AudioPlayer()

