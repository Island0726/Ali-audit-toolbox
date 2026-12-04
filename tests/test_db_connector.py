"""数据库连接器测试"""
from __future__ import annotations

from core.db_connector import DBConfig, DBConnector


class TestDBConnector:
    def test_config_defaults(self):
        cfg = DBConfig()
        assert cfg.host == "127.0.0.1"
        assert cfg.port == 3306
        assert cfg.user == "root"
        assert cfg.password == ""
        assert cfg.database == ""

    def test_connector_instantiation(self):
        cfg = DBConfig(host="localhost", port=3307, user="test", password="pwd", database="testdb")
        conn = DBConnector(cfg)
        assert conn._cfg.host == "localhost"

    def test_close_noop_when_not_connected(self):
        conn = DBConnector(DBConfig())
        conn.close()  # should not raise

    def test_engine_url_format(self):
        cfg = DBConfig(host="10.0.0.1", port=3306, user="admin", password="s3cret", database="journal")
        conn = DBConnector(cfg)
        e = conn.engine()
        url = str(e.url)
        assert "admin" in url
        assert "10.0.0.1" in url
        assert "journal" in url

    def test_test_fails_gracefully_on_nonexistent(self):
        cfg = DBConfig(host="255.255.255.255", port=3306, user="x", password="x", database="x")
        conn = DBConnector(cfg)
        # Should not raise, should return False (timeout or connection refused)
        result = conn.test()
        assert not result


# ══════════════════════════════════════════════════════════════════
# P1-8 / P1-9 新增：读超时、query/list_tables 行为、表名防注入
# ══════════════════════════════════════════════════════════════════
from unittest.mock import MagicMock, patch  # noqa: E402

import pandas as pd  # noqa: E402
import pytest  # noqa: E402


def _connector(**overrides) -> DBConnector:
    cfg = DBConfig(host="127.0.0.1", port=3306, user="root",
                   password="pw", database="audit")
    for k, v in overrides.items():
        setattr(cfg, k, v)
    return DBConnector(cfg)


class TestEngineUrlEscaping:
    def test_password_special_chars_escaped(self):
        """密码含 @ : / # ? 时必须转义，否则连接 URL 被截断"""
        conn = _connector(password="p@ss:w/rd#1?")
        with patch("core.db_connector.create_engine") as mock_engine:
            conn.engine()
            url = mock_engine.call_args[0][0]
        assert "p%40ss%3Aw%2Frd%231%3F" in url, f"密码未被转义: {url}"

    def test_read_timeout_present(self):
        """必须设置读超时，否则长查询会无限挂起"""
        conn = _connector()
        with patch("core.db_connector.create_engine") as mock_engine:
            conn.engine()
            kwargs = mock_engine.call_args.kwargs
        connect_args = kwargs.get("connect_args", {})
        assert "read_timeout" in connect_args, "缺少 read_timeout，长查询会无限挂起"
        assert connect_args["read_timeout"] > 0


class TestQueryBehavior:
    def test_query_returns_dataframe(self):
        """query 应通过 SQLAlchemy 执行并返回 DataFrame"""
        conn = _connector()
        fake_df = pd.DataFrame({"金额": [1]})
        with patch("core.db_connector.pd.read_sql", return_value=fake_df) as mock_read:
            with patch.object(conn, "engine", return_value=MagicMock()):
                result = conn.query("SELECT * FROM t")
        assert isinstance(result, pd.DataFrame)
        assert mock_read.called

    def test_list_tables_sorted(self):
        """list_tables 应返回排序后的表名列表"""
        conn = _connector()
        fake_insp = MagicMock()
        fake_insp.get_table_names.return_value = ["z表", "a表", "m表"]
        with patch("core.db_connector.inspect", return_value=fake_insp):
            with patch.object(conn, "engine", return_value=MagicMock()):
                tables = conn.list_tables()
        assert tables == sorted(tables)
        assert len(tables) == 3

    def test_list_tables_returns_empty_on_error(self):
        """连不上时应返回空列表而不是抛异常（UI 依赖这个行为）"""
        conn = _connector()
        with patch.object(conn, "engine", side_effect=RuntimeError("连不上")):
            assert conn.list_tables() == []


class TestTableNameBlacklist:
    """复刻 ui/sample_tool.py 的表名校验，锁住防注入行为"""

    @staticmethod
    def _is_allowed(table: str) -> bool:
        import re
        return not re.search(r"[`;]|--|/\*|\*/", table)

    @pytest.mark.parametrize("table", ["正常表名", "t_journal", "序时账2025"])
    def test_normal_names_allowed(self, table):
        assert self._is_allowed(table)

    @pytest.mark.parametrize("table", [
        "a`; DROP TABLE x; --", "x--y", "x/*y*/", "表名;SELECT 1", "a`b",
    ])
    def test_injection_blocked(self, table):
        assert not self._is_allowed(table), f"注入形态未被拦截: {table}"
