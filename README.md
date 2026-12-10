# Banco de Dados 2 — Projeto Final

Base relacional de uma biblioteca (autores, livros, clientes e empréstimos) e
uma modelagem dimensional em esquema estrela para análise dos empréstimos.

## Estrutura

| Arquivo                 | Conteúdo                                                                  |
| ----------------------- | ------------------------------------------------------------------------- |
| `src/01-init.sql`       | Base relacional (OLTP): tabelas, FKs, índices, view e triggers            |
| `src/02-dw.sql`         | Modelagem dimensional (schema `dw`): dimensões, fato e procedure de carga |
| `src/99-seed.sql`       | Dados de exemplo e carga inicial do DW                                    |
| `src/03-consultas.sql`  | Consultas analíticas sobre o esquema estrela                              |
| `metabase/setup.py`     | Configura o Metabase pela API na subida dos containers                    |
| `metabase/dashboard.py` | Perguntas e layout do dashboard                                           |

## Como executar

```bash
docker compose up -d
docker compose logs -f metabase-setup   # termina com "Pronto: ..."
```

Depois acesse <http://localhost:3000> e entre com:

| E-mail              | Senha             |
| ------------------- | ----------------- |
| `admin@example.com` | `Biblioteca@2026` |

O dashboard **Empréstimos da biblioteca** abre direto após o login. Não há
configuração manual:

1. O Postgres executa `01-init.sql`, `02-dw.sql` e `99-seed.sql` ao criar o
   volume.
2. O serviço `metabase-setup` (`metabase/setup.py`) cria pela API o
   administrador, a conexão com o schema `dw`, as perguntas e o dashboard.

A primeira inicialização baixa as imagens (se necessário) e leva alguns
instantes. As portas `5432` e `3000` precisam estar livres.

> **Recomeçar do zero:** `docker compose down -v` apaga os volumes do banco e do
> Metabase. É necessário se eles foram criados antes desta automação (os scripts
> SQL só rodam em volume vazio e o Metabase pode já ter outro administrador).

Login e banco podem ser alterados pelas variáveis `MB_ADMIN_EMAIL`,
`MB_ADMIN_PASSWORD`, `POSTGRES_DB`, `POSTGRES_USER` e `POSTGRES_PASSWORD`.

Para rodar as consultas de `03-consultas.sql` no terminal:

```bash
docker compose exec -T db psql -U postgres -d iesp < src/03-consultas.sql
```

Após alterar dados na base relacional, atualize o DW com:

```sql
CALL dw.pr_carregar_dw();
```

## Dashboard (Metabase)

| Aba                  | Conteúdo                                                                            |
| -------------------- | ----------------------------------------------------------------------------------- |
| Visão geral          | Indicadores, evolução mensal, dia da semana e subtotais (`ROLLUP`)                  |
| Atrasos e devoluções | Faixas de atraso e mês do empréstimo × mês da devolução (`dim_data` em dois papéis) |
| Livros e autores     | Top 10, ranking (`RANK`), autores mais populares e autor × ano (`CUBE`)             |

O filtro **Ano** vale para todos os cards. As consultas ficam em `metabase/dashboard.py`, adaptadas de
`src/03-consultas.sql`. Depois de editá-las, rode
`docker compose up -d metabase-setup`: perguntas e dashboard são atualizados
pelo nome, e ajustes de layout feitos na interface são sobrescritos.

## Modelagem dimensional

```mermaid
erDiagram
	dim_livro ||--o{ fato_emprestimos : "livro_id"
	dim_cliente ||--o{ fato_emprestimos : "cliente_id"
	dim_data ||--o{ fato_emprestimos : "data_emprestimo"
	dim_data ||--o{ fato_emprestimos : "data_prevista"
	dim_data |o--o{ fato_emprestimos : "data_devolucao"

	fato_emprestimos {
		int emprestimo_id PK "dimensão degenerada"
		int livro_id FK
		int cliente_id FK
		date data_emprestimo FK
		date data_prevista FK
		date data_devolucao FK "NULL se em aberto"
		smallint qtd_emprestimos "sempre 1"
		smallint qtd_devolvidos "0 ou 1"
		smallint qtd_atrasados "0 ou 1"
		int dias_emprestado
		int dias_atraso
		text faixa_atraso "em aberto, no prazo, 1-7 dias, >7 dias"
	}

	dim_livro {
		int livro_id PK
		varchar livro_nome
		int autor_id "autor desnormalizado"
		varchar autor_nome
	}

	dim_cliente {
		int cliente_id PK
		varchar cliente_nome
	}

	dim_data {
		date data PK
		int ano
		int mes
		text mes_nome
		int dia_semana "ISO: 1 = segunda"
		text dia_semana_nome
	}
```

As relações são lógicas: materialized views não aceitam PK/FK, então as chaves
são garantidas por `UNIQUE INDEX` e a integridade referencial é herdada da base
relacional.

### Decisões

- **Fato de snapshot acumulativo, grão de 1 linha por empréstimo.** Cada
  empréstimo tem marcos (empréstimo, devolução prevista, devolução) que são
  preenchidos a cada carga.
- **Materialized views + procedure de carga.** Os dados ficam gravados como num
  DW (diferente de uma view comum) e a carga é um `REFRESH`, sem código de ETL.
  Tabelas físicas permitiriam PK/FK declaradas, mas exigiriam DDL e `INSERT`
  duplicados.
- **Esquema estrela.** O autor é atributo de `dim_livro` (cada livro tem um
  único autor). Uma `dim_autor` ligada a `dim_livro` tornaria o modelo um floco
  de neve, sem ganho analítico.
- **`dim_data` role-playing.** A mesma dimensão é usada em três papéis na fato.
  `data_devolucao` é `NULL` para empréstimos em aberto (consultas usam
  `LEFT JOIN`); a alternativa seria uma linha "não devolvido" com data
  sentinela (ex.: `9999-12-31`).
- **Chave da `dim_data` é a própria `DATE`.** Ocupa o mesmo espaço de um `INT`
  no Postgres e dispensa conversão na fato.
- **Chaves naturais, SCD tipo 1.** O `REFRESH` reconstrói as dimensões com o
  estado atual da base: se um nome muda, o histórico passa a mostrar o novo nome.
- **Medidas aditivas.** Indicadores são `SMALLINT` 0/1 para permitir `SUM`
  (contagens) e taxas (`SUM(qtd_atrasados) / SUM(qtd_emprestimos)`).
- **Datas no fuso `America/Recife`**, independente do fuso da sessão.

### Medidas da fato

| Coluna            | Significado                                                                                                                               |
| ----------------- | ----------------------------------------------------------------------------------------------------------------------------------------- |
| `qtd_emprestimos` | Sempre 1; `SUM` conta empréstimos                                                                                                         |
| `qtd_devolvidos`  | 1 se já devolvido                                                                                                                         |
| `qtd_atrasados`   | 1 se devolvido após o prazo ou ainda aberto e vencido                                                                                     |
| `dias_emprestado` | (devolução ou hoje) − data do empréstimo                                                                                                  |
| `dias_atraso`     | Dias além do prazo: (devolução ou hoje) − data prevista, mínimo 0                                                                         |
| `faixa_atraso`    | Atributo: `em aberto`, `no prazo`, `1-7 dias`, `>7 dias`. Abertos ficam em `em aberto` mesmo se vencidos (nesse caso `qtd_atrasados = 1`) |

### Consultas de exemplo (`03-consultas.sql`)

1. Empréstimos e taxa de atraso por ano e mês com subtotais (`ROLLUP`, drill-down na hierarquia ano > mês).
2. Empréstimos por autor e ano em todas as combinações (`CUBE`).
3. Mês do empréstimo × mês da devolução: `dim_data` usada em dois papéis na mesma consulta (`LEFT JOIN` no papel de devolução).
4. Ranking de livros mais emprestados (`RANK() OVER`).
5. Distribuição por faixa de atraso; a média de dias emprestado considera só os devolvidos.
6. Autores mais populares em um período (2025), mostrando que o autor dentro de `dim_livro` atende a análise.

### Dados de exemplo

O seed gera uma massa de dados para análise:

- 30 autores e 80 livros da literatura brasileira;
- 50 clientes;
- cerca de 9.500 empréstimos de 2020 até a data de execução, gerados em sequência para cada livro (sem sobreposição, respeitando o limite de um empréstimo aberto por livro).

Na geração dos empréstimos:

- Cada livro tem uma popularidade aleatória, que define o intervalo entre um empréstimo e outro.
- Clientes são sorteados com viés, então há leitores frequentes e eventuais.
- Cerca de 75% das devoluções ocorrem em até 8 dias; as demais têm atrasos curtos ou longos.
- Em janeiro, fevereiro, julho e dezembro (férias) o movimento é menor.
- Os empréstimos que ainda não terminaram até a data de execução ficam em aberto.
- A geração usa `setseed`, então os dados se repetem entre execuções. As datas finais dependem do dia em que o script roda.

### Limitações

- Medidas de empréstimos em aberto (`dias_emprestado`, `dias_atraso`,
  `qtd_atrasados`) usam a data do momento da carga.
- `dim_data` cobre de 2020 a 2030.
