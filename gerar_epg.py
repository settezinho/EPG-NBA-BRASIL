import gzip
import os
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

import requests

# ==========================================================
# CONFIGURACOES
# ==========================================================

NBA_TV_URL = "https://epgshare01.online/epgshare01/epg_ripper_US2.xml.gz"
OUTPUT_FILE = "epg_nba_tv_nba_brasil.xml"

NBA_TV_ID = "NBATV.us"
NBA_BRASIL_ID = "NBABRASIL.br"
NBA_TV_SOURCE_ID = "NBA.TV.HD.us2"

# ID confirmado do canal oficial @nbabrasil
NBA_BRASIL_CHANNEL_ID = "UCsiCOcr5SZAWlJMfcw9P__w"
YOUTUBE_API_URL = "https://www.googleapis.com/youtube/v3"
YOUTUBE_API_KEY = os.environ.get("YOUTUBE_API_KEY", "").strip()

# Usado somente quando o YouTube nao informa horario final.
DURACAO_ESTIMADA_MINUTOS = 139

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; NBA-EPG/2.0)"}


def baixar_epg_nba_tv():
    print("Baixando programacao NBA TV...")
    response = requests.get(NBA_TV_URL, headers=HEADERS, timeout=90)
    response.raise_for_status()
    content = response.content
    if content[:2] == b"\x1f\x8b":
        content = gzip.decompress(content)
    root = ET.fromstring(content)

    canais = {c.get("id"): c for c in root.findall("channel")}
    if NBA_TV_SOURCE_ID not in canais:
        encontrados = [cid for cid in canais if cid and "NBA.TV" in cid.upper()]
        raise RuntimeError(
            f"Canal NBA TV nao encontrado no US2. Possiveis IDs: {encontrados[:20]}"
        )

    programas = []
    for programa in root.findall("programme"):
        if programa.get("channel") != NBA_TV_SOURCE_ID:
            continue
        if not programa.get("start") or not programa.get("stop"):
            continue
        novo = ET.Element("programme", dict(programa.attrib))
        novo.set("channel", NBA_TV_ID)
        for child in list(programa):
            novo.append(child)
        programas.append(novo)

    if not programas:
        raise RuntimeError("A fonte US2 nao retornou programas para NBA TV.")

    print(f"NBA TV: {len(programas)} programas encontrados.")
    contagem = {}
    for programa in programas:
        titulo = programa.findtext("title") or "Sem titulo"
        contagem[titulo] = contagem.get(titulo, 0) + 1
    print("Resumo dos titulos recebidos da fonte:")
    for titulo, quantidade in sorted(contagem.items(), key=lambda item: item[1], reverse=True)[:10]:
        print(f"  {titulo}: {quantidade}")
    return programas


def youtube_api_get(endpoint, params):
    if not YOUTUBE_API_KEY:
        raise RuntimeError("Secret YOUTUBE_API_KEY nao configurado no GitHub.")
    query = dict(params)
    query["key"] = YOUTUBE_API_KEY
    response = requests.get(f"{YOUTUBE_API_URL}/{endpoint}", params=query, timeout=45)
    if response.status_code != 200:
        try:
            detalhe = response.json().get("error", {}).get("message", response.text)
        except ValueError:
            detalhe = response.text
        raise RuntimeError(f"YouTube Data API ({response.status_code}): {detalhe}")
    return response.json()


def buscar_ids_transmissoes(event_type):
    dados = youtube_api_get(
        "search",
        {
            "part": "snippet",
            "channelId": NBA_BRASIL_CHANNEL_ID,
            "type": "video",
            "eventType": event_type,
            "maxResults": 50,
            "order": "date",
        },
    )
    return [
        item.get("id", {}).get("videoId")
        for item in dados.get("items", [])
        if item.get("id", {}).get("videoId")
    ]


def converter_data_api(valor):
    if not valor:
        return None
    try:
        return datetime.fromisoformat(valor.replace("Z", "+00:00")).astimezone(timezone.utc)
    except (ValueError, TypeError):
        return None


def buscar_lives_nba_brasil():
    print("Consultando transmissoes do NBA Brasil pela YouTube Data API...")
    ids = set()
    for event_type in ("upcoming", "live"):
        encontrados = buscar_ids_transmissoes(event_type)
        print(f"Transmissoes {event_type}: {len(encontrados)}")
        ids.update(encontrados)

    if not ids:
        print("A API nao retornou transmissao ao vivo ou agendada para o canal.")
        return []

    programas = []
    lista_ids = list(ids)
    agora = datetime.now(timezone.utc)

    # videos.list aceita ate 50 IDs por requisicao.
    for inicio_lote in range(0, len(lista_ids), 50):
        lote = lista_ids[inicio_lote:inicio_lote + 50]
        dados = youtube_api_get(
            "videos",
            {"part": "snippet,liveStreamingDetails,contentDetails", "id": ",".join(lote)},
        )
        for video in dados.get("items", []):
            video_id = video.get("id")
            snippet = video.get("snippet", {})
            live = video.get("liveStreamingDetails", {})
            titulo = snippet.get("title") or "Transmissao NBA Brasil"

            inicio = (
                converter_data_api(live.get("actualStartTime"))
                or converter_data_api(live.get("scheduledStartTime"))
            )
            if inicio is None:
                print(f"Transmissao sem horario informado pela API: {video_id}")
                continue
            if inicio < agora - timedelta(hours=6):
                continue

            fim = converter_data_api(live.get("actualEndTime")) or converter_data_api(live.get("scheduledEndTime"))
            if fim is None or fim <= inicio:
                fim = inicio + timedelta(minutes=DURACAO_ESTIMADA_MINUTOS)
                observacao = "Horario final estimado em 2h19; o YouTube nao informou o encerramento."
            else:
                observacao = "Horario informado pelo YouTube."

            programa = ET.Element(
                "programme",
                {
                    "start": inicio.strftime("%Y%m%d%H%M%S +0000"),
                    "stop": fim.strftime("%Y%m%d%H%M%S +0000"),
                    "channel": NBA_BRASIL_ID,
                },
            )
            ET.SubElement(programa, "title", {"lang": "pt"}).text = titulo
            ET.SubElement(programa, "desc", {"lang": "pt"}).text = (
                f"Transmissao do canal oficial NBA Brasil. {observacao} "
                f"https://www.youtube.com/watch?v={video_id}"
            )
            programas.append(programa)
            print(f"Transmissao identificada: {titulo} | {inicio.isoformat()}")

    print(f"NBA Brasil: {len(programas)} transmissoes identificadas.")
    return programas


def criar_xml(programas_tv, programas_brasil):
    tv = ET.Element(
        "tv",
        {"source-info-name": "CINEPOP - NBA EPG", "source-info-url": "https://www.nba.com/"},
    )

    canal_tv = ET.SubElement(tv, "channel", {"id": NBA_TV_ID})
    ET.SubElement(canal_tv, "display-name").text = "NBA TV"
    ET.SubElement(canal_tv, "display-name").text = "NBA TV USA"

    canal_br = ET.SubElement(tv, "channel", {"id": NBA_BRASIL_ID})
    ET.SubElement(canal_br, "display-name").text = "NBA Brasil"
    ET.SubElement(canal_br, "display-name").text = "NBA Brasil YouTube"

    todos = programas_tv + programas_brasil
    todos.sort(key=lambda programa: programa.get("start", ""))
    for programa in todos:
        tv.append(programa)

    ET.indent(tv, space="  ")
    ET.ElementTree(tv).write(OUTPUT_FILE, encoding="UTF-8", xml_declaration=True)
    validado = ET.parse(OUTPUT_FILE).getroot()
    total_tv = sum(1 for p in validado.findall("programme") if p.get("channel") == NBA_TV_ID)
    total_br = sum(1 for p in validado.findall("programme") if p.get("channel") == NBA_BRASIL_ID)

    print("\n========== RESULTADO FINAL ==========")
    print(f"NBA TV: {total_tv}")
    print(f"NBA Brasil: {total_br}")
    print(f"Total: {total_tv + total_br}")
    print(f"XML: {OUTPUT_FILE}")
    print("XML validado com sucesso.")
    print("=====================================")


def main():
    programas_tv = baixar_epg_nba_tv()
    try:
        programas_brasil = buscar_lives_nba_brasil()
    except Exception as erro:
        print(f"ERRO ao consultar NBA Brasil: {erro}", file=sys.stderr)
        programas_brasil = []
    criar_xml(programas_tv, programas_brasil)


if __name__ == "__main__":
    try:
        main()
    except Exception as erro:
        print(f"ERRO FATAL: {erro}", file=sys.stderr)
        sys.exit(1)
