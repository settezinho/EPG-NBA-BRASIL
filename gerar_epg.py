            "Transmissao identificada no canal oficial NBA Brasil. "
            f"{observacao} "
            f"https://www.youtube.com/watch?v={video_id}"
        )

        programas.append(programa)
        ids_processados.add(video_id)

        print(
            f"Transmissao identificada: {titulo} "
            f"| {inicio.isoformat()}"
        )

    print(
        "NBA Brasil: "
        f"{len(programas)} transmissoes identificadas."
    )

    return programas


# ==========================================================
# GERACAO DO XMLTV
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

    ET.SubElement(canal_tv, "display-name").text = "NBA TV"
    ET.SubElement(canal_tv, "display-name").text = "NBA TV USA"

    # Canal NBA Brasil
    canal_br = ET.SubElement(
        tv,
        "channel",
        {"id": NBA_BRASIL_ID}
    )

    ET.SubElement(canal_br, "display-name").text = "NBA Brasil"
    ET.SubElement(
        canal_br,
        "display-name"
    ).text = "NBA Brasil YouTube"

    # Ordenacao cronologica.
    todos = programas_tv + programas_brasil
    todos.sort(key=lambda programa: programa.get("start", ""))

    for programa in todos:
        tv.append(programa)

    ET.indent(tv, space="  ")

    ET.ElementTree(tv).write(
        OUTPUT_FILE,
        encoding="UTF-8",
        xml_declaration=True
    )

    # Validacao e contagem do XML gerado.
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
# EXECUCAO
# ==========================================================

def main():
    programas_tv = baixar_epg_nba_tv()

    try:
        programas_brasil = buscar_lives_nba_brasil()
    except Exception as erro:
        print(f"Aviso na consulta ao YouTube: {erro}")
        programas_brasil = []

    criar_xml(programas_tv, programas_brasil)


if __name__ == "__main__":
    try:
        main()
    except Exception as erro:
        print(f"ERRO FATAL: {erro}", file=sys.stderr)
        sys.exit(1)
