"""Run with PYTHONPATH=backend and MYSQL_DATABASE pointing to an isolated *_test database."""
import asyncio
import socket
import threading
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

import uvicorn
from fastapi.testclient import TestClient
from mcp.server.fastmcp import FastMCP

from app import config, mcp_tools
from app.db import initialize
from app.main import app


@unittest.skipUnless(config.MYSQL_DATABASE.endswith("_test"), "requires an isolated test database")
class CapabilityIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app).__enter__()
        cls.addClassCleanup(cls.client.__exit__, None, None, None)
        cls.executions = []
        mcp = FastMCP("approval-test", stateless_http=True)

        @mcp.tool()
        def double(value: int) -> int:
            cls.executions.append(value)
            return value * 2

        cls.server = uvicorn.Server(uvicorn.Config(mcp.streamable_http_app(), log_level="warning"))
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        cls.url = f"http://127.0.0.1:{listener.getsockname()[1]}/mcp"
        thread = threading.Thread(target=cls.server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        cls.addClassCleanup(thread.join, 5)
        cls.addClassCleanup(setattr, cls.server, "should_exit", True)
        for _ in range(100):
            if cls.server.started:
                break
            time.sleep(0.05)

    def request(self, method, path, code=200, **kwargs):
        response = self.client.request(method, "/api/v1" + path, **kwargs)
        self.assertEqual(response.status_code, code, response.text)
        return response.json()

    def setUp(self):
        self.tag = uuid4().hex[:10]
        agent = self.request("POST", "/agents", 201, json={"name": self.tag, "role": "测试", "owner": "测试"})
        self.employee = agent["id"]
        self.request("PUT", f"/agents/{self.employee}", json={**agent, "status": "active"})

    def test_knowledge_steps(self):
        catalog = self.request("GET", "/capabilities")
        caps = {r["cap_key"]: r["id"] for r in catalog}
        def allow(key, resource=None):
            self.request("POST", "/capabilities/grants", json={
                "agent_id": self.employee, "cap_id": caps[key], "resource": resource})
        def ask(code, source=None):
            return self.request("POST", "/knowledge/ask", code, json={
                "question": "测试", "source": source, "agent_id": self.employee})
        self.assertIn("skill.knowledge.ask", ask(403)["detail"])
        allow("skill.knowledge.ask")
        self.assertIn("search.knowledge", ask(403)["detail"])
        allow("search.knowledge", self.tag)
        self.assertIn("search.knowledge", ask(403)["detail"])

        def retrieve(question, top_k, source, *, embed):
            embed([question])
            return [{"source": source, "text": "测试"}]

        with (
            patch("app.agent.search", side_effect=retrieve),
            patch("app.agent.embeddings") as embeddings,
            patch("app.agent.ChatOllama") as model,
        ):
            self.assertIn("model.ollama-embedding", ask(403, self.tag)["detail"])
            embeddings.assert_not_called()
            allow("model.ollama-embedding")
            self.assertIn("model.ollama-chat", ask(403, self.tag)["detail"])
            model.return_value.invoke.assert_not_called()
            allow("model.ollama-chat")
            model.return_value.invoke.return_value.content = "答复 [1]"
            self.assertEqual(ask(200, self.tag)["answer"], "答复 [1]")

    def test_mcp_approval_and_revocation(self):
        spec = dict(key="test." + self.tag, kind="MCP", name=self.tag, version="1",
                    action="connect", provider="test", risk=0, url=self.url)
        registration = self.request("POST", "/capabilities/registrations", 201, json=spec)
        self.request("POST", "/capabilities/registrations", 409, json=spec)
        review = "/capabilities/registrations/{}/review"
        self.request("POST", review.format(registration["id"]), json={"approve": True})
        def management():
            return self.request("GET", "/capabilities/management")
        tool = next(r for r in management()["changes"] if r["provider"] == self.tag)
        self.request("POST", review.format(tool["id"]), json={"approve": True, "risk": 2})
        endpoint = "/capabilities/tools/" + tool["cap_key"] + "/requests"
        request = {"agent_id": self.employee, "arguments": {"value": 7}}
        grant = {"agent_id": self.employee, "cap_id": tool["id"]}
        self.request("POST", endpoint, 403, json=request)

        self.request("POST", "/capabilities/grants", json=grant)
        self.request("POST", endpoint, 403, json=request)
        self.request("PUT", f"/capabilities/agents/{self.employee}/risk", json={"max_risk": 2})
        pending = self.request("POST", endpoint, json=request)
        self.assertEqual(pending["status"], "pending")
        calls_before = len(self.executions)
        grant_id = next(g["id"] for g in management()["grants"] if g["cap_id"] == tool["id"])
        self.request("DELETE", f"/capabilities/grants/{grant_id}")
        def approve(pending, code=200):
            return self.request("POST", f"/capabilities/calls/{pending['id']}/review", code, json={"approve": True})
        self.assertEqual(approve(pending)["status"], "denied")
        self.assertEqual(len(self.executions), calls_before)
        self.request("POST", "/capabilities/grants", json=grant)
        pending = self.request("POST", endpoint, json=request)
        self.assertEqual(approve(pending)["status"], "succeeded")
        approve(pending, 409)
        self.assertEqual(self.executions[calls_before:], [7])
        pending = self.request("POST", endpoint, json=request)
        initialize()
        self.assertTrue(any(row["id"] == pending["id"] for row in management()["approvals"]))
        grant_id = next(g["id"] for g in management()["grants"] if g["cap_id"] == tool["id"])
        original_list_tools = mcp_tools.list_tools

        async def discover_then_revoke(client):
            tools = await original_list_tools(client)
            await asyncio.to_thread(self.request, "DELETE", f"/capabilities/grants/{grant_id}")
            return tools

        with patch("app.mcp_tools.list_tools", side_effect=discover_then_revoke):
            self.assertEqual(approve(pending)["status"], "denied")
        self.assertEqual(self.executions[calls_before:], [7])
        newer = self.request("POST", "/capabilities/registrations", 201, json={**spec, "version": "2"})
        self.request("POST", review.format(newer["id"]), json={"approve": True})
        self.request("POST", endpoint, 403, json=request)

    def test_published_skill_requires_its_own_grant_and_dependencies(self):
        key = "skill." + self.tag
        payload = dict(key=key, version="1", kind="技能", name=self.tag, provider="test",
                       action="ask", risk=1, instructions="Include a citation.")
        entry = self.request("POST", "/capabilities/registrations", 201, json=payload)
        question = {"agent_id": self.employee, "skill": key, "question": "Query"}
        self.request("POST", "/knowledge/ask", 403, json=question)
        self.request("POST", f"/capabilities/registrations/{entry['id']}/review", json={"approve": True})
        self.request("POST", "/knowledge/ask", 403, json=question)
        self.request("POST", "/capabilities/grants", json={"cap_id": entry["id"], "agent_id": self.employee})
        denied = self.request("POST", "/knowledge/ask", 403, json=question)
        self.assertIn("skill.knowledge.ask", denied["detail"])
        self.request("POST", f"/capabilities/agents/{self.employee}/knowledge-grants", json={})
        with patch("app.agent.search", return_value=[]):
            self.request("POST", "/knowledge/ask", json=question)
        new = self.request("POST", "/capabilities/registrations", 201, json={**payload, "version": "2"})
        self.request("POST", f"/capabilities/registrations/{new['id']}/review", json={"approve": False})
        self.assertTrue(any(r["id"] == entry["id"] for r in self.request("GET", "/capabilities")))
        self.request("POST", f"/capabilities/versions/{entry['id']}/retire")
        self.request("POST", "/knowledge/ask", 403, json=question)


if __name__ == "__main__":
    unittest.main()
