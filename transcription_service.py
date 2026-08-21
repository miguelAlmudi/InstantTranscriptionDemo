"""Camada de servico usada pela interface grafica.

Os scripts de linha de comando continuam funcionando. Esta camada apenas
orquestra as mesmas funcoes em threads de trabalho e envia eventos para a UI.
"""

from __future__ import annotations

import os
import queue
import shutil
import sys
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

import numpy as np
from faster_whisper.audio import decode_audio

from processar_arquivo import (
    SUPPORTED_EXTENSIONS,
    format_relative,
    transcribe_words_file,
    write_outputs,
)
from transcricao import (
    WHISPER_RATE,
    CaptureThread,
    LiveProcessor,
    PCMStore,
    TranscriptWriter,
    cfg_bool,
    cfg_float,
    cfg_int,
    diarize_audio,
    get_devices,
    group_words,
    load_config,
    load_diarizer,
    load_whisper,
    merge_adjacent,
    normalize_remote_speakers,
    build_final_transcript,
)


LogCallback = Callable[[str], None]
ProgressCallback = Callable[[int], None]
LiveCallback = Callable[[str], None]


@dataclass(frozen=True)
class LiveResult:
    live_path: Path
    final_path: Path | None
    json_path: Path | None


@dataclass(frozen=True)
class FileResult:
    txt_path: Path
    json_path: Path
    duration: float


def _emit(callback: LogCallback | None, message: str) -> None:
    if callback is not None:
        callback(message)


def _check_runtime() -> None:
    if sys.version_info[:2] != (3, 11):
        raise RuntimeError(
            "Este programa requer Python 3.11. "
            "A captura WASAPI/SoundCard nao e compativel com Python 3.13."
        )


def _configure_environment(cfg) -> None:
    if cfg_bool(cfg, "desativar_telemetria_pyannote", True):
        os.environ["PYANNOTE_METRICS_ENABLED"] = "0"


def run_live_session(
    stop_event: threading.Event,
    on_log: LogCallback | None = None,
    on_live: LiveCallback | None = None,
) -> LiveResult:
    """Executa uma sessao ao vivo ate ``stop_event`` ser acionado."""

    _check_runtime()
    cfg = load_config()
    _configure_environment(cfg)

    if shutil.which("ffmpeg") is None:
        _emit(on_log, "Aviso: FFmpeg nao foi encontrado no PATH; a diarizacao pode falhar.")

    started_at = datetime.now()
    writer = TranscriptWriter(started_at, on_live=lambda _utt, line: _emit(on_live, line))
    _emit(on_log, "Carregando o modelo de transcricao...")
    model, model_device = load_whisper(cfg)
    if stop_event.is_set():
        return LiveResult(writer.live_path, None, None)

    _emit(on_log, "Carregando a diarizacao de locutores...")
    diarizer, diar_device = load_diarizer(cfg, model_device)
    _emit(on_log, f"Whisper: {model_device} | Diarizacao: {diar_device}")
    if stop_event.is_set():
        return LiveResult(writer.live_path, None, None)

    speaker, loopback, mic = get_devices(cfg)
    _emit(on_log, f"Saida: {speaker.name}")
    _emit(on_log, f"Loopback: {loopback.name}")
    _emit(on_log, f"Microfone: {mic.name if mic is not None else 'desativado'}")

    capture_rate = cfg_int(cfg, "taxa_captura", 48000)
    chunk_seconds = max(2.0, cfg_float(cfg, "chunk_segundos", 8.0))
    max_hours = max(0.25, cfg_float(cfg, "max_horas_ram", 6.0))
    max_seconds = max_hours * 3600.0
    generate_final = cfg_bool(cfg, "gerar_revisao_final", True)

    live_queue: queue.Queue = queue.Queue(maxsize=24)
    start_monotonic = time.monotonic()
    system_store = PCMStore(max_seconds)
    mic_store = PCMStore(max_seconds) if mic is not None else None

    live_processor = LiveProcessor(live_queue, stop_event, model, diarizer, cfg, writer)
    capture_threads = [
        CaptureThread(
            "system", loopback, capture_rate, chunk_seconds, start_monotonic,
            stop_event, live_queue, system_store,
        )
    ]
    if mic is not None and mic_store is not None:
        capture_threads.append(
            CaptureThread(
                "mic", mic, capture_rate, chunk_seconds, start_monotonic,
                stop_event, live_queue, mic_store,
            )
        )

    live_processor.start()
    for thread in capture_threads:
        thread.start()

    _emit(on_log, "Transcricao iniciada. O audio ja esta sendo ouvido.")
    _emit(on_log, f"Arquivo ao vivo: {writer.live_path}")

    failure: Exception | None = None
    try:
        while not stop_event.wait(0.25):
            for thread in capture_threads:
                if thread.error is not None:
                    raise RuntimeError(f"Falha na captura {thread.source}: {thread.error}")
    except Exception as exc:
        failure = exc
    finally:
        stop_event.set()
        _emit(on_log, "Encerrando a captura e esvaziando os ultimos blocos...")
        for thread in capture_threads:
            thread.join(timeout=5.0)

        try:
            live_queue.put(None, timeout=0.5)
        except queue.Full:
            try:
                live_queue.get_nowait()
                live_queue.task_done()
            except queue.Empty:
                pass
            live_queue.put(None)
        live_processor.join()

    if failure is not None:
        raise failure

    _emit(
        on_log,
        f"Audio em RAM: sistema={system_store.memory_mb:.1f} MB"
        + (f", microfone={mic_store.memory_mb:.1f} MB" if mic_store else ""),
    )

    final_path: Path | None = None
    json_path: Path | None = None
    if generate_final:
        _emit(on_log, "Gerando a revisao final com todo o audio mantido na RAM...")
        try:
            build_final_transcript(model, diarizer, cfg, system_store, mic_store, writer)
            final_path = writer.final_path
            json_path = writer.json_path
            _emit(on_log, f"Transcricao final pronta: {final_path.name}")
        except Exception as exc:
            _emit(on_log, f"Nao foi possivel gerar a revisao final: {exc}")
            _emit(on_log, "O arquivo da transcricao ao vivo foi preservado.")
    else:
        _emit(on_log, "Transcricao ao vivo salva.")

    return LiveResult(writer.live_path, final_path, json_path)


def process_audio_file(
    input_path: Path,
    cancel_event: threading.Event,
    on_log: LogCallback | None = None,
    on_progress: ProgressCallback | None = None,
) -> FileResult:
    """Transcreve e diariza um arquivo usando o mesmo motor do script original."""

    _check_runtime()
    if on_progress is not None:
        on_progress(1)
    cfg = load_config()
    _configure_environment(cfg)
    path = Path(input_path).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Arquivo nao encontrado: {path}")
    if path.suffix.lower() not in SUPPORTED_EXTENSIONS:
        _emit(on_log, "A extensao nao e comum, mas o decodificador tentara abri-la.")

    _emit(on_log, "Carregando o modelo de transcricao...")
    model, whisper_device = load_whisper(cfg)
    if on_progress is not None:
        on_progress(8)
    if cancel_event.is_set():
        raise InterruptedError("Processamento cancelado.")

    _emit(on_log, "Carregando a diarizacao de locutores...")
    diarizer, diar_device = load_diarizer(cfg, whisper_device)
    if on_progress is not None:
        on_progress(15)
    diar_enabled = diarizer is not None and cfg_bool(cfg, "diarizacao_final", True)
    _emit(on_log, f"Whisper: {whisper_device} | Diarizacao: {diar_device}")
    if cancel_event.is_set():
        raise InterruptedError("Processamento cancelado.")

    _emit(on_log, "Decodificando e convertendo o arquivo para mono 16 kHz...")
    try:
        audio = decode_audio(str(path), sampling_rate=WHISPER_RATE)
        audio = np.asarray(audio, dtype=np.float32)
    except Exception as exc:
        raise RuntimeError(
            "Nao foi possivel decodificar o arquivo. Tente WAV, MP3, M4A ou FLAC."
        ) from exc

    if audio.ndim > 1:
        audio = np.mean(audio, axis=0 if audio.shape[0] <= 8 else 1).astype(np.float32)
    audio = audio.reshape(-1).astype(np.float32, copy=False)
    if audio.size == 0:
        raise RuntimeError("O arquivo nao possui audio decodificavel.")

    duration = audio.size / WHISPER_RATE
    if on_progress is not None:
        on_progress(25)
    _emit(on_log, f"Audio carregado: {format_relative(duration)} ({audio.nbytes / (1024 * 1024):.1f} MB em RAM)")
    if cancel_event.is_set():
        raise InterruptedError("Processamento cancelado.")

    diar = []
    if diar_enabled:
        _emit(on_log, "Diarizando os locutores no arquivo completo...")
        try:
            diar = diarize_audio(diarizer, audio, cfg)
            if on_progress is not None:
                on_progress(40)
            _emit(on_log, f"Diarizacao concluida: {len(diar)} segmentos.")
        except Exception as exc:
            _emit(on_log, f"A diarizacao falhou ({exc}). A transcricao continuara sem locutores.")
            diar_enabled = False
            diar = []

    if on_progress is not None:
        on_progress(40)

    if cancel_event.is_set():
        raise InterruptedError("Processamento cancelado.")
    _emit(on_log, "Transcrevendo o arquivo...")
    words = transcribe_words_file(
        model,
        audio,
        cfg,
        progress_callback=(
            (lambda pct: on_progress(40 + int(pct * 0.58)))
            if on_progress is not None
            else None
        ),
        cancel_event=cancel_event,
    )
    if not words:
        raise RuntimeError("Nenhuma fala foi reconhecida no arquivo.")

    utterances = group_words(words, "system", diar=diar)
    utterances = normalize_remote_speakers(utterances, cfg.get("nome_usuario", "VOCE"))
    utterances = merge_adjacent(utterances)
    txt_path, json_path = write_outputs(
        path,
        utterances,
        duration,
        whisper_device,
        diar_device,
        diar_enabled,
    )
    if on_progress is not None:
        on_progress(100)
    _emit(on_log, f"Processamento concluido: {txt_path.name}")
    return FileResult(txt_path, json_path, duration)
