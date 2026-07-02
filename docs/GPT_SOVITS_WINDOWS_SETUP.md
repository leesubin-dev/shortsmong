# 쇼츠몽 GPT-SoVITS 사장님 목소리 TTS 연결

## 권장 구조

- Windows GPU PC에서 GPT-SoVITS 통합 패키지 실행
- GPT-SoVITS `api_v2.py` 서버 실행
- 쇼츠몽 UI에서 `사장님 목소리`와 `gpt_sovits_rest` 선택
- 실패 시 쇼츠몽은 자동으로 기본 TTS로 fallback

## GPT-SoVITS 서버 실행

GPT-SoVITS 폴더에서 아래처럼 실행한다.

```powershell
python api_v2.py -a 0.0.0.0 -p 9880 -c GPT_SoVITS/configs/tts_infer.yaml
```

같은 PC에서 쇼츠몽도 실행하면 UI의 API URL은 아래 그대로 둔다.

```text
http://127.0.0.1:9880
```

다른 PC에서 접속하면 `127.0.0.1` 대신 Windows GPU PC의 내부 IP를 넣는다.

```text
http://윈도우PC_IP:9880
```

## UI에 입력할 값

1. `TTS 목소리`: 사장님 목소리
2. `고품질 voice provider`: gpt_sovits_rest
3. `GPT-SoVITS API URL`: 예: `http://127.0.0.1:9880`
4. `GPT-SoVITS 서버 안의 샘플 파일 경로`
   - 쇼츠몽과 GPT-SoVITS가 같은 PC면 비워도 업로드 샘플 경로를 사용한다.
   - 서로 다른 PC면 Windows GPU PC 안에 있는 샘플 wav/mp3 절대경로를 넣는다.
5. `샘플 음성에 실제로 들어있는 대사`
   - 업로드한 샘플 음성의 실제 녹음 문장을 그대로 적는다.

## 샘플 녹음 문장 예시

```text
안녕하세요. 천라쿵푸마라탕 경희대점입니다.
저희 매장은 신선한 재료로 매일 마라탕을 준비하고 있습니다.
마라탕과 꿔바로우 조합을 많이 찾아주시고,
식사 후에는 무료로 제공되는 슬러시도 즐기실 수 있습니다.
편하게 오셔서 따뜻한 한 끼 드시고 가세요.
```

## 주의

- 반드시 사장님 본인 목소리이거나 명확한 사용 동의를 받은 음성만 사용한다.
- GPT-SoVITS 서버가 꺼져 있거나 경로/샘플 대사가 맞지 않으면 쇼츠몽은 기본 TTS로 fallback한다.
- `result.json`의 `owner_voice.provider_used`가 `owner_voice_gpt_sovits_rest`이면 GPT-SoVITS가 실제로 사용된 것이다.
