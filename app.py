from __future__ import annotations

import configparser
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import traceback
import webbrowser
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk


APP_DIR = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parent
)
CONFIG_PATH = APP_DIR / "config.ini"
OUT_DIR = APP_DIR / "transcricoes"
SUPPORTED_FILE_PATTERN = (
    "*.wav *.mp3 *.m4a *.flac *.ogg *.opus *.aac *.wma *.aiff *.aif "
    "*.mp4 *.webm *.mkv"
)

BG = "#0b1020"
SIDEBAR = "#11182b"
PANEL = "#151e33"
PANEL_2 = "#1b2740"
TEXT = "#f4f7fb"
MUTED = "#9aa8bf"
ACCENT = "#4f8cff"
ACCENT_HOVER = "#6aa0ff"
SUCCESS = "#36c98f"
DANGER = "#ff6078"
BORDER = "#2a3854"


def ensure_runtime_files() -> None:
    """No executavel, deixa a configuracao editavel ao lado do programa."""
    if CONFIG_PATH.exists() or not getattr(sys, "frozen", False):
        return
    bundled = Path(getattr(sys, "_MEIPASS", APP_DIR)) / "config.ini"
    if bundled.exists():
        shutil.copy2(bundled, CONFIG_PATH)


def open_file(path: Path) -> None:
    path = Path(path).resolve()
    if os.name == "nt":
        os.startfile(str(path))  # type: ignore[attr-defined]
    else:
        subprocess.Popen(["xdg-open", str(path)])


def reveal_file(path: Path) -> None:
    path = Path(path).resolve()
    if os.name == "nt":
        subprocess.Popen(["explorer.exe", f"/select,{path}"])
    else:
        subprocess.Popen(["xdg-open", str(path.parent)])


def human_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.1f} MB"


class TextEditor(tk.Toplevel):
    def __init__(self, parent: tk.Misc, path: Path, on_saved=None):
        super().__init__(parent)
        self.path = path
        self.on_saved = on_saved
        self.title(path.name)
        self.geometry("900x650")
        self.minsize(600, 400)
        self.configure(bg=BG)
        self.transient(parent)

        bar = tk.Frame(self, bg=SIDEBAR, padx=18, pady=12)
        bar.pack(fill="x")
        tk.Label(bar, text=path.name, bg=SIDEBAR, fg=TEXT, font=("Segoe UI Semibold", 12)).pack(side="left")
        tk.Button(
            bar, text="Salvar", command=self.save, bg=ACCENT, fg="white",
            activebackground=ACCENT_HOVER, activeforeground="white", relief="flat",
            padx=18, pady=7, cursor="hand2",
        ).pack(side="right")

        frame = tk.Frame(self, bg=BG, padx=18, pady=18)
        frame.pack(fill="both", expand=True)
        scroll = ttk.Scrollbar(frame)
        scroll.pack(side="right", fill="y")
        self.text = tk.Text(
            frame, wrap="word", undo=True, bg="#0f1728", fg=TEXT,
            insertbackground=TEXT, selectbackground=ACCENT, relief="flat",
            font=("Cascadia Mono", 10), padx=16, pady=16,
            yscrollcommand=scroll.set,
        )
        self.text.pack(fill="both", expand=True)
        scroll.configure(command=self.text.yview)
        try:
            self.text.insert("1.0", path.read_text(encoding="utf-8"))
        except Exception as exc:
            messagebox.showerror("Nao foi possivel abrir", str(exc), parent=self)
            self.destroy()

        self.bind("<Control-s>", lambda _event: self.save())

    def save(self) -> None:
        try:
            self.path.write_text(self.text.get("1.0", "end-1c"), encoding="utf-8")
            if self.on_saved:
                self.on_saved()
            self.title(f"{self.path.name} — salvo")
        except Exception as exc:
            messagebox.showerror("Nao foi possivel salvar", str(exc), parent=self)


class TranscriptionApp(tk.Tk):
    def __init__(self):
        super().__init__()
        ensure_runtime_files()
        OUT_DIR.mkdir(parents=True, exist_ok=True)

        self.title("Transcricao Instantanea")
        self.geometry("1180x760")
        self.minsize(980, 660)
        self.configure(bg=BG)
        self.protocol("WM_DELETE_WINDOW", self.on_close)

        self.events: queue.Queue = queue.Queue()
        self.worker: threading.Thread | None = None
        self.cancel_event: threading.Event | None = None
        self.current_result = None
        self.selected_audio: Path | None = None
        self.current_page = "home"
        self.nav_buttons: dict[str, tk.Button] = {}

        self._configure_style()
        self._build_shell()
        self._build_pages()
        self.show_page("home")
        self.after(100, self._poll_events)
        self.after(300, self.check_token_status)

    def _configure_style(self) -> None:
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(
            "App.Horizontal.TProgressbar",
            troughcolor="#26344f",
            background=ACCENT,
            bordercolor="#26344f",
            lightcolor=ACCENT,
            darkcolor=ACCENT,
            thickness=14,
        )
        style.configure(
            "Library.Treeview", background=PANEL, fieldbackground=PANEL,
            foreground=TEXT, rowheight=34, borderwidth=0, font=("Segoe UI", 10),
        )
        style.configure(
            "Library.Treeview.Heading", background=PANEL_2, foreground=TEXT,
            relief="flat", font=("Segoe UI Semibold", 10), padding=(8, 8),
        )
        style.map("Library.Treeview", background=[("selected", ACCENT)], foreground=[("selected", "white")])
        style.configure(
            "Dark.TCombobox", fieldbackground=PANEL_2, background=PANEL_2,
            foreground=TEXT, arrowcolor=TEXT, bordercolor=BORDER,
        )
        self.option_add("*TCombobox*Listbox.background", PANEL_2)
        self.option_add("*TCombobox*Listbox.foreground", TEXT)

    def _build_shell(self) -> None:
        self.sidebar = tk.Frame(self, bg=SIDEBAR, width=228)
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)

        brand = tk.Frame(self.sidebar, bg=SIDEBAR, padx=22, pady=24)
        brand.pack(fill="x")
        tk.Label(brand, text="TRANSCRIÇÃO", bg=SIDEBAR, fg=TEXT, font=("Segoe UI Semibold", 16)).pack(anchor="w")
        tk.Label(brand, text="Instantânea", bg=SIDEBAR, fg=ACCENT, font=("Segoe UI", 11)).pack(anchor="w")

        nav = tk.Frame(self.sidebar, bg=SIDEBAR, padx=12)
        nav.pack(fill="x", pady=(12, 0))
        for page, label in (
            ("home", "⌂   Início"),
            ("live", "●   Transcrição ao vivo"),
            ("file", "＋   Processar arquivo"),
            ("library", "▤   Minhas transcrições"),
            ("settings", "⚙   Configurações"),
        ):
            button = tk.Button(
                nav, text=label, command=lambda p=page: self.show_page(p),
                anchor="w", bg=SIDEBAR, fg=MUTED, activebackground=PANEL_2,
                activeforeground=TEXT, relief="flat", padx=14, pady=12,
                font=("Segoe UI", 10), cursor="hand2",
            )
            button.pack(fill="x", pady=2)
            self.nav_buttons[page] = button

        footer = tk.Frame(self.sidebar, bg=SIDEBAR, padx=20, pady=20)
        footer.pack(side="bottom", fill="x")
        self.global_status = tk.Label(
            footer, text="● Pronto", bg=SIDEBAR, fg=SUCCESS,
            font=("Segoe UI", 9), anchor="w",
        )
        self.global_status.pack(fill="x")
        tk.Label(
            footer, text="Processamento local", bg=SIDEBAR, fg=MUTED,
            font=("Segoe UI", 8), anchor="w",
        ).pack(fill="x", pady=(4, 0))

        self.content = tk.Frame(self, bg=BG)
        self.content.pack(side="left", fill="both", expand=True)

    def _build_pages(self) -> None:
        self.pages: dict[str, tk.Frame] = {}
        self._build_home()
        self._build_live()
        self._build_file()
        self._build_library()
        self._build_settings()

    def _page(self, name: str) -> tk.Frame:
        page = tk.Frame(self.content, bg=BG, padx=34, pady=28)
        self.pages[name] = page
        return page

    def _title(self, parent: tk.Misc, title: str, subtitle: str) -> None:
        tk.Label(parent, text=title, bg=BG, fg=TEXT, font=("Segoe UI Semibold", 24)).pack(anchor="w")
        tk.Label(parent, text=subtitle, bg=BG, fg=MUTED, font=("Segoe UI", 10)).pack(anchor="w", pady=(5, 22))

    def _button(self, parent, text, command, kind="primary", **pack_options):
        colors = {
            "primary": (ACCENT, "white", ACCENT_HOVER),
            "secondary": (PANEL_2, TEXT, BORDER),
            "danger": (DANGER, "white", "#ff7890"),
        }
        bg, fg, hover = colors[kind]
        button = tk.Button(
            parent, text=text, command=command, bg=bg, fg=fg,
            activebackground=hover, activeforeground=fg, relief="flat",
            padx=18, pady=9, font=("Segoe UI Semibold", 9), cursor="hand2",
        )
        button.pack(**pack_options)
        return button

    def _card(self, parent: tk.Misc) -> tk.Frame:
        return tk.Frame(parent, bg=PANEL, highlightbackground=BORDER, highlightthickness=1)

    def _build_home(self) -> None:
        page = self._page("home")
        self._title(page, "O que você quer transcrever?", "Escolha um modo. Seus resultados ficam salvos na biblioteca.")

        cards = tk.Frame(page, bg=BG)
        cards.pack(fill="x")
        cards.grid_columnconfigure(0, weight=1)
        cards.grid_columnconfigure(1, weight=1)

        live = self._card(cards)
        live.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        tk.Label(live, text="●", bg=PANEL, fg=DANGER, font=("Segoe UI", 26)).pack(anchor="w", padx=24, pady=(24, 10))
        tk.Label(live, text="Ao vivo", bg=PANEL, fg=TEXT, font=("Segoe UI Semibold", 17)).pack(anchor="w", padx=24)
        tk.Label(
            live, text="Ouve o áudio do computador e, se ativado, o seu microfone.\nO texto aparece enquanto a conversa acontece.",
            bg=PANEL, fg=MUTED, justify="left", wraplength=360, font=("Segoe UI", 10),
        ).pack(anchor="w", padx=24, pady=(10, 20))
        self._button(live, "Começar transcrição", lambda: self.show_page("live"), padx=24, pady=(0, 24), anchor="w")

        file_card = self._card(cards)
        file_card.grid(row=0, column=1, sticky="nsew", padx=(10, 0))
        tk.Label(file_card, text="♫", bg=PANEL, fg=ACCENT, font=("Segoe UI", 26)).pack(anchor="w", padx=24, pady=(24, 10))
        tk.Label(file_card, text="Arquivo de áudio", bg=PANEL, fg=TEXT, font=("Segoe UI Semibold", 17)).pack(anchor="w", padx=24)
        tk.Label(
            file_card, text="Selecione WAV, MP3, M4A, FLAC ou outros formatos.\nA barra mostra o avanço até a conclusão.",
            bg=PANEL, fg=MUTED, justify="left", wraplength=360, font=("Segoe UI", 10),
        ).pack(anchor="w", padx=24, pady=(10, 20))
        self._button(file_card, "Selecionar arquivo", self.choose_audio_from_home, padx=24, pady=(0, 24), anchor="w")

        recent = self._card(page)
        recent.pack(fill="x", pady=(22, 0))
        row = tk.Frame(recent, bg=PANEL, padx=22, pady=18)
        row.pack(fill="x")
        tk.Label(row, text="Seus arquivos continuam disponíveis após fechar o programa.", bg=PANEL, fg=TEXT, font=("Segoe UI Semibold", 10)).pack(side="left")
        self._button(row, "Abrir biblioteca", lambda: self.show_page("library"), kind="secondary", side="right")

        token_card = self._card(page)
        token_card.pack(fill="x", pady=(14, 0))
        token_row = tk.Frame(token_card, bg=PANEL, padx=22, pady=16)
        token_row.pack(fill="x")
        token_text = tk.Frame(token_row, bg=PANEL)
        token_text.pack(side="left", fill="x", expand=True)
        tk.Label(
            token_text, text="Diarização de locutores", bg=PANEL, fg=TEXT,
            font=("Segoe UI Semibold", 10),
        ).pack(anchor="w")
        self.home_token_status = tk.Label(
            token_text, text="Verificando token Hugging Face...", bg=PANEL,
            fg=MUTED, font=("Segoe UI", 9),
        )
        self.home_token_status.pack(anchor="w", pady=(3, 0))
        self._button(token_row, "Inserir meu token", self.configure_token, kind="secondary", side="right")

    def _build_live(self) -> None:
        page = self._page("live")
        self._title(page, "Transcrição ao vivo", "Capture o som do PC e o microfone sem criar arquivos de áudio.")

        toolbar = tk.Frame(page, bg=BG)
        toolbar.pack(fill="x", pady=(0, 16))
        self.live_start = self._button(toolbar, "▶  Iniciar", self.start_live, side="left")
        self.live_stop = self._button(toolbar, "■  Parar e finalizar", self.stop_live, kind="danger", side="left", padx=(10, 0))
        self.live_stop.configure(state="disabled")
        self.live_state = tk.Label(toolbar, text="Aguardando", bg=BG, fg=MUTED, font=("Segoe UI Semibold", 10))
        self.live_state.pack(side="right")

        self.live_box = tk.Text(
            page, bg="#0f1728", fg=TEXT, insertbackground=TEXT, relief="flat",
            wrap="word", state="disabled", padx=18, pady=16, font=("Cascadia Mono", 10),
        )
        self.live_box.pack(fill="both", expand=True)

        actions = tk.Frame(page, bg=BG)
        actions.pack(fill="x", pady=(14, 0))
        self.live_open = self._button(actions, "Abrir arquivo", self.open_current_result, kind="secondary", side="left")
        self.live_reveal = self._button(actions, "Abrir local do arquivo", self.reveal_current_result, kind="secondary", side="left", padx=(10, 0))
        self.live_open.configure(state="disabled")
        self.live_reveal.configure(state="disabled")
        self._button(actions, "Voltar ao início", lambda: self.show_page("home"), kind="secondary", side="right")

    def _build_file(self) -> None:
        page = self._page("file")
        self._title(page, "Processar arquivo", "Selecione um áudio existente para transcrever e separar os locutores.")

        selector = self._card(page)
        selector.pack(fill="x")
        inner = tk.Frame(selector, bg=PANEL, padx=18, pady=16)
        inner.pack(fill="x")
        self.file_name = tk.Label(inner, text="Nenhum arquivo selecionado", bg=PANEL, fg=MUTED, anchor="w", font=("Segoe UI", 10))
        self.file_name.pack(side="left", fill="x", expand=True)
        self._button(inner, "Escolher áudio", self.choose_audio, kind="secondary", side="right")

        progress_panel = tk.Frame(page, bg=BG)
        progress_panel.pack(fill="x", pady=(20, 10))
        self.file_stage = tk.Label(progress_panel, text="Aguardando um arquivo", bg=BG, fg=TEXT, font=("Segoe UI Semibold", 10))
        self.file_stage.pack(side="left")
        self.file_percent = tk.Label(progress_panel, text="0% concluído • 100% restante", bg=BG, fg=MUTED, font=("Segoe UI", 9))
        self.file_percent.pack(side="right")
        self.file_progress = ttk.Progressbar(page, style="App.Horizontal.TProgressbar", maximum=100, value=0)
        self.file_progress.pack(fill="x", pady=(0, 16))

        toolbar = tk.Frame(page, bg=BG)
        toolbar.pack(fill="x", pady=(0, 14))
        self.file_start = self._button(toolbar, "Transcrever arquivo", self.start_file, side="left")
        self.file_cancel = self._button(toolbar, "Cancelar", self.cancel_file, kind="danger", side="left", padx=(10, 0))
        self.file_cancel.configure(state="disabled")

        self.file_log = tk.Text(
            page, height=12, bg="#0f1728", fg=TEXT, relief="flat", wrap="word",
            state="disabled", padx=16, pady=14, font=("Cascadia Mono", 9),
        )
        self.file_log.pack(fill="both", expand=True)

        actions = tk.Frame(page, bg=BG)
        actions.pack(fill="x", pady=(14, 0))
        self.file_open = self._button(actions, "Abrir transcrição", self.open_current_result, kind="secondary", side="left")
        self.file_reveal = self._button(actions, "Abrir local do arquivo", self.reveal_current_result, kind="secondary", side="left", padx=(10, 0))
        self.file_open.configure(state="disabled")
        self.file_reveal.configure(state="disabled")
        self._button(actions, "Voltar ao início", lambda: self.show_page("home"), kind="secondary", side="right")

    def _build_library(self) -> None:
        page = self._page("library")
        self._title(page, "Minhas transcrições", "Abra, edite, renomeie ou organize os arquivos gerados.")

        tools = tk.Frame(page, bg=BG)
        tools.pack(fill="x", pady=(0, 12))
        self.search_var = tk.StringVar()
        search = tk.Entry(
            tools, textvariable=self.search_var, bg=PANEL_2, fg=TEXT,
            insertbackground=TEXT, relief="flat", font=("Segoe UI", 10),
        )
        search.pack(side="left", fill="x", expand=True, ipady=9, padx=(0, 10))
        search.insert(0, "")
        self.search_var.trace_add("write", lambda *_: self.refresh_library())
        self._button(tools, "Atualizar", self.refresh_library, kind="secondary", side="right")

        table_frame = tk.Frame(page, bg=PANEL, highlightbackground=BORDER, highlightthickness=1)
        table_frame.pack(fill="both", expand=True)
        columns = ("name", "kind", "modified", "size")
        self.library = ttk.Treeview(table_frame, columns=columns, show="headings", style="Library.Treeview", selectmode="browse")
        self.library.heading("name", text="Nome")
        self.library.heading("kind", text="Tipo")
        self.library.heading("modified", text="Modificado")
        self.library.heading("size", text="Tamanho")
        self.library.column("name", width=470, anchor="w")
        self.library.column("kind", width=120, anchor="w")
        self.library.column("modified", width=150, anchor="w")
        self.library.column("size", width=90, anchor="e")
        scroll = ttk.Scrollbar(table_frame, command=self.library.yview)
        self.library.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.library.pack(side="left", fill="both", expand=True)
        self.library.bind("<Double-1>", lambda _event: self.edit_selected())

        actions = tk.Frame(page, bg=BG)
        actions.pack(fill="x", pady=(14, 0))
        self._button(actions, "Abrir / editar", self.edit_selected, side="left")
        self._button(actions, "Abrir local", self.reveal_selected, kind="secondary", side="left", padx=(10, 0))
        self._button(actions, "Renomear", self.rename_selected, kind="secondary", side="left", padx=(10, 0))
        self._button(actions, "Mover para lixeira", self.trash_selected, kind="danger", side="left", padx=(10, 0))
        self._button(actions, "Abrir pasta", lambda: open_file(OUT_DIR), kind="secondary", side="right")

    def _build_settings(self) -> None:
        page = self._page("settings")
        self._title(page, "Configurações", "Ajuste os recursos principais. Opções avançadas permanecem no config.ini.")

        canvas = tk.Canvas(page, bg=BG, highlightthickness=0)
        scroll = ttk.Scrollbar(page, orient="vertical", command=canvas.yview)
        body = tk.Frame(canvas, bg=BG)
        body.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        body_id = canvas.create_window((0, 0), window=body, anchor="nw")
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(body_id, width=e.width))
        canvas.configure(yscrollcommand=scroll.set)
        canvas.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        self.setting_vars: dict[str, tk.Variable] = {
            "idioma": tk.StringVar(), "modelo_whisper": tk.StringVar(),
            "dispositivo": tk.StringVar(), "chunk_segundos": tk.StringVar(),
            "capturar_microfone": tk.BooleanVar(), "nome_usuario": tk.StringVar(),
            "dispositivo_saida": tk.StringVar(), "microfone": tk.StringVar(),
            "diarizacao_ao_vivo": tk.BooleanVar(), "diarizacao_final": tk.BooleanVar(),
            "num_speakers": tk.StringVar(), "max_horas_ram": tk.StringVar(),
        }

        grid = self._card(body)
        grid.pack(fill="x")
        grid.grid_columnconfigure(1, weight=1)
        self._setting_combo(grid, 0, "Idioma", "idioma", ("pt", "auto", "en", "es"))
        self._setting_combo(grid, 1, "Modelo Whisper", "modelo_whisper", ("tiny", "base", "small", "medium", "large-v3", "turbo"))
        self._setting_combo(grid, 2, "Processamento", "dispositivo", ("auto", "cpu", "cuda"))
        self._setting_entry(grid, 3, "Bloco ao vivo (segundos)", "chunk_segundos")
        self._setting_entry(grid, 4, "Nome da sua voz", "nome_usuario")
        self._setting_entry(grid, 5, "Saída de áudio", "dispositivo_saida")
        self._setting_entry(grid, 6, "Microfone", "microfone")
        self._setting_entry(grid, 7, "Número de locutores (0 = auto)", "num_speakers")
        self._setting_entry(grid, 8, "Máximo de áudio na RAM (horas)", "max_horas_ram")

        checks = tk.Frame(grid, bg=PANEL, padx=18, pady=12)
        checks.grid(row=9, column=0, columnspan=2, sticky="ew")
        for key, label in (
            ("capturar_microfone", "Capturar meu microfone"),
            ("diarizacao_ao_vivo", "Diarização durante a captura"),
            ("diarizacao_final", "Diarização final"),
        ):
            tk.Checkbutton(
                checks, text=label, variable=self.setting_vars[key], bg=PANEL,
                fg=TEXT, activebackground=PANEL, activeforeground=TEXT,
                selectcolor=PANEL_2, font=("Segoe UI", 9),
            ).pack(side="left", padx=(0, 24))

        actions = tk.Frame(body, bg=BG)
        actions.pack(fill="x", pady=16)
        self._button(actions, "Salvar configurações", self.save_settings, side="left")
        self._button(actions, "Recarregar", self.load_settings, kind="secondary", side="left", padx=(10, 0))
        self._button(actions, "Listar dispositivos", self.list_devices, kind="secondary", side="left", padx=(10, 0))
        self._button(actions, "Abrir config.ini", lambda: open_file(CONFIG_PATH), kind="secondary", side="left", padx=(10, 0))

        hf = self._card(body)
        hf.pack(fill="x", pady=(4, 0))
        hf_inner = tk.Frame(hf, bg=PANEL, padx=18, pady=16)
        hf_inner.pack(fill="x")
        tk.Label(hf_inner, text="Diarização / Hugging Face", bg=PANEL, fg=TEXT, font=("Segoe UI Semibold", 11)).pack(anchor="w")
        tk.Label(
            hf_inner, text="A configuração de token original continua disponível.",
            bg=PANEL, fg=MUTED, font=("Segoe UI", 9),
        ).pack(anchor="w", pady=(3, 10))
        buttons = tk.Frame(hf_inner, bg=PANEL)
        buttons.pack(fill="x")
        self._button(buttons, "Configurar token", self.configure_token, kind="secondary", side="left")
        self._button(buttons, "Abrir página do modelo", lambda: webbrowser.open("https://huggingface.co/pyannote/speaker-diarization-community-1"), kind="secondary", side="left", padx=(10, 0))

    def _setting_entry(self, parent, row, label, key):
        tk.Label(parent, text=label, bg=PANEL, fg=TEXT, font=("Segoe UI", 9), anchor="w").grid(row=row, column=0, sticky="w", padx=18, pady=10)
        tk.Entry(
            parent, textvariable=self.setting_vars[key], bg=PANEL_2, fg=TEXT,
            insertbackground=TEXT, relief="flat", font=("Segoe UI", 10),
        ).grid(row=row, column=1, sticky="ew", padx=(10, 18), pady=8, ipady=7)

    def _setting_combo(self, parent, row, label, key, values):
        tk.Label(parent, text=label, bg=PANEL, fg=TEXT, font=("Segoe UI", 9), anchor="w").grid(row=row, column=0, sticky="w", padx=18, pady=10)
        combo = ttk.Combobox(parent, textvariable=self.setting_vars[key], values=values, style="Dark.TCombobox")
        combo.grid(row=row, column=1, sticky="ew", padx=(10, 18), pady=8, ipady=5)

    def show_page(self, name: str) -> None:
        for page in self.pages.values():
            page.pack_forget()
        self.pages[name].pack(fill="both", expand=True)
        self.current_page = name
        for key, button in self.nav_buttons.items():
            selected = key == name
            button.configure(bg=PANEL_2 if selected else SIDEBAR, fg=TEXT if selected else MUTED)
        if name == "library":
            self.refresh_library()
        elif name == "settings":
            self.load_settings()

    def choose_audio_from_home(self) -> None:
        if self.choose_audio():
            self.show_page("file")

    def choose_audio(self) -> bool:
        filename = filedialog.askopenfilename(
            parent=self,
            title="Selecione o arquivo de áudio",
            filetypes=[
                ("Áudio e vídeo compatível", SUPPORTED_FILE_PATTERN),
                ("Todos os arquivos", "*.*"),
            ],
        )
        if not filename:
            return False
        self.selected_audio = Path(filename)
        self.file_name.configure(text=str(self.selected_audio), fg=TEXT)
        self.file_stage.configure(text="Pronto para transcrever")
        self.file_progress["value"] = 0
        self.file_percent.configure(text="0% concluído • 100% restante")
        return True

    def _start_worker(self, target, name: str) -> bool:
        if self.worker is not None and self.worker.is_alive():
            messagebox.showinfo("Processamento em andamento", "Finalize ou cancele a tarefa atual antes de iniciar outra.", parent=self)
            return False
        self.cancel_event = threading.Event()
        self.worker = threading.Thread(target=target, name=name, daemon=True)
        self.worker.start()
        self.global_status.configure(text="● Processando", fg=ACCENT)
        return True

    def start_live(self) -> None:
        self.current_result = None
        self._set_text(self.live_box, "Preparando a captura...\n")

        def work():
            try:
                from transcription_service import run_live_session
                result = run_live_session(
                    self.cancel_event,
                    on_log=lambda message: self.events.put(("live_log", message)),
                    on_live=lambda line: self.events.put(("live_line", line)),
                )
                self.events.put(("live_done", result))
            except Exception as exc:
                self.events.put(("live_error", (exc, traceback.format_exc())))

        if self._start_worker(work, "live-session"):
            self.live_start.configure(state="disabled")
            self.live_stop.configure(state="normal")
            self.live_open.configure(state="disabled")
            self.live_reveal.configure(state="disabled")
            self.live_state.configure(text="Preparando...", fg=ACCENT)

    def stop_live(self) -> None:
        if self.cancel_event is not None:
            self.cancel_event.set()
            self.live_stop.configure(state="disabled")
            self.live_state.configure(text="Finalizando...", fg="#ffbd59")
            self._append_text(self.live_box, "\nFinalizando e gerando a versão final...\n")

    def start_file(self) -> None:
        if self.selected_audio is None:
            if not self.choose_audio():
                return
        selected = self.selected_audio
        self.current_result = None
        self.file_progress["value"] = 0
        self.file_stage.configure(text="Preparando...")
        self.file_percent.configure(text="0% concluído • 100% restante")
        self._set_text(self.file_log, "")

        def work():
            try:
                from transcription_service import process_audio_file
                result = process_audio_file(
                    selected,
                    self.cancel_event,
                    on_log=lambda message: self.events.put(("file_log", message)),
                    on_progress=lambda value: self.events.put(("file_progress", value)),
                )
                self.events.put(("file_done", result))
            except InterruptedError as exc:
                self.events.put(("file_cancelled", str(exc)))
            except Exception as exc:
                self.events.put(("file_error", (exc, traceback.format_exc())))

        if self._start_worker(work, "file-processing"):
            self.file_start.configure(state="disabled")
            self.file_cancel.configure(state="normal")
            self.file_open.configure(state="disabled")
            self.file_reveal.configure(state="disabled")

    def cancel_file(self) -> None:
        if self.cancel_event is not None:
            self.cancel_event.set()
            self.file_cancel.configure(state="disabled")
            self.file_stage.configure(text="Cancelando assim que a etapa atual terminar...")

    def _poll_events(self) -> None:
        try:
            while True:
                event, payload = self.events.get_nowait()
                self._handle_event(event, payload)
        except queue.Empty:
            pass
        self.after(100, self._poll_events)

    def _handle_event(self, event: str, payload) -> None:
        if event == "live_log":
            self.live_state.configure(text=payload, fg=ACCENT if "iniciada" not in payload.lower() else SUCCESS)
            self._append_text(self.live_box, f"{payload}\n")
        elif event == "live_line":
            self.live_state.configure(text="Ouvindo e transcrevendo", fg=SUCCESS)
            self._append_text(self.live_box, f"{payload}\n")
        elif event == "live_done":
            self.current_result = payload.final_path or payload.live_path
            self.live_state.configure(text="Concluído", fg=SUCCESS)
            self.live_start.configure(state="normal")
            self.live_stop.configure(state="disabled")
            self.live_open.configure(state="normal")
            self.live_reveal.configure(state="normal")
            self.global_status.configure(text="● Pronto", fg=SUCCESS)
            self.refresh_library()
        elif event == "live_error":
            exc, details = payload
            self._append_text(self.live_box, f"\nERRO: {exc}\n")
            self._finish_live_error()
            messagebox.showerror("Falha na transcrição ao vivo", f"{exc}\n\nDetalhes técnicos foram registrados na tela.", parent=self)
        elif event == "file_log":
            self.file_stage.configure(text=payload)
            self._append_text(self.file_log, f"{payload}\n")
        elif event == "file_progress":
            value = max(0, min(100, int(payload)))
            self.file_progress["value"] = value
            self.file_percent.configure(text=f"{value}% concluído • {100 - value}% restante")
        elif event == "file_done":
            self.current_result = payload.txt_path
            self.file_progress["value"] = 100
            self.file_percent.configure(text="100% concluído • 0% restante")
            self.file_stage.configure(text="Transcrição concluída", fg=SUCCESS)
            self._finish_file()
            self.file_open.configure(state="normal")
            self.file_reveal.configure(state="normal")
            self.refresh_library()
        elif event == "file_cancelled":
            self.file_stage.configure(text="Processamento cancelado", fg="#ffbd59")
            self._append_text(self.file_log, f"{payload}\n")
            self._finish_file()
        elif event == "file_error":
            exc, details = payload
            self.file_stage.configure(text="Falha no processamento", fg=DANGER)
            self._append_text(self.file_log, f"\nERRO: {exc}\n")
            self._finish_file()
            messagebox.showerror("Não foi possível transcrever", str(exc), parent=self)

    def _finish_live_error(self) -> None:
        self.live_state.configure(text="Falha", fg=DANGER)
        self.live_start.configure(state="normal")
        self.live_stop.configure(state="disabled")
        self.global_status.configure(text="● Pronto", fg=SUCCESS)

    def _finish_file(self) -> None:
        self.file_start.configure(state="normal")
        self.file_cancel.configure(state="disabled")
        self.global_status.configure(text="● Pronto", fg=SUCCESS)

    def open_current_result(self) -> None:
        if self.current_result and Path(self.current_result).exists():
            open_file(Path(self.current_result))

    def reveal_current_result(self) -> None:
        if self.current_result and Path(self.current_result).exists():
            reveal_file(Path(self.current_result))

    def refresh_library(self) -> None:
        if not hasattr(self, "library"):
            return
        for item in self.library.get_children():
            self.library.delete(item)
        query = self.search_var.get().strip().lower() if hasattr(self, "search_var") else ""
        files = sorted(OUT_DIR.glob("*.txt"), key=lambda p: p.stat().st_mtime, reverse=True)
        for path in files:
            if query and query not in path.name.lower():
                continue
            name_upper = path.name.upper()
            if "_AO_VIVO" in name_upper:
                kind = "Ao vivo"
            elif "_FINAL" in name_upper:
                kind = "Final"
            else:
                kind = "Arquivo"
            stat = path.stat()
            modified = datetime.fromtimestamp(stat.st_mtime).strftime("%d/%m/%Y %H:%M")
            self.library.insert("", "end", iid=str(path), values=(path.name, kind, modified, human_size(stat.st_size)))

    def _selected_library_path(self) -> Path | None:
        selection = self.library.selection()
        if not selection:
            messagebox.showinfo("Selecione um arquivo", "Escolha uma transcrição na lista.", parent=self)
            return None
        return Path(selection[0])

    def edit_selected(self) -> None:
        path = self._selected_library_path()
        if path:
            TextEditor(self, path, self.refresh_library)

    def reveal_selected(self) -> None:
        path = self._selected_library_path()
        if path:
            reveal_file(path)

    def rename_selected(self) -> None:
        path = self._selected_library_path()
        if not path:
            return
        name = simpledialog.askstring("Renomear transcrição", "Novo nome:", initialvalue=path.stem, parent=self)
        if not name:
            return
        safe = re.sub(r'[<>:"/\\|?*\x00-\x1F]', "_", name).strip(". ")
        if not safe:
            messagebox.showerror("Nome inválido", "Informe um nome válido.", parent=self)
            return
        target = path.with_name(safe + path.suffix)
        if target.exists():
            messagebox.showerror("Arquivo já existe", target.name, parent=self)
            return
        try:
            paired_json = path.with_suffix(".json")
            path.rename(target)
            if paired_json.exists():
                paired_json.rename(target.with_suffix(".json"))
            self.refresh_library()
        except Exception as exc:
            messagebox.showerror("Não foi possível renomear", str(exc), parent=self)

    def trash_selected(self) -> None:
        path = self._selected_library_path()
        if not path:
            return
        if not messagebox.askyesno(
            "Mover para lixeira",
            f"Mover {path.name} e seu JSON associado para a pasta Lixeira?",
            parent=self,
        ):
            return
        trash = OUT_DIR / "Lixeira"
        trash.mkdir(exist_ok=True)
        try:
            paired = path.with_suffix(".json")
            target = trash / path.name
            if target.exists():
                target = trash / f"{path.stem}_{datetime.now():%Y%m%d_%H%M%S}{path.suffix}"
            path.replace(target)
            if paired.exists():
                json_target = target.with_suffix(".json")
                paired.replace(json_target)
            self.refresh_library()
        except Exception as exc:
            messagebox.showerror("Não foi possível mover", str(exc), parent=self)

    def load_settings(self) -> None:
        if not CONFIG_PATH.exists():
            return
        parser = configparser.ConfigParser()
        parser.read(CONFIG_PATH, encoding="utf-8")
        section = parser["transcricao"] if "transcricao" in parser else {}
        for key, variable in self.setting_vars.items():
            raw = section.get(key, "")
            if isinstance(variable, tk.BooleanVar):
                variable.set(str(raw).strip().lower() in {"1", "true", "yes", "sim", "on"})
            else:
                variable.set(raw)

    def save_settings(self) -> None:
        if self.worker is not None and self.worker.is_alive():
            messagebox.showinfo("Tarefa em andamento", "Salve as configurações após finalizar a tarefa atual.", parent=self)
            return
        try:
            text = CONFIG_PATH.read_text(encoding="utf-8")
            for key, variable in self.setting_vars.items():
                value = variable.get()
                if isinstance(variable, tk.BooleanVar):
                    value = "true" if value else "false"
                pattern = re.compile(rf"(?m)^(\s*{re.escape(key)}\s*=\s*).*$")
                if pattern.search(text):
                    text = pattern.sub(lambda match, v=str(value): match.group(1) + v, text)
                else:
                    text += f"\n{key} = {value}\n"
            CONFIG_PATH.write_text(text, encoding="utf-8")
            messagebox.showinfo("Configurações salvas", "As alterações serão usadas na próxima tarefa.", parent=self)
        except Exception as exc:
            messagebox.showerror("Não foi possível salvar", str(exc), parent=self)

    def list_devices(self) -> None:
        def work():
            try:
                import soundcard as sc
                speakers = [d.name for d in sc.all_speakers()]
                microphones = [d.name for d in sc.all_microphones(include_loopback=False)]
                self.events.put(("devices", (speakers, microphones)))
            except Exception as exc:
                self.events.put(("devices_error", str(exc)))

        threading.Thread(target=work, name="list-devices", daemon=True).start()

    def configure_token(self) -> None:
        webbrowser.open("https://huggingface.co/settings/tokens")
        token = simpledialog.askstring(
            "Token Hugging Face",
            "Cole um token de leitura. Ele será salvo pelo Hugging Face no seu perfil do Windows:",
            show="•",
            parent=self,
        )
        if not token:
            return

        def work():
            try:
                from huggingface_hub import login
                login(token=token.strip(), add_to_git_credential=False)
                self.events.put(("token_done", None))
            except Exception as exc:
                self.events.put(("token_error", str(exc)))

        threading.Thread(target=work, name="hf-login", daemon=True).start()

    def check_token_status(self) -> None:
        def work():
            try:
                from huggingface_hub import get_token
                self.events.put(("token_status", bool(get_token())))
            except Exception:
                self.events.put(("token_status", False))

        threading.Thread(target=work, name="hf-token-status", daemon=True).start()

    def _append_text(self, widget: tk.Text, text: str) -> None:
        widget.configure(state="normal")
        widget.insert("end", text)
        widget.see("end")
        widget.configure(state="disabled")

    def _set_text(self, widget: tk.Text, text: str) -> None:
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", text)
        widget.configure(state="disabled")

    def on_close(self) -> None:
        if self.worker is not None and self.worker.is_alive():
            if not messagebox.askyesno(
                "Tarefa em andamento",
                "Há uma transcrição em andamento. Encerrar agora?\n\nNo modo ao vivo, o TXT já produzido permanece salvo, mas a revisão final pode não terminar.",
                parent=self,
            ):
                return
            if self.cancel_event is not None:
                self.cancel_event.set()
        self.destroy()


def _extend_event_handler_for_dialogs():
    original = TranscriptionApp._handle_event

    def handler(self, event, payload):
        if event == "devices":
            speakers, microphones = payload
            messagebox.showinfo(
                "Dispositivos de áudio",
                "SAÍDAS\n" + "\n".join(f"• {name}" for name in speakers)
                + "\n\nMICROFONES\n" + "\n".join(f"• {name}" for name in microphones),
                parent=self,
            )
        elif event == "devices_error":
            messagebox.showerror("Não foi possível listar", payload, parent=self)
        elif event == "token_done":
            if hasattr(self, "home_token_status"):
                self.home_token_status.configure(text="Token configurado neste perfil do Windows", fg=SUCCESS)
            messagebox.showinfo("Token configurado", "Token salvo com sucesso.", parent=self)
        elif event == "token_error":
            messagebox.showerror("Não foi possível salvar o token", payload, parent=self)
        elif event == "token_status":
            if hasattr(self, "home_token_status"):
                if payload:
                    self.home_token_status.configure(text="Token configurado neste perfil do Windows", fg=SUCCESS)
                else:
                    self.home_token_status.configure(text="Token necessário para separar os locutores", fg="#ffbd59")
        else:
            original(self, event, payload)

    TranscriptionApp._handle_event = handler


def main() -> int:
    _extend_event_handler_for_dialogs()
    app = TranscriptionApp()
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
