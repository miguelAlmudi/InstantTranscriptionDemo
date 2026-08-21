from __future__ import annotations

import configparser
import json
import os
import queue
import re
import shutil
import sys
import threading
import time
from contextlib import ExitStack
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Iterable

import numpy as np
import soundcard as sc
import torch
from faster_whisper import WhisperModel
from huggingface_hub import get_token
from pyannote.audio import Pipeline
from scipy.signal import resample_poly


BASE_DIR = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parent
)
CONFIG_PATH = BASE_DIR / "config.ini"
OUT_DIR = BASE_DIR / "transcricoes"
WHISPER_RATE = 16000

# O backend WASAPI do SoundCard pode corromper o heap do processo quando dois
# IAudioClient sao inicializados ao mesmo tempo em threads diferentes. Nesse
# caso o Windows encerra o Python (0xc0000374), sem permitir que a UI mostre uma
# excecao. A captura continua paralela; apenas a abertura dos dispositivos e
# serializada.
_AUDIO_DEVICE_INIT_LOCK = threading.Lock()


@dataclass
class LiveChunk:
    source: str
    start: float
    audio: np.ndarray


@dataclass
class Word:
    start: float
    end: float
    text: str


@dataclass
class DiarSegment:
    start: float
    end: float
    speaker: str


@dataclass
class Utterance:
    start: float
    end: float
    speaker: str
    text: str
    source: str


class PCMStore:
    """Mantem audio PCM 16-bit apenas em RAM para a revisao final."""

    def __init__(self, max_seconds: float):
        self.max_samples = int(max_seconds * WHISPER_RATE)
        self._chunks: list[np.ndarray] = []
        self._samples = 0
        self.start_offset: float | None = None
        self.truncated = False
        self.lock = threading.Lock()

    def append(self, audio: np.ndarray, start_offset: float) -> None:
        if audio.size == 0:
            return
        pcm = np.clip(audio, -1.0, 1.0)
        pcm = (pcm * 32767.0).astype(np.int16)
        with self.lock:
            if self.start_offset is None:
                self.start_offset = start_offset
            room = self.max_samples - self._samples
            if room <= 0:
                self.truncated = True
                return
            if pcm.size > room:
                pcm = pcm[:room]
                self.truncated = True
            self._chunks.append(pcm)
            self._samples += pcm.size

    def as_float32(self) -> np.ndarray:
        with self.lock:
            if not self._chunks:
                return np.empty(0, dtype=np.float32)
            pcm = np.concatenate(self._chunks)
        return pcm.astype(np.float32) / 32768.0

    @property
    def duration(self) -> float:
        with self.lock:
            return self._samples / WHISPER_RATE

    @property
    def memory_mb(self) -> float:
        with self.lock:
            return self._samples * 2 / (1024 * 1024)


class TranscriptWriter:
    def __init__(
        self,
        started_at: datetime,
        on_live: Callable[[Utterance, str], None] | None = None,
    ):
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        tag = started_at.strftime("%Y-%m-%d_%H-%M-%S")
        self.live_path = OUT_DIR / f"reuniao_{tag}_AO_VIVO.txt"
        self.final_path = OUT_DIR / f"reuniao_{tag}_FINAL.txt"
        self.json_path = OUT_DIR / f"reuniao_{tag}_FINAL.json"
        self.started_at = started_at
        self.on_live = on_live
        self.lock = threading.Lock()
        with self.live_path.open("w", encoding="utf-8") as f:
            f.write("TRANSCRICAO AO VIVO - ROTULOS DE LOCUTOR PODEM SER PROVISORIOS\n")
            f.write(f"Inicio: {started_at.strftime('%d/%m/%Y %H:%M:%S')}\n\n")

    def time_label(self, seconds: float) -> str:
        stamp = self.started_at + timedelta(seconds=max(0.0, seconds))
        return stamp.strftime("%H:%M:%S")

    def live(self, utt: Utterance) -> None:
        line = f"[{self.time_label(utt.start)}] {utt.speaker}: {utt.text.strip()}"
        with self.lock:
            print(line, flush=True)
            with self.live_path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
                f.flush()
        if self.on_live is not None:
            try:
                self.on_live(utt, line)
            except Exception:
                # A apresentacao nunca deve interromper a captura/transcricao.
                pass

    def write_final(self, utterances: list[Utterance], notes: list[str]) -> None:
        with self.final_path.open("w", encoding="utf-8") as f:
            f.write("TRANSCRICAO FINAL COM DIARIZACAO\n")
            f.write(f"Inicio: {self.started_at.strftime('%d/%m/%Y %H:%M:%S')}\n")
            f.write("Audio: processado em RAM; nenhum WAV/MP3 e criado por este programa.\n")
            for note in notes:
                f.write(f"Observacao: {note}\n")
            f.write("\n")
            for utt in utterances:
                f.write(f"[{self.time_label(utt.start)}] {utt.speaker}: {utt.text.strip()}\n")

        payload = {
            "inicio": self.started_at.isoformat(),
            "observacoes": notes,
            "falas": [asdict(u) for u in utterances],
        }
        self.json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def cfg_bool(cfg: configparser.SectionProxy, key: str, default: bool) -> bool:
    try:
        return cfg.getboolean(key)
    except Exception:
        return default


def cfg_int(cfg: configparser.SectionProxy, key: str, default: int) -> int:
    try:
        return cfg.getint(key)
    except Exception:
        return default


def cfg_float(cfg: configparser.SectionProxy, key: str, default: float) -> float:
    try:
        return cfg.getfloat(key)
    except Exception:
        return default


def load_config() -> configparser.SectionProxy:
    parser = configparser.ConfigParser()
    if not CONFIG_PATH.exists():
        raise FileNotFoundError(f"Arquivo nao encontrado: {CONFIG_PATH}")
    parser.read(CONFIG_PATH, encoding="utf-8")
    if "transcricao" not in parser:
        raise RuntimeError("config.ini nao possui a secao [transcricao].")
    return parser["transcricao"]


def clean_text(text: str) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text


def rms(audio: np.ndarray) -> float:
    if audio.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(np.square(audio, dtype=np.float64))))


def resample_mono(data: np.ndarray, capture_rate: int) -> np.ndarray:
    if data.ndim > 1:
        data = np.mean(data, axis=1)
    data = np.asarray(data, dtype=np.float32)
    if capture_rate == WHISPER_RATE:
        return data
    # 48 kHz -> 16 kHz vira uma razao inteira 1/3, mas funciona para outras taxas tambem.
    from math import gcd
    g = gcd(capture_rate, WHISPER_RATE)
    up = WHISPER_RATE // g
    down = capture_rate // g
    return resample_poly(data, up, down).astype(np.float32, copy=False)


def choose_named(items: Iterable, requested: str, kind: str):
    items = list(items)
    requested = requested.strip()
    if not items:
        raise RuntimeError(f"Nenhum {kind} encontrado.")
    exact = [d for d in items if d.name.lower() == requested.lower()]
    if exact:
        return exact[0]
    partial = [d for d in items if requested.lower() in d.name.lower()]
    if len(partial) == 1:
        return partial[0]
    if len(partial) > 1:
        names = "\n  - ".join(d.name for d in partial)
        raise RuntimeError(f"Nome ambiguo para {kind}: {requested}\n  - {names}")
    raise RuntimeError(f"Nao encontrei {kind} contendo: {requested}")


def get_devices(cfg: configparser.SectionProxy):
    speaker_req = cfg.get("dispositivo_saida", "default").strip()
    if speaker_req.lower() == "default":
        speaker = sc.default_speaker()
    else:
        speaker = choose_named(sc.all_speakers(), speaker_req, "dispositivo de saida")

    # No Windows, SoundCard expoe o WASAPI loopback como um microfone virtual.
    try:
        loopback = sc.get_microphone(id=str(speaker.name), include_loopback=True)
    except Exception:
        all_mics = sc.all_microphones(include_loopback=True)
        candidates = [m for m in all_mics if m.isloopback and speaker.name.lower() in m.name.lower()]
        if not candidates:
            candidates = [m for m in all_mics if getattr(m, "isloopback", False)]
        if not candidates:
            raise RuntimeError("Nao foi possivel encontrar o WASAPI loopback da saida de audio.")
        loopback = candidates[0]

    mic = None
    if cfg_bool(cfg, "capturar_microfone", True):
        mic_req = cfg.get("microfone", "default").strip()
        if mic_req.lower() == "default":
            mic = sc.default_microphone()
        else:
            mic = choose_named(sc.all_microphones(include_loopback=False), mic_req, "microfone")

    return speaker, loopback, mic


class CaptureThread(threading.Thread):
    def __init__(
        self,
        source: str,
        device,
        capture_rate: int,
        chunk_seconds: float,
        start_monotonic: float,
        stop_event: threading.Event,
        live_queue: queue.Queue,
        store: PCMStore,
    ):
        super().__init__(name=f"capture-{source}", daemon=True)
        self.source = source
        self.device = device
        self.capture_rate = capture_rate
        self.chunk_seconds = chunk_seconds
        self.start_monotonic = start_monotonic
        self.stop_event = stop_event
        self.live_queue = live_queue
        self.store = store
        self.error: Exception | None = None
        self.dropped_live_chunks = 0

    def enqueue_live(self, chunk: LiveChunk) -> None:
        try:
            self.live_queue.put(chunk, timeout=0.05)
        except queue.Full:
            self.dropped_live_chunks += 1
            if self.dropped_live_chunks == 1 or self.dropped_live_chunks % 10 == 0:
                print(
                    f"[AVISO] Transcricao ao vivo esta atrasada; "
                    f"{self.dropped_live_chunks} bloco(s) foram ignorados no modo ao vivo. "
                    f"O audio em RAM continua preservado para a revisao final.",
                    flush=True,
                )

    def run(self) -> None:
        read_seconds = 0.25
        read_frames = max(256, int(self.capture_rate * read_seconds))
        target = max(1, int(WHISPER_RATE * self.chunk_seconds))
        parts: list[np.ndarray] = []
        part_samples = 0
        chunk_start: float | None = None

        try:
            with ExitStack() as recorder_stack:
                with _AUDIO_DEVICE_INIT_LOCK:
                    recorder = recorder_stack.enter_context(
                        self.device.recorder(samplerate=self.capture_rate, blocksize=8192)
                    )
                while not self.stop_event.is_set():
                    block_offset = time.monotonic() - self.start_monotonic
                    data = recorder.record(numframes=read_frames)
                    if data is None or len(data) == 0:
                        continue
                    audio = resample_mono(data, self.capture_rate)
                    if audio.size == 0:
                        continue

                    self.store.append(audio, block_offset)
                    if chunk_start is None:
                        chunk_start = block_offset
                    parts.append(audio)
                    part_samples += audio.size

                    if part_samples >= target:
                        chunk_audio = np.concatenate(parts).astype(np.float32, copy=False)
                        self.enqueue_live(LiveChunk(self.source, chunk_start, chunk_audio))
                        parts = []
                        part_samples = 0
                        chunk_start = None

                if parts and chunk_start is not None:
                    chunk_audio = np.concatenate(parts).astype(np.float32, copy=False)
                    self.enqueue_live(LiveChunk(self.source, chunk_start, chunk_audio))

        except Exception as exc:
            self.error = exc
            self.stop_event.set()


def load_whisper(cfg: configparser.SectionProxy):
    model_name = cfg.get("modelo_whisper", "small").strip()
    requested = cfg.get("dispositivo", "auto").strip().lower()
    can_cuda = torch.cuda.is_available()
    want_cuda = requested == "cuda" or (requested == "auto" and can_cuda)

    if want_cuda:
        try:
            print(f"Carregando Faster-Whisper '{model_name}' na GPU...", flush=True)
            return WhisperModel(model_name, device="cuda", compute_type="float16"), "cuda"
        except Exception as exc:
            print(f"[AVISO] Whisper nao iniciou na GPU: {exc}")
            print("Tentando CPU (int8)...")

    print(f"Carregando Faster-Whisper '{model_name}' na CPU...", flush=True)
    return WhisperModel(model_name, device="cpu", compute_type="int8"), "cpu"


def load_diarizer(cfg: configparser.SectionProxy, prefer_device: str):
    enabled = cfg_bool(cfg, "diarizacao_ao_vivo", True) or cfg_bool(cfg, "diarizacao_final", True)
    if not enabled:
        return None, "desativada"

    token = get_token()
    if not token:
        print("\n[AVISO] Nenhum token Hugging Face foi encontrado.")
        print("Execute configurar_token.bat para ativar a diarizacao.")
        return None, "sem-token"

    try:
        print("Carregando pyannote speaker-diarization-community-1...", flush=True)
        pipeline = Pipeline.from_pretrained(
            "pyannote/speaker-diarization-community-1",
            token=token,
        )
    except Exception as exc:
        print("\n[AVISO] Nao foi possivel carregar a diarizacao:")
        print(exc)
        print("Verifique se voce aceitou os termos do modelo no Hugging Face.")
        return None, "erro"

    if prefer_device == "cuda" and torch.cuda.is_available():
        try:
            pipeline.to(torch.device("cuda"))
            return pipeline, "cuda"
        except Exception as exc:
            print(f"[AVISO] pyannote nao foi para a GPU: {exc}")

    return pipeline, "cpu"


def transcribe_words(model: WhisperModel, audio: np.ndarray, cfg: configparser.SectionProxy) -> list[Word]:
    if audio.size == 0:
        return []
    language = cfg.get("idioma", "pt").strip().lower()
    if language in {"", "auto", "automatico", "automático"}:
        language = None

    segments, _ = model.transcribe(
        audio.astype(np.float32, copy=False),
        language=language,
        beam_size=1,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 350},
        word_timestamps=True,
        condition_on_previous_text=False,
    )

    words: list[Word] = []
    for seg in segments:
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
    return words


def extract_diar_segments(output) -> list[DiarSegment]:
    annotation = getattr(output, "exclusive_speaker_diarization", None)
    if annotation is None:
        annotation = getattr(output, "speaker_diarization", None)
    if annotation is None:
        annotation = output

    result: list[DiarSegment] = []

    if hasattr(annotation, "itertracks"):
        for turn, _, speaker in annotation.itertracks(yield_label=True):
            result.append(DiarSegment(float(turn.start), float(turn.end), str(speaker)))
        return result

    # Compatibilidade com a API atual que permite: for turn, speaker in output.speaker_diarization
    try:
        for item in annotation:
            if isinstance(item, tuple) and len(item) >= 2:
                turn, speaker = item[0], item[-1]
                result.append(DiarSegment(float(turn.start), float(turn.end), str(speaker)))
    except TypeError:
        pass
    return result


def diarize_audio(pipeline, audio: np.ndarray, cfg: configparser.SectionProxy) -> list[DiarSegment]:
    if pipeline is None or audio.size == 0:
        return []
    waveform = torch.from_numpy(audio.astype(np.float32, copy=False)).unsqueeze(0)
    kwargs = {}
    num = cfg_int(cfg, "num_speakers", 0)
    min_s = cfg_int(cfg, "min_speakers", 0)
    max_s = cfg_int(cfg, "max_speakers", 0)
    if num > 0:
        kwargs["num_speakers"] = num
    else:
        if min_s > 0:
            kwargs["min_speakers"] = min_s
        if max_s > 0:
            kwargs["max_speakers"] = max_s

    output = pipeline({"waveform": waveform, "sample_rate": WHISPER_RATE}, **kwargs)
    return extract_diar_segments(output)


def speaker_for_word(word: Word, diar: list[DiarSegment]) -> str:
    if not diar:
        return "AUDIO DO SISTEMA"
    mid = (word.start + word.end) / 2.0
    containing = [d for d in diar if d.start <= mid <= d.end]
    if containing:
        return containing[0].speaker

    best = None
    best_overlap = 0.0
    for d in diar:
        overlap = max(0.0, min(word.end, d.end) - max(word.start, d.start))
        if overlap > best_overlap:
            best_overlap = overlap
            best = d
    if best is not None:
        return best.speaker

    nearest = min(diar, key=lambda d: min(abs(mid - d.start), abs(mid - d.end)))
    return nearest.speaker


def group_words(
    words: list[Word],
    source: str,
    fixed_speaker: str | None = None,
    diar: list[DiarSegment] | None = None,
) -> list[Utterance]:
    if not words:
        return []
    diar = diar or []
    result: list[Utterance] = []

    for w in words:
        speaker = fixed_speaker or speaker_for_word(w, diar)
        if result and result[-1].speaker == speaker and (w.start - result[-1].end) <= 1.25:
            prev = result[-1]
            # Faster-Whisper pode retornar pontuacao/espacamento como parte da palavra.
            if w.text and w.text[0] in ",.!?;:%)]}":
                prev.text = prev.text.rstrip() + w.text
            else:
                prev.text = (prev.text.rstrip() + " " + w.text.lstrip()).strip()
            prev.end = w.end
        else:
            result.append(Utterance(w.start, w.end, speaker, w.text, source))
    return result


def offset_utterances(items: list[Utterance], offset: float) -> list[Utterance]:
    return [
        Utterance(u.start + offset, u.end + offset, u.speaker, u.text, u.source)
        for u in items
    ]


def normalize_remote_speakers(items: list[Utterance], user_name: str) -> list[Utterance]:
    mapping: dict[str, str] = {}
    next_id = 1
    output: list[Utterance] = []

    for u in sorted(items, key=lambda x: (x.start, x.end)):
        speaker = u.speaker
        if u.source == "mic":
            speaker = user_name
        elif speaker == "AUDIO DO SISTEMA":
            speaker = "AUDIO DO SISTEMA"
        else:
            if speaker not in mapping:
                mapping[speaker] = f"LOCUTOR {next_id}"
                next_id += 1
            speaker = mapping[speaker]
        output.append(Utterance(u.start, u.end, speaker, u.text, u.source))
    return output


def merge_adjacent(items: list[Utterance]) -> list[Utterance]:
    if not items:
        return []
    items = sorted(items, key=lambda x: (x.start, x.end))
    out: list[Utterance] = []
    for u in items:
        if (
            out
            and out[-1].speaker == u.speaker
            and out[-1].source == u.source
            and 0 <= (u.start - out[-1].end) <= 1.5
        ):
            out[-1].text = clean_text(out[-1].text + " " + u.text)
            out[-1].end = max(out[-1].end, u.end)
        else:
            out.append(Utterance(u.start, u.end, u.speaker, clean_text(u.text), u.source))
    return out


class LiveProcessor(threading.Thread):
    def __init__(
        self,
        live_queue: queue.Queue,
        stop_event: threading.Event,
        model: WhisperModel,
        diarizer,
        cfg: configparser.SectionProxy,
        writer: TranscriptWriter,
    ):
        super().__init__(name="live-processor", daemon=True)
        self.live_queue = live_queue
        self.stop_event = stop_event
        self.model = model
        self.diarizer = diarizer
        self.cfg = cfg
        self.writer = writer
        self.error: Exception | None = None
        self.user_name = cfg.get("nome_usuario", "VOCE").strip() or "VOCE"
        self.silence = cfg_float(cfg, "limiar_silencio", 0.0005)
        self.live_diar = cfg_bool(cfg, "diarizacao_ao_vivo", True)

    def run(self) -> None:
        while True:
            try:
                item = self.live_queue.get(timeout=0.25)
            except queue.Empty:
                if self.stop_event.is_set() and self.live_queue.empty():
                    break
                continue

            if item is None:
                break

            try:
                if rms(item.audio) < self.silence:
                    continue
                words = transcribe_words(self.model, item.audio, self.cfg)
                if not words:
                    continue

                if item.source == "mic":
                    utts = group_words(words, "mic", fixed_speaker=self.user_name)
                else:
                    diar = []
                    if self.live_diar and self.diarizer is not None:
                        diar = diarize_audio(self.diarizer, item.audio, self.cfg)
                    utts = group_words(words, "system", diar=diar)
                    # Labels ao vivo sao explicitamente provisorios.
                    live_map: dict[str, str] = {}
                    next_id = 1
                    for u in utts:
                        if u.speaker != "AUDIO DO SISTEMA":
                            if u.speaker not in live_map:
                                live_map[u.speaker] = f"LOCUTOR {next_id} (provisorio)"
                                next_id += 1
                            u.speaker = live_map[u.speaker]

                for u in offset_utterances(utts, item.start):
                    self.writer.live(u)

            except Exception as exc:
                self.error = exc
                print(f"[AVISO] Falha em um bloco ao vivo: {exc}", flush=True)
            finally:
                self.live_queue.task_done()


def build_final_transcript(
    model: WhisperModel,
    diarizer,
    cfg: configparser.SectionProxy,
    system_store: PCMStore,
    mic_store: PCMStore | None,
    writer: TranscriptWriter,
) -> None:
    notes: list[str] = []
    user_name = cfg.get("nome_usuario", "VOCE").strip() or "VOCE"
    final_diar = cfg_bool(cfg, "diarizacao_final", True)

    print("\n============================================================")
    print("GERANDO TRANSCRICAO FINAL A PARTIR DO AUDIO QUE FICOU NA RAM")
    print("============================================================")

    all_items: list[Utterance] = []

    system_audio = system_store.as_float32()
    if system_audio.size:
        print(f"Processando audio do sistema ({system_store.duration / 60:.1f} min)...", flush=True)
        system_diar: list[DiarSegment] = []
        if final_diar and diarizer is not None:
            print("Diarizando participantes remotos no audio completo...", flush=True)
            system_diar = diarize_audio(diarizer, system_audio, cfg)
        elif final_diar:
            notes.append("Diarizacao final indisponivel; os participantes remotos nao foram separados.")

        print("Transcrevendo audio completo do sistema...", flush=True)
        words = transcribe_words(model, system_audio, cfg)
        system_utts = group_words(words, "system", diar=system_diar)
        all_items.extend(offset_utterances(system_utts, system_store.start_offset or 0.0))
    else:
        notes.append("Nenhum audio do sistema foi capturado.")

    if mic_store is not None:
        mic_audio = mic_store.as_float32()
        if mic_audio.size:
            print(f"Transcrevendo microfone ({mic_store.duration / 60:.1f} min)...", flush=True)
            mic_words = transcribe_words(model, mic_audio, cfg)
            mic_utts = group_words(mic_words, "mic", fixed_speaker=user_name)
            all_items.extend(offset_utterances(mic_utts, mic_store.start_offset or 0.0))
        else:
            notes.append("Microfone estava habilitado, mas nenhum audio foi capturado.")

    if system_store.truncated or (mic_store is not None and mic_store.truncated):
        notes.append(
            "A retencao de audio em RAM atingiu max_horas_ram; a parte excedente permanece apenas no arquivo AO_VIVO."
        )

    normalized = normalize_remote_speakers(all_items, user_name)
    normalized = merge_adjacent(normalized)
    writer.write_final(normalized, notes)

    print("\nTranscricao final pronta:")
    print(writer.final_path)
    print("JSON estruturado:")
    print(writer.json_path)


def main() -> int:
    cfg = load_config()

    if cfg_bool(cfg, "desativar_telemetria_pyannote", True):
        os.environ["PYANNOTE_METRICS_ENABLED"] = "0"

    if sys.version_info < (3, 10):
        print("ERRO: este projeto requer Python 3.10 ou mais novo.")
        return 1

    if shutil.which("ffmpeg") is None:
        print("[AVISO] FFmpeg nao foi encontrado no PATH.")
        print("O pyannote.audio atual recomenda FFmpeg/torchcodec. Se a diarizacao falhar, execute instalar.bat novamente.")

    started_at = datetime.now()
    writer = TranscriptWriter(started_at)
    model, model_device = load_whisper(cfg)
    diarizer, diar_device = load_diarizer(cfg, model_device)

    print(f"Whisper: {model_device} | Diarizacao: {diar_device}")

    speaker, loopback, mic = get_devices(cfg)
    print("\nDispositivo de saida:")
    print(f"  {speaker.name}")
    print("Loopback WASAPI:")
    print(f"  {loopback.name}")
    if mic is not None:
        print("Microfone:")
        print(f"  {mic.name}")
    else:
        print("Microfone: desativado")

    capture_rate = cfg_int(cfg, "taxa_captura", 48000)
    chunk_seconds = max(2.0, cfg_float(cfg, "chunk_segundos", 8.0))
    max_hours = max(0.25, cfg_float(cfg, "max_horas_ram", 6.0))
    max_seconds = max_hours * 3600.0
    generate_final = cfg_bool(cfg, "gerar_revisao_final", True)

    live_queue: queue.Queue = queue.Queue(maxsize=24)
    stop_event = threading.Event()
    start_monotonic = time.monotonic()

    system_store = PCMStore(max_seconds)
    mic_store = PCMStore(max_seconds) if mic is not None else None

    live_processor = LiveProcessor(live_queue, stop_event, model, diarizer, cfg, writer)
    live_processor.start()

    capture_threads = [
        CaptureThread(
            "system",
            loopback,
            capture_rate,
            chunk_seconds,
            start_monotonic,
            stop_event,
            live_queue,
            system_store,
        )
    ]
    if mic is not None and mic_store is not None:
        capture_threads.append(
            CaptureThread(
                "mic",
                mic,
                capture_rate,
                chunk_seconds,
                start_monotonic,
                stop_event,
                live_queue,
                mic_store,
            )
        )

    for t in capture_threads:
        t.start()

    print("\n============================================================")
    print("TRANSCRICAO INICIADA")
    print("============================================================")
    print("Abra sua reuniao normalmente.")
    print("CTRL+C encerra a captura e gera a versao FINAL.")
    print(f"Arquivo ao vivo: {writer.live_path}")
    print("Nenhum arquivo de audio e criado.\n")

    try:
        while not stop_event.is_set():
            time.sleep(0.5)
            for t in capture_threads:
                if t.error is not None:
                    raise RuntimeError(f"Falha na captura {t.source}: {t.error}")
    except KeyboardInterrupt:
        print("\nEncerrando captura...", flush=True)
    except Exception as exc:
        print(f"\nERRO: {exc}")
    finally:
        stop_event.set()
        for t in capture_threads:
            t.join(timeout=5.0)

        try:
            live_queue.put(None, timeout=0.5)
        except queue.Full:
            # Remove um item apenas para garantir que o sentinela entre.
            try:
                live_queue.get_nowait()
                live_queue.task_done()
            except queue.Empty:
                pass
            live_queue.put(None)
        live_processor.join()

    print(
        f"RAM de audio: sistema={system_store.memory_mb:.1f} MB"
        + (f", microfone={mic_store.memory_mb:.1f} MB" if mic_store else "")
    )

    if generate_final:
        try:
            build_final_transcript(model, diarizer, cfg, system_store, mic_store, writer)
        except KeyboardInterrupt:
            print("\nRevisao final cancelada. O arquivo AO_VIVO foi preservado.")
        except Exception as exc:
            print(f"\n[ERRO] Nao foi possivel gerar a revisao final: {exc}")
            print(f"A transcricao ao vivo continua salva em: {writer.live_path}")
    else:
        print(f"Transcricao ao vivo salva em: {writer.live_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
