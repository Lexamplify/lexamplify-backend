"""pgvector adapter — backend selection + pure helpers.
Offline and deterministic: no Postgres, no network. Verifies the default stays
sqlite_json and that requesting pgvector without a usable Postgres DSN fails
SAFE back to sqlite_json (so RAG never breaks)."""
from utils import vector_store as vs


def test_default_backend_is_sqlite_json(monkeypatch):
    monkeypatch.delenv("RAG_VECTOR_BACKEND", raising=False)
    assert vs.active_backend() == "sqlite_json"


def test_pgvector_requested_but_no_postgres_falls_back(monkeypatch):
    # Request pgvector but point DATABASE_URL at sqlite -> must resolve to
    # sqlite_json rather than trying (and failing) to use Postgres.
    monkeypatch.setenv("RAG_VECTOR_BACKEND", "pgvector")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///database.db")
    vs._availability_cache.clear()
    assert vs.active_backend() == "sqlite_json"


def test_pgvector_requested_no_database_url_falls_back(monkeypatch):
    monkeypatch.setenv("RAG_VECTOR_BACKEND", "pgvector")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    vs._availability_cache.clear()
    assert vs.active_backend() == "sqlite_json"
    assert vs._dsn() is None


def test_dsn_normalizes_postgres_scheme_and_strips_channel_binding(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgres://u:p@host:5432/db?sslmode=require&channel_binding=require")
    dsn = vs._dsn()
    assert dsn.startswith("postgresql://")
    assert "channel_binding" not in dsn
    assert "sslmode=require" in dsn


def test_vector_dim_env_override(monkeypatch):
    monkeypatch.setenv("RAG_VECTOR_DIM", "768")
    assert vs.vector_dim() == 768
    monkeypatch.setenv("RAG_VECTOR_DIM", "not-a-number")
    assert vs.vector_dim() == 1536     # safe default on bad value


def test_to_vector_literal_is_pgvector_shaped():
    assert vs.to_vector_literal([0.1, 0.2, 0.3]) == "[0.1,0.2,0.3]"
    assert vs.to_vector_literal([]) == "[]"
    # ints coerced to float; order preserved
    assert vs.to_vector_literal([1, 2]) == "[1.0,2.0]"


def test_scope_sql_matches_search_chunks_scoping():
    sql, params = vs._scope_sql(7, 3, 9, "current_case")
    assert "user_id = %s" in sql and "case_id = %s" in sql
    assert params == [7, 3]

    sql, params = vs._scope_sql(7, 3, 9, "open_document")
    assert params == [7, 9, 3]       # user, document, case

    sql, params = vs._scope_sql(7, None, None, "all_cases")
    assert params == [7]


def test_query_rejects_wrong_dim_without_db(monkeypatch):
    monkeypatch.setenv("RAG_VECTOR_DIM", "1536")
    # A 3-dim query vector can't match a 1536 column -> returns [] (no DB touched).
    assert vs.query([0.1, 0.2, 0.3], user_id=1) == []


def test_upsert_without_connection_is_safe(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    out = vs.upsert_chunks(1, 2, 3, [(0, "text", [0.1] * 1536)])
    assert out["written"] == 0 and out.get("error") == "no_connection"
