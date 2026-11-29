PYTHON := .venv\Scripts\python.exe
APP := src.main:app

# main.py выводит emoji при запуске, а cp1251 не может их закодировать.
export PYTHONIOENCODING := utf-8

.PHONY: api


api:
	$(PYTHON) -m uvicorn $(APP) --reload
