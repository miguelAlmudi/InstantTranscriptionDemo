from getpass import getpass
from huggingface_hub import login, get_token

print("\nCONFIGURACAO DO HUGGING FACE / PYANNOTE")
print("- Aceite os termos do modelo pyannote/speaker-diarization-community-1 no navegador.")
print("- Crie um token de leitura (read) no Hugging Face.")
print("- O token sera salvo pelo huggingface_hub no perfil do Windows, nao nesta pasta.\n")

existing = get_token()
if existing:
    print("Ja existe um token Hugging Face salvo neste usuario.")
    answer = input("Deseja substituir? [s/N]: ").strip().lower()
    if answer not in {"s", "sim", "y", "yes"}:
        print("Token mantido.")
        raise SystemExit(0)

token = getpass("Cole o token HF (a digitacao fica oculta): ").strip()
if not token:
    print("Nenhum token informado.")
    raise SystemExit(1)

login(token=token, add_to_git_credential=False)
print("\nToken salvo com sucesso.")
