PYTHON ?= python3.12
.PHONY: bootstrap install test wheel dev
bootstrap: install
	npm --prefix desktop ci
install:
	$(PYTHON) -m venv .venv
	.venv/bin/python -m pip install .
test:
	PYTHONPATH=src $(PYTHON) -m unittest discover -s tests -v
wheel:
	$(PYTHON) -m pip wheel --no-deps . -w dist
dev:
	npm --prefix desktop run build
	npm --prefix desktop start
