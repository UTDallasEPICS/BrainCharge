from pathlib import Path
import json
import os
import platform
from tempfile import TemporaryDirectory
import shutil
import asyncio

from ConversationModules.LLM.module import LLMModule
from app.orchestrator import Orchestrator
from app.webapp import WebAppEvents
from ioModules.audio import AudioService
from ioModules.vision import VisionService

def main() -> None:
    """
        Composition root to init & pass components required data and configurations
    """
    system = platform.system()

    config = Path("userConfig.json")
    if not config.is_file():
        shutil.copy2(Path(f"./app/defaultConfigs/{system.lower()}.json"), config)
        print(f"[MAIN] Config not found: Creating default config for {system}")


    with config.open("r", encoding="utf-8") as file:
        config = json.load(file)

    audio_config = config.get("audio", {})
    vision_config = config.get("vision", {})
    webapp_config = config.get("webapp", {})

    language = config.get("language", "en")
    language_dir = Path("languageFiles") / language
    with (language_dir / "config.json").open("r", encoding="utf-8") as file:
        language_phrases = json.load(file)
    piper_model_path:Path = next(language_dir.glob("*.onnx"))
    vosk_model_path:Path = next(language_dir.glob("vosk*"))

    # TODO: Move CV models from "NanoCodebase\ioModules\vision\facial_recognition\models"
    #       to "NanoCodebase\visionFiles" and change "opencv_models_path" below to use "visionFiles" path
    # opencv_models_path:Path = Path("visionFiles")
    opencv_models_path:Path = Path("ioModules", "vision", "facial_recognition", "models")

    temp_parent = (
        "/dev/shm"
        if system == "Linux" and os.path.isdir("/dev/shm")
        else None
    )

    with TemporaryDirectory(
        prefix="companion_robot_",
        dir=temp_parent,
    ) as temporary_directory:
        audio = AudioService(
            config=audio_config,
            temp_directory=Path(temporary_directory),
            vosk_model_path=vosk_model_path,
            piper_model_path=piper_model_path,
        )

        vision = VisionService(
            config=vision_config,
            system=system,
            opencv_models_path=opencv_models_path,
            test_mode=False,
        )

        webapp = WebAppEvents(
            url=webapp_config.get("url"),
            token=webapp_config.get("token"),
        )

        conversation = LLMModule(
            language=language,
        )
        conversation.startup()

        orchestrator = Orchestrator(
            language=language_phrases,
            audio_service=audio,
            vision_service=vision,
            webapp_service=webapp,
            conversation_service=conversation,
        )

        asyncio.run(orchestrator.startup())

    # temp_parent = (
    #     "/dev/shm"
    #     if system == "Linux" and os.path.isdir("/dev/shm")
    #     else gettempdir()
    # )
    #
    # audio = AudioService(
    #     config=audio_config,
    #     temp_directory={
    #         "name": "companion_robot_temp",
    #         "parent": temp_parent
    #     },
    #     vosk_model_path=vosk_model_path,
    #     piper_model_path=piper_model_path,
    # )
    # vision = VisionService(
    #     config=vision_config,
    #     opencv_models_path=opencv_models_path,
    #     test_mode=False,
    # )
    #
    #     orchestrator = Orchestrator(
    #         language=language_phrases,
    #         audio_service=audio,
    #         vision_service=vision,
    #     )
    #
    #     orchestrator.startup()

if __name__ == "__main__":
    main()
