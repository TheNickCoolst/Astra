# Astra - Multi-Agent AI System

Astra ist eine erweiterte Multi-Agent KI-Plattform mit paralleler Agent-Ausführung, Live-Thinking-Streams und autonomer Tool-Nutzung.

## Features

- **Multi-Agent Parallel Execution** - Komplexe Aufgaben werden automatisch in Sub-Aufgaben zerlegt und von mehreren Agenten parallel bearbeitet
- **Live Thinking Stream** - Echtzeit-Streaming des Denkprozesses mit Reasoning, Tool-Aufrufen und Zwischenergebnissen
- **Agent Service** (FastAPI) mit erweiterter Tool-Integration
- **Pro-Chat Ubuntu-Sandbox** via Docker (ephemeral, wird nach Timeout zerstört)
- **Firecrawl** lokal für Web-Scraping (mit Fallback)
- **Browser-Use** via Playwright (navigieren, klicken, screenshots, text extrahieren)
- **Skills-System** (eigene Python-Skills installierbar)
- **OpenRouter** Integration (Modelle auswählbar)
- **OpenAI-kompatible API** (einfache Integration in Astra WebUI)
- **Parallele Tool-Ausführung** - Mehrere Tools werden gleichzeitig ausgeführt für schnellere Antworten

## Architektur

```
User -> Astra WebUI (Port 8090)
           -> OpenAI API Connection (agent-service:8081/v1)
               -> Astra Agent Service (Port 8081)
                   -> Parallel Agent Orchestrator
                       -> Agent Worker 1 (Browser)
                       -> Agent Worker 2 (Sandbox)
                       -> Agent Worker 3 (Firecrawl)
                       -> Agent Worker 4 (Synthesis)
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
chmod +x setup.sh
./setup.sh
```

Oder manuell:
```bash
docker compose -f docker-compose.agent.yml up --build -d
```

Services:
- Astra WebUI:   http://localhost:8090
- Agent Service: http://localhost:8081

### 4. Modell auswählen

1. Astra WebUI öffnen (http://localhost:8090)
2. In den **Einstellungen > Admin Settings > Connections** prüfen, ob `http://agent-service:8081/v1` als OpenAI API eingetragen ist.
3. Im Chat oben das Modell-Menü öffnen.
4. Wähle ein Modell aus der Liste (z.B. `astra/openai/gpt-4o` oder `astra/anthropic/claude-3.5-sonnet`).
   - Alle Modelle kommen von OpenRouter und sind mit `astra/` prefixiert.

Der Agent führt dann autonom Tools aus (Sandbox, Browser, Firecrawl) und gibt die Antwort zurück.

### Alternative: Nur Agent-Stack (ohne WebUI)

Wenn Astra WebUI bereits läuft (z.B. nativ oder anderer Container):

```bash
docker compose -f docker-compose.agent-only.yml up --build -d
```

Dann in Astra WebUI unter **Admin Settings > Connections** eine neue OpenAI API Connection hinzufügen:
- **URL**: `http://localhost:8081/v1`
- **Key**: `sk-agent-local` (oder beliebig)

## Neue Features

### Parallele Agenten

Astra kann komplexe Anfragen automatisch in parallele Sub-Aufgaben zerlegen:

```bash
curl -X POST http://localhost:8081/chat/parallel \
  -H "Content-Type: application/json" \
  -d '{
    "message": "Vergleiche die aktuellen Preise von iPhone 15 und Samsung S24 und erstelle eine Zusammenfassung",
    "model": "openai/gpt-4o",
    "max_subtasks": 4
  }'
```

### Live Thinking Stream

Beobachte den Denkprozess des Agenten in Echtzeit:

```bash
curl -X POST http://localhost:8081/chat/thinking-stream \
  -H "Content-Type: application/json" \
  -d '{
    "message": "Erkläre Quantencomputing",
    "model": "openai/gpt-4o"
  }'
```

### Parallele Tool-Ausführung

Wenn ein Agent mehrere Tools gleichzeitig benötigt, werden diese parallel ausgeführt:

```bash
curl -X POST http://localhost:8081/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{
    "model": "astra/openai/gpt-4o",
    "messages": [{"role": "user", "content": "Suche nach Python Tutorials und installiere requests"}],
    "stream": true
  }'
```

## API Endpoints

| Endpoint | Beschreibung |
|----------|-------------|
| `GET /health` | Health-Check mit Feature-Liste |
| `GET /v1/models` | OpenAI-kompatible Modellliste (astra/ prefix) |
| `POST /v1/chat/completions` | OpenAI-kompatible Chat-Completion mit Agent-Loop |
| `POST /chat` | Direkter Agent-Chat (legacy) |
| `POST /chat/parallel` | Parallele Multi-Agent-Ausführung |
| `POST /chat/parallel/stream` | Stream paralleler Agent-Ausführung |
| `GET /chat/parallel/{job_id}` | Status eines parallelen Jobs abrufen |
| `POST /chat/thinking-stream` | Live Thinking-Stream des Agenten |
| `POST /sandbox/exec` | Befehl in Sandbox ausführen |
| `POST /sandbox/destroy/{id}` | Sandbox zerstören |
| `POST /browser/action` | Browser-Aktion |
| `POST /firecrawl/scrape` | URL scrapen |
| `GET /skills` | Skills auflisten |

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
docker logs astra-firecrawl
docker logs astra-redis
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

## Entwicklung

### Branch

Dies ist die `astra-rewrite` Branch mit allen neuen Features.

### Lokale Entwicklung

```bash
cd agent-service
pip install -r requirements.txt
python main.py
```

## Lizenz

MIT
