"""Perguntas e layout do dashboard, adaptados de src/03-consultas.sql.

Diferenças para o arquivo original: filtro opcional de ano
(`[[... {{ano}}]]`), rótulos nas linhas de subtotal e colunas prontas para
gráfico.
"""

from datetime import date

DASHBOARD_NAME = "Empréstimos da biblioteca"
DASHBOARD_DESCRIPTION = "Análises sobre o esquema estrela (schema dw)."
YEARS = list(range(2020, date.today().year + 1))

FROM_FATO_DATA = """
FROM dw.fato_emprestimos AS f
JOIN dw.dim_data AS d ON d.data = f.data_emprestimo"""

FROM_FATO_LIVRO_DATA = """
FROM dw.fato_emprestimos AS f
JOIN dw.dim_livro AS l ON l.livro_id = f.livro_id
JOIN dw.dim_data AS d ON d.data = f.data_emprestimo"""

WHERE_ANO = "\n[[WHERE d.ano = {{ano}}]]"

TAXA_ATRASO = (
    "round(sum(f.qtd_atrasados)::NUMERIC / sum(f.qtd_emprestimos) * 100, 1)"
)

TITLES = {
    "ano": "Ano",
    "mes": "Mês",
    "emprestimos": "Empréstimos",
    "atrasados": "Atrasados",
    "taxa_atraso_pct": "Taxa de atraso (%)",
    "em_aberto": "Em aberto",
    "autor_nome": "Autor",
    "livro_nome": "Livro",
    "mes_emprestimo": "Mês do empréstimo",
    "mes_devolucao": "Mês da devolução",
    "devolucao": "Devolução",
    "posicao": "Posição",
    "dias_emprestado": "Dias emprestado",
    "faixa_atraso": "Faixa de atraso",
    "media_dias_emprestado": "Média de dias emprestado",
    "media_dias_atraso": "Média de dias de atraso",
    "leitores_distintos": "Leitores distintos",
    "dia_semana_nome": "Dia da semana",
}


def settings(**extra):
    columns = {
        f'["name","{name}"]': {"column_title": title}
        for name, title in TITLES.items()
    }
    return {"column_settings": columns, **extra}


def axes(dimensions, metrics, **extra):
    return settings(**{
        "graph.dimensions": dimensions,
        "graph.metrics": metrics,
        "graph.x_axis.title_text": TITLES.get(dimensions[0], ""),
        # Com duas métricas cada eixo usa o título da própria série.
        **(
            {"graph.y_axis.title_text": TITLES[metrics[0]]}
            if len(metrics) == 1 else {}
        ),
        **extra,
    })


def series(**names):
    return {key: {"title": TITLES[key], **value} for key, value in names.items()}


CARDS = [
    {
        "name": "Total de empréstimos",
        "display": "scalar",
        "sql": "SELECT sum(f.qtd_emprestimos) AS emprestimos"
        + FROM_FATO_DATA + WHERE_ANO,
        "settings": settings(),
    },
    {
        "name": "Empréstimos em aberto",
        "display": "scalar",
        "sql": "SELECT sum(f.qtd_emprestimos) - sum(f.qtd_devolvidos) AS em_aberto"
        + FROM_FATO_DATA + WHERE_ANO,
        "settings": settings(),
    },
    {
        "name": "Taxa de atraso (%)",
        "display": "scalar",
        "sql": f"SELECT {TAXA_ATRASO} AS taxa_atraso_pct"
        + FROM_FATO_DATA + WHERE_ANO,
        "settings": settings(),
    },
    {
        "name": "Empréstimos e taxa de atraso por mês",
        "display": "combo",
        "sql": f"""SELECT
\tdate_trunc('month', d.data)::DATE AS mes,
\tsum(f.qtd_emprestimos) AS emprestimos,
\t{TAXA_ATRASO} AS taxa_atraso_pct"""
        + FROM_FATO_DATA + WHERE_ANO + "\nGROUP BY 1\nORDER BY 1",
        "settings": axes(
            ["mes"],
            ["emprestimos", "taxa_atraso_pct"],
            series_settings=series(
                emprestimos={"display": "bar", "axis": "left"},
                taxa_atraso_pct={"display": "line", "axis": "right"},
            ),
        ),
    },
    {
        "name": "Subtotais por ano e mês (ROLLUP)",
        "description": "Drill-down na hierarquia ano > mês.",
        "display": "table",
        "sql": f"""SELECT
\tcoalesce(d.ano::TEXT, 'Total geral') AS ano,
\tCASE
\t\tWHEN grouping(d.ano) = 1 THEN ''
\t\tWHEN grouping(d.mes) = 1 THEN 'Subtotal'
\t\tELSE lpad(d.mes::TEXT, 2, '0')
\tEND AS mes,
\tsum(f.qtd_emprestimos) AS emprestimos,
\tsum(f.qtd_atrasados) AS atrasados,
\t{TAXA_ATRASO} AS taxa_atraso_pct"""
        + FROM_FATO_DATA + WHERE_ANO
        + "\nGROUP BY rollup (d.ano, d.mes)\nORDER BY d.ano, d.mes",
        "settings": settings(),
    },
    {
        "name": "Empréstimos por dia da semana",
        "display": "bar",
        "sql": "SELECT d.dia_semana_nome, sum(f.qtd_emprestimos) AS emprestimos"
        + FROM_FATO_DATA + WHERE_ANO
        + "\nGROUP BY d.dia_semana, d.dia_semana_nome\nORDER BY d.dia_semana",
        "settings": axes(["dia_semana_nome"], ["emprestimos"]),
    },
    {
        "name": "Distribuição por faixa de atraso",
        "display": "pie",
        "sql": "SELECT f.faixa_atraso, sum(f.qtd_emprestimos) AS emprestimos"
        + FROM_FATO_DATA + WHERE_ANO
        + "\nGROUP BY f.faixa_atraso\nORDER BY emprestimos DESC",
        "settings": settings(**{
            "pie.dimension": "faixa_atraso",
            "pie.metric": "emprestimos",
        }),
    },
    {
        "name": "Médias de dias por faixa de atraso",
        "description": "Dias emprestado considera só os devolvidos.",
        "display": "table",
        "sql": """SELECT
\tf.faixa_atraso,
\tsum(f.qtd_emprestimos) AS emprestimos,
\tround(avg(f.dias_emprestado) FILTER (WHERE f.qtd_devolvidos = 1), 1)
\t\tAS media_dias_emprestado,
\tround(avg(f.dias_atraso), 1) AS media_dias_atraso"""
        + FROM_FATO_DATA + WHERE_ANO
        + "\nGROUP BY f.faixa_atraso\nORDER BY emprestimos DESC",
        "settings": settings(),
    },
    {
        "name": "Quando os empréstimos são devolvidos",
        "description": "Mês da devolução em relação ao mês do empréstimo.",
        "display": "bar",
        "sql": """SELECT
\tmake_date(de.ano, de.mes, 1) AS mes_emprestimo,
\tCASE (dd.ano * 12 + dd.mes) - (de.ano * 12 + de.mes)
\t\tWHEN 0 THEN 'mesmo mês'
\t\tWHEN 1 THEN 'mês seguinte'
\t\tELSE CASE WHEN dd.data IS NULL THEN 'em aberto' ELSE '2 meses ou mais' END
\tEND AS devolucao,
\tsum(f.qtd_emprestimos) AS emprestimos
FROM dw.fato_emprestimos AS f
JOIN dw.dim_data AS de ON de.data = f.data_emprestimo
LEFT JOIN dw.dim_data AS dd ON dd.data = f.data_devolucao
[[WHERE de.ano = {{ano}}]]
GROUP BY 1, 2
ORDER BY 1, 2""",
        "settings": axes(
            ["mes_emprestimo", "devolucao"],
            ["emprestimos"],
            **{"stackable.stack_type": "stacked"},
        ),
    },
    {
        "name": "Mês do empréstimo x mês da devolução",
        "description": "dim_data usada em dois papéis na mesma consulta.",
        "display": "table",
        "sql": """SELECT
\tde.ano || '-' || lpad(de.mes::TEXT, 2, '0') AS mes_emprestimo,
\tcoalesce(dd.ano || '-' || lpad(dd.mes::TEXT, 2, '0'), 'em aberto')
\t\tAS mes_devolucao,
\tsum(f.qtd_emprestimos) AS emprestimos
FROM dw.fato_emprestimos AS f
JOIN dw.dim_data AS de ON de.data = f.data_emprestimo
LEFT JOIN dw.dim_data AS dd ON dd.data = f.data_devolucao
[[WHERE de.ano = {{ano}}]]
GROUP BY mes_emprestimo, mes_devolucao
ORDER BY mes_emprestimo, mes_devolucao""",
        "settings": settings(),
    },
    {
        "name": "Top 10 livros",
        "display": "row",
        "sql": "SELECT l.livro_nome, sum(f.qtd_emprestimos) AS emprestimos"
        + FROM_FATO_LIVRO_DATA + WHERE_ANO
        + "\nGROUP BY l.livro_nome, l.autor_nome"
        + "\nORDER BY emprestimos DESC, l.livro_nome\nLIMIT 10",
        "settings": axes(["livro_nome"], ["emprestimos"]),
    },
    {
        "name": "Ranking dos livros (RANK)",
        "display": "table",
        "sql": """SELECT
\trank() OVER (ORDER BY sum(f.qtd_emprestimos) DESC) AS posicao,
\tl.livro_nome,
\tl.autor_nome,
\tsum(f.qtd_emprestimos) AS emprestimos,
\tsum(f.dias_emprestado) AS dias_emprestado"""
        + FROM_FATO_LIVRO_DATA + WHERE_ANO
        + "\nGROUP BY l.livro_nome, l.autor_nome\nORDER BY posicao, l.livro_nome",
        "settings": settings(),
    },
    {
        "name": "Autores mais populares",
        "display": "table",
        "sql": """SELECT
\trank() OVER (ORDER BY sum(f.qtd_emprestimos) DESC) AS posicao,
\tl.autor_nome,
\tsum(f.qtd_emprestimos) AS emprestimos,
\tcount(DISTINCT f.cliente_id) AS leitores_distintos"""
        + FROM_FATO_LIVRO_DATA + WHERE_ANO
        + "\nGROUP BY l.autor_nome\nORDER BY posicao, l.autor_nome",
        "settings": settings(),
    },
    {
        "name": "Autor x ano (CUBE)",
        "description": "Todas as combinações, com totais por autor e por ano.",
        "display": "table",
        "sql": """SELECT
\tCASE WHEN grouping(l.autor_nome) = 1 THEN 'Total' ELSE l.autor_nome END
\t\tAS "Autor",
\tCASE WHEN grouping(d.ano) = 1 THEN 'Total' ELSE d.ano::TEXT END AS ano,
\tsum(f.qtd_emprestimos) AS emprestimos"""
        + FROM_FATO_LIVRO_DATA + WHERE_ANO
        + "\nGROUP BY cube (l.autor_nome, d.ano)"
        # A tabela dinâmica segue a ordem de chegada: totais por último.
        + "\nORDER BY grouping(l.autor_nome), l.autor_nome, grouping(d.ano), d.ano",
        "settings": settings(**{
            "table.pivot": True,
            "table.pivot_column": "ano",
            "table.cell_column": "emprestimos",
        }),
    },
]

# (pergunta ou texto, coluna, linha, largura, altura) numa grade de 24 colunas.
TABS = [
    ("Visão geral", [
        ("Total de empréstimos", 0, 0, 8, 3),
        ("Empréstimos em aberto", 8, 0, 8, 3),
        ("Taxa de atraso (%)", 16, 0, 8, 3),
        ("Empréstimos e taxa de atraso por mês", 0, 3, 24, 7),
        ("Empréstimos por dia da semana", 0, 10, 12, 8),
        ("Subtotais por ano e mês (ROLLUP)", 12, 10, 12, 8),
    ]),
    ("Atrasos e devoluções", [
        ("Distribuição por faixa de atraso", 0, 0, 10, 7),
        ("Médias de dias por faixa de atraso", 10, 0, 14, 7),
        ("Quando os empréstimos são devolvidos", 0, 7, 24, 8),
        (
            "**Role-playing:** a `dim_data` aparece duas vezes, como data do "
            "empréstimo e como data da devolução (`LEFT JOIN`).",
            0, 15, 24, 2,
        ),
        ("Mês do empréstimo x mês da devolução", 0, 17, 24, 8),
    ]),
    ("Livros e autores", [
        ("Top 10 livros", 0, 0, 12, 9),
        ("Ranking dos livros (RANK)", 12, 0, 12, 9),
        ("Autores mais populares", 0, 9, 24, 8),
        ("Autor x ano (CUBE)", 0, 17, 24, 10),
    ]),
]
