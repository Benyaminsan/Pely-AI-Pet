# Interactive AI Pet Food Vision Prototype

A software prototype for an interactive robotic pet smart toy. Validates the **Computer Vision + Food Card Recognition + Pet Behavior + 60 FPS Animated Eye System + English TTS Voice Response** pipeline using a standard laptop webcam.

The ESP32-S3-N16R8 firmware entry point is now available in [main/main.cpp](main/main.cpp).
See the [ESP-IDF setup and task architecture](main/README.md) for GPIO/model configuration,
FreeRTOS task placement, offline storage, and firmware build instructions. The sections below
describe the original laptop Python prototype.

## ESP32-S3 migration status

Firmware vision uses a FOMO heatmap model through ESP-DL; it does not load
object-detection framework weights. Train/export using the generated card artwork with `scripts/train_model.py`
and `scripts/quantize_fomo.py`. OV5640, WS2812, and touch GPIOs still need values
from the actual board wiring. The MP3 cache remains Python prototype data until a
firmware decoder/output driver and audio hardware configuration are added.

---
test 


## 🌟 Key Features

1. **2D Animated Eye System (60 FPS)**:
   - Built with Pygame for smooth, decoupled 60 FPS rendering.
   - Expressions: `IDLE`, `HAPPY`, `HUNGRY`, `SAD`, `LONELY`, `SURPRISED`, `SLEEPY`, `CONFUSED`.
   - Natural randomized blinking (2.5s–6.0s), saccades (looking around), and cheering bounce.
   - Priority queue: temporary events (`CORRECT_FOOD`, `WRONG_FOOD`, `FOOD_DETECTED`) override persistent states and return seamlessly.
2. **Vision & Food Card Recognition**:
   - OpenCV threaded frame capture with horizontal mirror for natural interaction.
   - OpenCV template/color fallback for desktop preview; no learned detector.
   - Temporal detection stabilization: requires 5 consecutive frames above 70% confidence to confirm a food card.
   - Safe offline fallback with simulation support.
3. **Pet Emotional State Machine**:
   - Emotional moods: `HUNGRY`, `HAPPY`, `SAD`, `LONELY`, `SLEEPY`.
   - Numerical metrics: Hunger (0-100), Happiness (0-100), Energy (0-100).
   - Food request engine with natural English speech prompts.
4. **Offline English Text-To-Speech (TTS)**:
   - Thread-safe, non-blocking audio queue using Windows SAPI5 (`pyttsx3`).
   - Dialogue is strictly in child-friendly, warm English.
   - Interaction cooldown (3.0s) prevents repeated stuttering speech.

---

## 📁 Project Architecture

```text
Pely/
├── app/
│   ├── config.py                 # Central dataclass configuration & .env loader
│   ├── main.py                   # 60 FPS application coordinator
│   │
│   ├── vision/
│   │   ├── camera.py             # Threaded webcam capture & offline test pattern
│   │   ├── detector.py           # OpenCV template/color detector
│   │   └── stabilizer.py         # Consecutive frame temporal confirmation
│   │
│   ├── pet/
│   │   ├── state.py              # PetState machine & emotional metrics
│   │   ├── food_request.py       # FoodItem catalog & desire generator
│   │   └── behavior.py           # Food matching, cooldowns & English phrases
│   │
│   ├── eyes/
│   │   ├── states.py             # EyeState persistent emotions
│   │   ├── events.py             # EyeEvent priority & durations
│   │   ├── animations.py         # Easing functions, blink curves & vector math
│   │   └── renderer.py           # Independent 60 FPS vector eye & mouth renderer
│   │
│   ├── audio/
│   │   └── tts.py                # Asynchronous queue-based SAPI5 English TTS
│   ├── sensors/
│   │   └── touch.py              # TTP223 touch input via Arduino/ESP32 USB serial
│   │
│   └── ui/
│       └── dashboard.py          # Unified composite UI layout
│
├── data/
│   ├── food_catalog.json         # 10 food-card classes
│   ├── sample_cards/             # Phone-ready graphical cards (PNG)
│   └── foods/                    # Training dataset images
│
├── models/
│   └── README.md                 # FOMO training and ESP-DL export artifacts
│
├── scripts/
│   ├── generate_sample_cards.py  # Generates phone cards & synthetic dataset
│   ├── capture_dataset.py        # Live webcam dataset collection utility
│   ├── train_model.py            # FOMO heatmap training script
│   ├── quantize_fomo.py          # ESP-DL INT8 conversion and header generation
│   └── test_camera.py            # Quick webcam diagnostic script
│
├── tests/                        # Automated unit test suite
├── requirements.txt
├── .env.example
└── README.md
```

---

## 🚀 Quick Start Guide

### 1. Install Dependencies
```powershell
pip install -r requirements.txt
```

### 2. Generate Smartphone Food Cards
Generate high-resolution graphical food cards ready to be opened on your smartphone screen:
```powershell
python scripts/generate_sample_cards.py
```
This generates 10 PNG cards in `data/sample_cards/`:
- `rice_egg.png` (Rice & Egg)
- `fried_chicken.png` (Fried Chicken)
- `noodles.png` (Noodles)
- `apple.png` (Apple)
- `milk.png` (Milk)
- `pizza.png`, `orange_juice.png`, `banana.png`, `sushi.png`, `chocolate_cake.png`

Transfer or open any of these images on your smartphone!

### 3. Verify Webcam Access
```powershell
python scripts/test_camera.py
```

### 4. Connect an Optional TTP223 Touch Sensor

Connect the TTP223 `OUT` pin to a digital input on an Arduino or ESP32, and connect
the sensor's power and ground to the microcontroller using its supported voltage.
Connect the microcontroller to the computer over USB. The microcontroller firmware
should send one line containing `TOUCH` on each new touch, at 9600 baud. For example,
an Arduino sketch can detect a touch transition like this:

```cpp
const int TOUCH_PIN = 2;
bool wasTouched = false;
unsigned long lastTouchTime = 0;
const unsigned long debounceMs = 250;

void setup() {
  pinMode(TOUCH_PIN, INPUT);
  Serial.begin(9600);
}

void loop() {
  bool isTouched = digitalRead(TOUCH_PIN) == HIGH;
  unsigned long now = millis();

  if (isTouched && !wasTouched && now - lastTouchTime >= debounceMs) {
    Serial.println("TOUCH");
    lastTouchTime = now;
  }

  wasTouched = isTouched;
  delay(10);
}
```

Set the serial port in `.env` (for example, `COM3` on Windows) and enable the sensor:

```dotenv
TOUCH_SENSOR_ENABLED=true
TOUCH_SENSOR_PORT=COM3
```

The app adds 20 happiness points per accepted touch, capped at 100, and plays the
same reaction as the on-screen pet click and **P** key. Keep the serial monitor closed
while the app is using the microcontroller port. Touch input is disabled by default.

### 5. Run the Prototype Application
```powershell
python -m app.main
```

---

## 🎮 Interactive Controls & Testing

While the application is running, you can test it either with your **smartphone screen in front of the laptop camera**, or using the **keyboard shortcuts**:

| Key | Action |
|---|---|
| `1` | Simulate presenting **Rice and Egg** card |
| `2` | Simulate presenting **Fried Chicken** card |
| `3` | Simulate presenting **Noodles** card |
| `4` | Simulate presenting **Apple** card |
| `5` | Simulate presenting **Milk** card |
| `R` | Pet chooses a **new food desire** / requests food |
| `P` | **Pet / Affection** (+15% Happiness, triggers happy reaction) |
| `Q` / `Esc` | Cleanly exit application |

---

## FOMO training and ESP-DL export

Use the exact generated card artwork in `data/sample_cards/` to create synthetic
camera-like scenes and train a FOMO heatmap model. For training/export tools, use
Python 3.11 or 3.12 (ESP-PPQ does not install in the current Python 3.13 env):

```powershell
pip install -r requirements-fomo.txt
python scripts/train_model.py --epochs 30 --samples-per-class 300
python scripts/quantize_fomo.py
```

The final command writes `assets/model/fomo_model.h`, containing the ESP-DL INT8
container used by firmware. Synthetic data brings up the software pipeline; real
OV5640 captures are still needed to assess recognition accuracy.

---

## 🧪 Running Automated Unit Tests
```powershell
python -m pytest tests/ -v
```
