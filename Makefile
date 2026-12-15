# 使用 Homebrew 的系统 Python（本机全局共享一套依赖，不再单独建虚拟环境）。
# 已实测：Python 3.15.2 + PySide6 6.12.1 下 445 个测试全部通过，GUI 窗口可正常创建。
PYTHON ?= /opt/homebrew/bin/python3
PIP ?= $(PYTHON) -m pip

.PHONY: help install-dev test lint typecheck bump bump-minor bump-major build-mac build-win clean

help:
	@echo "审计九部小工具 构建命令:"
	@echo "  make install-dev   安装开发依赖 (ruff, mypy, pyinstaller) 到系统 Python"
	@echo "  make test          运行全部测试"
	@echo "  make lint          运行 ruff 检查"
	@echo "  make typecheck     运行 mypy 类型检查"
	@echo "  make bump          升版本号修订号 (x.y.z → x.y.z+1)，提交前必须执行"
	@echo "  make bump-minor    升版本号次版本号 (x.y.z → x.y+1.0)"
	@echo "  make bump-major    升版本号主版本号 (x.y.z → x+1.0.0)"
	@echo "  make build-mac     macOS 打包 (.app)"
	@echo "  make build-win     Windows 打包说明"
	@echo "  make clean         清理构建产物"

install-dev:
	$(PIP) install -r requirements-dev.txt

test:
	$(PYTHON) -m pytest tests/ -v

lint:
	$(PYTHON) -m ruff check .

typecheck:
	$(PYTHON) -m mypy main.py core ui

# 升级版本号（三处同步：core/VERSION、core/version.py、installer.nsi）
# 提交 git 前必须执行一次，默认升修订号
bump:
	$(PYTHON) scripts/bump_version.py

bump-minor:
	$(PYTHON) scripts/bump_version.py --minor

bump-major:
	$(PYTHON) scripts/bump_version.py --major

build-mac:
	$(PYTHON) -m PyInstaller xindongtool.spec --noconfirm

build-win:
	@echo "Windows 打包请在 Windows 机器上操作:"
	@echo "  1. 安装 Python 3.10+ (勾选 Add to PATH)"
	@echo "  2. 安装 NSIS (https://nsis.sourceforge.io)"
	@echo "  3. 双击运行 build.bat"
	@echo "  产物: dist\XindongTool-Setup-<版本>.exe"

clean:
	rm -rf build dist
