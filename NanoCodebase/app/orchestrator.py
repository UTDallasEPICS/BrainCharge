"""
Application coordinator.

The orchestrator owns the application's state machine and coordinates
communication between independent services.

It should contain as little implementation logic as possible.
Services perform work while the orchestrator decides when that work should occur.
"""

# Python imports
from asyncio import wrap_future
from concurrent.futures import Future
from contextlib import ExitStack
from time import monotonic
from threading import Thread
from dataclasses import dataclass
from queue import Queue, ShutDown, Empty
from enum import Enum, auto
from typing import Any, final, Awaitable
from abc import ABC, abstractmethod

# Component imports
from ConversationModules.LLM.module import LLMModule
from ioModules.audio import AudioService
from ioModules.vision import VisionService
# from conversationModules.llm.module import LLMModule
from app.webapp import WebAppEvents, RobotState, Expression
from app.emotion_map import emotion_to_expression


class State(Enum):
    EXIT = auto()
    SLEEPING = auto()
    ACTIVE = auto()

#region Worker implementations
#TODO: Move this into its own file, or require services to define there own worker which we just grab
@dataclass(frozen=True, slots=True)
class Message:
    """Message structure used to send messages to & from worker threads back to main orchestration"""
    type: str           # Defines what this message is
    payload:Any = None  # Data associated with it

class Worker(ABC):
    """
    Worker base class to encapsulate services
    """
    def __init__(self, service: Any, event_queue: Queue[Message]):
        """
        Worker class to encapsulate given service for multithreading & communication with the orchestrator
        Args:
            service: Service to be wrapped
            event_queue: Message queue for communication from the worker thread to orchestrator
        """
        self._service = service
        self._event_queue = event_queue         # Worker -> Main thread
        self.command_queue = Queue[Message]()   # Main thread -> Worker

        self._thread = Thread(target=self._run)
        self._thread.start()

    @abstractmethod
    def _run(self):
        """Represents the threaded running logic for the worker"""
        ...

    def enable(self) -> None:
        """Activates the worker"""
        self.command_queue.put(Message("ENABLE"))

    def disable(self) -> None:
        """Warm shutdown: Release temporary resources while preserving initialized services for a fast restart."""
        self.command_queue.put(Message("DISABLE"))

    @final  # Sealing this as you should implement the cleanup using the que message
    def cleanup(self) -> None:
        """Cold shutdown - Terminate the worker and release all resources.
        Notes:
            Restarting requires creating a new worker instance.
        """
        self.command_queue.shutdown(immediate=True)
        self._thread.join(10)
        if self._thread.is_alive():
            raise TimeoutError(f"{type(self).__name__} failed to terminate")

class VisionWorker(Worker):
    """
        Worker setup as an internal loop to manage the CV timings.
        Reason internal loop was done is because this is essentially a background task. While we care when it runs we don't
        specifically need
    """
    def __init__(self, service: VisionService, event_queue: Queue[Message],
                 frames_per_second:float = 5) -> None:
        self._service = service
        self.frames_per_second = frames_per_second
        super().__init__(service, event_queue)

    def set_interval(self, new_fps: float):
        """Changes the capture rate for the vision service"""
        self.command_queue.put(Message("SET INTERVAL", new_fps))

    def get_last_inference(self):
        """Changes the capture rate for the vision service"""
        self.command_queue.put(Message("GET"))

    def _run(self):
        enabled = False
        next_frame = monotonic()    # https://salivity.github.io/python/article/python-time-time-vs-monotonic-vs-perf-counter
        interval = 1 / self.frames_per_second

        while True:
            # Get command from orcastrator
            try:
                if enabled:
                    # Wait until next frame OR a command arrives
                    timeout = max(0, next_frame - monotonic())
                    command = self.command_queue.get(timeout=timeout)
                else:
                    # Blocks until a command arrives
                    command = self.command_queue.get()
            except Empty:
                # If we get empty, that means timeout has occurred & we need to capture a new frame
                self._service.capture_frame(emotion_inference = True, movement_inference = True, user = "Test")
                self._event_queue.put(Message("EMOTION", self._service.get_emotion_inference()))
                self._event_queue.put(Message("DISTANCE", self._service.get_movement_inference()))

                next_frame = max(next_frame + interval, monotonic())
                continue
            except ShutDown:
                self._service.stop_capture()
                break

            # Processing command
            match command.type:
                case "ENABLE":
                    if not enabled:
                        self._service.start_capture()
                        enabled = True
                        next_frame = monotonic()

                case "DISABLE":
                    if enabled:
                        self._service.stop_capture()
                        enabled = False

                case "SET INTERVAL":
                    fps = float(command.payload)

                    if fps <= 0:
                        raise ValueError("FPS must be greater than zero")

                    self.frames_per_second = fps
                    interval = 1 / fps

                    if enabled:
                        next_frame = monotonic() + interval

class AudioWorker(Worker):
    def __init__(self, service: AudioService, event_queue: Queue[Message]) -> None:
        self._audio_service = service
        super().__init__(service, event_queue)

    def listen(self) -> None:
        """
        Listens for 1 iteration
        Returns:
            "TRANSCRIPT" event
        """
        self.command_queue.put(Message("LISTEN"))

        # self.command_queue.put(Message("LISTEN"))

    def speak(self, sentence:str) -> Awaitable[None]:
        """
        Speaks input in respective language
        Args:
            sentence: String to be spoken

        Returns:
            "SPEECH_FINISHED" Event
        """
        finished = Future[None]()
        self.command_queue.put(Message("SPEAK", (sentence, finished)))
        return wrap_future(finished)

        # self.command_queue.put(Message("SPEAK", sentence))

    def _run(self):
        while True:
            try:
                command = self.command_queue.get()
            except ShutDown:
                # TODO add audio service shutdown
                break

            match command.type:
                case "LISTEN":
                    transcript = self._audio_service.listen()
                    self._event_queue.put(Message("TRANSCRIPT", transcript))

                case "SPEAK":
                    sentence, future = command.payload
                    self._audio_service.speak(sentence)
                    future.set_result(None)
                    # self._event_queue.put(Message("SPEECH_FINISHED"))

            # # Get command from orcastrator
            # try:
            #     if enabled:
            #         command = self.command_queue.get_nowait()  # Polls to see if there's a command ready
            #         # We don't need to use the same implementation as Vision worker as audio service will block the thread as it waits for IO
            #     else:
            #         command = self.command_queue.get()         # Wait until command
            # except Empty:
            #     command = None  #Get_nowait throws empty exception if it doesnt find anything
            # except ShutDown:
            #     # Cleanup audio
            #     break
            #
            # # Processing command
            # if command is not None:
            #     match command.type:
            #         case "ENABLE":
            #             enabled = True
            #         case "DISABLE":
            #             enabled = False
            #         case "SPEAK":
            #             # TODO Fix blocking audio service
            #             # Theres a problem that since .listen() blocks, after getting and sending the transcript down
            #             # it will start another one, this is a problem with wake & shutdown words as it cant be interrupted
            #             self._audio_service.speak(command.payload)
            #     continue
            #
            # # Main audio loop
            # if enabled:
            #     try:
            #         transcript = self._audio_service.listen()
            #         if transcript.strip() != "[BLANK_AUDIO]":
            #             self._event_queue.put(Message("TRANSCRIPT", transcript.casefold() ))
            #
            #     except Exception as exc:
            #         self._event_queue.put(Message("ERR", exc))
            #         break

class WebappWorker(Worker):
    def __init__(self, service:WebAppEvents, event_queue: Queue[Message], resync_interval:int = 30) -> None:
        self._sync_interval = resync_interval
        super().__init__(service, event_queue)

    def set_state(self, new_state:State) -> None:
        webapp_state = {
            State.ACTIVE: RobotState.ACTIVE,
            State.SLEEPING: RobotState.SLEEPING,
        }.get(new_state)

        if webapp_state is not None:
            self.command_queue.put(Message("SEND_STATE", webapp_state))

        # self.command_queue.put(Message("SEND_STATE", new_state))

    def change_expression(self, new_expression):
        self.command_queue.put(Message("SEND_EXPRESSION", new_expression))

    def _run(self) -> None:

        while True:
            # Get command from orcastrator
            try:
                command = self.command_queue.get(timeout=self._sync_interval)
            except Empty:
                # resync in case of disconnect
                continue
            except ShutDown:
                # Cleanup
                break

            # Processing command
            match command.type:
                case "SEND_STATE":
                    self._service.send_state(command.payload)
                case "SEND_EXPRESSION":
                    self._service.send_state(command.payload)

            # while True:
            #     try:
            #         item = self._queue.get(timeout=RESYNC_INTERVAL_S)
            #     except queue.Empty:
            #         self._resync()
            #         continue
            #     if item is None:
            #         return
            #     self._post(item)

class ConversationWorker(Worker):
    def __init__(self, service:LLMModule, event_queue: Queue[Message]) -> None:
        super().__init__(service, event_queue)

    def generate(self, text:str) -> None:
        self.command_queue.put(Message("GENERATE", text))

    def _run(self) -> None:
        while True:
            try:
                command = self.command_queue.get()
            except ShutDown:
                self._service.shutdown()
                break

            match command.type:
                case "GENERATE":
                    reply = self._service.generate(command.payload)
                    self._event_queue.put(Message("REPLY", reply))

# endregion

# Python multi-threading: https://www.geeksforgeeks.org/python/python-communicating-between-threads-set-1/
class Orchestrator:
    """Coordinate services and state transitions.

    The orchestrator owns the robot's state machine and determines when
    services should perform work. Business logic should remain within the
    individual services.
    """

    def __init__(
        self,
        language: dict[str, Any],
        audio_service: AudioService,
        vision_service: VisionService,
        webapp_service: WebAppEvents,
        conversation_service:LLMModule,
    ) -> None:
        # self.state = State.SLEEPING
        self.state = None
        #self._state_after_speech = None
        self.language = language
        self.wakeWords = {
            word.strip(" .,!?").casefold()
            for word in language["wake_word"]
        }

        self.sleepWords = {
            word.strip().casefold()
            for word in language["sleep_word"]
        }
        # self.llm = LLMModule()
        # self.audio_service = audio_service
        # self.vision_service = vision_service

        self.event_queue = Queue[Message]()
        self.vision_worker = VisionWorker(service=vision_service, event_queue=self.event_queue,
            frames_per_second=5
        )

        self.audio_worker = AudioWorker(service=audio_service, event_queue=self.event_queue)

        self.webapp_worker = WebappWorker(event_queue=self.event_queue, service=webapp_service,
            resync_interval=30,
        )

        self.conversation_worker = ConversationWorker(event_queue=self.event_queue, service=conversation_service,)

    async def startup(self):
        """Starts the runtime loop for the orchestrator"""
        self.change_state(State.SLEEPING)

        try:
            while self.state != State.EXIT:
                event = self.event_queue.get()

                match (self.state, event.type):
                    case (_, "ERR"):
                        print(f"Worker failure: {event.payload}")
                        self.change_state(State.EXIT)
                        return

                    # region Sleep
                    case (State.SLEEPING, "TRANSCRIPT"):
                        # print(event.payload.strip().casefold(), self.wakeWords)
                        if event.payload.strip(" .,!?").casefold() in self.wakeWords:
                            # Speak greeting (which will trigger speach finished and then trigger state change)
                            # self._state_after_speech = State.ACTIVE
                            await self.audio_worker.speak(self.language["greeting"])
                            self.change_state(State.ACTIVE)
                        else:
                            self.audio_worker.listen()
                    # case (State.SLEEPING, "SPEECH_FINISHED"):
                    #     self.change_state(State.ACTIVE)
                    case(State.SLEEPING, "EMOTION"):
                        # TODO Instead of discarding the event, make sure the vision worker is properly finished &
                        #  closed so that this isn't an event that can be passed
                        pass
                    # endregion

                    # region Active
                    case (State.ACTIVE, "TRANSCRIPT"):
                        userSpeach = event.payload.strip(" .,!?").casefold()
                        print(userSpeach)
                        if userSpeach in self.sleepWords:
                            # Speak greeting (which will trigger speach finished and then trigger state change)
                            # self._state_after_speech = State.SLEEPING
                            # self.audio_worker.speak(self.language["shutdown"])

                            await self.audio_worker.speak(self.language["shutdown"])
                            self.change_state(State.SLEEPING)
                        elif userSpeach == "[blank_audio]":
                            await self.audio_worker.speak(self.language["empty_response"])
                        else:
                            # TODO: Process transcript with conversation service
                            self.conversation_worker.generate(event.payload)
                            # await self.audio_worker.speak("Placeholder speach") # TODO: Change to speak conversation output
                            # self.audio_worker.listen()

                    case (State.ACTIVE, "REPLY"):
                        await self.audio_worker.speak(event.payload)
                        self.audio_worker.listen()

                    # case (State.ACTIVE, "SPEECH_FINISHED"):
                    #     self.audio_worker.listen()

                    case (State.ACTIVE, "EMOTION"):
                        predictions = event.payload
                        if predictions:
                            top = predictions[0]
                            expression = emotion_to_expression(top["emotion"], top["confidence"])
                            if expression is not None:
                                self.webapp_worker.change_expression(expression)

                        # TODO: Forward emotion to conversation worker

                    case (State.ACTIVE, "DISTANCE"):
                        # TODO: Forward distance to movement worker
                        pass

                    # endregion

                    # case (_, "SPEECH_FINISHED"):
                    #     # This feels dirty. Not 100% sure why but my gut tells me this couples the entire workflow to audio
                    #     next_state = self._state_after_speech
                    #     self._state_after_speech = None
                    #
                    #     if next_state is None:
                    #         self.audio_worker.listen()
                    #     else:
                    #         self.change_state(next_state)

                    case _:  # Unhandled events
                        raise RuntimeError(f"Unexpected message\n{self.state} | {event.type}: {event.payload}")
        finally:
            with ExitStack() as cleanup:
                cleanup.callback(self.webapp_worker.cleanup)
                cleanup.callback(self.conversation_worker.cleanup)
                cleanup.callback(self.vision_worker.cleanup)
                cleanup.callback(self.audio_worker.cleanup)
            # if event.type == "ERR":
            #     print(f"Worker failure: {event.payload}")
            #     self.change_state(State.EXIT)
            #     return
            #
            # # Ugly af switch statements go
            # match self.state:
            #     case State.SLEEPING:
            #         match event.type:
            #             case "TRANSCRIPT":
            #                 if event.payload == self.wakeWord:
            #                     # Already queues the greeting in your implementation.
            #                     self.audio_worker.speak(self.language["greeting"])
            #                 else:
            #                     self.audio_worker.listen()
            #
            #             case "SPEECH_FINISHED":
            #                 self.change_state(State.ACTIVE)
            #
            #     case State.ACTIVE:
            #         match event.type:
            #             case "TRANSCRIPT":
            #                 # Pass transcript to LLM
            #                 pass
            #             case "EMOTION":
            #                 # Forward emotion to relevant services
            #                 pass


    def change_state(self, new_state: State)-> bool:
        """Changes the currently active state
        Args:
            new_state (State): State to change to
        Returns:
            bool: True if the state was changed, False otherwise
        """

        if self.state == new_state: # Throw away changes to state we are already in
            return False

        self.state = new_state

        match new_state:
            case State.ACTIVE:
                print("[Orchestrator] Entering ACTIVE state")
                self.vision_worker.enable()
                self.audio_worker.listen()
            case State.SLEEPING:
                print("[Orchestrator] Entering SLEEPING state")
                self.vision_worker.disable()
                self.conversation_worker.disable()
                print("[Orchestrator-Sleep] Awaiting wake word...")
                self.audio_worker.listen()

        self.webapp_worker.set_state(new_state)
        return False

        if self.vision_thread is not None and self.vision_thread.is_alive():
            self.vision_thread.join()
