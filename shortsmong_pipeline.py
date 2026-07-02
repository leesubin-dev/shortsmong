# -*- coding: utf-8 -*-
"""
Shortsmong executable pipeline.

Run from Python:
  from shortsmong_pipeline import run_pipeline
  result = run_pipeline(
      store_name="천라쿵푸마라탕 왕십리점",
      store_intro="왕십리 근처 마라탕 맛집입니다.",
      video_paths=["/path/to/video.mov"],
      output_dir="output",
  )

Optional API keys:
  OPENROUTER_API_KEY for OpenRouter script/vision calls
  KAKAO_REST_API_KEY for Kakao Local search

The default path is API-safe: local/rule analysis, template script, optional gTTS.
"""
from __future__ import annotations

import base64
import hashlib
import csv
import importlib.util
import json
import math
import mimetypes
import os
import random
import re
import shlex
import shutil
import subprocess
import time
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

try:
    from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageStat
except Exception:  # pragma: no cover
    Image = ImageChops = ImageDraw = ImageFont = ImageStat = None

try:
    import cv2  # type: ignore
except Exception:  # pragma: no cover
    cv2 = None


PROJECT_DIR = Path(__file__).resolve().parent
OUTPUT_WIDTH = 1080
OUTPUT_HEIGHT = 1920
DEFAULT_DURATION = 20
MIN_DURATION = 15
MAX_DURATION = 30
MAX_CLIPS = 6
PREVIEW_MAX_CLIPS = 4
INTRO_DURATION = 2.5
# Locked subtitle style: keep this stable unless the user explicitly asks.
SUBTITLE_FONT_SIZE = 54
SUBTITLE_STROKE_WIDTH = 3
SUBTITLE_WRAP_CHARS = 14
SUBTITLE_TEXT_RGBA = (255, 255, 255, 255)
SUBTITLE_STROKE_RGBA = (0, 0, 0, 235)
SUBTITLE_SHADOW_RGBA = (0, 0, 0, 165)
SUBTITLE_SHADOW_STROKE_RGBA = (0, 0, 0, 160)
# Keep captions in the lower third area, away from the main food subject.
SUBTITLE_CENTER_Y_RATIO = 0.76
SUBTITLE_ASS_MARGIN_V = 300
# Fast path: render Korean subtitles with FFmpeg drawtext. If a platform lacks
# drawtext/font support, the pipeline falls back to the slower PIL burn-in path.
PREFER_DRAWTEXT_SUBTITLES = True
FORCE_PIL_SUBTITLE_BURN = False
TTS_AUDIO_VOLUME = 1.0
BGM_VOLUME_WITH_TTS = 0.12
BGM_VOLUME_ONLY = 0.22

ROLES = ["오프닝", "재료", "조리", "음식", "인터뷰", "마무리"]
ROLE_TO_SCENE = {
    "오프닝": "store_exterior",
    "재료": "ingredients",
    "조리": "cooking",
    "음식": "food_closeup",
    "인터뷰": "interior_or_people",
    "마무리": "packaging_or_cta",
}
CONCEPTS = ["메뉴 추천형", "위치 강조형", "챌린지형", "유행 패러디형", "리뷰반응형"]

ROLE_KEYWORDS = {
    "오프닝": ["외관", "전경", "간판", "입구", "매장", "store", "front", "exterior", "logo", "로고", "sign", "restaurant", "building", "entrance", "storefront"],
    "재료": ["재료", "식재료", "신선", "와이드", "ingredient", "fresh", "vegetable", "meat", "noodle", "counter", "tray"],
    "조리": ["조리", "끓", "국물", "육수", "담는", "볶", "튀", "cook", "boil", "steam", "fry", "pot", "pan", "stove", "grill", "pouring"],
    "음식": ["완성", "음식", "메뉴", "마라탕", "세트", "플레이팅", "food", "dish", "plate", "bowl", "meal", "soup", "noodles", "table"],
    "인터뷰": ["인터뷰", "사람", "손님", "직원", "고객", "interview", "customer", "people", "person", "worker", "staff"],
    "마무리": ["포장", "테이크아웃", "배달", "마무리", "pack", "takeout", "wrap", "box", "bag", "container"],
}
PREFIX_ROLE = {"S": "오프닝", "H": "재료", "C": "조리", "M": "음식", "I": "인터뷰", "P": "마무리"}

MENU_TAG_MAP = {
    "마라탕": ["mara", "spicy", "soup"],
    "마라샹궈": ["mara", "spicy"],
    "꿔바로우": ["crispy", "side_menu", "combo"],
    "탕수육": ["crispy", "side_menu", "combo"],
    "떡볶이": ["spicy", "soup"],
    "파스타": ["signature_menu"],
    "돈카츠": ["crispy", "signature_menu"],
    "커피": ["cafe"],
}
TAG_KEYWORDS = {
    "spicy": ["마라", "매운", "얼얼", "spicy", "hot"],
    "boiling": ["끓", "보글", "육수", "boil", "steam", "pot"],
    "soup": ["국물", "탕", "soup", "broth", "bowl", "noodle"],
    "mara": ["마라", "mala"],
    "crispy": ["꿔바로우", "바삭", "튀김", "crispy", "fried"],
    "combo": ["조합", "세트", "combo", "같이"],
    "fresh_ingredients": ["재료", "신선", "fresh", "ingredient", "vegetable", "meat", "tray"],
    "side_menu": ["꿔바로우", "사이드", "side"],
    "location": ["근처", "역", "왕십리", "경희대", "도보", "인근", "location"],
    "store_front": ["외관", "전경", "간판", "입구", "storefront"],
    "takeout": ["포장", "테이크아웃", "takeout"],
    "review_event": ["리뷰이벤트", "리뷰 이벤트", "음료", "공짜", "이벤트", "슬러시", "슬러쉬", "무료"],
    "visual_impact": ["비주얼", "완성", "클로즈업", "visual", "close", "plate", "bowl", "dish"],
    "solo_meal": ["혼밥", "1인", "혼자"],
    "date_course": ["데이트", "커플"],
    "family_meal": ["가족", "아이", "함께"],
}
NEGATIVE_REVIEW_WORDS = ["별로", "불친절", "맛없", "비싸", "늦", "실망", "다시 안", "최악"]
REVIEW_KEYWORD_PATTERNS = {
    "진한 국물": ["진한 국물", "국물이 진", "육수"],
    "바삭한 꿔바로우": ["꿔바로우", "바삭"],
    "다양한 재료": ["재료 다양", "재료가 많", "신선"],
    "혼밥 가능": ["혼밥", "혼자"],
    "포장 가능": ["포장", "테이크아웃"],
    "매운맛": ["매운", "얼얼", "마라"],
    "친절함": ["친절"],
    "깔끔함": ["깔끔", "깨끗"],
    "가성비": ["가성비", "가격"],
}


@dataclass
class RunPaths:
    run_id: str
    run_dir: Path
    frames: Path
    clips: Path
    cards: Path
    audio: Path
    subtitles: Path
    final: Path
    results: Path
    script: Path


def _log(status_callback: Callable[[str, str], None] | None, step: str, msg: str) -> None:
    if status_callback:
        status_callback(step, msg)
    print(f"[{step}] {msg}")


def normalize_text(value: str) -> str:
    return unicodedata.normalize("NFC", str(value or "")).casefold()


def split_list_text(value: str) -> list[str]:
    parts = re.split(r"[,/·|]+|\s{2,}", str(value or ""))
    return [part.strip() for part in parts if part.strip() and part.strip() != "선택 안 함"]


def has_jongseong(text: str) -> bool:
    chars = [c for c in unicodedata.normalize("NFC", text).strip() if "가" <= c <= "힣"]
    if not chars:
        return False
    code = ord(chars[-1]) - ord("가")
    return code >= 0 and code % 28 != 0


def attach_particle(text: str, with_final: str, without_final: str) -> str:
    return f"{text}{with_final if has_jongseong(text) else without_final}"


def normalize_benefit_phrase(value: str) -> str:
    phrase = re.sub(r"\s+", " ", str(value or "")).strip(" .,!?:;~")
    phrase = re.split(r"(?:이고|이며|그리고|또|,|\.|!|\?)", phrase)[-1].strip()
    phrase = phrase.replace("제공입니다", "제공").replace("제공 중입니다", "제공 중").replace("진행중입니다", "진행 중")
    phrase = phrase.replace("드립니다", "제공").replace("드려요", "제공")
    return phrase.strip()


def extract_event_keywords_from_intro(store_intro: str) -> list[str]:
    original = unicodedata.normalize("NFC", str(store_intro or ""))
    normalized = normalize_text(original)
    events: list[str] = []

    event_patterns = [
        r"((?:슬러시|음료|콜라|사이다|탄산음료|토핑|고기|소고기|사리|면|밥|디저트|쿠폰|할인|서비스|음료수)\s*(?:무료|공짜)\s*(?:제공|증정|지급|서비스)?)",
        r"((?:슬러시|음료|콜라|사이다|탄산음료|토핑|고기|소고기|사리|면|밥|디저트|쿠폰|할인|서비스|음료수)\s*(?:제공|증정|서비스)\s*(?:중|합니다|해요)?)",
        r"([가-힣A-Za-z0-9 ]{1,18}?이벤트\s*(?:진행\s*중|진행|중)?)",
        r"([가-힣A-Za-z0-9 ]{1,18}?무제한\s*(?:제공|이벤트|가능)?)",
    ]
    for pattern in event_patterns:
        for match in re.findall(pattern, original):
            clean = normalize_benefit_phrase(match)
            if len(clean) >= 3:
                events.append(clean)

    benefit_words = {
        "슬러시": "슬러시 무료 제공" if "무료" in normalized or "공짜" in normalized or "제공" in normalized else "슬러시 제공",
        "음료": "음료 이벤트" if "이벤트" in normalized else "음료 제공",
        "콜라": "콜라 제공",
        "사이다": "사이다 제공",
        "탄산": "탄산음료 제공",
        "서비스": "서비스 혜택",
        "리뷰": "리뷰 이벤트" if "이벤트" in normalized else "",
        "무제한": "무제한 이벤트",
    }
    for keyword, phrase in benefit_words.items():
        if keyword in normalized and phrase:
            events.append(phrase)

    return list(dict.fromkeys(normalize_benefit_phrase(event) for event in events if normalize_benefit_phrase(event)))[:4]


def natural_event_phrase(event: str, food_profile: str) -> str:
    text = normalize_text(event)
    if not text:
        return ""
    is_free = any(word in text for word in ["무료", "공짜", "증정", "서비스"])
    if "슬러시" in text:
        if is_free:
            return random.choice(
                [
                    "무료로 제공되는 슬러시",
                    "무료 슬러시 혜택",
                    "식사 후 무료 슬러시",
                    "입가심용 무료 슬러시",
                    "무료 슬러시로 마무리",
                ]
            )
        return random.choice(["슬러시 제공 혜택", "식사 후 슬러시 제공", "입가심용 슬러시"])
    if "음료" in text or "콜라" in text or "사이다" in text or "탄산" in text:
        if is_free:
            return random.choice(["무료 음료 혜택", "식사 후 무료 음료", "음료 무료 제공"])
        return "음료 혜택도 챙기기"
    if "리뷰" in text:
        return "리뷰 이벤트도 확인"
    if "무제한" in text or "고기" in text or "소고기" in text:
        return "넉넉하게 즐기는 혜택"
    if "할인" in text or "쿠폰" in text:
        return "혜택까지 같이 챙기기"
    if food_profile == "cafe_dessert":
        return "달달한 마무리까지"
    return event


def existing_executable(candidates: list[str]) -> str:
    for candidate in candidates:
        path = Path(candidate).expanduser()
        if path.exists():
            return str(path)
    return ""


def find_ffmpeg() -> str:
    env_path = os.getenv("SHORTSMONG_FFMPEG_PATH", "").strip()
    if env_path and Path(env_path).expanduser().exists():
        return str(Path(env_path).expanduser())
    try:
        import imageio_ffmpeg  # type: ignore

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe:
            return exe
    except Exception:
        pass
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    conda_prefix = os.getenv("CONDA_PREFIX", "").strip()
    conda_candidates: list[str] = []
    if conda_prefix:
        conda_candidates.append(str(Path(conda_prefix) / "bin" / "ffmpeg"))
    home = Path.home()
    conda_candidates.extend(
        [
            str(home / "miniconda3" / "envs" / "GPTSoVits" / "bin" / "ffmpeg"),
            str(home / "anaconda3" / "envs" / "GPTSoVits" / "bin" / "ffmpeg"),
        ]
    )
    fallback = existing_executable(
        conda_candidates
        + [
            "/opt/homebrew/bin/ffmpeg",
            "/usr/local/bin/ffmpeg",
            "/usr/bin/ffmpeg",
            "C:/ffmpeg/bin/ffmpeg.exe",
            "C:/Program Files/ffmpeg/bin/ffmpeg.exe",
            "C:/Program Files (x86)/ffmpeg/bin/ffmpeg.exe",
        ]
    )
    if fallback:
        return fallback
    raise RuntimeError("ffmpeg를 찾을 수 없습니다. Windows에서는 FFmpeg 설치 후 PATH에 ffmpeg.exe를 등록하거나 imageio-ffmpeg를 설치하세요.")


def find_ffprobe() -> str:
    env_path = os.getenv("SHORTSMONG_FFPROBE_PATH", "").strip()
    if env_path and Path(env_path).expanduser().exists():
        return str(Path(env_path).expanduser())
    exe = shutil.which("ffprobe")
    if exe:
        return exe
    conda_prefix = os.getenv("CONDA_PREFIX", "").strip()
    conda_candidates: list[str] = []
    if conda_prefix:
        conda_candidates.append(str(Path(conda_prefix) / "bin" / "ffprobe"))
    home = Path.home()
    conda_candidates.extend(
        [
            str(home / "miniconda3" / "envs" / "GPTSoVits" / "bin" / "ffprobe"),
            str(home / "anaconda3" / "envs" / "GPTSoVits" / "bin" / "ffprobe"),
        ]
    )
    return existing_executable(
        conda_candidates
        + [
            "/opt/homebrew/bin/ffprobe",
            "/usr/local/bin/ffprobe",
            "/usr/bin/ffprobe",
            "C:/ffmpeg/bin/ffprobe.exe",
            "C:/Program Files/ffmpeg/bin/ffprobe.exe",
            "C:/Program Files (x86)/ffmpeg/bin/ffprobe.exe",
        ]
    )


def run_command(command: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, capture_output=True, text=True)


_FFMPEG_FILTER_CACHE: dict[str, bool] = {}


def ffmpeg_filter_available(filter_name: str) -> bool:
    if filter_name in _FFMPEG_FILTER_CACHE:
        return _FFMPEG_FILTER_CACHE[filter_name]
    try:
        result = run_command([find_ffmpeg(), "-hide_banner", "-filters"])
        available = result.returncode == 0 and re.search(rf"\\b{re.escape(filter_name)}\\b", result.stdout) is not None
    except Exception:
        available = False
    _FFMPEG_FILTER_CACHE[filter_name] = available
    return available


def render_profile(render_mode: str = "최종 화질") -> dict[str, Any]:
    if render_mode == "빠른 미리보기":
        return {"mode": render_mode, "width": 720, "height": 1280, "fps": 24, "crf": "25", "max_clips": PREVIEW_MAX_CLIPS}
    return {"mode": "최종 화질", "width": OUTPUT_WIDTH, "height": OUTPUT_HEIGHT, "fps": 30, "crf": "21", "max_clips": MAX_CLIPS}


def short_hash(value: str) -> str:
    return hashlib.sha1(value.encode("utf-8")).hexdigest()[:16]


def media_cache_key(path: Path, extra: str = "") -> str:
    try:
        stat = path.stat()
        base = f"{path.resolve()}|{stat.st_mtime_ns}|{stat.st_size}|{extra}"
    except Exception:
        base = f"{path}|{extra}"
    return short_hash(base)


def load_json_file(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def write_json_file(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def ffmpeg_concat_line(path: Path) -> str:
    # FFmpeg concat demuxer is most reliable cross-platform with forward slashes.
    safe = path.resolve().as_posix().replace("'", "'\\''")
    return f"file '{safe}'"


def duration_with_ffprobe(path: Path) -> float:
    ffprobe = find_ffprobe()
    if not ffprobe or not path.exists():
        return duration_with_python_audio(path)
    result = run_command([ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)])
    try:
        return max(0.0, float(result.stdout.strip()))
    except Exception:
        return duration_with_python_audio(path)


def duration_with_python_audio(path: Path) -> float:
    if not path.exists():
        return 0.0
    if path.suffix.lower() == ".wav":
        try:
            import wave

            with wave.open(str(path), "rb") as wav_file:
                frame_count = wav_file.getnframes()
                frame_rate = wav_file.getframerate()
                return max(0.0, frame_count / float(frame_rate)) if frame_rate else 0.0
        except Exception:
            return 0.0
    return 0.0


def get_voiceover_texts(script: dict[str, Any]) -> list[str]:
    texts = []
    for line in script.get("voiceover_lines", []):
        text = re.sub(r"\s+", " ", str(line.get("text", ""))).strip()
        if text:
            texts.append(text)
    if not texts:
        texts = ["쇼츠몽"]
    return texts


def safe_slug(text: str) -> str:
    slug = re.sub(r"[^0-9A-Za-z가-힣_]+", "_", text.strip())
    return slug.strip("_") or "shortsmong"


def concept_slug(concept: str) -> str:
    return {
        "메뉴 추천형": "menu",
        "위치 강조형": "location",
        "챌린지형": "challenge",
        "유행 패러디형": "trend",
        "리뷰반응형": "review",
    }.get(concept, "auto")


def create_run_paths(output_dir: Path, selected_concept: str = "auto") -> RunPaths:
    run_id = datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + concept_slug(selected_concept)
    run_dir = output_dir / "runs" / run_id
    paths = RunPaths(
        run_id=run_id,
        run_dir=run_dir,
        frames=run_dir / "frames",
        clips=run_dir / "clips",
        cards=run_dir / "review_cards",
        audio=run_dir / "audio",
        subtitles=run_dir / "subtitles",
        final=run_dir / "final",
        results=run_dir / "results",
        script=run_dir / "script",
    )
    for directory in [paths.frames, paths.clips, paths.cards, paths.audio, paths.subtitles, paths.final, paths.results, paths.script]:
        directory.mkdir(parents=True, exist_ok=True)
    return paths


def paths_for_run_dir(run_dir: Path, run_id: str) -> RunPaths:
    paths = RunPaths(
        run_id=run_id,
        run_dir=run_dir,
        frames=run_dir / "frames",
        clips=run_dir / "clips",
        cards=run_dir / "review_cards",
        audio=run_dir / "audio",
        subtitles=run_dir / "subtitles",
        final=run_dir / "final",
        results=run_dir / "results",
        script=run_dir / "script",
    )
    for directory in [paths.frames, paths.clips, paths.cards, paths.audio, paths.subtitles, paths.final, paths.results, paths.script]:
        directory.mkdir(parents=True, exist_ok=True)
    return paths


def finalize_run_paths(paths: RunPaths, selected_concept: str) -> tuple[RunPaths, Path]:
    old_dir = paths.run_dir
    prefix = paths.run_id.rsplit("_", 1)[0]
    base_run_id = f"{prefix}_{concept_slug(selected_concept)}"
    new_dir = old_dir.parent / base_run_id
    suffix = 2
    while new_dir.exists() and new_dir != old_dir:
        new_dir = old_dir.parent / f"{base_run_id}_{suffix}"
        suffix += 1
    if new_dir != old_dir:
        old_dir.rename(new_dir)
    return paths_for_run_dir(new_dir, new_dir.name), old_dir


def rewrite_run_dir_paths(items: list[dict[str, Any]], old_dir: Path, new_dir: Path) -> None:
    old = str(old_dir)
    new = str(new_dir)
    for item in items:
        for key, value in list(item.items()):
            if isinstance(value, str) and value.startswith(old):
                item[key] = new + value[len(old):]
            elif isinstance(value, list):
                item[key] = [new + v[len(old):] if isinstance(v, str) and v.startswith(old) else v for v in value]


def is_image(path: Path) -> bool:
    return path.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}


def is_video(path: Path) -> bool:
    return path.suffix.lower() in {".mov", ".mp4", ".m4v", ".avi"}


def get_store_keywords(store_intro: str, store_category_main: str = "", store_category_sub: str = "") -> dict[str, list[str]]:
    text = normalize_text(f"{store_intro} {store_category_main} {store_category_sub}")
    locations = []
    for keyword in ["왕십리", "경희대", "회기", "건대", "홍대", "강남", "성수", "역", "근처", "도보"]:
        if normalize_text(keyword) in text:
            locations.append(keyword)
    menus = []
    for keyword in ["마라탕", "꿔바로우", "마라샹궈", "파스타", "돈카츠", "떡볶이", "커피", "소고기", "고기"]:
        if normalize_text(keyword) in text:
            menus.append(keyword)
    for menu in split_list_text(store_category_sub):
        if menu not in menus:
            menus.append(menu)
    events = extract_event_keywords_from_intro(store_intro)
    if "리뷰" in text and "이벤트" in text:
        events.append("리뷰 이벤트")
    if any(word in text for word in ["음료", "음료수", "콜라", "사이다", "탄산"]):
        events.append("음료 이벤트")
    if "무제한" in text:
        events.append("무제한 이벤트")
    tags = []
    for menu in menus:
        tags.extend(MENU_TAG_MAP.get(menu, []))
    if store_category_main and store_category_main != "선택 안 함":
        if store_category_main == "중식":
            tags.extend(["mara", "spicy", "combo"])
        elif store_category_main == "카페·디저트":
            tags.extend(["cafe", "dessert"])
    return {
        "location_keywords": list(dict.fromkeys(locations)),
        "menu_keywords": list(dict.fromkeys(menus)),
        "event_keywords": list(dict.fromkeys(events)),
        "category_main": [store_category_main] if store_category_main and store_category_main != "선택 안 함" else [],
        "category_sub": split_list_text(store_category_sub),
        "category_scene_tags": list(dict.fromkeys(tags)),
    }


def fetch_store_info(store_name: str, kakao_api_key: str = "", store_location_hint: str = "") -> dict[str, Any]:
    default = {
        "name": store_name,
        "category": "음식점",
        "address": store_location_hint,
        "district": store_location_hint.split()[0] if store_location_hint else "",
        "food_type": "음식점",
        "phone": "",
        "place_url": "",
        "lat": None,
        "lng": None,
        "provider_used": "fallback",
    }
    if not kakao_api_key:
        return default
    try:
        url = "https://dapi.kakao.com/v2/local/search/keyword.json"
        headers = {"Authorization": f"KakaoAK {kakao_api_key}"}
        query = f"{store_name} {store_location_hint}".strip()
        req = Request(f"{url}?query={query}&size=3", headers=headers)
        with urlopen(req, timeout=5) as response:
            payload = json.loads(response.read().decode("utf-8"))
        docs = payload.get("documents", [])
        if not docs:
            return default
        doc = next((d for d in docs if d.get("road_address_name") or d.get("address_name")), docs[0])
        category = doc.get("category_name", "음식점")
        cat_parts = category.split(" > ")
        address = doc.get("road_address_name") or doc.get("address_name", "")
        return {
            "name": doc.get("place_name") or store_name,
            "category": category,
            "address": address,
            "district": " ".join(address.split()[:2]) if address else "",
            "food_type": cat_parts[-1] if cat_parts else "음식점",
            "phone": doc.get("phone", ""),
            "place_url": doc.get("place_url", ""),
            "lat": float(doc.get("y", 0)) if doc.get("y") else None,
            "lng": float(doc.get("x", 0)) if doc.get("x") else None,
            "provider_used": "kakao",
        }
    except Exception as exc:
        default["kakao_error"] = str(exc)
        return default


def infer_role_from_filename(path: Path) -> tuple[str, str]:
    name = normalize_text(path.name)
    for role, keywords in ROLE_KEYWORDS.items():
        if any(normalize_text(keyword) in name for keyword in keywords):
            return role, f"파일명 키워드 기반 역할 추론: {role}"
    if path.name:
        prefix = path.name[0].upper()
        if prefix in PREFIX_ROLE:
            return PREFIX_ROLE[prefix], f"파일 접두어 {prefix} 기반 역할 추론"
    return "음식", "명확한 역할 키워드가 없어 음식 장면으로 기본 분류"


def extract_representative_frame(path: Path, frames_dir: Path, index: int) -> list[str]:
    frames_dir.mkdir(parents=True, exist_ok=True)
    if is_image(path):
        return [str(path)]
    if not is_video(path):
        return []
    duration = duration_with_ffprobe(path)
    timestamps = [min(max(duration * 0.5, 0.0), max(duration - 0.1, 0.0))]
    if duration > 3:
        timestamps = [0.2, duration * 0.5, max(duration - 0.3, 0.2)]
    if duration > 8:
        timestamps = [duration * ratio for ratio in [0.12, 0.32, 0.52, 0.72, 0.88]]
    ffmpeg = find_ffmpeg()
    paths = []
    for frame_index, timestamp in enumerate(timestamps, start=1):
        out_path = frames_dir / f"{index:02d}_{safe_slug(path.stem)}_{frame_index:02d}.jpg"
        result = run_command([ffmpeg, "-y", "-ss", f"{timestamp:.3f}", "-i", str(path), "-frames:v", "1", "-q:v", "3", str(out_path)])
        if result.returncode == 0 and out_path.exists():
            paths.append(str(out_path))
    return paths


def image_to_data_url(image_path: Path) -> str:
    mime = mimetypes.guess_type(str(image_path))[0] or "image/jpeg"
    return f"data:{mime};base64," + base64.b64encode(image_path.read_bytes()).decode("ascii")


def analyze_frame_with_openrouter(frame_path: Path, openrouter_api_key: str) -> tuple[str, str] | None:
    if not openrouter_api_key or not frame_path.exists():
        return None
    prompt = """이 이미지는 음식점 홍보 숏폼의 한 프레임입니다.
역할 후보: 오프닝, 재료, 조리, 음식, 인터뷰, 마무리.
JSON만 출력하세요: {"role":"역할", "reason":"판단 이유"}"""
    payload = {
        "model": os.getenv("OPENROUTER_VISION_MODEL", "openai/gpt-4o-mini"),
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": image_to_data_url(frame_path)}},
                    {"type": "text", "text": prompt},
                ],
            }
        ],
        "max_tokens": 200,
        "temperature": 0.2,
    }
    req = Request(
        "https://openrouter.ai/api/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {openrouter_api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(req, timeout=30) as response:
            raw = json.loads(response.read().decode("utf-8"))
        content = raw["choices"][0]["message"]["content"].replace("```json", "").replace("```", "").strip()
        match = re.search(r"\{[\s\S]*\}", content)
        if not match:
            return None
        data = json.loads(match.group())
        role = str(data.get("role", "")).strip()
        if role in ROLES:
            return role, str(data.get("reason", "Vision LLM 분석"))
    except Exception:
        return None
    return None


_BLIP_PROCESSOR = None
_BLIP_MODEL = None
_BLIP_UNAVAILABLE_REASON = ""


def caption_with_blip(frame_path: Path) -> str:
    """Generate a local BLIP caption when optional packages/model are available."""
    global _BLIP_PROCESSOR, _BLIP_MODEL, _BLIP_UNAVAILABLE_REASON
    if os.getenv("SHORTSMONG_USE_BLIP", "0").lower() not in {"1", "true", "on", "yes"}:
        _BLIP_UNAVAILABLE_REASON = "SHORTSMONG_USE_BLIP=1일 때만 BLIP 보조 분석 사용"
        return ""
    if _BLIP_UNAVAILABLE_REASON:
        return ""
    if not frame_path.exists() or Image is None:
        _BLIP_UNAVAILABLE_REASON = "Pillow 또는 프레임 파일 없음"
        return ""
    if importlib.util.find_spec("transformers") is None or importlib.util.find_spec("torch") is None:
        _BLIP_UNAVAILABLE_REASON = "transformers 또는 torch 미설치"
        return ""
    try:
        import torch  # type: ignore
        from transformers import BlipForConditionalGeneration, BlipProcessor  # type: ignore

        if _BLIP_PROCESSOR is None or _BLIP_MODEL is None:
            model_name = os.getenv("SHORTSMONG_BLIP_MODEL", "Salesforce/blip-image-captioning-base")
            allow_download = os.getenv("SHORTSMONG_BLIP_ALLOW_DOWNLOAD", "0").lower() in {"1", "true", "yes", "on"}
            if not allow_download:
                os.environ.setdefault("HF_HUB_OFFLINE", "1")
            _BLIP_PROCESSOR = BlipProcessor.from_pretrained(model_name, local_files_only=not allow_download)
            _BLIP_MODEL = BlipForConditionalGeneration.from_pretrained(model_name, local_files_only=not allow_download)
            _BLIP_MODEL.eval()
        image = Image.open(frame_path).convert("RGB")
        image.thumbnail((768, 768))
        inputs = _BLIP_PROCESSOR(image, return_tensors="pt")
        with torch.no_grad():
            output = _BLIP_MODEL.generate(**inputs, max_new_tokens=40)
        return _BLIP_PROCESSOR.decode(output[0], skip_special_tokens=True)
    except Exception as exc:
        _BLIP_UNAVAILABLE_REASON = f"BLIP 실행 실패: {exc}"
        return ""


def blip_unavailable_reason() -> str:
    return _BLIP_UNAVAILABLE_REASON


def infer_role_from_caption(caption: str) -> tuple[str, str] | None:
    if not caption:
        return None
    caption_norm = normalize_text(caption)
    best_role = ""
    best_score = 0
    for role, keywords in ROLE_KEYWORDS.items():
        score = sum(1 for keyword in keywords if normalize_text(keyword) in caption_norm)
        if score > best_score:
            best_role = role
            best_score = score
    if best_role:
        return best_role, f"BLIP caption 기반 역할 추론: {caption}"
    return None


def should_use_blip_role(rule_role: str, rule_reason: str, blip_role: str) -> bool:
    if not blip_role or blip_role == rule_role:
        return False
    weak_rule_markers = ["명확한 역할 키워드가 없어", "파일 접두어"]
    if any(marker in rule_reason for marker in weak_rule_markers):
        return True
    if rule_role == "음식" and blip_role in {"재료", "조리", "오프닝", "마무리"}:
        return True
    return False


def infer_context_tags(store_intro: str, store_category_main: str = "", store_category_sub: str = "") -> list[str]:
    """Infer store/menu context tags without attaching them to every visual scene."""
    text = normalize_text(f"{store_intro} {store_category_main} {store_category_sub}")
    tags: list[str] = []
    for tag, keywords in TAG_KEYWORDS.items():
        if any(normalize_text(keyword) in text for keyword in keywords):
            tags.append(tag)
    for menu in split_list_text(store_category_sub):
        tags.extend(MENU_TAG_MAP.get(menu, []))
    return list(dict.fromkeys(tags))


def infer_scene_tags(path: Path, role: str, reason: str, store_intro: str, store_category_sub: str) -> list[str]:
    # Scene tags should describe what is visible in this media item. Store/category
    # context is handled separately so every clip does not become "spicy/location/event".
    text = normalize_text(f"{path.name} {reason}")
    tags = []
    for tag, keywords in TAG_KEYWORDS.items():
        if tag in {"location", "review_event"} and role not in {"오프닝", "마무리"}:
            continue
        if any(normalize_text(keyword) in text for keyword in keywords):
            tags.append(tag)
    for menu in split_list_text(store_category_sub):
        menu_norm = normalize_text(menu)
        if menu_norm and (menu_norm in text or role in {"음식", "조리"}):
            tags.extend(MENU_TAG_MAP.get(menu, []))
    if role == "오프닝":
        tags.extend(["location", "store_front"])
    if role == "재료":
        tags.append("fresh_ingredients")
    if role == "조리":
        tags.append("visual_impact")
    if role == "음식":
        tags.append("visual_impact")
    return list(dict.fromkeys(tags))


def frame_quality_metrics(frame_path: str | Path) -> dict[str, Any]:
    """Measure simple visual quality from a representative frame."""
    metrics: dict[str, Any] = {
        "width": 0,
        "height": 0,
        "brightness": 0.0,
        "contrast": 0.0,
        "sharpness": 0.0,
        "readable": False,
    }
    path = Path(frame_path)
    if not path.exists() or Image is None:
        return metrics
    try:
        with Image.open(path) as image:
            image = image.convert("RGB")
            gray = image.convert("L")
            stat = ImageStat.Stat(gray) if ImageStat else None
            metrics["width"], metrics["height"] = image.size
            metrics["brightness"] = round(float(stat.mean[0]) if stat else 0.0, 3)
            metrics["contrast"] = round(float(stat.stddev[0]) if stat else 0.0, 3)
            metrics["readable"] = True
        if cv2 is not None:
            arr = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
            if arr is not None:
                metrics["sharpness"] = round(float(cv2.Laplacian(arr, cv2.CV_64F).var()), 3)
    except Exception as exc:
        metrics["error"] = str(exc)
    return metrics


def diagnose_media_quality(path: Path, media_type: str, duration: float, frame_paths: list[str]) -> dict[str, Any]:
    """Create a lightweight, explainable quality diagnosis for uploaded media."""
    frame_metrics = [frame_quality_metrics(frame) for frame in frame_paths]
    readable_metrics = [metric for metric in frame_metrics if metric.get("readable")]
    first_metric = readable_metrics[0] if readable_metrics else {}
    avg_brightness = sum(float(m.get("brightness", 0.0)) for m in readable_metrics) / max(1, len(readable_metrics))
    avg_contrast = sum(float(m.get("contrast", 0.0)) for m in readable_metrics) / max(1, len(readable_metrics))
    avg_sharpness = sum(float(m.get("sharpness", 0.0)) for m in readable_metrics) / max(1, len(readable_metrics))
    width = int(first_metric.get("width", 0) or 0)
    height = int(first_metric.get("height", 0) or 0)

    checks = {
        "readable": bool(readable_metrics),
        "duration_ok": media_type == "image" or duration >= 1.5,
        "brightness_ok": 45 <= avg_brightness <= 220 if readable_metrics else False,
        "contrast_ok": avg_contrast >= 22 if readable_metrics else False,
        "sharpness_ok": avg_sharpness >= 45 if readable_metrics else False,
        "resolution_ok": max(width, height) >= 720 and min(width, height) >= 540 if readable_metrics else False,
        "vertical_or_crop_ready": height >= width if readable_metrics else True,
    }
    score = 100
    penalties = {
        "readable": 45,
        "duration_ok": 15,
        "brightness_ok": 15,
        "contrast_ok": 10,
        "sharpness_ok": 15,
        "resolution_ok": 10,
        "vertical_or_crop_ready": 5,
    }
    warnings: list[str] = []
    recommendations: list[str] = []
    for key, ok in checks.items():
        if ok:
            continue
        score -= penalties.get(key, 5)
        if key == "readable":
            warnings.append("대표 프레임을 읽지 못함")
            recommendations.append("파일이 손상되지 않았는지 확인")
        elif key == "duration_ok":
            warnings.append("영상 길이가 너무 짧음")
            recommendations.append("최소 2초 이상 클립 권장")
        elif key == "brightness_ok":
            warnings.append("밝기가 낮거나 과하게 밝음")
            recommendations.append("음식이 보이는 밝은 컷 추가")
        elif key == "contrast_ok":
            warnings.append("대비가 낮아 피사체가 흐릿해 보일 수 있음")
            recommendations.append("음식과 배경이 분리되는 컷 권장")
        elif key == "sharpness_ok":
            warnings.append("흔들림/초점 흐림 가능성")
            recommendations.append("정지감 있는 음식 클로즈업 추가")
        elif key == "resolution_ok":
            warnings.append("해상도가 낮음")
            recommendations.append("720p 이상 원본 권장")
        elif key == "vertical_or_crop_ready":
            warnings.append("가로형 원본이라 9:16 변환 시 잘릴 수 있음")
            recommendations.append("중앙 피사체가 있는 컷 또는 세로형 원본 권장")

    score = max(0, min(100, score))
    overall = "good" if score >= 78 else ("check" if score >= 55 else "poor")
    return {
        "overall": overall,
        "score": score,
        "checks": checks,
        "warnings": warnings,
        "recommendations": list(dict.fromkeys(recommendations)),
        "metrics": {
            "avg_brightness": round(avg_brightness, 3),
            "avg_contrast": round(avg_contrast, 3),
            "avg_sharpness": round(avg_sharpness, 3),
            "frame_count": len(readable_metrics),
        },
        "resolution": {"width": width, "height": height},
        "orientation": "vertical" if height >= width else "horizontal",
        "duration": round(duration, 3),
        "diagnosis_note": "원본 업로드 미디어의 자동 품질 진단 결과",
    }


def interpret_fnb_scene(role: str, primary_scene_type: str, scene_tags: list[str]) -> dict[str, Any]:
    tags = set(scene_tags or [])
    scene = primary_scene_type or ROLE_TO_SCENE.get(role, "unknown")
    if scene in {"food_closeup", "cooking"} or {"spicy", "boiling", "crispy", "soup"} & tags:
        promo_use = "메뉴 욕구를 만드는 핵심 음식 컷"
    elif scene in {"store_exterior", "signboard"} or {"location", "store_front"} & tags:
        promo_use = "방문 맥락과 위치 신뢰를 주는 매장 컷"
    elif scene == "ingredients" or "fresh_ingredients" in tags:
        promo_use = "재료 신선도와 선택 폭을 보여주는 보조 컷"
    elif scene in {"packaging", "packaging_or_cta"} or "takeout" in tags:
        promo_use = "포장/마무리/CTA에 적합한 컷"
    else:
        promo_use = "보조 분위기 컷"
    return {
        "role": role,
        "primary_scene_type": scene,
        "scene_tags": scene_tags,
        "promo_use": promo_use,
        "fnb_specific_reason": "음식점 홍보에 필요한 메뉴/조리/위치/포장 맥락으로 해석",
    }


def analyze_media_files(
    video_paths: list[str | Path],
    paths: RunPaths,
    store_intro: str,
    store_category_sub: str,
    openrouter_api_key: str = "",
    status_callback: Callable[[str, str], None] | None = None,
) -> list[dict[str, Any]]:
    media_items = []
    cache_path = paths.run_dir.parent.parent / "cache" / "analysis_cache.json"
    analysis_cache = load_json_file(cache_path, {})
    cache_changed = False
    for index, raw_path in enumerate(video_paths, start=1):
        path = Path(raw_path).expanduser()
        frames = extract_representative_frame(path, paths.frames, index)
        media_type = "image" if is_image(path) else "video"
        duration = 0.0 if media_type == "image" else duration_with_ffprobe(path)
        cache_key = media_cache_key(path, f"analysis_v4_scene_context_event_split|{normalize_text(store_intro)}|{normalize_text(store_category_sub)}")
        cached = analysis_cache.get(cache_key) if isinstance(analysis_cache, dict) else None
        cache_hit = bool(cached)
        if cached:
            role = str(cached.get("role") or "음식")
            reason = str(cached.get("reason") or "analysis cache")
            primary_scene_type = str(cached.get("primary_scene_type") or ROLE_TO_SCENE.get(role, "food_closeup"))
            scene_tags = list(cached.get("scene_tags") or infer_scene_tags(path, role, reason, store_intro, store_category_sub))
            context_tags = list(cached.get("context_tags") or infer_context_tags(store_intro, "", store_category_sub))
            blip_caption = str(cached.get("blip_caption") or "")
            vision_provider_used = str(cached.get("vision_provider_used") or ("rule+blip" if blip_caption else "rule"))
        else:
            role, reason = infer_role_from_filename(path)
            blip_caption = ""
            blip_error = ""
            openrouter_used = False
            blip_frame = Path(frames[len(frames) // 2]) if frames else None
            if blip_frame:
                blip_caption = caption_with_blip(blip_frame)
                blip_error = blip_unavailable_reason()
                blip_result = infer_role_from_caption(blip_caption)
                if blip_result and should_use_blip_role(role, reason, blip_result[0]):
                    role, reason = blip_result[0], f"{reason}; BLIP 보정: {blip_caption}"
                elif blip_caption:
                    reason = f"{reason}; BLIP caption 보조: {blip_caption}"
            if frames and openrouter_api_key:
                vision_result = analyze_frame_with_openrouter(Path(frames[0]), openrouter_api_key)
                if vision_result:
                    role, reason = vision_result
                    openrouter_used = True
            primary_scene_type = ROLE_TO_SCENE.get(role, "food_closeup")
            scene_tags = infer_scene_tags(path, role, reason, store_intro, store_category_sub)
            context_tags = infer_context_tags(store_intro, "", store_category_sub)
            vision_provider_used = "openrouter+blip" if openrouter_used and blip_caption else ("openrouter" if openrouter_used else ("rule+blip" if blip_caption else "rule"))
            analysis_cache[cache_key] = {
                "file": path.name,
                "role": role,
                "primary_scene_type": primary_scene_type,
                "scene_tags": scene_tags,
                "context_tags": context_tags,
                "reason": reason,
                "duration": round(duration, 3),
                "blip_caption": blip_caption,
                "blip_error": blip_error,
                "vision_provider_used": vision_provider_used,
            }
            cache_changed = True
        quality_diagnosis = diagnose_media_quality(path, media_type, duration, frames)
        fnb_scene_interpretation = interpret_fnb_scene(role, primary_scene_type, scene_tags)
        item = {
            "path": str(path),
            "file": path.name,
            "media_type": media_type,
            "role": role,
            "primary_scene_type": primary_scene_type,
            "scene_tags": scene_tags,
            "context_tags": context_tags,
            "duration": round(duration, 3),
            "representative_frames": frames,
            "reason": reason,
            "blip_caption": blip_caption,
            "vision_provider_used": vision_provider_used,
            "analysis_cache_hit": cache_hit,
            "quality_diagnosis": quality_diagnosis,
            "fnb_scene_interpretation": fnb_scene_interpretation,
            "errors": [cached.get("blip_error")] if cached and cached.get("blip_error") else ([blip_error] if not cached and blip_error and not blip_caption else []),
        }
        media_items.append(item)
        suffix = " (cache)" if cache_hit else ""
        _log(status_callback, "분석", f"{path.name} → {role} / {item['scene_tags']}{suffix}")
    if cache_changed:
        write_json_file(cache_path, analysis_cache)
    return media_items


def summarize_media_quality(media_items: list[dict[str, Any]]) -> dict[str, Any]:
    details = []
    scores = []
    issue_counts: dict[str, int] = {}
    for item in media_items:
        diagnosis = item.get("quality_diagnosis") or {}
        score = int(diagnosis.get("score", 0) or 0)
        scores.append(score)
        warnings = list(diagnosis.get("warnings") or [])
        for warning in warnings:
            issue_counts[warning] = issue_counts.get(warning, 0) + 1
        details.append(
            {
                "file": item.get("file", ""),
                "media_type": item.get("media_type", ""),
                "score": score,
                "overall": diagnosis.get("overall", "unknown"),
                "orientation": diagnosis.get("orientation", ""),
                "resolution": diagnosis.get("resolution", {}),
                "warnings": warnings,
                "recommendations": diagnosis.get("recommendations", []),
            }
        )
    average_score = round(sum(scores) / max(1, len(scores)), 2)
    return {
        "media_count": len(media_items),
        "average_score": average_score,
        "overall": "good" if average_score >= 78 else ("check" if average_score >= 55 else "poor"),
        "issue_counts": issue_counts,
        "details": details,
        "summary_note": "업로드 원본 영상/이미지가 숏폼 제작에 적합한지 자동 진단한 결과입니다.",
    }


def _files_matching(media_items: list[dict[str, Any]], predicate: Callable[[dict[str, Any]], bool]) -> list[str]:
    return [str(item.get("file", "")) for item in media_items if predicate(item)]


def build_promo_cut_checklist(
    media_items: list[dict[str, Any]],
    review_available: bool = False,
    event_keywords: list[str] | None = None,
) -> dict[str, Any]:
    event_keywords = event_keywords or []

    def has_tag(item: dict[str, Any], *tags: str) -> bool:
        item_tags = set(item.get("scene_tags") or [])
        return bool(item_tags & set(tags))

    checks = [
        {
            "key": "store_exterior_or_signboard",
            "label": "매장 외관/간판 컷",
            "required": True,
            "why": "처음 보는 사람에게 실제 방문 가능한 매장임을 보여줌",
            "evidence_files": _files_matching(media_items, lambda item: item.get("primary_scene_type") in {"store_exterior", "signboard"} or has_tag(item, "store_front", "location")),
        },
        {
            "key": "food_closeup",
            "label": "완성 메뉴/음식 클로즈업 컷",
            "required": True,
            "why": "F&B 숏폼에서 저장과 클릭을 만드는 핵심 비주얼",
            "evidence_files": _files_matching(media_items, lambda item: item.get("primary_scene_type") == "food_closeup" or item.get("role") == "음식"),
        },
        {
            "key": "cooking_or_motion",
            "label": "조리/움직임 컷",
            "required": True,
            "why": "끓는 장면, 볶는 장면, 담는 장면처럼 영상감을 만드는 컷",
            "evidence_files": _files_matching(media_items, lambda item: item.get("primary_scene_type") == "cooking" or item.get("role") == "조리" or has_tag(item, "boiling")),
        },
        {
            "key": "ingredients",
            "label": "재료/선택대 컷",
            "required": False,
            "why": "신선도, 다양성, 직접 고르는 재미를 보강",
            "evidence_files": _files_matching(media_items, lambda item: item.get("primary_scene_type") == "ingredients" or item.get("role") == "재료" or has_tag(item, "fresh_ingredients")),
        },
        {
            "key": "side_or_combo",
            "label": "사이드/조합 컷",
            "required": False,
            "why": "객단가와 메뉴 추천력을 높이는 조합 포인트",
            "evidence_files": _files_matching(media_items, lambda item: has_tag(item, "combo", "side_menu", "crispy")),
        },
        {
            "key": "takeout_or_finish",
            "label": "포장/마무리 컷",
            "required": False,
            "why": "포장 가능, 방문 후 행동, CTA를 자연스럽게 연결",
            "evidence_files": _files_matching(media_items, lambda item: item.get("primary_scene_type") in {"packaging", "packaging_or_cta"} or item.get("role") == "마무리" or has_tag(item, "takeout")),
        },
        {
            "key": "event_or_benefit",
            "label": "이벤트/혜택 정보",
            "required": False,
            "why": "무료 제공, 리뷰 이벤트 등 방문 이유를 추가",
            "evidence_files": event_keywords,
        },
        {
            "key": "review_source",
            "label": "실제 리뷰 원천",
            "required": False,
            "why": "리뷰반응형 컨셉에서 신뢰감을 주는 근거",
            "evidence_files": ["사용자 제공 리뷰"] if review_available else [],
        },
    ]
    for check in checks:
        check["present"] = bool(check["evidence_files"])
        check["status"] = "ok" if check["present"] else ("missing_required" if check["required"] else "missing_optional")
    required = [check for check in checks if check["required"]]
    coverage_rate = round(sum(1 for check in required if check["present"]) / max(1, len(required)), 3)
    missing_required = [check["label"] for check in checks if check["required"] and not check["present"]]
    missing_optional = [check["label"] for check in checks if not check["required"] and not check["present"]]
    return {
        "coverage_rate": coverage_rate,
        "checks": checks,
        "missing_required_cuts": missing_required,
        "missing_recommended_cuts": missing_optional,
        "auto_compensation_strategy": "필수 컷이 부족하면 자막/스크립트에서 메뉴 포인트와 방문 상황을 더 명확히 설명합니다.",
    }


def apply_cut_aware_concept_compensation(
    concept_scores: dict[str, int],
    promo_cut_checklist: dict[str, Any],
) -> tuple[dict[str, int], dict[str, Any]]:
    adjusted = dict(concept_scores)
    checks = {check.get("key"): check for check in promo_cut_checklist.get("checks", [])}
    adjustments: list[dict[str, Any]] = []

    def add(concept: str, delta: int, reason: str) -> None:
        adjusted[concept] = adjusted.get(concept, 0) + delta
        adjustments.append({"concept": concept, "delta": delta, "reason": reason})

    if not checks.get("store_exterior_or_signboard", {}).get("present"):
        add("위치 강조형", -4, "매장 외관/간판 컷이 없어 위치 강조형을 약하게 보정")
    if not checks.get("food_closeup", {}).get("present"):
        add("메뉴 추천형", -5, "완성 메뉴/음식 클로즈업 컷이 없어 메뉴 추천형을 약하게 보정")
        add("챌린지형", -2, "강한 음식 비주얼 컷이 부족해 챌린지형을 약하게 보정")
    if not checks.get("cooking_or_motion", {}).get("present"):
        add("챌린지형", -4, "조리/움직임 컷이 없어 챌린지형을 약하게 보정")
    if checks.get("side_or_combo", {}).get("present"):
        add("메뉴 추천형", 1, "사이드/조합 컷이 있어 메뉴 추천형을 소폭 강화")
    if checks.get("event_or_benefit", {}).get("present"):
        add("메뉴 추천형", 1, "이벤트/혜택 정보가 있어 메뉴 추천형 CTA를 보강")
    return adjusted, {
        "enabled": True,
        "raw_scores": concept_scores,
        "adjusted_scores": adjusted,
        "adjustments": adjustments,
        "reason": "F&B 홍보 필수 컷의 존재 여부에 따라 컨셉 점수를 보정",
    }


def build_fnb_scene_understanding_summary(media_items: list[dict[str, Any]]) -> dict[str, Any]:
    scene_counts: dict[str, int] = {}
    tag_counts: dict[str, int] = {}
    moments = []
    for item in media_items:
        scene = str(item.get("primary_scene_type") or "unknown")
        scene_counts[scene] = scene_counts.get(scene, 0) + 1
        for tag in item.get("scene_tags") or []:
            tag_counts[tag] = tag_counts.get(tag, 0) + 1
        interpretation = item.get("fnb_scene_interpretation") or {}
        moments.append(
            {
                "file": item.get("file", ""),
                "role": item.get("role", ""),
                "primary_scene_type": scene,
                "scene_tags": item.get("scene_tags", []),
                "context_tags": item.get("context_tags", []),
                "promo_use": interpretation.get("promo_use", ""),
            }
        )
    return {
        "scene_inventory": scene_counts,
        "tag_counts": dict(sorted(tag_counts.items(), key=lambda kv: (-kv[1], kv[0]))),
        "detected_fnb_moments": moments,
        "difference_from_generic_video_ai": [
            "음식 클로즈업, 조리, 재료, 간판, 포장처럼 F&B 홍보에 필요한 장면 단위로 해석",
            "spicy, boiling, crispy, combo 같은 맛/식감/조합 정보는 scene_type이 아니라 scene_tags로 분리",
            "선택된 콘셉트와 자막 문장 생성에 scene_tags를 직접 연결",
        ],
    }


def build_industry_shortform_grammar(
    store_intro: str,
    store_category_main: str,
    store_category_sub: str,
    media_items: list[dict[str, Any]],
    selected_concept: str,
) -> dict[str, Any]:
    food_profile = infer_food_profile(store_intro, store_category_main, store_category_sub, media_items)
    profile_labels = {
        "mara_hotpot": "중식/마라탕",
        "mara_stirfry": "중식/마라샹궈",
        "crispy_chinese": "중식/사이드",
        "donkatsu": "일식/돈카츠",
        "pasta": "양식/파스타",
        "tteokbokki": "분식",
        "cafe_dessert": "카페·디저트",
        "chicken_fastfood": "치킨·패스트푸드",
        "korean_meal": "한식",
        "generic_food": "일반 F&B",
    }
    grammar_by_profile = {
        "mara_hotpot": {
            "scene_priorities": ["끓는 국물", "완성 메뉴 클로즈업", "사이드 조합", "매장/동선"],
            "caption_style": "얼얼함, 국물감, 조합을 짧게 강조",
            "avoid_phrases": ["달달함 참기 가능", "디저트 비주얼"],
        },
        "cafe_dessert": {
            "scene_priorities": ["디저트 비주얼", "음료 컷", "공간 분위기", "입구/외관"],
            "caption_style": "당 충전, 쉬어가기, 사진 찍기 좋은 분위기 중심",
            "avoid_phrases": ["매운맛 도전", "얼얼한 국물"],
        },
        "donkatsu": {
            "scene_priorities": ["바삭한 단면", "플레이팅", "소스/사이드", "매장 분위기"],
            "caption_style": "바삭함, 정갈한 한 끼, 혼밥/점심 상황 중심",
            "avoid_phrases": ["국물 도전", "마라 향"],
        },
        "pasta": {
            "scene_priorities": ["플레이팅", "소스 질감", "공간 분위기", "데이트/식사 상황"],
            "caption_style": "분위기, 소스, 데이트/저녁 상황 중심",
            "avoid_phrases": ["매운맛 챌린지", "밥심"],
        },
        "tteokbokki": {
            "scene_priorities": ["소스/떡 식감", "튀김 조합", "친구와 나누는 컷", "매장/포장"],
            "caption_style": "매콤달달함, 분식 조합, 가벼운 한 끼 중심",
            "avoid_phrases": ["정갈한 코스", "라멘 국물"],
        },
        "korean_meal": {
            "scene_priorities": ["뜨끈한 한 그릇", "반찬/구성", "식사 상황", "매장 분위기"],
            "caption_style": "든든함, 편안함, 점심/가족 식사 중심",
            "avoid_phrases": ["유행 밈 과다", "달달함 참기 가능"],
        },
        "generic_food": {
            "scene_priorities": ["대표 메뉴", "조리/움직임", "공간/방문 맥락", "CTA"],
            "caption_style": "메뉴 매력과 방문 상황을 균형 있게 전달",
            "avoid_phrases": ["음식군과 맞지 않는 맛 표현"],
        },
    }
    grammar = grammar_by_profile.get(food_profile, grammar_by_profile["generic_food"])
    concept_flow = {
        "메뉴 추천형": ["메뉴 고민 상황", "맛/식감 포인트", "조합 또는 혜택", "방문/저장 CTA"],
        "위치 강조형": ["지역/동선 상황", "매장 발견 컷", "대표 메뉴", "자연스러운 방문 CTA"],
        "챌린지형": ["강한 비주얼", "맛/식감 도전 포인트", "한 입 반응", "저장/공유 CTA"],
        "유행 패러디형": ["짧은 후킹", "리듬감 있는 메뉴 컷", "반전/공감 문장", "가벼운 CTA"],
        "리뷰반응형": ["실제 리뷰 근거", "리뷰 포인트", "메뉴 검증 컷", "방문 CTA"],
    }.get(selected_concept, ["후킹", "메뉴 포인트", "방문 맥락", "CTA"])
    return {
        "food_profile": food_profile,
        "industry_label": profile_labels.get(food_profile, "일반 F&B"),
        "selected_concept": selected_concept,
        "scene_priorities": grammar["scene_priorities"],
        "caption_style": grammar["caption_style"],
        "avoid_phrases": grammar["avoid_phrases"],
        "recommended_flow": concept_flow,
        "applied_to_script": True,
    }


def build_single_source_message_contract(script: dict[str, Any], audio_info: dict[str, Any], enable_tts: bool) -> dict[str, Any]:
    srt_texts = get_voiceover_texts(script)
    tts_lines = audio_info.get("tts_lines") or ([] if not enable_tts else srt_texts)
    passed = (not enable_tts and bool(srt_texts)) or (srt_texts == tts_lines)
    return {
        "source_field": "script.voiceover_lines",
        "subtitle_uses_voiceover_lines": True,
        "tts_uses_voiceover_lines": bool(enable_tts),
        "srt_texts": srt_texts,
        "tts_lines": tts_lines,
        "passed": passed,
        "notes": [
            "자막과 TTS는 같은 voiceover_lines를 원천으로 사용",
            "TTS OFF일 때는 같은 문장으로 SRT만 생성",
        ],
    }


def ground_voiceover_lines_to_scenes(script: dict[str, Any], ordered_clips: list[dict[str, Any]], event_keywords: list[str] | None = None) -> dict[str, Any]:
    """Attach each caption/TTS line to a concrete clip or input fact."""
    event_keywords = event_keywords or []
    lines = script.get("voiceover_lines") or []
    grounded = []
    event_terms = ["슬러시", "슬러쉬", "음료", "콜라", "사이다", "무료", "이벤트", "혜택", "서비스"]
    for index, line in enumerate(lines):
        clip = ordered_clips[index % len(ordered_clips)] if ordered_clips else {}
        text = str(line.get("text", ""))
        source_type = "media_scene"
        source_reason = "선택된 컷의 role/scene_tags를 바탕으로 생성"
        is_event_line = any(normalize_text(keyword) in normalize_text(text) for keyword in event_keywords + event_terms)
        if is_event_line:
            event_clip = next(
                (
                    item for item in ordered_clips
                    if "review_event" in (item.get("scene_tags") or [])
                    or any(normalize_text(term) in normalize_text(item.get("file", "")) for term in event_terms)
                ),
                None,
            )
            if event_clip:
                clip = event_clip
            source_type = "store_event_benefit"
            source_reason = "사용자가 입력한 이벤트/혜택 정보 반영"
        line["related_clip_file"] = clip.get("file", "")
        line["related_role"] = clip.get("role", "")
        line["related_scene_type"] = clip.get("primary_scene_type", "")
        line["related_scene_tags"] = clip.get("scene_tags", [])
        line["grounding_source_type"] = source_type
        line["grounding_reason"] = source_reason
        grounded.append(
            {
                "line_index": index + 1,
                "text": text,
                "source_type": source_type,
                "related_clip_file": line.get("related_clip_file", ""),
                "related_role": line.get("related_role", ""),
                "related_scene_type": line.get("related_scene_type", ""),
                "related_scene_tags": line.get("related_scene_tags", []),
                "reason": source_reason,
            }
        )
    script["voiceover_lines"] = lines
    return {
        "enabled": True,
        "grounded_lines": grounded,
        "note": "자막/TTS 문장이 어떤 장면 또는 입력 정보에서 나왔는지 추적",
    }


def build_subtitle_object_safety_summary(media_items: list[dict[str, Any]], industry_grammar: dict[str, Any]) -> dict[str, Any]:
    food_visual_count = sum(1 for item in media_items if item.get("primary_scene_type") in {"food_closeup", "cooking"} or "visual_impact" in (item.get("scene_tags") or []))
    horizontal_count = sum(1 for item in media_items if (item.get("quality_diagnosis") or {}).get("orientation") == "horizontal")
    return {
        "strategy": "lower_third_fixed",
        "font_size": SUBTITLE_FONT_SIZE,
        "center_y_ratio": SUBTITLE_CENTER_Y_RATIO,
        "background_box": False,
        "food_visual_clip_count": food_visual_count,
        "horizontal_source_count": horizontal_count,
        "why": "음식 비주얼을 중앙에 남기고 자막은 lower-third에 고정해 가독성과 피사체 보존을 동시에 고려",
        "industry_caption_style": industry_grammar.get("caption_style", ""),
    }


def parse_reviews(review_text_input: str = "", review_csv_path: str = "") -> list[str]:
    texts: list[str] = []
    if review_text_input.strip():
        for line in re.split(r"[\n\r]+", review_text_input):
            clean = re.sub(r"\s+", " ", line).strip()
            if clean:
                texts.append(clean)
    if review_csv_path:
        path = Path(review_csv_path)
        if path.exists():
            with path.open("r", encoding="utf-8-sig", newline="") as handle:
                reader = csv.DictReader(handle)
                columns = reader.fieldnames or []
                review_column = next((col for col in ["review", "text", "content"] if col in columns), columns[0] if columns else "")
                for row in reader:
                    clean = re.sub(r"\s+", " ", str(row.get(review_column, ""))).strip()
                    if clean:
                        texts.append(clean)
    filtered = []
    for text in texts:
        norm = normalize_text(text)
        if any(normalize_text(word) in norm for word in NEGATIVE_REVIEW_WORDS):
            continue
        if len(text) >= 8:
            filtered.append(text)
    return filtered[:30]


def extract_review_keywords(review_texts: list[str]) -> list[str]:
    counts = {keyword: 0 for keyword in REVIEW_KEYWORD_PATTERNS}
    for text in review_texts:
        norm = normalize_text(text)
        for keyword, patterns in REVIEW_KEYWORD_PATTERNS.items():
            if any(normalize_text(pattern) in norm for pattern in patterns):
                counts[keyword] += 1
    return [keyword for keyword, count in sorted(counts.items(), key=lambda x: (-x[1], x[0])) if count > 0][:5]


def select_review_quote(review_texts: list[str], review_keywords: list[str]) -> dict[str, str]:
    if not review_texts:
        return {"original": "", "trimmed": "", "reason": "리뷰 없음"}
    def score(text: str) -> int:
        score_value = 0
        norm = normalize_text(text)
        score_value += sum(3 for keyword in review_keywords if normalize_text(keyword) in norm)
        score_value += sum(2 for word in ["맛있", "좋", "진", "바삭", "친절", "깔끔", "추천"] if word in norm)
        if 18 <= len(text) <= 90:
            score_value += 2
        return score_value
    selected = sorted(review_texts, key=score, reverse=True)[0]
    sentences = [part.strip() for part in re.split(r"(?<=[.!?。！？요다])\s+", selected) if part.strip()]
    trimmed = " ".join(sentences[:2]) if sentences else selected
    if len(trimmed) > 78:
        trimmed = trimmed[:75].rstrip() + "..."
    return {"original": selected, "trimmed": trimmed, "reason": "긍정 표현과 리뷰 키워드를 포함한 리뷰 선택"}


def score_concepts(
    file_roles: list[dict[str, Any]],
    store_info: dict[str, Any],
    store_intro: str,
    store_category_main: str = "",
    store_category_sub: str = "",
    review_keywords: list[str] | None = None,
    previous_concepts: list[str] | None = None,
) -> dict[str, int]:
    scores = {concept: 0 for concept in CONCEPTS}
    for item in file_roles:
        role = item.get("role")
        scene = item.get("primary_scene_type")
        tags = set(item.get("scene_tags", []))
        if role == "음식" or scene == "food_closeup":
            scores["메뉴 추천형"] += 3
        if role == "조리" or scene == "cooking":
            scores["챌린지형"] += 3
            scores["메뉴 추천형"] += 2
        if role == "오프닝" or scene == "store_exterior":
            scores["위치 강조형"] += 3
        if "spicy" in tags:
            scores["챌린지형"] += 2
        if "boiling" in tags:
            scores["챌린지형"] += 2
            scores["메뉴 추천형"] += 1
        if tags & {"crispy", "combo", "side_menu"}:
            scores["메뉴 추천형"] += 2
        if tags & {"location", "store_front"}:
            scores["위치 강조형"] += 2
        if "visual_impact" in tags:
            scores["유행 패러디형"] += 2
    intro_text = normalize_text(f"{store_intro} {store_category_main} {store_category_sub} {store_info.get('address', '')}")
    if any(keyword in intro_text for keyword in ["왕십리", "근처", "역", "도보", "경희대"]):
        scores["위치 강조형"] += 2
    if any(keyword in intro_text for keyword in ["꿔바로우", "마라탕", "조합"]):
        scores["메뉴 추천형"] += 2
    if any(keyword in intro_text for keyword in ["리뷰", "음료", "이벤트"]):
        scores["리뷰반응형"] += 1
        scores["메뉴 추천형"] += 1
    if review_keywords:
        scores["리뷰반응형"] += 5
    else:
        scores["리뷰반응형"] = 0
    for concept in previous_concepts or []:
        if concept in scores:
            scores[concept] -= 5
    return scores


def select_shortsmong_concept(
    mode: str,
    manual_concept: str,
    concept_scores: dict[str, int],
    review_available: bool = False,
    previous_concepts: list[str] | None = None,
) -> dict[str, Any]:
    available = [concept for concept in CONCEPTS if concept != "리뷰반응형" or review_available]
    previous_concepts = previous_concepts or []
    fallback_used = False
    fallback_reason = ""
    if mode == "manual" and manual_concept:
        if manual_concept == "리뷰반응형" and not review_available:
            fallback_used = True
            fallback_reason = "리뷰 데이터가 없어 리뷰반응형을 자동 선택으로 대체"
        elif manual_concept in CONCEPTS:
            return {
                "selected_concept": manual_concept,
                "concept_scores": concept_scores,
                "concept_reason": f"사용자가 {manual_concept} 컨셉을 직접 선택",
                "concept_mode": "manual",
                "fallback_used": False,
                "fallback_reason": "",
                "previous_concept_penalty_applied": bool(previous_concepts),
            }
    if mode == "random":
        fallback_used = True
        fallback_reason = "랜덤형은 현재 UI/파이프라인에서 제외되어 자동 선택으로 대체"
    selected = max(available, key=lambda c: concept_scores.get(c, -999))
    return {
        "selected_concept": selected,
        "concept_scores": concept_scores,
        "concept_reason": "역할, scene_tags, 매장소개, 리뷰 키워드 점수 합산 결과 최고점",
        "concept_mode": "auto" if not fallback_used else "auto_fallback",
        "fallback_used": fallback_used,
        "fallback_reason": fallback_reason,
        "previous_concept_penalty_applied": bool(previous_concepts),
    }


def order_selected_clips_by_concept(selected: list[dict[str, Any]], selected_concept: str) -> list[dict[str, Any]]:
    order_map = {
        "메뉴 추천형": ["재료", "조리", "음식", "음식", "오프닝", "마무리", "인터뷰"],
        "위치 강조형": ["오프닝", "오프닝", "음식", "조리", "마무리", "재료", "인터뷰"],
        "챌린지형": ["조리", "음식", "조리", "음식", "오프닝", "마무리", "재료"],
        "유행 패러디형": ["음식", "조리", "오프닝", "음식", "조리", "마무리", "재료"],
        "리뷰반응형": ["음식", "조리", "음식", "오프닝", "마무리", "재료", "인터뷰"],
    }
    desired = order_map.get(selected_concept, ["오프닝", "재료", "조리", "음식", "인터뷰", "마무리"])
    remaining = selected[:]
    ordered: list[dict[str, Any]] = []
    for role in desired:
        match = next((item for item in remaining if item.get("role") == role), None)
        if match:
            ordered.append(match)
            remaining.remove(match)
    ordered.extend(remaining)
    if selected_concept == "유행 패러디형":
        deduped = []
        leftovers = ordered[:]
        last_role = ""
        while leftovers:
            pick = next((item for item in leftovers if item.get("role") != last_role), leftovers[0])
            deduped.append(pick)
            leftovers.remove(pick)
            last_role = pick.get("role", "")
        ordered = deduped
    return ordered[:MAX_CLIPS]


def refine_clip_order_with_industry_grammar(
    ordered: list[dict[str, Any]],
    selected_concept: str,
    industry_grammar: dict[str, Any],
) -> list[dict[str, Any]]:
    """Make the cut flow feel native to the detected food category."""
    food_profile = industry_grammar.get("food_profile", "generic_food")
    flow_by_profile = {
        "mara_hotpot": {
            "메뉴 추천형": ["조리", "음식", "재료", "음식", "오프닝", "마무리"],
            "챌린지형": ["조리", "음식", "조리", "재료", "음식", "오프닝"],
        },
        "cafe_dessert": {
            "메뉴 추천형": ["오프닝", "음식", "조리", "음식", "마무리", "재료"],
            "유행 패러디형": ["음식", "오프닝", "음식", "조리", "마무리", "재료"],
        },
        "donkatsu": {
            "메뉴 추천형": ["조리", "음식", "음식", "오프닝", "마무리", "재료"],
            "챌린지형": ["조리", "음식", "조리", "음식", "오프닝", "마무리"],
        },
        "korean_meal": {
            "메뉴 추천형": ["음식", "재료", "조리", "음식", "오프닝", "마무리"],
            "위치 강조형": ["오프닝", "음식", "재료", "조리", "마무리", "음식"],
        },
    }
    desired = flow_by_profile.get(food_profile, {}).get(selected_concept)
    if not desired:
        return ordered
    remaining = ordered[:]
    refined: list[dict[str, Any]] = []
    for role in desired:
        match = next((item for item in remaining if item.get("role") == role), None)
        if match:
            refined.append(match)
            remaining.remove(match)
    refined.extend(remaining)
    return refined[:MAX_CLIPS]


def build_script_prompt(
    ordered_clips: list[dict[str, Any]],
    store_info: dict[str, Any],
    store_intro: str,
    selected_concept: str,
    concept_reason: str,
    target_age: str,
    video_tone: str,
    store_category_main: str,
    store_category_sub: str,
    review_keywords: list[str],
    selected_review_quote: dict[str, str],
) -> str:
    scene_lines = "\n".join(
        f"- {i+1}. role={item['role']}, primary_scene_type={item['primary_scene_type']}, scene_tags={item['scene_tags']}, file={item['file']}"
        for i, item in enumerate(ordered_clips)
    )
    return f"""너는 F&B 매장 홍보 숏폼 전문 작가다. JSON만 출력한다.
매장명: {store_info.get('name')}
매장소개: {store_intro}
카테고리: {store_category_main} / {store_category_sub}
선택 컨셉: {selected_concept}
컨셉 선택 이유: {concept_reason}
타겟: {target_age}
영상 톤: {video_tone}
리뷰 키워드: {review_keywords}
선택 리뷰 인용: {selected_review_quote.get('trimmed', '')}

장면 목록:
{scene_lines}

컨셉별 가이드:
- 메뉴 추천형: 대표 메뉴, 맛 포인트, 조합, 식사 상황을 자연스럽게 추천. 메뉴명 반복 금지.
- 위치 강조형: 지역/동선/방문 상황을 강조하되 "위치"라는 단어 반복 금지.
- 챌린지형: 메뉴 성격에 맞는 도전 포인트를 사용. 매운 음식이 아니면 매운맛 표현 금지.
- 유행 패러디형: 짧고 리듬감 있게. 특정 밈 복제 없이 숏폼 말투만 참고.
- 리뷰반응형: 실제 리뷰가 있을 때만 후기/리뷰 표현 사용. 없는 내용을 꾸미지 않기.

규칙:
- 컨셉이 자막 문장에서 확실히 드러나야 한다.
- 같은 표현 반복 금지.
- 같은 핵심 명사는 전체 5문장 중 2회 이하 권장.
- 매장소개의 이벤트/혜택은 있으면 1문장에 자연스럽게 반영한다.
- 20대/직장인/50대 이상 등 타겟 말투를 다르게 적용한다.
- 과한 AI 광고문구 금지.
- 매장명 변형 금지.
- 이모티콘 금지.
- voiceover_lines는 4~5개, 각 text는 8~18자 권장.

출력 형식:
{{
  "intro_title": "{store_info.get('name')}",
  "intro_sub": "짧은 후킹 문구",
  "sections": [
    {{"role":"조리","sentences":["자막 문장"]}}
  ],
  "voiceover_lines": [
    {{"time":"0~4초","text":"자막/TTS 공통 문장","role":"조리"}}
  ],
  "hashtags": ["#맛집", "#쇼츠몽"]
}}"""


def call_openrouter_script(prompt: str, openrouter_api_key: str) -> dict[str, Any] | None:
    if not openrouter_api_key:
        return None
    payload = {
        "model": os.getenv("OPENROUTER_SCRIPT_MODEL", "openai/gpt-4o-mini"),
        "messages": [
            {"role": "system", "content": "너는 F&B 숏폼 광고 전문 PD다. 반드시 JSON만 출력한다."},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.7,
        "max_tokens": 900,
    }
    req = Request(
        "https://openrouter.ai/api/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {openrouter_api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(req, timeout=45) as response:
            raw = json.loads(response.read().decode("utf-8"))
        content = raw["choices"][0]["message"]["content"].replace("```json", "").replace("```", "").strip()
        match = re.search(r"\{[\s\S]*\}", content)
        if not match:
            return None
        return json.loads(match.group())
    except Exception:
        return None


# Add new food/category wording here. Each profile keeps the same slot names so
# concept templates can assemble lines without caring about the exact cuisine.
FOOD_COPY_BANK = {
    "mara_hotpot": {
        "default_menu": "마라탕",
        "menu_hook": ["오늘은 얼얼한 한 그릇", "{menu1} 당기는 날", "국물 있는 메뉴 찾는다면", "{menu1} 한 그릇으로 채우기"],
        "taste": ["얼얼한 국물부터 시작", "재료 고르는 재미까지", "진한 국물이 포인트", "입맛 깨우는 얼얼함", "한 입 먹으면 국물 생각"],
        "combo": ["{combo}", "바삭한 {side_menu}까지 같이", "{menu1}에 사이드까지", "국물과 바삭함 같이", "재료 듬뿍 골라 먹기"],
        "visual": ["보글보글 비주얼 먼저", "국물 색부터 강렬함", "재료 가득한 한 그릇", "뜨끈한 장면부터 식욕 자극"],
        "occasion": ["수업 끝나고 든든하게", "점심에 한 그릇 채우기", "친구랑 재료 고르는 재미", "혼자 와도 든든한 메뉴"],
        "challenge": ["얼얼함 한 입 도전", "{menu1} 참기 가능?", "매운맛 단계 올려보기", "국물 한 숟갈부터 도전"],
        "trend": ["요즘 끌리는 얼얼한 맛", "이 조합 은근 중독", "마라 좋아하면 그냥 저장", "한 번 보면 국물 생각"],
        "soft_cta": ["오늘 마라 땡길 때 저장", "{local_area} 갈 때 기억하기", "다음 한 끼 후보로 저장"],
    },
    "mara_stirfry": {
        "default_menu": "마라샹궈",
        "menu_hook": ["볶음 마라 당기는 날", "{menu1}로 강하게 시작", "국물 말고 볶음으로", "{menu1} 한 접시 추천"],
        "taste": ["입에 감기는 마라 향", "볶아낸 매운맛이 포인트", "재료마다 양념이 착 붙음", "강한 풍미로 한 입 더"],
        "combo": ["{combo}", "매운 볶음에 사이드까지", "재료 조합으로 맛이 달라짐", "{side_menu} 곁들이면 더 든든"],
        "visual": ["윤기 도는 볶음 비주얼", "매콤한 색감부터 강렬함", "센 불 향이 느껴지는 장면", "한 접시 가득한 존재감"],
        "occasion": ["저녁에 매콤하게 채우기", "친구랑 나눠 먹기 좋음", "퇴근 후 강한 맛이 필요할 때"],
        "challenge": ["볶음 마라 도전 시작", "이 매운맛 감당 가능?", "한 입부터 강하게", "마라 향 참기 가능?"],
        "trend": ["요즘 볶음 마라 끌림", "이 맛 조합 저장각", "한 접시로 분위기 전환", "짧게 봐도 강한 메뉴"],
        "soft_cta": ["매콤한 한 끼로 저장", "{local_area} 갈 때 떠올리기", "다음 메뉴 후보로 체크"],
    },
    "crispy_chinese": {
        "default_menu": "꿔바로우",
        "menu_hook": ["바삭한 사이드 당길 때", "{menu1} 한 접시로 시작", "쫀득바삭한 메뉴 찾는다면", "오늘은 바삭한 한 입"],
        "taste": ["겉은 바삭 속은 쫀득", "소스까지 같이 먹기 좋음", "바삭함이 살아있는 한 입", "달콤새콤하게 입맛 정리"],
        "combo": ["{combo}", "{menu1} 하나로도 충분", "메인 옆에 두면 딱 좋음", "같이 먹을수록 좋은 사이드"],
        "visual": ["튀김 결이 먼저 보임", "소스 윤기까지 식욕 자극", "한 입 크기부터 만족", "바삭한 비주얼이 포인트"],
        "occasion": ["친구랑 나눠 먹기 좋음", "메뉴 하나 더할 때 딱", "점심에도 저녁에도 잘 맞음"],
        "challenge": ["바삭함 참기 가능?", "한 조각 더 도전", "쫀득한 식감 체크", "소스 찍먹 부먹 고민 시작"],
        "trend": ["이 바삭함은 저장각", "사이드로 끝내기 아까움", "한 번 먹으면 계속 생각", "오늘 조합에 꼭 넣기"],
        "soft_cta": ["바삭한 메뉴로 저장", "다음 주문에 같이 담기", "{local_area} 갈 때 곁들이기"],
    },
    "donkatsu": {
        "default_menu": "돈카츠",
        "menu_hook": ["바삭한 점심 찾는다면", "{menu1}로 든든하게", "오늘은 깔끔한 한 접시", "튀김옷부터 기대되는 메뉴"],
        "taste": ["바삭한 튀김옷이 포인트", "두툼한 한 조각으로 든든", "소스와 같이 깔끔하게", "씹는 맛이 확실한 한 끼"],
        "combo": ["{combo}", "밥이랑 같이 든든하게", "사이드까지 맞추면 완성", "한 접시 구성이 깔끔함"],
        "visual": ["결이 살아있는 튀김", "접시 위에서 바로 눈길", "잘라낸 단면까지 든든", "바삭한 색감이 포인트"],
        "occasion": ["점심 메뉴로 실패 적음", "혼밥으로도 편한 메뉴", "퇴근 후 든든하게 먹기", "깔끔하게 한 끼 채우기"],
        "challenge": ["바삭함 한 입 도전", "두툼한 한 조각 체크", "끝까지 바삭한지 보기", "소스 조합까지 도전"],
        "trend": ["요즘 점심 후보로 저장", "깔끔한 한 접시 찾았다", "바삭한 메뉴는 못 지나침", "이 한 끼 꽤 든든함"],
        "soft_cta": ["오늘 점심 후보로 저장", "{local_area} 갈 때 들러보기", "든든한 한 끼로 기억"],
    },
    "pasta": {
        "default_menu": "파스타",
        "menu_hook": ["오늘은 소스 있는 한 접시", "{menu1} 당기는 날", "분위기 있는 한 끼 찾는다면", "가볍게 즐기는 파스타"],
        "taste": ["소스가 면에 잘 배어듦", "고소한 풍미가 포인트", "부담 없이 먹기 좋은 맛", "한 입마다 소스가 진함"],
        "combo": ["{combo}", "샐러드랑 같이 먹기 좋음", "음료까지 곁들이면 완성", "사이드와 맞추기 좋은 메뉴"],
        "visual": ["접시 위 색감이 먼저", "돌돌 말리는 면 비주얼", "소스 윤기부터 눈길", "사진 찍기 좋은 한 접시"],
        "occasion": ["약속 있는 날 무난하게", "데이트 메뉴로도 괜찮음", "점심에 가볍게 즐기기", "분위기 전환하기 좋은 메뉴"],
        "challenge": ["소스 조합 도전", "꾸덕함 체크 시작", "한 입 먹고 취향 확인", "오늘은 파스타 도전"],
        "trend": ["요즘 이런 한 접시 좋음", "분위기까지 챙기는 메뉴", "사진보다 맛이 궁금한 접시", "오늘 피드에 올릴 한 끼"],
        "soft_cta": ["다음 약속 메뉴로 저장", "{local_area}에서 한 접시 기억", "가볍게 먹을 날 체크"],
    },
    "tteokbokki": {
        "default_menu": "떡볶이",
        "menu_hook": ["매콤달콤 분식 당길 때", "{menu1} 먹고 싶은 날", "오늘 간식은 이걸로", "분식 생각나는 순간"],
        "taste": ["매콤달콤한 소스가 포인트", "쫄깃한 식감이 살아있음", "한 입 먹으면 계속 손이 감", "소스 찍어 먹는 재미"],
        "combo": ["{combo}", "튀김까지 같이 먹기", "순대랑 곁들이면 든든", "분식 조합으로 완성"],
        "visual": ["빨간 소스 비주얼 먼저", "쫄깃한 떡이 가득", "소스 윤기부터 식욕 자극", "한 컵으로도 강한 존재감"],
        "occasion": ["친구랑 나눠 먹기 좋음", "수업 끝나고 간단하게", "퇴근 후 간식으로 딱", "출출할 때 빠르게"],
        "challenge": ["매콤함 한 입 도전", "소스까지 싹 찍기", "쫄깃함 참기 가능?", "분식 조합 도전"],
        "trend": ["이 조합은 못 지나침", "오늘 분식각 제대로", "짧게 봐도 매콤함", "요즘 간식 후보"],
        "soft_cta": ["간식 당길 때 저장", "{local_area} 갈 때 들르기", "분식 생각날 때 기억"],
    },
    "cafe_dessert": {
        "default_menu": "커피",
        "menu_hook": ["잠깐 쉬어갈 곳 찾는다면", "{menu1} 한 잔 필요한 순간", "달달한 휴식이 필요할 때", "오늘은 가볍게 카페 타임"],
        "taste": ["고소한 향으로 시작", "달달하게 기분 전환", "한 입에 쉬어가는 느낌", "음료와 디저트 조합이 포인트"],
        "combo": ["{combo}", "디저트까지 같이", "커피와 달달함 조합", "가볍게 곁들이기 좋음"],
        "visual": ["잔 위 비주얼부터 깔끔", "디저트 색감이 눈길", "사진 남기기 좋은 한 컷", "테이블 위 분위기 완성"],
        "occasion": ["수업 사이 잠깐 쉬기", "작업 전 리듬 잡기", "친구 기다릴 때 들르기", "혼자 쉬어가기 좋음"],
        "challenge": ["달달함 충전 도전", "오늘 메뉴 새로 도전", "디저트 조합 체크", "한 잔으로 기분 전환"],
        "trend": ["요즘 쉬어가기 좋은 곳", "피드에 남기기 좋은 한 컷", "잠깐 들러도 기분 전환", "이 분위기 저장각"],
        "soft_cta": ["쉬고 싶은 날 저장", "{local_area} 갈 때 들러보기", "다음 카페 후보로 기억"],
    },
    "chicken_fastfood": {
        "default_menu": "치킨",
        "menu_hook": ["바삭한 저녁 찾는다면", "{menu1} 당기는 날", "오늘은 치킨으로 정리", "야식 후보 바로 이거"],
        "taste": ["바삭한 튀김이 포인트", "짭짤한 한 입이 당김", "소스 조합까지 재밌음", "뜨거울 때 먹기 좋은 맛"],
        "combo": ["{combo}", "사이드까지 같이", "음료랑 곁들이기 좋음", "나눠 먹기 좋은 조합"],
        "visual": ["튀김 색부터 바삭함", "한 조각 비주얼이 먼저", "소스 윤기까지 눈길", "상자 열자마자 식욕 자극"],
        "occasion": ["퇴근 후 나눠 먹기", "친구랑 야식으로 딱", "주말 저녁 메뉴 후보", "혼자 먹어도 든든함"],
        "challenge": ["바삭함 참기 가능?", "한 조각 더 도전", "소스 조합까지 체크", "오늘 야식 도전"],
        "trend": ["이 바삭함은 저장", "오늘 저녁 후보 확정", "치킨은 늘 이유가 있음", "짧게 봐도 배고픈 컷"],
        "soft_cta": ["오늘 저녁 후보로 저장", "{local_area} 갈 때 포장하기", "야식 생각날 때 기억"],
    },
    "korean_meal": {
        "default_menu": "한 끼",
        "menu_hook": ["든든한 밥 한 끼", "오늘은 편한 한식", "속 편한 메뉴 찾는다면", "집밥 느낌 필요한 날"],
        "taste": ["따뜻하게 채우는 맛", "반찬까지 같이 든든", "익숙해서 더 편한 메뉴", "한 숟갈부터 안정감"],
        "combo": ["{combo}", "밥이랑 같이 든든하게", "반찬 조합까지 체크", "한 상으로 깔끔하게"],
        "visual": ["한 상 차림이 든든", "따뜻한 김이 먼저", "정갈한 접시가 눈길", "먹기 전부터 편한 비주얼"],
        "occasion": ["점심에 편하게 먹기", "혼밥으로도 부담 없음", "가족이랑 오기 좋음", "바쁜 날 빠르게 한 끼"],
        "challenge": ["든든함 한 입 체크", "오늘 한식으로 도전", "반찬 조합까지 보기", "한 그릇 비우기 도전"],
        "trend": ["요즘엔 이런 한 끼가 좋음", "자극보다 든든함", "편하게 먹는 메뉴가 최고", "오늘 밥 메뉴로 저장"],
        "soft_cta": ["든든한 한 끼로 저장", "{local_area}에서 밥 생각날 때", "다음 점심 후보로 기억"],
    },
    "generic_food": {
        "default_menu": "오늘 메뉴",
        "menu_hook": ["오늘 메뉴 고민된다면", "한 끼 제대로 채우기", "지금 먹기 좋은 메뉴", "가볍게 들러 먹기"],
        "taste": ["맛 포인트부터 체크", "한 입에 분위기 확인", "먹기 전부터 기대되는 장면", "든든하게 채우는 맛"],
        "combo": ["{combo}", "같이 먹기 좋은 조합", "메뉴 구성이 깔끔함", "한 끼로 충분한 구성"],
        "visual": ["비주얼부터 눈길", "접시 위에서 먼저 끌림", "짧은 컷에도 먹음직함", "보기만 해도 메뉴 고민 끝"],
        "occasion": ["점심에도 저녁에도 괜찮음", "친구랑 들르기 좋음", "혼자 와도 부담 없음", "바쁜 날 한 끼로 좋음"],
        "challenge": ["한 입 먼저 도전", "오늘 메뉴 새로 도전", "비주얼 참기 가능?", "맛 포인트 체크"],
        "trend": ["요즘 이런 한 끼 좋음", "이 메뉴 기억해두기", "짧게 봐도 끌리는 맛", "다음 메뉴 후보"],
        "soft_cta": ["다음 한 끼로 저장", "{local_area} 갈 때 기억하기", "오늘 메뉴 후보로 체크"],
    },
}


CONCEPT_COPY_BANK = {
    "메뉴 추천형": {
        "hook": ["오늘 메뉴 고민 끝", "{menu1} 생각나는 날", "든든한 한 끼 찾는다면", "지금 먹기 좋은 {menu1}", "한 그릇으로 충분한 날"],
        "point": ["대표 메뉴부터 체크", "맛 포인트만 빠르게", "오늘은 이 조합 추천", "메뉴 선택 쉽게 끝내기", "처음이면 이 메뉴부터"],
        "benefit": ["{event}도 같이 챙기기", "메뉴 먹고 {event}", "{event}까지 더해짐", "오늘 한 끼에 {event}", "맛 보고 {event} 체크"],
        "cta": ["오늘 메뉴 후보로 저장", "다음 한 끼로 기억", "{local_area} 갈 때 먹어보기", "먹고 싶은 날 바로 체크"],
    },
    "위치 강조형": {
        "hook": ["{local_area}에서 한 끼 찾을 때", "{local_area} 지나갈 때 생각나는 곳", "{local_area}에서 뭐 먹지", "{local_area} 지나가다 들르기", "{local_area} 약속 전후 한 끼"],
        "point": ["동선에 넣기 좋은 한 끼", "멀리 안 가도 든든하게", "친구 만나기 전 들르기 좋음", "혼자 들러도 부담 없음", "오늘 길목에 넣기 좋은 메뉴"],
        "benefit": ["들르는 김에 {event}", "{local_area} 갈 때 {event}", "가볍게 먹고 {event}", "한 끼 먹고 {event}", "지나갈 때 {event}도 체크"],
        "cta": ["근처 갈 일 있으면 저장", "다음 동선에 넣어두기", "생각날 때 바로 들르기", "오늘 한 끼 후보로 기억", "{local_area} 갈 때 떠올리기"],
    },
    "챌린지형": {
        "hook": ["이 비주얼 참기 가능?", "오늘 한 입 도전", "매운맛 도전 시작", "{menu1} 참기 가능?", "첫 입부터 강하게"],
        "point": ["한 입 먹고 반응 체크", "끝까지 먹을 수 있을까", "얼얼함 올라오는 순간", "비주얼부터 도전각", "맛의 존재감이 확실함"],
        "benefit": ["도전하고 {event}", "매운맛 뒤에 {event}", "한 입 도전 후 {event}", "먹고 나서 {event}까지", "{event}로 마무리"],
        "cta": ["도전할 사람 저장", "같이 도전할 친구 태그", "오늘 도전 메뉴로 체크", "한 입 도전하러 가기", "매운맛 당길 때 기억"],
    },
    "유행 패러디형": {
        "hook": ["이거 나만 이제 알았어?", "이 조합 모르면 손해", "요즘 이런 한 끼 어때", "짧게 봐도 저장각", "오늘 이 메뉴 주목"],
        "point": ["한 번 보면 계속 생각남", "이 조합 꽤 괜찮음", "알고 나면 또 찾는 맛", "피드에 남기기 좋은 한 컷", "지금 저장해둘 메뉴"],
        "benefit": ["근데 {event}까지?", "{event} 이건 못 지나침", "먹고 {event} 챙기기", "이 조합에 {event} 추가", "{event}까지 있으면 저장각"],
        "cta": ["다음 메뉴로 저장", "오늘 이 조합 기억", "친구한테 공유하기", "나중에 보려고 저장", "{local_area} 갈 때 꺼내보기"],
    },
    "리뷰반응형": {
        "hook": ["손님들이 말한 포인트", "리뷰에서 자주 보인 말", "먹어본 사람들이 남긴 포인트", "후기로 먼저 보는 맛", "실제 리뷰 포인트"],
        "point": ["리뷰로 확인한 조합", "많이 언급된 맛 포인트", "후기에서 보인 장점", "손님들이 기억한 이유", "먹어본 사람들의 한마디"],
        "benefit": ["후기 보고 {event}도 체크", "방문 전에 {event} 확인", "리뷰 포인트에 {event}까지", "먹어보고 {event} 챙기기", "후기처럼 먹고 {event}"],
        "cta": ["리뷰 포인트 보고 저장", "궁금하면 직접 확인", "다음 방문 후보로 체크", "후기 보고 끌리면 저장", "맛 포인트 기억해두기"],
    },
}


def extend_unique(target: list[str], values: list[str]) -> None:
    for value in values:
        if value not in target:
            target.append(value)


extend_unique(CONCEPT_COPY_BANK["메뉴 추천형"]["hook"], ["오늘 한 끼는 이걸로", "먹고 싶은 포인트만 모아보기", "{combo} 기억해두기", "입맛 당기는 순간"])
extend_unique(CONCEPT_COPY_BANK["메뉴 추천형"]["point"], ["식감부터 조합까지 체크", "사이드까지 같이 가면 완성", "고민 줄여주는 한 끼", "처음 와도 고르기 쉬움"])
extend_unique(CONCEPT_COPY_BANK["메뉴 추천형"]["benefit"], ["식사 끝에 {event}", "{event}까지 자연스럽게", "입가심까지 챙기는 한 끼", "먹고 나서 {event}"])
extend_unique(CONCEPT_COPY_BANK["메뉴 추천형"]["benefit"], ["식사 끝엔 {event}", "메뉴 먹고 {event}", "한 끼에 {event}까지", "입가심은 {event}", "마지막에 {event}"])
extend_unique(CONCEPT_COPY_BANK["메뉴 추천형"]["cta"], ["오늘 먹을 후보로 기억", "다음 약속 메뉴로 체크", "이 조합 생각나면 들르기", "한 끼 고민될 때 꺼내기"])

extend_unique(CONCEPT_COPY_BANK["위치 강조형"]["hook"], ["이 주변에서 뭐 먹지 싶을 때", "{local_area} 밥집 찾는 날", "지나가다 보이면 떠오를 곳", "오늘 동선에 넣기 좋은 곳"])
extend_unique(CONCEPT_COPY_BANK["위치 강조형"]["point"], ["약속 전후로 들르기 좋음", "수업 끝나고 먹기 좋은 한 끼", "퇴근길에 부담 없이", "멀리 안 가도 만족"])
extend_unique(CONCEPT_COPY_BANK["위치 강조형"]["benefit"], ["들른 김에 {event}", "한 끼 먹고 {event}", "동선 안에서 {event}", "가까이서 {event}까지"])
extend_unique(CONCEPT_COPY_BANK["위치 강조형"]["benefit"], ["근처 들렀다면 {event}", "식사 후 {event}도 확인", "오늘 동선에 {event}까지", "지나는 길에 {event}", "가볍게 들러 {event}"])
extend_unique(CONCEPT_COPY_BANK["위치 강조형"]["cta"], ["길목에 기억해두기", "근처 갈 때 떠올리기", "오늘 코스에 넣어두기", "다음 방문 후보로 체크"])

extend_unique(CONCEPT_COPY_BANK["챌린지형"]["hook"], ["이 한 입 자신 있어?", "강한 비주얼 들어갑니다", "참을 수 있으면 인정", "오늘 도전 메뉴 등장"])
extend_unique(CONCEPT_COPY_BANK["챌린지형"]["point"], ["한 입 뒤에 바로 반응 옴", "비주얼부터 이미 강함", "식감까지 존재감 확실", "끝까지 먹으면 성공"])
extend_unique(CONCEPT_COPY_BANK["챌린지형"]["benefit"], ["마무리는 {event}", "강하게 먹고 {event}", "도전 끝에 {event}", "한 입 뒤엔 {event}"])
extend_unique(CONCEPT_COPY_BANK["챌린지형"]["benefit"], ["얼얼한 뒤엔 {event}", "매운맛 뒤에 {event}", "도전하고 {event}", "입가심은 {event}", "마지막은 {event}"])
extend_unique(CONCEPT_COPY_BANK["챌린지형"]["cta"], ["오늘 도전 후보로 기억", "자신 있으면 체크", "같이 도전할 사람 찾기", "이 비주얼 다시 보기"])

extend_unique(CONCEPT_COPY_BANK["유행 패러디형"]["hook"], ["이런 곳이 있었다고?", "오늘 저녁은 이거다", "그냥 지나치면 아쉬움", "알고 나면 또 찾을 맛"])
extend_unique(CONCEPT_COPY_BANK["유행 패러디형"]["point"], ["짧게 봐도 이미 끌림", "이 컷 하나로 설명 끝", "생각보다 더 괜찮은 조합", "오늘 저장할 이유 생김"])
extend_unique(CONCEPT_COPY_BANK["유행 패러디형"]["benefit"], ["거기에 {event}까지?", "{event} 있으면 더 좋지", "마무리로 {event}", "이 흐름에 {event}까지"])
extend_unique(CONCEPT_COPY_BANK["유행 패러디형"]["benefit"], ["이 와중에 {event}까지", "{event}까지 챙기면 완성", "마지막에 {event}면 됐다", "먹고 {event} 챙기는 흐름", "{event} 이건 기억"])
extend_unique(CONCEPT_COPY_BANK["유행 패러디형"]["cta"], ["나중에 찾으려고 기억", "친구한테 슬쩍 공유", "오늘 피드용 후보", "다음 한 끼로 킵"])

extend_unique(CONCEPT_COPY_BANK["리뷰반응형"]["hook"], ["후기에서 먼저 보인 포인트", "먹어본 사람들이 남긴 말", "리뷰에서 반복된 이유", "방문 전 체크할 포인트"])
extend_unique(CONCEPT_COPY_BANK["리뷰반응형"]["point"], ["자주 나온 표현만 모으면", "실제 후기 흐름대로 보기", "많이 언급된 장점", "먹어본 사람이 기억한 부분"])
extend_unique(CONCEPT_COPY_BANK["리뷰반응형"]["benefit"], ["후기 확인하고 {event}", "방문하면 {event}도 확인", "리뷰 포인트 보고 {event}", "먹고 난 뒤 {event}"])
extend_unique(CONCEPT_COPY_BANK["리뷰반응형"]["benefit"], ["후기 보고 {event}까지", "리뷰 포인트에 {event}", "방문 전 {event} 체크", "먹고 나서 {event}도 확인", "포인트 보고 {event} 챙기기"])
extend_unique(CONCEPT_COPY_BANK["리뷰반응형"]["cta"], ["후기 보고 궁금하면 체크", "직접 확인할 후보로 저장", "리뷰 포인트만 기억", "다음 방문 때 확인"])


TARGET_TONE_BANK = {
    "20s": ["친구랑 같이 가기 좋음", "오늘 피드에 남길 한 컷", "가볍게 들러도 만족", "공감되는 맛 조합"],
    "30_40": ["점심시간에 부담 없이", "퇴근길에 든든하게", "바쁜 날 빠르게 채우기", "깔끔하게 한 끼 해결"],
    "50_plus": ["처음이어도 부담 없이", "천천히 즐기기 좋은 맛", "낯설어도 편하게 한 입", "가볍게 경험해보기 좋음"],
    "family": ["같이 먹기 좋은 구성", "여럿이 나눠 먹기 좋음", "취향대로 고르기 좋음", "가족끼리 편하게"],
    "default": ["혼자 와도 부담 없음", "친구랑 들르기 좋음", "오늘 한 끼로 충분", "가볍게 들르기 좋음"],
}


SCRIPT_TEMPLATE_BANK_SOURCE = "shortsmong_script_template_bank.docx 중심 문장 뱅크"


def apply_word_template_bank_overrides() -> None:
    """Use the Word template bank as the main wording source while keeping assembly logic."""
    CONCEPT_COPY_BANK.update(
        {
            "메뉴 추천형": {
                "hook": [
                    "오늘 {meal_context} 고민이면 이 조합",
                    "{combo}이면 충분",
                    "한 끼 제대로 채우고 싶을 때",
                    "메뉴 고민 길어질 때 꺼내기 좋은 선택",
                    "오늘은 가볍게 말고 제대로 먹는 날",
                    "{main_menu} 먹을 날엔 여기 먼저 생각남",
                    "점심 메뉴 고민될 때 꺼내기 좋은 선택",
                    "국물부터 당기는 날엔 이 한 그릇",
                    "바삭한 사이드까지 같이 가면 완성",
                    "오늘 한 끼, 이 조합이면 충분",
                    "처음이면 이 조합부터 시작",
                    "먹고 싶은 포인트가 딱 모인 한 끼",
                    "든든하게 먹고 싶은 날",
                    "혼자 먹어도 아쉽지 않은 구성",
                    "여럿이 나눠 먹기 좋은 조합",
                    "오늘 메뉴 선택은 어렵게 가지 않기",
                    "한 그릇으로 기분 전환",
                    "식감까지 챙기고 싶은 날",
                    "사이드까지 챙겨야 완성",
                    "메뉴 고르기 어려울 때 기억",
                ],
                "point": [
                    "{taste_point} 좋아하면 여기 체크",
                    "이 조합은 한 번 먹으면 기억남",
                    "{main_menu}에 {sub_menu}까지 가면 완성",
                    "이 메뉴는 기본값으로 저장",
                    "맛 포인트만 빠르게 체크",
                    "처음이면 이 메뉴부터",
                    "국물과 사이드 균형이 좋음",
                    "한 입마다 조합이 살아남",
                    "바삭함까지 더하면 만족감 올라감",
                    "취향대로 골라 먹는 재미",
                    "가볍게 먹어도 든든함은 남음",
                    "먹을수록 생각나는 조합",
                    "대표 메뉴부터 차근차근",
                    "사이드까지 같이 먹으면 더 좋음",
                    "맛있는 조합은 멀리 안 돌아감",
                    "한 끼 안에서 식감까지 해결",
                    "메인과 사이드 흐름이 자연스러움",
                    "익숙한 맛이라 더 손이 감",
                    "처음 방문해도 고르기 쉬운 메뉴",
                    "오늘 메뉴 후보로 충분함",
                ],
                "benefit": [
                    "{event}",
                    "식사 끝엔 {event}",
                    "메뉴 먹고 {event}",
                    "입가심은 {event}",
                    "한 끼에 {event}까지",
                    "마지막에 {event}",
                    "입가심까지 챙기는 한 끼",
                    "오늘은 메뉴에 혜택까지 같이",
                    "식사 끝엔 시원한 한 잔까지",
                    "혜택까지 같이 챙기기",
                    "사이드에 혜택까지 더해짐",
                    "먹고 나서 가볍게 마무리",
                    "한 끼 끝에 챙길 게 하나 더",
                    "맛있게 먹고 혜택도 확인",
                    "식사 흐름에 자연스럽게 더하기",
                ],
                "cta": [
                    "오늘 한 끼 후보로 저장",
                    "다음 메뉴 고민될 때 저장",
                    "먹고 싶은 날 바로 체크",
                    "{local_area} 갈 때 기억하기",
                    "다음 한 끼로 기억",
                    "친구랑 갈 곳으로 체크",
                    "혼밥 메뉴 고민될 때 꺼내기",
                    "점심 후보에 넣어두기",
                    "메뉴 생각날 때 다시 보기",
                    "오늘 먹을 곳으로 기억",
                ],
            },
            "위치 강조형": {
                "hook": [
                    "{local_area}에서 한 끼 찾는다면",
                    "근처에서 뭐 먹지 싶을 때",
                    "이 주변에서 든든하게 먹고 싶을 때",
                    "지나가다 보이면 그냥 못 지나칠 곳",
                    "오늘 동선에 넣어두기 좋은 한 끼",
                    "{local_area} 약속 전후로 들르기 좋음",
                    "수업 끝나고 바로 생각나는 한 끼",
                    "퇴근길에 부담 없이 들르기",
                    "멀리 안 가도 충분히 든든함",
                    "이 주변에서 매운 거 당길 때 기억",
                    "가까운 곳에서 제대로 먹고 싶을 때",
                    "길목에 두면 든든한 선택",
                    "오늘 코스에 자연스럽게 넣기",
                    "동네에서 새 메뉴 찾는 날",
                    "약속 전에 빠르게 채우기",
                    "근처 갈 일 있으면 체크",
                    "지나가는 길에 먹기 좋은 메뉴",
                    "이 동네 한 끼 후보",
                    "주변에서 식사 찾을 때",
                    "오늘 이동 중에 들르기 좋음",
                ],
                "point": [
                    "동선 안에서 한 끼 해결",
                    "멀리 가지 않아도 만족",
                    "약속 전후로 먹기 좋은 구성",
                    "혼자 들러도 부담 없는 흐름",
                    "수업 끝나고 바로 먹기 좋음",
                    "퇴근길에 든든하게 채우기",
                    "가까운 곳에서 취향 챙기기",
                    "주변 일정 사이에 넣기 좋음",
                    "길게 고민하지 않아도 되는 선택",
                    "오늘 이동 경로에 자연스럽게",
                    "주변에서 식사 고민 줄이기",
                    "가볍게 들렀다가 든든하게",
                    "동선이 짧아도 한 끼는 제대로",
                    "친구 만나기 전후로도 좋음",
                    "멀리 찾지 않아도 되는 메뉴",
                    "학교나 역 근처 한 끼 후보",
                    "바쁜 날에도 챙기기 쉬움",
                    "근처에서 바로 떠올리기 좋은 곳",
                    "식사 시간 맞춰 들르기 좋음",
                    "오늘 길목에서 해결하기",
                ],
                "benefit": [
                    "들르는 김에 {event}",
                    "한 끼 먹고 {event}",
                    "동선 안에서 {event}",
                    "가까이서 {event}까지",
                    "근처 들렀다면 {event}",
                    "식사 후 {event}도 확인",
                    "오늘 동선에 {event}까지",
                    "지나는 길에 {event}",
                    "가볍게 들러 {event}",
                    "식사 후 {event}도 챙기기",
                    "지나는 길에 혜택까지 확인",
                    "먹고 나오는 길에 {event}",
                    "식사 흐름에 혜택까지",
                    "가볍게 들러서 {event}",
                    "오늘 코스에 혜택까지 더하기",
                ],
                "cta": [
                    "다음 동선에 넣어두기",
                    "근처 갈 일 있으면 체크",
                    "생각날 때 바로 들르기",
                    "오늘 한 끼 후보로 기억",
                    "{local_area} 갈 때 떠올리기",
                    "약속 전후 메뉴로 저장",
                    "주변에서 배고플 때 기억",
                    "길목에 두고 다시 보기",
                    "가까운 한 끼로 체크",
                    "다음 방문 후보로 남겨두기",
                ],
            },
            "챌린지형": {
                "hook": [
                    "매운맛 도전 시작",
                    "이 비주얼 참기 가능?",
                    "첫 입부터 강하게 갑니다",
                    "{challenge_point} 참기 가능?",
                    "오늘은 한 입 도전",
                    "이 한 입, 그냥 못 지나침",
                    "강한 비주얼 들어갑니다",
                    "한 입 먹고 반응 체크",
                    "오늘 도전 메뉴 등장",
                    "끝까지 먹으면 인정",
                    "얼얼함 올라오는 순간",
                    "바삭함부터 먼저 도전",
                    "달달함 참기 가능?",
                    "한 입만 먹기 어려운 비주얼",
                    "소리부터 이미 반칙",
                    "겉바속촉 도전 시작",
                    "오늘 매운 거 참기 가능?",
                    "이 조합은 도전각",
                    "비주얼부터 이미 강함",
                    "한 숟갈부터 시작",
                ],
                "point": [
                    "{visual_point}부터 존재감 확실",
                    "한 입 뒤에 바로 반응 옴",
                    "맛의 강도가 또렷함",
                    "식감까지 도전 포인트",
                    "끝까지 먹고 싶은 자극",
                    "첫 장면부터 식욕 자극",
                    "강한 맛 좋아하면 체크",
                    "한 번 먹으면 속도가 붙음",
                    "매운맛 뒤에 또 생각남",
                    "바삭한 식감까지 밀고 들어옴",
                    "달달한 메뉴도 참기 어려움",
                    "소스와 식감이 같이 옴",
                    "비주얼만 봐도 맛이 예상됨",
                    "입맛 깨우는 한 입",
                    "오늘 자극은 여기서 시작",
                    "먹는 순간 분위기 전환",
                    "한 입 더 먹게 되는 흐름",
                    "메인 장면이 바로 살아남",
                    "짧은 컷에도 힘이 있음",
                    "도전 포인트가 확실함",
                ],
                "benefit": [
                    "도전 끝엔 {event}",
                    "강하게 먹고 {event}",
                    "한 입 뒤엔 {event}",
                    "먹고 나서 {event}까지",
                    "{event}로 마무리",
                    "얼얼한 뒤엔 {event}",
                    "매운맛 뒤에 {event}",
                    "도전하고 {event}",
                    "입가심은 {event}",
                    "마지막은 {event}",
                    "얼얼한 뒤에 {event}",
                    "식사 끝에 혜택까지",
                    "도전하고 혜택도 챙기기",
                    "입가심은 {event}",
                    "마무리까지 자연스럽게",
                ],
                "cta": [
                    "도전할 사람 저장",
                    "같이 도전할 친구 찾기",
                    "오늘 도전 메뉴로 체크",
                    "한 입 도전하러 가기",
                    "강한 맛 당길 때 기억",
                    "이 비주얼 다시 보기",
                    "자신 있으면 체크",
                    "다음 도전 후보로 저장",
                    "먹을 수 있으면 인정",
                    "오늘 자극 필요하면 기억",
                ],
            },
            "유행 패러디형": {
                "hook": [
                    "이거 나만 이제 알았어?",
                    "이 조합, 안 먹어보면 손해",
                    "오늘 저녁은 이거다..!",
                    "지금 저장 안 하면 또 찾는다",
                    "여기 그냥 지나치면 아쉬움",
                    "이런 가게가 있었다고?",
                    "짧게 봐도 이미 끌림",
                    "요즘 이런 한 끼 어때",
                    "한 번 빠지면 계속 생각남",
                    "오늘 메뉴는 여기로 끝",
                    "이 컷 보고 배고파짐",
                    "알고 나면 또 찾는 맛",
                    "오늘 피드에 남길 한 끼",
                    "이 조합은 기억해둬야 함",
                    "그냥 넘기기 어려운 컷",
                    "한 입만 봐도 느낌 옴",
                    "이 메뉴, 은근 계속 생각남",
                    "요즘 메뉴 고민 줄이는 법",
                    "저녁 후보 하나 찾았다",
                    "이건 저장해두는 게 맞음",
                ],
                "point": [
                    "짧게 봐도 설명 끝",
                    "생각보다 더 괜찮은 조합",
                    "오늘 저장할 이유 생김",
                    "한 컷만 봐도 메뉴 결정",
                    "비주얼이 이미 말해줌",
                    "이 조합은 은근 계속 끌림",
                    "알고 나면 그냥 못 지나침",
                    "가볍게 봤다가 배고파짐",
                    "지금 먹으면 딱 좋은 흐름",
                    "메뉴 고민 중이면 바로 후보",
                    "친구한테 보내기 좋은 컷",
                    "짧은 영상인데 맛이 보임",
                    "피드 속에서 멈추게 되는 장면",
                    "맛있는 건 짧게 봐도 티 남",
                    "오늘 기분에 맞는 조합",
                    "이 컷은 저장용",
                    "나중에 찾으려고 남겨두기",
                    "한 번 보면 다시 생각남",
                    "생각보다 현실적인 한 끼",
                    "먹을 이유가 하나 더 생김",
                ],
                "benefit": [
                    "거기에 {event}까지?",
                    "{event} 있으면 더 좋지",
                    "마무리로 {event}",
                    "이 흐름에 {event}까지",
                    "{event}까지 있으면 저장각",
                    "이 와중에 {event}까지",
                    "{event}까지 챙기면 완성",
                    "마지막에 {event}면 됐다",
                    "먹고 {event} 챙기는 흐름",
                    "{event} 이건 기억",
                    "먹고 나서 {event} 챙기기",
                    "이 조합에 혜택까지 추가",
                    "마지막에 {event}면 완성",
                    "입가심까지 챙기는 흐름",
                    "혜택까지 알면 더 끌림",
                ],
                "cta": [
                    "나중에 찾으려고 저장",
                    "친구한테 슬쩍 공유",
                    "오늘 피드용 후보",
                    "다음 한 끼로 킵",
                    "다음에 여기 가보기",
                    "먹고 싶을 때 다시 보기",
                    "오늘 저녁 후보로 남겨두기",
                    "같이 갈 사람한테 보내기",
                    "이 조합 기억해두기",
                    "{local_area} 갈 때 꺼내보기",
                ],
            },
            "리뷰반응형": {
                "hook": [
                    "손님들이 말한 포인트",
                    "후기에서 자주 보인 말",
                    "먹어본 사람들이 남긴 포인트",
                    "방문 전 체크할 후기",
                    "리뷰로 먼저 보는 한 끼",
                    "많이 언급된 이유부터",
                    "후기에서 반복된 장점",
                    "먹어본 사람들이 기억한 맛",
                    "리뷰 포인트만 빠르게",
                    "실사용자 후기로 먼저 보기",
                    "방문 전 참고할 한마디",
                    "후기 속 공통 포인트",
                    "손님들이 남긴 솔직한 포인트",
                    "많이 나온 말만 모으면",
                    "리뷰에서 먼저 보이는 장점",
                    "먹어본 사람들의 선택",
                    "후기로 확인하는 조합",
                    "리뷰에 남은 맛 포인트",
                    "방문 전 보면 좋은 포인트",
                    "실제 후기 흐름대로 보기",
                ],
                "point": [
                    "리뷰로 확인한 조합",
                    "많이 언급된 맛 포인트",
                    "후기에서 보인 장점",
                    "손님들이 기억한 이유",
                    "먹어본 사람들의 한마디",
                    "자주 나온 표현만 모으면",
                    "실제 후기 속 공통점",
                    "맛 포인트가 반복해서 나옴",
                    "후기에서 보인 식감",
                    "리뷰 속 메뉴 조합",
                    "직접 먹어본 말에서 시작",
                    "후기가 말해주는 장점",
                    "많이 남긴 단어만 보면",
                    "리뷰에서 먼저 확인되는 맛",
                    "손님들이 자주 말한 부분",
                    "실제 반응이 모인 포인트",
                    "후기 기반으로 보는 한 끼",
                    "방문 전에 보기 좋은 정보",
                    "먹어본 사람이 남긴 장면",
                    "리뷰로 검증한 메뉴 흐름",
                ],
                "benefit": [
                    "후기 확인하고 {event}",
                    "방문하면 {event}도 확인",
                    "리뷰 포인트 보고 {event}",
                    "먹고 난 뒤 {event}",
                    "후기처럼 먹고 {event}",
                    "후기 보고 {event}까지",
                    "리뷰 포인트에 {event}",
                    "방문 전 {event} 체크",
                    "먹고 나서 {event}도 확인",
                    "포인트 보고 {event} 챙기기",
                    "리뷰 보고 혜택도 챙기기",
                    "먹어보고 {event}까지",
                    "방문 전에 혜택도 체크",
                    "리뷰 포인트에 혜택까지",
                    "식사 후 {event}도 기억",
                ],
                "cta": [
                    "후기 보고 궁금하면 체크",
                    "직접 확인할 후보로 저장",
                    "리뷰 포인트만 기억",
                    "다음 방문 때 확인",
                    "궁금하면 직접 먹어보기",
                    "방문 전 후보로 남겨두기",
                    "후기 흐름대로 체크",
                    "리뷰 보고 끌리면 저장",
                    "맛 포인트 기억해두기",
                    "다음 한 끼로 확인",
                ],
            },
        }
    )

    TARGET_TONE_BANK.update(
        {
            "20s": [
                "이 조합, 아는 맛이라 더 무섭지",
                "바삭한 거 좋아하면 여기 체크",
                "오늘 저녁은 이거다..!",
                "친구한테 바로 보내기 좋은 메뉴",
                "가볍게 들러도 만족",
                "피드에 남기기 좋은 한 컷",
                "맛있는 조합은 같이 봐야 함",
                "오늘 기분에 딱 맞는 한 끼",
            ],
            "solo": [
                "혼자 와도 든든한 한 그릇",
                "오늘 한 끼는 부담 없이",
                "혼밥 메뉴 고민될 때",
                "혼자 먹어도 아쉽지 않음",
                "편하게 앉아 먹기 좋은 한 끼",
                "든든하게 채우고 싶을 때",
                "혼자 들러도 자연스러운 메뉴",
                "오늘은 조용히 한 끼 해결",
            ],
            "30_40": [
                "점심시간에 빠르게 든든하게",
                "퇴근길에 들르기 좋은 한 끼",
                "오늘 메뉴 고민 줄여주는 선택",
                "바쁜 날에도 챙기기 쉬움",
                "깔끔하게 한 끼 해결",
                "동선 안에서 든든하게",
                "약속 전후로 무난한 선택",
                "일 끝나고 부담 없이",
            ],
            "50_plus": [
                "처음이어도 부담 없이 즐길 수 있어요",
                "요즘 많이 찾는 메뉴를 가볍게 경험해보세요",
                "얼얼하지만 자꾸 생각나는 맛",
                "낯설어도 편하게 한 입",
                "천천히 즐기기 좋은 맛",
                "자극은 줄이고 맛은 또렷하게",
                "가볍게 경험해보기 좋은 한 끼",
                "처음 드셔도 고르기 쉬운 메뉴",
            ],
            "family": [
                "같이 먹기 좋은 구성",
                "여럿이 나눠 먹기 좋음",
                "취향대로 고르기 좋음",
                "가족끼리 편하게",
                "아이와 함께 와도 편한 흐름",
                "여러 메뉴를 같이 나누기 좋음",
                "각자 취향대로 고르기 쉬움",
                "부담 없이 함께 먹기 좋은 한 끼",
            ],
            "default": [
                "혼자 와도 부담 없음",
                "친구랑 들르기 좋음",
                "오늘 한 끼로 충분",
                "가볍게 들르기 좋음",
                "먹고 나면 기억나는 조합",
                "처음 와도 고르기 쉬움",
                "든든하게 채우기 좋은 메뉴",
                "다음에도 생각날 한 끼",
            ],
        }
    )

    FOOD_COPY_BANK.update(
        {
            "mara_hotpot": {
                "default_menu": "마라탕",
                "menu_hook": [
                    "국물부터 당기는 날",
                    "얼얼한 한 그릇이 필요한 순간",
                    "재료 골라 먹는 재미",
                    "오늘은 마라 한 그릇",
                    "매운 거 생각나는 날",
                    "든든한 국물 메뉴 찾는다면",
                ],
                "taste": [
                    "진한 국물이 먼저 들어옴",
                    "얼얼한 향이 입맛을 깨움",
                    "재료마다 국물이 배어듦",
                    "한 숟갈부터 따뜻하게",
                    "국물과 재료 조합이 좋음",
                    "먹을수록 계속 당기는 맛",
                ],
                "combo": [
                    "{main_menu}에 {sub_menu}까지 가면 완성",
                    "마라에 바삭한 사이드까지",
                    "국물과 바삭함 같이",
                    "{combo}",
                    "얼얼한 맛 뒤에 사이드 한 입",
                    "재료 듬뿍 골라 먹기",
                ],
                "visual": [
                    "보글보글 올라오는 국물",
                    "빨간 국물이 시선 먼저 잡음",
                    "재료 가득한 비주얼",
                    "뜨끈한 장면부터 식욕 자극",
                    "한 그릇 안에 색감이 가득",
                    "국물 색부터 강렬함",
                ],
                "occasion": [
                    "수업 끝나고 든든하게",
                    "친구랑 재료 고르는 재미",
                    "혼자 와도 든든한 메뉴",
                    "점심에 한 그릇 채우기",
                    "퇴근 후 얼얼하게 마무리",
                    "비 오는 날 생각나는 국물",
                ],
                "challenge": [
                    "얼얼함 한 입 도전",
                    "오늘 매운 거 참기 가능?",
                    "국물 한 숟갈부터 도전",
                    "매운맛 단계 올려보기",
                    "이 국물, 그냥 못 지나침",
                    "한 입 먹고 반응 체크",
                ],
                "trend": [
                    "마라 좋아하면 그냥 저장",
                    "요즘 끌리는 얼얼한 맛",
                    "이 조합 은근 중독",
                    "한 번 보면 국물 생각",
                    "아는 맛이라 더 무섭지",
                    "오늘 저녁은 마라각",
                ],
                "soft_cta": [
                    "오늘 마라 땡길 때 저장",
                    "{local_area} 갈 때 기억하기",
                    "다음 한 끼 후보로 저장",
                    "얼얼한 국물 당길 때 체크",
                    "국물 생각나면 다시 보기",
                ],
            },
            "crispy_chinese": {
                "default_menu": "꿔바로우",
                "menu_hook": [
                    "바삭한 사이드 당길 때",
                    "쫀득바삭한 한 접시",
                    "오늘은 바삭한 한 입",
                    "메인 옆에 두면 좋은 메뉴",
                    "소스까지 같이 당기는 날",
                    "튀김 식감 찾는다면",
                ],
                "taste": [
                    "겉은 바삭 속은 쫀득",
                    "소스까지 같이 먹기 좋음",
                    "바삭함이 살아있는 한 입",
                    "달콤새콤하게 입맛 정리",
                    "한 조각마다 식감이 또렷함",
                    "바삭한 결이 먼저 느껴짐",
                ],
                "combo": [
                    "{main_menu}에 {sub_menu}까지 가면 완성",
                    "마라 옆에 두면 딱 좋음",
                    "바삭한 사이드까지 같이",
                    "{combo}",
                    "소스 찍어 먹는 재미",
                    "같이 먹을수록 좋은 조합",
                ],
                "visual": [
                    "튀김 결이 먼저 보임",
                    "소스 윤기까지 식욕 자극",
                    "바삭한 색감이 포인트",
                    "한 입 크기부터 만족",
                    "겉면부터 바삭함이 보임",
                    "접시 위에서 바로 눈길",
                ],
                "occasion": [
                    "친구랑 나눠 먹기 좋음",
                    "메뉴 하나 더할 때 딱",
                    "점심에도 저녁에도 잘 맞음",
                    "혼자 먹어도 만족감 있음",
                    "메인과 같이 곁들이기 좋음",
                    "식사 중간에 집어 먹기 좋음",
                ],
                "challenge": [
                    "바삭함 참기 가능?",
                    "한 조각 더 도전",
                    "쫀득한 식감 체크",
                    "소스 찍먹 부먹 고민 시작",
                    "소리부터 이미 반칙",
                    "한 입이면 끝나는 식감",
                ],
                "trend": [
                    "이 바삭함은 저장각",
                    "사이드로 끝내기 아까움",
                    "한 번 먹으면 계속 생각",
                    "오늘 조합에 꼭 넣기",
                    "이 식감 그냥 못 지나침",
                    "짧게 봐도 바삭함",
                ],
                "soft_cta": [
                    "바삭한 메뉴로 저장",
                    "다음 주문에 같이 담기",
                    "{local_area} 갈 때 곁들이기",
                    "사이드 고민될 때 체크",
                    "바삭함 당길 때 기억",
                ],
            },
            "cafe_dessert": {
                "default_menu": "디저트",
                "menu_hook": [
                    "잠깐 쉬어갈 곳 찾는다면",
                    "달달한 휴식이 필요할 때",
                    "오늘은 카페 타임",
                    "한 잔으로 기분 전환",
                    "디저트 생각나는 순간",
                    "가볍게 쉬어갈 메뉴",
                ],
                "taste": [
                    "달달하게 기분 전환",
                    "한 입에 쉬어가는 느낌",
                    "음료와 디저트 조합이 포인트",
                    "고소한 향으로 시작",
                    "부담 없이 달콤한 맛",
                    "입 안에 남는 부드러움",
                ],
                "combo": [
                    "{combo}",
                    "음료에 디저트까지",
                    "커피와 달달함 조합",
                    "가볍게 곁들이기 좋음",
                    "한 잔 옆에 디저트 하나",
                    "쉬는 시간에 딱 맞는 구성",
                ],
                "visual": [
                    "사진 남기기 좋은 한 컷",
                    "디저트 색감이 눈길",
                    "테이블 위 분위기 완성",
                    "잔 위 비주얼부터 깔끔",
                    "달달한 비주얼이 먼저",
                    "한 컷만으로 분위기 전환",
                ],
                "occasion": [
                    "수업 사이 잠깐 쉬기",
                    "작업 전 리듬 잡기",
                    "친구 기다릴 때 들르기",
                    "혼자 쉬어가기 좋음",
                    "약속 전후로 가볍게",
                    "달달한 게 필요한 오후",
                ],
                "challenge": [
                    "달달함 참기 가능?",
                    "한 입만 먹기 어려운 비주얼",
                    "오늘 당 충전 도전",
                    "디저트 조합 체크",
                    "달콤한 한 입 도전",
                    "비주얼부터 이미 달달함",
                ],
                "trend": [
                    "피드에 남기기 좋은 한 컷",
                    "잠깐 들러도 기분 전환",
                    "이 분위기 저장각",
                    "요즘 쉬어가기 좋은 곳",
                    "오늘 카페 후보 찾았다",
                    "이 컷은 그냥 저장",
                ],
                "soft_cta": [
                    "쉬고 싶은 날 저장",
                    "{local_area} 갈 때 들러보기",
                    "다음 카페 후보로 기억",
                    "당 충전 필요할 때 체크",
                    "잠깐 쉬어갈 곳으로 저장",
                ],
            },
            "generic_food": {
                "default_menu": "오늘 메뉴",
                "menu_hook": [
                    "오늘 메뉴 고민된다면",
                    "한 끼 제대로 채우기",
                    "지금 먹기 좋은 메뉴",
                    "가볍게 들러 먹기",
                    "먹고 싶은 포인트가 보이는 메뉴",
                    "오늘 한 끼 후보",
                ],
                "taste": [
                    "맛 포인트부터 체크",
                    "한 입에 분위기 확인",
                    "먹기 전부터 기대되는 장면",
                    "든든하게 채우는 맛",
                    "익숙하게 손이 가는 맛",
                    "처음이어도 고르기 쉬움",
                ],
                "combo": [
                    "{combo}",
                    "같이 먹기 좋은 조합",
                    "메뉴 구성이 깔끔함",
                    "한 끼로 충분한 구성",
                    "사이드까지 곁들이기 좋음",
                    "취향대로 맞추기 좋은 흐름",
                ],
                "visual": [
                    "비주얼부터 눈길",
                    "접시 위에서 먼저 끌림",
                    "짧은 컷에도 먹음직함",
                    "보기만 해도 메뉴 고민 끝",
                    "한 컷만 봐도 맛이 보임",
                    "시선이 먼저 가는 장면",
                ],
                "occasion": [
                    "점심에도 저녁에도 괜찮음",
                    "친구랑 들르기 좋음",
                    "혼자 와도 부담 없음",
                    "바쁜 날 한 끼로 좋음",
                    "약속 전후로 무난함",
                    "가볍게 먹어도 든든함",
                ],
                "challenge": [
                    "한 입 먼저 도전",
                    "오늘 메뉴 새로 도전",
                    "비주얼 참기 가능?",
                    "맛 포인트 체크",
                    "이 조합 도전해보기",
                    "첫 입부터 확인",
                ],
                "trend": [
                    "요즘 이런 한 끼 좋음",
                    "이 메뉴 기억해두기",
                    "짧게 봐도 끌리는 맛",
                    "다음 메뉴 후보",
                    "오늘 피드에 남길 한 끼",
                    "지금 저장해둘 메뉴",
                ],
                "soft_cta": [
                    "다음 한 끼로 저장",
                    "{local_area} 갈 때 기억하기",
                    "오늘 메뉴 후보로 체크",
                    "먹고 싶을 때 다시 보기",
                    "한 끼 고민될 때 꺼내기",
                ],
            },
        }
    )


apply_word_template_bank_overrides()


def infer_food_profile(
    store_intro: str,
    store_category_main: str,
    store_category_sub: str,
    ordered_clips: list[dict[str, Any]],
) -> str:
    scene_tags = " ".join(tag for item in ordered_clips for tag in item.get("scene_tags", []))
    text = normalize_text(f"{store_intro} {store_category_main} {store_category_sub} {scene_tags}")
    menus = split_list_text(store_category_sub)
    if menus:
        first_menu = normalize_text(menus[0])
        if "마라탕" in first_menu:
            return "mara_hotpot"
        if "마라샹궈" in first_menu or "샹궈" in first_menu:
            return "mara_stirfry"
        if "꿔바로우" in first_menu or "탕수육" in first_menu:
            return "crispy_chinese"
        if "돈카츠" in first_menu or "돈까스" in first_menu:
            return "donkatsu"
        if "파스타" in first_menu:
            return "pasta"
        if "떡볶이" in first_menu:
            return "tteokbokki"
        if "커피" in first_menu or "케이크" in first_menu or "디저트" in first_menu:
            return "cafe_dessert"
    if any(keyword in text for keyword in ["카페", "디저트", "커피", "라떼", "케이크", "cafe", "dessert"]):
        return "cafe_dessert"
    if any(keyword in text for keyword in ["치킨", "버거", "패스트푸드", "닭강정"]):
        return "chicken_fastfood"
    if any(keyword in text for keyword in ["떡볶이", "분식", "순대", "튀김"]):
        return "tteokbokki"
    if any(keyword in text for keyword in ["돈카츠", "돈까스", "카츠", "일식"]):
        return "donkatsu"
    if any(keyword in text for keyword in ["파스타", "리조또", "스테이크", "양식"]):
        return "pasta"
    if any(keyword in text for keyword in ["마라샹궈", "샹궈"]):
        return "mara_stirfry"
    if any(keyword in text for keyword in ["마라탕", "마라", "국물", "탕", "soup", "mara"]):
        return "mara_hotpot"
    if any(keyword in text for keyword in ["꿔바로우", "탕수육", "바삭", "crispy"]):
        return "crispy_chinese"
    if any(keyword in text for keyword in ["한식", "백반", "찌개", "국밥", "덮밥", "밥"]):
        return "korean_meal"
    return "generic_food"


def target_tone_key(target_age: str, video_tone: str = "") -> str:
    text = normalize_text(f"{target_age} {video_tone}")
    if "50" in text or "60" in text or "이상" in text or "입문" in text:
        return "50_plus"
    if "가족" in text or "어린이" in text:
        return "family"
    if "혼밥" in text or "혼자" in text or "solo" in text:
        return "solo"
    if "30" in text or "40" in text or "직장" in text:
        return "30_40"
    if "20" in text or "mz" in text or "여성" in text or "대학생" in text:
        return "20s"
    return "default"


def format_template_line(template: str, context: dict[str, str]) -> str:
    class SafeDict(dict):
        def __missing__(self, key: str) -> str:
            return ""

    line = template.format_map(SafeDict(context))
    line = re.sub(r"\s+", " ", line).strip()
    line = line.replace("  ", " ")
    line = line.replace("슬러시로 마무리 추가", "무료 슬러시로 마무리")
    line = line.replace("이 조합에 슬러시로 마무리", "먹고 나서 무료 슬러시")
    line = line.replace("메뉴 먹고 슬러시로 마무리", "식사 끝엔 무료 슬러시")
    line = line.replace("슬러시로 마무리까지 있으면 저장각", "무료 슬러시 혜택까지")
    line = line.replace("슬러시로 마무리까지 더해짐", "무료 슬러시 혜택까지")
    line = line.replace("가까이서 슬러시로 마무리까지", "들르는 김에 무료 슬러시")
    line = line.replace("슬러시로 마무리로 마무리", "무료 슬러시로 마무리")
    line = line.replace("마무리로 슬러시로 마무리", "무료 슬러시로 마무리")
    line = line.replace("무료로 제공되는 슬러시로 마무리", "무료 슬러시로 마무리")
    line = line.replace("입가심은 식사 후 무료 슬러시", "입가심은 무료 슬러시")
    line = line.replace("입가심은 마무리용 무료 슬러시", "입가심은 무료 슬러시")
    line = line.replace("한 끼에 마무리용 무료 슬러시까지", "한 끼에 무료 슬러시까지")
    line = line.replace("마무리용 무료 슬러시", "무료 슬러시로 마무리")
    line = line.replace("식사 끝엔 무료 슬러시로 마무리", "식사 끝엔 무료 슬러시")
    line = line.replace("마지막에 무료 슬러시로 마무리", "무료 슬러시로 마무리")
    line = line.replace("얼얼한 뒤엔 식사 후 무료 슬러시", "얼얼한 뒤엔 무료 슬러시")
    line = line.replace("매운맛 뒤에 식사 후 무료 슬러시", "매운맛 뒤엔 무료 슬러시")
    line = line.replace("먹고 나서 식사 후 무료 슬러시 챙기기", "먹고 나서 무료 슬러시 챙기기")
    line = line.replace("먹고 식사 후 무료 슬러시", "먹고 나서 무료 슬러시")
    return line


def choose_template(pool: list[str], context: dict[str, str], used: list[str], banned_words: list[str] | None = None) -> str:
    banned_words = banned_words or []
    candidates = list(pool)
    random.shuffle(candidates)
    for template in candidates:
        line = format_template_line(template, context)
        if not line or line in used:
            continue
        if any(word and word in line for word in banned_words):
            continue
        return line
    for template in candidates:
        line = format_template_line(template, context)
        if line and line not in used:
            return line
    return ""


def build_template_context(
    selected_concept: str,
    ordered_clips: list[dict[str, Any]],
    store_info: dict[str, Any],
    store_intro: str,
    store_category_main: str,
    store_category_sub: str,
    target_age: str,
    video_tone: str,
) -> tuple[dict[str, str], dict[str, list[str]], str]:
    keywords = get_store_keywords(store_intro, store_category_main, store_category_sub)
    food_profile = infer_food_profile(store_intro, store_category_main, store_category_sub, ordered_clips)
    profile_bank = FOOD_COPY_BANK.get(food_profile, FOOD_COPY_BANK["generic_food"])
    menus = keywords["menu_keywords"] or keywords["category_sub"] or [profile_bank["default_menu"]]
    menu1 = menus[0]
    menu2 = next((menu for menu in menus[1:] if menu != menu1), "")
    side_menu = menu2 or ("꿔바로우" if food_profile == "mara_hotpot" else "사이드")
    menu_pair = f"{attach_particle(menu1, '이랑', '랑')} {side_menu}" if side_menu else menu1
    single_units = {
        "mara_hotpot": "한 그릇",
        "mara_stirfry": "한 접시",
        "crispy_chinese": "한 접시",
        "donkatsu": "한 접시",
        "pasta": "한 접시",
        "tteokbokki": "한 접시",
        "cafe_dessert": "한 잔",
        "chicken_fastfood": "한 박스",
        "korean_meal": "한 상",
        "generic_food": "한 끼",
    }
    combo = f"{menu1}에 {side_menu} 조합" if side_menu and side_menu != "사이드" else f"{menu1} {single_units.get(food_profile, '한 끼')}"
    taste_points = {
        "mara_hotpot": "진한 국물",
        "mara_stirfry": "마라 향",
        "crispy_chinese": "바삭한 식감",
        "donkatsu": "바삭한 식감",
        "pasta": "소스 풍미",
        "tteokbokki": "매콤달콤한 맛",
        "cafe_dessert": "달달한 조합",
        "chicken_fastfood": "바삭한 식감",
        "korean_meal": "든든함",
        "generic_food": "맛 포인트",
    }
    visual_points = {
        "mara_hotpot": "보글보글 국물",
        "mara_stirfry": "윤기 도는 볶음",
        "crispy_chinese": "바삭한 결",
        "donkatsu": "두툼한 단면",
        "pasta": "소스 윤기",
        "tteokbokki": "빨간 소스",
        "cafe_dessert": "달달한 비주얼",
        "chicken_fastfood": "튀김 색감",
        "korean_meal": "따뜻한 한 상",
        "generic_food": "먹음직한 비주얼",
    }
    challenge_points = {
        "mara_hotpot": "얼얼함",
        "mara_stirfry": "마라 향",
        "crispy_chinese": "바삭함",
        "donkatsu": "바삭함",
        "pasta": "꾸덕함",
        "tteokbokki": "매콤함",
        "cafe_dessert": "달달함",
        "chicken_fastfood": "바삭함",
        "korean_meal": "든든함",
        "generic_food": "비주얼",
    }
    meal_context = "혼밥 메뉴" if "혼밥" in normalize_text(target_age) else "한 끼"
    raw_location = (keywords["location_keywords"] or [store_info.get("district") or "근처"])[0]
    location = raw_location if raw_location not in {"근처", "도보", "역"} else "가까운 곳"
    local_area = f"{location} 근처" if location != "가까운 곳" and "근처" not in location else location
    event_line = ""
    if keywords["event_keywords"]:
        event_word = keywords["event_keywords"][0]
        event_line = natural_event_phrase(event_word, food_profile)
    context = {
        "menu1": menu1,
        "menu2": menu2,
        "main_menu": menu1,
        "sub_menu": side_menu,
        "side_menu": side_menu,
        "menu_pair": menu_pair,
        "combo": combo,
        "meal_context": meal_context,
        "taste_point": taste_points.get(food_profile, "맛 포인트"),
        "visual_point": visual_points.get(food_profile, "먹음직한 비주얼"),
        "challenge_point": challenge_points.get(food_profile, "비주얼"),
        "location": location,
        "local_area": local_area,
        "event": event_line,
        "store_name": store_info.get("name", ""),
        "concept": selected_concept,
        "food_profile": food_profile,
        "tone_key": target_tone_key(target_age, video_tone),
    }
    return context, keywords, food_profile


def avoid_location_word_overuse(lines: list[str]) -> list[str]:
    cleaned = []
    location_word_used = False
    replacements = ["동선에 넣기 좋은 한 끼", "근처 갈 일 있으면 저장", "오늘 길목에 넣기 좋음", "생각날 때 들르기 좋음"]
    for line in lines:
        if "위치" not in line:
            cleaned.append(line)
            continue
        if not location_word_used:
            cleaned.append(line.replace(" 위치", "").replace("위치 ", ""))
            location_word_used = True
        else:
            cleaned.append(random.choice([item for item in replacements if item not in cleaned]))
    return cleaned


CONCEPT_REQUIRED_WORDS = {
    "메뉴 추천형": ["조합", "한 끼", "메뉴", "국물", "바삭", "한 그릇", "한 접시", "한 잔"],
    "위치 강조형": ["근처", "동선", "지나", "들르", "약속", "수업", "퇴근"],
    "챌린지형": ["도전", "참기", "얼얼", "한 입", "비주얼", "강렬", "바삭함", "달달함"],
    "유행 패러디형": ["요즘", "나만", "손해", "저장각", "주목", "피드", "공유"],
    "리뷰반응형": ["리뷰", "후기", "손님", "언급", "검증", "포인트"],
}


CONCEPT_FALLBACK_LINES = {
    "메뉴 추천형": "오늘 한 끼, 이 조합이면 충분",
    "위치 강조형": "오늘 동선에 넣기 좋은 한 끼",
    "챌린지형": "이 비주얼 참기 가능?",
    "유행 패러디형": "이 조합, 안 먹어보면 손해",
    "리뷰반응형": "후기에서 자주 나온 포인트",
}


def token_counts_for_validation(lines: list[str], store_keywords: dict[str, list[str]]) -> dict[str, int]:
    watched = set(["위치", "근처", "저장", "메뉴", "조합", "도전", "리뷰", "후기"])
    watched.update(store_keywords.get("menu_keywords", []))
    watched.update(store_keywords.get("location_keywords", []))
    counts: dict[str, int] = {}
    joined = " ".join(lines)
    for token in watched:
        if token:
            count = joined.count(token)
            if count:
                counts[token] = count
    return dict(sorted(counts.items(), key=lambda item: (-item[1], item[0])))


def soften_overused_words(line: str, overused_words: set[str]) -> str:
    replacements = {
        "위치": "",
        "저장": "기억",
        "근처": "가까이",
        "메뉴": "한 끼",
        "마라탕": "한 그릇",
    }
    refined = line
    for word in overused_words:
        refined = refined.replace(word, replacements.get(word, word))
    refined = re.sub(r"\s+", " ", refined).strip()
    refined = refined.replace("  ", " ")
    return refined or line


def repair_caption_line(line: str) -> str:
    """Fix common template fragments before subtitles/TTS are finalized."""
    repaired = re.sub(r"\s+", " ", str(line)).strip()
    replacements = {
        "이 조합은 실패하기 어려움": "이 조합이면 충분",
        "이 조합은 실패하기": "이 조합이면 충분",
        "실패하기 어려움": "충분히 좋은 조합",
    }
    for src, dst in replacements.items():
        repaired = repaired.replace(src, dst)
    if repaired.endswith("실패하기"):
        repaired = repaired[: -len("실패하기")].rstrip(" ,，") + " 충분히 좋은 조합"
    repaired = repaired.replace("조합, 이 조합이면 충분", "조합이면 충분")
    repaired = repaired.replace(", ,", ",")
    repaired = re.sub(r"\s+,", ",", repaired)
    return re.sub(r"\s+", " ", repaired).strip()


def is_bad_caption_fragment(line: str) -> bool:
    text = str(line).strip()
    if not text:
        return True
    if text.endswith("실패하기"):
        return True
    if "실패하기" in text and "어려움" not in text and "믿고" not in text:
        return True
    return False


def safe_shorten_caption_line(
    line: str,
    selected_concept: str,
    store_keywords: dict[str, list[str]],
    max_len: int = 24,
) -> str:
    """Shorten captions without chopping off semantic endings."""
    repaired = repair_caption_line(line)
    if len(repaired) <= max_len and not is_bad_caption_fragment(repaired):
        return repaired

    chunks = [repair_caption_line(chunk.strip(" ,，")) for chunk in re.split(r"[,，/·]", repaired) if chunk.strip(" ,，")]
    for chunk in reversed(chunks):
        if 6 <= len(chunk) <= max_len and not is_bad_caption_fragment(chunk):
            return chunk
    for chunk in chunks:
        if len(chunk) <= max_len and not is_bad_caption_fragment(chunk):
            return chunk

    menus = [menu for menu in store_keywords.get("menu_keywords", []) if menu]
    locations = [loc for loc in store_keywords.get("location_keywords", []) if loc]
    if len(menus) >= 2 and any(menu in repaired for menu in menus[:2]):
        candidate = f"{menus[0]}에 {menus[1]} 조합"
        if len(candidate) <= max_len:
            return candidate
        candidate = f"{menus[0]}랑 {menus[1]}"
        if len(candidate) <= max_len:
            return candidate
    if menus and menus[0] in repaired:
        candidate = f"{menus[0]} 생각나는 날"
        if len(candidate) <= max_len:
            return candidate
    event_keywords = " ".join(store_keywords.get("event_keywords", []))
    if "슬러시" in repaired:
        if any(word in f"{repaired} {event_keywords}" for word in ["무료", "공짜", "제공", "혜택", "이벤트"]):
            return "무료 슬러시로 마무리"
        return "입가심은 슬러시로 마무리"
    if "음료" in repaired:
        if any(word in f"{repaired} {event_keywords}" for word in ["무료", "공짜", "제공"]):
            return "무료 음료 혜택까지"
        return "음료 혜택까지 챙기기"
    if "무료" in repaired or "혜택" in repaired or "이벤트" in repaired:
        return "혜택까지 같이 체크"
    if selected_concept == "위치 강조형" and locations:
        candidate = f"{locations[0]} 근처 한 끼"
        if len(candidate) <= max_len:
            return candidate
    if "국물" in repaired:
        return "국물부터 진하게"
    if "바삭" in repaired:
        return "바삭한 사이드까지"
    if "조합" in repaired:
        return "이 조합이면 충분"
    if "도전" in repaired:
        return "오늘 도전 메뉴 등장"
    if "비주얼" in repaired:
        return "비주얼부터 눈길"

    fallback = CONCEPT_FALLBACK_LINES.get(selected_concept, "오늘 한 끼로 기억")
    if len(fallback) <= max_len:
        return fallback

    shortened = ""
    for part in re.split(r"\s+", repaired):
        candidate = f"{shortened} {part}".strip()
        if len(candidate) <= max_len:
            shortened = candidate
    shortened = repair_caption_line(shortened)
    if shortened and not is_bad_caption_fragment(shortened):
        return shortened
    return fallback[:max_len]


def validate_and_refine_voiceover_lines(
    lines: list[str],
    selected_concept: str,
    target_age: str,
    store_keywords: dict[str, list[str]],
    script_diversity_mode: str = "자연스럽게",
) -> tuple[list[str], dict[str, Any]]:
    original_lines = [str(line).strip() for line in lines if str(line).strip()][:5]
    refined = []
    seen = set()
    caption_repairs = []
    for line in original_lines:
        clean = repair_caption_line(re.sub(r"\s+", " ", line).strip())
        if clean in seen:
            continue
        seen.add(clean)
        refined.append(clean)

    while len(refined) < 5:
        fallback = CONCEPT_FALLBACK_LINES.get(selected_concept, "오늘 한 끼로 기억")
        if fallback not in refined:
            refined.append(fallback)
        else:
            refined.append("다음 한 끼 후보로 기억")

    exclamation_count = 0
    for index, line in enumerate(refined):
        if "!" in line:
            exclamation_count += line.count("!")
            if exclamation_count > 2:
                refined[index] = line.replace("!", "")
        if len(line) > 24:
            shortened = safe_shorten_caption_line(line, selected_concept, store_keywords)
            if shortened != line:
                caption_repairs.append({"index": index + 1, "from": line, "to": shortened, "reason": "safe_shorten"})
            refined[index] = shortened

    repeated_words = token_counts_for_validation(refined, store_keywords)
    overused_words = {word for word, count in repeated_words.items() if count >= 3}
    if overused_words:
        first_seen: set[str] = set()
        for idx, line in enumerate(refined):
            line_words = {word for word in overused_words if word in line}
            replace_words = line_words & first_seen
            if replace_words:
                refined[idx] = soften_overused_words(line, replace_words)
            first_seen.update(line_words)
        repeated_words = token_counts_for_validation(refined, store_keywords)

    for idx, line in enumerate(refined):
        repaired = safe_shorten_caption_line(line, selected_concept, store_keywords)
        if repaired != line:
            caption_repairs.append({"index": idx + 1, "from": line, "to": repaired, "reason": "repair_or_safe_shorten"})
            refined[idx] = repaired

    joined = " ".join(refined)
    required = CONCEPT_REQUIRED_WORDS.get(selected_concept, [])
    matched = [word for word in required if word in joined]
    concept_keyword_added = False
    if required and not matched:
        fallback = CONCEPT_FALLBACK_LINES.get(selected_concept, "")
        if fallback:
            refined[-1] = fallback
            concept_keyword_added = True
            joined = " ".join(refined)
            matched = [word for word in required if word in joined]

    is_50_plus = "50" in target_age or "60" in target_age or "이상" in target_age
    tone_adjustments = []
    if is_50_plus:
        slang_words = ["각", "저장각", "못 참지", "피드", "태그"]
        for idx, line in enumerate(refined):
            adjusted = line
            for slang in slang_words:
                adjusted = adjusted.replace(slang, "기억")
            adjusted = re.sub(r"\s+", " ", adjusted).strip()
            if adjusted != line:
                refined[idx] = adjusted
                tone_adjustments.append({"index": idx + 1, "from": line, "to": adjusted})

    validation = {
        "passed": True,
        "selected_concept": selected_concept,
        "script_diversity_mode": script_diversity_mode,
        "repeated_words": repeated_words,
        "overused_words": sorted(overused_words),
        "concept_required_keywords": required,
        "concept_matched_keywords": matched,
        "concept_keyword_added": concept_keyword_added,
        "tone_adjustments": tone_adjustments,
        "caption_repairs": caption_repairs,
        "refined_lines_used": refined != original_lines,
        "line_lengths": [len(line) for line in refined],
        "exclamation_count": sum(line.count("!") for line in refined),
    }
    return refined[:5], validation


def template_voiceover(
    selected_concept: str,
    ordered_clips: list[dict[str, Any]],
    store_info: dict[str, Any],
    store_intro: str,
    store_category_sub: str,
    review_keywords: list[str],
    selected_review_quote: dict[str, str],
    target_age: str = "",
    video_tone: str = "",
    store_category_main: str = "",
    script_diversity_mode: str = "자연스럽게",
) -> list[str]:
    context, keywords, food_profile = build_template_context(
        selected_concept,
        ordered_clips,
        store_info,
        store_intro,
        store_category_main,
        store_category_sub,
        target_age,
        video_tone,
    )
    profile_bank = FOOD_COPY_BANK.get(food_profile, FOOD_COPY_BANK["generic_food"])
    concept_bank = CONCEPT_COPY_BANK.get(selected_concept, CONCEPT_COPY_BANK["메뉴 추천형"])
    tone_bank = TARGET_TONE_BANK.get(context["tone_key"], TARGET_TONE_BANK["default"])
    used: list[str] = []

    def pick(pool: list[str], banned_words: list[str] | None = None) -> str:
        line = choose_template(pool, context, used, banned_words=banned_words)
        if line:
            used.append(line)
        return line

    if selected_concept == "위치 강조형":
        lines = [
            pick(concept_bank["hook"], banned_words=["위치"]),
            pick(concept_bank["point"], banned_words=["위치"]),
            pick(profile_bank["occasion"] + tone_bank, banned_words=["위치"]),
            pick(concept_bank["benefit"], banned_words=["위치"]) if context["event"] else pick(profile_bank["taste"] + profile_bank["visual"], banned_words=["위치"]),
            pick(concept_bank["cta"], banned_words=["위치"]),
        ]
        lines = avoid_location_word_overuse(lines)
    elif selected_concept == "챌린지형":
        lines = [
            pick(concept_bank["hook"]),
            pick(profile_bank["visual"] + profile_bank["challenge"]),
            pick(concept_bank["point"] + profile_bank["challenge"]),
            pick(concept_bank["benefit"]) if context["event"] else pick(profile_bank["taste"] + profile_bank["combo"]),
            pick(concept_bank["cta"]),
        ]
    elif selected_concept == "유행 패러디형":
        lines = [
            pick(concept_bank["hook"]),
            pick(profile_bank["trend"] + concept_bank["point"]),
            pick(profile_bank["combo"] + profile_bank["visual"]),
            pick(concept_bank["benefit"]) if context["event"] else pick(concept_bank["point"] + tone_bank),
            pick(concept_bank["cta"]),
        ]
    elif selected_concept == "리뷰반응형" and review_keywords:
        quote_line = selected_review_quote.get("trimmed") or f"손님들이 말한 {review_keywords[0]}"
        lines = [
            pick(concept_bank["hook"]),
            quote_line,
            f"많이 언급된 {review_keywords[0]}",
            pick(concept_bank["benefit"]) if context["event"] else pick(profile_bank["taste"] + concept_bank["point"]),
            pick(concept_bank["cta"]),
        ]
    else:
        lines = [
            pick(concept_bank["hook"] + profile_bank["menu_hook"]),
            pick(profile_bank["taste"]),
            pick(profile_bank["combo"]),
            pick(concept_bank["benefit"]) if context["event"] else pick(tone_bank + concept_bank["point"]),
            pick(concept_bank["cta"] + profile_bank["soft_cta"]),
        ]

    fallback_pool = (
        concept_bank.get("hook", [])
        + concept_bank.get("point", [])
        + profile_bank.get("taste", [])
        + profile_bank.get("occasion", [])
        + concept_bank.get("cta", [])
    )
    final_lines = [line for line in lines if line]
    if context["event"]:
        event_tokens = [token for token in ["슬러시", "음료", "무료", "이벤트", "입가심"] if token in context["event"]]
        event_reflected = any(context["event"] in line or any(token in line for token in event_tokens) for line in final_lines)
        if not event_reflected:
            event_pool = [template for template in concept_bank.get("benefit", []) if "{event}" in template] or ["{event}"]
            event_line = choose_template(event_pool, context, final_lines) or context["event"]
            if len(final_lines) >= 4:
                final_lines[3] = event_line
            else:
                final_lines.append(event_line)
    if script_diversity_mode == "과감하게":
        bold_pool = concept_bank.get("hook", []) + profile_bank.get("trend", []) + concept_bank.get("point", [])
        bold_line = choose_template(bold_pool, context, final_lines)
        if bold_line and selected_concept in {"챌린지형", "유행 패러디형"}:
            final_lines[0] = bold_line
    elif script_diversity_mode == "안정적":
        final_lines = [line.replace("..!", "").replace("!", "") for line in final_lines]
    while len(final_lines) < 5:
        extra = choose_template(fallback_pool, context, final_lines)
        if not extra:
            break
        final_lines.append(extra)
    return final_lines[:5]


def generate_script(
    ordered_clips: list[dict[str, Any]],
    store_info: dict[str, Any],
    store_intro: str,
    selected_concept: str,
    concept_reason: str,
    target_age: str,
    video_tone: str,
    store_category_main: str,
    store_category_sub: str,
    review_keywords: list[str],
    selected_review_quote: dict[str, str],
    openrouter_api_key: str = "",
    script_diversity_mode: str = "자연스럽게",
    target_duration: int = DEFAULT_DURATION,
) -> tuple[dict[str, Any], str, dict[str, Any]]:
    prompt = build_script_prompt(
        ordered_clips,
        store_info,
        store_intro,
        selected_concept,
        concept_reason,
        target_age,
        video_tone,
        store_category_main,
        store_category_sub,
        review_keywords,
        selected_review_quote,
    )
    metadata = {
        "script_provider": "template",
        "script_model": "template",
        "script_api_used": False,
        "script_fallback_used": False,
        "script_fallback_reason": "",
        "script_validation_result": {},
        "selected_template_group": "",
        "script_template_bank_source": SCRIPT_TEMPLATE_BANK_SOURCE,
        "food_context": {},
        "event_keywords": [],
        "audience_tone_profile": {},
    }
    template_context, store_keywords, food_profile = build_template_context(
        selected_concept,
        ordered_clips,
        store_info,
        store_intro,
        store_category_main,
        store_category_sub,
        target_age,
        video_tone,
    )
    metadata.update(
        {
            "selected_template_group": f"{selected_concept}/{food_profile}/{template_context.get('tone_key', 'default')}",
            "script_template_bank_source": SCRIPT_TEMPLATE_BANK_SOURCE,
            "food_context": {
                "food_profile": food_profile,
                "menu_keywords": store_keywords.get("menu_keywords", []),
                "scene_tags": sorted({tag for item in ordered_clips for tag in item.get("scene_tags", [])}),
            },
            "event_keywords": store_keywords.get("event_keywords", []),
            "audience_tone_profile": {
                "target_age": target_age,
                "video_tone": video_tone,
                "tone_key": template_context.get("tone_key", "default"),
                "sample_phrases": TARGET_TONE_BANK.get(template_context.get("tone_key", "default"), TARGET_TONE_BANK["default"])[:4],
            },
        }
    )
    script = call_openrouter_script(prompt, openrouter_api_key)
    if script and isinstance(script.get("voiceover_lines"), list):
        metadata.update({"script_provider": "openrouter", "script_model": os.getenv("OPENROUTER_SCRIPT_MODEL", "openai/gpt-4o-mini"), "script_api_used": True})
    else:
        if openrouter_api_key:
            metadata["script_fallback_used"] = True
            metadata["script_fallback_reason"] = "OpenRouter 응답 실패 또는 voiceover_lines 누락으로 template 사용"
        texts = template_voiceover(
            selected_concept,
            ordered_clips,
            store_info,
            store_intro,
            store_category_sub,
            review_keywords,
            selected_review_quote,
            target_age,
            video_tone,
            store_category_main,
            script_diversity_mode,
        )
        duration = max(1, int(target_duration or DEFAULT_DURATION))
        voiceover = []
        for index, text in enumerate(texts):
            voiceover.append({"time": f"{round(index*duration/len(texts))}~{round((index+1)*duration/len(texts))}초", "text": text, "role": ordered_clips[index % len(ordered_clips)]["role"] if ordered_clips else ""})
        script = {
            "intro_title": store_info.get("name", ""),
            "intro_sub": texts[0] if texts else "",
            "sections": [{"role": line.get("role", ""), "sentences": [line["text"]]} for line in voiceover],
            "voiceover_lines": voiceover,
            "hashtags": build_hashtags(store_info, store_intro, store_category_sub),
        }
    script = normalize_script(script, ordered_clips)
    refined_lines, validation = validate_and_refine_voiceover_lines(
        get_voiceover_texts(script),
        selected_concept,
        target_age,
        store_keywords,
        script_diversity_mode,
    )
    for index, line in enumerate(script.get("voiceover_lines", [])):
        if index < len(refined_lines):
            line["text"] = refined_lines[index]
    script["sections"] = [{"role": line.get("role", ""), "sentences": [line["text"]]} for line in script.get("voiceover_lines", [])]
    metadata["script_validation_result"] = validation
    return script, prompt, metadata


def normalize_script(script: dict[str, Any], ordered_clips: list[dict[str, Any]]) -> dict[str, Any]:
    voiceover = script.get("voiceover_lines") or []
    if not voiceover:
        voiceover = []
        for section in script.get("sections", []):
            for sentence in section.get("sentences", []):
                voiceover.append({"time": "", "text": str(sentence), "role": section.get("role", "")})
    cleaned = []
    for index, line in enumerate(voiceover[:5]):
        text = re.sub(r"\s+", " ", str(line.get("text", ""))).strip()
        if not text:
            continue
        cleaned.append({"time": line.get("time") or f"{index*4}~{(index+1)*4}초", "text": remove_emoji(text), "role": line.get("role") or (ordered_clips[index % len(ordered_clips)]["role"] if ordered_clips else "")})
    script["voiceover_lines"] = cleaned
    script["sections"] = [{"role": line["role"], "sentences": [line["text"]]} for line in cleaned]
    return script


def remove_emoji(text: str) -> str:
    result = []
    for char in text:
        category = unicodedata.category(char)
        if category in {"So", "Cs"}:
            continue
        result.append(char)
    return "".join(result).strip()


def strip_json_code_block(text: str) -> str:
    cleaned = str(text or "").strip()
    cleaned = cleaned.replace("```json", "").replace("```JSON", "").replace("```", "").strip()
    match = re.search(r"\{[\s\S]*\}", cleaned)
    return match.group(0) if match else cleaned


def parse_external_script_json(value: str | dict[str, Any] | None) -> dict[str, Any] | None:
    if not value:
        return None
    if isinstance(value, dict):
        return value
    cleaned = strip_json_code_block(value)
    if not cleaned:
        return None
    return json.loads(cleaned)


def build_chatgpt_manual_prompt(
    store_name: str,
    store_intro: str,
    media_filenames: list[str] | None = None,
    store_category_main: str = "",
    store_category_sub: str = "",
    target_age: str = "20대 (MZ세대)",
    video_tone: str = "활기차고 트렌디하게",
    concept_label: str = "자동 선택",
) -> str:
    media_lines = "\n".join(f"- {name}" for name in (media_filenames or [])) or "- 업로드한 대표 프레임/영상 참고"
    concept_instruction = "자동으로 가장 적합한 콘셉트를 고르기" if concept_label == "자동 선택" else concept_label
    return f"""너는 F&B 매장 홍보 숏폼 전문 작가다.
아래 매장 정보와 업로드한 이미지/영상 대표 프레임을 보고, 쇼츠몽 파이프라인에 넣을 JSON 대본만 만들어줘.

[매장 정보]
- 매장명: {store_name}
- 매장 소개: {store_intro}
- 대분류: {store_category_main or "선택 안 함"}
- 소분류/메뉴: {store_category_sub or "선택 안 함"}
- 타겟: {target_age}
- 영상 톤: {video_tone}
- 원하는 콘셉트: {concept_instruction}

[업로드 미디어 파일명]
{media_lines}

[콘셉트 후보]
- 메뉴 추천형: 대표 메뉴, 맛 포인트, 추천 조합 중심
- 위치 강조형: 위치, 접근성, 방문/저장 유도 중심
- 챌린지형: 매운맛, 도전, 강한 비주얼 중심
- 유행 패러디형: 짧고 트렌디한 후킹 중심
- 리뷰반응형: 실제 사용자가 제공한 리뷰가 있을 때만 사용

[중요 규칙]
- 반드시 JSON만 출력해줘. 설명 문장, 마크다운, 코드블록 금지.
- 자막과 TTS가 똑같이 쓰이므로 voiceover_lines의 text가 최종 문장이다.
- voiceover_lines는 5개로 만들어줘.
- 각 text는 8~18자 정도로 짧게 만들어줘.
- 같은 표현 반복 금지.
- 과장된 광고 문구 금지.
- 매장명을 바꾸거나 지어내지 말 것.
- 이모티콘 금지.
- 실제 리뷰가 제공되지 않았다면 리뷰처럼 보이는 문장을 만들지 말 것.

[출력 JSON 형식]
{{
  "intro_title": "{store_name}",
  "intro_sub": "짧은 후킹 문구",
  "selected_concept": "메뉴 추천형 또는 위치 강조형 또는 챌린지형 또는 유행 패러디형",
  "sections": [
    {{"role": "음식", "sentences": ["자막 문장"]}}
  ],
  "voiceover_lines": [
    {{"time": "0~4초", "text": "자막/TTS 공통 문장", "role": "음식"}},
    {{"time": "4~8초", "text": "자막/TTS 공통 문장", "role": "조리"}},
    {{"time": "8~12초", "text": "자막/TTS 공통 문장", "role": "음식"}},
    {{"time": "12~16초", "text": "자막/TTS 공통 문장", "role": "오프닝"}},
    {{"time": "16~20초", "text": "자막/TTS 공통 문장", "role": "마무리"}}
  ],
  "hashtags": ["#마라탕", "#맛집", "#쇼츠몽"]
}}"""


def build_hashtags(store_info: dict[str, Any], store_intro: str, store_category_sub: str) -> list[str]:
    tags = []
    for menu in get_store_keywords(store_intro, "", store_category_sub)["menu_keywords"][:2]:
        tags.append(f"#{menu}")
    district = store_info.get("district", "")
    if district:
        tags.append(f"#{district.replace(' ', '')}맛집")
    tags.extend(["#맛집", "#쇼츠몽"])
    return list(dict.fromkeys(tags))[:5]


def image_quality_score(image_path: Path) -> float:
    if Image is None or ImageStat is None or not image_path.exists():
        return 0.0
    try:
        image = Image.open(image_path).convert("RGB")
        image.thumbnail((420, 420))
        stat = ImageStat.Stat(image)
        brightness = sum(stat.mean) / 3
        contrast = sum(stat.stddev) / 3
        exposure_penalty = abs(brightness - 145) * 0.35
        return max(0.0, contrast * 2.0 + brightness * 0.1 - exposure_penalty)
    except Exception:
        return 0.0


def save_social_asset(source_path: Path, output_path: Path) -> str:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if Image is None:
        shutil.copy2(source_path, output_path)
        return str(output_path)
    try:
        image = Image.open(source_path).convert("RGB")
        image.thumbnail((1600, 1600))
        output_path = output_path.with_suffix(".jpg")
        image.save(output_path, quality=92, optimize=True)
        return str(output_path)
    except Exception:
        shutil.copy2(source_path, output_path)
        return str(output_path)


def collect_social_post_assets(ordered_clips: list[dict[str, Any]], paths: RunPaths, max_assets: int = 6) -> list[dict[str, Any]]:
    assets_dir = paths.social / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    candidates: list[tuple[float, Path, dict[str, Any], str]] = []
    for item in ordered_clips:
        role = str(item.get("role") or "")
        source = Path(str(item.get("path") or ""))
        if is_image(source) and source.exists():
            candidates.append((image_quality_score(source), source, item, "image_original"))
            continue
        frames = [Path(str(frame)) for frame in item.get("representative_frames", []) if Path(str(frame)).exists()]
        if not frames and is_video(source) and source.exists():
            temp_frame_dir = paths.social / "_frames"
            temp_frames = extract_representative_frame(source, temp_frame_dir, len(candidates) + 1)
            frames = [Path(frame) for frame in temp_frames if Path(frame).exists()]
        for frame in frames:
            candidates.append((image_quality_score(frame), frame, item, "video_frame"))

    candidates.sort(key=lambda row: row[0], reverse=True)
    selected: list[dict[str, Any]] = []
    used_source_files: set[str] = set()
    for score, asset_path, item, asset_type in candidates:
        source_file = str(item.get("file") or asset_path.name)
        if source_file in used_source_files and len(selected) >= 3:
            continue
        used_source_files.add(source_file)
        out_name = f"{len(selected) + 1:02d}_{safe_slug(Path(source_file).stem)}.jpg"
        saved_path = save_social_asset(asset_path, assets_dir / out_name)
        selected.append(
            {
                "path": saved_path,
                "source_file": source_file,
                "asset_type": asset_type,
                "role": str(item.get("role") or ""),
                "primary_scene_type": str(item.get("primary_scene_type") or ""),
                "scene_tags": list(item.get("scene_tags") or []),
                "quality_score": round(score, 3),
            }
        )
        if len(selected) >= max_assets:
            break
    return selected


def build_social_post_texts(
    store_info: dict[str, Any],
    store_intro: str,
    store_category_sub: str,
    selected_concept: str,
    script: dict[str, Any],
    review_keywords: list[str],
    selected_review_quote: dict[str, str],
    event_keywords: list[str],
    post_assets: list[dict[str, Any]] | None = None,
) -> dict[str, str]:
    store_name = str(store_info.get("name") or "매장")
    district = str(store_info.get("district") or "").strip()
    voice_lines = get_voiceover_texts(script)
    hashtags = script.get("hashtags") or build_hashtags(store_info, store_intro, store_category_sub)
    hashtags_text = " ".join(str(tag) for tag in hashtags)
    keywords = get_store_keywords(store_intro, "", store_category_sub)
    menu_keywords = keywords.get("menu_keywords", [])[:3]
    menu_text = ", ".join(menu_keywords) or (store_category_sub or "대표 메뉴")
    event_text = event_keywords[0] if event_keywords else ""
    review_line = selected_review_quote.get("trimmed") or ""
    intro_parts = re.split(r"\n?이벤트/혜택\s*:\s*", store_intro, maxsplit=1)
    clean_intro = intro_parts[0].strip()
    if not event_text and len(intro_parts) > 1:
        event_text = natural_event_phrase(intro_parts[1].strip(), infer_food_profile(store_intro, "", store_category_sub, []))
    location_phrase = f"{district} 근처" if district else "근처"
    asset_lines = []
    for index, asset in enumerate(post_assets or [], start=1):
        source = asset.get("source_file") or Path(str(asset.get("path", ""))).name
        role = asset.get("role") or asset.get("primary_scene_type") or "첨부 이미지"
        asset_lines.append(f"- 이미지 {index}: `{Path(str(asset.get('path', ''))).name}` ({role}, 원본: {source})")
    asset_text = "\n".join(asset_lines) if asset_lines else "- 숏폼에서 사용한 대표 장면을 함께 첨부하면 좋습니다."

    instagram_lines = [
        f"{location_phrase}에서 {menu_text} 생각날 때 저장해둘 곳.",
        "",
        voice_lines[0] if voice_lines else f"{store_name}에서 한 끼 추천.",
        voice_lines[1] if len(voice_lines) > 1 else "메뉴 포인트가 잘 보이는 구성이에요.",
    ]
    if event_text:
        instagram_lines.append(f"방문할 때 {event_text}도 같이 체크해보세요.")
    if review_line:
        instagram_lines.append(f'후기 포인트: "{review_line}"')
    if post_assets:
        instagram_lines.append("첨부 이미지는 숏폼에서 잘 보이는 컷으로 골랐어요.")
    instagram_lines.extend(["", f"매장: {store_name}", hashtags_text])
    instagram_caption = "\n".join(line for line in instagram_lines if line is not None).strip()

    title_location = district or (keywords.get("location_keywords", [""])[0] if keywords.get("location_keywords") else "")
    blog_title = f"{title_location} 근처 {menu_keywords[0]} 찾는다면, {store_name}" if title_location and menu_keywords else f"{store_name} 방문 전 참고할 포인트"
    concept_sentence = {
        "메뉴 추천형": "대표 메뉴와 함께 먹기 좋은 조합을 중심으로 구성한 홍보 글입니다.",
        "위치 강조형": "주변에서 식사 장소를 찾는 상황에 맞춰 방문 동선을 자연스럽게 보여주는 글입니다.",
        "챌린지형": "강한 비주얼과 맛의 포인트를 살려 짧게 시선을 끄는 방향으로 정리했습니다.",
        "유행 패러디형": "가볍고 빠르게 읽히는 숏폼 말투를 게시글 문장으로 풀어낸 버전입니다.",
        "리뷰반응형": "제공된 리뷰 문장과 키워드를 바탕으로 신뢰 포인트를 살린 글입니다.",
    }.get(selected_concept, "숏폼에서 사용한 문장을 바탕으로 게시글용 설명을 정리했습니다.")
    blog_sections = [
        f"# {blog_title}",
        "",
        f"{location_phrase}에서 식사할 곳을 찾고 있다면 {store_name}을 한 번 체크해볼 만합니다.",
        clean_intro or f"{store_name}의 메뉴와 방문 포인트를 숏폼 콘텐츠에 맞춰 정리했습니다.",
        "",
        f"이번 콘텐츠는 **{selected_concept}** 콘셉트로 만들었습니다. {concept_sentence}",
        "",
        "## 추천 포인트",
    ]
    point_sentences = voice_lines[:4] or [f"{menu_text} 중심으로 소개하기 좋은 매장입니다."]
    for line in point_sentences:
        blog_sections.append(f"- {line}")
    blog_sections.extend(
        [
            "",
            "## 메뉴와 분위기",
            f"{menu_text} 중심으로 소개하면 매장의 특징이 가장 잘 드러납니다. 숏폼에서는 음식 클로즈업, 조리 장면, 매장 분위기 컷을 함께 사용해 방문자가 메뉴를 더 쉽게 상상할 수 있게 구성했습니다.",
        ]
    )
    if review_keywords:
        blog_sections.extend(["", "## 리뷰에서 볼 수 있는 키워드", "- " + " · ".join(review_keywords[:4])])
    if review_line:
        blog_sections.extend(["", "## 리뷰 인용", f"> {review_line}"])
    if event_text:
        blog_sections.extend(["", "## 이벤트/혜택", f"{event_text}도 함께 안내하면 방문 전 관심을 끌기 좋습니다. 혜택 문구는 과하게 강조하기보다 식사 흐름 안에서 자연스럽게 보여주는 편이 좋습니다."])
    blog_sections.extend(
        [
            "",
            "## 게시물 첨부 이미지 추천",
            asset_text,
            "",
            "## 방문 전 체크",
            "이 글은 숏폼 영상과 함께 올렸을 때 자연스럽게 읽히도록 만든 게시글 초안입니다. 실제 업로드 전에는 영업시간, 이벤트 진행 여부, 메뉴 가격처럼 변동될 수 있는 정보만 한 번 더 확인하면 좋습니다.",
            "",
            hashtags_text,
        ]
    )
    blog_post = "\n".join(blog_sections).strip()

    naver_lines = [
        f"{store_name}",
        f"{location_phrase}에서 {menu_text} 찾을 때 참고하기 좋은 매장입니다.",
        " / ".join(voice_lines[:3]) if voice_lines else "",
    ]
    if event_text:
        naver_lines.append(f"이벤트/혜택: {event_text}")
    if post_assets:
        naver_lines.append(f"첨부 이미지: {len(post_assets)}장")
    naver_lines.append(hashtags_text)
    naver_place_post = "\n".join(line for line in naver_lines if line).strip()

    return {
        "instagram_caption": instagram_caption,
        "instagram_hashtags": hashtags_text,
        "blog_post": blog_post,
        "naver_place_post": naver_place_post,
    }


def save_social_outputs(
    paths: RunPaths,
    ordered_clips: list[dict[str, Any]],
    store_info: dict[str, Any],
    store_intro: str,
    store_category_sub: str,
    selected_concept: str,
    script: dict[str, Any],
    review_keywords: list[str],
    selected_review_quote: dict[str, str],
    event_keywords: list[str],
) -> dict[str, Any]:
    # Deprecated: blog/Instagram/social post generation was removed from the active product flow.
    # Keep this no-op for backward compatibility with old notebooks that may import the helper.
    return {}
    paths.social.mkdir(parents=True, exist_ok=True)
    assets = collect_social_post_assets(ordered_clips, paths)
    texts = build_social_post_texts(
        store_info,
        store_intro,
        store_category_sub,
        selected_concept,
        script,
        review_keywords,
        selected_review_quote,
        event_keywords,
        assets,
    )
    files = {
        "instagram_caption": paths.social / "instagram_caption.txt",
        "instagram_hashtags": paths.social / "instagram_hashtags.txt",
        "blog_post": paths.social / "blog_post.md",
        "naver_place_post": paths.social / "naver_place_post.txt",
    }
    for key, path in files.items():
        path.write_text(texts[key], encoding="utf-8")
    summary = {
        "social_dir": str(paths.social),
        "files": {key: str(path) for key, path in files.items()},
        "post_assets": assets,
        "asset_count": len(assets),
    }
    write_json_file(paths.social / "social_outputs.json", summary)
    return summary


BLOG_TITLE_TEMPLATES = [
    "{local_area} {main_menu} 찾는다면 참고하기 좋은 {store_name}",
    "{location}에서 {main_menu} 생각날 때 가볼 만한 {store_name}",
    "{menu_and_side} 조합이 궁금할 때, {store_name}",
    "{local_area} 한 끼 추천, {combo_ro} 채우는 시간",
    "{store_name}, {location}에서 {main_menu} 먹고 싶을 때",
    "{category} 메뉴 찾는 날, {store_name}에서 보는 포인트",
    "{local_area} 식사 고민될 때 보기 좋은 {main_menu} 포인트",
    "{main_menu} 좋아한다면 체크해볼 {store_name}",
    "{location} 근처 메뉴 고민 줄여주는 {store_name}",
    "{taste_point_subject} 생각나는 날, {store_name} 방문 포인트",
    "{main_menu} 한 끼 기록, {store_name}에서 보는 조합",
    "{local_area}에서 든든하게 먹기 좋은 {main_menu}",
    "{store_name} 소개, {combo_subject} 어울리는 한 끼",
    "{location} 주변에서 {category} 찾는다면 참고할 곳",
    "{main_menu_with} 함께 보기 좋은 {store_name} 메뉴 포인트",
    "{store_name} 방문 전 알아두면 좋은 메뉴와 분위기",
    "{local_area} 점심 메뉴로 살펴본 {store_name}",
    "{main_menu} 당기는 날 기록해둘 {store_name}",
    "{location} 근처에서 발견한 {taste_point} 포인트",
    "{store_name}, {menu_and_side}를 함께 볼 수 있는 곳",
]

BLOG_INTRO_TEMPLATES = [
    "{local_area}에서 식사할 곳을 찾을 때 {store_name}은 한 번 살펴볼 만한 매장입니다.",
    "오늘처럼 {meal_context}가 고민되는 날에는 {combo}처럼 확실한 선택지가 도움이 됩니다.",
    "{main_menu_subject} 생각나는 날, 매장 분위기와 메뉴 포인트를 함께 정리해봤습니다.",
    "짧은 숏폼으로 먼저 본 장면을 바탕으로 방문 전에 알면 좋은 내용을 모았습니다.",
    "{location} 주변에서 가볍게 들를 곳을 찾는 분들에게 참고가 될 만한 글입니다.",
    "대표 메뉴와 방문 상황을 중심으로 {store_name}의 특징을 자연스럽게 풀어봤습니다.",
    "{taste_point_object} 좋아한다면 메뉴 선택 전에 한 번 체크해볼 만합니다.",
    "영상에 담긴 장면과 매장 소개를 바탕으로 어떤 점이 눈에 띄는지 정리했습니다.",
    "메뉴가 고민될 때는 음식 장면만 봐도 어느 정도 답이 나오곤 합니다.",
    "{store_name}은 {main_menu} 중심으로 소개하기 좋은 포인트가 분명한 매장입니다.",
    "{local_area}에서 든든한 한 끼가 필요할 때 참고하기 좋은 구성입니다.",
    "방문 전 메뉴와 분위기를 빠르게 파악할 수 있도록 핵심만 모았습니다.",
    "친구와 함께 가도, 혼자 들러도 부담 없는지 포인트를 나눠 정리했습니다.",
    "{combo_subject} 궁금한 분들을 위해 맛 포인트와 방문 포인트를 함께 적어봅니다.",
    "광고처럼 과하게 말하기보다 실제로 확인할 수 있는 정보 위주로 정리했습니다.",
    "숏폼에 쓰인 문장과 장면을 바탕으로 블로그용 설명을 다시 풀어낸 글입니다.",
    "점심, 저녁, 퇴근길처럼 상황별로 참고하기 좋게 구성했습니다.",
    "{visual_point_subject} 눈에 들어온다면 아래 포인트도 같이 보면 좋습니다.",
    "{category} 메뉴를 찾는 분들에게 도움이 될 만한 내용만 간단히 모았습니다.",
    "{store_name} 방문을 고민한다면 메뉴, 분위기, 혜택을 순서대로 확인해보세요.",
]

BLOG_STORE_OVERVIEW_TEMPLATES = [
    "{store_name}은 {local_area}에서 {main_menu_object} 중심으로 소개하기 좋은 매장입니다.",
    "매장 소개에서 가장 먼저 보이는 포인트는 {combo_with} 부담 없는 방문 상황입니다.",
    "{category} 분위기를 찾는 분들에게 메뉴 구성이 비교적 명확하게 보입니다.",
    "영상에서는 음식 클로즈업과 매장 장면을 함께 사용해 첫인상을 잡았습니다.",
    "{store_name}의 장점은 메뉴 포인트와 방문 맥락이 한눈에 들어온다는 점입니다.",
    "{main_menu_object} 중심으로 {taste_point_with} 조합 포인트를 보여주기 좋습니다.",
    "매장 정보는 과장보다 메뉴와 동선 중심으로 정리하는 편이 잘 어울립니다.",
    "{location} 주변에서 들르기 좋은 식사 선택지로 소개할 수 있습니다.",
    "대표 장면은 메뉴, 조리, 매장 분위기가 자연스럽게 이어지도록 구성했습니다.",
    "처음 보는 사람도 어떤 메뉴를 기대하면 좋을지 쉽게 알 수 있는 흐름입니다.",
    "{store_name}은 짧은 영상과 블로그 글을 함께 올렸을 때 정보 전달이 잘 됩니다.",
    "메뉴명만 반복하기보다 {taste_point}, {visual_point}, 방문 상황을 같이 보여주는 구성이 좋습니다.",
    "업로드한 이미지와 영상은 실제 게시글 첨부 이미지로 활용하기 좋습니다.",
    "매장의 분위기는 음식 장면과 함께 보여줄 때 더 자연스럽게 전달됩니다.",
    "{store_name}을 소개할 때는 메뉴 조합과 위치 맥락을 균형 있게 담는 편이 좋습니다.",
]

BLOG_MENU_POINT_TEMPLATES = [
    "{combo_topic} 한 끼를 제대로 채우고 싶을 때 어울리는 구성입니다.",
    "{taste_point_object} 좋아한다면 {main_menu} 쪽 장면을 먼저 보여주는 구성이 좋습니다.",
    "{visual_point_subject} 잘 보이는 컷은 게시글 첫 이미지로도 활용하기 좋습니다.",
    "{main_menu}만 강조하기보다 {sub_menu}까지 함께 보여주면 조합이 더 선명해집니다.",
    "음식 장면은 가까운 컷과 전체 컷을 섞어야 메뉴의 매력이 더 잘 보입니다.",
    "{challenge_point_subject} 강한 메뉴라면 짧은 후킹 문장과 잘 어울립니다.",
    "사이드까지 함께 소개하면 단품보다 방문 이유가 더 자연스럽게 만들어집니다.",
    "{taste_point_with} 식사 상황을 연결하면 광고 문구보다 편하게 읽힙니다.",
    "점심 메뉴로도, 저녁 한 끼로도 떠올리기 좋은 포인트가 있습니다.",
    "{menu_pair}는 영상과 사진에서 모두 설명하기 쉬운 조합입니다.",
    "첫 장면에서 메뉴가 바로 보이면 글을 읽기 전에도 관심을 끌 수 있습니다.",
    "먹음직한 장면은 과장 없이 메뉴의 특징을 보여주는 데 가장 효과적입니다.",
    "{main_menu}의 특징은 짧게 말하되, 글에서는 재료와 분위기까지 보완하면 좋습니다.",
    "조리 장면이 있다면 완성 메뉴와 이어서 보여주는 흐름이 자연스럽습니다.",
    "메뉴 설명은 길게 늘리기보다 실제 사진과 함께 짧게 붙이는 편이 읽기 좋습니다.",
    "{category} 메뉴 특성상 {taste_point_object} 먼저 짚어주면 이해가 빠릅니다.",
    "오늘 메뉴 고민을 줄여주는 선택지로 소개하기 좋은 구성입니다.",
    "한 입의 느낌보다 전체 식사 만족도를 보여주는 문장과 잘 맞습니다.",
    "같이 먹기 좋은 메뉴를 곁들이면 게시글의 정보성이 더 올라갑니다.",
    "영상 자막에 나온 문장과 글의 메뉴 설명을 맞추면 콘텐츠가 더 통일감 있게 보입니다.",
]

BLOG_VISIT_POINT_TEMPLATES = [
    "{local_area}에서 이동 중 식사할 곳을 찾는다면 동선에 넣어두기 좋습니다.",
    "혼자 방문해도 부담 없는 한 끼로 소개할 수 있습니다.",
    "친구와 같이 메뉴를 나눠 먹기에도 자연스러운 구성입니다.",
    "점심시간처럼 빠르게 메뉴를 고르고 싶을 때 참고하기 좋습니다.",
    "퇴근길에 들를 곳을 찾는 사람에게도 부담 없이 안내할 수 있습니다.",
    "처음 방문하는 사람에게는 메뉴 조합과 위치 정보를 함께 보여주는 편이 좋습니다.",
    "{location} 주변에서 메뉴를 고민하는 상황을 떠올리면 글 흐름이 자연스럽습니다.",
    "데이트나 약속 전후로 가볍게 들를 수 있는지 확인해볼 만합니다.",
    "가족과 함께 갈 때는 메뉴의 자극 정도와 분위기 설명을 곁들이면 좋습니다.",
    "방문 유도 문장은 강하게 밀기보다 기억해두라는 정도가 더 자연스럽습니다.",
    "사진을 함께 올릴 때는 매장 외관이나 메뉴 컷을 순서대로 배치하면 좋습니다.",
    "짧은 영상으로 관심을 끌고, 블로그 글에서는 방문 전 정보를 보완하는 구성이 맞습니다.",
    "가까운 곳에서 든든하게 먹고 싶은 상황을 중심으로 풀어내기 좋습니다.",
    "주변 일정 사이에 넣기 좋은 식사 선택지로 설명할 수 있습니다.",
    "혼밥, 친구 식사, 점심 메뉴처럼 여러 상황에 맞춰 읽히는 장점이 있습니다.",
    "매장 소개가 짧아도 메뉴와 장면만으로 방문 포인트를 만들 수 있습니다.",
    "지역명은 한두 번만 자연스럽게 넣어도 검색성과 정보성이 충분합니다.",
    "후반부에는 저장하거나 방문 전 확인하라는 문장으로 마무리하면 좋습니다.",
    "이벤트가 있다면 방문 전에 확인할 정보로 따로 정리하는 편이 좋습니다.",
    "영상에서 사용한 대표 컷은 글 중간중간 배치하면 흐름이 끊기지 않습니다.",
]

BLOG_EVENT_TEMPLATES = [
    "{event}도 진행 중이라 방문 전 함께 확인해보면 좋습니다.",
    "식사 흐름 안에서 {event_object} 자연스럽게 안내할 수 있습니다.",
    "{event_topic} 메뉴 소개 뒤에 짧게 덧붙이면 과하지 않게 전달됩니다.",
    "혜택이 있는 경우에는 방문 전 체크 포인트로 정리하는 편이 좋습니다.",
    "{event_subject} 있다면 주문 전 직원에게 한 번 확인해보면 좋습니다.",
    "이벤트는 변동될 수 있으니 실제 방문 전 확인하는 것을 권장합니다.",
    "메뉴를 즐긴 뒤 {event}까지 챙길 수 있다면 만족도가 더 올라갑니다.",
    "혜택 문구는 크게 과장하기보다 사실 중심으로 적는 편이 신뢰감 있습니다.",
    "{event_topic} 블로그 본문 중간보다 마무리 전 체크 포인트로 넣기 좋습니다.",
    "방문 이유가 메뉴라면, {event_topic} 가볍게 덧붙이는 포인트로 충분합니다.",
]

BLOG_CLOSING_TEMPLATES = [
    "{local_area}에서 {main_menu_subject} 생각날 때 한 번 참고해보세요.",
    "방문 전 메뉴와 혜택 정보는 한 번 더 확인하면 좋습니다.",
    "짧은 영상과 함께 올리면 메뉴 분위기가 더 잘 전달될 글입니다.",
    "오늘 메뉴를 고르는 데 도움이 되는 기록이 되었으면 합니다.",
    "{store_name}이 궁금했다면 대표 메뉴와 방문 상황을 함께 살펴보세요.",
    "근처에서 식사 장소를 찾는 분들에게 작은 참고가 되길 바랍니다.",
    "사진과 영상 컷을 함께 올리면 훨씬 자연스러운 소개글이 됩니다.",
    "과장 없이 메뉴와 분위기만 보고 선택할 수 있게 정리했습니다.",
    "다음 방문 후보로 저장해두기 좋은 한 끼입니다.",
    "실제 방문 전 운영 정보와 이벤트는 다시 확인해보세요.",
]

INSTAGRAM_HOOK_TEMPLATES = [
    "오늘 저녁은 이걸로 정리.",
    "{local_area}라면 저장해둘 곳.",
    "이 조합, 그냥 지나치기 어렵다.",
    "{main_menu} 생각나는 날엔 여기.",
    "한 끼 제대로 먹고 싶은 날.",
    "이런 메뉴 찾고 있었다면.",
    "오늘 메뉴 고민 줄여드립니다.",
    "이 비주얼 보고 그냥 지나감?",
    "친구랑 같이 가기 좋은 조합.",
    "혼밥 메뉴 고민될 때 체크.",
    "퇴근길에 들르기 좋은 한 끼.",
    "달달한 거 필요한 날엔 여기.",
    "바삭한 거 좋아하면 체크.",
    "국물 당기는 날 저장.",
    "분위기 있는 한 끼 찾는다면.",
    "{combo}, 오늘은 이걸로.",
    "한 번 보면 생각나는 메뉴.",
    "가볍게 들렀다가 든든하게.",
    "{taste_point} 좋아하면 집중.",
    "여기 그냥 지나치면 아쉬움.",
    "오늘 동선에 넣어둘 한 끼.",
    "메뉴 고민 끝내는 조합.",
    "짧게 보고 바로 저장할 곳.",
    "{visual_point}부터 시선 고정.",
    "이런 조합은 못 참지.",
    "점심 후보에 올려둘 곳.",
    "같이 먹으면 더 좋은 조합.",
    "오늘 먹고 싶은 건 이쪽.",
    "한 입 포인트 확실한 메뉴.",
    "다음 약속 장소 후보.",
]

INSTAGRAM_BODY_TEMPLATES = [
    "{combo_ro} 시작하면 한 끼 흐름이 깔끔합니다.",
    "{taste_point_subject} 좋아 보이는 장면을 먼저 담았어요.",
    "메뉴 컷과 분위기 컷을 같이 보면 선택이 쉬워집니다.",
    "{main_menu}만 보기보다 {sub_menu}까지 같이 보면 더 좋습니다.",
    "짧은 영상으로 먼저 보고, 저장해두기 좋은 구성입니다.",
    "{local_area}에서 메뉴 고민될 때 꺼내보기 좋습니다.",
    "과하게 말하지 않아도 장면이 설명해주는 메뉴입니다.",
    "오늘처럼 한 끼가 애매할 때 떠올리기 좋습니다.",
    "{visual_point_subject} 잘 보여서 첫 컷으로도 괜찮습니다.",
    "먹고 싶은 포인트가 분명한 메뉴라 짧게 보여주기 좋습니다.",
    "혼자 먹어도, 같이 먹어도 어울리는 한 끼입니다.",
    "방문 전에 메뉴 분위기만 빠르게 확인하기 좋습니다.",
    "{category} 당기는 날에 맞는 선택지입니다.",
    "사진으로도 영상으로도 설명이 쉬운 조합입니다.",
    "메뉴와 동선이 잘 맞으면 더 부담 없이 들를 수 있습니다.",
    "한 줄로 말하면, 오늘 메뉴 후보에 넣기 좋은 곳입니다.",
    "대표 컷만 봐도 어떤 메뉴인지 바로 느껴집니다.",
    "음식 장면을 먼저 보고 방문 포인트를 이어서 확인하면 좋아요.",
    "짧지만 필요한 정보는 놓치지 않게 담았습니다.",
    "영상 속 자막과 같은 흐름으로 게시글도 정리했어요.",
]

INSTAGRAM_MENU_POINT_TEMPLATES = [
    "{taste_point}부터 들어오는 메뉴.",
    "{combo_topic} 같이 봐야 완성.",
    "{sub_menu}까지 곁들이면 더 좋습니다.",
    "{challenge_point} 좋아하면 체크.",
    "{visual_point_subject} 첫 장면부터 확실합니다.",
    "한 입 포인트가 분명한 구성.",
    "사이드까지 챙기면 만족감이 올라갑니다.",
    "오늘은 {main_menu} 쪽으로 마음이 갑니다.",
    "같이 먹기 좋은 조합으로 정리.",
    "먹기 전부터 메뉴 선택 완료.",
    "가볍게 먹어도 든든하게 남는 한 끼.",
    "사진으로도 맛 포인트가 잘 보입니다.",
    "자극적인 말보다 메뉴 장면이 더 설득력 있습니다.",
    "{main_menu} 좋아하면 충분히 볼 만합니다.",
    "식감과 비주얼을 같이 보여주기 좋은 메뉴.",
    "짧은 컷에서도 맛 포인트가 바로 보입니다.",
    "혼자 먹기에도 괜찮은 구성.",
    "친구와 나눠 먹기에도 좋은 메뉴.",
    "오늘 한 끼 후보로 기억.",
    "메뉴 고민을 줄여주는 조합.",
    "국물, 식감, 사이드 중 하나는 확실히 잡히는 메뉴.",
    "한 가지 메뉴보다 조합으로 볼 때 더 좋습니다.",
    "밥 먹는 시간이 기다려지는 컷.",
    "과하게 꾸미지 않아도 먹음직하게 보입니다.",
    "첫 컷에서 메뉴가 바로 읽히는 게 장점.",
    "비주얼보다 실제 한 끼 느낌을 살렸습니다.",
    "가까운 곳에서 먹기 좋은 메뉴.",
    "메뉴명보다 맛 포인트가 먼저 보이는 장면.",
    "오늘의 저장 포인트는 이 조합.",
    "짧게 봐도 충분히 기억나는 메뉴.",
]

INSTAGRAM_VISIT_CONTEXT_TEMPLATES = [
    "{local_area}에서 뭐 먹지 싶을 때.",
    "점심시간에 빠르게 든든하게.",
    "퇴근길에 들르기 좋은 한 끼.",
    "친구랑 나눠 먹기 좋은 구성.",
    "혼밥 메뉴 고민될 때 참고.",
    "주변 일정 사이에 넣기 좋습니다.",
    "가볍게 들렀다가 배부르게 나오는 흐름.",
    "처음 가도 메뉴 선택이 어렵지 않게.",
    "근처 갈 일 있을 때 기억해두기.",
    "오늘 동선에 맞으면 바로 후보.",
    "가족과 같이 가도 부담 없는 분위기.",
    "데이트 전후로 가볍게 들르기 좋습니다.",
    "학교 근처 메뉴 고민을 줄여주는 곳.",
    "회사 근처 점심 후보로 체크.",
    "늦은 저녁 메뉴 고민될 때.",
    "매장 분위기와 메뉴 컷을 같이 보기 좋습니다.",
    "방문 전 영상으로 먼저 확인.",
    "같이 갈 사람에게 보내기 좋은 콘텐츠.",
    "저장해두면 다음 메뉴 고민이 줄어듭니다.",
    "약속 전 간단히 공유하기 좋은 곳.",
]

INSTAGRAM_REVIEW_EVENT_TEMPLATES = [
    "후기에서 자주 보인 포인트는 {review_keyword}.",
    "실제 리뷰에 나온 문장: “{review_quote}”",
    "방문자들이 많이 언급한 건 {review_keyword}.",
    "리뷰 포인트까지 보면 선택이 쉬워집니다.",
    "리뷰에서 보인 장점을 짧게 모았습니다.",
    "{event}도 함께 확인해보세요.",
    "식사 후 {event}까지 챙길 수 있어요.",
    "방문 전 {event} 여부는 한 번 체크.",
    "메뉴에 {event}까지 더해지는 구성.",
    "혜택은 변동될 수 있으니 방문 전 확인.",
    "실사용자 후기 기준으로 보면 {review_keyword_subject} 눈에 띕니다.",
    "리뷰 문장은 과장 없이 짧게만 담았습니다.",
    "제공된 리뷰에서 확인한 포인트를 반영했습니다.",
    "이벤트는 메뉴 소개 뒤에 가볍게 체크.",
    "{event_subject} 있다면 놓치지 말기.",
]

INSTAGRAM_CTA_TEMPLATES = [
    "근처에서 메뉴 고민될 때 저장.",
    "같이 갈 사람한테 보내기.",
    "오늘 동선에 넣어두기.",
    "다음 한 끼 후보로 체크.",
    "메뉴 고민 줄이고 싶으면 저장.",
    "친구랑 갈 곳 찾을 때 공유.",
    "방문 전 메뉴 컷 먼저 확인.",
    "다음에 생각나면 다시 보기.",
    "근처 갈 일 있으면 열어보기.",
    "오늘 저녁 후보로 저장.",
    "혼밥 메뉴 고민될 때 꺼내보기.",
    "점심 후보 리스트에 추가.",
    "퇴근길 메뉴로 기억.",
    "같이 먹을 사람 태그.",
    "이 조합 궁금하면 저장.",
    "방문 전 이벤트 정보 확인.",
    "먹고 싶은 날 바로 찾기.",
    "주변 친구에게 공유.",
    "오늘 메뉴 정하기 전에 체크.",
    "다음 약속 장소 후보로 저장.",
]

POST_CONCEPT_TEMPLATES = {
    "메뉴 추천형": {
        "blog_intro": ["{combo}처럼 메뉴 조합이 분명한 곳은 방문 전 선택이 쉬운 편입니다."],
        "instagram_hook": ["오늘 메뉴 고민 끝내는 조합.", "{combo}, 이건 같이 봐야 합니다."],
    },
    "위치 강조형": {
        "blog_intro": ["{local_area}에서 식사 동선이 고민될 때 참고하기 좋은 매장입니다."],
        "instagram_hook": ["{local_area}에서 뭐 먹지 싶을 때.", "오늘 동선에 넣어두기 좋은 한 끼."],
    },
    "챌린지형": {
        "blog_intro": ["{challenge_point} 포인트가 있는 메뉴는 짧은 영상에서 먼저 시선을 끌기 좋습니다."],
        "instagram_hook": ["{challenge_point} 참기 가능?", "이 비주얼은 그냥 못 지나침."],
    },
    "유행 패러디형": {
        "blog_intro": ["짧은 후킹 문장과 실제 메뉴 포인트를 함께 보여주는 방향으로 정리했습니다."],
        "instagram_hook": ["이거 나만 이제 알았어?", "이 조합, 안 먹어보면 아쉬움."],
    },
    "리뷰반응형": {
        "blog_intro": ["제공된 리뷰에서 확인한 키워드를 중심으로 방문 포인트를 정리했습니다."],
        "instagram_hook": ["후기에서 많이 나온 포인트만.", "리뷰 키워드로 먼저 보는 한 끼."],
    },
}

FOOD_POST_PHRASES = {
    "mara_hotpot": {
        "category": "중식",
        "taste": "진한 국물",
        "visit": "얼얼한 메뉴가 생각나는 날",
        "avoid": ["달달함 참기", "디저트"],
    },
    "mara_stirfry": {"category": "중식", "taste": "마라 향", "visit": "매콤한 볶음이 생각나는 날", "avoid": ["국물"]},
    "crispy_chinese": {"category": "중식", "taste": "바삭한 식감", "visit": "사이드까지 챙기고 싶은 날", "avoid": ["국물"]},
    "donkatsu": {"category": "일식", "taste": "바삭한 식감", "visit": "정갈한 한 끼가 필요한 날", "avoid": ["매운맛", "얼얼"]},
    "pasta": {"category": "양식", "taste": "소스 풍미", "visit": "분위기 있는 식사가 필요한 날", "avoid": ["매운맛", "국물"]},
    "tteokbokki": {"category": "분식", "taste": "매콤달콤한 맛", "visit": "친구와 분식이 당기는 날", "avoid": ["라멘"]},
    "cafe_dessert": {"category": "카페·디저트", "taste": "달달한 조합", "visit": "쉬어가고 싶은 날", "avoid": ["매운맛", "얼얼", "국물"]},
    "chicken_fastfood": {"category": "치킨·패스트푸드", "taste": "바삭한 식감", "visit": "야식이나 주말 메뉴가 필요한 날", "avoid": ["국물"]},
    "korean_meal": {"category": "한식", "taste": "든든함", "visit": "편한 한 끼가 필요한 날", "avoid": ["달달함"]},
    "generic_food": {"category": "음식", "taste": "맛 포인트", "visit": "한 끼가 고민되는 날", "avoid": []},
}


def normalize_post_mode(value: str) -> str:
    mapping = {
        "둘 다 생성": "both",
        "네이버 블로그 글 생성": "blog",
        "인스타그램 게시글 생성": "instagram",
        "생성 안 함": "none",
        "both": "both",
        "blog": "blog",
        "instagram": "instagram",
        "none": "none",
    }
    return mapping.get(str(value or "both"), "both")


def build_post_context(
    store_name: str,
    store_description: str,
    store_category_main: str,
    store_category_sub: str,
    store_info: dict[str, Any],
    selected_concept: str,
    target_audience: str,
    tone_style: str,
    voiceover_lines: list[dict[str, Any]],
    review_keywords: list[str] | None,
    selected_review_quote: str,
    event_keywords: list[str] | None,
    used_media_items: list[dict[str, Any]] | None,
) -> tuple[dict[str, str], dict[str, list[str]], str]:
    context, keywords, food_profile = build_template_context(
        selected_concept,
        used_media_items or [],
        {**store_info, "name": store_name or store_info.get("name", "")},
        store_description,
        store_category_main,
        store_category_sub,
        target_audience,
        tone_style,
    )
    if not keywords.get("location_keywords") and not str(store_info.get("address") or "").strip():
        context["location"] = "가까운 곳"
        context["local_area"] = "근처"
    food_meta = FOOD_POST_PHRASES.get(food_profile, FOOD_POST_PHRASES["generic_food"])
    review_keywords = review_keywords or []
    event_keywords = event_keywords or keywords.get("event_keywords", [])
    voice_texts = [str(line.get("text", "")).strip() for line in voiceover_lines if str(line.get("text", "")).strip()]
    main_menu = context.get("main_menu", "")
    sub_menu = context.get("sub_menu", "")
    combo_text = context.get("combo", "")
    event_text = (event_keywords or keywords.get("event_keywords", []) or [context.get("event", "")])[0] if (event_keywords or keywords.get("event_keywords", []) or [context.get("event", "")]) else ""
    review_keyword = (review_keywords or [""])[0]
    taste_point = context.get("taste_point", "")
    visual_point = context.get("visual_point", "")
    challenge_point = context.get("challenge_point", "")
    menu_and_side = f"{attach_particle(main_menu, '과', '와')} {sub_menu}".strip() if main_menu and sub_menu else (main_menu or sub_menu)
    context.update(
        {
            "store_name": store_name or context.get("store_name", "매장"),
            "store_description": re.sub(r"\s+", " ", store_description or "").strip(),
            "category": store_category_main if store_category_main and store_category_main != "선택 안 함" else food_meta.get("category", "음식"),
            "food_category": food_meta.get("category", "음식"),
            "food_taste": food_meta.get("taste", context.get("taste_point", "맛 포인트")),
            "food_avoid": "|".join(food_meta.get("avoid", [])),
            "menu_and_side": menu_and_side,
            "main_menu_with": attach_particle(main_menu, "과", "와") if main_menu else "",
            "main_menu_subject": attach_particle(main_menu, "이", "가") if main_menu else "",
            "main_menu_object": attach_particle(main_menu, "을", "를") if main_menu else "",
            "combo_ro": attach_particle(combo_text, "으로", "로") if combo_text else "",
            "combo_subject": attach_particle(combo_text, "이", "가") if combo_text else "",
            "combo_topic": attach_particle(combo_text, "은", "는") if combo_text else "",
            "combo_with": attach_particle(combo_text, "과", "와") if combo_text else "",
            "event_object": attach_particle(event_text, "을", "를") if event_text else "",
            "event_subject": attach_particle(event_text, "이", "가") if event_text else "",
            "event_topic": attach_particle(event_text, "은", "는") if event_text else "",
            "taste_point_subject": attach_particle(taste_point, "이", "가") if taste_point else "",
            "taste_point_object": attach_particle(taste_point, "을", "를") if taste_point else "",
            "taste_point_with": attach_particle(taste_point, "과", "와") if taste_point else "",
            "visual_point_subject": attach_particle(visual_point, "이", "가") if visual_point else "",
            "visual_point_object": attach_particle(visual_point, "을", "를") if visual_point else "",
            "challenge_point_subject": attach_particle(challenge_point, "이", "가") if challenge_point else "",
            "review_keyword_subject": attach_particle(review_keyword, "이", "가") if review_keyword else "",
            "visit_context": food_meta.get("visit", "한 끼가 고민되는 날"),
            "review_keyword": review_keyword,
            "review_quote": selected_review_quote or "",
            "event": (event_keywords or [context.get("event", "")])[0] if (event_keywords or [context.get("event", "")]) else "",
            "voice_line_1": voice_texts[0] if voice_texts else "",
            "voice_line_2": voice_texts[1] if len(voice_texts) > 1 else "",
            "target_audience": target_audience,
            "tone_style": tone_style,
            "local_area": context.get("local_area") or context.get("location") or "근처",
        }
    )
    keywords["event_keywords"] = list(dict.fromkeys(event_keywords))
    return context, keywords, food_profile


def _select_template_line(pool: list[str], context: dict[str, str], used: list[str], template_ids: dict[str, str], group: str) -> str:
    candidates = list(pool)
    random.shuffle(candidates)
    banned_words = [word for word in str(context.get("food_avoid", "")).split("|") if word]
    for template in candidates:
        line = format_template_line(template, context)
        if not line or line in used:
            continue
        if any(word in line for word in banned_words):
            continue
        used.append(line)
        try:
            template_ids[group] = f"{group}_{pool.index(template):03d}"
        except ValueError:
            template_ids[group] = group
        return line
    line = format_template_line(candidates[0], context) if candidates else ""
    if line and any(word in line for word in banned_words):
        line = ""
    if line:
        used.append(line)
    template_ids.setdefault(group, group)
    return line


def _post_repeated_words(text: str) -> dict[str, int]:
    tokens = re.findall(r"[가-힣A-Za-z0-9]{2,}", text)
    stop = {"있습니다", "좋습니다", "합니다", "그리고", "오늘", "메뉴", "매장", "한끼", "한", "있는", "없는"}
    counts: dict[str, int] = {}
    for token in tokens:
        if token in stop or len(token) < 2:
            continue
        counts[token] = counts.get(token, 0) + 1
    return {key: value for key, value in counts.items() if value >= 3}


def _remove_fake_review_claims(text: str, has_real_review: bool) -> str:
    if has_real_review:
        return text
    replacements = {
        "후기에서 자주 보인": "매장 소개에서 보이는",
        "후기에서 많이 나온": "콘텐츠에서 강조한",
        "실제 리뷰에 나온 문장:": "매장 포인트:",
        "방문자들이 많이 언급한": "소개글에서 확인한",
        "리뷰 포인트": "방문 포인트",
        "리뷰에서 보인": "매장 소개에 담긴",
        "제공된 리뷰에서 확인한": "매장 소개에서 확인한",
        "실사용자 후기 기준으로 보면": "메뉴 포인트로 보면",
        "리뷰 키워드": "메뉴 키워드",
        "검증된": "확인할 수 있는",
        "후기": "소개",
    }
    cleaned = text
    for old, new in replacements.items():
        cleaned = cleaned.replace(old, new)
    return cleaned


def validate_and_refine_post_text(
    post: dict[str, Any],
    platform: str,
    selected_concept: str,
    target_audience: str,
    food_context: str,
    has_real_review: bool,
) -> dict[str, Any]:
    text_parts: list[str] = []
    for key in ["title", "intro", "store_overview", "menu_point", "visit_point", "review_or_event_point", "closing", "caption", "hook", "event_or_review_line", "cta"]:
        value = post.get(key)
        if isinstance(value, str):
            text_parts.append(value)
    for line in post.get("body_lines", []) if isinstance(post.get("body_lines"), list) else []:
        text_parts.append(str(line))
    full_text = "\n".join(text_parts)
    repeated = _post_repeated_words(full_text)
    refined = False

    if not has_real_review:
        for key in ["intro", "store_overview", "menu_point", "visit_point", "review_or_event_point", "closing", "caption", "hook", "event_or_review_line", "cta"]:
            if isinstance(post.get(key), str):
                refined_value = _remove_fake_review_claims(post[key], False)
                if refined_value != post[key]:
                    post[key] = refined_value
                    refined = True
        if isinstance(post.get("body_lines"), list):
            refined_lines = [_remove_fake_review_claims(str(line), False) for line in post["body_lines"]]
            if refined_lines != post["body_lines"]:
                post["body_lines"] = refined_lines
                refined = True
            if platform == "instagram":
                post["caption"] = "\n".join(
                    [post.get("hook", ""), "", *post.get("body_lines", []), post.get("event_or_review_line", ""), "", post.get("cta", ""), " ".join(post.get("hashtags", []))]
                ).strip()

    if platform == "instagram":
        caption = str(post.get("caption", ""))
        if caption.count("!") > 2:
            post["caption"] = caption.replace("!", ".", caption.count("!") - 2)
            refined = True
    validation = {
        "platform": platform,
        "selected_concept": selected_concept,
        "target_audience": target_audience,
        "food_context": food_context,
        "has_real_review": has_real_review,
        "repeated_words": repeated,
        "refined_post_used": refined,
        "passed": True,
    }
    post["post_validation_result"] = validation
    post["repeated_words"] = repeated
    post["refined_post_used"] = refined
    return validation


def build_blog_post_prompt(context: dict[str, str], selected_concept: str, target_audience: str, voiceover_lines: list[dict[str, Any]], review_keywords: list[str], event_keywords: list[str]) -> str:
    return f"""너는 F&B 매장 홍보용 네이버 블로그 글을 쓰는 콘텐츠 에디터다.
반드시 JSON으로만 답한다.
매장명: {context.get('store_name')}
매장소개: {context.get('store_description')}
카테고리: {context.get('category')}
대표메뉴: {context.get('main_menu')}, {context.get('sub_menu')}
선택 콘셉트: {selected_concept}
타겟: {target_audience}
영상 자막/TTS 원문: {[line.get('text') for line in voiceover_lines]}
리뷰 키워드: {review_keywords}
이벤트/혜택: {event_keywords}
리뷰가 없으면 손님/후기/검증 표현을 만들지 말고, 실제 입력값 기반으로 title, intro, store_overview, menu_point, visit_point, review_or_event_point, closing, hashtags를 작성한다."""


def build_instagram_post_prompt(context: dict[str, str], selected_concept: str, target_audience: str, voiceover_lines: list[dict[str, Any]], review_keywords: list[str], event_keywords: list[str]) -> str:
    return f"""너는 F&B 숏폼 인스타그램 캡션을 쓰는 콘텐츠 에디터다.
반드시 JSON으로만 답한다.
매장명: {context.get('store_name')}
매장소개: {context.get('store_description')}
카테고리: {context.get('category')}
대표메뉴: {context.get('main_menu')}, {context.get('sub_menu')}
선택 콘셉트: {selected_concept}
타겟: {target_audience}
영상 자막/TTS 원문: {[line.get('text') for line in voiceover_lines]}
리뷰 키워드: {review_keywords}
이벤트/혜택: {event_keywords}
첫 줄 hook, body_lines 3~6개, event_or_review_line, cta, hashtags를 작성한다. 리뷰가 없으면 후기처럼 보이는 표현은 금지한다."""


def _join_sentences(*parts: str) -> str:
    seen: set[str] = set()
    cleaned: list[str] = []
    for part in parts:
        for sentence in re.split(r"(?<=[.!?。])\s+|(?<=다\.)\s*", str(part or "").strip()):
            sentence = re.sub(r"\s+", " ", sentence).strip()
            if not sentence:
                continue
            if sentence[-1] not in ".!?":
                sentence += "."
            if sentence not in seen:
                seen.add(sentence)
                cleaned.append(sentence)
    return " ".join(cleaned)


def media_role_summary(used_media_items: list[dict[str, Any]] | None) -> str:
    items = used_media_items or []
    if not items:
        return "업로드한 대표 장면을 바탕으로 메뉴와 방문 포인트를 함께 정리했습니다."
    roles = [str(item.get("role") or item.get("primary_scene_type") or "").strip() for item in items]
    role_counts: dict[str, int] = {}
    for role in roles:
        if role:
            role_counts[role] = role_counts.get(role, 0) + 1
    role_text = ", ".join(f"{role} {count}개" for role, count in list(role_counts.items())[:4])
    return f"이번 생성에는 업로드한 미디어 {len(items)}개가 사용됐고, {role_text or '메뉴 장면'} 중심으로 흐름을 잡았습니다."


def enrich_blog_sections(
    context: dict[str, str],
    store_description: str,
    selected_concept: str,
    voiceover_lines: list[dict[str, Any]],
    used_media_items: list[dict[str, Any]] | None,
    intro: str,
    store_overview: str,
    menu_point: str,
    visit_point: str,
    review_or_event_point: str,
    closing: str,
) -> dict[str, str]:
    voice_texts = [str(line.get("text", "")).strip() for line in voiceover_lines if str(line.get("text", "")).strip()]
    voice_summary = " / ".join(voice_texts[:3])
    media_summary = media_role_summary(used_media_items)
    event = context.get("event", "")
    store_desc = re.sub(r"\s+", " ", store_description or "").strip()
    if "이벤트/혜택:" in store_desc:
        store_desc = store_desc.split("이벤트/혜택:", 1)[0].strip()
    concept_sentence = {
        "메뉴 추천형": "메뉴 추천형에서는 대표 메뉴와 같이 먹기 좋은 조합이 가장 먼저 보이도록 구성하는 편이 좋습니다.",
        "위치 강조형": "위치 강조형에서는 지역명만 반복하기보다, 주변에서 식사할 상황을 자연스럽게 떠올리게 만드는 흐름이 중요합니다.",
        "챌린지형": "챌린지형에서는 강한 비주얼이나 맛의 포인트를 짧게 보여주고, 본문에서는 실제 메뉴 설명으로 균형을 맞추는 편이 좋습니다.",
        "유행 패러디형": "유행 패러디형은 짧은 문장으로 관심을 끌되, 블로그 본문에서는 메뉴와 방문 정보를 차분하게 풀어주는 방식이 어울립니다.",
        "리뷰반응형": "리뷰반응형은 실제 제공된 리뷰 문장이나 키워드가 있을 때만 신뢰 포인트를 함께 정리하는 방식이 안전합니다.",
    }.get(selected_concept, "선택된 콘셉트에 맞춰 숏폼의 흐름을 게시글 문장으로 풀었습니다.")
    intro = _join_sentences(
        intro,
        f"{context.get('main_menu_subject')} 생각날 때 어떤 장면을 먼저 보면 좋을지, 영상에 사용된 흐름을 기준으로 정리했습니다.",
        concept_sentence,
    )
    if store_desc:
        store_overview = _join_sentences(
            store_overview,
            f"매장 소개에 따르면 {store_desc}",
            media_summary,
        )
    else:
        store_overview = _join_sentences(store_overview, media_summary)
    menu_point = _join_sentences(
        menu_point,
        f"영상 자막에서는 {voice_summary or context.get('combo')} 같은 문장을 사용해 메뉴의 분위기를 먼저 보여줬습니다.",
        f"{context.get('taste_point_with')} {context.get('visual_point_object')} 함께 설명하면 사진을 첨부했을 때도 흐름이 자연스럽습니다.",
    )
    visit_point = _join_sentences(
        visit_point,
        f"{context.get('local_area')}에서 메뉴를 고민하는 사람에게는 위치 정보보다 '언제 들르면 좋은지'를 함께 말해주는 편이 더 읽기 좋습니다.",
        f"그래서 게시글에서는 {context.get('visit_context')}이라는 상황을 함께 잡았습니다.",
    )
    if event:
        review_or_event_point = _join_sentences(
            review_or_event_point,
            f"{event}은 본문 중간에 과하게 강조하기보다 방문 전 체크 포인트로 넣는 편이 자연스럽습니다.",
            "이벤트 내용은 변동될 수 있으니 실제 업로드 전에는 진행 여부만 한 번 더 확인하면 좋습니다.",
        )
    else:
        review_or_event_point = _join_sentences(
            review_or_event_point,
            "리뷰 데이터가 따로 없다면 실제 후기처럼 보이는 표현은 넣지 않는 편이 안전합니다.",
        )
    closing = _join_sentences(
        closing,
        "업로드한 영상에서 잘 나온 음식 컷이나 매장 컷을 본문 사이에 넣으면 글이 훨씬 자연스럽게 보입니다.",
        "최종 업로드 전에는 운영 시간, 가격, 이벤트 진행 여부처럼 바뀔 수 있는 정보만 확인하면 됩니다.",
    )
    return {
        "intro": intro,
        "store_overview": store_overview,
        "menu_point": menu_point,
        "visit_point": visit_point,
        "review_or_event_point": review_or_event_point,
        "closing": closing,
    }


def generate_blog_post(
    store_name: str,
    store_description: str,
    store_category_main: str,
    store_category_sub: str,
    store_info: dict[str, Any],
    selected_concept: str,
    concept_reason: str,
    target_audience: str,
    tone_style: str,
    copy_strategy: str,
    voiceover_lines: list[dict[str, Any]],
    script: dict[str, Any],
    review_keywords: list[str] | None,
    selected_review_quote: str,
    event_keywords: list[str] | None,
    used_media_items: list[dict[str, Any]] | None,
    hashtags: list[str] | None,
) -> dict[str, Any]:
    context, keywords, food_profile = build_post_context(store_name, store_description, store_category_main, store_category_sub, store_info, selected_concept, target_audience, tone_style, voiceover_lines, review_keywords, selected_review_quote, event_keywords, used_media_items)
    used: list[str] = []
    template_ids: dict[str, str] = {}
    concept_bank = POST_CONCEPT_TEMPLATES.get(selected_concept, {})
    title = _select_template_line(BLOG_TITLE_TEMPLATES, context, used, template_ids, "blog_title")
    intro_pool = list(concept_bank.get("blog_intro", [])) or BLOG_INTRO_TEMPLATES
    intro = _select_template_line(intro_pool, context, used, template_ids, "blog_intro")
    store_overview = _select_template_line(BLOG_STORE_OVERVIEW_TEMPLATES, context, used, template_ids, "blog_store_overview")
    menu_point = _select_template_line(BLOG_MENU_POINT_TEMPLATES, context, used, template_ids, "blog_menu_point")
    visit_point = _select_template_line(BLOG_VISIT_POINT_TEMPLATES, context, used, template_ids, "blog_visit_point")
    has_real_review = bool(selected_review_quote or review_keywords)
    if selected_review_quote:
        review_or_event_point = f'제공된 리뷰에서는 “{selected_review_quote}”라는 문장이 눈에 띕니다.'
        template_ids["blog_review_or_event"] = "review_quote_direct"
    elif review_keywords:
        review_or_event_point = f"리뷰 키워드로는 {', '.join(review_keywords[:3])}가 확인됩니다."
        template_ids["blog_review_or_event"] = "review_keywords_direct"
    elif context.get("event"):
        review_or_event_point = _select_template_line(BLOG_EVENT_TEMPLATES, context, used, template_ids, "blog_event")
    else:
        review_or_event_point = "매장 소개와 메뉴 장면을 중심으로 방문 전에 확인할 포인트를 정리했습니다."
        template_ids["blog_review_or_event"] = "no_review_safe"
    closing = _select_template_line(BLOG_CLOSING_TEMPLATES, context, used, template_ids, "blog_closing")
    enriched = enrich_blog_sections(
        context,
        store_description,
        selected_concept,
        voiceover_lines,
        used_media_items,
        intro,
        store_overview,
        menu_point,
        visit_point,
        review_or_event_point,
        closing,
    )
    intro = enriched["intro"]
    store_overview = enriched["store_overview"]
    menu_point = enriched["menu_point"]
    visit_point = enriched["visit_point"]
    review_or_event_point = enriched["review_or_event_point"]
    closing = enriched["closing"]
    tags = hashtags or build_hashtags(store_info, store_description, store_category_sub)
    extra_tags = [f"#{context.get('main_menu')}", f"#{context.get('location')}맛집", f"#{safe_slug(store_name)}"]
    blog_tags = list(dict.fromkeys([tag for tag in tags + extra_tags if tag and tag != "#"]))
    prompt = build_blog_post_prompt(context, selected_concept, target_audience, voiceover_lines, review_keywords or [], event_keywords or keywords.get("event_keywords", []))
    post = {
        "platform": "naver_blog",
        "title": title,
        "intro": intro,
        "store_overview": store_overview,
        "menu_point": menu_point,
        "visit_point": visit_point,
        "review_or_event_point": review_or_event_point,
        "closing": closing,
        "hashtags": blog_tags[:10],
        "body_markdown": "",
        "estimated_length_chars": 0,
        "blog_post_prompt": prompt,
        "template_group_used": ["BLOG_TITLE_TEMPLATES", "BLOG_INTRO_TEMPLATES", "BLOG_STORE_OVERVIEW_TEMPLATES", "BLOG_MENU_POINT_TEMPLATES", "BLOG_VISIT_POINT_TEMPLATES", "BLOG_EVENT_TEMPLATES", "BLOG_CLOSING_TEMPLATES"],
        "selected_template_ids": template_ids,
        "food_context": {"food_profile": food_profile, "category": context.get("category"), "taste_point": context.get("taste_point")},
        "target_tone_profile": {"target_audience": target_audience, "tone_style": tone_style, "copy_strategy": copy_strategy},
        "source_voiceover_lines": voiceover_lines,
        "source_review_keywords": review_keywords or [],
        "source_event_keywords": event_keywords or keywords.get("event_keywords", []),
        "source": {
            "store_name": store_name,
            "store_description": store_description,
            "selected_concept": selected_concept,
            "concept_reason": concept_reason,
            "voiceover_lines": voiceover_lines,
            "review_keywords": review_keywords or [],
            "event_keywords": event_keywords or keywords.get("event_keywords", []),
            "script": script,
        },
    }
    post["body_markdown"] = blog_post_to_markdown(post)
    post["estimated_length_chars"] = len(post["body_markdown"])
    validate_and_refine_post_text(post, "blog", selected_concept, target_audience, food_profile, has_real_review)
    return post


def generate_instagram_post(
    store_name: str,
    store_description: str,
    store_category_main: str,
    store_category_sub: str,
    store_info: dict[str, Any],
    selected_concept: str,
    target_audience: str,
    tone_style: str,
    voiceover_lines: list[dict[str, Any]],
    review_keywords: list[str] | None,
    selected_review_quote: str,
    event_keywords: list[str] | None,
    used_media_items: list[dict[str, Any]] | None,
    hashtags: list[str] | None,
) -> dict[str, Any]:
    context, keywords, food_profile = build_post_context(store_name, store_description, store_category_main, store_category_sub, store_info, selected_concept, target_audience, tone_style, voiceover_lines, review_keywords, selected_review_quote, event_keywords, used_media_items)
    used: list[str] = []
    template_ids: dict[str, str] = {}
    concept_bank = POST_CONCEPT_TEMPLATES.get(selected_concept, {})
    hook_pool = list(concept_bank.get("instagram_hook", [])) or INSTAGRAM_HOOK_TEMPLATES
    hook = _select_template_line(hook_pool, context, used, template_ids, "instagram_hook")
    body_lines = [
        _select_template_line(INSTAGRAM_MENU_POINT_TEMPLATES, context, used, template_ids, "instagram_menu_point_1"),
        _select_template_line(INSTAGRAM_BODY_TEMPLATES, context, used, template_ids, "instagram_body_1"),
        _select_template_line(INSTAGRAM_VISIT_CONTEXT_TEMPLATES, context, used, template_ids, "instagram_visit_1"),
    ]
    if voiceover_lines:
        source_line = str(voiceover_lines[0].get("text", "")).strip()
        if source_line and source_line not in body_lines:
            body_lines.insert(1, source_line)
    has_real_review = bool(selected_review_quote or review_keywords)
    if selected_review_quote:
        event_or_review_line = f'실제 리뷰: “{selected_review_quote}”'
        template_ids["instagram_review_event"] = "review_quote_direct"
    elif review_keywords:
        event_or_review_line = f"리뷰 포인트: {', '.join(review_keywords[:3])}"
        template_ids["instagram_review_event"] = "review_keywords_direct"
    elif context.get("event"):
        event_or_review_line = _select_template_line([line for line in INSTAGRAM_REVIEW_EVENT_TEMPLATES if "{event}" in line], context, used, template_ids, "instagram_event")
    else:
        event_or_review_line = ""
    cta = _select_template_line(INSTAGRAM_CTA_TEMPLATES, context, used, template_ids, "instagram_cta")
    tags = hashtags or build_hashtags(store_info, store_description, store_category_sub)
    extra_tags = [f"#{context.get('main_menu')}", f"#{context.get('category')}", f"#{safe_slug(store_name)}", "#맛집추천", "#숏폼"]
    insta_tags = list(dict.fromkeys([tag.replace(" ", "") for tag in tags + extra_tags if tag and tag != "#"]))[:15]
    caption_parts = [hook, "", *[line for line in body_lines if line]]
    if event_or_review_line:
        caption_parts.append(event_or_review_line)
    caption_parts.extend(["", cta, " ".join(insta_tags)])
    prompt = build_instagram_post_prompt(context, selected_concept, target_audience, voiceover_lines, review_keywords or [], event_keywords or keywords.get("event_keywords", []))
    post = {
        "platform": "instagram",
        "caption": "\n".join(caption_parts).strip(),
        "hook": hook,
        "body_lines": [line for line in body_lines if line],
        "event_or_review_line": event_or_review_line,
        "cta": cta,
        "hashtags": insta_tags,
        "instagram_post_prompt": prompt,
        "template_group_used": ["INSTAGRAM_HOOK_TEMPLATES", "INSTAGRAM_BODY_TEMPLATES", "INSTAGRAM_MENU_POINT_TEMPLATES", "INSTAGRAM_VISIT_CONTEXT_TEMPLATES", "INSTAGRAM_REVIEW_EVENT_TEMPLATES", "INSTAGRAM_CTA_TEMPLATES"],
        "selected_template_ids": template_ids,
        "food_context": {"food_profile": food_profile, "category": context.get("category"), "taste_point": context.get("taste_point")},
        "target_tone_profile": {"target_audience": target_audience, "tone_style": tone_style},
        "source_voiceover_lines": voiceover_lines,
        "source_review_keywords": review_keywords or [],
        "source_event_keywords": event_keywords or keywords.get("event_keywords", []),
        "source": {
            "store_name": store_name,
            "store_description": store_description,
            "selected_concept": selected_concept,
            "voiceover_lines": voiceover_lines,
            "review_keywords": review_keywords or [],
            "event_keywords": event_keywords or keywords.get("event_keywords", []),
        },
    }
    validate_and_refine_post_text(post, "instagram", selected_concept, target_audience, food_profile, has_real_review)
    return post


def generate_social_posts(
    store_name: str,
    store_description: str,
    store_category_main: str,
    store_category_sub: str,
    store_info: dict[str, Any],
    selected_concept: str,
    concept_reason: str,
    target_audience: str,
    tone_style: str,
    copy_strategy: str,
    voiceover_lines: list[dict[str, Any]],
    script: dict[str, Any],
    review_keywords: list[str] | None = None,
    selected_review_quote_original: str = "",
    selected_review_quote_trimmed: str = "",
    event_keywords: list[str] | None = None,
    used_media_items: list[dict[str, Any]] | None = None,
    final_video_path: str = "",
    hashtags: list[str] | None = None,
    post_provider: str = "template",
    post_generation_mode: str = "both",
) -> dict[str, Any]:
    mode = normalize_post_mode(post_generation_mode)
    provider_requested = post_provider or "template"
    provider_used = "template"
    fallback_used = provider_requested not in {"", "template"}
    fallback_reason = "" if not fallback_used else f"post_provider={provider_requested}는 현재 template fallback 구조로 저장됨"
    if mode == "none":
        return {
            "post_provider": provider_used,
            "post_provider_requested": provider_requested,
            "post_provider_used": provider_used,
            "post_prompt_used": False,
            "post_fallback_used": fallback_used,
            "post_fallback_reason": fallback_reason,
            "blog_post": {},
            "instagram_post": {},
            "post_validation_result": {},
            "template_group_used": [],
            "final_video_path": final_video_path,
        }
    quote = selected_review_quote_trimmed or selected_review_quote_original or ""
    blog_post = {}
    instagram_post = {}
    if mode in {"both", "blog"}:
        blog_post = generate_blog_post(store_name, store_description, store_category_main, store_category_sub, store_info, selected_concept, concept_reason, target_audience, tone_style, copy_strategy, voiceover_lines, script, review_keywords, quote, event_keywords, used_media_items, hashtags)
    if mode in {"both", "instagram"}:
        instagram_post = generate_instagram_post(store_name, store_description, store_category_main, store_category_sub, store_info, selected_concept, target_audience, tone_style, voiceover_lines, review_keywords, quote, event_keywords, used_media_items, hashtags)
    validation = {
        "blog": blog_post.get("post_validation_result", {}) if blog_post else {},
        "instagram": instagram_post.get("post_validation_result", {}) if instagram_post else {},
    }
    return {
        "post_provider": provider_used,
        "post_provider_requested": provider_requested,
        "post_provider_used": provider_used,
        "post_prompt_used": True,
        "post_fallback_used": fallback_used,
        "post_fallback_reason": fallback_reason,
        "blog_post": blog_post,
        "instagram_post": instagram_post,
        "post_validation_result": validation,
        "template_group_used": list(dict.fromkeys((blog_post.get("template_group_used", []) if blog_post else []) + (instagram_post.get("template_group_used", []) if instagram_post else []))),
        "final_video_path": final_video_path,
    }


def blog_post_to_markdown(blog_post: dict[str, Any]) -> str:
    if not blog_post:
        return ""
    return "\n\n".join(
        [
            f"### 제목\n{blog_post.get('title', '')}",
            f"### 도입\n{blog_post.get('intro', '')}",
            f"### 매장 소개\n{blog_post.get('store_overview', '')}",
            f"### 메뉴 포인트\n{blog_post.get('menu_point', '')}",
            f"### 방문 포인트\n{blog_post.get('visit_point', '')}",
            f"### 리뷰/이벤트 포인트\n{blog_post.get('review_or_event_point', '')}",
            f"### 마무리\n{blog_post.get('closing', '')}",
            f"### 해시태그\n{' '.join(blog_post.get('hashtags', []))}",
        ]
    ).strip()


def posts_summary_markdown(generated: dict[str, Any], source: dict[str, Any]) -> str:
    blog_post = generated.get("blog_post") or {}
    instagram_post = generated.get("instagram_post") or {}
    lines = ["# 쇼츠몽 게시글 자동 생성 결과", ""]
    if blog_post:
        lines.extend(["## 네이버 블로그 글", "", blog_post_to_markdown(blog_post), ""])
    if instagram_post:
        lines.extend(["## 인스타그램 게시글", "", instagram_post.get("caption", ""), ""])
    lines.extend(
        [
            "## 사용한 소스",
            f"- 매장명: {source.get('store_name', '')}",
            f"- 선택 컨셉: {source.get('selected_concept', '')}",
            f"- voiceover_lines: {', '.join(source.get('voiceover_texts', []))}",
            f"- 리뷰 키워드: {', '.join(source.get('review_keywords', [])) or '없음'}",
            f"- 이벤트 키워드: {', '.join(source.get('event_keywords', [])) or '없음'}",
        ]
    )
    return "\n".join(lines).strip() + "\n"


def save_generated_posts(
    paths: RunPaths,
    store_name: str,
    store_description: str,
    store_category_main: str,
    store_category_sub: str,
    store_info: dict[str, Any],
    selected_concept: str,
    concept_reason: str,
    target_audience: str,
    tone_style: str,
    copy_strategy: str,
    voiceover_lines: list[dict[str, Any]],
    script: dict[str, Any],
    review_keywords: list[str] | None,
    selected_review_quote_original: str,
    selected_review_quote_trimmed: str,
    event_keywords: list[str] | None,
    used_media_items: list[dict[str, Any]] | None,
    final_video_path: str,
    hashtags: list[str] | None,
    post_provider: str = "template",
    post_generation_mode: str = "both",
) -> dict[str, Any]:
    # Deprecated: blog/Instagram post generation was removed from the active product flow.
    # Keep this no-op for backward compatibility with old notebooks that may import the helper.
    return {}
    paths.posts.mkdir(parents=True, exist_ok=True)
    generated = generate_social_posts(
        store_name=store_name,
        store_description=store_description,
        store_category_main=store_category_main,
        store_category_sub=store_category_sub,
        store_info=store_info,
        selected_concept=selected_concept,
        concept_reason=concept_reason,
        target_audience=target_audience,
        tone_style=tone_style,
        copy_strategy=copy_strategy,
        voiceover_lines=voiceover_lines,
        script=script,
        review_keywords=review_keywords or [],
        selected_review_quote_original=selected_review_quote_original,
        selected_review_quote_trimmed=selected_review_quote_trimmed,
        event_keywords=event_keywords or [],
        used_media_items=used_media_items or [],
        final_video_path=final_video_path,
        hashtags=hashtags,
        post_provider=post_provider,
        post_generation_mode=post_generation_mode,
    )
    blog_path = paths.posts / "blog_post.json"
    instagram_path = paths.posts / "instagram_post.json"
    summary_path = paths.posts / "posts_summary.md"
    if generated.get("blog_post"):
        write_json_file(blog_path, generated["blog_post"])
    if generated.get("instagram_post"):
        write_json_file(instagram_path, generated["instagram_post"])
    source = {
        "store_name": store_name,
        "selected_concept": selected_concept,
        "voiceover_texts": [str(line.get("text", "")) for line in voiceover_lines],
        "review_keywords": review_keywords or [],
        "event_keywords": event_keywords or [],
    }
    summary_path.write_text(posts_summary_markdown(generated, source), encoding="utf-8")
    generated.update(
        {
            "blog_post_path": str(blog_path) if blog_path.exists() else "",
            "instagram_post_path": str(instagram_path) if instagram_path.exists() else "",
            "posts_summary_path": str(summary_path),
        }
    )
    return generated


def create_review_card_clip(
    paths: RunPaths,
    review_keywords: list[str],
    selected_review_quote: dict[str, str],
    store_intro: str,
    duration: float = INTRO_DURATION,
) -> str:
    if Image is None:
        return ""
    card_path = paths.cards / "review_intro.png"
    bg = Image.new("RGB", (OUTPUT_WIDTH, OUTPUT_HEIGHT), (255, 248, 240))
    draw = ImageDraw.Draw(bg)
    font_title = load_font(72)
    font_body = load_font(52)
    font_small = load_font(36)
    draw.rounded_rectangle([80, 180, OUTPUT_WIDTH - 80, 520], radius=40, fill=(255, 255, 255), outline=(230, 95, 55), width=4)
    draw.text((120, 230), "이런 맛 포인트가 있다?", font=font_title, fill=(30, 30, 30))
    label = "실사용자 후기" if selected_review_quote.get("trimmed") else "매장 포인트"
    quote = selected_review_quote.get("trimmed") or store_intro[:55] or "매장 소개 기반 포인트"
    draw.rounded_rectangle([80, 620, OUTPUT_WIDTH - 80, 1030], radius=40, fill=(255, 255, 255), outline=(230, 230, 230), width=2)
    draw.text((120, 665), label, font=font_small, fill=(220, 80, 45))
    for index, line in enumerate(wrap_text(f'"{quote}"', 24)[:4]):
        draw.text((120, 735 + index * 70), line, font=font_body, fill=(35, 35, 35))
    points = review_keywords[:3] or ["메뉴 포인트", "위치 포인트", "방문 포인트"]
    draw.rounded_rectangle([80, 1110, OUTPUT_WIDTH - 80, 1500], radius=40, fill=(255, 255, 255), outline=(230, 230, 230), width=2)
    draw.text((120, 1160), "포인트 요약", font=font_small, fill=(220, 80, 45))
    draw.text((120, 1240), " · ".join(points), font=font_body, fill=(35, 35, 35))
    bg.save(card_path)
    clip_path = paths.clips / "review_intro.mp4"
    image_to_video(card_path, clip_path, duration)
    return str(clip_path)


def subtitle_font_candidates() -> list[str]:
    return [
        str(PROJECT_DIR / "fonts" / "Pretendard-Regular.otf"),
        str(PROJECT_DIR / "fonts" / "Pretendard.ttf"),
        str(PROJECT_DIR / "fonts" / "NotoSansKR-Regular.otf"),
        "/Library/Fonts/Pretendard-Regular.otf",
        "/Library/Fonts/Pretendard.ttf",
        "/System/Library/Fonts/AppleSDGothicNeo.ttc",
        "/System/Library/Fonts/Supplemental/AppleGothic.ttf",
        "C:/Windows/Fonts/malgun.ttf",
        "C:/Windows/Fonts/malgunbd.ttf",
        "C:/Windows/Fonts/NotoSansKR-Regular.otf",
        "C:/Windows/Fonts/NotoSansCJKkr-Regular.otf",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansKR-Regular.otf",
    ]


def find_subtitle_font_file() -> str:
    for candidate in subtitle_font_candidates():
        if Path(candidate).exists():
            return candidate
    return ""


def load_font(size: int) -> Any:
    if ImageFont is None:
        return None
    candidates = subtitle_font_candidates()
    for candidate in candidates:
        if Path(candidate).exists():
            try:
                return ImageFont.truetype(candidate, size=size)
            except Exception:
                pass
    return ImageFont.load_default()


def wrap_text(text: str, width: int) -> list[str]:
    words = text.split()
    lines = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if len(candidate) <= width:
            current = candidate
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def image_to_video(image_path: Path, output_path: Path, duration: float, profile: dict[str, Any] | None = None) -> None:
    ffmpeg = find_ffmpeg()
    profile = profile or render_profile("최종 화질")
    width = int(profile.get("width", OUTPUT_WIDTH))
    height = int(profile.get("height", OUTPUT_HEIGHT))
    fps = int(profile.get("fps", 30))
    crf = str(profile.get("crf", "21"))
    vf = f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},setsar=1,fps={fps}"
    result = run_command([ffmpeg, "-y", "-loop", "1", "-i", str(image_path), "-vf", vf, "-t", f"{duration:.3f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", crf, "-pix_fmt", "yuv420p", "-an", str(output_path)])
    if result.returncode != 0:
        raise RuntimeError(result.stderr or "이미지 영상화 실패")


def convert_media_clip(
    item: dict[str, Any],
    output_path: Path,
    duration: float,
    profile: dict[str, Any] | None = None,
    cache_root: Path | None = None,
    cache_used: list[dict[str, Any]] | None = None,
) -> None:
    path = Path(item["path"])
    profile = profile or render_profile("최종 화질")
    width = int(profile.get("width", OUTPUT_WIDTH))
    height = int(profile.get("height", OUTPUT_HEIGHT))
    fps = int(profile.get("fps", 30))
    crf = str(profile.get("crf", "21"))
    cache_key = ""
    cached_clip = None
    if cache_root:
        cache_root.mkdir(parents=True, exist_ok=True)
        cache_key = media_cache_key(path, f"clip|{duration:.3f}|{width}x{height}|fps{fps}|crf{crf}|generated={item.get('is_generated_card', False)}")
        cached_clip = cache_root / f"{cache_key}.mp4"
        if cached_clip.exists() and cached_clip.stat().st_size > 0:
            shutil.copy2(cached_clip, output_path)
            if cache_used is not None:
                cache_used.append({"type": "clip_convert", "file": path.name, "cache": "hit", "key": cache_key})
            return
    if is_image(path):
        image_to_video(path, output_path, duration, profile)
        if cached_clip:
            shutil.copy2(output_path, cached_clip)
        if cache_used is not None:
            cache_used.append({"type": "image_to_video", "file": path.name, "cache": "miss", "key": cache_key})
        return
    ffmpeg = find_ffmpeg()
    source_duration = max(0.0, float(item.get("duration", 0.0) or duration))
    start = 0.0 if source_duration <= duration else max(0.0, source_duration * 0.5 - duration * 0.5)
    vf_parts = [f"scale={width}:{height}:force_original_aspect_ratio=increase", f"crop={width}:{height}", "setsar=1", f"fps={fps}"]
    if source_duration > 0 and source_duration < duration - 0.05:
        vf_parts.append(f"tpad=stop_mode=clone:stop_duration={duration - source_duration:.3f}")
    vf = ",".join(vf_parts)
    result = run_command([ffmpeg, "-y", "-ss", f"{start:.3f}", "-t", f"{duration:.3f}", "-i", str(path), "-vf", vf, "-c:v", "libx264", "-preset", "veryfast", "-crf", crf, "-pix_fmt", "yuv420p", "-an", str(output_path)])
    if result.returncode != 0:
        raise RuntimeError(result.stderr or f"클립 변환 실패: {path.name}")
    if cached_clip:
        shutil.copy2(output_path, cached_clip)
    if cache_used is not None:
        cache_used.append({"type": "clip_convert", "file": path.name, "cache": "miss", "key": cache_key})


def generate_srt(script: dict[str, Any], srt_path: Path, total_duration: float) -> list[dict[str, Any]]:
    entries = subtitle_entries(script, total_duration)
    srt_lines = []
    for entry in entries:
        srt_lines.extend([str(entry["index"]), f"{srt_time(entry['start'])} --> {srt_time(entry['end'])}", entry["display_text"], ""])
    srt_path.write_text("\n".join(srt_lines), encoding="utf-8")
    return entries


def subtitle_entries(script: dict[str, Any], total_duration: float) -> list[dict[str, Any]]:
    lines = get_voiceover_texts(script)
    total_duration = max(1.0, float(total_duration or DEFAULT_DURATION))
    slot = total_duration / len(lines)
    entries = []
    for index, text in enumerate(lines, start=1):
        start = (index - 1) * slot
        end = min(total_duration, index * slot)
        display = "\n".join(wrap_text(text, SUBTITLE_WRAP_CHARS)[:2])
        entries.append({"index": index, "start": round(start, 3), "end": round(end, 3), "text": text, "display_text": display})
    return entries


def srt_time(seconds: float) -> str:
    millis = int(round(seconds * 1000))
    hours, millis = divmod(millis, 3_600_000)
    minutes, millis = divmod(millis, 60_000)
    secs, millis = divmod(millis, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def convert_audio_file(input_path: Path, output_path: Path, codec: str = "aac") -> None:
    ffmpeg = find_ffmpeg()
    args = [
        ffmpeg,
        "-y",
        "-i",
        str(input_path),
        "-vn",
        "-ar",
        "24000",
        "-ac",
        "1",
    ]
    if codec == "mp3":
        args.extend(["-acodec", "libmp3lame"])
    else:
        args.extend(["-c:a", "aac", "-b:a", "128k"])
    args.append(str(output_path))
    result = run_command(args)
    if result.returncode != 0:
        raise RuntimeError(result.stderr or "오디오 변환 실패")


def convert_audio_to_mp3(input_path: Path, output_path: Path) -> None:
    convert_audio_file(input_path, output_path, codec="mp3")


def convert_audio_to_m4a(input_path: Path, output_path: Path) -> None:
    convert_audio_file(input_path, output_path, codec="aac")


def convert_audio_to_requested_format(input_path: Path, output_path: Path) -> None:
    if output_path.suffix.lower() == ".mp3":
        convert_audio_to_mp3(input_path, output_path)
    else:
        convert_audio_to_m4a(input_path, output_path)


def create_say_audio_with_ffmpeg(text: str, output_path: Path, voice: str = "Flo") -> None:
    say = shutil.which("say")
    if not say:
        raise RuntimeError("macOS say 명령을 찾지 못했습니다.")
    direct_path = output_path.with_name(f"{output_path.stem}_say_direct.m4a")
    caf_path = output_path.with_name(f"{output_path.stem}_say_direct.caf")
    commands = [
        ([say, "-v", voice, "-o", str(direct_path), text], direct_path),
        ([say, "-o", str(direct_path), text], direct_path),
        ([say, "-v", voice, "-o", str(caf_path), text], caf_path),
        ([say, "-o", str(caf_path), text], caf_path),
    ]
    last_error = ""
    for command, generated_path in commands:
        generated_path.unlink(missing_ok=True)
        result = run_command(command)
        if result.returncode == 0 and generated_path.exists() and generated_path.stat().st_size > 0:
            if generated_path == output_path:
                pass
            else:
                convert_audio_to_requested_format(generated_path, output_path)
            if duration_with_ffprobe(output_path) > 0.1:
                return
        last_error = result.stderr or result.stdout or "macOS say TTS 실패"
    raise RuntimeError(last_error)


def create_silence_audio(output_path: Path, duration: float) -> None:
    ffmpeg = find_ffmpeg()
    result = run_command([
        ffmpeg,
        "-y",
        "-f",
        "lavfi",
        "-i",
        "anullsrc=r=24000:cl=mono",
        "-t",
        f"{max(0.01, float(duration)):.3f}",
        "-c:a",
        "aac",
        "-b:a",
        "64k",
        str(output_path),
    ])
    if result.returncode != 0:
        raise RuntimeError(result.stderr or "무음 오디오 생성 실패")


def synthesize_with_gtts(text: str, output_path: Path) -> str:
    from gtts import gTTS  # type: ignore

    temp_path = output_path
    if output_path.suffix.lower() != ".mp3":
        temp_path = output_path.with_name(f"{output_path.stem}_gtts_raw.mp3")
    gTTS(text=text, lang="ko", slow=False).save(temp_path)
    if temp_path != output_path:
        convert_audio_to_requested_format(temp_path, output_path)
        temp_path.unlink(missing_ok=True)
    return "gtts"


def synthesize_with_macos_say(text: str, output_path: Path) -> str:
    create_say_audio_with_ffmpeg(text, output_path)
    return "macos_say"


def synthesize_with_windows_sapi(text: str, output_path: Path) -> str:
    powershell = shutil.which("powershell") or shutil.which("powershell.exe") or shutil.which("pwsh")
    if not powershell:
        raise RuntimeError("Windows PowerShell TTS를 찾지 못했습니다.")
    wav_path = output_path.with_suffix(".wav")
    safe_text = text.replace("'", "''")
    safe_path = str(wav_path).replace("'", "''")
    script = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        "$s.Rate = 0; "
        f"$s.SetOutputToWaveFile('{safe_path}'); "
        f"$s.Speak('{safe_text}'); "
        "$s.Dispose();"
    )
    result = run_command([powershell, "-NoProfile", "-Command", script])
    if result.returncode != 0 or not wav_path.exists() or wav_path.stat().st_size == 0:
        raise RuntimeError(result.stderr or "Windows SAPI TTS 실패")
    convert_audio_to_requested_format(wav_path, output_path)
    return "windows_sapi"


def synthesize_with_espeak(text: str, output_path: Path) -> str:
    espeak = shutil.which("espeak-ng") or shutil.which("espeak")
    if not espeak:
        raise RuntimeError("espeak/espeak-ng TTS를 찾지 못했습니다.")
    wav_path = output_path.with_suffix(".wav")
    command = [espeak, "-w", str(wav_path), text]
    if Path(espeak).name == "espeak-ng":
        command = [espeak, "-v", "ko", "-w", str(wav_path), text]
    result = run_command(command)
    if result.returncode != 0 or not wav_path.exists() or wav_path.stat().st_size == 0:
        raise RuntimeError(result.stderr or "espeak TTS 실패")
    convert_audio_to_requested_format(wav_path, output_path)
    return "espeak"


def voice_sample_diagnostics(sample_path: str | Path = "") -> dict[str, Any]:
    path = Path(str(sample_path or "")).expanduser() if sample_path else Path("")
    info: dict[str, Any] = {
        "path": str(path) if sample_path else "",
        "exists": bool(sample_path and path.exists()),
        "duration": 0.0,
        "recommended": False,
        "warnings": [],
        "notes": [
            "고품질 사장님 목소리 TTS는 ElevenLabs voice_id 또는 로컬 XTTS/OpenVoice 같은 voice-clone provider 연결이 필요합니다.",
            "샘플 음성은 본인 동의를 받은 사장님 목소리만 사용해야 합니다.",
        ],
    }
    if not sample_path:
        info["warnings"].append("목소리 샘플 파일이 없습니다.")
        return info
    if not path.exists():
        info["warnings"].append("목소리 샘플 파일을 찾지 못했습니다.")
        return info
    if path.suffix.lower() not in {".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg"}:
        info["warnings"].append("권장 음성 형식은 wav/mp3/m4a/flac입니다.")
    try:
        duration = duration_with_ffprobe(path)
        info["duration"] = round(duration, 3)
        if duration < 10:
            info["warnings"].append("음성 샘플이 너무 짧습니다. 최소 30초 이상을 권장합니다.")
        elif duration < 30:
            info["warnings"].append("사용은 가능하지만 안정적인 복제를 위해 30초 이상을 권장합니다.")
        else:
            info["recommended"] = True
    except Exception as exc:
        info["warnings"].append(f"음성 샘플 길이 확인 실패: {exc}")
    return info


def owner_voice_runtime_config(
    enabled: bool = False,
    sample_path: str = "",
    consent: bool = False,
    provider: str = "auto",
    voice_id: str = "",
    external_command: str = "",
    gpt_sovits_url: str = "",
    gpt_sovits_ref_audio_path: str = "",
    gpt_sovits_prompt_text: str = "",
    gpt_sovits_text_lang: str = "ko",
    gpt_sovits_prompt_lang: str = "ko",
) -> dict[str, Any]:
    provider = str(provider or "auto").strip() or "auto"
    gpt_url = str(gpt_sovits_url or os.getenv("SHORTSMONG_GPT_SOVITS_URL", "http://127.0.0.1:9880")).strip()
    server_ref_audio_path = str(gpt_sovits_ref_audio_path or os.getenv("SHORTSMONG_GPT_SOVITS_REF_AUDIO_PATH", "")).strip()
    return {
        "enabled": bool(enabled),
        "sample_path": str(sample_path or ""),
        "consent": bool(consent),
        "provider_requested": provider,
        "voice_id": str(voice_id or os.getenv("ELEVENLABS_VOICE_ID", "")).strip(),
        "external_command": str(external_command or os.getenv("SHORTSMONG_OWNER_TTS_CMD", "")).strip(),
        "elevenlabs_api_key_present": bool(os.getenv("ELEVENLABS_API_KEY", "")),
        "gpt_sovits_url": gpt_url.rstrip("/"),
        "gpt_sovits_ref_audio_path": server_ref_audio_path,
        "gpt_sovits_prompt_text": str(gpt_sovits_prompt_text or os.getenv("SHORTSMONG_GPT_SOVITS_PROMPT_TEXT", "")).strip(),
        "gpt_sovits_text_lang": str(gpt_sovits_text_lang or os.getenv("SHORTSMONG_GPT_SOVITS_TEXT_LANG", "ko")).strip() or "ko",
        "gpt_sovits_prompt_lang": str(gpt_sovits_prompt_lang or os.getenv("SHORTSMONG_GPT_SOVITS_PROMPT_LANG", "ko")).strip() or "ko",
        "sample_diagnostics": voice_sample_diagnostics(sample_path),
    }


def safe_owner_voice_metadata(config: dict[str, Any]) -> dict[str, Any]:
    metadata = dict(config or {})
    if metadata.get("voice_id"):
        metadata["voice_id"] = "present"
    if metadata.get("external_command"):
        metadata["external_command_configured"] = True
        metadata.pop("external_command", None)
    if metadata.get("gpt_sovits_prompt_text"):
        prompt_text = str(metadata.get("gpt_sovits_prompt_text") or "")
        metadata["gpt_sovits_prompt_text_configured"] = True
        metadata["gpt_sovits_prompt_text_preview"] = prompt_text[:40]
        metadata.pop("gpt_sovits_prompt_text", None)
    return metadata


def synthesize_owner_voice_gpt_sovits_rest(text: str, output_path: Path, config: dict[str, Any]) -> str:
    api_url = str(config.get("gpt_sovits_url") or "http://127.0.0.1:9880").rstrip("/")
    if not api_url:
        raise RuntimeError("GPT-SoVITS API URL이 없습니다.")
    ref_audio_path = str(config.get("gpt_sovits_ref_audio_path") or config.get("sample_path") or "").strip()
    if not ref_audio_path:
        raise RuntimeError("GPT-SoVITS에는 ref_audio_path가 필요합니다. 같은 PC면 업로드 샘플을, 별도 서버면 서버 안의 wav 경로를 입력하세요.")
    prompt_text = str(config.get("gpt_sovits_prompt_text") or "").strip()
    if not prompt_text:
        raise RuntimeError("GPT-SoVITS에는 샘플 음성의 실제 대사(prompt_text)가 필요합니다.")
    payload = {
        "text": text,
        "text_lang": str(config.get("gpt_sovits_text_lang") or "ko"),
        "ref_audio_path": ref_audio_path,
        "prompt_text": prompt_text,
        "prompt_lang": str(config.get("gpt_sovits_prompt_lang") or "ko"),
        "text_split_method": str(os.getenv("SHORTSMONG_GPT_SOVITS_SPLIT_METHOD", "cut5")),
        "batch_size": int(os.getenv("SHORTSMONG_GPT_SOVITS_BATCH_SIZE", "1")),
        "speed_factor": float(os.getenv("SHORTSMONG_GPT_SOVITS_SPEED_FACTOR", "1.0")),
        "media_type": "wav",
        "streaming_mode": False,
        "parallel_infer": True,
        "repetition_penalty": float(os.getenv("SHORTSMONG_GPT_SOVITS_REPETITION_PENALTY", "1.35")),
    }
    temp_wav = output_path.with_name(f"{output_path.stem}_gpt_sovits.wav")
    request = Request(
        f"{api_url}/tts",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "audio/wav"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=int(os.getenv("SHORTSMONG_GPT_SOVITS_TIMEOUT", "120"))) as response:
            body = response.read()
            content_type = response.headers.get("Content-Type", "")
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"GPT-SoVITS TTS 실패({exc.code}): {body[:700]}") from exc
    except URLError as exc:
        raise RuntimeError(f"GPT-SoVITS API 연결 실패: {exc}") from exc
    if b"application/json" in content_type.encode("utf-8") or body[:1] == b"{":
        raise RuntimeError(f"GPT-SoVITS가 오류 JSON을 반환했습니다: {body.decode('utf-8', errors='ignore')[:700]}")
    temp_wav.write_bytes(body)
    if not temp_wav.exists() or temp_wav.stat().st_size == 0:
        raise RuntimeError("GPT-SoVITS가 빈 오디오를 반환했습니다.")
    duration = duration_with_ffprobe(temp_wav)
    if duration <= 0.1:
        raise RuntimeError("GPT-SoVITS가 0초 오디오를 생성했습니다.")
    convert_audio_to_requested_format(temp_wav, output_path)
    temp_wav.unlink(missing_ok=True)
    return "owner_voice_gpt_sovits_rest"


def synthesize_owner_voice_external_command(text: str, output_path: Path, config: dict[str, Any]) -> str:
    command_template = str(config.get("external_command") or "").strip()
    if not command_template:
        raise RuntimeError("SHORTSMONG_OWNER_TTS_CMD 또는 external command가 설정되지 않았습니다.")
    sample_path = str(config.get("sample_path") or "")
    if not sample_path:
        raise RuntimeError("외부 voice-clone 명령에는 voice_sample_path가 필요합니다.")
    text_path = output_path.with_name(f"{output_path.stem}_text.txt")
    text_path.write_text(text, encoding="utf-8")
    formatted = command_template.format(
        text=text,
        text_path=str(text_path),
        output_path=str(output_path),
        voice_sample_path=sample_path,
    )
    result = run_command(shlex.split(formatted))
    if result.returncode != 0 or not output_path.exists() or output_path.stat().st_size == 0:
        raise RuntimeError((result.stderr or result.stdout or "외부 owner voice TTS 명령 실패")[:1000])
    duration = duration_with_ffprobe(output_path)
    if duration <= 0.1:
        raise RuntimeError("외부 owner voice TTS가 0초 오디오를 생성했습니다.")
    return "owner_voice_external_command"


def synthesize_owner_voice_elevenlabs(text: str, output_path: Path, config: dict[str, Any]) -> str:
    api_key = os.getenv("ELEVENLABS_API_KEY", "")
    voice_id = str(config.get("voice_id") or os.getenv("ELEVENLABS_VOICE_ID", "")).strip()
    if not api_key:
        raise RuntimeError("ELEVENLABS_API_KEY 환경변수가 없습니다.")
    if not voice_id:
        raise RuntimeError("ELEVENLABS_VOICE_ID 또는 UI voice_id가 없습니다.")
    model_id = os.getenv("ELEVENLABS_TTS_MODEL", "eleven_multilingual_v2")
    temp_mp3 = output_path.with_name(f"{output_path.stem}_elevenlabs.mp3")
    payload = {
        "text": text,
        "model_id": model_id,
        "voice_settings": {
            "stability": float(os.getenv("ELEVENLABS_STABILITY", "0.55")),
            "similarity_boost": float(os.getenv("ELEVENLABS_SIMILARITY_BOOST", "0.80")),
            "style": float(os.getenv("ELEVENLABS_STYLE", "0.25")),
            "use_speaker_boost": True,
        },
    }
    request = Request(
        f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "xi-api-key": api_key,
            "Content-Type": "application/json",
            "Accept": "audio/mpeg",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=60) as response:
            temp_mp3.write_bytes(response.read())
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"ElevenLabs TTS 실패({exc.code}): {body[:500]}") from exc
    except URLError as exc:
        raise RuntimeError(f"ElevenLabs TTS 연결 실패: {exc}") from exc
    if not temp_mp3.exists() or temp_mp3.stat().st_size == 0:
        raise RuntimeError("ElevenLabs가 빈 오디오를 반환했습니다.")
    convert_audio_to_requested_format(temp_mp3, output_path)
    temp_mp3.unlink(missing_ok=True)
    return "owner_voice_elevenlabs"


def synthesize_with_owner_voice(text: str, output_path: Path, config: dict[str, Any]) -> str:
    if not config.get("enabled"):
        raise RuntimeError("사장님 목소리 TTS가 비활성화되어 있습니다.")
    if not config.get("consent"):
        raise RuntimeError("사장님 목소리 사용 동의가 없어 owner voice TTS를 실행하지 않습니다.")
    provider = str(config.get("provider_requested") or "auto")
    provider_order = []
    if provider in {"auto", "gpt_sovits_rest", "gpt-sovits", "gptsovits"}:
        provider_order.append(("gpt_sovits_rest", synthesize_owner_voice_gpt_sovits_rest))
    if provider in {"auto", "external_command"}:
        provider_order.append(("external_command", synthesize_owner_voice_external_command))
    if provider in {"auto", "elevenlabs"}:
        provider_order.append(("elevenlabs", synthesize_owner_voice_elevenlabs))
    errors = []
    for provider_name, provider_func in provider_order:
        try:
            return provider_func(text, output_path, config)
        except Exception as exc:
            errors.append(f"{provider_name}: {exc}")
            if output_path.exists():
                output_path.unlink(missing_ok=True)
    raise RuntimeError("owner voice TTS 실패: " + " | ".join(errors))


def synthesize_tts_line(text: str, output_path: Path, owner_voice_config: dict[str, Any] | None = None) -> tuple[str, list[str]]:
    errors: list[str] = []
    if owner_voice_config and owner_voice_config.get("enabled"):
        try:
            used = synthesize_with_owner_voice(text, output_path, owner_voice_config)
            duration = duration_with_ffprobe(output_path) if output_path.exists() else 0.0
            if output_path.exists() and output_path.stat().st_size > 0 and duration > 0.1:
                return used, errors
            errors.append("owner_voice: 생성된 오디오 길이가 0초입니다.")
            if output_path.exists():
                output_path.unlink(missing_ok=True)
        except Exception as exc:
            errors.append(f"owner_voice: {exc}")
            if output_path.exists():
                output_path.unlink(missing_ok=True)
    providers = [
        ("gtts", synthesize_with_gtts),
        ("macos_say", synthesize_with_macos_say),
        ("windows_sapi", synthesize_with_windows_sapi),
        ("espeak", synthesize_with_espeak),
    ]
    for provider_name, provider_func in providers:
        try:
            used = provider_func(text, output_path)
            duration = duration_with_ffprobe(output_path) if output_path.exists() else 0.0
            if output_path.exists() and output_path.stat().st_size > 0 and duration > 0.1:
                return used, errors
            errors.append(f"{provider_name}: 생성된 오디오 길이가 0초입니다.")
            if output_path.exists():
                output_path.unlink(missing_ok=True)
        except Exception as exc:
            errors.append(f"{provider_name}: {exc}")
            if output_path.exists():
                output_path.unlink(missing_ok=True)
    raise RuntimeError("TTS 생성 실패: " + " | ".join(errors))


def adjust_audio_speed(input_path: Path, output_path: Path, rate: float) -> None:
    if abs(rate - 1.0) <= 0.001:
        shutil.copy2(input_path, output_path)
        return
    ffmpeg = find_ffmpeg()
    rate = max(0.5, min(2.0, float(rate)))
    command = [
        ffmpeg,
        "-y",
        "-i",
        str(input_path),
        "-filter:a",
        f"atempo={rate:.3f}",
        "-ar",
        "24000",
        "-ac",
        "1",
    ]
    if output_path.suffix.lower() == ".mp3":
        command.extend(["-acodec", "libmp3lame"])
    else:
        command.extend(["-c:a", "aac", "-b:a", "128k"])
    command.append(str(output_path))
    result = run_command(command)
    if result.returncode != 0:
        shutil.copy2(input_path, output_path)


def concat_audio_files(input_paths: list[Path], output_path: Path) -> None:
    ffmpeg = find_ffmpeg()
    list_path = output_path.parent / "tts_concat.txt"
    list_path.write_text("\n".join(ffmpeg_concat_line(path) for path in input_paths), encoding="utf-8")
    result = run_command([ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(list_path), "-c", "copy", str(output_path)])
    if result.returncode != 0:
        command = [ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(list_path), "-ar", "24000", "-ac", "1"]
        if output_path.suffix.lower() == ".mp3":
            command.extend(["-acodec", "libmp3lame"])
        else:
            command.extend(["-c:a", "aac", "-b:a", "128k"])
        command.append(str(output_path))
        retry = run_command(command)
        if retry.returncode != 0:
            raise RuntimeError(retry.stderr or result.stderr or "TTS 오디오 concat 실패")


def prepare_render_audio(paths: RunPaths, audio_info: dict[str, Any], bgm_path: str | None, total_duration: float) -> dict[str, Any]:
    """Create final audio for rendering. TTS stays dominant; BGM is ducked low."""
    ffmpeg = find_ffmpeg()
    total_duration = max(0.5, float(total_duration or DEFAULT_DURATION))
    tts_path = Path(audio_info.get("path", "")) if audio_info.get("path") else None
    bgm = Path(bgm_path) if bgm_path else None
    tts_exists = bool(tts_path and tts_path.exists() and tts_path.stat().st_size > 0)
    bgm_exists = bool(bgm and bgm.exists() and bgm.stat().st_size > 0)
    metadata: dict[str, Any] = {
        "tts_path": str(tts_path) if tts_exists else "",
        "bgm_path": str(bgm) if bgm_exists else "",
        "render_audio_path": "",
        "mix_used": False,
        "tts_volume": TTS_AUDIO_VOLUME,
        "bgm_volume": 0.0,
        "note": "",
    }

    if tts_exists and bgm_exists:
        mixed_path = paths.audio / "final_audio_mix.m4a"
        filter_complex = (
            f"[0:a]volume={TTS_AUDIO_VOLUME:.2f}[tts];"
            f"[1:a]volume={BGM_VOLUME_WITH_TTS:.2f}[bgm];"
            "[tts][bgm]amix=inputs=2:duration=longest:dropout_transition=0:normalize=0[aout]"
        )
        result = run_command(
            [
                ffmpeg,
                "-y",
                "-i",
                str(tts_path),
                "-stream_loop",
                "-1",
                "-i",
                str(bgm),
                "-filter_complex",
                filter_complex,
                "-map",
                "[aout]",
                "-t",
                f"{total_duration:.3f}",
                "-c:a",
                "aac",
                "-b:a",
                "160k",
                str(mixed_path),
            ]
        )
        if result.returncode == 0 and mixed_path.exists() and mixed_path.stat().st_size > 0:
            metadata.update(
                {
                    "render_audio_path": str(mixed_path),
                    "mix_used": True,
                    "bgm_volume": BGM_VOLUME_WITH_TTS,
                    "note": "TTS 우선 믹싱: BGM을 낮은 볼륨으로 깔아 나레이션이 묻히지 않게 처리",
                }
            )
            audio_info["render_audio_path"] = str(mixed_path)
            audio_info["audio_mix"] = metadata
            return metadata
        metadata["note"] = f"BGM 믹싱 실패로 TTS만 사용: {(result.stderr or result.stdout or '')[:500]}"
        audio_info["render_audio_path"] = str(tts_path)
        audio_info["audio_mix"] = metadata
        return metadata

    if tts_exists:
        metadata.update({"render_audio_path": str(tts_path), "note": "TTS만 사용"})
        audio_info["render_audio_path"] = str(tts_path)
        audio_info["audio_mix"] = metadata
        return metadata

    if bgm_exists:
        bgm_only_path = paths.audio / "bgm_only.m4a"
        result = run_command(
            [
                ffmpeg,
                "-y",
                "-stream_loop",
                "-1",
                "-i",
                str(bgm),
                "-filter:a",
                f"volume={BGM_VOLUME_ONLY:.2f}",
                "-t",
                f"{total_duration:.3f}",
                "-c:a",
                "aac",
                "-b:a",
                "128k",
                str(bgm_only_path),
            ]
        )
        if result.returncode == 0 and bgm_only_path.exists() and bgm_only_path.stat().st_size > 0:
            metadata.update(
                {
                    "render_audio_path": str(bgm_only_path),
                    "bgm_volume": BGM_VOLUME_ONLY,
                    "note": "TTS 없음: BGM만 낮은 볼륨으로 사용",
                }
            )
            audio_info["render_audio_path"] = str(bgm_only_path)
            audio_info["audio_mix"] = metadata
            return metadata
        metadata["note"] = f"BGM 처리 실패로 무음 렌더링: {(result.stderr or result.stdout or '')[:500]}"

    audio_info["render_audio_path"] = ""
    audio_info["audio_mix"] = metadata
    return metadata


def generate_tts(
    script: dict[str, Any],
    paths: RunPaths,
    enable_tts: bool,
    speech_rate: str = "normal",
    total_duration: float = DEFAULT_DURATION,
    owner_voice_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    owner_voice_config = owner_voice_config or owner_voice_runtime_config(False)
    if not enable_tts:
        return {
            "path": None,
            "duration": 0.0,
            "provider_used": "none",
            "enabled": False,
            "tts_lines": get_voiceover_texts(script),
            "tts_text": "",
            "owner_voice": safe_owner_voice_metadata(owner_voice_config),
        }
    out_path = paths.audio / "narration.m4a"
    segment_dir = paths.audio / "tts_segments"
    segment_dir.mkdir(parents=True, exist_ok=True)
    entries = subtitle_entries(script, total_duration)
    base_rate = {"normal": 1.0, "slightly_fast": 1.05, "fast": 1.12}.get(speech_rate, 1.0)
    concat_parts: list[Path] = []
    providers_used: list[str] = []
    provider_errors: list[str] = []
    try:
        for entry in entries:
            index = int(entry["index"])
            text = str(entry["text"])
            raw_path = segment_dir / f"line_{index:02d}_raw.m4a"
            rate_path = segment_dir / f"line_{index:02d}_rate.m4a"
            provider_used, line_errors = synthesize_tts_line(text, raw_path, owner_voice_config)
            providers_used.append(provider_used)
            provider_errors.extend([f"line {index}: {err}" for err in line_errors])
            slot_duration = max(1.0, float(entry["end"]) - float(entry["start"]))
            raw_duration = duration_with_ffprobe(raw_path)
            fit_rate = base_rate
            if raw_duration > slot_duration * 0.92:
                fit_rate = min(1.22, max(base_rate, raw_duration / max(0.2, slot_duration * 0.88)))
            adjust_audio_speed(raw_path, rate_path, fit_rate)
            line_duration = duration_with_ffprobe(rate_path)
            concat_parts.append(rate_path)
            silence_duration = max(0.0, slot_duration - line_duration)
            if silence_duration > 0.08:
                silence_path = segment_dir / f"silence_after_{index:02d}.m4a"
                create_silence_audio(silence_path, silence_duration)
                concat_parts.append(silence_path)
        concat_audio_files(concat_parts, out_path)
        current_duration = duration_with_ffprobe(out_path)
        if current_duration < float(total_duration) - 0.08:
            tail = segment_dir / "silence_end.m4a"
            padded = segment_dir / "narration_padded.m4a"
            create_silence_audio(tail, float(total_duration) - current_duration)
            concat_audio_files([out_path, tail], padded)
            shutil.copy2(padded, out_path)
        owner_voice_provider_used = next((provider for provider in providers_used if str(provider).startswith("owner_voice")), "")
        owner_voice_requested = bool(owner_voice_config.get("enabled"))
        return {
            "path": str(out_path),
            "duration": duration_with_ffprobe(out_path),
            "provider_used": "+".join(sorted(set(providers_used))) if providers_used else "none",
            "provider_requested": "owner_voice" if owner_voice_requested else "standard",
            "enabled": True,
            "tts_lines": [entry["text"] for entry in entries],
            "tts_text": " ".join(str(entry["text"]) for entry in entries),
            "timeline_based": True,
            "fallback_used": any(provider != "gtts" for provider in providers_used),
            "owner_voice": {
                **safe_owner_voice_metadata(owner_voice_config),
                "provider_used": owner_voice_provider_used,
                "used": bool(owner_voice_provider_used),
                "fallback_used": bool(owner_voice_requested and not owner_voice_provider_used),
                "fallback_reason": "; ".join(err for err in provider_errors if "owner_voice" in err)[:1000],
            },
            "fallback_errors": provider_errors[:12],
        }
    except Exception as exc:
        return {
            "path": None,
            "duration": 0.0,
            "provider_used": "none",
            "provider_requested": "owner_voice" if owner_voice_config.get("enabled") else "standard",
            "enabled": True,
            "error": str(exc),
            "tts_lines": get_voiceover_texts(script),
            "tts_text": " ".join(get_voiceover_texts(script)),
            "owner_voice": {
                **safe_owner_voice_metadata(owner_voice_config),
                "provider_used": "",
                "used": False,
                "fallback_used": bool(owner_voice_config.get("enabled")),
                "fallback_reason": str(exc),
            },
        }


def escape_filter_path(path: Path) -> str:
    return str(path).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")


def drawtext_path_value(path: Path | str) -> str:
    return escape_filter_path(Path(path))


def drawtext_enable_expr(start: float, end: float) -> str:
    return f"between(t\\,{start:.3f}\\,{end:.3f})"


def draw_subtitle_on_image(image_path: Path, output_path: Path, text: str, font_size: int = SUBTITLE_FONT_SIZE) -> None:
    if Image is None or ImageDraw is None:
        shutil.copy2(image_path, output_path)
        return
    image = Image.open(image_path).convert("RGB")
    width, height = image.size
    font = load_font(font_size)
    lines = str(text or "").splitlines()
    if not lines:
        image.save(output_path)
        return
    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    line_spacing = int(font_size * 0.32)
    bboxes = [draw.textbbox((0, 0), line, font=font, stroke_width=SUBTITLE_STROKE_WIDTH) for line in lines]
    widths = [bbox[2] - bbox[0] for bbox in bboxes]
    heights = [bbox[3] - bbox[1] for bbox in bboxes]
    total_h = sum(heights) + line_spacing * max(0, len(lines) - 1)
    y = int(height * SUBTITLE_CENTER_Y_RATIO - total_h / 2)
    y = max(int(height * 0.58), min(y, height - total_h - 96))
    for line, bbox, height in zip(lines, bboxes, heights):
        text_w = bbox[2] - bbox[0]
        x = (width - text_w) // 2
        # A soft offset shadow plus stroke keeps captions legible over bright food shots.
        draw.text((x + 3, y + 3), line, font=font, fill=SUBTITLE_SHADOW_RGBA, stroke_width=SUBTITLE_STROKE_WIDTH, stroke_fill=SUBTITLE_SHADOW_STROKE_RGBA)
        draw.text((x, y), line, font=font, fill=SUBTITLE_TEXT_RGBA, stroke_width=SUBTITLE_STROKE_WIDTH, stroke_fill=SUBTITLE_STROKE_RGBA)
        y += height + line_spacing
    image = Image.alpha_composite(image.convert("RGBA"), overlay).convert("RGB")
    image.save(output_path, quality=95)


def normalize_video_duration(input_path: Path, output_path: Path, target_duration: float, profile: dict[str, Any] | None = None) -> Path:
    """Trim or extend a silent video so the final render respects the chosen length."""
    ffmpeg = find_ffmpeg()
    profile = profile or render_profile("최종 화질")
    crf = str(profile.get("crf", "21"))
    current_duration = duration_with_ffprobe(input_path)
    target_duration = max(1.0, float(target_duration))
    if current_duration <= 0:
        shutil.copy2(input_path, output_path)
        return output_path
    if current_duration < target_duration - 0.05:
        pad_duration = target_duration - current_duration
        vf = f"tpad=stop_mode=clone:stop_duration={pad_duration:.3f}"
        result = run_command([
            ffmpeg,
            "-y",
            "-i",
            str(input_path),
            "-vf",
            vf,
            "-t",
            f"{target_duration:.3f}",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            crf,
            "-pix_fmt",
            "yuv420p",
            "-an",
            str(output_path),
        ])
    elif current_duration > target_duration + 0.05:
        result = run_command([
            ffmpeg,
            "-y",
            "-i",
            str(input_path),
            "-t",
            f"{target_duration:.3f}",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            crf,
            "-pix_fmt",
            "yuv420p",
            "-an",
            str(output_path),
        ])
    else:
        shutil.copy2(input_path, output_path)
        return output_path
    if result.returncode != 0:
        raise RuntimeError(result.stderr or "영상 길이 보정 실패")
    return output_path


def write_subtitle_render_method(paths: RunPaths, method: str, reason: str = "") -> None:
    payload = {"method": method, "reason": reason}
    (paths.results / "subtitle_render_method.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def read_subtitle_render_method(paths: RunPaths) -> str:
    path = paths.results / "subtitle_render_method.json"
    if not path.exists():
        return "pil_burn_in" if FORCE_PIL_SUBTITLE_BURN else "ffmpeg_drawtext"
    try:
        return str(json.loads(path.read_text(encoding="utf-8")).get("method") or "unknown")
    except Exception:
        return "unknown"


def extract_video_frame_for_check(video_path: Path, output_path: Path, timestamp: float) -> None:
    ffmpeg = find_ffmpeg()
    result = run_command([ffmpeg, "-y", "-ss", f"{timestamp:.3f}", "-i", str(video_path), "-frames:v", "1", str(output_path)])
    if result.returncode != 0:
        raise RuntimeError(result.stderr or "자막 검증 프레임 추출 실패")


def subtitle_overlay_visible(reference_video: Path, rendered_video: Path, paths: RunPaths, timestamp: float = 2.0) -> bool:
    if Image is None or ImageChops is None or ImageStat is None:
        return True
    check_dir = paths.clips / "subtitle_check"
    check_dir.mkdir(parents=True, exist_ok=True)
    ref_frame = check_dir / "reference.png"
    rendered_frame = check_dir / "rendered.png"
    extract_video_frame_for_check(reference_video, ref_frame, timestamp)
    extract_video_frame_for_check(rendered_video, rendered_frame, timestamp)

    ref = Image.open(ref_frame).convert("RGB")
    rendered = Image.open(rendered_frame).convert("RGB")
    w, h = ref.size
    crop = (int(w * 0.08), int(h * 0.55), int(w * 0.92), int(h * 0.92))
    diff = ImageChops.difference(ref.crop(crop), rendered.crop(crop))
    stat = ImageStat.Stat(diff)
    score = float(sum(stat.mean))
    visible = score >= 3.0
    (check_dir / "subtitle_check.json").write_text(
        json.dumps({"timestamp": timestamp, "difference_score": score, "visible": visible}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return visible


def build_drawtext_filter(script: dict[str, Any], paths: RunPaths, total_duration: float) -> str:
    text_dir = paths.subtitles / "drawtext_texts"
    text_dir.mkdir(parents=True, exist_ok=True)
    font_file = find_subtitle_font_file()
    line_gap = int(SUBTITLE_FONT_SIZE * 1.32)
    filters: list[str] = []
    for entry in subtitle_entries(script, total_duration):
        lines = str(entry.get("display_text") or entry.get("text") or "").splitlines()[:2]
        if not lines:
            continue
        total_h = SUBTITLE_FONT_SIZE + line_gap * (len(lines) - 1)
        for line_index, line in enumerate(lines):
            text_path = text_dir / f"sub_{int(entry['index']):02d}_{line_index + 1}.txt"
            text_path.write_text(line, encoding="utf-8")
            y_offset = int(line_index * line_gap - total_h / 2)
            y_expr = f"h*{SUBTITLE_CENTER_Y_RATIO:.3f}{y_offset:+d}"
            parts: list[str] = []
            if font_file:
                parts.append(f"fontfile='{drawtext_path_value(font_file)}'")
            else:
                parts.append("font='sans-serif'")
            parts.extend(
                [
                    f"textfile='{drawtext_path_value(text_path)}'",
                    f"fontsize={SUBTITLE_FONT_SIZE}",
                    "fontcolor=white",
                    f"borderw={SUBTITLE_STROKE_WIDTH}",
                    "bordercolor=black@0.94",
                    "shadowcolor=black@0.68",
                    "shadowx=3",
                    "shadowy=3",
                    "x=(w-text_w)/2",
                    f"y={y_expr}",
                    f"enable='{drawtext_enable_expr(float(entry['start']), float(entry['end']))}'",
                ]
            )
            filters.append("drawtext=" + ":".join(parts))
    return ",".join(filters) if filters else "null"


def render_subtitles_with_drawtext(
    input_video: Path,
    script: dict[str, Any],
    output_path: Path,
    paths: RunPaths,
    total_duration: int,
    audio_info: dict[str, Any],
    bgm_path: str | None,
    method: str = "ffmpeg_drawtext",
    profile: dict[str, Any] | None = None,
) -> str:
    ffmpeg = find_ffmpeg()
    profile = profile or render_profile("최종 화질")
    vf = build_drawtext_filter(script, paths, float(total_duration))
    command = [ffmpeg, "-y", "-i", str(input_video)]
    audio_path = audio_info.get("render_audio_path") or audio_info.get("path") or bgm_path
    if audio_path:
        command.extend(["-i", str(audio_path)])
    command.extend(["-vf", vf, "-map", "0:v:0"])
    if audio_path:
        command.extend(["-map", "1:a:0", "-c:a", "aac"])
    else:
        command.append("-an")
    command.extend(
        [
            "-t",
            f"{float(total_duration):.3f}",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            str(profile.get("crf", "21")),
            "-pix_fmt",
            "yuv420p",
            str(output_path),
        ]
    )
    result = run_command(command)
    if result.returncode != 0:
        raise RuntimeError(result.stderr or "FFmpeg drawtext 자막 렌더링 실패")
    write_subtitle_render_method(paths, method)
    return str(output_path)


def burn_subtitles_with_frames(
    input_video: Path,
    script: dict[str, Any],
    output_path: Path,
    paths: RunPaths,
    total_duration: int,
    audio_info: dict[str, Any],
    bgm_path: str | None,
    method: str = "pil_burn_in",
    profile: dict[str, Any] | None = None,
) -> str:
    ffmpeg = find_ffmpeg()
    profile = profile or render_profile("최종 화질")
    fps = int(profile.get("fps", 30))
    crf = str(profile.get("crf", "21"))
    work_dir = paths.clips / "subtitle_burn_frames"
    raw_dir = work_dir / "raw"
    drawn_dir = work_dir / "drawn"
    raw_dir.mkdir(parents=True, exist_ok=True)
    drawn_dir.mkdir(parents=True, exist_ok=True)
    raw_pattern = raw_dir / "frame_%06d.png"
    drawn_pattern = drawn_dir / "frame_%06d.png"
    result = run_command([ffmpeg, "-y", "-i", str(input_video), "-vf", f"fps={fps}", str(raw_pattern)])
    if result.returncode != 0:
        raise RuntimeError(result.stderr or "자막 프레임 추출 실패")

    entries = subtitle_entries(script, total_duration)
    raw_frames = sorted(raw_dir.glob("frame_*.png"))
    expected_frames = max(1, int(math.ceil(float(total_duration) * fps)))
    if raw_frames and len(raw_frames) < expected_frames:
        last_frame = raw_frames[-1]
        for frame_number in range(len(raw_frames) + 1, expected_frames + 1):
            padded_frame = raw_dir / f"frame_{frame_number:06d}.png"
            shutil.copy2(last_frame, padded_frame)
        raw_frames = sorted(raw_dir.glob("frame_*.png"))
    elif raw_frames and len(raw_frames) > expected_frames:
        raw_frames = raw_frames[:expected_frames]
    for idx, frame_path in enumerate(raw_frames):
        time_sec = idx / float(fps)
        active = next((entry for entry in entries if float(entry["start"]) <= time_sec < float(entry["end"])), None)
        out_frame = drawn_dir / frame_path.name
        if active:
            draw_subtitle_on_image(frame_path, out_frame, str(active.get("display_text") or active.get("text") or ""), font_size=SUBTITLE_FONT_SIZE)
        else:
            shutil.copy2(frame_path, out_frame)

    command = [ffmpeg, "-y", "-framerate", str(fps), "-i", str(drawn_pattern)]
    audio_path = audio_info.get("render_audio_path") or audio_info.get("path") or bgm_path
    if audio_path:
        command.extend(["-i", str(audio_path)])
    if audio_path:
        command.extend(["-map", "0:v:0", "-map", "1:a:0", "-c:a", "aac"])
    else:
        command.extend(["-an"])
    command.extend(["-t", f"{float(total_duration):.3f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", crf, "-pix_fmt", "yuv420p", str(output_path)])
    result = run_command(command)
    if result.returncode != 0:
        raise RuntimeError(result.stderr or "PIL 자막 burn-in 렌더링 실패")
    write_subtitle_render_method(paths, method)
    return str(output_path)


def select_render_items_for_script(
    ordered_clips: list[dict[str, Any]],
    review_clip_path: str,
    script: dict[str, Any],
    max_clip_count: int,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Keep clips grounded to voiceover lines, even in quick preview mode."""
    generated_items: list[dict[str, Any]] = []
    if review_clip_path:
        generated_items.append({"path": review_clip_path, "file": Path(review_clip_path).name, "duration": INTRO_DURATION, "is_generated_card": True})

    clip_by_file = {str(item.get("file", "")): item for item in ordered_clips if item.get("file")}
    grounded_files: list[str] = []
    for line in script.get("voiceover_lines", []):
        file_name = str(line.get("related_clip_file") or "").strip()
        if file_name and file_name in clip_by_file and file_name not in grounded_files:
            grounded_files.append(file_name)

    body_order: list[dict[str, Any]] = []
    for file_name in grounded_files:
        body_order.append(clip_by_file[file_name])
    for item in ordered_clips:
        if str(item.get("file", "")) not in grounded_files:
            body_order.append(item)

    effective_max = max(int(max_clip_count), min(MAX_CLIPS, len(grounded_files)))
    effective_max = max(1, min(MAX_CLIPS, effective_max, len(body_order))) if body_order else 0
    return generated_items + body_order[:effective_max], grounded_files


def render_video(
    ordered_clips: list[dict[str, Any]],
    review_clip_path: str,
    script: dict[str, Any],
    audio_info: dict[str, Any],
    bgm_path: str | None,
    paths: RunPaths,
    desired_duration_sec: int,
    render_mode: str = "최종 화질",
) -> str:
    profile = render_profile(render_mode)
    cache_used: list[dict[str, Any]] = []
    cache_root = paths.run_dir.parent.parent / "cache" / "converted_clips"
    max_clip_count = int(profile.get("max_clips", MAX_CLIPS))
    render_items, grounded_clip_files = select_render_items_for_script(ordered_clips, review_clip_path, script, max_clip_count)
    generated_duration = sum(float(item.get("duration", INTRO_DURATION)) for item in render_items if item.get("is_generated_card"))
    media_count = max(1, sum(1 for item in render_items if not item.get("is_generated_card")))
    per_clip = max(1.0, (float(desired_duration_sec) - generated_duration) / media_count)
    clip_paths = []
    for index, item in enumerate(render_items, start=1):
        clip_path = paths.clips / f"clip_{index:02d}.mp4"
        clip_duration = INTRO_DURATION if item.get("is_generated_card") else per_clip
        convert_media_clip(item, clip_path, clip_duration, profile, cache_root, cache_used)
        clip_paths.append(clip_path)
    concat_list = paths.clips / "concat.txt"
    concat_list.write_text("\n".join(ffmpeg_concat_line(path) for path in clip_paths), encoding="utf-8")
    concat_path = paths.clips / "body.mp4"
    ffmpeg = find_ffmpeg()
    result = run_command([ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_list), "-c", "copy", str(concat_path)])
    if result.returncode != 0:
        raise RuntimeError(result.stderr or "클립 concat 실패")
    timed_body_path = paths.clips / "body_timed.mp4"
    normalize_video_duration(concat_path, timed_body_path, float(desired_duration_sec), profile)
    srt_path = paths.subtitles / "shortsmong.srt"
    generate_srt(script, srt_path, desired_duration_sec)
    final_path = paths.final / "SHORTSMONG_FINAL.mp4"
    audio_mix = prepare_render_audio(paths, audio_info, bgm_path, float(desired_duration_sec))
    render_meta = {
        "render_mode": profile["mode"],
        "profile": profile,
        "cache_used": cache_used,
        "render_item_count": len(render_items),
        "rendered_files": [str(item.get("file") or Path(str(item.get("path", ""))).name) for item in render_items],
        "grounded_clip_files": grounded_clip_files,
        "per_clip_duration": round(per_clip, 3),
        "drawtext_available": ffmpeg_filter_available("drawtext"),
        "audio_mix": audio_mix,
    }
    write_json_file(paths.results / "render_meta.json", render_meta)
    if FORCE_PIL_SUBTITLE_BURN:
        return burn_subtitles_with_frames(
            timed_body_path,
            script,
            final_path,
            paths,
            desired_duration_sec,
            audio_info,
            bgm_path,
            method="pil_burn_in_forced",
            profile=profile,
        )

    if PREFER_DRAWTEXT_SUBTITLES and ffmpeg_filter_available("drawtext"):
        try:
            render_subtitles_with_drawtext(
                timed_body_path,
                script,
                final_path,
                paths,
                desired_duration_sec,
                audio_info,
                bgm_path,
                method="ffmpeg_drawtext",
                profile=profile,
            )
            if subtitle_overlay_visible(timed_body_path, final_path, paths):
                return str(final_path)
            return burn_subtitles_with_frames(
                timed_body_path,
                script,
                final_path,
                paths,
                desired_duration_sec,
                audio_info,
                bgm_path,
                method="pil_burn_in_after_invisible_drawtext",
                profile=profile,
            )
        except Exception as exc:
            write_subtitle_render_method(paths, "drawtext_failed_pil_fallback", str(exc)[:1200])
            return burn_subtitles_with_frames(
                timed_body_path,
                script,
                final_path,
                paths,
                desired_duration_sec,
                audio_info,
                bgm_path,
                method="pil_burn_in_after_drawtext_error",
                profile=profile,
            )
    drawtext_unavailable = PREFER_DRAWTEXT_SUBTITLES and not ffmpeg_filter_available("drawtext")

    return burn_subtitles_with_frames(
        timed_body_path,
        script,
        final_path,
        paths,
        desired_duration_sec,
        audio_info,
        bgm_path,
        method="pil_burn_in_after_drawtext_unavailable" if drawtext_unavailable else "pil_burn_in_default",
        profile=profile,
    )


def select_bgm(store_category_main: str, store_category_sub: str, bgm_dir: Path = PROJECT_DIR / "bgm") -> str | None:
    if not bgm_dir.exists():
        return None
    category_text = normalize_text(f"{store_category_main} {store_category_sub}")
    preferred = "energetic" if any(keyword in category_text for keyword in ["마라", "중식", "치킨", "분식"]) else "calm"
    all_audio = sorted(list(bgm_dir.glob("**/*.mp3")) + list(bgm_dir.glob("**/*.wav")))
    energetic_words = ["energetic", "upbeat", "sport", "edm", "rock", "hip-hop", "party", "future-bass"]
    calm_words = ["calm", "soft", "chill", "relax", "corporate", "background"]
    keywords = energetic_words if preferred == "energetic" else calm_words
    candidates = [path for path in all_audio if any(word in normalize_text(str(path)) for word in keywords)]
    if not candidates:
        candidates = all_audio
    return str(random.choice(candidates)) if candidates else None


def run_pipeline(
    store_name: str,
    video_paths: list[str | Path],
    output_dir: str | Path,
    kakao_api_key: str = "",
    openrouter_api_key: str = "",
    store_intro: str = "",
    store_event_benefit: str = "",
    store_location_hint: str = "",
    selected_kakao_doc: dict | None = None,
    target_age: str = "20대 (MZ세대)",
    video_tone: str = "활기차고 트렌디하게",
    naver_client_id: str = "",
    naver_client_secret: str = "",
    bgm_dir: Path = PROJECT_DIR / "bgm",
    status_callback: Callable[[str, str], None] | None = None,
    selected_concept_mode: str = "auto",
    manual_concept: str = "",
    store_category_main: str = "",
    store_category_sub: str = "",
    review_text_input: str = "",
    review_csv_path: str = "",
    enable_tts: bool = True,
    voice_style: str = "auto",
    speech_rate: str = "normal",
    reference_video_paths: list[str] | None = None,
    previous_concepts: list[str] | None = None,
    desired_duration_sec: int = DEFAULT_DURATION,
    manual_script_json: str | dict[str, Any] | None = None,
    script_diversity_mode: str = "자연스럽게",
    render_mode: str = "최종 화질",
    owner_voice_enabled: bool = False,
    owner_voice_sample_path: str = "",
    owner_voice_consent: bool = False,
    owner_voice_provider: str = "auto",
    owner_voice_id: str = "",
    owner_voice_external_command: str = "",
    owner_voice_gpt_sovits_url: str = "",
    owner_voice_gpt_sovits_ref_audio_path: str = "",
    owner_voice_gpt_sovits_prompt_text: str = "",
    owner_voice_gpt_sovits_text_lang: str = "ko",
    owner_voice_gpt_sovits_prompt_lang: str = "ko",
) -> dict[str, Any]:
    errors: list[str] = []
    notes: list[str] = []
    timing: dict[str, float] = {}
    total_start = time.perf_counter()
    desired_duration_sec = max(MIN_DURATION, min(MAX_DURATION, int(desired_duration_sec or DEFAULT_DURATION)))
    output_dir = Path(output_dir)
    paths = create_run_paths(output_dir, "auto")
    try:
        store_intro_for_generation = str(store_intro or "").strip()
        store_event_benefit = str(store_event_benefit or "").strip()
        if store_event_benefit:
            store_intro_for_generation = f"{store_intro_for_generation}\n이벤트/혜택: {store_event_benefit}".strip()
        if selected_kakao_doc:
            store_info = selected_kakao_doc
            store_info.setdefault("name", store_name)
        else:
            store_info = fetch_store_info(store_name, kakao_api_key or os.getenv("KAKAO_REST_API_KEY", ""), store_location_hint)
        store_info["name"] = store_name
        _log(status_callback, "STEP 1", "영상/이미지 역할 분석 중")
        stage_start = time.perf_counter()
        file_roles = analyze_media_files(video_paths, paths, store_intro_for_generation, store_category_sub, openrouter_api_key or os.getenv("OPENROUTER_API_KEY", ""), status_callback)
        timing["analysis_time"] = round(time.perf_counter() - stage_start, 3)
        event_keywords = extract_event_keywords_from_intro(store_intro_for_generation)
        media_quality_summary = summarize_media_quality(file_roles)
        fnb_scene_understanding = build_fnb_scene_understanding_summary(file_roles)
        review_texts = parse_reviews(review_text_input, review_csv_path)
        review_keywords = extract_review_keywords(review_texts)
        selected_review = select_review_quote(review_texts, review_keywords)
        promo_cut_checklist = build_promo_cut_checklist(file_roles, bool(review_texts), event_keywords)
        _log(status_callback, "STEP 2", "컨셉 점수 계산 중")
        stage_start = time.perf_counter()
        raw_concept_scores = score_concepts(file_roles, store_info, store_intro_for_generation, store_category_main, store_category_sub, review_keywords, previous_concepts)
        concept_scores, concept_score_compensation = apply_cut_aware_concept_compensation(raw_concept_scores, promo_cut_checklist)
        selection = select_shortsmong_concept(selected_concept_mode, manual_concept, concept_scores, bool(review_texts), previous_concepts)
        timing["concept_time"] = round(time.perf_counter() - stage_start, 3)
        selected_concept = selection["selected_concept"]
        paths, old_run_dir = finalize_run_paths(paths, selected_concept)
        rewrite_run_dir_paths(file_roles, old_run_dir, paths.run_dir)
        industry_shortform_grammar = build_industry_shortform_grammar(store_intro_for_generation, store_category_main, store_category_sub, file_roles, selected_concept)
        ordered = order_selected_clips_by_concept(file_roles, selected_concept)
        ordered = refine_clip_order_with_industry_grammar(ordered, selected_concept, industry_shortform_grammar)
        review_clip_path = ""
        review_card_used = False
        store_point_card_used = False
        if selected_concept == "리뷰반응형" and review_texts:
            review_clip_path = create_review_card_clip(paths, review_keywords, selected_review, store_intro_for_generation)
            review_card_used = bool(review_clip_path)
        elif selected_concept == "리뷰반응형" and not review_texts:
            notes.append("리뷰 데이터가 없어 리뷰 카드 없이 진행")
        elif store_intro_for_generation:
            store_point_card_used = False
        _log(status_callback, "STEP 3", "스크립트 생성 중")
        stage_start = time.perf_counter()
        script_prompt = build_script_prompt(
            ordered,
            store_info,
            store_intro_for_generation,
            selected_concept,
            selection["concept_reason"],
            target_age,
            video_tone,
            store_category_main,
            store_category_sub,
            review_keywords,
            selected_review,
        )
        script_meta = {
            "script_provider": "template",
            "script_model": "template",
            "script_api_used": False,
            "script_fallback_used": False,
            "script_fallback_reason": "",
        }
        manual_script_used = False
        try:
            external_script = parse_external_script_json(manual_script_json)
        except Exception as exc:
            external_script = None
            errors.append(f"붙여넣은 GPT JSON 파싱 실패: {exc}")
        if external_script:
            script = normalize_script(external_script, ordered)
            if len(script.get("voiceover_lines", [])) >= 4:
                manual_script_used = True
                script_meta = {
                    "script_provider": "chatgpt_manual",
                    "script_model": "chatgpt_web_manual_paste",
                    "script_api_used": False,
                    "script_fallback_used": False,
                    "script_fallback_reason": "",
                }
                notes.append("사용자가 붙여넣은 ChatGPT JSON 대본을 사용")
            else:
                errors.append("붙여넣은 GPT JSON에 voiceover_lines가 부족해 template으로 fallback")
                external_script = None
        if not manual_script_used:
            script, script_prompt, script_meta = generate_script(
                ordered,
                store_info,
                store_intro_for_generation,
                selected_concept,
                selection["concept_reason"],
                target_age,
                video_tone,
                store_category_main,
                store_category_sub,
                review_keywords,
                selected_review,
                openrouter_api_key or os.getenv("OPENROUTER_API_KEY", ""),
                script_diversity_mode=script_diversity_mode,
                target_duration=desired_duration_sec,
            )
        scene_grounding = ground_voiceover_lines_to_scenes(script, ordered, script_meta.get("event_keywords", event_keywords))
        timing["script_time"] = round(time.perf_counter() - stage_start, 3)
        _log(status_callback, "STEP 4", "TTS 처리 중" if enable_tts else "TTS 생략, 자막만 생성")
        stage_start = time.perf_counter()
        owner_voice_config = owner_voice_runtime_config(
            enabled=owner_voice_enabled,
            sample_path=owner_voice_sample_path,
            consent=owner_voice_consent,
            provider=owner_voice_provider,
            voice_id=owner_voice_id,
            external_command=owner_voice_external_command,
            gpt_sovits_url=owner_voice_gpt_sovits_url,
            gpt_sovits_ref_audio_path=owner_voice_gpt_sovits_ref_audio_path,
            gpt_sovits_prompt_text=owner_voice_gpt_sovits_prompt_text,
            gpt_sovits_text_lang=owner_voice_gpt_sovits_text_lang,
            gpt_sovits_prompt_lang=owner_voice_gpt_sovits_prompt_lang,
        )
        audio_info = generate_tts(script, paths, enable_tts, speech_rate, desired_duration_sec, owner_voice_config=owner_voice_config)
        timing["tts_time"] = round(time.perf_counter() - stage_start, 3)
        if audio_info.get("error"):
            errors.append(str(audio_info["error"]))
        bgm_path = select_bgm(store_category_main, store_category_sub, bgm_dir)
        _log(status_callback, "STEP 5", "FFmpeg 렌더링 중")
        stage_start = time.perf_counter()
        final_video_path = render_video(ordered, review_clip_path, script, audio_info, bgm_path, paths, desired_duration_sec, render_mode)
        timing["render_time"] = round(time.perf_counter() - stage_start, 3)
        render_meta = load_json_file(paths.results / "render_meta.json", {})
        srt_path = paths.subtitles / "shortsmong.srt"
        subtitle_segments = subtitle_entries(script, desired_duration_sec)
        srt_texts = get_voiceover_texts(script)
        tts_lines = audio_info.get("tts_lines") or ([] if not enable_tts else srt_texts)
        subtitle_tts_passed = (not enable_tts and bool(srt_texts)) or (srt_texts == tts_lines)
        subtitle_tts_match_check = {
            "passed": subtitle_tts_passed,
            "srt_texts": srt_texts,
            "tts_lines": tts_lines,
            "difference": [] if subtitle_tts_passed else [{"srt": srt_texts, "tts": tts_lines}],
        }
        single_source_message_contract = build_single_source_message_contract(script, audio_info, enable_tts)
        subtitle_object_safety = build_subtitle_object_safety_summary(file_roles, industry_shortform_grammar)
        _log(status_callback, "STEP 6", "품질 진단/필수 컷 체크리스트 정리 중")
        timing["diagnostic_time"] = 0.0
        timing["total_time"] = round(time.perf_counter() - total_start, 3)
        result = {
            "run_id": paths.run_id,
            "run_dir": str(paths.run_dir),
            "store_name": store_name,
            "store_intro": store_intro,
            "store_event_benefit": store_event_benefit,
            "store_intro_for_generation": store_intro_for_generation,
            "store_info": store_info,
            "store_category_main": store_category_main,
            "store_category_sub": store_category_sub,
            "target_age": target_age,
            "video_tone": video_tone,
            "selected_concept": selected_concept,
            "concept_scores": concept_scores,
            "raw_concept_scores": raw_concept_scores,
            "concept_score_compensation": concept_score_compensation,
            "concept_reason": selection["concept_reason"],
            "concept_mode": selection["concept_mode"],
            "previous_concept_penalty_applied": selection["previous_concept_penalty_applied"],
            "file_roles": file_roles,
            "media_quality_summary": media_quality_summary,
            "promo_cut_checklist": promo_cut_checklist,
            "industry_shortform_grammar": industry_shortform_grammar,
            "fnb_scene_understanding": fnb_scene_understanding,
            "vision_analysis_mode": "rule_plus_blip_caption_optional",
            "blip_caption_used": any(item.get("blip_caption") for item in file_roles),
            "blip_unavailable_reason": blip_unavailable_reason(),
            "selected_clips": [item["file"] for item in ordered],
            "ordered_clips": ordered,
            "script": script,
            "script_prompt": script_prompt,
            "voiceover_lines": script.get("voiceover_lines", []),
            "srt_texts": srt_texts,
            "tts_text": audio_info.get("tts_text", ""),
            "subtitle_tts_match_check": subtitle_tts_match_check,
            "single_source_message_contract": single_source_message_contract,
            "scene_grounding": scene_grounding,
            "enable_tts": enable_tts,
            "audio_info": audio_info,
            "voice_style": voice_style,
            "owner_voice_requested": bool(owner_voice_enabled),
            "owner_voice_used": bool((audio_info.get("owner_voice") or {}).get("used")),
            "owner_voice": audio_info.get("owner_voice", owner_voice_config),
            "speech_rate": speech_rate,
            "script_diversity_mode": script_diversity_mode,
            "selected_template_group": script_meta.get("selected_template_group", ""),
            "script_template_bank_source": script_meta.get("script_template_bank_source", ""),
            "script_validation_result": script_meta.get("script_validation_result", {}),
            "repeated_words": (script_meta.get("script_validation_result") or {}).get("repeated_words", {}),
            "refined_lines_used": (script_meta.get("script_validation_result") or {}).get("refined_lines_used", False),
            "food_context": script_meta.get("food_context", {}),
            "event_keywords": script_meta.get("event_keywords", event_keywords),
            "audience_tone_profile": script_meta.get("audience_tone_profile", {}),
            "desired_duration_sec": desired_duration_sec,
            "final_video_duration": duration_with_ffprobe(Path(final_video_path)),
            "render_mode": render_meta.get("render_mode", render_mode),
            "timing": timing,
            "cache_used": {
                "analysis_cache_hits": sum(1 for item in file_roles if item.get("analysis_cache_hit")),
                "analysis_cache_misses": sum(1 for item in file_roles if not item.get("analysis_cache_hit")),
                "clip_cache": render_meta.get("cache_used", []),
            },
            "audio_mix": audio_info.get("audio_mix", render_meta.get("audio_mix", {})),
            "subtitle_font_size": SUBTITLE_FONT_SIZE,
            "subtitle_position": "lower_third",
            "subtitle_object_safety": subtitle_object_safety,
            "subtitle_render_method": read_subtitle_render_method(paths),
            "subtitle_drawtext_requested": PREFER_DRAWTEXT_SUBTITLES,
            "subtitle_drawtext_available": bool(render_meta.get("drawtext_available", False)),
            "subtitle_segments": subtitle_segments,
            "srt_path": str(srt_path) if srt_path.exists() else "",
            "final_video_path": final_video_path,
            "review_source": "manual_text" if review_text_input else ("manual_csv" if review_csv_path else "none"),
            "review_enabled": bool(review_texts),
            "review_input_mode": "manual_text" if review_text_input else ("manual_csv" if review_csv_path else "none"),
            "review_count": len(review_texts),
            "review_keywords": review_keywords,
            "selected_review_quote_original": selected_review.get("original", ""),
            "selected_review_quote_trimmed": selected_review.get("trimmed", ""),
            "review_card_used": review_card_used,
            "store_point_card_used": store_point_card_used,
            "review_provenance": {
                "source": "user_provided",
                "ai_generated_review_text_used": False,
                "raw_review_count": len(review_texts),
            },
            "reference_video_paths": reference_video_paths or [],
            "reference_style_summary": {
                "reference_count": len(reference_video_paths or []),
                "observed_style": {
                    "caption_position": "하단 중앙",
                    "caption_size": "중간",
                    "pace": "빠른 컷 전환",
                    "opening_hook": "1~2초 내 후킹",
                    "format": "9:16",
                },
            },
            "script_provider": script_meta["script_provider"],
            "script_model": script_meta["script_model"],
            "script_api_used": script_meta["script_api_used"],
            "script_fallback_used": script_meta["script_fallback_used"],
            "script_fallback_reason": script_meta["script_fallback_reason"],
            "manual_script_json_used": manual_script_used,
            "bgm_path": bgm_path,
            "errors": errors,
            "notes": notes,
        }
        (paths.script / "script.json").write_text(json.dumps(script, ensure_ascii=False, indent=2), encoding="utf-8")
        result_path = paths.results / "result.json"
        result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        _log(status_callback, "DONE", f"완성: {final_video_path}")
        return result
    except Exception as exc:
        errors.append(str(exc))
        result = {"run_id": paths.run_id, "run_dir": str(paths.run_dir), "store_name": store_name, "final_video_path": "", "errors": errors, "notes": notes}
        (paths.results / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        raise
