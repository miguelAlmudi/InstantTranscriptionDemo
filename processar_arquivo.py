from __future__ import annotations

import json
import os
import re
import sys
import threading
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import numpy as np
from faster_whisper.audio import decode_audio

from transcricao import (
    WHISPER_RATE,
    Word,
    Utterance,
    cfg_bool,
    clean_text,
    diarize_audio,
    group_words,
    load_config,
    load_diarizer,
    load_whisper,
    merge_adjacent,
    normalize_remote_speakers,
)


BASE_DIR = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parent
)
OUT_DIR = BASE_DIR / "transcricoes"
SUPPORTED_EXTENSIONS = (
    ".wav", ".mp3", ".m4a", ".flac", ".ogg", ".opus",
    ".aac", ".wma", ".aiff", ".aif", ".mp4", ".webm", ".mkv",
)


def select_file() -> Path | None:
    """Abre o seletor nativo. Se Tk nao estiver disponivel, usa entrada textual."""
    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        try:
            root.attributes("-topmost", True)
        except Exception:
            pass

        filename = filedialog.askopenfilename(
            parent=root,
            title="Selecione o arquivo de audio para transcrever",
            filetypes=[
                ("Arquivos de audio", "*.wav *.mp3 *.m4a *.flac *.ogg *.opus *.aac *.wma *.aiff *.aif"),
                ("Audio/video compativel", "*.mp4 *.webm *.mkv"),
                ("Todos os arquivos", "*.*"),
            ],
        )
        root.destroy()
        if not filename:
            return None
        return Path(filename)
    except Exception as exc:
        print(f"[AVISO] Nao foi possivel abrir o seletor grafico: {exc}")
        raw = input("Cole o caminho completo do arquivo de audio e pressione ENTER: ").strip().strip('"')
        return Path(raw) if raw else None


def choose_input_file(argv: list[str]) -> Path | None:
    if len(argv) > 1:
        raw = " ".join(argv[1:]).strip().strip('"')
        return Path(raw) if raw else None
    return select_file()


def safe_stem(path: Path) -> str:
    stem = path.stem.strip() or "audio"
    stem = re.sub(r"[<>:\\|?*\x00-\x1F]", "_", stem)
    stem = re.sub(r"\s+", "_", stem)
    stem = re.sub(r"_+", "_", stem).strip("._ ")
    return (stem or "audio")[:80]


def format_relative(seconds: float) -> str:
    total_ms = max(0, int(round(float(seconds) * 1000.0)))
    total_s, ms = divmod(total_ms, 1000)
    hours, rem = divmod(total_s, 3600)
    minutes, secs = divmod(rem, 60)
    if ms:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}.{ms:03d}"
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def transcribe_words_file(
    model,
    audio: np.ndarray,
    cfg,
    progress_callback=None,
    cancel_event: threading.Event | None = None,
) -> list[Word]:
    if audio.size == 0:
        return []

    language = cfg.get("idioma", "pt").strip().lower()
    if language in {"", "auto", "automatico", "automático"}:
        language = None

    duration = audio.size / WHISPER_RATE
    segments, info = model.transcribe(
        audio.astype(np.float32, copy=False),
        language=language,
        beam_size=1,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 350},
        word_timestamps=True,
        condition_on_previous_text=False,
    )

    words: list[Word] = []
    next_progress = 5
    print("Transcrevendo arquivo...", flush=True)

    for seg in segments:
        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError("Processamento cancelado pelo usuario.")
        seg_words = getattr(seg, "words", None)
        if seg_words:
            for w in seg_words:
                text = clean_text(getattr(w, "word", ""))
                if text:
                    words.append(Word(float(w.start), float(w.end), text))
        else:
            text = clean_text(getattr(seg, "text", ""))
            if text:
                words.append(Word(float(seg.start), float(seg.end), text))

        if duration > 0:
            pct = min(100, int((float(seg.end) / duration) * 100))
            if pct >= next_progress:
                print(f"  Whisper: {pct}%", flush=True)
                if progress_callback is not None:
                    progress_callback(pct)
                next_progress = ((pct // 5) + 1) * 5

    if next_progress <= 100:
        print("  Whisper: 100%", flush=True)
        if progress_callback is not None:
            progress_callback(100)

    detected = getattr(info, "language", None)
    probability = getattr(info, "language_probability", None)
    if detected:
        if isinstance(probability, (int, float)):
            print(f"Idioma usado/detectado: {detected} ({probability:.1%})")
        else:
            print(f"Idioma usado/detectado: {detected}")

    return words


def write_outputs(
    input_path: Path,
    utterances: list[Utterance],
    duration: float,
    whisper_device: str,
    diar_device: str,
    diar_enabled: bool,
) -> tuple[Path, Path]:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    tag = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    base = f"arquivo_{safe_stem(input_path)}_{tag}"
    txt_path = OUT_DIR / f"{base}_TRANSCRICAO.txt"
    json_path = OUT_DIR / f"{base}_TRANSCRICAO.json"

    with txt_path.open("w", encoding="utf-8") as f:
        f.write("TRANSCRICAO DE ARQUIVO COM DIARIZACAO\n")
        f.write(f"Arquivo: {input_path}\n")
        f.write(f"Duracao: {format_relative(duration)}\n")
        f.write(f"Whisper: {whisper_device}\n")
        f.write(f"Diarizacao: {diar_device}\n")
        if not diar_enabled:
            f.write("Observacao: diarizacao indisponivel/desativada; falas nao foram separadas por locutor.\n")
        f.write("\n")
        for utt in utterances:
            f.write(f"[{format_relative(utt.start)}] {utt.speaker}: {utt.text.strip()}\n")

    payload = {
        "arquivo": str(input_path),
        "duracao_segundos": duration,
        "whisper": whisper_device,
        "diarizacao": diar_device,
        "falas": [asdict(u) for u in utterances],
    }
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return txt_path, json_path


def main() -> int:
    print("=" * 70)
    print(" PROCESSAR ARQUIVO DE AUDIO - TRANSCRICAO + DIARIZACAO")
    print("=" * 70)
    print("O modo de transcricao ao vivo permanece separado em iniciar.bat.\n")

    if sys.version_info < (3, 10):
        print("ERRO: este projeto requer Python 3.10 ou superior.")
        return 1

    cfg = load_config()
    if cfg_bool(cfg, "desativar_telemetria_pyannote", True):
        os.environ["PYANNOTE_METRICS_ENABLED"] = "0"

    input_path = choose_input_file(sys.argv)
    if input_path is None:
        print("Nenhum arquivo selecionado. Operacao cancelada.")
        return 0

    input_path = input_path.expanduser().resolve()
    if not input_path.exists() or not input_path.is_file():
        print(f"ERRO: arquivo nao encontrado:\n{input_path}")
        return 2

    print(f"Arquivo selecionado:\n  {input_path}")
    if input_path.suffix.lower() not in SUPPORTED_EXTENSIONS:
        print("[AVISO] Extensao nao esta na lista principal, mas o PyAV ainda tentara decodificar.")

    print("\nCarregando Faster-Whisper...")
    model, whisper_device = load_whisper(cfg)

    print("Carregando diarizacao...")
    diarizer, diar_device = load_diarizer(cfg, whisper_device)
    diar_enabled = diarizer is not None and cfg_bool(cfg, "diarizacao_final", True)
    print(f"Whisper: {whisper_device} | Diarizacao: {diar_device}")

    print("\nDecodificando e convertendo para mono 16 kHz...")
    try:
        audio = decode_audio(str(input_path), sampling_rate=WHISPER_RATE)
        audio = np.asarray(audio, dtype=np.float32)
    except Exception as exc:
        print("\nERRO: nao foi possivel decodificar o arquivo.")
        print(exc)
        print("\nTente converter o arquivo para WAV, MP3, M4A ou FLAC e processe novamente.")
        return 3

    if audio.ndim > 1:
        # decode_audio normalmente ja retorna mono, mas mantemos um fallback defensivo.
        audio = np.mean(audio, axis=0 if audio.shape[0] <= 8 else 1).astype(np.float32)
    audio = audio.reshape(-1).astype(np.float32, copy=False)

    duration = audio.size / WHISPER_RATE
    if audio.size == 0:
        print("ERRO: o arquivo nao possui audio decodificavel.")
        return 4

    print(f"Audio carregado: {format_relative(duration)}")
    print(f"Memoria aproximada do PCM: {audio.nbytes / (1024 * 1024):.1f} MB")

    diar = []
    if diar_enabled:
        print("\nDiarizando locutores no arquivo completo...")
        try:
            diar = diarize_audio(diarizer, audio, cfg)
            print(f"Diarizacao concluida: {len(diar)} segmento(s).")
        except Exception as exc:
            print(f"[AVISO] A diarizacao falhou: {exc}")
            print("A transcricao continuara sem separar os locutores.")
            diar = []
            diar_enabled = False

    print()
    words = transcribe_words_file(model, audio, cfg)
    if not words:
        print("Nenhuma fala foi reconhecida no arquivo.")
        return 5

    utterances = group_words(words, "system", diar=diar)
    utterances = normalize_remote_speakers(utterances, cfg.get("nome_usuario", "VOCE"))
    utterances = merge_adjacent(utterances)

    txt_path, json_path = write_outputs(
        input_path,
        utterances,
        duration,
        whisper_device,
        diar_device,
        diar_enabled,
    )

    print("\n" + "=" * 70)
    print(" PROCESSAMENTO CONCLUIDO")
    print("=" * 70)
    print(f"TXT:\n  {txt_path}")
    print(f"JSON:\n  {json_path}")
    print("\nO arquivo de audio original nao foi modificado.")

    # No Windows, abre o TXT automaticamente para facilitar copiar a transcricao.
    try:
        if os.name == "nt":
            os.startfile(txt_path)  # type: ignore[attr-defined]
    except Exception:
        pass

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
