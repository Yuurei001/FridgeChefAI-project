# FridgeChefAI

FridgeChefAI is an AI-powered cooking assistant that detects ingredients from refrigerator images or camera input and suggests suitable recipes using YOLO object detection and Gemini AI.

## Features

- Detect ingredients from uploaded images/videos or camera input
- Filter and map detected ingredients into Vietnamese ingredient names
- Generate recipe suggestions using Gemini AI
- Provide dish name, required ingredients, missing ingredients, and cooking steps
- FastAPI backend with simple web interface
- Support modular structure for future expansion

## Tech Stack

- Python
- FastAPI
- Uvicorn
- OpenCV
- Ultralytics YOLO
- Gemini AI API
- HTML/CSS/JavaScript

## Project Structure

```txt
FridgeChefAI/
├── app/
│   ├── main.py
│   ├── fridgechef_agent/
│   │   ├── bootstrap.py
│   │   ├── cooking.py
│   │   ├── database.py
│   │   ├── intent.py
│   │   ├── llm.py
│   │   ├── memory.py
│   │   ├── models.py
│   │   ├── orchestrator.py
│   │   ├── planner.py
│   │   ├── recommendation.py
│   │   ├── reflection.py
│   │   ├── response_generator.py
│   │   ├── session_manager.py
│   │   ├── settings.py
│   │   └── tools.py
│   ├── data/
│   │   ├── book_index.json
│   │   └── template.db
│   ├── static/
│   │   ├── app.js
│   │   ├── index.html
│   │   └── style.css
│   └── scripts/
│       ├── book_index.py
│       ├── build_index.py
│       └── tcvn_decode.py
├── docs/
│   ├── reports/
│   ├── slides/
│   ├── user_guide/
│   ├── defense/
│   └── documentation/
├── models/
│   └── README.md
├── sample_data/
│   └── README.md
├── tests/
│   ├── test_agent.py
│   └── test_agentic_sessions.py
├── .env.example
├── .gitignore
├── README.md
├── requirements.txt
├── LICENSE
└── run.py
```

## Installation

### 1. Clone the repository

```bash
git clone https://github.com/your-username/FridgeChefAI.git
cd FridgeChefAI
```

### 2. Create virtual environment

```bash
python -m venv .venv
```

Windows:

```bash
.venv\Scripts\activate
```

Linux/Mac:

```bash
source .venv/bin/activate
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

### 4. Configure environment variables

Copy `.env.example` to `.env`:

```bash
cp .env.example .env
```

On Windows:

```bash
copy .env.example .env
```

Then edit `.env` and add your Gemini API key and adjust paths:

```env
GEMINI_API_KEY=your_gemini_api_key_here
YOLO_MODEL_PATH=models/best.pt
```

### 5. Add YOLO model

Place your trained YOLO model in:

```txt
models/best.pt
```

If the model file is too large, do not upload it directly to GitHub. Use GitHub Releases, Google Drive, Hugging Face, or Git LFS.

## Running the Application

To start the FastAPI application:

```bash
python run.py
```

Or using uvicorn directly:

```bash
uvicorn app.main:app --reload
```

Then open:

```txt
http://127.0.0.1:8000
```

## Usage

1. Upload an image or video of refrigerator ingredients.
2. The system detects visible ingredients using YOLO.
3. Detected ingredients are sent to Gemini AI.
4. Gemini suggests suitable recipes based on available ingredients.
5. The result includes dish names, missing ingredients, and cooking steps.

## Example Output

```txt
Detected ingredients:
- egg
- tomato
- onion

Suggested dishes:
1. Tomato scrambled eggs
2. Egg fried rice
3. Simple vegetable soup
```

## Notes

* This project is intended for educational and graduation project purposes.
* Detection quality depends on the YOLO model and dataset quality.
* Gemini API is used for recipe generation.
* Do not commit `.env`, API keys, or large model files to GitHub.

## Future Improvements

* Add user authentication
* Add recipe history
* Support multiple languages
* Improve ingredient detection accuracy
* Add nutrition estimation
* Deploy with Docker

## Author

Nguyễn Văn Tùng
Major: Information Technology
Project: Graduation Specialized Report

## License

This project is released under the MIT License.
