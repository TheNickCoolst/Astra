#!/bin/bash
set -e

echo "=== OpenWebUI Agent Stack Setup ==="

# Check dependencies
if ! command -v docker &> /dev/null; then
    echo "Docker required but not found."
    exit 1
fi

if ! command -v docker-compose &> /dev/null && ! docker compose version &> /dev/null; then
    echo "Docker Compose required but not found."
    exit 1
fi

# Create env if missing
if [ ! -f .env ]; then
    cp .env.example .env
    echo "Created .env from template. Please edit it and add your OPENROUTER_API_KEY."
fi

# Ensure skills dir exists
mkdir -p agent-service/skills

# Build and start
echo "Building and starting stack..."
if docker compose version &> /dev/null; then
    docker compose -f docker-compose.agent.yml up --build -d
else
    docker-compose -f docker-compose.agent.yml up --build -d
fi

echo ""
echo "Stack started:"
echo "  OpenWebUI:     http://localhost:8080"
echo "  Agent Service: http://localhost:8081"
echo "  Firecrawl:     http://localhost:3002"
echo ""
echo "Add the OpenWebUI Function from open-webui-functions/agent_bridge.py"
echo "via Admin Panel > Functions > Create Function."
