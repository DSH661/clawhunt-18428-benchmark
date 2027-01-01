# Relay Makefile — reference only (not executed on the authoring host: no make on Windows dev box).
.PHONY: migrate seed test run bench
migrate:
	python manage.py migrate --noinput
seed:
	python scripts/seed.py
test:
	python manage.py test tests.contracts
run:
	python manage.py runserver 0.0.0.0:8000 --noreload
bench:
	python scripts/bench.py --url http://127.0.0.1:8000 --mode convlist --token $$(python -c "from scripts import gen_data;print(gen_data.token_for(2))")
