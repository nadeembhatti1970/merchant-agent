.PHONY: install test run demo serve helm-lint docker-build lint clean

install:
	python -m pip install -e ".[dev]"

test:
	python -m pytest

run:
	python -m merchant_agent run --seed 7 --orders 3

demo:
	python -m merchant_agent run --seed 7 --orders 3 --scenario price_spike

serve:
	MERCHANT_AGENT_SCHEDULER_ENABLED=true merchant-agent-api

helm-lint:
	helm lint ./helm/merchant-agent
	helm template test ./helm/merchant-agent > /dev/null

docker-build:
	docker build -t merchant-agent:dev .

lint:
	ruff check .

clean:
	rm -rf var/merchant-agent
