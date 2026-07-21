.PHONY: install test lint doctor run package
install:
	python -m pip install -e '.[dev]'
test:
	pytest -q
lint:
	ruff check src tests
config:
	cp -n config/settings.example.yaml config/settings.yaml || true
doctor:
	goes-service doctor --config config/settings.yaml
run:
	goes-service run --config config/settings.yaml
package:
	./scripts/package.sh
