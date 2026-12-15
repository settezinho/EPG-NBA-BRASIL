
import gzip
import json
import subprocess
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

import requests

# ==========================================================
# CONFIGURAÇÕES
# ==========================================================

NBA_TV_URL = (
    "https://epgshare01.online/epgshare01/"
    "epg_ripper_US2.xml.gz"
)

YOUTUBE_URL = "https://www.youtube.com/@nbabrasil/streams"

OUTPUT_FILE = "epg_nba_tv_nba_brasil.xml"

NBA_TV_ID = "NBATV.us"
NBA_BRASIL_ID = "NBABRASIL.br"

NBA_TV_SOURCE_ID = "NBA.TV.HD.us2"

DURACAO_ESTIMADA_MINUTOS = 139

MAX_LIVES_CONSULTADAS = 50

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; NBA-EPG/1.0)"
}


# ==========================================================
# NBA TV - EPGSHARE US2
# ==========================================================

def baixar_epg_nba_tv():
    print("Baixando programação NBA TV...")

    response = requests.get(
        NBA_TV_URL,
        headers=HEADERS,
        timeout=90
    )
    response.raise_for_status()

    content = response.content

    if content[:2] == b"\x1f\x8b":
        content = gzip.decompress(content)

    root = ET.fromstring(content)

    canais = {
        channel.get("id"): channel
        for channel in root.findall("channel")
    }

    if NBA_TV_SOURCE_ID not in canais:
        encontrados = [
            channel_id
            for channel_id in canais
            if channel_id
            and "NBA.TV" in channel_id.upper()
        ]

        raise RuntimeError(
            "Canal NBA TV não encontrado no US2. "
            f"Possíveis IDs: {encontrados[:20]}"
        )

    programas = []

    for programa in root.findall("programme"):

        if programa.get("channel") != NBA_TV_SOURCE_ID:
            continue

        inicio = programa.get("start")
        fim = programa.get("stop")

        if not inicio or not fim:
            continue

        novo = ET.Element(
            "programme",
            dict(programa.attrib)
        )

        novo.set("channel", NBA_TV_ID)

        for child in list(programa):
            novo.append(child)

        programas.append(novo)

    if not programas:
        raise RuntimeError(
            "A fonte US2 não retornou programas para NBA TV."
        )

    print(
        f"NBA TV: {len(programas)} programas encontrados."
    )

    # Relatório para identificar repetições da própria fonte.
    contagem = {}

    for programa in programas:
        titulo = programa.findtext("title") or "Sem título"
        contagem[titulo] = contagem.get(titulo, 0) + 1

    print("Resumo dos títulos recebidos da fonte:")

    for titulo, quantidade in sorted(
        contagem.items(),
        key=lambda item: item[1],
        reverse=True
    )[:10]:
        print(f"  {titulo}: {quantidade}")

    return programas


# ==========================================================
# YOUTUBE - FUNÇÕES AUXILIARES
# ==========================================================

def converter_timestamp(valor):
    if valor is None:
        return None

    try:
        return datetime.fromtimestamp(
            int(valor),
            timezone.utc
        )
    except (ValueError, TypeError, OverflowError):
        return None


def executar_ytdlp(argumentos, timeout=90):

    comando = [
        "yt-dlp",
        "--no-warnings",
        # Não usar --ignore-errors: ele pode esconder a causa real
        # da falha na consulta individual ao YouTube.
        # YouTube exige um runtime JavaScript para extrair alguns
        # metadados. O workflow já instala o Deno.
        "--js-runtimes",
        "deno",
        # Obtém os componentes EJS usados pelo yt-dlp para resolver
        # os desafios atuais do YouTube.
        "--remote-components",
        "ejs:github",
    ] + argumentos

    try:
        resultado = subprocess.run(
            comando,
            capture_output=True,
            text=True,
            timeout=timeout
        )
    except subprocess.TimeoutExpired:
        print(f"yt-dlp excedeu o tempo limite de {timeout}s.")
        return None

    stdout = (resultado.stdout or "").strip()
    stderr = (resultado.stderr or "").strip()

    if not stdout:
        print(f"yt-dlp terminou com código: {resultado.returncode}")
        if stderr:
            linhas = stderr.splitlines()
            print("ERRO yt-dlp: " + " | ".join(linhas[-8:]))
        else:
            print("yt-dlp não retornou conteúdo nem mensagem de erro.")
        return None

    try:
        dados = json.loads(stdout)
    except json.JSONDecodeError as erro:
        print(f"yt-dlp retornou JSON inválido: {erro}")
        print(f"Início da saída recebida: {stdout[:500].replace(chr(10), ' ')}")
        if stderr:
            print("Saída de erro: " + " | ".join(stderr.splitlines()[-8:]))
        return None

    if dados is None:
        print("yt-dlp retornou JSON null (sem metadados).")
        if stderr:
            print("Detalhes: " + " | ".join(stderr.splitlines()[-8:]))
        return None

    if resultado.returncode != 0:
        print(f"yt-dlp retornou código {resultado.returncode} apesar do JSON.")
        if stderr:
            print("Avisos/erros: " + " | ".join(stderr.splitlines()[-8:]))

    return dados


def obter_detalhes_video(video_id):

    url = f"https://www.youtube.com/watch?v={video_id}"

    dados = executar_ytdlp(
        [
            "--dump-single-json",
            "--skip-download",
            "--no-playlist",
            url
        ],
        timeout=60
    )

    return dados


# ==========================================================
# NBA BRASIL - TRANSMISSÕES AGENDADAS E AO VIVO
# ==========================================================

def buscar_lives_nba_brasil():

    print("Consultando transmissões do NBA Brasil...")

    playlist = executar_ytdlp(
        [
            "--dump-single-json",
            "--flat-playlist",
            "--playlist-end",
            str(MAX_LIVES_CONSULTADAS),
            YOUTUBE_URL
        ],
        timeout=180
    )

    if not playlist:
        print(
            "Aviso: não foi possível consultar "
            "a página de transmissões."
        )
        return []

    entradas = playlist.get("entries") or []

    print(
        f"Vídeos encontrados na página: {len(entradas)}"
    )

    agora = datetime.now(timezone.utc)

    programas = []
    ids_processados = set()

    for item in entradas:

        if not item:
            continue

        video_id = item.get("id")

        if not video_id or video_id in ids_processados:
            continue

        # Consulta individual para tentar obter
        # os metadados completos da transmissão.
        detalhes = obter_detalhes_video(video_id)

        if not detalhes:
            print(
                f"Não foi possível obter detalhes: {video_id}"
            )
            continue

        status = detalhes.get("live_status")

        upcoming = (
            detalhes.get("is_upcoming")
            or status == "is_upcoming"
        )

        ao_vivo = (
            detalhes.get("is_live")
            or status == "is_live"
        )

        # Ignora vídeos comuns e transmissões antigas.
        if not upcoming and not ao_vivo:
            continue

        inicio = (
            converter_timestamp(
                detalhes.get("scheduled_start_time")
            )
            or converter_timestamp(
                detalhes.get("release_timestamp")
            )
            or converter_timestamp(
                detalhes.get("timestamp")
            )
        )

        if inicio is None:
            print(
                f"Live sem horário identificável: {video_id}"
            )
            continue

        if inicio < agora - timedelta(hours=6):
            continue

        titulo = (
            detalhes.get("title")
            or item.get("title")
            or "Transmissão NBA Brasil"
        )

        duracao = detalhes.get("duration")

        if duracao and duracao > 0:

            fim = inicio + timedelta(
                seconds=int(duracao)
            )

            observacao = (
                "Duração informada pelo YouTube."
            )

        else:

            fim = inicio + timedelta(
                minutes=DURACAO_ESTIMADA_MINUTOS
            )

            observacao = (
                "Duração estimada em 2h19. "
                "O horário final não é oficial."
            )

        if fim <= inicio:
            continue

        programa = ET.Element(
            "programme",
            {
                "start": inicio.strftime(
                    "%Y%m%d%H%M%S +0000"
                ),
                "stop": fim.strftime(
                    "%Y%m%d%H%M%S +0000"
                ),
                "channel": NBA_BRASIL_ID
            }
        )

        ET.SubElement(
            programa,
            "title",
            {"lang": "pt"}
        ).text = titulo

        ET.SubElement(
            programa,
            "desc",
            {"lang": "pt"}
        ).text = (
            "Transmissão identificada no canal oficial "
            "NBA Brasil. "
            f"{observacao} "
            f"https://www.youtube.com/watch?v={video_id}"
        )

        programas.append(programa)
        ids_processados.add(video_id)

        print(
            f"Transmissão identificada: {titulo} "
            f"| {inicio.isoformat()}"
        )

    print(
        "NBA Brasil: "
        f"{len(programas)} transmissões identificadas."
    )

    return programas


# ==========================================================
# GERAÇÃO DO XMLTV
# ==========================================================

def criar_xml(programas_tv, programas_brasil):

    tv = ET.Element(
        "tv",
        {
            "source-info-name": "CINEPOP - NBA EPG",
            "source-info-url": "https://www.nba.com/"
        }
    )

    # Canal NBA TV
    canal_tv = ET.SubElement(
        tv,
        "channel",
        {"id": NBA_TV_ID}
    )

    ET.SubElement(
        canal_tv,
        "display-name"
    ).text = "NBA TV"

    ET.SubElement(
        canal_tv,
        "display-name"
    ).text = "NBA TV USA"

    # Canal NBA Brasil
    canal_br = ET.SubElement(
        tv,
        "channel",
        {"id": NBA_BRASIL_ID}
    )

    ET.SubElement(
        canal_br,
        "display-name"
    ).text = "NBA Brasil"

    ET.SubElement(
        canal_br,
        "display-name"
    ).text = "NBA Brasil YouTube"

    # Ordenação cronológica.
    todos = programas_tv + programas_brasil

    todos.sort(
        key=lambda programa: programa.get("start", "")
    )

    for programa in todos:
        tv.append(programa)

    ET.indent(tv, space="  ")

    ET.ElementTree(tv).write(
        OUTPUT_FILE,
        encoding="UTF-8",
        xml_declaration=True
    )

    # Validação final.
    validado = ET.parse(OUTPUT_FILE).getroot()

    total_tv = sum(
        1 for p in validado.findall("programme")
        if p.get("channel") == NBA_TV_ID
    )

    total_br = sum(
        1 for p in validado.findall("programme")
        if p.get("channel") == NBA_BRASIL_ID
    )

    print("")
    print("========== RESULTADO FINAL ==========")
    print(f"NBA TV: {total_tv}")
    print(f"NBA Brasil: {total_br}")
    print(f"Total: {total_tv + total_br}")
    print(f"XML: {OUTPUT_FILE}")
    print("XML validado com sucesso.")
    print("=====================================")


# ==========================================================
# EXECUÇÃO
# ==========================================================

def main():

    programas_tv = baixar_epg_nba_tv()

    try:
        programas_brasil = buscar_lives_nba_brasil()

    except Exception as erro:
        print(
            "Aviso na consulta ao YouTube: "
            f"{erro}"
        )

        programas_brasil = []

    criar_xml(
        programas_tv,
        programas_brasil
    )


if __name__ == "__main__":

    try:
        main()

    except Exception as erro:

        print(
            f"ERRO FATAL: {erro}",
            file=sys.stderr
        )

        sys.exit(1)
