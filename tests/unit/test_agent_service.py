from datetime import UTC, datetime
from unittest.mock import AsyncMock, Mock

import pytest
from langchain_core.messages import AIMessage

from src.core.database import engine
from src.core.exceptions import AppException
from src.domain.services import agent_service


@pytest.fixture
def model(monkeypatch):
    llm = Mock()
    monkeypatch.setattr(agent_service, "llm", llm)
    model = llm.bind_tools.return_value
    model.ainvoke = AsyncMock()
    return model


def request_tool(name, args):
    return AIMessage("", tool_calls=[{"name": name, "args": args, "id": "1"}])


@pytest.mark.asyncio
async def test_agent_database_unavailable(client, model, monkeypatch):
    connect = Mock(side_effect=OSError("Multiple exceptions: Connect call failed"))
    monkeypatch.setattr(engine.sync_engine.dialect, "connect", connect)
    model.ainvoke.return_value = request_tool("get_dashboard", {"day": "2026-01-01"})
    response = await client.post("/api/v1/agent/ask", json={"question": "Сколько агрегировали вчера?"})
    assert response.status_code == 503
    assert response.json() == {"detail": "Нет подключения к БД", "code": "database_unavailable"}


@pytest.mark.asyncio
@pytest.mark.parametrize(("name", "args"), [
    ("get_dashboard", {"extra": 1}),
    ("find_batches", {"filters": {"work_center_name": "Цех №1"}}),
])
async def test_unknown_filter(model, name, args):
    service = Mock()
    model.ainvoke.side_effect = [request_tool(name, args), AIMessage("ok")]
    with pytest.raises(AppException) as error:
        await agent_service.ask("Сводка", service)
    assert error.value.code == "invalid_tool_call"
    assert not service.mock_calls


@pytest.mark.asyncio
async def test_last_round_skips_tools(model, monkeypatch):
    monkeypatch.setattr(agent_service.settings, "llm_max_calls", 1)
    model.ainvoke.return_value = request_tool("get_dashboard", {})
    service = Mock()
    with pytest.raises(AppException) as error:
        await agent_service.ask("Сводка", service)
    assert error.value.code == "llm_call_limit"
    assert not service.mock_calls


@pytest.mark.asyncio
async def test_dashboard_by_center_and_day(model):
    service = Mock()
    count = AsyncMock(return_value=7)
    service.batch_repository.count_aggregated = count
    args = {"day": "2026-01-01", "work_center_name": "Цех №1"}
    model.ainvoke.side_effect = [request_tool("get_dashboard", args), AIMessage("7")]
    response = await agent_service.ask("Сколько агрегировал Цех №1?", service)
    count.assert_awaited_once_with(
        datetime(2025, 12, 31, 21, tzinfo=UTC),
        datetime(2026, 1, 1, 21, tzinfo=UTC),
        "Цех №1",
    )
    assert response.tool_calls[0].args == args
    assert '"products_aggregated": 7' in model.ainvoke.call_args.args[0][-1].content
