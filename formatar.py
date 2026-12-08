"""Apresentação em texto (CLI/logs). A interface gráfica usa ``to_dict()``, não isto."""

from __future__ import annotations

from .modelos import ModoPasso, Percurso, QualidadeDados, ResultadoRotas

_ICONES = {
    ModoPasso.A_PE: "🚶", ModoPasso.CARRO: "🚗", ModoPasso.BICICLETA: "🚲", ModoPasso.AUTOCARRO: "🚌",
    ModoPasso.COMBOIO: "🚆", ModoPasso.METRO: "🚇", ModoPasso.ELETRICO_LIGEIRO: "🚊",
    ModoPasso.BARCO: "⛴️", ModoPasso.OUTRO_TP: "🚍",
}

_ROTULO_QUALIDADE = {
    QualidadeDados.ESTIMATIVA: "estimativa",
    QualidadeDados.CALCULADO: "calculado no mapa (sem dados em direto)",
    QualidadeDados.PLANEADO: "horário planeado (NÃO é tempo real)",
    QualidadeDados.TRANSITO_ATUAL: "com trânsito atual/previsto",
    QualidadeDados.TEMPO_REAL_TP: "ajustado com previsões em tempo real",
}


def _hm(dt) -> str:
    return dt.strftime("%H:%M") if dt else "--:--"


def texto_percurso(p: Percurso) -> str:
    linhas = [
        f"{p.modo.value.upper()} · {round(p.duracao_s / 60)} min · "
        f"{_hm(p.hora_partida)} → {_hm(p.hora_chegada)} · {p.n_transbordos} transbordo(s)",
        f"   dados: {_ROTULO_QUALIDADE[p.qualidade]} · fonte: {p.fonte}",
    ]
    if p.atraso_transito_s is not None and p.atraso_transito_s > 60:
        linhas.append(f"   trânsito: +{round(p.atraso_transito_s / 60)} min face ao sem trânsito")
    if p.preco_eur is not None:
        linhas.append(f"   preço: {p.preco_eur:.2f} €")
    if p.custo_estimado_eur is not None:
        linhas.append(f"   combustível (estimativa): {p.custo_estimado_eur:.2f} €")
    for s in p.passos:
        if s.duracao_s < 30 and not s.e_transporte_publico:
            continue
        icone = _ICONES.get(s.modo, "•")
        descricao = s.instrucao or ""
        if s.e_transporte_publico:
            descricao = f"{s.linha or ''} → {s.destino_linha or ''}".strip(" →")
            descricao += f" · {s.paragem_origem} ({_hm(s.hora_partida)}) → {s.paragem_destino} ({_hm(s.hora_chegada)})"
            if s.tempo_real and s.tempo_real.atraso_s is not None:
                at = round(s.tempo_real.atraso_s / 60)
                descricao += f" · tempo real: {'+' if at > 0 else ''}{at} min"
        linhas.append(f"   {icone} {round(s.duracao_s / 60)} min  {descricao}")
    for a in p.alertas:
        linhas.append(f"   ⚠️ {a.titulo}")
    for n in p.notas:
        linhas.append(f"   ℹ️ {n}")
    return "\n".join(linhas)


def texto_resultado(r: ResultadoRotas) -> str:
    partes = [f"{r.pedido.origem.nome}  →  {r.pedido.destino.nome}"]
    if r.vazio:
        partes.append("Não foi encontrado nenhum percurso.")
    for i, p in enumerate(r.ordenados(), 1):
        partes.append(f"\n[{i}] " + texto_percurso(p))
    if r.avisos:
        partes.append("\nAvisos do sistema:")
        partes.extend(f" - {a}" for a in r.avisos)
    return "\n".join(partes)
