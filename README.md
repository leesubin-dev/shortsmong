# 쇼츠몽

쇼츠몽은 F&B 매장 홍보용 세로 숏폼을 자동 생성하는 Streamlit 기반 프로젝트입니다. 사용자가 매장명, 매장 소개, 이벤트/혜택 정보, 이미지 또는 영상을 입력하면 음식점 홍보에 맞는 장면을 분석하고, 컨셉별 자막과 TTS를 붙인 MP4 숏폼 초안을 생성합니다.

## 주요 기능

- 이미지/영상 업로드 기반 9:16 숏폼 생성
- F&B 전용 장면 이해: 음식 클로즈업, 조리, 재료, 매장 외관, 이벤트/혜택 컷 분석
- 홍보 필수 컷 체크: 음식 컷, 조리 컷, 간판/외관 컷, 혜택 컷 부족 여부 진단
- 부족한 컷을 고려한 컨셉 보정
- 메뉴추천형, 위치강조형, 챌린지형, 유행패러디형, 리뷰반응형 컨셉 지원
- 자막과 TTS가 같은 문장을 읽는 단일 원천 구조
- gTTS 기본 TTS 및 GPT-SoVITS 기반 사장님 목소리 TTS 옵션
- FFmpeg/MoviePy 기반 렌더링

## 현재 구현 기준

현재 데모 구현은 로컬/무료 중심 구조입니다.

- 장면 분석: BLIP + 파일명/rule 기반 분석
- 스크립트 생성: template/rule 기반, OpenRouter 연동 가능
- TTS: gTTS 기본, GPT-SoVITS REST API 옵션
- 렌더링: FFmpeg, MoviePy

추후 확장 목표는 GPT-4o Vision, GPT-4o, OpenAI TTS 같은 고성능 API 조합으로 교체할 수 있는 구조를 유지하는 것입니다.

## 폴더 구조

```text
shortsmong/
  app.py
  shortsmong_pipeline.py
  shortsmong_pipeline_mac_merged.py
  requirements.txt
  .env.example
  .gitignore
  README.md
  docs/
    GPT_SOVITS_WINDOWS_SETUP.md
    PROJECT_SUMMARY.md
  bgm/
    README.md
  sample_inputs/
    README.md
```

## 설치

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Windows에서는 아래처럼 가상환경을 켭니다.

```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
```

## 환경변수

`.env.example`을 참고해서 API 키를 설정합니다. 실제 키는 깃허브에 올리면 안 됩니다.

Streamlit Cloud나 로컬 Streamlit secrets를 쓴다면 `.streamlit/secrets.toml`에 아래처럼 넣을 수 있습니다.

```toml
OPENROUTER_KEY = "your_openrouter_key"
KAKAO_KEY = "your_kakao_rest_api_key"
```

## 실행

로컬 실행:

```bash
streamlit run app.py
```

서버 실행:

```bash
streamlit run app.py --server.address 0.0.0.0 --server.port 8501
```

## GPT-SoVITS 사장님 목소리 TTS

사장님 목소리 TTS는 선택 기능입니다. GPT-SoVITS 서버를 따로 켠 뒤 UI에서 `사장님 목소리`를 선택하고 API URL, 참조 음성 경로, 참조 음성에 들어있는 실제 대사를 입력합니다.

참조 음성은 3~10초 정도의 깨끗한 wav 파일을 권장합니다. 실제 사람의 목소리를 사용할 때는 반드시 본인 동의가 필요합니다.

## 깃허브에 포함하지 않는 것

아래 항목은 개인정보, 저작권, 용량 문제 때문에 업로드하지 않습니다.

- API 키, `.env`, `secrets.toml`
- 생성된 결과물 `output/`
- 업로드한 원본 영상/이미지
- 사장님 목소리 샘플 파일
- BGM mp3/wav 파일
- GPT-SoVITS 모델 가중치

## 라이선스 주의

BGM, 샘플 영상, 목소리 파일은 각자 권리와 동의가 필요합니다. 공개 저장소에는 직접 제작했거나 공개 가능한 파일만 올려야 합니다.
