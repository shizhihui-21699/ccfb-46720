.PHONY: test demo settle-1 settle-2 serve clean

PY ?= python3

test:
	$(PY) -m unittest discover -s tests -t . -v

demo:
	$(PY) -m coal_settlement.cli demo --format text

settle-1:
	$(PY) -m coal_settlement.cli settle -c examples/contract_default.json -b examples/batch_01_agree.json -f markdown

settle-2:
	$(PY) -m coal_settlement.cli settle -c examples/contract_default.json -b examples/batch_02_penalties.json -f markdown

settle-dispute:
	$(PY) -m coal_settlement.cli settle -c examples/contract_default.json -b examples/batch_03_dispute.json -f text

settle-retest:
	$(PY) -m coal_settlement.cli settle -c examples/contract_default.json -b examples/batch_04_retest.json -f text

serve:
	$(PY) -m coal_settlement.cli serve --host 127.0.0.1 --port 8000

clean:
	find . -type d -name __pycache__ -exec rm -rf {} +
	rm -rf .pytest_cache build dist *.egg-info
