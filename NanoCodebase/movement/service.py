"""Background worker that turns fresh vision positions into motor commands."""

import math
import threading
from typing import Callable


Position = tuple[float, float, float]
PositionProvider = Callable[[float], Position | None]


class MovementService:
    """Run the movement controller independently from vision and audio work."""

    def __init__(
        self,
        position_provider: PositionProvider,
        max_position_age_seconds: float = 0.5,
        poll_interval_seconds: float = 0.05,
        controller=None,
    ) -> None:
        if not math.isfinite(max_position_age_seconds) or max_position_age_seconds < 0:
            raise ValueError("Maximum position age must be finite and non-negative")
        if not math.isfinite(poll_interval_seconds) or poll_interval_seconds <= 0:
            raise ValueError("Movement poll interval must be finite and positive")

        self._position_provider = position_provider
        self._max_position_age_seconds = max_position_age_seconds
        self._poll_interval_seconds = poll_interval_seconds
        self._controller = controller
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return

        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run,
            name="MovementWorker",
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join()

    def _run(self) -> None:
        controller = self._controller
        if controller is None:
            from . import movement as controller

        was_moving = False
        try:
            while not self._stop_event.is_set():
                position = self._position_provider(self._max_position_age_seconds)
                if position is None:
                    if was_moving:
                        controller.stop()
                        was_moving = False
                else:
                    controller.move_toward_user(*position)
                    was_moving = True

                self._stop_event.wait(self._poll_interval_seconds)
        finally:
            controller.shutdown()
