from app.agent.graph import AgentState, build_graph

_graph = None


async def get_graph():
    global _graph
    if _graph is None:
        _graph = build_graph()
    return _graph


async def chat(session_id: str, message: str) -> dict:
    graph = await get_graph()

    initial_state: AgentState = {
        "session_id": session_id,
        "message": message,
        "conversation": {},
        "context": {},
        "data": {},
        "raw_response": "",
        "reply": "",
        "actions": [],
    }

    result = await graph.ainvoke(initial_state)

    return {
        "session_id": result["session_id"],
        "reply": result["reply"],
        "actions": result["actions"],
        "context": result["context"],
    }
