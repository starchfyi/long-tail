PYTHON ?= python3

# Deep scan when a CoinGecko key is available, gentle public scan otherwise.
# The check prints only 1/0; the key itself is never printed or stored.
HAS_KEY := $(shell $(PYTHON) -c "from scanner.coingecko import load_api_key; print(1 if load_api_key() else 0)" 2>/dev/null)

ifeq ($(HAS_KEY),1)
SCAN_PAGES := 3
SCAN_LIMIT := 300
else
SCAN_PAGES := 1
SCAN_LIMIT := 60
endif

.PHONY: scan serve test clean

scan:
	$(PYTHON) -m scanner.collect --pages $(SCAN_PAGES) --limit $(SCAN_LIMIT) --out data/snapshot.json

serve:
	$(PYTHON) -m http.server 8080

test:
	$(PYTHON) -m unittest discover -s tests -v

clean:
	rm -rf data/cache data/snapshot.json data/snapshot.small.json
	rm -rf __pycache__ scanner/__pycache__ tests/__pycache__ web/__pycache__
