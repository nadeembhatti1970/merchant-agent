.PHONY: install test run demo serve port-forward helm-lint docker-build lint clean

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

port-forward:
	kubectl -n merchant-agent port-forward svc/merchant-agent 18080:80

helm-lint:
	helm lint ./helm/merchant-agent
	helm template test ./helm/merchant-agent > /dev/null

docker-build:
	docker build -t merchant-agent:dev .

lint:
	ruff check .

clean:
	rm -rf var/merchant-agent
