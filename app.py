# -*- coding: utf-8 -*-
"""쇼츠몽 Streamlit UI.

F&B 매장 홍보용 숏폼을 생성하는 Streamlit 실행 파일이다.

실행:
  streamlit run app.py
"""
from __future__ import annotations

import csv
import io
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

import streamlit as st

from shortsmong_pipeline_mac_merged import run_pipeline_multi_concept, run_pipeline_result


PROJECT_DIR = Path(__file__).resolve().parent
UPLOAD_ROOT = PROJECT_DIR / "output" / "ui_uploads_merged"
OUTPUT_ROOT = PROJECT_DIR / "output"
BGM_ROOT = PROJECT_DIR / "bgm"

CATEGORY_MAIN = [
    "선택 안 함",
    "한식",
    "중식",
    "일식",
    "양식",
    "분식",
    "카페·디저트",
    "치킨·패스트푸드",
    "기타",
]

CONCEPT_LABELS = [
    "자동 선택",
    "메뉴추천형",
    "위치강조형",
    "챌린지형",
    "유행패러디형",
    "리뷰반응형",
    "분위기감성형",
]

CONCEPT_DESCRIPTIONS = {
    "자동 선택": "업로드한 장면과 매장 정보를 분석해 가장 자연스러운 컨셉을 자동 선택",
    "메뉴추천형": "대표 메뉴, 맛 포인트, 조합 중심",
    "위치강조형": "지역, 학교/역 근처, 동선 중심",
    "챌린지형": "매운맛, 비주얼, 도전 요소 중심",
    "유행패러디형": "짧은 후킹과 숏폼 말투 중심",
    "리뷰반응형": "사용자가 제공한 리뷰 텍스트 기반",
    "분위기감성형": "감성적인 톤으로 메뉴와 공간 분위기 강조",
}


def get_secret(key: str) -> str:
    try:
        return str(st.secrets[key])
    except Exception:
        return ""


def apply_style() -> None:
    st.markdown(
        """
        <style>
        .stApp { background: #f7f4ef; }
        .block-container {
            max-width: 980px;
            padding-top: 34px;
            padding-bottom: 64px;
        }
        .shortsmong-title {
            text-align: center;
            font-size: 44px;
            font-weight: 850;
            color: #1f1f1f;
            margin-bottom: 4px;
        }
        .shortsmong-subtitle {
            text-align: center;
            color: #6f6760;
            font-size: 17px;
            margin-bottom: 28px;
        }
        section[data-testid="stForm"] {
            background: #fff;
            border: 1px solid #eadfd5;
            border-radius: 18px;
            padding: 26px 28px;
            box-shadow: 0 14px 42px rgba(35, 28, 22, 0.08);
        }
        div[data-testid="stExpander"] {
            background: #fff;
            border-radius: 14px;
        }
        .muted {
            color: #7a736c;
            font-size: 14px;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def save_uploaded_files(uploaded_files: list[Any]) -> list[str]:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    upload_dir = UPLOAD_ROOT / stamp
    upload_dir.mkdir(parents=True, exist_ok=True)
    saved: list[str] = []
    for uploaded in uploaded_files or []:
        path = upload_dir / uploaded.name
        path.write_bytes(uploaded.getbuffer())
        saved.append(str(path))
    return saved


def save_review_csv(uploaded_csv: Any | None) -> str:
    if uploaded_csv is None:
        return ""
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    review_dir = UPLOAD_ROOT / stamp / "reviews"
    review_dir.mkdir(parents=True, exist_ok=True)
    path = review_dir / uploaded_csv.name
    path.write_bytes(uploaded_csv.getbuffer())
    return str(path)


def save_owner_voice_sample(uploaded_audio: Any | None) -> str:
    if uploaded_audio is None:
        return ""
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    voice_dir = UPLOAD_ROOT / stamp / "owner_voice"
    voice_dir.mkdir(parents=True, exist_ok=True)
    path = voice_dir / uploaded_audio.name
    path.write_bytes(uploaded_audio.getbuffer())
    return str(path)


def csv_preview(uploaded_csv: Any | None) -> None:
    if uploaded_csv is None:
        return
    try:
        rows = list(csv.DictReader(io.StringIO(uploaded_csv.getvalue().decode("utf-8-sig"))))
        if rows:
            st.caption(f"CSV 미리보기: {len(rows)}개 행")
            st.dataframe(rows[:5], use_container_width=True)
    except Exception:
        st.caption("CSV 미리보기를 표시하지 못했습니다.")


def search_kakao_places(query: str, kakao_key: str) -> list[dict[str, Any]]:
    if not query or not kakao_key:
        return []
    import requests

    response = requests.get(
        "https://dapi.kakao.com/v2/local/search/keyword.json",
        headers={"Authorization": f"KakaoAK {kakao_key}"},
        params={"query": query, "size": 5},
        timeout=5,
    )
    response.raise_for_status()
    return list(response.json().get("documents", []))


def build_payloads(result: dict[str, Any]) -> dict[str, tuple[str, bytes, str]]:
    payloads: dict[str, tuple[str, bytes, str]] = {}
    final_path = Path(result.get("final_video_path", ""))
    if final_path.exists():
        payloads["mp4"] = (final_path.name, final_path.read_bytes(), "video/mp4")
    result_path = Path(result.get("run_dir", "")) / "results" / "result.json"
    if result_path.exists():
        payloads["json"] = (result_path.name, result_path.read_bytes(), "application/json")
    srt_path = Path(result.get("srt_path", ""))
    if srt_path.exists():
        payloads["srt"] = (srt_path.name, srt_path.read_bytes(), "text/plain")
    return payloads


def show_quality_diagnosis(result: dict[str, Any]) -> None:
    summary = result.get("media_quality_summary") or {}
    checklist = result.get("promo_cut_checklist") or {}
    if not summary and not checklist:
        st.warning("원본 영상 품질 진단 데이터가 없습니다. 생성이 끝난 결과 JSON을 확인해주세요.")
        return

    st.subheader("원본 영상 품질 자동 진단")
    col1, col2, col3 = st.columns(3)
    with col1:
        st.metric("업로드 미디어", f"{summary.get('media_count', 0)}개")
    with col2:
        st.metric("평균 품질 점수", summary.get("average_score", "-"))
    with col3:
        st.metric("전체 판정", summary.get("overall", "-"))

    details = summary.get("details") or []
    if details:
        st.dataframe(
            [
                {
                    "파일": item.get("file", ""),
                    "점수": item.get("score", ""),
                    "판정": item.get("overall", ""),
                    "방향": item.get("orientation", ""),
                    "경고": ", ".join(item.get("warnings") or []),
                    "추천": ", ".join(item.get("recommendations") or []),
                }
                for item in details
            ],
            use_container_width=True,
        )

    missing_required = checklist.get("missing_required_cuts") or []
    missing_recommended = checklist.get("missing_recommended_cuts") or []
    if missing_required:
        st.warning("부족한 필수 컷: " + ", ".join(missing_required))
    if missing_recommended:
        st.caption("보강하면 좋은 컷: " + ", ".join(missing_recommended))


def show_promo_checklist(result: dict[str, Any]) -> None:
    checklist = result.get("promo_cut_checklist") or {}
    checks = checklist.get("checks") or []
    if not checks:
        return
    st.subheader("매장 홍보 필수 컷 체크리스트")
    st.dataframe(
        [
            {
                "항목": check.get("label", ""),
                "상태": "있음" if check.get("present") else "부족",
                "필수": "필수" if check.get("required") else "권장",
                "근거": ", ".join(check.get("evidence_files") or []),
                "이유": check.get("why", ""),
            }
            for check in checks
        ],
        use_container_width=True,
    )


def main() -> None:
    st.set_page_config(page_title="쇼츠몽", page_icon="🎬", layout="centered")
    apply_style()

    st.markdown('<div class="shortsmong-title">쇼츠몽</div>', unsafe_allow_html=True)
    st.markdown('<div class="shortsmong-subtitle">AI 기반 F&B 매장 홍보 숏폼 자동 생성 시스템</div>', unsafe_allow_html=True)

    if "search_results_merged" not in st.session_state:
        st.session_state.search_results_merged = []
    if "selected_store_merged" not in st.session_state:
        st.session_state.selected_store_merged = None
    if "last_result_merged" not in st.session_state:
        st.session_state.last_result_merged = None
    if "download_payloads_merged" not in st.session_state:
        st.session_state.download_payloads_merged = {}
    if "logs_merged" not in st.session_state:
        st.session_state.logs_merged = []

    with st.sidebar:
        st.header("설정")
        openrouter_key = st.text_input(
            "OpenRouter API 키",
            value=get_secret("OPENROUTER_KEY") or os.getenv("OPENROUTER_API_KEY", ""),
            type="password",
        )
        kakao_key = st.text_input(
            "Kakao REST API 키",
            value=get_secret("KAKAO_KEY") or os.getenv("KAKAO_REST_API_KEY", ""),
            type="password",
        )
        st.caption("키 값은 저장하지 않고 현재 실행에만 사용합니다.")
        st.divider()
        bgm_path_input = st.text_input("BGM 폴더", value=str(BGM_ROOT))
        st.caption("프로젝트 안의 bgm 폴더를 기본으로 사용합니다.")

    with st.form("shortsmong_merged_form"):
        st.subheader("1. 매장 정보 입력")
        store_name_input = st.text_input("매장 이름 검색")
        col_search, col_reset = st.columns([3, 1])
        with col_search:
            search_clicked = st.form_submit_button("매장 검색")
        with col_reset:
            reset_clicked = st.form_submit_button("검색 초기화")

        if reset_clicked:
            st.session_state.search_results_merged = []
            st.session_state.selected_store_merged = None
        if search_clicked:
            if store_name_input and kakao_key:
                try:
                    st.session_state.search_results_merged = search_kakao_places(store_name_input, kakao_key)
                    st.session_state.selected_store_merged = None
                except Exception as exc:
                    st.warning(f"카카오 검색 실패: {exc}")
            elif not kakao_key:
                st.warning("카카오 키가 없으면 검색 없이 매장명만 사용합니다.")

        selected_doc = None
        if st.session_state.search_results_merged:
            st.caption("검색 결과는 폼 제출 후 아래에 표시됩니다. 원하는 매장을 선택하고 다시 생성하면 반영됩니다.")

        store_intro = st.text_area("매장 소개", height=100)
        store_event_benefit = st.text_area("이벤트/혜택", height=80)
        # 카테고리는 사용자 입력에서 제외한다. 내부 분석은 매장명/소개/영상 장면으로 자동 추론한다.
        store_category_main = ""
        store_category_sub = ""

        st.divider()
        st.subheader("2. 영상 / 이미지 업로드")
        uploaded_media = st.file_uploader(
            "영상 또는 이미지를 업로드하세요",
            type=["mp4", "mov", "m4v", "jpg", "jpeg", "png", "webp"],
            accept_multiple_files=True,
        )
        if uploaded_media:
            st.caption(f"업로드 파일: {len(uploaded_media)}개")
            st.dataframe(
                [{"파일명": f.name, "크기(MB)": round(f.size / 1024 / 1024, 2)} for f in uploaded_media],
                use_container_width=True,
            )

        st.divider()
        st.subheader("3. 컨셉 / 타겟")
        generation_mode = st.radio("생성 모드", ["단일 컨셉", "멀티 컨셉"], horizontal=True)
        if generation_mode == "단일 컨셉":
            concept = st.selectbox("영상 컨셉", CONCEPT_LABELS, index=0)
            selected_concepts = [concept]
            st.caption(CONCEPT_DESCRIPTIONS.get(concept, ""))
        else:
            selected_concepts = st.multiselect(
                "생성할 컨셉",
                [label for label in CONCEPT_LABELS if label != "자동 선택"],
                default=["메뉴추천형", "위치강조형"],
            )
            concept = selected_concepts[0] if selected_concepts else "메뉴추천형"

        target_audience = st.selectbox("타겟 고객", ["20대", "20대 여성", "30~40대", "50대 이상", "가족/어린이", "커플/데이트", "혼밥 고객"], index=0)
        video_tone = st.selectbox("영상 분위기", ["활기차고 트렌디하게", "정보 중심으로", "따뜻하고 감성적으로"], index=0)

        st.divider()
        st.subheader("4. 리뷰 / TTS / 렌더링")
        review_text_input = st.text_area("리뷰 텍스트", height=90)
        review_csv = st.file_uploader("리뷰 CSV 업로드", type=["csv"], accept_multiple_files=False)
        csv_preview(review_csv)
        col_opt1, col_opt2 = st.columns(2)
        with col_opt1:
            enable_tts = st.radio("TTS 사용 여부", ["TTS 포함", "TTS 없이 자막만"], horizontal=True) == "TTS 포함"
            voice_style = st.selectbox("voice_style", ["auto", "bright", "calm", "energetic", "friendly", "guide"], index=0)
            speech_rate = st.selectbox("speech_rate", ["normal", "slightly_fast", "fast"], index=0)
            tts_voice_mode = st.radio("TTS 목소리", ["기본 목소리", "사장님 목소리"], horizontal=True) if enable_tts else "기본 목소리"
        with col_opt2:
            desired_duration_sec = st.slider("최종 길이", 15, 30, 20, 1)
            render_mode = st.selectbox("렌더링 모드", ["빠른 미리보기", "최종 화질"], index=0)
            script_diversity_mode = st.selectbox("스크립트 다양화 강도", ["안정적", "자연스럽게", "과감하게"], index=1)

        owner_voice_enabled = enable_tts and tts_voice_mode == "사장님 목소리"
        owner_voice_sample_upload = None
        owner_voice_consent = False
        owner_voice_provider = "gpt_sovits_rest"
        owner_voice_id = ""
        owner_voice_external_command = ""
        owner_voice_gpt_sovits_url = os.getenv("SHORTSMONG_GPT_SOVITS_URL", "http://127.0.0.1:9880")
        owner_voice_gpt_sovits_ref_audio_path = os.getenv("SHORTSMONG_GPT_SOVITS_REF_AUDIO_PATH", "")
        owner_voice_gpt_sovits_prompt_text = ""
        owner_voice_gpt_sovits_text_lang = "ko"
        owner_voice_gpt_sovits_prompt_lang = "ko"
        if owner_voice_enabled:
            st.markdown("**사장님 목소리 TTS 설정**")
            st.caption("사장님 목소리를 선택하면 아래 설정이 사용됩니다. GPT-SoVITS 참조 음성은 3~10초 wav를 권장합니다.")
            owner_voice_sample_upload = st.file_uploader(
                "사장님 목소리 샘플 업로드",
                type=["wav", "mp3", "m4a", "aac", "flac", "ogg"],
                accept_multiple_files=False,
                help="서버 샘플 경로를 쓰면 업로드하지 않아도 됩니다.",
            )
            owner_voice_consent = st.checkbox("사장님 본인 목소리이며, 홍보 영상 TTS 사용 동의를 받았습니다.")
            owner_voice_provider = st.selectbox(
                "고품질 voice provider",
                ["gpt_sovits_rest", "auto", "external_command", "elevenlabs"],
                index=0,
            )
            owner_voice_gpt_sovits_url = st.text_input(
                "GPT-SoVITS API URL",
                value=owner_voice_gpt_sovits_url,
                help="GPT-SoVITS api_v2.py 서버 주소입니다. 같은 서버에서 돌면 기본값을 쓸 수 있습니다.",
            )
            owner_voice_gpt_sovits_ref_audio_path = st.text_input(
                "GPT-SoVITS 서버 안의 샘플 파일 경로",
                value=owner_voice_gpt_sovits_ref_audio_path,
                help="업로드 대신 서버에 올려둔 wav 경로를 직접 입력할 수 있습니다.",
            )
            owner_voice_gpt_sovits_prompt_text = st.text_area(
                "샘플 음성에 실제로 들어있는 대사",
                value=os.getenv("SHORTSMONG_GPT_SOVITS_PROMPT_TEXT", ""),
                height=90,
                help="wav에 녹음된 문장을 그대로 입력하세요.",
            )
            lang_col1, lang_col2 = st.columns(2)
            with lang_col1:
                owner_voice_gpt_sovits_text_lang = st.selectbox("합성 언어", ["ko", "auto", "en", "ja", "zh"], index=0)
            with lang_col2:
                owner_voice_gpt_sovits_prompt_lang = st.selectbox("샘플 언어", ["ko", "auto", "en", "ja", "zh"], index=0)
            with st.expander("다른 provider를 쓸 때만 입력"):
                owner_voice_id = st.text_input(
                    "ElevenLabs Voice ID",
                    type="password",
                    help="ElevenLabs를 선택할 때만 필요합니다.",
                )
                owner_voice_external_command = st.text_input(
                    "로컬 voice-clone 명령어",
                    value=os.getenv("SHORTSMONG_OWNER_TTS_CMD", ""),
                    help="external_command를 선택할 때만 필요합니다.",
                )

        submitted = st.form_submit_button("숏폼 생성", type="primary", use_container_width=True)

    if st.session_state.search_results_merged:
        st.subheader("검색 결과")
        for index, doc in enumerate(st.session_state.search_results_merged):
            place = doc.get("place_name", "")
            addr = doc.get("road_address_name") or doc.get("address_name", "")
            cat = doc.get("category_name", "").split(" > ")[-1]
            selected = st.session_state.selected_store_merged == index
            if st.button(f"{'선택됨: ' if selected else ''}{place} | {addr} | {cat}", key=f"merged_store_{index}", use_container_width=True):
                st.session_state.selected_store_merged = index

    if submitted:
        if not store_name_input:
            st.error("매장 이름은 필수입니다.")
            return
        if not uploaded_media:
            st.error("영상 또는 이미지를 1개 이상 업로드해주세요.")
            return

        selected_doc = None
        if st.session_state.selected_store_merged is not None and st.session_state.search_results_merged:
            selected_doc = st.session_state.search_results_merged[st.session_state.selected_store_merged]
            store_name = selected_doc.get("place_name", store_name_input)
        else:
            store_name = store_name_input

        media_paths = save_uploaded_files(uploaded_media)
        review_csv_path = save_review_csv(review_csv)
        owner_voice_sample_path = save_owner_voice_sample(owner_voice_sample_upload)
        st.session_state.logs_merged = []
        status_box = st.empty()

        def status_callback(step: str, message: str) -> None:
            st.session_state.logs_merged.append(f"[{step}] {message}")
            status_box.info("\n".join(st.session_state.logs_merged[-8:]))

        with st.spinner("쇼츠몽 병합본이 영상을 생성 중입니다."):
            if generation_mode == "멀티 컨셉":
                multi_results = run_pipeline_multi_concept(
                    store_name=store_name,
                    video_paths=media_paths,
                    output_dir=OUTPUT_ROOT,
                    kakao_api_key=kakao_key,
                    openrouter_api_key=openrouter_key,
                    concepts=selected_concepts,
                    target_audience=target_audience,
                    subtitle_style="기본",
                    output_lang="한국어",
                    store_intro=store_intro,
                    store_event_benefit=store_event_benefit,
                    selected_kakao_doc=selected_doc,
                    bgm_dir=Path(bgm_path_input),
                    status_callback=status_callback,
                    store_category_main=store_category_main,
                    store_category_sub=store_category_sub,
                    review_text_input=review_text_input,
                    review_csv_path=review_csv_path,
                    enable_tts=enable_tts,
                    voice_style=voice_style,
                    speech_rate=speech_rate,
                    desired_duration_sec=desired_duration_sec,
                    render_mode=render_mode,
                    script_diversity_mode=script_diversity_mode,
                    video_tone=video_tone,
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
                first_path = next((path for _, path, _ in multi_results if path), "")
                result = {"final_video_path": first_path, "multi_results": multi_results, "run_id": "multi"}
            else:
                result = run_pipeline_result(
                    store_name=store_name,
                    video_paths=media_paths,
                    output_dir=OUTPUT_ROOT,
                    kakao_api_key=kakao_key,
                    openrouter_api_key=openrouter_key,
                    store_intro=store_intro,
                    store_event_benefit=store_event_benefit,
                    selected_kakao_doc=selected_doc,
                    concept=concept,
                    target_audience=target_audience,
                    subtitle_style="기본",
                    output_lang="한국어",
                    bgm_dir=Path(bgm_path_input),
                    status_callback=status_callback,
                    store_category_main=store_category_main,
                    store_category_sub=store_category_sub,
                    review_text_input=review_text_input,
                    review_csv_path=review_csv_path,
                    enable_tts=enable_tts,
                    voice_style=voice_style,
                    speech_rate=speech_rate,
                    desired_duration_sec=desired_duration_sec,
                    render_mode=render_mode,
                    script_diversity_mode=script_diversity_mode,
                    video_tone=video_tone,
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

        st.session_state.last_result_merged = result
        st.session_state.download_payloads_merged = build_payloads(result) if "run_dir" in result else {}

    result = st.session_state.last_result_merged
    if not result:
        return

    st.success("생성이 완료되었습니다.")
    final_path = Path(result.get("final_video_path", ""))
    if final_path.exists():
        st.video(str(final_path))

    if result.get("multi_results"):
        st.subheader("멀티 컨셉 결과")
        for concept_name, path, script in result["multi_results"]:
            st.write(f"{concept_name}: {path or '생성 실패'}")

    if "run_dir" in result:
        col_a, col_b = st.columns(2)
        with col_a:
            st.metric("선택 컨셉", result.get("selected_concept", ""))
            st.caption(result.get("concept_reason", ""))
        with col_b:
            st.metric("최종 길이", f"{result.get('final_video_duration', 0)}초")
            st.caption(f"run_id: {result.get('run_id', '')}")

        st.write("최종 자막/TTS 문장")
        for index, line in enumerate(result.get("voiceover_lines", []), start=1):
            st.write(f"{index}. {line.get('text', '')}")

        show_quality_diagnosis(result)
        show_promo_checklist(result)

        diagnostics = [
            ("원본 미디어 품질 자동 진단", result.get("media_quality_summary")),
            ("매장 홍보 필수 컷 체크리스트", result.get("promo_cut_checklist")),
            ("업종별 숏폼 문법", result.get("industry_shortform_grammar")),
            ("F&B 전용 장면 이해", result.get("fnb_scene_understanding")),
        ]
        for title, payload in diagnostics:
            if payload:
                with st.expander(title):
                    st.json(payload)

        audio_info = result.get("audio_info", {})
        owner_voice = result.get("owner_voice") or audio_info.get("owner_voice") or {}
        if owner_voice.get("enabled"):
            if owner_voice.get("used"):
                st.success(f"사장님 목소리 TTS 사용됨: {owner_voice.get('provider_used', '')}")
            else:
                st.warning("사장님 목소리 TTS를 요청했지만 provider 설정/호출 실패로 기본 TTS fallback이 사용되었습니다.")
                if owner_voice.get("fallback_reason"):
                    st.caption(str(owner_voice.get("fallback_reason"))[:500])
            with st.expander("사장님 목소리 TTS 정보"):
                st.json(owner_voice)
        if enable_tts and not audio_info.get("path"):
            st.warning("TTS 음성 파일이 생성되지 않았습니다. 네트워크 gTTS 또는 TTS provider 환경을 확인해주세요.")

        if st.session_state.download_payloads_merged:
            st.subheader("다운로드")
            for key, (file_name, data, mime) in st.session_state.download_payloads_merged.items():
                st.download_button(f"{key.upper()} 다운로드", data=data, file_name=file_name, mime=mime, use_container_width=True)

        with st.expander("결과 JSON 미리보기"):
            st.json(result)


if __name__ == "__main__":
    main()
