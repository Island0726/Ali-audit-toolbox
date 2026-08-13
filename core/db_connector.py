"""数据库连接 — MySQL/SQLAlchemy，用于直接从数据库读取序时帐"""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine


@dataclass
class DBConfig:
    """数据库连接配置"""
    host: str = "127.0.0.1"
    port: int = 3306
    user: str = "root"
    password: str = ""
    database: str = ""


class DBConnector:
    """MySQL 数据库连接器"""

    def __init__(self, cfg: DBConfig):
        self._cfg = cfg
        self._engine: Engine | None = None

    def engine(self):
        if self._engine is None:
            url = (
                f"mysql+pymysql://{self._cfg.user}:{self._cfg.password}"
                f"@{self._cfg.host}:{self._cfg.port}"
            )
            if self._cfg.database:
                url += f"/{self._cfg.database}"
            self._engine = create_engine(url, connect_args={"connect_timeout": 10})
        return self._engine

    def test(self) -> bool:
        """测试连接是否成功"""
        try:
            conn = self.engine().connect()
            conn.close()
            return True
        except Exception:
            return False

    def list_tables(self) -> list[str]:
        """列出数据库中所有表"""
        try:
            insp = inspect(self.engine())
            return sorted(insp.get_table_names())
        except Exception:
            return []

    def table_columns(self, table_name: str) -> list[str]:
        """获取表的列名列表"""
        try:
            insp = inspect(self.engine())
            cols = insp.get_columns(table_name)
            return [c["name"] for c in cols]
        except Exception:
            return []

    def query(self, sql: str) -> pd.DataFrame:
        """执行 SQL 查询，返回 DataFrame"""
        return pd.read_sql(text(sql), self.engine())

    def preview(self, table_name: str, limit: int = 5) -> pd.DataFrame:
        """预览表前 N 行"""
        return self.query(f"SELECT * FROM `{table_name}` LIMIT {limit}")

    def close(self) -> None:
        if self._engine:
            self._engine.dispose()
            self._engine = None
