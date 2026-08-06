"""数据库连接器测试"""
from __future__ import annotations

import pytest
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
        assert result == False