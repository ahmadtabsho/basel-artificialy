.PHONY: help uv install download-data lint format test score kaggle-bundle
export PATH := $(HOME)/.local/bin:$(PATH)
COMPETITION ?= hackapertus-artificialy
GROUND_TRUTHS ?= data/train.csv
PREDICTIONS ?= train_submission.csv
ONLY_SUBMITTED ?= false

help: # list the commands
	@awk -F ':.*# ' '/^[a-z-]+:.*# /{printf "%-14s %s\n", $$1, $$2}' Makefile

uv: # install uv, unless it is there
	@command -v uv > /dev/null || curl -LsSf https://astral.sh/uv/install.sh | sh

install: uv # install the dependencies into .venv
	uv sync

download-data: # download the data of the competition from Kaggle into data/
	uv run kaggle competitions download $(COMPETITION) -p data
	uv run python -m zipfile -e data/$(COMPETITION).zip data
	rm data/$(COMPETITION).zip

lint: # check the code with ruff
	uv run ruff check

format: # format the code with ruff
	uv run ruff format

test: # run the tests of utils/, and yours if you add them to tests/
	uv run pytest tests

score: # score your train PREDICTIONS, against train's GROUND_TRUTHS; ONLY_SUBMITTED=true leaves out the invoices you did not predict
	uv run python -m utils.score "$(PREDICTIONS)" "$(GROUND_TRUTHS)" $(if $(filter true,$(ONLY_SUBMITTED)),--only-submitted)

kaggle-bundle: # zip the committed code into dist/ as a Kaggle dataset for notebooks/kaggle_pipeline.ipynb
	@git diff --quiet HEAD || { echo "Commit your changes first: the bundle is a commit."; exit 1; }
	mkdir -p dist
	git rev-parse HEAD > dist/COMMIT.txt
	git archive --format=zip --add-file=dist/COMMIT.txt -o dist/invoice-triage-code.zip HEAD
	@echo "Upload dist/invoice-triage-code.zip as a private Kaggle dataset named invoice-triage-code."
