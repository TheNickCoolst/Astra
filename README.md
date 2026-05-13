# OpenWebUI Agent Stack

Erweitertes OpenWebUI mit autonomem KI-Agent im Hintergrund.

## Features

- **Agent Service** (FastAPI) mit Tool-Integration
- **Pro-Chat Ubuntu-Sandbox** via Docker (ephemeral, wird nach Timeout zerstört)
- **Firecrawl** lokal für Web-Scraping (mit Fallback)
- **Browser-Use** via Playwright (navigieren, klicken, screenshots, text extrahieren)
- **Skills-System** (eigene Python-Skills installierbar)
- **OpenRouter** Integration (Modelle auswählbar)
- **OpenAI-kompatible API** (einfache Integration in OpenWebUI)

## Architektur

```
User -> OpenWebUI (Port 8080)
          -> OpenAI API Connection (agent-service:8081/v1)
              -> Agent Service (Port 8081)
                  -> Sandbox Manager (Docker pro Chat)
                  -> Browser Manager (Playwright)
                  -> Firecrawl Client (mit Fallback)
                  -> Skills Manager
                  -> OpenRouter LLM
```

## Schnellstart

### 1. Voraussetzungen

- Docker + Docker Compose
- OpenRouter API Key

### 2. Konfiguration

```bash
cp .env.example .env
# editiere .env und füge OPENROUTER_API_KEY hinzu
```

### 3. Starten (Alles zusammen)

```bash
docker compose -f docker-compose.agent.yml up --build -d
```

Services:
- OpenWebUI:     http://localhost:8080
- Agent Service: http://localhost:8081
- Firecrawl:     http://localhost:3002

### 4. Modell auswählen

1. OpenWebUI öffnen (http://localhost:8080)
2. In den **Einstellungen > Admin Settings > Connections** prüfen, ob `http://agent-service:8081/v1` als OpenAI API eingetragen ist.
3. Im Chat oben das Modell-Menü öffnen.
4. Wähle ein Modell aus der Liste (z.B. `agent/openai/gpt-4o` oder `agent/anthropic/claude-3.5-sonnet`).
   - Alle Modelle kommen von OpenRouter und sind mit `agent/` prefixiert.

Der Agent führt dann autonom Tools aus (Sandbox, Browser, Firecrawl) und gibt die Antwort zurück.

### Alternative: Nur Agent-Stack (ohne OpenWebUI)

Wenn OpenWebUI bereits läuft (z.B. nativ oder anderer Container):

```bash
docker compose -f docker-compose.agent-only.yml up --build -d
```

Dann in OpenWebUI unter **Admin Settings > Connections** eine neue OpenAI API Connection hinzufügen:
- **URL**: `http://localhost:8081/v1`
- **Key**: `sk-agent-local` (oder beliebig)

## Skills

Skills sind Python-Dateien im `agent-service/skills/` Ordner. Sie müssen eine `run(**kwargs)` Funktion exposen.

Beispiele sind in `agent-service/skills/` enthalten:
- `calculator.py` - Sichere Auswertung mathematischer Ausdrücke
- `web_search.py` - Suche via Firecrawl

### Skill installieren

```bash
curl -X POST http://localhost:8081/skills/install \
  -H "Content-Type: application/json" \
  -d '{"name": "my_skill", "code": "async def run(x): return x*2"}'
```

## API Endpoints

| Endpoint | Beschreibung |
|----------|-------------|
| `GET /v1/models` | OpenAI-kompatible Modellliste (agent/ prefix) |
| `POST /v1/chat/completions` | OpenAI-kompatible Chat-Completion mit Agent-Loop |
| `POST /chat` | Direkter Agent-Chat (legacy) |
| `POST /sandbox/exec` | Befehl in Sandbox ausführen |
| `POST /sandbox/destroy/{id}` | Sandbox zerstören |
| `POST /browser/action` | Browser-Aktion |
| `POST /firecrawl/scrape` | URL scrapen |
| `GET /skills` | Skills auflisten |

## Sandbox-Verhalten

- Jeder Chat bekommt einen eigenen Ubuntu-Container (`sandbox-{chat_id}`)
- Container wird nach `SANDBOX_TIMEOUT` Sekunden (default 3600) automatisch zerstört
- Manuell zerstören via `POST /sandbox/destroy/{chat_id}`

## Browser-Use

Der Agent kann während einer Session:
- URLs laden (`navigate`)
- Elemente klicken (`click`)
- Text eingeben (`type`)
- Screenshots machen (`screenshot`)
- Text extrahieren (`get_text`)
- Scrollen (`scroll`)

## Troubleshooting

### Docker Socket auf macOS

Stelle sicher, dass Docker Desktop **Allow the default Docker socket to be used** aktiviert hat (Settings > Advanced).

### Firecrawl startet nicht

Firecrawl braucht Redis und Playwright. Prüfe Logs:
```bash
docker logs openwebui-firecrawl
docker logs openwebui-redis
```

Falls Firecrawl nicht verfügbar ist, nutzt der Agent automatisch einen direkten HTTP-Fallback-Scraper.

### Sandbox funktioniert nicht

Der Agent-Service-Container muss Zugriff auf den Docker-Socket haben:
```yaml
volumes:
  - /var/run/docker.sock:/var/run/docker.sock
```

## Sicherheit

- Sandboxes sind isoliert (512MB RAM, CPU limitiert)
- Browser läuft headless im Agent-Service Container
- Skills werden dynamisch geladen - nur vertrauenswürdigen Code installieren
- OpenRouter API Key niemals committen
