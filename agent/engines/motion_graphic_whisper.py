"""음성 인식 실행기 — motion_graphic_speech 가 별도 프로세스로 돌린다 (에이전트에 큰 패키지를 올리지 않으려고).

python motion_graphic_whisper.py <음성.wav> <모델 폴더> <결과.json> <패키지 폴더>
진행률은 표준 출력에 JSON 한 줄씩. 결과: {"language", "device", "words": [[시작초, 끝초, "단어"], …]}
"""
import json
import subprocess
import sys


def say(**kw) -> None:
    print(json.dumps(kw, ensure_ascii=False), flush=True)


def has_nvidia() -> bool:
    try:
        return subprocess.run(["nvidia-smi", "-L"], capture_output=True, timeout=5, check=False,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def run(wav: str, model_dir: str, device: str) -> dict:
    from faster_whisper import WhisperModel

    model = WhisperModel(model_dir, device=device, compute_type="float16" if device == "cuda" else "int8")
    segments, info = model.transcribe(wav, beam_size=5, vad_filter=True, word_timestamps=True, temperature=0.0,
                                      condition_on_previous_text=False, no_speech_threshold=0.6)
    words: list[list] = []
    for seg in segments:  # 여기서 실제로 인식한다
        for w in seg.words or []:
            text = w.word
            if words and text and not text[0].isspace():  # 한 단어가 나뉘어 나온 조각
                words[-1][1] = round(float(w.end), 3)
                words[-1][2] += text
            elif text.strip():
                words.append([round(float(w.start), 3), round(float(w.end), 3), text.strip()])
        if info.duration:
            say(progress=min(1.0, float(seg.end) / float(info.duration)))
    return {"language": info.language, "device": device, "words": words}


def main() -> int:
    wav, model_dir, out, site = sys.argv[1:5]
    sys.path.insert(0, site)
    result = None
    if has_nvidia():
        try:
            result = run(wav, model_dir, "cuda")
        except Exception as exc:  # noqa: BLE001 — GPU 실행 파일이 없거나 메모리가 모자라면 CPU 로
            say(note=f"GPU 로 하지 못해 CPU 로 합니다: {str(exc)[:160]}")
    result = result or run(wav, model_dir, "cpu")
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False)
    say(done=len(result["words"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
