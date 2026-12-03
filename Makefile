.PHONY: install test lint config doctor run package
install:
	python -m pip install -e '.[all]'
test:
	pytest -q
lint:
	ruff check src tests
config:
	goes-service --config config/settings.example.yaml config-check
doctor:
	goes-service --config config/settings.example.yaml doctor
run:
	goes-service --config config/settings.example.yaml run
package:
	bash scripts/package.sh
