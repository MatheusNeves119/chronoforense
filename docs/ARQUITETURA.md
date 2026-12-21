# Arquitetura do ChronoForense

## Visão geral

```
navegador (frontend/, ES modules)          CLI (app.cli)
        │  HTTP 127.0.0.1                        │
        ▼                                        ▼
  FastAPI (app.main + app.api.*) ───────► core.pipeline ──► SQLite (data/chronoforense.db)
        │                                        │
        │                                        ├─► data/evidence/<sha[:2]>/<sha>   (cópias somente leitura)
        └─► exporters (CSV, KML, relatório)      └─► data/manifests/casoNNNN_ingestaoNNNN.json + .sha256
```

O servidor só atende requisições cujo `Host` seja `127.0.0.1`, `localhost` ou `[::1]` (proteção contra DNS
rebinding) e envia `Content-Security-Policy` restritiva (`default-src 'self'`, sem scripts inline). As únicas origens
externas permitidas são `unpkg.com` (Leaflet, com Subresource Integrity) e `tile.openstreetmap.org`, ambas usadas
apenas quando o perito ativa o mapa online, depois de um aviso de que as requisições revelam a região investigada.

## Fluxo de ingestão

1. **Leitura segura** (`core.ingestion`)
   - Arquivos, pastas e `.zip` (até 2 níveis de aninhamento) são enumerados sem extrair nada para o disco.
   - Nomes de membros passam por `safe_member_name`: caminhos absolutos, letras de unidade, `..` e NUL são recusados
     com alerta `zip_slip`.
   - Limites: tamanho por arquivo, volume total descompactado, número de entradas e taxa de compressão
     (`zip_bomb`). Links simbólicos e entradas criptografadas são ignorados com alerta.
   - No upload pela interface, cada arquivo é gravado na área temporária com nome numérico; o caminho enviado pelo
     cliente só é usado, depois de validado, como nome lógico.
2. **Hash e custódia** (`core.hashing`, `core.pipeline.store_evidence`)
   - SHA-256 do conteúdo.
   - Cópia de trabalho endereçada pelo hash e marcada como somente leitura.
   - Ao final, manifesto JSON canônico (arquivos, tamanhos, hashes, datas de modificação, parser, codificação,
     eventos, alertas) e um `.sha256` no formato do `sha256sum`.
3. **Triagem de conteúdo**
   - Assinaturas binárias (`regf`, `ElfFile`, `SQLite format 3`, `bplist00`, imagens) geram alerta e o arquivo não é
     interpretado.
   - `.LOG1`/`.LOG2` não vazios ao lado de uma hive geram o alerta `hive_suja`.
   - Texto é decodificado por BOM → UTF-8 → heurística UTF-16LE → CP1252.
4. **Dispositivo**: primeira pasta não genérica do caminho relativo (a pasta raiz comum é removida e, se for a única
   referência, vira o nome do dispositivo).
5. **Parser** (`parsers/`)
   - Cada classe registrada calcula `detect(caminho, início do texto)`; vence a maior pontuação, e o parser
     genérico é o fallback.
   - O parser devolve `Record`s (linha, texto, `ParsedTime`, tradução opcional), `Fact`s (metadados sem horário, como
     IMEI e versão do sistema), alertas e, quando houver, o fuso detectado no próprio artefato.
6. **Tempo** (`core.timestamps`): ver a seção abaixo.
7. **Enriquecimento**
   - Marcadores (`core.classifier`).
   - Ação do usuário × evento do sistema.
   - Tradução (`core.translator`).
   - Coordenada GNSS.
   - Identificadores (`core.entities`), extraídos de registros e fatos.
8. **Gravação** em lote numa única transação (ou a ingestão entra inteira, ou não entra), seguida da indexação FTS5.

As ingestões rodam numa fila de um único trabalhador (`core.jobs`); a interface acompanha o progresso por
`GET /api/jobs/{id}`.

## Modelo de tempo

Todo instante é armazenado como milissegundos UTC (`events.ts_utc`). A coluna `time_source` registra a origem:

| Código | Origem | Tratamento |
|---|---|---|
| 0 | sem fuso no log | o horário de parede fica em `events.wall`; o UTC é calculado com o fuso efetivo |
| 1 | fuso explícito (`Z`, `UTC`, `±hh:mm`) | convertido diretamente |
| 2 | FILETIME do Windows | 100 ns desde 1601-01-01 UTC |
| 3 | Mac Absolute Time | segundos desde 2001-01-01 UTC |
| 4 | Unix epoch | s ou ms desde 1970-01-01 UTC; só aceito com rótulo (`ts=`, `epoch`, `timestamp`…) |
| 5 | ancorado | `nowRTC` + deslocamento relativo do Android ou `nowRTC − tempo desde ativação` |

**Fuso efetivo** para registros sem fuso, em ordem de prioridade:
1. Fuso manual do dispositivo.
2. Fuso detectado nos artefatos: `TimeZone` do `ideviceinfo` ou `TimeZoneKeyName` do RegRipper, mapeado para IANA.
3. Fuso de origem do caso.

Ao alterar qualquer um deles, `database.renormalize` recalcula apenas os eventos de código 0. A conversão usa
`zoneinfo` com `tzdata`, o que respeita o histórico de horário de verão (por exemplo, `America/Sao_Paulo` em UTC−02
até fevereiro de 2019).

**Ano ausente** (syslog `Mar 14 18:20:01`, logcat `03-14 18:02:10.004`), nesta ordem:
1. Ano predominante no próprio arquivo, com no mínimo 20 amostras.
2. Ano predominante nos demais arquivos do dispositivo.
3. Ano no nome do arquivo.
4. Data de modificação.
5. Ano corrente.

A base usada fica em `sources.year_basis`, os eventos são marcados com `year_inferred = 1` e um alerta é emitido
quando a sequência atravessa a virada de ano.

## Esquema SQLite

| Tabela | Conteúdo |
|---|---|
| `cases` | nome, descrição, fuso de origem padrão |
| `devices` | por caso: nome, tipo, `detected_tz`, `source_tz` (manual) |
| `ingests` | início/fim, totais, caminho e SHA-256 do manifesto |
| `sources` | arquivo: caminho lógico, SHA-256, tamanho, modificação, parser, codificação, situação, base do ano, nº de eventos |
| `events` | `ts_utc`, `wall`, `time_source`, `year_inferred`, `is_user`, `tags` (bitmask), `category`, `translation`, `generic`, `raw`, `line_no`, `lat`, `lon` |
| `events_fts` | FTS5 *external content* sobre `raw` e `translation` (`unicode61 remove_diacritics 2`) |
| `entities` | identificadores únicos por caso (`kind`, `value`) |
| `entity_hits` | ocorrência de entidade por dispositivo/fonte; `event_id` nulo quando veio de um fato (sem horário) |
| `facts` | metadados sem horário (IMEI, versão do SO, contas, apps instalados…) |
| `alerts` | nível (`critico`/`aviso`/`info`), código, mensagem, arquivo |
| `bookmarks` | favoritos com rótulo e anotação do perito |

Índices: `(case_id, ts_utc)`, `(device_id, ts_utc)`, `(source_id, line_no)` e índice parcial de eventos com coordenada.
O banco usa WAL e `foreign_keys = ON`; excluir um caso remove tudo em cascata (as cópias de trabalho e os manifestos
em `data/` são preservados).

## Tradução

`core.translator` aplica grupos de regras em ordem fixa:

> veículo/drone/smartwatch → Windows → biometria → apps → segurança → rede → sistema → energia → erros →
> localização → mídia

Cada grupo tem um filtro barato que evita testar regras irrelevantes. As regras seguem dois princípios:

- **não inventar**: valores e códigos sem documentação oficial são reproduzidos literalmente (`(código: X)`);
- **ser honesto quando não há regra**: `Evento técnico sem tradução específica (marcador: …)`, categoria
  "Não traduzido" e `generic = 1`, o que permite medir a cobertura.

## Correlação e escala de vínculos

Para cada identificador presente em dois ou mais dispositivos (`core.correlation`):

| Identificador | Peso base | Motivo |
|---|---|---|
| IMEI (Luhn válido), UDID, serial USB, MAC administrado globalmente | 3 | atribuídos pelo fabricante, tendem a ser únicos |
| e-mail, telefone | 2 | associam conta/linha, não um aparelho |
| nome de aparelho, IP privado, coordenada (4 casas ≈ 11 m) | 1 | editáveis, reutilizados ou apenas indicativos de proximidade |

Ajustes:
- MAC com bit LAA (aleatório/privado) cai para 1.
- IP público sobe para 2.
- **Co-ocorrência temporal**: +1 se o identificador aparece em dispositivos distintos com diferença menor ou igual à
  janela (padrão ±5 min).

Classificação: **FORTE** ≥ 3 · **MODERADO** = 2 · **FRACO** ≤ 1. Cada vínculo traz a justificativa textual (peso,
ajustes, menor distância temporal, quantidade de dispositivos). A matriz entre dispositivos mostra, por par, o vínculo
mais forte e quantos existem.

A escala mede a **força do identificador comum**, não a autoria: um vínculo FORTE indica que os registros citam o
mesmo aparelho ou componente, e não quem o usava.

## Formatos de exportação

### CSV

Características do arquivo:
- UTF-8 com BOM (abre corretamente no Excel).
- Separador `;` e quebra de linha CRLF.
- SHA-256 do arquivo gerado devolvido no cabeçalho `X-Content-SHA256` e mostrado na barra de status.

| Coluna | Descrição |
|---|---|
| `id_evento` | identificador interno |
| `data_hora_local`, `fuso_exibicao`, `deslocamento_utc` | horário no fuso escolhido e deslocamento naquele instante |
| `data_hora_utc` | ISO 8601 com `Z` |
| `dispositivo`, `tipo`, `categoria`, `marcadores` | classificação |
| `traducao`, `evento_original` | texto traduzido e linha original |
| `arquivo_origem`, `sha256_origem`, `linha` | rastreabilidade até o byte original |
| `ano_inferido`, `fonte_do_horario` | transparência sobre a reconstrução temporal |
| `latitude`, `longitude`, `favorito` | extras |

Campos de texto iniciados por `=`, `+`, `-`, `@`, TAB ou CR recebem um apóstrofo no início para impedir a execução de
fórmulas (*CSV injection*). A linha original íntegra continua disponível na cópia de trabalho, verificável pelo hash.

### KML

KML 2.2 (OGC 07-147r2):
- Um `Folder` por dispositivo.
- Um `Placemark` por posição, com `TimeStamp` e coordenadas `longitude,latitude,0`.
- Um `LineString` com `TimeSpan` ligando as posições de cada dispositivo em ordem cronológica.
- O conteúdo é escapado pelo `ElementTree`.

### Relatório

`report.html` é autocontido, sem scripts. `report.json` traz os mesmos dados estruturados:
- resumo do caso e ingestões, com SHA-256 dos manifestos;
- dispositivos, fatos e alertas;
- vínculos com justificativa, favoritos;
- notas de método.

## API

Documentação interativa em `/api/docs`. Principais rotas:

| Método e rota | Uso |
|---|---|
| `GET/POST /api/cases`, `GET/PATCH/DELETE /api/cases/{id}` | casos (PATCH de `source_tz` recalcula eventos) |
| `PATCH /api/cases/{id}/devices/{device_id}` | fuso manual do dispositivo |
| `POST /api/cases/{id}/ingest` → `GET /api/jobs/{job}` | upload e progresso |
| `GET /api/cases/{id}/tree`, `/alerts`, `/sources`, `/facts` | árvore e metadados |
| `GET /api/cases/{id}/events` | paginação, ordenação e filtros (`q`, `kind`, `devices`, `sources`, `tags`, `category`, `start`, `end`, `bookmarked`, `entity`) |
| `GET /api/cases/{id}/events/position` | posição de um evento na ordenação cronológica do filtro |
| `GET /api/cases/{id}/histogram` | contagem por intervalo (usuário/sistema) |
| `GET /api/cases/{id}/geo` | eventos com coordenada (mapa) |
| `GET /api/meta` | fusos, categorias e marcadores disponíveis |
| `GET /api/events/{id}` | detalhe + linhas vizinhas no arquivo original |
| `GET /api/events/{id}/neighbors?minutes=N` | eventos de todos os dispositivos em ±N min |
| `GET /api/cases/{id}/links?window=N` | vínculos e matriz |
| `GET/POST /api/cases/{id}/bookmarks`, `PATCH/DELETE /api/bookmarks/{id}` | favoritos |
| `GET /api/cases/{id}/export/csv`, `/export/kml`, `/export/report.{html,json}`, `/manifests/{ingest}` | exportação |
