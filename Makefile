# Shortcuts. Run `make` to list them.
URL ?= http://127.0.0.1:8000
PORT ?= 8000

.PHONY: help setup dev test e2e reset samples simulate timings deploy
help:  ## list commands
	@grep -E '^[a-z0-9]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  make %-10s %s\n", $$1, $$2}'
setup:  ## install dependencies
	uv sync
dev:  ## run the app with auto-reload
	uv run uvicorn app.main:app --reload --port $(PORT)
test:  ## automated tests
	uv run pytest -q
e2e:  ## whole journey in headless Chrome, with screenshots
	uv run python scripts/e2e.py
reset:  ## load the simulated starting scene (URL=...)
	curl -fsS -X POST $(URL)/api/demo/reset && echo
samples:  ## demo drawer images in data/demo/
	uv run python scripts/make_demo_samples.py
simulate:  ## stand in for the gateways until stopped (URL=...)
	uv run python scripts/simulate_gateways.py --url $(URL)
timings:  ## save measured timings (URL=... NET=5g)
	curl -fsS $(URL)/api/metrics > docs/timings$(if $(NET),-$(NET)).json && echo saved
deploy:  ## deploy this folder to Vercel production
	npx vercel --prod
