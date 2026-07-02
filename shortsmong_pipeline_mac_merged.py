# -*- coding: utf-8 -*-
"""쇼츠몽 파이프라인 맥 병합본.

기존 shortsmong_pipeline.py는 그대로 두고, 팀원 코드의 입력 방식
concept/target_audience/output_lang 등과 호환되도록 감싼 실행 파일이다.

실행 예:
  from shortsmong_pipeline_mac_merged import run_pipeline_result
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Callable

import shortsmong_pipeline as core


PROJECT_DIR = Path(__file__).resolve().parent
OUTPUT_WIDTH = core.OUTPUT_WIDTH
OUTPUT_HEIGHT = core.OUTPUT_HEIGHT
MAX_CLIPS = core.MAX_CLIPS
DEFAULT_BGM_DIR = PROJECT_DIR / "bgm"

MEDIA_EXTENSIONS = {".mp4", ".mov", ".m4v", ".jpg", ".jpeg", ".png", ".webp"}

LEGACY_CONCEPT_MAP = {
    "자동 선택": ("auto", ""),
    "auto": ("auto", ""),
    "메뉴추천형": ("manual", "메뉴 추천형"),
    "메뉴 추천형": ("manual", "메뉴 추천형"),
    "위치강조형": ("manual", "위치 강조형"),
    "위치 강조형": ("manual", "위치 강조형"),
    "챌린지형": ("manual", "챌린지형"),
    "MZ트렌디형": ("manual", "유행 패러디형"),
    "유행패러디형": ("manual", "유행 패러디형"),
    "유행 패러디형": ("manual", "유행 패러디형"),
    "리뷰반응형": ("manual", "리뷰반응형"),
    "리뷰 반응형": ("manual", "리뷰반응형"),
    # 현재 핵심 파이프라인에는 별도 감성형 컨셉이 없어서 톤만 감성적으로 반영한다.
    "분위기감성형": ("manual", "메뉴 추천형"),
}

TARGET_MAP = {
    "20대": "20대 (MZ세대)",
    "20대 여성": "20대 (MZ세대)",
    "20대 대학생": "20대 (MZ세대)",
    "30~40대": "30~40대",
    "30대": "30~40대",
    "40대": "30~40대",
    "30대 직장인": "30~40대",
    "50대 이상": "50대 이상",
    "50~60대 입문 고객": "50대 이상",
    "가족/어린이": "가족/어린이",
    "가족 단위 고객": "가족/어린이",
    "커플/데이트": "20대 (MZ세대)",
    "혼밥 고객": "20대 (MZ세대)",
}

TONE_BY_CONCEPT = {
    "메뉴추천형": "활기차고 트렌디하게",
    "메뉴 추천형": "활기차고 트렌디하게",
    "위치강조형": "정보 중심으로",
    "위치 강조형": "정보 중심으로",
    "분위기감성형": "따뜻하고 감성적으로",
    "MZ트렌디형": "활기차고 트렌디하게",
    "유행 패러디형": "활기차고 트렌디하게",
    "챌린지형": "활기차고 트렌디하게",
    "리뷰반응형": "정보 중심으로",
}


def expand_media_paths(video_paths: list[str | Path]) -> list[Path]:
    """파일/폴더 입력을 실제 미디어 파일 목록으로 변환한다."""
    expanded: list[Path] = []
    for item in video_paths or []:
        path = Path(item).expanduser()
        if path.is_dir():
            expanded.extend(sorted(p for p in path.iterdir() if p.suffix.lower() in MEDIA_EXTENSIONS))
        elif path.exists() and path.suffix.lower() in MEDIA_EXTENSIONS:
            expanded.append(path)
    seen: set[str] = set()
    result: list[Path] = []
    for path in expanded:
        key = str(path.resolve())
        if key not in seen:
            seen.add(key)
            result.append(path)
    return result


def normalize_concept(concept: str) -> tuple[str, str]:
    return LEGACY_CONCEPT_MAP.get(str(concept or "").strip(), ("manual", str(concept or "메뉴 추천형").strip()))


def normalize_target(target_audience: str) -> str:
    return TARGET_MAP.get(str(target_audience or "").strip(), str(target_audience or "20대 (MZ세대)").strip())


def normalize_tone(concept: str, video_tone: str | None = None) -> str:
    if video_tone:
        return video_tone
    return TONE_BY_CONCEPT.get(str(concept or "").strip(), "활기차고 트렌디하게")


def normalize_category_sub(store_category_sub: str, store_intro: str = "") -> str:
    """팀원 UI의 소분류 자유입력과 매장소개를 현재 파이프라인에 넘기기 좋게 정리."""
    text = str(store_category_sub or "").strip()
    if text:
        return text
    intro = str(store_intro or "")
    menu_words = []
    for word in ["마라탕", "마라샹궈", "꿔바로우", "탕수육", "돈카츠", "파스타", "국밥", "떡볶이", "커피", "디저트"]:
        if word in intro and word not in menu_words:
            menu_words.append(word)
    return ", ".join(menu_words)


def infer_category_main(store_category_main: str, store_category_sub: str, store_intro: str = "") -> str:
    if store_category_main and store_category_main != "선택 안 함":
        return store_category_main
    text = f"{store_category_sub} {store_intro}"
    if any(word in text for word in ["마라", "꿔바로우", "탕수육", "짜장", "짬뽕"]):
        return "중식"
    if any(word in text for word in ["커피", "카페", "디저트", "베이커리"]):
        return "카페·디저트"
    if any(word in text for word in ["돈카츠", "초밥", "라멘", "우동"]):
        return "일식"
    if any(word in text for word in ["파스타", "피자", "스테이크", "샐러드"]):
        return "양식"
    if any(word in text for word in ["국밥", "찌개", "고기", "삼겹살"]):
        return "한식"
    if any(word in text for word in ["떡볶이", "김밥", "튀김"]):
        return "분식"
    if any(word in text for word in ["치킨", "버거"]):
        return "치킨·패스트푸드"
    return ""


def run_pipeline_result(
    store_name: str,
    video_paths: list[str | Path],
    output_dir: str | Path = PROJECT_DIR / "output",
    kakao_api_key: str = "",
    openrouter_api_key: str = "",
    store_intro: str = "",
    store_event_benefit: str = "",
    store_location_hint: str = "",
    selected_kakao_doc: dict[str, Any] | None = None,
    concept: str = "메뉴추천형",
    target_audience: str = "20대",
    subtitle_style: str = "기본",
    output_lang: str = "한국어",
    naver_client_id: str = "",
    naver_client_secret: str = "",
    bgm_dir: str | Path = DEFAULT_BGM_DIR,
    status_callback: Callable[[str, str], None] | None = None,
    store_category_main: str = "",
    store_category_sub: str = "",
    review_text_input: str = "",
    review_csv_path: str = "",
    enable_tts: bool = True,
    voice_style: str = "auto",
    speech_rate: str = "normal",
    desired_duration_sec: int = core.DEFAULT_DURATION,
    render_mode: str = "빠른 미리보기",
    script_diversity_mode: str = "자연스럽게",
    video_tone: str | None = None,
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
    """현재 핵심 파이프라인을 팀원 코드 시그니처에 맞춰 실행한다."""
    media_files = expand_media_paths(video_paths)
    if not media_files:
        raise ValueError("입력된 영상/이미지 파일을 찾지 못했습니다.")

    concept_mode, manual_concept = normalize_concept(concept)
    merged_store_intro = str(store_intro or "").strip()
    merged_event = str(store_event_benefit or "").strip()
    normalized_sub = normalize_category_sub(store_category_sub, merged_store_intro)
    normalized_main = infer_category_main(store_category_main, normalized_sub, merged_store_intro)
    normalized_tone = normalize_tone(concept, video_tone)

    # OpenRouter/Kakao 키는 기존 구조와 동일하게 환경변수 fallback을 둔다.
    openrouter_api_key = openrouter_api_key or os.getenv("OPENROUTER_API_KEY", "")
    kakao_api_key = kakao_api_key or os.getenv("KAKAO_REST_API_KEY", "")

    result = core.run_pipeline(
        store_name=store_name,
        video_paths=media_files,
        output_dir=Path(output_dir),
        kakao_api_key=kakao_api_key,
        openrouter_api_key=openrouter_api_key,
        store_intro=merged_store_intro,
        store_event_benefit=merged_event,
        store_location_hint=store_location_hint,
        selected_kakao_doc=selected_kakao_doc,
        target_age=normalize_target(target_audience),
        video_tone=normalized_tone,
        bgm_dir=Path(bgm_dir),
        status_callback=status_callback,
        selected_concept_mode=concept_mode,
        manual_concept=manual_concept,
        store_category_main=normalized_main,
        store_category_sub=normalized_sub,
        review_text_input=review_text_input,
        review_csv_path=review_csv_path,
        enable_tts=enable_tts,
        voice_style=voice_style,
        speech_rate=speech_rate,
        desired_duration_sec=desired_duration_sec,
        script_diversity_mode=script_diversity_mode,
        render_mode=render_mode,
        owner_voice_enabled=owner_voice_enabled,
        owner_voice_sample_path=owner_voice_sample_path,
        owner_voice_consent=owner_voice_consent,
        owner_voice_provider=owner_voice_provider,
        owner_voice_id=owner_voice_id,
        owner_voice_external_command=owner_voice_external_command,
        owner_voice_gpt_sovits_url=owner_voice_gpt_sovits_url,
        owner_voice_gpt_sovits_ref_audio_path=owner_voice_gpt_sovits_ref_audio_path,
        owner_voice_gpt_sovits_prompt_text=owner_voice_gpt_sovits_prompt_text,
        owner_voice_gpt_sovits_text_lang=owner_voice_gpt_sovits_text_lang,
        owner_voice_gpt_sovits_prompt_lang=owner_voice_gpt_sovits_prompt_lang,
    )
    result["merged_mac_wrapper"] = {
        "source": "shortsmong_pipeline_mac_merged.py",
        "legacy_concept_input": concept,
        "normalized_concept_mode": concept_mode,
        "normalized_manual_concept": manual_concept,
        "output_lang_requested": output_lang,
        "subtitle_style_requested": subtitle_style,
        "naver_api_keys_present": bool(naver_client_id and naver_client_secret),
        "owner_voice_requested": bool(owner_voice_enabled),
    }
    result_path = Path(result.get("run_dir", "")) / "results" / "result.json"
    if result_path.parent.exists():
        result_path.write_text(__import__("json").dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def run_pipeline(*args: Any, **kwargs: Any) -> tuple[str, dict[str, Any]]:
    """팀원 코드 호환용: (완성 영상 경로, script)를 반환한다."""
    result = run_pipeline_result(*args, **kwargs)
    return result.get("final_video_path", ""), result.get("script", {})


def run_pipeline_multi_concept(
    store_name: str,
    video_paths: list[str | Path],
    output_dir: str | Path,
    kakao_api_key: str = "",
    openrouter_api_key: str = "",
    concepts: list[str] | None = None,
    target_audience: str = "20대",
    subtitle_style: str = "기본",
    output_lang: str = "한국어",
    store_intro: str = "",
    store_event_benefit: str = "",
    store_location_hint: str = "",
    selected_kakao_doc: dict[str, Any] | None = None,
    naver_client_id: str = "",
    naver_client_secret: str = "",
    bgm_dir: str | Path = DEFAULT_BGM_DIR,
    status_callback: Callable[[str, str], None] | None = None,
    **kwargs: Any,
) -> list[tuple[str, str, dict[str, Any]]]:
    """여러 컨셉으로 생성한다. 기존 팀원 함수 형태와 비슷하게 반환."""
    concepts = concepts or ["메뉴추천형"]
    results: list[tuple[str, str, dict[str, Any]]] = []
    for index, concept in enumerate(concepts, start=1):
        def callback(step: str, message: str, _concept: str = concept) -> None:
            if status_callback:
                status_callback(step, f"[{_concept} {index}/{len(concepts)}] {message}")

        try:
            result = run_pipeline_result(
                store_name=store_name,
                video_paths=video_paths,
                output_dir=output_dir,
                kakao_api_key=kakao_api_key,
                openrouter_api_key=openrouter_api_key,
                store_intro=store_intro,
                store_event_benefit=store_event_benefit,
                store_location_hint=store_location_hint,
                selected_kakao_doc=selected_kakao_doc,
                concept=concept,
                target_audience=target_audience,
                subtitle_style=subtitle_style,
                output_lang=output_lang,
                naver_client_id=naver_client_id,
                naver_client_secret=naver_client_secret,
                bgm_dir=bgm_dir,
                status_callback=callback,
                **kwargs,
            )
            results.append((concept, result.get("final_video_path", ""), result.get("script", {})))
        except Exception as exc:
            results.append((concept, "", {"error": str(exc)}))
    return results
