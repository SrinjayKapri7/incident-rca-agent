# incident-rca-agent

AI on-call agent that finds the root cause of incidents in a small microservice app. Work in progress.

Demo app: `orders` (8001) calls `inventory` (8002) and `payments` (8003); data in Postgres, product cache in Redis.

    cp .env.example .env        # then change the passwords
    docker compose up -d --build --wait
    uv run pytest
