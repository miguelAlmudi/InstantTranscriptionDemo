import soundcard as sc

print("\n=== SAIDAS DE AUDIO ===")
try:
    default_speaker = sc.default_speaker()
    print(f"Padrao: {default_speaker.name}")
except Exception as exc:
    print(f"Nao foi possivel obter a saida padrao: {exc}")

for i, dev in enumerate(sc.all_speakers(), 1):
    print(f"[{i}] {dev.name}")

print("\n=== MICROFONES ===")
try:
    default_mic = sc.default_microphone()
    print(f"Padrao: {default_mic.name}")
except Exception as exc:
    print(f"Nao foi possivel obter o microfone padrao: {exc}")

for i, dev in enumerate(sc.all_microphones(include_loopback=False), 1):
    print(f"[{i}] {dev.name}")

print("\nEdite config.ini e informe parte do nome desejado, ou mantenha 'default'.")
