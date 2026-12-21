# ChronoForense

Linha do tempo forense unificada a partir de logs de múltiplos dispositivos (celular Android, iPhone,
computador Windows, central multimídia veicular, drone e smartwatch), com normalização de fuso horário,
tradução dos registros para linguagem comum, correlação entre aparelhos e exportação auditável.

Ferramenta desenvolvida como artefato prático do Trabalho de Conclusão de Curso
**"Análise de logs de múltiplos dispositivos e seus impactos na reconstrução de eventos e investigação de ilícitos"**.

| | |
|---|---|
| Autor | Matheus Henrique Ferreira Neves |
| Orientador | Prof. Dr. João Benedito dos Santos Junior |
| Instituição | PUC Minas, Campus Poços de Caldas · Laboratório CyberOne |
| Ano | 2026 |

> Todo o processamento é local: o servidor escuta apenas em `127.0.0.1` e nenhuma evidência sai do computador.

## Funcionalidades

- **Ingestão** de arquivos, pastas e `.zip` (inclusive aninhados), com proteção contra *Zip Slip*, *zip bombs*,
  links simbólicos e entradas criptografadas; detecção de binários (hives do registro, `.evtx`, SQLite, bplist) e de
  hives "sujas" (`.LOG1`/`.LOG2` não aplicados); decodificação UTF-8/UTF-16/CP1252.
- **Cadeia de custódia**: SHA-256 de cada arquivo, cópia de trabalho somente leitura endereçada pelo hash e manifesto
  JSON por ingestão, acompanhado do próprio `.sha256`.
- **Tempo**: todos os instantes em UTC; suporte a ISO 8601 com/sem fuso, syslog e logcat sem ano, FILETIME do Windows,
  Mac Absolute Time, Unix (s/ms), EXIF e tempos relativos do Android ancorados em `nowRTC`/`nowELAPSED`.
  Logs sem fuso são interpretados no fuso do dispositivo (detectado ou manual) ou do caso, via `zoneinfo`/`tzdata`
  (inclusive o horário de verão brasileiro histórico) e podem ser recalculados a qualquer momento.
  O ano ausente é inferido e a base da inferência fica registrada.
- **Parsers** dedicados: Android (dumpsys, logcat), iOS (idevicesyslog, ideviceinfo, ideviceinstaller, `.ips`),
  Windows (saída texto do RegRipper), veículo, drone e smartwatch, além de um parser genérico.
- **Tradução** de cada linha para o que ela significa ("Ignição ligada", "Wi-Fi: desconectou de …"), sem inventar:
  códigos sem documentação oficial aparecem literalmente (`(código: M)`) e linhas sem regra recebem um aviso honesto.
- **Correlação** entre dispositivos por identificadores compartilhados (IMEI, UDID, serial USB, MAC, e-mail,
  telefone, nome, IP, coordenada) com escala **FORTE / MODERADO / FRACO** e justificativa por vínculo.
- **Interface** no estilo de estações forenses (árvore do caso, histograma com seleção de intervalo, tabela virtualizada
  para milhões de linhas, visualizador com abas Tradução / Contexto bruto / Correlação ±N min / Metadados e hash),
  favoritos com anotações e mapa offline (OpenStreetMap só quando o perito ativa).
- **Exportação**: CSV (UTF-8 com BOM, origem, linha e hash por registro), KML 2.2 (OGC 07-147r2), relatório HTML/JSON.

## Instalação e execução

Requisito: Python 3.11 ou superior.

**Windows**: execute `run.bat` (cria `.venv`, instala dependências e abre o navegador).

**Linux/macOS**:

```sh
chmod +x run.sh
./run.sh
```

**Manual**:

```sh
python -m venv .venv
.venv/bin/pip install -r requirements.txt        # Windows: .venv\Scripts\pip
PYTHONPATH=backend python -m app.cli serve --open # Windows (PowerShell): $env:PYTHONPATH="backend"
```

A interface fica em <http://127.0.0.1:8765/> e a documentação da API em <http://127.0.0.1:8765/api/docs>.
Os dados do caso ficam em `data/` (configurável por `CHRONOFORENSE_DATA`).

### Dados de demonstração

```sh
PYTHONPATH=backend python -m app.cli sample --ingest
```

Gera em `sample_data/` um caso **sintético e anônimo** (identificadores fictícios, e-mails `@example.com`) com sete
fontes que se cruzam: o celular pareia com o carro, recebe ligação de um iPhone, o carro chega a uma praça onde um drone
decola minutos depois, o relógio perde o Bluetooth quando o celular sai, e o notebook guarda o mesmo roteador e o mesmo
pendrive visto no carro.

## Organização das evidências

Cada pasta de primeiro nível vira um **dispositivo**:

```
coleta/
├── android/      logcat, bugreport/dumpsys
├── iphone/       idevicesyslog, ideviceinfo, ideviceinstaller, CrashReports/*.ips
├── windows/      saídas do RegRipper (rip_SYSTEM.txt, rip_SOFTWARE.txt, rip_SAM.txt, rip_NTUSER.txt…)
├── veiculo/      logs da central multimídia/TCU
├── drone/        registros de voo
└── relogio/      logs do smartwatch
```

Hives do registro (`SYSTEM`, `NTUSER.DAT`…) e bancos SQLite não são lidos diretamente: a ferramenta alerta e
orienta a processá-los (RegRipper, sqlite3) e importar a saída em texto.

## Linha de comando

```sh
chronoforense ingest --case "Caso 123" --source-tz America/Sao_Paulo coleta/ extra.zip
chronoforense correlate --case "Caso 123" --window 5          # --json para saída estruturada
chronoforense export-csv --case "Caso 123" -o linha_do_tempo.csv --tz America/Sao_Paulo
chronoforense export-kml --case "Caso 123" -o posicoes.kml
chronoforense report --case "Caso 123" -o relatorio.html      # ou .json
chronoforense cases
chronoforense sample [--ingest]
chronoforense serve [--host 127.0.0.1] [--port 8765] [--open]
```

Sem instalar o pacote, use `PYTHONPATH=backend python -m app.cli …`; com `pip install -e .` o comando
`chronoforense` fica disponível.

## Atalhos da interface

| Tecla | Ação |
|---|---|
| ↑ / ↓, PgUp / PgDn, Home / End | navegar pelos eventos |
| Ctrl+F | buscar (no registro original e na tradução) |
| B | marcar/desmarcar favorito |
| Esc | sair do campo / fechar menu |
| clique no histograma | saltar para o período · arrastar: filtrar intervalo |
| duplo clique na linha | abrir o contexto bruto |

## Testes e qualidade

```sh
pip install -r requirements.txt
ruff check .
pytest
```

O CI (`.github/workflows/ci.yml`) executa ruff e pytest em Python 3.11–3.13, Linux e Windows.

## Estrutura

```
backend/app/
├── main.py, cli.py, config.py, database.py, models.py, presenters.py
├── core/        hashing, ingestion, timestamps, classifier, translator, entities, correlation, pipeline, jobs
├── parsers/     android, ios, windows, vehicle, drone, smartwatch, generic (registro automático)
├── exporters/   csv_exporter, kml_exporter, report_exporter
└── api/         routes_cases, routes_events, routes_links, routes_export
frontend/        index.html, css/, js/ (ES modules, sem dependências)
scripts/         generate_sample_data.py
tests/           pytest
docs/            ARQUITETURA.md
legacy/          protótipo original (HTML único)
```

Detalhes de fluxo de dados, esquema SQLite, formatos de exportação e escala de vínculos:
[docs/ARQUITETURA.md](docs/ARQUITETURA.md).

## Protótipo legado

`legacy/linha-do-tempo-forense.html` é a primeira versão: um único arquivo HTML que processa tudo no navegador.
Foi mantido como referência histórica do TCC; a ferramenta atual o substitui com backend, persistência, cadeia de
custódia e testes.

## Limitações

- A tradução cobre padrões frequentes dos formatos suportados; linhas fora deles aparecem como
  "Evento técnico sem tradução específica" e devem ser lidas no registro original.
- Vínculos indicam identificadores em comum, não posse ou presença: a interpretação cabe ao perito.
- Anos inferidos (marcados com `*`) e fusos de origem devem ser revisados caso a caso.
- O sistema não substitui ferramentas de extração (UFED, libimobiledevice, RegRipper): trabalha sobre as saídas delas.

## Licença

[MIT](LICENSE) © 2026 Matheus Henrique Ferreira Neves.
