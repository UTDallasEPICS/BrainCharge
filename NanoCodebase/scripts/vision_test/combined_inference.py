from pathlib import Path
import json
import platform

from ioModules.vision.service import VisionService

project_root = Path(__file__).resolve().parents[2]
models_path = project_root / "ioModules" / "vision" / "facial_recognition" / "models"
config_path = project_root / "app" / "defaultConfigs" / "linux.json"
with config_path.open("r", encoding="utf-8") as file:
    config = json.load(file)

vision_service = VisionService(platform.system(), config.get("vision"), models_path, True)
vision_service.start_capture()

distances = []
for i in range(100):
    vision_service.capture_frame(emotion_inference = True, movement_inference = True, user = "Test")
    inference = vision_service.get_movement_inference()
    distances.append(inference)
    print(f"({inference[0]} m, {inference[1]} m, {inference[2]} m)")

print(
    f"Average distance: ({sum([distances[i][0] for i in range(len(distances))]) / len(distances)} m, "
    f"{sum([distances[i][1] for i in range(len(distances))]) / len(distances)} m, "
    f"{sum([distances[i][2] for i in range(len(distances))]) / len(distances)} m)"
)

vision_service.stop_capture()