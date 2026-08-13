PYTHON ?= python3
PIP ?= $(PYTHON) -m pip
VENV = .venv-build
VENV_PY = $(VENV)/bin/python

.PHONY: help install-dev test lint typecheck build-mac build-win clean

help:
	@echo "心动tool 构建命令:"
	@echo "  make venv          创建干净构建虚拟环境 (.venv-build)"
	@echo "  make install-dev   安装开发依赖 (ruff, mypy, pyinstaller)"
	@echo "  make test          运行全部测试"
	@echo "  make lint          运行 ruff 检查"
	@echo "  make typecheck     运行 mypy 类型检查"
	@echo "  make build-mac     macOS 打包 (.app)"
	@echo "  make build-win     Windows 打包说明"
	@echo "  make clean         清理构建产物"

venv:
	$(PYTHON) -m venv $(VENV)
	$(VENV_PY) -m pip install -r requirements-dev.txt

install-dev:
	$(PIP) install -r requirements-dev.txt

test:
	$(PYTHON) -m pytest tests/ -v

lint:
	ruff check .

typecheck:
	mypy main.py core ui

build-mac:
	$(VENV_PY) -m PyInstaller xindongtool.spec --noconfirm

build-win:
	@echo "Windows 打包请在 Windows 机器上操作:"
	@echo "  1. 安装 Python 3.10+ (勾选 Add to PATH)"
	@echo "  2. 安装 NSIS (https://nsis.sourceforge.io)"
	@echo "  3. 双击运行 build.bat"
	@echo "  产物: dist\XindongTool-Setup-<版本>.exe"

clean:
	rm -rf build dist
