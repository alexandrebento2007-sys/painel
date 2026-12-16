#!/usr/bin/env python3
"""
Painel de notícias pessoal: gera noticias.html a partir de feeds RSS de veículos
brasileiros (com imagens). Se um feed falhar, usa o Google News (sem imagem).
Uso: python3 noticias.py   — requer apenas Python 3, sem bibliotecas externas.
"""

import html
import re
import socket
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
    FUSO = ZoneInfo("America/Bahia")
except Exception:  # sem base de fusos: usa o horário local
    FUSO = None

MAX_ITENS = 6        # notícias por subtema
MAX_RESUMO = 5       # manchetes no "Hoje em resumo"
DIAS_MAX = 3         # ignora notícias mais antigas que isso

# Termos que você não quer ver (sensacionalismo, fofoca, polêmica de redes)
EVITAR = [
    "fofoca", "bbb", "celebridade", "affair", "traição", "chocante",
    "bomba", "viraliza", "viralizou", "polêmica nas redes", "treta",
    "ex-bbb", "influenciador", "influenciadora", "romance", "namor", "climão", "boca rosa",
]

# ---------------------------------------------------------------- Fontes
# Cada fonte tem endereços alternativos: o script usa o primeiro que funcionar.
F = {
    "g1": ["https://g1.globo.com/rss/g1/", "https://g1.globo.com/dynamo/rss2.xml"],
    "g1_mundo": ["https://g1.globo.com/rss/g1/mundo/", "https://g1.globo.com/dynamo/mundo/rss2.xml"],
    "g1_economia": ["https://g1.globo.com/rss/g1/economia/", "https://g1.globo.com/dynamo/economia/rss2.xml"],
    "g1_politica": ["https://g1.globo.com/rss/g1/politica/", "https://g1.globo.com/dynamo/politica/rss2.xml",
                    "https://g1.globo.com/rss/g1/politica"],
    "g1_tecnologia": ["https://g1.globo.com/rss/g1/tecnologia/", "https://g1.globo.com/dynamo/tecnologia/rss2.xml"],
    "g1_ciencia": ["https://g1.globo.com/rss/g1/ciencia-e-saude/", "https://g1.globo.com/rss/g1/ciencia/",
                   "https://g1.globo.com/dynamo/ciencia-e-saude/rss2.xml"],
    "g1_bahia": ["https://g1.globo.com/rss/g1/ba/bahia/", "https://g1.globo.com/rss/g1/bahia/",
                 "https://g1.globo.com/dynamo/ba/bahia/rss2.xml"],
    "ge": ["https://ge.globo.com/rss/ge/", "https://ge.globo.com/dynamo/rss2.xml"],
    "ge_futebol": ["https://ge.globo.com/rss/ge/futebol/", "https://ge.globo.com/dynamo/futebol/rss2.xml"],
    "ge_brasileirao": ["https://ge.globo.com/rss/ge/futebol/brasileirao-serie-a/",
                       "https://ge.globo.com/rss/ge/futebol/campeonato-brasileiro/",
                       "https://ge.globo.com/dynamo/futebol/brasileirao-serie-a/rss2.xml"],
    "ge_selecao": ["https://ge.globo.com/rss/ge/futebol/selecao-brasileira/",
                   "https://ge.globo.com/rss/ge/selecao-brasileira/",
                   "https://ge.globo.com/dynamo/futebol/selecao-brasileira/rss2.xml"],
    "ge_internacional": ["https://ge.globo.com/rss/ge/futebol/futebol-internacional/"],
    "bbc": ["https://feeds.bbci.co.uk/portuguese/rss.xml"],
    "cnn": ["https://www.cnnbrasil.com.br/feed/"],
}

# Palavras-chave usadas quando a notícia vem de um feed geral
POLITICA_BR = ["congresso", "senado", "câmara", "stf", "supremo", "lula", "governo", "ministro",
               "ministra", "planalto", "deputad*", "senador*", "eleiç*", "eleitoral", "pec", "projeto de lei",
               "partido", "oposição", "tse", "pgr", "alcolumbre", "hugo motta", "votação"]
CIENCIA = ["ciência", "cientista", "pesquisa", "estudo", "nasa", "espaço", "tecnologia", " ia ",
           "inteligência artificial", "descoberta", "vacina", "planeta", "fóssil", "big tech*"]
BAHIA = ["bahia", "salvador", "baiano", "baiana", "feira de santana", "vitória da conquista", "ilhéus"]
BRASILEIRAO = ["brasileirão", "série a", "rodada", "campeonato brasileiro"]
SELECAO = ["seleção brasileira", "seleção", "ancelotti", "convoca*"]
INTERNACIONAL = ["eua", "china", "europa", "rússia", "ucrânia", "israel", "trump", "onu", "argentina",
                 "venezuela", "frança", "alemanha", "reino unido", "japão", "índia", "irã", "otan",
                 "papa", "putin", "zelensky", "netanyahu", "xi jinping", "casa branca", "europeu*"]
ECON_MUNDO = ["fed", "petróleo", "economia global", "economia mundial", "tarifa*", "wall street",
              "bolsas", "exporta*", "importa*", "fmi", "banco mundial", "recessão", "nasdaq", "dow jones"]
GUERRA = ["guerra", "ataque", "conflito", "ucrânia", "rússia", "israel", "gaza", "hamas", "irã", "míssil",
          "mísseis", "tropas", "cessar-fogo", "bombardeio*", "exército", "drone*", "nuclear", "otan"]
SELIC = ["selic", "banco central", "copom", "juros", "galípolo"]
FISCAL = ["inflação", "ipca", "dólar", "câmbio", "pib", "fiscal", "arcabouço", "déficit", "haddad",
          "orçamento", "arrecadação", "dívida pública", "contas públicas", "meta fiscal"]
EMPRESAS = ["ibovespa", "bolsa", "ações", "empresa", "lucro", "petrobras", "vale", "b3", "balanço",
            "investidor*", "mercado financeiro"]
TRAGEDIA = ["tragédia", "mortos", "mortes", "desabamento", "enchente", "deslizamento", "incêndio",
            "queda de avião", "desaparecidos", "vítimas", "temporal", "desastre"]
MERCADO_BOLA = ["contrata*", "reforço", "transferência", "negocia*", "acerto", "proposta", "renova*",
                "empréstimo", "vendido", "saída", "saídas"]
CHAMPIONS = ["champions", "liga dos campeões"]
PREMIER = ["premier league", "campeonato inglês", "manchester", "liverpool", "arsenal", "chelsea",
           "tottenham", "newcastle", "aston villa"]

# Cada subtema: (nome, [(fonte, palavras-chave ou None)], busca reserva no Google News)
SECOES = {
    "mundo": ("Mundo", [
        ("Economia e mercados", [("g1_economia", ECON_MUNDO), ("bbc", ECON_MUNDO), ("cnn", ECON_MUNDO)],
         "economia mercados global"),
        ("Política internacional", [("g1_mundo", None), ("bbc", INTERNACIONAL), ("cnn", INTERNACIONAL)],
         "política internacional"),
        ("Guerras e conflitos", [("g1_mundo", GUERRA), ("bbc", GUERRA), ("cnn", GUERRA)],
         "guerra conflito internacional"),
        ("Ciência e tecnologia", [("g1_tecnologia", None), ("g1_ciencia", None), ("bbc", CIENCIA)],
         "ciência tecnologia"),
    ]),
    "brasil": ("Brasil", [
        ("Política", [("g1_politica", None), ("g1", POLITICA_BR), ("cnn", POLITICA_BR)],
         "política Brasil Congresso governo"),
        ("Selic e Banco Central", [("g1_economia", SELIC), ("cnn", SELIC)], "Selic Banco Central"),
        ("Inflação, câmbio e fiscal", [("g1_economia", FISCAL), ("cnn", FISCAL)],
         "inflação câmbio dólar PIB fiscal Brasil"),
        ("Empresas e mercado", [("g1_economia", EMPRESAS), ("cnn", EMPRESAS)], "mercado ações empresas Brasil"),
        ("Tragédias de grande repercussão", [("g1", TRAGEDIA), ("cnn", TRAGEDIA)], "tragédia Brasil"),
        ("Bahia e Salvador", [("g1_bahia", None), ("g1", BAHIA)], "Bahia Salvador"),
    ]),
    "futebol": ("Futebol", [
        ("Brasileirão", [("ge_brasileirao", None), ("ge_futebol", BRASILEIRAO), ("ge", BRASILEIRAO)],
         "Brasileirão rodada resultados"),
        ("Seleção brasileira", [("ge_selecao", None), ("ge_futebol", SELECAO), ("ge", SELECAO)],
         "seleção brasileira futebol"),
        ("Champions League", [("ge_internacional", CHAMPIONS), ("ge", CHAMPIONS)], "Champions League"),
        ("Premier League", [("ge_internacional", PREMIER), ("ge", PREMIER)], "Premier League"),
        ("Mercado da bola", [("ge", MERCADO_BOLA), ("ge_futebol", MERCADO_BOLA)],
         "mercado da bola transferências"),
    ]),
}

NS = {
    "media": "http://search.yahoo.com/mrss/",
    "content": "http://purl.org/rss/1.0/modules/content/",
}
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/605.1.15 Safari/605.1.15"}


# ---------------------------------------------------------------- Coleta
def baixar(url, timeout=15):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def extrair_imagem(item):
    """Procura a imagem da notícia nos lugares em que os feeds costumam colocá-la."""
    for tag in ("media:content", "media:thumbnail"):
        for el in item.findall(tag, NS):
            url = el.get("url", "")
            if url and (el.get("medium") in (None, "image") or re.search(r"\.(jpe?g|png|webp)", url, re.I)):
                return url
    for grupo in item.findall("media:group", NS):
        for el in grupo.findall("media:content", NS):
            if el.get("url"):
                return el.get("url")
    enc = item.find("enclosure")
    if enc is not None and (enc.get("type") or "").startswith("image") and enc.get("url"):
        return enc.get("url")
    for tag in ("description", "content:encoded"):
        texto = item.findtext(tag, default="", namespaces=NS) or ""
        m = re.search(r'<img[^>]+src=["\']([^"\']+)', texto)
        if m:
            return html.unescape(m.group(1))
    return ""


def ler_feed(url):
    raiz = ET.fromstring(baixar(url))
    itens = []
    for item in raiz.iter("item"):
        titulo = html.unescape((item.findtext("title") or "").strip())
        link = (item.findtext("link") or "").strip()
        if not titulo or not link:
            continue
        try:
            data = parsedate_to_datetime(item.findtext("pubDate") or "")
            if data.tzinfo is None:
                data = data.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            data = None
        fonte_el = item.find("source")
        fonte = (fonte_el.text if fonte_el is not None and fonte_el.text else "") or nome_fonte(url)
        itens.append({"titulo": titulo, "link": link, "fonte": fonte, "data": data,
                      "imagem": extrair_imagem(item)})
    return itens


def nome_fonte(url):
    host = urllib.parse.urlparse(url).netloc
    if "ge.globo" in host:
        return "ge"
    if "g1.globo" in host:
        return "g1"
    if "bbc" in host:
        return "BBC News Brasil"
    if "cnnbrasil" in host:
        return "CNN Brasil"
    if "news.google" in host:
        return "Google News"
    return host


def google_news(consulta):
    url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(
        {"q": consulta + " when:1d", "hl": "pt-BR", "gl": "BR", "ceid": "BR:pt-419"})
    return ler_feed(url)


def imagem_da_pagina(link):
    """Último recurso: pega a imagem de capa (og:image) da própria página da notícia."""
    try:
        pagina = baixar(link, timeout=8)[:300_000].decode("utf-8", "ignore")
    except Exception:
        return ""
    m = re.search(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)', pagina) or \
        re.search(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image', pagina)
    return html.unescape(m.group(1)) if m else ""


def aceitavel(it, palavras):
    t = it["titulo"].lower()
    if any(p in t for p in EVITAR):
        return False
    if it["data"] and datetime.now(timezone.utc) - it["data"] > timedelta(days=DIAS_MAX):
        return False
    return palavras is None or any(casa_palavra(p, t) for p in palavras)


def casa_palavra(chave, texto):
    """Compara palavras inteiras; com * no fim, aceita o começo da palavra (ex.: deputad*)."""
    if chave.endswith("*"):
        padrao = r"(?<!\w)" + re.escape(chave[:-1])
    else:
        padrao = r"(?<!\w)" + re.escape(chave.strip()) + r"(?!\w)"
    return re.search(padrao, texto) is not None


def remover_repetidos(itens):
    vistos, saida = set(), []
    for it in itens:
        chave = re.sub(r"\W+", "", it["titulo"].lower())[:60]
        if chave not in vistos:
            vistos.add(chave)
            saida.append(it)
    return saida


def esperar_internet(tentativas=20, intervalo=30):
    """Espera a internet voltar (ex.: Mac acabou de acordar). Até ~10 minutos."""
    for _ in range(tentativas):
        try:
            socket.create_connection(("g1.globo.com", 443), timeout=5).close()
            return True
        except OSError:
            time.sleep(intervalo)
    return False


# ---------------------------------------------------------------- HTML
def ha_quanto_tempo(data):
    if not data:
        return ""
    minutos = int((datetime.now(timezone.utc) - data).total_seconds() // 60)
    if minutos < 60:
        return f"há {max(minutos, 1)} min"
    if minutos < 24 * 60:
        return f"há {minutos // 60} h"
    return f"há {minutos // 1440} d"


def cartao(it, destaque=False):
    classe = "card destaque" if destaque else "card"
    img = ""
    if it.get("imagem"):
        img = (f'<span class="foto"><img src="{html.escape(it["imagem"])}" alt="" loading="lazy" '
               f'referrerpolicy="no-referrer" onerror="this.parentNode.remove()"></span>')
    else:
        classe += " sem-foto"
    return (
        f'<a class="{classe}" href="{html.escape(it["link"])}" target="_blank" rel="noopener">'
        f'{img}<span class="texto">'
        f'<span class="meta">{html.escape(it["fonte"])} · {ha_quanto_tempo(it["data"])}</span>'
        f'<span class="titulo">{html.escape(it["titulo"])}</span>'
        f'</span></a>'
    )


def gerar_secao(chave, titulo_bloco, subtopicos, coletados):
    partes = [f'<section id="{chave}" class="aba"><h2>{html.escape(titulo_bloco)}</h2>']
    for nome, *_ in subtopicos:
        itens = coletados.get(nome, [])
        partes.append(f'<div class="subtopico"><h3>{html.escape(nome)}</h3>')
        if not itens:
            partes.append('<p class="vazio">Nenhuma notícia encontrada agora.</p>')
        else:
            partes.append(cartao(itens[0], destaque=True))
            if len(itens) > 1:
                partes.append('<div class="grade">')
                partes += [cartao(it) for it in itens[1:MAX_ITENS]]
                partes.append('</div>')
        partes.append('</div>')
    partes.append('</section>')
    return "\n".join(partes)


CSS = """
:root {
  --fundo: #f5f6f8; --superficie: #ffffff; --texto: #1c1f26; --secundario: #6b7280;
  --acento: #2563eb; --borda: #e5e7eb; --sombra: 0 1px 3px rgba(0,0,0,.06); --foto: #e9ebef;
}
@media (prefers-color-scheme: dark) {
  :root { --fundo: #0f1115; --superficie: #181b22; --texto: #e8eaf0;
          --secundario: #9aa3b2; --acento: #60a5fa; --borda: #2a2f3a;
          --sombra: 0 1px 3px rgba(0,0,0,.4); --foto: #222631; }
}
* { box-sizing: border-box; }
body { margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
       background: var(--fundo); color: var(--texto); line-height: 1.45; }
nav { position: sticky; top: 0; z-index: 10; background: var(--superficie);
      border-bottom: 1px solid var(--borda); padding: 12px 20px; display: flex;
      gap: 18px; align-items: center; flex-wrap: wrap; }
nav .logo { font-weight: 700; margin-right: auto; }
nav a { color: var(--secundario); text-decoration: none; font-size: .95rem; }
nav a:hover { color: var(--acento); }
nav a.ativa { color: var(--acento); font-weight: 600; border-bottom: 2px solid var(--acento); padding-bottom: 2px; }
section.aba { display: none; }
section.aba.ativa { display: block; }
main { max-width: 1080px; margin: 0 auto; padding: 24px 20px 60px; }
.atualizado { color: var(--secundario); font-size: .85rem; margin: 0 0 24px; }
.resumo { background: var(--superficie); border: 1px solid var(--borda); border-radius: 14px;
          padding: 20px; margin-bottom: 28px; box-shadow: var(--sombra); }
.resumo h2 { margin: 0 0 12px; font-size: 1.1rem; }
.resumo ol { margin: 0; padding-left: 20px; }
.resumo li { margin-bottom: 8px; }
.resumo a { color: var(--texto); text-decoration: none; }
.resumo a:hover { color: var(--acento); }
section h2 { font-size: 1.4rem; margin: 0 0 16px; }
.subtopico { margin-bottom: 32px; }
.subtopico h3 { font-size: .8rem; text-transform: uppercase; letter-spacing: .06em;
                color: var(--secundario); margin: 0 0 10px; font-weight: 600; }
.card { display: flex; flex-direction: column; background: var(--superficie); border: 1px solid var(--borda);
        border-radius: 12px; overflow: hidden; margin-bottom: 12px; text-decoration: none;
        color: var(--texto); box-shadow: var(--sombra); transition: transform .12s, border-color .12s; }
.card:hover { transform: translateY(-2px); border-color: var(--acento); }
.card .foto { display: block; aspect-ratio: 16 / 9; background: var(--foto); overflow: hidden; }
.card .foto img { width: 100%; height: 100%; object-fit: cover; display: block; }
.card .texto { display: block; padding: 12px 14px 14px; }
.card .titulo { display: block; font-weight: 500; }
.card .meta { display: block; font-size: .76rem; color: var(--secundario); margin-bottom: 4px; }
.card.destaque { flex-direction: row; }
.card.destaque .foto { flex: 0 0 48%; aspect-ratio: auto; min-height: 220px; }
.card.destaque .texto { padding: 20px 22px; align-self: center; }
.card.destaque .titulo { font-size: 1.3rem; font-weight: 650; line-height: 1.3; }
.grade { display: grid; grid-template-columns: repeat(auto-fill, minmax(230px, 1fr)); gap: 12px; }
.grade .card { margin-bottom: 0; }
.vazio { color: var(--secundario); font-size: .9rem; font-style: italic; margin: 0; }
.capa { display: grid; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); gap: 14px; }
.capa .rotulo { display: block; font-size: .72rem; text-transform: uppercase; letter-spacing: .06em;
                color: var(--acento); font-weight: 600; margin-bottom: 2px; }
@media (max-width: 700px) {
  nav { padding: 10px 14px; gap: 14px; }
  main { padding: 18px 14px 40px; }
  .grade { grid-template-columns: 1fr 1fr; gap: 10px; }
  .card.destaque { flex-direction: column; }
  .card.destaque .foto { flex: none; aspect-ratio: 16 / 9; min-height: 0; }
  .card.destaque .texto { padding: 12px 14px 14px; align-self: stretch; }
  .card.destaque .titulo { font-size: 1.1rem; }
}
@media (max-width: 420px) { .grade { grid-template-columns: 1fr; } }
"""

SCRIPT = """
<script>
  function mostrarAba() {
    var id = (location.hash || '#inicio').slice(1);
    if (!document.getElementById(id)) id = 'inicio';
    document.querySelectorAll('section.aba').forEach(function (s) {
      s.classList.toggle('ativa', s.id === id);
    });
    document.querySelectorAll('nav a').forEach(function (a) {
      a.classList.toggle('ativa', a.getAttribute('href') === '#' + id);
    });
    window.scrollTo(0, 0);
  }
  document.querySelectorAll('nav a').forEach(function (a) {
    a.addEventListener('click', function (e) {
      e.preventDefault();
      history.replaceState(null, '', a.getAttribute('href'));
      mostrarAba();
    });
  });
  window.addEventListener('hashchange', mostrarAba);
  mostrarAba();
  window.addEventListener('load', function () { setTimeout(function () { window.scrollTo(0, 0); }, 0); });
</script>
"""


# ---------------------------------------------------------------- Principal
def main():
    destino = Path(__file__).with_name("noticias.html")
    if not esperar_internet():
        print("Sem internet; mantive a última versão do painel.")
        return

    # 1) Baixa cada feed uma única vez, em paralelo
    usados = {f for _, (_, subs) in SECOES.items() for _, fontes, _ in subs for f, _ in fontes}
    feeds = {}

    def baixar_feed(chave):
        ultimo_erro = None
        for url in F[chave]:
            try:
                itens = ler_feed(url)
                if itens:
                    return chave, itens
            except Exception as erro:
                ultimo_erro = erro
        print(f"Aviso: feed {chave} indisponível ({ultimo_erro or 'vazio'})")
        return chave, []

    with ThreadPoolExecutor(max_workers=8) as ex:
        for chave, itens in ex.map(baixar_feed, sorted(usados)):
            feeds[chave] = itens

    # 2) Monta cada subtema; se ficar vazio, usa o Google News como reserva
    coletados = {}
    ja_usados = set()
    for _, (_, subs) in SECOES.items():
        for nome, fontes, reserva in subs:
            itens = [it for f, palavras in fontes for it in feeds.get(f, []) if aceitavel(it, palavras)]
            if not itens:
                try:
                    itens = [it for it in google_news(reserva) if aceitavel(it, None)]
                except Exception as erro:
                    print(f"Aviso: Google News falhou para {nome} ({erro})")
            antiga = datetime.min.replace(tzinfo=timezone.utc)
            itens.sort(key=lambda it: it["data"] or antiga, reverse=True)
            itens = [it for it in remover_repetidos(itens) if it["link"] not in ja_usados][:MAX_ITENS]
            ja_usados.update(it["link"] for it in itens)
            coletados[nome] = itens

    if not any(coletados.values()):
        print("Nenhuma notícia carregada; mantive a última versão do painel.")
        return

    # 3) Notícias sem foto no feed: tenta a imagem de capa da própria página
    sem_foto = [it for itens in coletados.values() for it in itens
                if not it["imagem"] and "news.google" not in it["link"]]
    with ThreadPoolExecutor(max_workers=8) as ex:
        for it, img in zip(sem_foto, ex.map(lambda i: imagem_da_pagina(i["link"]), sem_foto)):
            it["imagem"] = img

    # 4) Aba Início: resumo + capa com o destaque de cada subtema
    destaques = []
    for _, (titulo_secao, subs) in SECOES.items():
        for nome, *_ in subs:
            if coletados[nome]:
                destaques.append((titulo_secao, nome, coletados[nome][0]))
    resumo = []
    por_secao = {}
    for sec, _, it in destaques:
        por_secao.setdefault(sec, []).append(it)
    for i in range(MAX_RESUMO):
        for lista in por_secao.values():
            if i < len(lista) and len(resumo) < MAX_RESUMO:
                resumo.append(lista[i])
    resumo_html = "".join(
        f'<li><a href="{html.escape(it["link"])}" target="_blank" rel="noopener">'
        f'{html.escape(it["titulo"])}</a></li>' for it in resumo)
    capa_html = "".join(
        cartao(it).replace('<span class="meta">',
                           f'<span class="rotulo">{html.escape(sec)} · {html.escape(nome)}</span>'
                           '<span class="meta">', 1)
        for sec, nome, it in destaques)

    secoes_html = "\n".join(
        gerar_secao(chave, titulo, subs, coletados) for chave, (titulo, subs) in SECOES.items())
    agora = datetime.now(FUSO).strftime("%d/%m/%Y às %H:%M")

    pagina = f"""<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Painel de notícias</title>
<style>{CSS}</style>
</head>
<body>
<nav>
  <span class="logo">Painel</span>
  <a href="#inicio">Início</a>
  <a href="#mundo">Mundo</a>
  <a href="#brasil">Brasil</a>
  <a href="#futebol">Futebol</a>
</nav>
<main>
  <p class="atualizado">Atualizado em {agora}</p>
  <section id="inicio" class="aba">
    <div class="resumo">
      <h2>Hoje em resumo</h2>
      <ol>{resumo_html}</ol>
    </div>
    <div class="capa">{capa_html}</div>
  </section>
  {secoes_html}
</main>
{SCRIPT}
</body>
</html>
"""
    destino.write_text(pagina, encoding="utf-8")
    print(f"Pronto: {destino}")


if __name__ == "__main__":
    main()
