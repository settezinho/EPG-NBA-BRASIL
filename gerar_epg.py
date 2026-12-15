
import gzip
import json
import subprocess
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

import requests

# NBA TV: guia EPGShare US2
NBA_TV_URL = (
    "https://epgshare01.online/epgshare01/"
    "epg_ripper_US2.xml.gz"
)

# NBA Brasil: transmissões do canal oficial
YOUTUBE_URL = "https://www.youtube.com/@nbabrasil/streams"

OUTPUT_FILE = "epg_nba_tv_nba_brasil.xml"

NBA_TV_ID = "NBATV.us"
NBA_BRASIL_ID = "NBABRASIL.br"

# Estimativa operacional quando o YouTube não informa duração.
DURACAO_ESTIMADA_MINUTOS = 139

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; NBA-EPG/1.0)"
}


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

    # Identificador confirmado no teste anterior do US2.
    source_id = "NBA.TV.HD.us2"

    if source_id not in canais:
        encontrados = [
            channel_id for channel_id in canais
            if "NBA.TV" in channel_id.upper()
        ]
        raise RuntimeError(
            "Canal NBA TV não encontrado. "
            f"Possíveis IDs: {encontrados[:20]}"
        )

    programas = []

    for programa in root.findall("programme"):
        if programa.get("channel") != source_id:
            continue

        novo = ET.Element("programme", dict(programa.attrib))
        novo.set("channel", NBA_TV_ID)

        for child in list(programa):
            novo.append(child)

        programas.append(novo)

    if not programas:
        raise RuntimeError(
            "A fonte US2 não retornou programas para NBA TV."
        )

    print(f"NBA TV: {len(programas)} programas encontrados.")
    return programas


def converter_timestamp(valor):
    if valor is None:
        return None

    try:
        return datetime.fromtimestamp(
            int(valor), timezone.utc
        )
    except (ValueError, TypeError, OverflowError):
        return None


def buscar_lives_nba_brasil():
    print("Consultando transmissões do NBA Brasil...")

    comando = [
        "yt-dlp",
        "--dump-single-json",
        "--flat-playlist",
        "--no-warnings",
        "--ignore-errors",
        YOUTUBE_URL
    ]

    resultado = subprocess.run(
        comando,
        capture_output=True,
        text=True,
        timeout=180
    )

    if resultado.returncode != 0 and not resultado.stdout.strip():
        print("Aviso: não foi possível consultar o YouTube.")
        print(resultado.stderr[-1000:])
        return []

    try:
        dados = json.loads(resultado.stdout)
    except json.JSONDecodeError:
        print("Aviso: resposta do YouTube não pôde ser interpretada.")
        return []

    entradas = dados.get("entries") or []
    agora = datetime.now(timezone.utc)
    programas = []
    ids_processados = set()

    for video in entradas:
        if not video:
            continue

        status = video.get("live_status")
        upcoming = video.get("is_upcoming") or status == "is_upcoming"
        ao_vivo = video.get("is_live") or status == "is_live"

        # Não transformar vídeos comuns já publicados em programas.
        if not upcoming and not ao_vivo:
            continue

        video_id = video.get("id")
        if not video_id or video_id in ids_processados:
            continue

        inicio = (
            converter_timestamp(video.get("release_timestamp"))
            or converter_timestamp(video.get("scheduled_start_time"))
            or converter_timestamp(video.get("timestamp"))
        )

        if inicio is None:
            print(f"Live ignorada sem horário identificável: {video_id}")
            continue

        if inicio < agora - timedelta(hours=6):
            continue

        titulo = video.get("title") or "Transmissão NBA Brasil"

        duracao = video.get("duration")
        if duracao and duracao > 0:
            fim = inicio + timedelta(seconds=int(duracao))
            observacao = "Duração informada pelo YouTube."
        else:
            fim = inicio + timedelta(
                minutes=DURACAO_ESTIMADA_MINUTOS
            )
            observacao = (
                "Duração estimada em 2h19; "
                "não representa horário oficial de encerramento."
            )

        if fim <= inicio:
            continue

        programa = ET.Element(
            "programme",
            {
                "start": inicio.strftime("%Y%m%d%H%M%S +0000"),
                "stop": fim.strftime("%Y%m%d%H%M%S +0000"),
                "channel": NBA_BRASIL_ID
            }
        )

        ET.SubElement(programa, "title", {"lang": "pt"}).text = titulo
        ET.SubElement(
            programa, "desc", {"lang": "pt"}
        ).text = (
            f"Transmissão identificada no canal oficial NBA Brasil. "
            f"{observacao} "
            f"https://www.youtube.com/watch?v={video_id}"
        )

        programas.append(programa)
        ids_processados.add(video_id)

    print(f"NBA Brasil: {len(programas)} transmissões identificadas.")
    return programas


def criar_xml(programas_tv, programas_brasil):
    tv = ET.Element(
        "tv",
        {
            "source-info-name": "CINEPOP - NBA EPG",
            "source-info-url": "https://www.nba.com/"
        }
    )

    canal_tv = ET.SubElement(tv, "channel", {"id": NBA_TV_ID})
    ET.SubElement(canal_tv, "display-name").text = "NBA TV"
    ET.SubElement(canal_tv, "display-name").text = "NBA TV USA"
    ET.SubElement(
        canal_tv, "icon",
        {"src": "https://cdn.nba.com/logos/nba/nba-logoman-75.svg"}
    )

    canal_br = ET.SubElement(tv, "channel", {"id": NBA_BRASIL_ID})
    ET.SubElement(canal_br, "display-name").text = "NBA Brasil"
    ET.SubElement(canal_br, "display-name").text = "NBA Brasil YouTube"
    ET.SubElement(
        canal_br, "icon",
        {
            "src": (
                "https://www.youtube.com/"
                "s/desktop/2b7f4b3a/img/favicon_144x144.png"
            )
        }
    )

    todos = programas_tv + programas_brasil

    todos.sort(key=lambda p: p.get("start", ""))

    for programa in todos:
        tv.append(programa)

    ET.indent(tv, space="  ")

    ET.ElementTree(tv).write(
        OUTPUT_FILE,
        encoding="UTF-8",
        xml_declaration=True
    )

    print(f"XML gerado: {OUTPUT_FILE}")
    print(f"Total de programas: {len(todos)}")


def main():
    programas_tv = baixar_epg_nba_tv()

    try:
        programas_brasil = buscar_lives_nba_brasil()
    except Exception as erro:
        # Não inventar transmissões se o YouTube falhar.
        print(f"Aviso na consulta ao YouTube: {erro}")
        programas_brasil = []

    criar_xml(programas_tv, programas_brasil)


if __name__ == "__main__":
    try:
        main()
    except Exception as erro:
        print(f"ERRO: {erro}", file=sys.stderr)
        sys.exit(1)
