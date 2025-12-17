.PHONY: setup install env run clean help

help:
	@echo Usage:
	@echo   make setup    - Full setup (install deps + create .env)
	@echo   make install  - Install Python dependencies
	@echo   make env      - Create .env from template
	@echo   make run      - Run with default settings
	@echo   make clean    - Remove cache files

setup: install env
	@echo.
	@echo Setup complete!
	@echo.
	@echo Next steps:
	@echo   1. Edit .env and add your private key
	@echo   2. Run: make run

install:
	pip install -r requirements.txt

env:
	@if not exist .env (copy .env.example .env && echo Created .env - add your private key!) else (echo .env already exists)

run:
	python meridian_swap.py --amount 5 --volume 100

clean:
	@if exist __pycache__ rmdir /s /q __pycache__
	@if exist *.pyc del /q *.pyc
