TRANSCRICAO INSTANTANEA + DIARIZACAO (WINDOWS)
============================================================

INTERFACE UNIFICADA
------------------
Execute iniciar.bat para abrir o programa visual. O instalador usa Python 3.11
64-bit, necessario para a captura WASAPI deste programa. Pela mesma janela voce pode:

  - iniciar e parar a transcricao ao vivo;
  - selecionar e processar um arquivo de audio/video;
  - acompanhar o processamento manual por uma barra de progresso;
  - abrir a transcricao ou abrir diretamente o local do arquivo;
  - pesquisar, editar, renomear e mover transcricoes para a pasta Lixeira;
  - ajustar as principais opcoes do config.ini;
  - inserir o token Hugging Face individual de cada usuario.

O token nunca e empacotado no programa. Cada pessoa informa o proprio token,
que e armazenado pelo huggingface_hub no perfil do Windows daquela pessoa.

Para gerar o executavel distribuivel, execute build_executavel.bat. O resultado
fica em dist\TranscricaoInstantanea. Como os modelos de IA possuem muitas
bibliotecas nativas, distribua a pasta inteira, nao apenas o arquivo .exe.

O modo antigo de terminal continua disponivel em iniciar_modo_terminal.bat e
o processador antigo continua disponivel em processar_arquivo.bat.

OBJETIVO
-------
Capturar o audio que passa pelo computador usando WASAPI Loopback, capturar
opcionalmente o seu microfone e gerar uma transcricao continuamente.

O programa NAO cria WAV, MP3, MP4 ou gravacao de video.
Para melhorar a diarizacao final, ele pode manter PCM mono de 16 kHz/16-bit
somente na memoria RAM durante a reuniao. Ao encerrar o programa, essa memoria
e liberada.

ARQUIVOS GERADOS POR REUNIAO
----------------------------
transcricoes/reuniao_DATA_HORA_AO_VIVO.txt
    Resultado exibido durante a reuniao. Os rotulos de locutor remoto sao
    provisorios, pois cada bloco e analisado separadamente.

transcricoes/reuniao_DATA_HORA_FINAL.txt
    Resultado reprocessado ao final usando todo o audio mantido na RAM.
    Esta e a versao recomendada para copiar e guardar.

transcricoes/reuniao_DATA_HORA_FINAL.json
    Mesmo resultado em formato estruturado com timestamps.

INSTALACAO - PRIMEIRA VEZ
-------------------------
1. Recomenda-se Windows 10/11 64-bit e Python 3.11 64-bit.
   O pyannote.audio atual requer Python 3.10 ou superior.

2. De dois cliques em:

       instalar.bat

3. O instalador tentara instalar FFmpeg pelo WinGet, criara .venv e instalara
   as bibliotecas Python.

4. Para a diarizacao open-source, e necessario uma unica vez:

   a) possuir conta no Hugging Face;
   b) aceitar os termos deste modelo:
      https://huggingface.co/pyannote/speaker-diarization-community-1
   c) criar um token com permissao de leitura:
      https://huggingface.co/settings/tokens
   d) colar esse token quando configurar_token.py solicitar.

O token e salvo pelo huggingface_hub no perfil do seu Windows e nao e gravado
no config.ini deste projeto.

USO NORMAL
----------
1. De dois cliques em iniciar.bat.
2. Aguarde Faster-Whisper e pyannote carregarem.
3. Abra Teams, Meet, Zoom, Discord, navegador etc.
4. O texto comecara a aparecer no terminal e no arquivo *_AO_VIVO.txt.
5. Ao terminar, pressione CTRL+C uma vez.
6. Aguarde a etapa "GERANDO TRANSCRICAO FINAL" terminar.
7. Abra o arquivo *_FINAL.txt.


PROCESSAR UM ARQUIVO DE AUDIO JA EXISTENTE
------------------------------------------
A versao completa tambem pode transcrever e diarizar um arquivo de audio sem
alterar o funcionamento do modo ao vivo.

Modo ao vivo (continua igual):

    iniciar.bat

Processar arquivo existente:

    processar_arquivo.bat

Ao abrir processar_arquivo.bat, aparece uma janela do Windows para escolher o
arquivo. Tambem e possivel arrastar um arquivo de audio diretamente sobre
processar_arquivo.bat.

Formatos comuns aceitos pelo decodificador do Faster-Whisper/PyAV incluem:

    WAV, MP3, M4A, FLAC, OGG, OPUS, AAC, WMA, AIFF

O seletor tambem permite MP4, WEBM e MKV quando eles contem uma faixa de audio.
A compatibilidade exata depende dos codecs presentes no arquivo.

O processamento reutiliza:

    modelo_whisper
    idioma
    dispositivo
    diarizacao_final
    num_speakers
    min_speakers
    max_speakers

que ja estao no config.ini.

Os arquivos gerados ficam em transcricoes/ com nomes semelhantes a:

    arquivo_reuniao_2026-08-18_13-30-00_TRANSCRICAO.txt
    arquivo_reuniao_2026-08-18_13-30-00_TRANSCRICAO.json

Os horarios sao relativos ao inicio do arquivo, por exemplo:

    [00:00:05] LOCUTOR 1: Bom dia, pessoal.
    [00:00:12] LOCUTOR 2: Bom dia.
    [00:01:07] LOCUTOR 1: Vamos comecar a apresentacao.

O arquivo original nao e alterado. O programa decodifica o audio para memoria,
executa diarizacao e Whisper e grava somente TXT/JSON novos.

Para arquivos longos, o PCM mono 16 kHz float32 usa aproximadamente 230 MB de
RAM por hora de audio, alem da memoria necessaria para os modelos.

IMPORTANTE SOBRE O MICROFONE
----------------------------
O loopback do Windows captura o som que SAI do computador. Sua propria voz
normalmente entra por outro dispositivo. Por isso este projeto captura o
microfone em paralelo e marca essa fonte como "VOCE".

Se estiver usando caixas de som, o microfone tambem pode ouvir as falas dos
outros participantes e gerar repeticoes. Fones de ouvido reduzem muito esse
problema.

DIARIZACAO
----------
A diarizacao responde "quem falou quando". Os participantes remotos sao
rotulados automaticamente como:

    LOCUTOR 1
    LOCUTOR 2
    LOCUTOR 3
    ...

Seu microfone e rotulado como:

    VOCE

A diarizacao nao conhece os nomes reais das pessoas. Voce pode substituir
LOCUTOR 1 por "Joao", por exemplo, depois da reuniao.

Durante o modo ao vivo aparecem rotulos como "LOCUTOR 1 (provisorio)". Eles
podem trocar de identidade entre blocos. Isso e esperado. A etapa FINAL roda a
diarizacao sobre o audio completo em RAM e produz rotulos muito mais coerentes.

CONFIG.INI
----------
modelo_whisper = small
    tiny/base: mais rapidos e menos precisos
    small: equilibrio recomendado para CPU
    medium/large-v3: mais pesados e precisos
    turbo: muito bom quando existe GPU NVIDIA compativel

chunk_segundos = 8
    Aumentar melhora contexto e pode melhorar diarizacao ao vivo.
    Diminuir reduz atraso, mas aumenta cortes de frase.

capturar_microfone = true
    false = somente audio reproduzido pelo computador.

num_speakers = 0
    0 = detectar automaticamente.
    Se uma reuniao tiver exatamente 3 participantes REMOTOS, pode usar 3.
    Nao conte "VOCE" nesse numero, pois o microfone e processado separadamente.

max_horas_ram = 6
    Limite do PCM mantido em RAM para a revisao final.
    Cada fonte usa aproximadamente 115 MB por hora em mono 16 kHz/16-bit.
    Com sistema + microfone, aproximadamente 230 MB/h.

ESCOLHER DISPOSITIVOS
---------------------
Execute:

    listar_dispositivos.bat

Depois edite config.ini. Exemplo:

    dispositivo_saida = Realtek
    microfone = HyperX

O programa aceita uma parte unica do nome do dispositivo.

GPU NVIDIA
----------
config.ini usa:

    dispositivo = auto

O programa tenta GPU quando PyTorch informa CUDA disponivel. Se o
Faster-Whisper/CTranslate2 nao conseguir iniciar na GPU, ele volta para CPU
int8 automaticamente.

PRIVACIDADE E CONSENTIMENTO
---------------------------
O processamento de transcricao e diarizacao deste projeto foi preparado para
rodar localmente depois que os modelos forem baixados. O pyannote Community-1
usa Hugging Face para obter o modelo inicialmente. Use a ferramenta respeitando
as regras da reuniao, da plataforma e as exigencias de consentimento aplicaveis.

PROBLEMAS COMUNS
----------------
1. "Nao foi possivel carregar a diarizacao"
   - execute configurar_token.bat;
   - confirme que aceitou os termos do modelo no Hugging Face;
   - confira a conexao com internet na primeira execucao.

2. FFmpeg nao encontrado
   Abra um Prompt de Comando e tente:

       winget install --id Gyan.FFmpeg -e

   Feche e abra o terminal novamente depois da instalacao.

3. Audio do sistema nao aparece
   - execute listar_dispositivos.bat;
   - confira dispositivo_saida no config.ini;
   - deixe algum audio tocando no dispositivo selecionado.

4. Sua voz aparece duplicada
   Provavelmente o microfone esta captando os alto-falantes. Use fones de
   ouvido ou coloque capturar_microfone=false.

5. CPU nao acompanha o tempo real
   Troque modelo_whisper para base ou tiny, aumente chunk_segundos e/ou coloque
   diarizacao_ao_vivo=false. A diarizacao_final pode continuar true.

============================================================
CORRECAO PARA WINERROR 206 / CAMINHO MUITO LONGO
============================================================
A partir desta versao, o ambiente virtual NAO e criado dentro da
pasta do projeto. Ele fica em:

  %USERPROFILE%\.ti_venv

A pasta temporaria usada durante a instalacao fica em:

  %USERPROFILE%\.ti_tmp

Isso evita que os caminhos internos muito profundos do PyTorch
ultrapassem o limite tradicional de caminhos do Windows.

Se voce tentou instalar uma versao anterior, a pasta .venv antiga
que estiver dentro do projeto pode ser apagada. Ela nao e mais usada.

Se mesmo assim aparecer WinError 206, extraia o projeto para um
caminho muito curto, por exemplo:

  C:\TI

E execute instalar.bat novamente.
